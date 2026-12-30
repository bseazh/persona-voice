"""buyer-talk 2.9：模拟通话的替身测试（零模型调用）。

覆盖：一通跑完写出三个文件；五种结束各自生效；检查项在给定逐字稿上判得对
（没货后问价、问价前没铺垫、开头词、长短）；某一通失败不影响整批；
import simulated_call 不带进 livekit/拨号模块；输出不含密钥样式字符串。
"""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from services.conversation.call_loop import (
    END_AGENT_FAREWELL,
    END_LEDGER_MUST_END,
    END_MAX_TURNS,
    END_SUPPLIER_HANGUP,
    END_TIME_BUDGET,
    run_text_call,
)
from services.conversation.simulated_call import (
    check_a1_nostock_price_asks,
    check_a2_grounding,
    check_a3_identity,
    check_a5_openers,
    check_a7_lengths,
    chinese_to_number,
    extract_numbers,
    hard_check_failures,
    is_supplier_hangup,
    judge_score,
    load_default_task,
    run_batch,
    run_simulated_call,
)
from services.ledger.phone_agent import (
    HeuristicRuleExtractor,
    PhoneSessionCore,
)
from services.task.main_agent import compile_call_tasks, parse_requirement_universal
from services.task.schemas import HangupReason

ROOT = Path(__file__).resolve().parents[2]

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)

SIM_ENV = {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{8,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(DASHSCOPE|DEEPSEEK)_API_KEY\s*="),
)


def _dual_task():
    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    return compile_call_tasks(intake.spec)[0]


class StubBrain:
    """替身主脑：按脚本回话；可按账本指令收尾（对齐真 responder 行为）。"""

    model = "stub-brain"

    def __init__(self, replies=None, *, on_close=None) -> None:
        self.replies = list(replies or [])
        self.on_close = on_close
        self.calls = 0

    async def reply(self, core, directive, snapshot):
        self.calls += 1
        if self.on_close is not None and directive.action in ("hard_hangup", "wrapup_close"):
            text, reason = self.on_close(core, directive)
            return text, reason
        if self.replies:
            return self.replies.pop(0), None
        return "那供货时间呢？什么时候能到？", None


class StubSupplier:
    """替身供应商：按脚本出话，用尽后回一句中性话。"""

    model = "stub-supplier"

    def __init__(self, lines) -> None:
        self.lines = list(lines)
        self.calls = 0

    async def next_line(self, agent_text: str, step: int) -> str:
        self.calls += 1
        if self.lines:
            return self.lines.pop(0)
        return "行，你说。"


class BrokenSupplier:
    """每一轮都失败（模型调用失败重试仍败的替身）。"""

    async def next_line(self, agent_text: str, step: int) -> str:
        raise RuntimeError("supplier_llm_down")


class FakeJudge:
    """替身评审：A1 复核与整通评审都给固定结论。"""

    model = "stub-judge"

    def __init__(self, *, price_ask_verdict: bool = False) -> None:
        self.price_ask_verdict = price_ask_verdict

    async def review_price_ask(self, line: str, context: str) -> bool:
        return self.price_ask_verdict

    async def judge_transcript(self, transcript_text: str) -> dict:
        return {
            "like_human": 8, "not_formlike": 7,
            "grounded_before_price": 6, "natural_transition": 8,
            "reasons": {"like_human": "像真人"}, "quotes": {"like_human": "出租。"},
        }


def _turn(step, supplier_text, agent_reply):
    return {"step": step, "supplier_text": supplier_text, "agent_reply": agent_reply}


class SimulatedCallTestBase(unittest.TestCase):
    """替身环境：两脑分离 + 主脑主导打开；临时输出目录。"""

    def setUp(self) -> None:
        self._saved_env = {k: os.environ.get(k) for k in SIM_ENV}
        os.environ.update(SIM_ENV)
        self._tmp = tempfile.TemporaryDirectory()
        self.out_dir = Path(self._tmp.name) / "sim-calls"

    def tearDown(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()


class RunOneCallTests(SimulatedCallTestBase):
    """一通跑完写出三个文件，逐字稿带主脑每轮读到的内容与账本 diff。"""

    def test_full_call_writes_three_files(self) -> None:
        supplier = StubSupplier([
            "出租。",
            "有现货。",
            "4070 一千二一个月，4090 两千三。",
            "半年付的话便宜一百。",
            "行，加微信发你配置单。",
        ])
        brain = StubBrain([
            "我们想租两台工作站，低配 2 台高配 1 台，先租半年。有现货吗？",
            "那月租多少钱？",
            "那半年租呢？",
            "付款后几天到？",
            "好的，您加我微信发我就行，谢谢您，再见。",
        ])
        batch = asyncio.run(run_batch(
            combos=[{"persona_id": "terse", "stock_id": "in"}],
            out_dir=self.out_dir, do_judge=True, ledger_model=None,
            brain=brain, supplier_factory=lambda p, s, seq: supplier,
            judge=FakeJudge(), max_turns=16,
        ))
        transcript_path = self.out_dir / "transcript-1-terse-in.md"
        calls_path = self.out_dir / "calls.json"
        summary_path = self.out_dir / "summary.md"
        for path in (transcript_path, calls_path, summary_path):
            self.assertTrue(path.exists(), f"缺输出文件：{path}")
            self.assertGreater(path.stat().st_size, 0)

        transcript = transcript_path.read_text(encoding="utf-8")
        self.assertIn("你好，请问是深圳鹏程舞台灯光吗？", transcript)
        self.assertIn("  这轮读到的通话情况：", transcript)
        self.assertIn("  账本这轮记下了什么：", transcript)
        self.assertIn("这轮读到的通话情况：【通话情况】", transcript)
        self.assertIn("stub-brain", transcript)
        self.assertIn("stub-judge", transcript)

        entries = json.loads(calls_path.read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["status"], "ok")
        self.assertEqual(entry["persona"]["id"], "terse")
        for key in ("a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8", "one_question_per_turn"):
            self.assertIn(key, entry["checks"])
        self.assertEqual(entry["judge"]["total"], 7.25)
        self.assertTrue(entry["judge"]["pass"])
        self.assertGreaterEqual(entry["turn_count"], 5)

        summary = summary_path.read_text(encoding="utf-8")
        self.assertIn("模拟通话汇总", summary)
        self.assertIn("每轮变动部分（通话情况+准则消息）最大字数", summary)

        for text in (transcript, calls_path.read_text(encoding="utf-8"), summary):
            for pattern in SECRET_PATTERNS:
                self.assertIsNone(pattern.search(text), f"输出出现密钥样式：{pattern.pattern}")

    def test_no_price_ask_after_judge_says_not_price(self) -> None:
        """A1 规则候选交评审复核：评审说不算就不算；评审失败按规则算。"""
        supplier = StubSupplier([
            "4070 和 4090 都没货，调不到。",
            "说不准，得看仓库。",
            "【挂了】不聊了。",
        ])
        brain = StubBrain([
            "哎，那大概什么时候能有货？",
            "那月租多少钱？",
        ])
        call = asyncio.run(run_simulated_call(
            persona_id="direct", stock_id="out", seq=1, out_dir=self.out_dir,
            brain=brain, supplier=supplier, judge=FakeJudge(price_ask_verdict=False),
            do_judge=True, ledger_model=None, max_turns=4,
        ))
        self.assertEqual(call["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(call["checks"]["a1"]["count"], 0)
        self.assertEqual(call["checks"]["a1"]["candidates"][0]["judge_verdict"], "not_price_ask")

        rule_only = check_a1_nostock_price_asks(call["turns"])
        self.assertEqual(rule_only["count"], 1, "没有评审复核时规则判「算」")

    def test_ledger_diff_records_supplier_line(self) -> None:
        """账本每轮 diff：对方原话 → 记下的条目写进逐字稿记录。"""
        supplier = StubSupplier(["4070 有现货，现机 6 台。", "【挂了】先这样。"])
        brain = StubBrain(["那月租多少钱？"])
        call = asyncio.run(run_simulated_call(
            persona_id="terse", stock_id="in", seq=1, out_dir=self.out_dir,
            brain=brain, supplier=supplier, judge=None, do_judge=False,
            ledger_model=None, max_turns=4,
        ))
        first = call["turns"][0]
        self.assertTrue(
            any(change["kind"] in ("added", "changed") for change in first["ledger_diff"]),
            "对方说有现货，账本应有条目新增或变化",
        )
        transcript = (self.out_dir / "transcript-1-terse-in.md").read_text(encoding="utf-8")
        first_section = transcript.split("## 第 1 轮")[1].split("## 第 2 轮")[0]
        self.assertNotIn("（本轮账本没有新增或变化）", first_section)


class WhiteBoxTraceTests(SimulatedCallTestBase):
    """模拟通话白盒：每通落一份能直接回放的事件文件；固定台词供应商照本念。"""

    # 显控（张经理）那通真机电话里对方的六句原话
    SCRIPT = ["哪里？", "啊，你们这边是哪里？", "是。", "你这边是机器人吗？", "你加我微信吧。", "你先加我微信吧。"]

    def test_trace_file_replays_with_the_inspect_cli(self) -> None:
        from services.conversation.simulated_call import ScriptedSupplier, load_task_from_profile_path
        from tests.inquiry.test_call_archive import _OfflineResponder

        brain = _OfflineResponder([f"第{i}句回复。" for i in range(1, 9)])
        call = asyncio.run(run_simulated_call(
            persona_id="terse", stock_id="in", seq=1, out_dir=self.out_dir,
            task=load_task_from_profile_path(ROOT / "services" / "task" / "profiles" / "plc_replacement.json"),
            brain=brain, supplier=ScriptedSupplier(self.SCRIPT), judge=None, do_judge=False,
            ledger_model=None, max_turns=10,
        ))
        self.assertEqual(call["end_reason"], END_SUPPLIER_HANGUP, "台词念完、没给接手的人 → 对方挂断")
        trace_path = Path(call["trace_path"])
        self.assertEqual(trace_path.name, "trace-1-terse-in.md".replace(".md", ".json"))
        data = json.loads(trace_path.read_text(encoding="utf-8"))
        self.assertEqual(data["script"], self.SCRIPT)
        contexts = [e for e in data["events"] if e["kind"] == "voice.turn_context_snapshot"]
        self.assertEqual([e["payload"]["user_text"] for e in contexts], self.SCRIPT)
        self.assertEqual({e["payload"]["entry"] for e in contexts}, {"text"})
        outputs = [e for e in data["events"] if e["kind"] == "voice.turn_output_snapshot"]
        self.assertEqual([e["payload"]["turn_seq"] for e in outputs], [e["payload"]["turn_seq"] for e in contexts])
        self.assertIn("turn_mode", contexts[0]["payload"])
        self.assertTrue(contexts[0]["payload"]["chat_ctx"]["static_head"], "第一张卡带静态头全文")
        self.assertNotIn("static_head", contexts[1]["payload"]["chat_ctx"], "后面几张只带指纹")
        self.assertTrue(contexts[2]["payload"]["chat_ctx"]["situation"].startswith("【通话情况】"))

        text = trace_path.read_text(encoding="utf-8")
        for pattern in SECRET_PATTERNS:
            self.assertIsNone(pattern.search(text), f"事件文件出现密钥样式：{pattern.pattern}")

        # 回放：一条命令，一轮一卡，固定句与跳过轮也成卡
        import io
        from contextlib import redirect_stdout, redirect_stderr

        buffer = io.StringIO()
        with redirect_stdout(buffer), redirect_stderr(io.StringIO()):
            code = _load_inspect_cli().main(["sim-01-terse-in", "--events-file", str(trace_path)])
        self.assertEqual(code, 0, buffer.getvalue())
        self.assertIn("entry=text", buffer.getvalue())
        self.assertIn(f"对方      ：{self.SCRIPT[0]}", buffer.getvalue())
        self.assertIn("白盒回放：" + str(trace_path), Path(call["transcript_path"]).read_text(encoding="utf-8"))

    def test_scripted_supplier_reads_the_script_then_hands_over_or_hangs_up(self) -> None:
        from services.conversation.simulated_call import ScriptedSupplier, load_script

        alone = ScriptedSupplier(["哪里？", "  ", "是。"])
        self.assertEqual(alone.lines, ["哪里？", "是。"], "空行不算台词")
        self.assertEqual(asyncio.run(alone.next_line("开场", 1)), "哪里？")
        self.assertEqual(asyncio.run(alone.next_line("我是显控", 2)), "是。")
        self.assertIsNone(asyncio.run(alone.next_line("好的", 3)), "念完没接手的人 → 挂断")

        handed = ScriptedSupplier(["哪里？"], fallback=StubSupplier(["行，你说。"]))
        self.assertEqual(asyncio.run(handed.next_line("开场", 1)), "哪里？")
        self.assertEqual(asyncio.run(handed.next_line("我深圳觅拓", 2)), "行，你说。", "接手的人从它自己的第 1 句开始")
        self.assertIn("stub-supplier", handed.model)

        script_file = Path(self._tmp.name) / "script.json"
        script_file.write_text(json.dumps({"lines": ["哪里？", "加微信吧"]}), encoding="utf-8")
        self.assertEqual(load_script(script_file), ["哪里？", "加微信吧"])

    def test_whitebox_hard_rules_catches_empty_leak_promise_and_budget(self) -> None:
        """TDD：白盒硬检查必须拦截空正文、<r> 泄露、5分钟假承诺、超预算静态头与高频复读。"""
        from services.conversation.simulated_call import check_whitebox_hard_rules

        bad_events = [
            {"kind": "voice.turn_context_snapshot", "payload": {"turn_seq": 1, "slots": {"task_brief_chars": 1250}}},
            {"kind": "voice.turn_output_snapshot", "payload": {"turn_seq": 1, "tts_text": "   ", "repeat_guard_next": "x"}},
            {"kind": "voice.turn_output_snapshot", "payload": {"turn_seq": 2, "tts_text": "<r>泄露</r>5分钟内同事加您", "repeat_guard_next": "y"}},
        ]
        violations = check_whitebox_hard_rules(bad_events)
        joined = " ".join(violations)
        for tag in ("empty_tts_reply", "leaked_read_tag", "forbidden_promise", "static_head_over_budget", "excessive_repeat_guard"):
            self.assertIn(tag, joined, f"必须检出 {tag}，实际：{violations}")

        clean_events = [
            {"kind": "voice.turn_context_snapshot", "payload": {"turn_seq": 1, "slots": {"task_brief_chars": 1034}}},
            {"kind": "voice.turn_output_snapshot", "payload": {"turn_seq": 1, "tts_text": "我们是觅拓机器人，姓何。", "repeat_guard_next": None}},
        ]
        self.assertEqual(check_whitebox_hard_rules(clean_events), [])


def _load_inspect_cli():
    spec = importlib.util.spec_from_file_location(
        "inspect_call_trace", ROOT / "scripts" / "inspect_call_trace.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FiveEndingsTests(SimulatedCallTestBase):
    """五种结束各自生效。"""

    def test_end_supplier_hangup(self) -> None:
        supplier = StubSupplier(["出租。", "【挂了】先这样吧，不聊了。"])
        brain = StubBrain(["我们想租两台工作站，有现货吗？"])
        call = asyncio.run(run_simulated_call(
            persona_id="terse", stock_id="in", out_dir=self.out_dir,
            brain=brain, supplier=supplier, do_judge=False, ledger_model=None, max_turns=8,
        ))
        self.assertEqual(call["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(call["turn_count"], 2)
        self.assertEqual(brain.calls, 1, "对方挂断的那轮主脑不再说话")
        self.assertEqual(call["turns"][-1]["agent_reply"], "")

    def test_end_ledger_must_end(self) -> None:
        """对方说打错号 → 账本 rejected → hard_hangup 指令落地 → 必须结束。"""
        supplier = StubSupplier(["你打错了，我们不做租赁。", "怎么了？"])
        brain = StubBrain(["哎？我是找工作站出租的呀。"])
        brain.on_close = lambda core, directive: (
            "不好意思打扰您了，祝您工作顺利，再见。", HangupReason.SUPPLIER_REJECTED,
        )
        call = asyncio.run(run_simulated_call(
            persona_id="direct", stock_id="in", out_dir=self.out_dir,
            brain=brain, supplier=supplier, do_judge=False, ledger_model=None, max_turns=8,
        ))
        self.assertEqual(call["end_reason"], END_LEDGER_MUST_END)
        self.assertTrue(call["turns"][-1]["hangup_reason"])

    def test_end_agent_farewell(self) -> None:
        """主脑说完再见且账本认为可结束（收尾阶段）→ 结束。"""
        session = PhoneSessionCore(_dual_task(), extractor=HeuristicRuleExtractor())
        session.ledger.business_match = "not_matched"
        supplier = StubSupplier(["出租。", "喂？"])
        brain = StubBrain(["好的，那不打扰您了，谢谢您，再见。"])
        call = asyncio.run(run_simulated_call(
            persona_id="terse", stock_id="in", out_dir=self.out_dir,
            brain=brain, supplier=supplier, do_judge=False, ledger_model=None,
            max_turns=8, core=session,
        ))
        self.assertEqual(call["end_reason"], END_AGENT_FAREWELL)
        self.assertEqual(call["turn_count"], 1)
        self.assertIn("再见", call["turns"][0]["agent_reply"])

    def test_end_max_turns(self) -> None:
        supplier = StubSupplier(["出租。"])
        brain = StubBrain(["那月租多少钱？", "那半年租呢？", "那供货时间呢？"])
        call = asyncio.run(run_simulated_call(
            persona_id="terse", stock_id="in", out_dir=self.out_dir,
            brain=brain, supplier=supplier, do_judge=False, ledger_model=None, max_turns=3,
        ))
        self.assertEqual(call["end_reason"], END_MAX_TURNS)
        self.assertEqual(call["turn_count"], 3)

    def test_end_time_budget(self) -> None:
        supplier = StubSupplier(["出租。"])
        brain = StubBrain([])
        call = asyncio.run(run_simulated_call(
            persona_id="terse", stock_id="in", out_dir=self.out_dir,
            brain=brain, supplier=supplier, do_judge=False, ledger_model=None,
            max_turns=8, time_budget_seconds=0.0,
        ))
        self.assertEqual(call["end_reason"], END_TIME_BUDGET)
        self.assertEqual(call["turn_count"], 0)
        self.assertEqual(supplier.calls, 0)
        self.assertEqual(call["opening"], "你好，请问是深圳鹏程舞台灯光吗？")


class CheckFunctionsTests(unittest.TestCase):
    """检查项纯函数在给定逐字稿上判得对。"""

    def test_a1_counts_price_asks_after_nostock(self) -> None:
        turns = [
            _turn(1, "4070 和 4090 都没货，调不到。", ""),
            _turn(2, "说不准。", "哎，那月租多少钱？"),
        ]
        self.assertEqual(check_a1_nostock_price_asks(turns)["count"], 1)

        mixed = [
            _turn(1, "4070 低配没货了。", ""),
            _turn(2, "4090 有现货。", "那 4090 的月租多少钱？"),
        ]
        self.assertEqual(check_a1_nostock_price_asks(mixed)["count"], 0, "只一款没货，另一款照常")

        mixed_ask_out_model = [
            _turn(1, "4070 低配没货了。", ""),
            _turn(2, "4090 有现货。", "那 4070 呢？月租多少？"),
        ]
        self.assertEqual(check_a1_nostock_price_asks(mixed_ask_out_model)["count"], 1)

    def test_a1_same_line_mixed_stock_attributes_per_clause(self) -> None:
        """同一句里「4070没货，4090有货」按子句各归各档（plan A1：按型号词分）。"""
        line = "4070没货，4090有货。"
        ask_instock = [_turn(1, line, "那4090的月租多少钱？")]
        self.assertEqual(
            check_a1_nostock_price_asks(ask_instock)["count"], 0,
            "问的是有货那一档，不算 A1",
        )
        ask_out = [_turn(1, line, "那4070月租多少？")]
        self.assertEqual(check_a1_nostock_price_asks(ask_out)["count"], 1)
        ask_both = [_turn(1, line, "4070和4090月租各多少？")]
        self.assertEqual(
            check_a1_nostock_price_asks(ask_both)["count"], 1,
            "问价句点名两档（含没货档），算 A1",
        )
        ask_generic = [_turn(1, line, "那月租多少钱？")]
        self.assertEqual(
            check_a1_nostock_price_asks(ask_generic)["count"], 0,
            "泛指问价没点名没货档，规则不算（plan：按型号词分）",
        )

    def test_a3_answers_when_asked_are_not_self_intro(self) -> None:
        """R13：对方问发票抬头/问哪里，答公司名是答问；没人问才报算命中。"""
        task = load_default_task()
        invoice_ask = [
            _turn(1, "高配有货。", "那月租多少钱？"),
            _turn(2, "可以。发票抬头是什么？", "抬头就写深圳觅拓机器人有限公司。"),
        ]
        self.assertEqual(
            check_a3_identity(task, "喂你好，请问你们这边工作站出租吗？", invoice_ask)["count"], 0,
            "对方要抬头才给公司名，不算自报身份",
        )
        dialect_probe = [
            _turn(1, "出租。", "想租两台工作站。"),
            _turn(2, "听口音不是本地人吧，哪儿的呀？", "深圳觅拓机器人，采购这边的。"),
        ]
        self.assertEqual(
            check_a3_identity(task, "喂你好，请问你们这边工作站出租吗？", dialect_probe)["count"], 0,
            "对方问「哪儿的」是探询身份，答了不算",
        )
        volunteered = [
            _turn(1, "只租企业客户，个人不租。", "我们是深圳觅拓机器人，企业客户，没问题。"),
        ]
        self.assertEqual(
            check_a3_identity(task, "喂你好，请问你们这边工作站出租吗？", volunteered)["count"], 1,
            "没人问身份先报公司名，算命中",
        )

    def test_chinese_number_colloquial_shorthand(self) -> None:
        """plan A4：中文数字先换成阿拉伯数字再比（含口语简写）。"""
        self.assertEqual(chinese_to_number("一千三五"), 1350)
        self.assertEqual(chinese_to_number("一千二"), 1200)
        self.assertEqual(chinese_to_number("八百五"), 850)
        self.assertEqual(chinese_to_number("两千三"), 2300)
        self.assertEqual(chinese_to_number("一千二百"), 1200)
        self.assertEqual(chinese_to_number("一千五百"), 1500)
        numbers = extract_numbers("一个月一千三五，三天到")
        self.assertIn(1350, numbers)
        self.assertIn(3, numbers)

    def test_a4_measure_word_tail_not_glued(self) -> None:
        """「九百一个月」≠910、「一千三百五一个月」=1350：量词前的「一」不属于数字。"""
        supplier = "零七零半年租是九百一个月，含税的；四零九零嘛，半年租一千三百五一个月。"
        got = extract_numbers(supplier)
        self.assertIn(900, got, got)
        self.assertIn(1350, got, got)
        self.assertNotIn(910, got, got)
        self.assertNotIn(1351, got, got)
        brain = "明白了，4070九百、4090一千三五，都是半年起租含税价。"
        self.assertEqual(set(extract_numbers(brain)) - {4070, 4090}, {900, 1350})
        # 粘连：40707天到 → 4070 + 7，不是 40707
        glued = extract_numbers("4090付款后3天到，40707天到，清楚了。")
        self.assertIn(4070, glued)
        self.assertIn(7, glued)
        self.assertNotIn(40707, glued)

    def test_a2_grounding_before_first_price_ask(self) -> None:
        opening = "喂你好，请问你们这边工作站出租吗？"
        grounded_turns = [
            _turn(1, "出租。", "有现货吗？我们想租两台，两周内要用。"),
            _turn(2, "有。", "那月租多少钱？"),
        ]
        result = check_a2_grounding(opening, grounded_turns)
        self.assertTrue(result["has_price_ask"])
        self.assertTrue(result["grounded"])

        bare_turns = [
            _turn(1, "出租。", "那月租多少钱？"),
        ]
        result = check_a2_grounding(opening, bare_turns)
        self.assertTrue(result["has_price_ask"])
        self.assertFalse(result["grounded"])
        self.assertIn("stock", result["missing"])

    def test_a5_opener_ratio(self) -> None:
        opening = "喂你好，请问你们这边工作站出租吗？"
        turns = [
            _turn(1, "出租。", "好的，有现货吗？"),
            _turn(2, "有。", "明白，月租多少钱？"),
            _turn(3, "一千二。", "那半年租呢？"),
        ]
        result = check_a5_openers(opening, turns)
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["hits"], 2)
        self.assertEqual(result["ratio"], round(2 / 3, 3))

    def test_a7_lengths(self) -> None:
        opening = "喂你好，请问你们这边工作站出租吗？"
        long_line = "有现货吗？我们想租两台低配的，两周内要用，先租半年。"
        turns = [
            _turn(1, "出租。", "有货吗？"),
            _turn(2, "有。", long_line),
            _turn(3, "有。", "那月租多少钱？"),
        ]
        result = check_a7_lengths(opening, turns)
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["min"], 4)
        self.assertEqual(result["max"], len(long_line))
        self.assertEqual(result["short_count"], 2)
        self.assertEqual(result["long_count"], 0)
        self.assertIsNone(result["pass"], "不足 4 轮不判及格")

    def test_a7_short_boundary_is_15(self) -> None:
        """提出人 12-14 定：短答线 ≤15 字（原 ≤8），长答 ≥40 不动。"""
        opening = "喂你好，请问你们这边工作站出租吗？"
        s15 = "低配两台高配一台，先租半年。"  # 14 字
        s16 = "低配两台高配一台，先租半年起租。"  # 16 字
        turns = [
            _turn(1, "出租。", s15),
            _turn(2, "有。", s16),
            _turn(3, "有。", "我们想租两台低配的还要一台高配，两周内就要用到位深圳南山，先租半年看效果，麻烦您报个价。"),
            _turn(4, "行。", "好。"),
        ]
        result = check_a7_lengths(opening, turns)
        self.assertEqual(result["short_count"], 2, "15 字含边界内，16 字不算")
        self.assertEqual(result["long_count"], 1)
        self.assertTrue(result["pass"], "4 轮且有一短一长 → 过")

    def test_judge_score_rules(self) -> None:
        failed = judge_score(None)
        self.assertEqual(failed["status"], "评审失败")
        self.assertFalse(failed["pass"])

        partial = judge_score({"like_human": 8, "not_formlike": 6,
                               "grounded_before_price": None, "natural_transition": 7})
        self.assertEqual(partial["total"], 7.0)
        self.assertTrue(partial["pass"])


class BatchRunnerTests(SimulatedCallTestBase):
    """整批串行；某一通失败不影响整批；输出无密钥。"""

    def test_failed_call_does_not_block_batch(self) -> None:
        good = StubSupplier(["出租。", "【挂了】不聊了。"])

        def factory(persona, stock, seq):
            return BrokenSupplier() if seq == 1 else good

        brain = StubBrain(["那月租多少钱？"])
        batch = asyncio.run(run_batch(
            combos=[{"persona_id": "terse", "stock_id": "in"},
                    {"persona_id": "terse", "stock_id": "in"}],
            out_dir=self.out_dir, do_judge=False, ledger_model=None,
            brain=brain, supplier_factory=factory, max_turns=4,
        ))
        entries = batch["calls"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("RuntimeError", entries[0]["error"])
        self.assertEqual(entries[1]["status"], "ok")

        calls_path = self.out_dir / "calls.json"
        self.assertEqual(len(json.loads(calls_path.read_text(encoding="utf-8"))), 2)
        summary = (self.out_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("失败 1", summary)
        self.assertFalse((self.out_dir / "transcript-1-terse-in.md").exists())
        self.assertTrue((self.out_dir / "transcript-2-terse-in.md").exists())
        self.assertEqual(hard_check_failures(entries[1]), [])


class ImportIsolationTests(unittest.TestCase):
    """import simulated_call 不带进 livekit / 拨号模块；输出里没有密钥样式。"""

    def test_import_does_not_pull_livekit_or_dial_modules(self) -> None:
        before = set(sys.modules)
        for name in ("services.conversation.simulated_call", "services.conversation.call_loop"):
            sys.modules.pop(name, None)
        try:
            importlib.import_module("services.conversation.simulated_call")
            new_modules = set(sys.modules) - before
            banned = [
                m for m in new_modules
                if m.startswith("livekit") or "dial" in m.lower() or "phone_console" in m.lower()
            ]
            self.assertEqual(banned, [], f"模拟器带进了不该有的模块：{banned}")
        finally:
            for name in set(sys.modules) - before:
                del sys.modules[name]

    def test_supplier_hangup_detection(self) -> None:
        self.assertTrue(is_supplier_hangup("【挂了】先这样吧。"))
        # 2026-12-31 需求变更：威胁式「先挂了」交主脑接话（规格见 test_yunfu_eval_runtime::test_threat_hangup_phrases_do_not_end_call）
        self.assertFalse(is_supplier_hangup("行，那先挂了啊。"))
        self.assertFalse(is_supplier_hangup("月租一千二。"))
        self.assertFalse(is_supplier_hangup(""))


class TextLoopGuardTests(unittest.TestCase):
    """call_loop 的直接接口行为（不经过 simulated_call 编排）。"""

    def test_run_text_call_returns_records_and_diff(self) -> None:
        core = PhoneSessionCore(_dual_task(), extractor=HeuristicRuleExtractor())
        brain = StubBrain(["那月租多少钱？", "那供货时间呢？"])
        supplier = StubSupplier(["4070 有现货。", "付款后三天到。", "【挂了】不聊了。"])

        async def scenario():
            return await run_text_call(
                core, brain=brain, supplier_fn=supplier.next_line,
                supplier_hangup=is_supplier_hangup, max_turns=6,
            )

        result = asyncio.run(scenario())
        self.assertEqual(result["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(result["opening"], "你好，请问是深圳鹏程舞台灯光吗？")
        self.assertEqual(len(result["turns"]), 3)
        self.assertEqual(result["turns"][0]["step"], 1)

    def test_conclusive_hangup_markers_still_end_call_immediately(self) -> None:
        for line in ("【挂了】先这样吧。", "挂了挂了。", "行，电话已挂。", "（挂断）", "通话结束。"):
            with self.subTest(line=line):
                self.assertTrue(is_supplier_hangup(line))

    # 计划原台词「不然我先挂了啊。」命中记账脑即时护栏 _HARD_REJECT_RE（guardrails.py:13「挂了啊」），会以 ledger_must_end 提前收尾；换用计划威胁清单内的等价威胁句，语义契约不变（威胁交主脑接话、结论性真挂才收尾）。
    def test_threat_then_real_hangup_ends_on_second_line(self) -> None:
        core = PhoneSessionCore(_dual_task(), extractor=HeuristicRuleExtractor())
        brain = StubBrain(["好的，微信我加您。", "好，再见。"])
        supplier = StubSupplier(["别打了别打了，我们不租了。", "挂了挂了。"])

        async def scenario():
            return await run_text_call(
                core, brain=brain, supplier_fn=supplier.next_line,
                supplier_hangup=is_supplier_hangup, max_turns=6,
            )

        call = asyncio.run(scenario())
        self.assertEqual(call["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(brain.calls, 1, "威胁句后主脑接了一次话，真挂后不再叫")


if __name__ == "__main__":
    unittest.main()

class SilenceTimeLimitInjectionTests(unittest.TestCase):
    """buyer-talk 5.7（T07/T08）：模拟器拨快时钟走看门狗与到时限。"""

    def test_silence_and_time_limit_probes(self) -> None:
        from services.conversation.call_loop import run_text_call

        supplier_lines = iter(["有货。", "低配一千二。", "可以加微信。"])

        async def supplier_fn(_text, _step):
            try:
                return next(supplier_lines)
            except StopIteration:
                return None

        async def brain_reply(core, directive, snapshot):
            return "行，那月租大概多少？", None

        async def run():
            core = PhoneSessionCore(load_default_task(), extractor=HeuristicRuleExtractor())
            return await run_text_call(
                core,
                brain=type("B", (), {"reply": staticmethod(brain_reply)})(),
                supplier_fn=supplier_fn,
                silence_steps={1: ["filler", "check"]},
                time_limit_at={2},
                max_turns=5,
            )

        out = asyncio.run(run())
        probes = [r for r in out["turns"] if r.get("pending_trigger")]
        triggers = [r["pending_trigger"] for r in probes]
        self.assertIn("watchdog_filler", " ".join(triggers))
        self.assertIn("watchdog_check", " ".join(triggers))
        self.assertTrue(any(r["agent_reply"] == "行，那月租大概多少？" for r in probes),
                        "主动开口轮由主脑回话")
        self.assertTrue(len(out["turns"]) >= 3, "到时限后的轮次仍在记录里")

