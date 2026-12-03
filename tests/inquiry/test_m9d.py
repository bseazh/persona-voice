"""M9-D root-cause fixes: Tier-1 deadlock, anti-nagging, farewell hang-up, TTS spoken forms, prompt rules."""
from __future__ import annotations

import ast
import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from services.inquiry.channels import LiveKitGoalAdapter
from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
from services.inquiry.goal_manager import GoalLedger
from services.inquiry.goal_manager.reducer import StateReducer
from services.inquiry.goal_manager.selector import select_next
from services.inquiry.phone_agent import (
    HeuristicRuleExtractor,
    PhoneSessionCore,
    normalize_asr_text,
)
from services.inquiry.phone_agent.prompt_builder import build_agent_b_system_prompt
from services.inquiry.phone_agent.tts_normalize import normalize_for_tts
from services.inquiry.schemas import GoalEvent, GoalEventType

ROOT = Path(__file__).resolve().parents[2]
CONSULTATION_VOICE_PY = ROOT / "services/agent/consultation_voice.py"

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)


def _dual_ledger() -> GoalLedger:
    led = GoalLedger.from_call_task(compile_call_tasks(_dual_spec())[0])
    led.business_match = "matched"
    return led


def _dual_spec():
    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    assert intake.matched_profile == "workstation_rental_dual"
    return intake.spec


class M9DImplicitCapabilityTests(unittest.TestCase):
    """实测复盘：对方直接报价/报现货 → rental_available 不再卡死在 pending。"""

    def test_reporting_rent_infers_rental_available(self) -> None:
        led = _dual_ledger()
        StateReducer.apply_batch(
            led,
            [
                GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="low_spec",
                          field_id="monthly_rent", value=1100, evidence="月租1100含税"),
            ],
        )
        goal = led.get_goal("supplier", "rental_available")
        self.assertEqual(goal.status.value, "answered")
        self.assertTrue(goal.value)
        self.assertEqual(goal.evidence_history[-1].evidence, "已直接报价/确认现货，隐式确认可承接")

    def test_stock_answer_also_infers_and_unblocks_wrapup(self) -> None:
        led = _dual_ledger()
        StateReducer.apply_batch(
            led,
            [GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="low_spec",
                       field_id="stock_status", value="in_stock", evidence="有3台现货")],
        )
        self.assertEqual(led.get_goal("supplier", "rental_available").status.value, "answered")

    def test_brand_agent_info_no_longer_blocks_tier1(self) -> None:
        led = _dual_ledger()
        brand = led.get_goal("supplier", "brand_agent_info")
        self.assertEqual(brand.priority.value, "preferred", "代理品牌不阻断收尾")
        # 未答 brand 时，required 组照常推进（不被 supplier blocker 卡住）
        d = select_next(led)
        self.assertTrue(d.reason.startswith("topic_group:qualify") or d.reason.startswith("topic_group:"), d.reason)


class M9DAntiNaggingTests(unittest.TestCase):
    def test_ask_limit_breaker_skips_after_two_asks(self) -> None:
        led = _dual_ledger()
        goal = led.get_goal("supplier", "rental_available")
        goal.ask_count = 2  # 初问 + 1 次追问，仍 pending
        select_next(led)
        self.assertEqual(goal.status.value, "deferred", "问 2 次仍无回应必须跳过")
        self.assertIn("跳过", goal.missing_detail)

    def test_impatience_signal_skips_focus_goals(self) -> None:
        led = _dual_ledger()
        rental = led.get_goal("supplier", "rental_available")
        rental.ask_count = 1
        stock = led.get_goal("low_spec", "stock_status")
        StateReducer.apply_batch(
            led,
            [GoalEvent(event_type=GoalEventType.IMPATIENCE_SIGNAL, turn_id=3, offer_id="supplier",
                       field_id="impatience", evidence="刚才不是说了吗，有现货！")],
        )
        self.assertEqual(rental.status.value, "deferred", "被问过的焦点目标立即跳过")
        self.assertEqual(stock.status.value, "pending", "从未问过的不受影响")

    def test_strong_close_signal_defers_everything_pending(self) -> None:
        led = _dual_ledger()
        StateReducer.apply_batch(
            led,
            [GoalEvent(event_type=GoalEventType.IMPATIENCE_SIGNAL, turn_id=3, offer_id="supplier",
                       field_id="impatience", evidence="行行行，先这样吧，别问了。")],
        )
        unresolved_required = [
            g for g in led.goals.values()
            if g.priority.value == "required" and g.status.value in ("pending", "partial")
        ]
        self.assertEqual(unresolved_required, [], "强收尾信号 → 必问项全部转跳过，直接进收尾")

    def test_extractor_emits_impatience_event(self) -> None:
        spec = _dual_spec()
        core = PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())

        async def _run():
            core.apply_instant_turn("行行行，我不是都说过了吗？先这样。", remaining_seconds=180)
            return await core.extract_and_reduce()

        changed = asyncio.run(_run())
        self.assertGreaterEqual(changed, 1, "不耐烦语句必须被识别并生效")


class M9DFarewellHangupTests(unittest.TestCase):
    """实测复盘：AI 说了两次「感谢您的时间」电话仍不断。"""

    def _load_methods(self):
        tree = ast.parse(CONSULTATION_VOICE_PY.read_text(encoding="utf-8"))
        found: dict[str, Any] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "VoiceController":
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in (
                        "close_room", "run_before_close", "force_close_after_farewell", "v2_wrapup_due",
                    ):
                        found[item.name] = item
        missing = {"close_room", "run_before_close", "force_close_after_farewell", "v2_wrapup_due"} - set(found)
        assert not missing, f"missing methods: {missing}"
        namespace = {
            "asyncio": asyncio,
            "logger": __import__("logging").getLogger("stub"),
            "api": SimpleNamespace(DeleteRoomRequest=lambda **kw: SimpleNamespace(**kw)),
        }
        exec(compile(ast.Module(body=list(found.values()), type_ignores=[]), str(CONSULTATION_VOICE_PY), "exec"), namespace)
        return namespace

    def test_force_close_after_farewell_closes_with_result_first(self) -> None:
        ns = self._load_methods()
        order: list[str] = []

        class StubJournal:
            def emit(self, action, payload=None):
                order.append(f"emit:{action}")

            async def flush(self):
                order.append("flush")

        ctrl = SimpleNamespace(
            finishing=False,
            closed=False,
            ending_requested=False,
            before_close=None,
            journal=StubJournal(),
            session=SimpleNamespace(shutdown=lambda **kw: None),
            ctx=SimpleNamespace(api=SimpleNamespace(room=SimpleNamespace(delete_room=lambda req: None))),
        )
        import types as _t

        ctrl.run_before_close = _t.MethodType(ns["run_before_close"], ctrl)
        ctrl.close_room = _t.MethodType(ns["close_room"], ctrl)
        force_close = _t.MethodType(ns["force_close_after_farewell"], ctrl)

        async def hook():
            order.append("before_close")  # adapter.aclose → v2_call_result

        ctrl.before_close = hook
        asyncio.run(force_close(delay_seconds=0.0))
        self.assertIn("emit:closed", order)
        self.assertLess(
            order.index("before_close"), order.index("emit:closed"),
            "告别兜底挂断同样必须先 flush v2_call_result 再发 closed",
        )
        self.assertIn("emit:farewell_force_close", order)

    def test_farewell_detection_wired_into_attach(self) -> None:
        source = CONSULTATION_VOICE_PY.read_text(encoding="utf-8")
        for phrase in ("感谢您的时间", "后续有进展再联系", "force_close_after_farewell", "farewell_detected", "_assistant_turns"):
            self.assertIn(phrase, source, f"attach 内缺少告别兜底要素：{phrase}")

    def test_v2_wrapup_insurance_wired_in_both_watch_loops(self) -> None:
        cv = CONSULTATION_VOICE_PY.read_text(encoding="utf-8")
        rv = (ROOT / "services/agent/realtime_voice.py").read_text(encoding="utf-8")
        self.assertIn("v2_wrapup_due", cv)
        self.assertIn("v2_wrapup_due", rv, "RealtimeController.watch 也必须带保险 1")
        self.assertIn("'v2_goal_wrapup'", rv)

    def test_adapter_payload_still_under_20kb_with_all_fixes(self) -> None:
        spec = _dual_spec()
        adapter = LiveKitGoalAdapter(
            compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor(),
            audit=lambda n, p: None, channel="l3_sip_phone", debounce_seconds=0.01,
        )

        async def _run():
            await adapter.aclose()

        asyncio.run(_run())
        # aclose 幂等 + 载荷护栏（M8 语义保持）
        audits: list[tuple[str, dict]] = []
        adapter2 = LiveKitGoalAdapter(
            compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor(),
            audit=lambda n, p: audits.append((n, p)), channel="l3_sip_phone", debounce_seconds=0.01,
        )

        async def _run2():
            await adapter2.aclose()
            await adapter2.aclose()

        asyncio.run(_run2())
        results = [n for n, _ in audits if n == "v2_call_result"]
        self.assertEqual(results, ["v2_call_result"])
        self.assertLess(len(json.dumps(audits[0][1], ensure_ascii=False)), 20 * 1024)


class M9EOpeningIdentityTests(unittest.TestCase):
    """M9-E：开场先核实身份；打错号立即 REJECTED → hard_hangup（2s 自动挂断链路）。"""

    def test_opening_verifies_supplier_identity(self) -> None:
        spec = _dual_spec()
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("大白话开场", prompt)
        self.assertIn("请问你们这边工作站出租吗", prompt)
        self.assertIn("严禁从头重念开场白", prompt)
        # 非工作站场景不硬编码「工作站」
        other = parse_requirement_universal("铝合金CNC精密零件加工打样报价", mode="offline")
        other_prompt = build_agent_b_system_prompt(compile_call_tasks(other.spec)[0])
        self.assertNotIn("想咨询下企业工作站租赁", other_prompt)

    def test_wrong_number_yields_rejected_and_hard_hangup(self) -> None:
        spec = _dual_spec()
        core = PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())

        async def _run():
            core.apply_instant_turn("你打错了，这不是那家公司，我的私人号码。", remaining_seconds=180)
            return await core.extract_and_reduce()

        changed = asyncio.run(_run())
        self.assertGreaterEqual(changed, 1, "打错号必须被识别")
        self.assertTrue(core.ledger.rejected, "CALL_REJECTED 必须置 rejected")
        directive = core.next_directive(remaining_seconds=180)
        self.assertEqual(directive.action, "hard_hangup", "Tier 0 立即 hard_hangup")
        # 挂断话术为纯道歉（watch 保险 1 分支）
        voice = (ROOT / "services/agent/consultation_voice.py").read_text(encoding="utf-8")
        self.assertIn("不好意思打扰您了，祝您工作顺利，再见", voice)
        self.assertIn("hard_hangup", voice)

    def test_wrong_number_wording_variants(self) -> None:
        led = _dual_ledger()
        for line in ("打错了", "不是这家公司", "这是私人号码", "我们不做这个"):
            StateReducer.apply_batch(
                led,
                [GoalEvent(event_type=GoalEventType.CALL_REJECTED, turn_id=1, offer_id="supplier",
                           is_wrong_number=True, evidence=line)],
            )
        self.assertTrue(led.rejected)


class M9DTtsNormalizeTests(unittest.TestCase):
    def test_gpu_models_spoken_digit_by_digit(self) -> None:
        self.assertEqual(normalize_for_tts("给您配 RTX 4090 的机器"), "给您配 四零九零 的机器")
        self.assertEqual(normalize_for_tts("低配 4070，高配 RTX 5090"), "低配 四零七零，高配 五零九零")
        self.assertEqual(normalize_for_tts("4080 和 5080 都有"), "四零八零 和 五零八零 都有")
        self.assertEqual(normalize_for_tts("3090 和 3080 也能租"), "三零九零 和 三零八零 也能租")

    def test_standalone_gpu_after_rent_verb_is_spoken(self) -> None:
        # 实听复盘：开场白「想租几台带 4070 和 4090 的」曾因裸「租」命中价格守卫导致 4070 漏转
        opening = "你好，请问你们这边工作站出租吗？我们想租几台带 4070 和 4090 的，能做吗？"
        self.assertEqual(
            normalize_for_tts(opening),
            "你好，请问你们这边工作站出租吗？我们想租几台带 四零七零 和 四零九零 的，能做吗？",
        )
        self.assertEqual(
            normalize_for_tts("想租一台 3090 和两台 4070"),
            "想租一台 三零九零 和两台 四零七零",
        )
        self.assertEqual(
            normalize_for_tts("月租 4070 的机器多少钱"),
            "月租 四零七零 的机器多少钱",
        )

    def test_letter_models_spoken(self) -> None:
        self.assertEqual(normalize_for_tts("A6000 也行"), "A六千 也行")
        self.assertEqual(normalize_for_tts("H100 / A100 都可以"), "H一百 / A一百 都可以")

    def test_units_and_brands_spoken(self) -> None:
        self.assertEqual(normalize_for_tts("128G 内存 4TB 固态"), "128G 内存 4T 固态")
        self.assertEqual(normalize_for_tts("H3C 的 Xeon 机器"), "华三 的 至强 机器")

    def test_price_amounts_never_rewritten(self) -> None:
        self.assertEqual(normalize_for_tts("月租 1100 元、半年 1950 元"), "月租 1100 元、半年 1950 元")
        self.assertEqual(normalize_for_tts("低配月租1100，签半年1000"), "低配月租1100，签半年1000")
        self.assertEqual(normalize_for_tts("押金 300 元"), "押金 300 元")
        self.assertEqual(normalize_for_tts("4090报价2100一个月"), "四零九零报价2100一个月")
        self.assertEqual(normalize_for_tts("月租 4090 元"), "月租 4090 元")
        self.assertEqual(normalize_for_tts("月租4080"), "月租4080")


class M9DPromptRulesTests(unittest.TestCase):
    def test_wechat_anti_repeat_and_once_only(self) -> None:
        spec = _dual_spec()
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("禁止机械背整句", prompt)
        self.assertIn("微信口径说超过 1 次", prompt)
        self.assertIn("把配置单发我就行", prompt)
        self.assertIn("严禁重复索要已经报过的价格/现货", prompt)

    def test_off_card_tech_details_hard_redline(self) -> None:
        spec = _dual_spec()
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("技术细节硬红线", prompt)
        for keyword in ("预装软件", "CUDA", "操作系统", "机房电源", "机架"):
            self.assertIn(keyword, prompt)
        self.assertIn("这个我跟技术同事确认后再回您", prompt)
        self.assertIn("我们有现成镜像", prompt)  # 明确点名禁止此类编造

    def test_misheard_and_spoken_gpu_tier_style_rules(self) -> None:
        spec = _dual_spec()
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("没听清", prompt)
        self.assertIn("别说『好，我记一下』", prompt)
        self.assertIn("4070 的", prompt)
        self.assertIn("4090 的", prompt)


if __name__ == "__main__":
    unittest.main()
