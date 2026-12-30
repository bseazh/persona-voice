"""云蝠基准 Task 4：纯文字合成打断钩子与现象事件卡动态对手（零模型调用替身测试）。

- ``call_loop._truncate_interrupted_reply``：截断上一轮 agent 回复的边界
  （正常长度 / 极短 / 已带标记 / 无标点 / 空串）。
- ``call_loop.run_text_call``：``supplier_fn`` 返回 ``{"text", "interrupt_prev_turn"}``
  时截断历史并递增连续打断计数，让 ``TurnPolicyEngine`` 的连续打断让话机制
  （现网：``active_guideline_state`` 的 ``interrupted`` 准则状态，原 R-04 已并入
  档案 on=interrupted 准则）接得住；抢话文本照常进下一轮。
- ``simulated_call.PhenomenonOpponent``：现象事件卡驱动的动态对手——每轮把
  上一轮 agent_text 送进对话历史、解析 JSON 触发标记、纯文本优雅降级。
- 特征测试（锁定现状）：``supplier_fn`` 返回纯 str 时 ``run_text_call`` 的
  行为与改动前 HEAD 完全一致（对照改前实际输出逐字段冻结）。
"""
from __future__ import annotations

import asyncio
import os
import unittest

from services.conversation.call_loop import (
    END_SUPPLIER_HANGUP,
    run_text_call,
)
from services.conversation.rules import INTERRUPTED_TAG, TurnPolicyEngine
from services.conversation.simulated_call import is_supplier_hangup
from services.conversation.turn import active_guideline_state, plan_turn
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore

SIM_ENV = {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}

# 断点策略期望值（前半段最后一个标点后断开；无标点从中间截）。
NORMAL_REPLY = "你好，请问是优易电脑租赁吗？想问下工作站租赁的事。"
NORMAL_TRUNCATED_PREFIX = "你好，"
NO_PUNCT_REPLY = "那月租多少钱一个月"
NO_PUNCT_TRUNCATED_PREFIX = "那月租多"


def _t4_task():
    """显式供应商种子的双档工作站任务（跨测试环境确定性）。

    不用 ``load_default_task()``：compiler 的 ``FIRST_ROUND_RENTAL_SUPPLIERS``
    是模块级共享可变 ``SupplierRef``，别的测试（如 test_r8 跨行业用例）会原位
    改掉它的 name，导致默认任务供应商名随测试执行顺序漂移。这里传一份全新的
    SupplierRef，开场白等断言在任何执行顺序下都逐字稳定。
    """
    from services.task.main_agent import compile_call_tasks, load_profile
    from services.task.schemas import SupplierRef

    return compile_call_tasks(load_profile("workstation_rental_dual"), suppliers=[
        SupplierRef(supplier_id="sup_youyi", name="优易电脑租赁", phone="19221659824"),
    ])[0]


class SimEnvCase(unittest.TestCase):
    """两脑分离开关给明确值（与 test_simulated_call 同一套替身环境）。"""

    def setUp(self) -> None:
        self._saved_env = {k: os.environ.get(k) for k in SIM_ENV}
        os.environ.update(SIM_ENV)

    def tearDown(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class TruncateInterruptedReplyTests(unittest.TestCase):
    """_truncate_interrupted_reply 的截断边界（不产空串 / 不重复追加标记）。"""

    def test_normal_reply_cut_at_front_half_punctuation(self) -> None:
        from services.conversation.call_loop import _truncate_interrupted_reply

        truncated = _truncate_interrupted_reply(NORMAL_REPLY)
        self.assertTrue(truncated.startswith(NORMAL_TRUNCATED_PREFIX),
                        "正常长度在前半段标点处断开、保留前半句")
        self.assertEqual(truncated.count("（被打断"), 1, "标记只追加一次")
        self.assertTrue(truncated.endswith(INTERRUPTED_TAG))
        kept = truncated[: -len(INTERRUPTED_TAG)]
        self.assertGreaterEqual(len(kept), 2, "保底至少保留 2 字")
        self.assertTrue(NORMAL_REPLY.startswith(kept), "保留部分必须是原文前缀")
        self.assertLess(len(kept), len(NORMAL_REPLY), "必须真的截掉了后半句")

    def test_no_punct_reply_cut_at_middle(self) -> None:
        from services.conversation.call_loop import _truncate_interrupted_reply

        truncated = _truncate_interrupted_reply(NO_PUNCT_REPLY)
        self.assertTrue(truncated.startswith(NO_PUNCT_TRUNCATED_PREFIX),
                        "没有合适标点时从中间截断")
        self.assertEqual(truncated.count("（被打断"), 1)
        kept = truncated[: -len(INTERRUPTED_TAG)]
        self.assertGreaterEqual(len(kept), 2)
        self.assertLess(kept, NO_PUNCT_REPLY)

    def test_very_short_reply_keeps_whole_line_and_marks(self) -> None:
        from services.conversation.call_loop import _truncate_interrupted_reply

        for original in ("喂。", "好", "嗯"):
            truncated = _truncate_interrupted_reply(original)
            self.assertTrue(truncated, "极短回复截断后不得产出空串")
            self.assertTrue(truncated.startswith(original), "极短回复不截、整句保留")
            self.assertEqual(truncated.count("（被打断"), 1, "标记只追加一次")

    def test_already_marked_reply_is_not_truncated_again(self) -> None:
        from services.conversation.call_loop import _truncate_interrupted_reply

        marked = "你好，（被打断，后半句对方没听到）"
        self.assertEqual(_truncate_interrupted_reply(marked), marked)
        once = _truncate_interrupted_reply(NORMAL_REPLY)
        self.assertEqual(_truncate_interrupted_reply(once), once, "重复调用幂等")

    def test_empty_reply_stays_empty(self) -> None:
        from services.conversation.call_loop import _truncate_interrupted_reply

        self.assertEqual(_truncate_interrupted_reply(""), "")
        self.assertEqual(_truncate_interrupted_reply("   "), "")


class GuidelineSpyBrain:
    """替身主脑：按台本回话，并记下主脑每轮看到的准则与最近一条 agent 历史。"""

    model = "stub-brain"

    def __init__(self, replies) -> None:
        self.replies = list(replies)
        self.captured: list[dict] = []

    async def reply(self, core, directive, snapshot):
        self.captured.append({
            "guideline": getattr(core, "turn_guideline", None),
            "last_agent_history": next(
                (t for r, t in reversed(core.turns) if r == "agent"), ""
            ),
        })
        if self.replies:
            return self.replies.pop(0), None
        return "嗯，您继续说。", None


class InterruptingSupplier:
    """替身对手：第 1、2 轮抢话打断，之后挂断。"""

    model = "stub-supplier"

    def __init__(self) -> None:
        self.seen_agent_texts: list[str] = []

    async def next_line(self, agent_text: str, step: int):
        self.seen_agent_texts.append(agent_text)
        if step == 1:
            return {"text": "等一下等一下，你说啥？", "interrupt_prev_turn": True}
        if step == 2:
            return {"text": "你先说，你们要几台？", "interrupt_prev_turn": True}
        return None


class SyntheticInterruptionTests(SimEnvCase):
    """合成打断钩子：截断历史、递增连续打断计数、让话准则被触发。"""

    def test_synthetic_interruption_truncates_safely_and_increments_streak(self) -> None:
        core = PhoneSessionCore(_t4_task(), extractor=HeuristicRuleExtractor())
        brain = GuidelineSpyBrain(["那月租多少钱？", "那供货时间呢？"])
        supplier = InterruptingSupplier()

        async def scenario():
            return await run_text_call(
                core, brain=brain, supplier_fn=supplier.next_line,
                supplier_hangup=is_supplier_hangup, max_turns=6,
            )

        result = asyncio.run(scenario())

        # 打断发生了，且次数与轮次可归因。
        self.assertEqual(result["interrupt_count"], 2)
        self.assertEqual(result["interrupt_steps"], [1, 2])
        self.assertEqual(result["end_reason"], END_SUPPLIER_HANGUP)

        # 上一轮 agent 回复被截成前半句并带标记，且不重复追加。
        self.assertEqual(
            core.turns[0],
            ("agent", NORMAL_TRUNCATED_PREFIX + INTERRUPTED_TAG),
            "开场白在标点处截断并追加一次打断标记",
        )
        self.assertEqual(
            core.turns[2],
            ("agent", "那月租" + INTERRUPTED_TAG),
            "第 1 轮主脑回复（无标点短句）从中间截断并带标记",
        )
        for role, text in core.turns:
            if role == "agent":
                self.assertLessEqual(text.count("（被打断"), 1, "标记不得重复追加")

        # 主脑看到了截断后的半句与「让话」准则（现网 interrupted 准则状态）。
        self.assertIn("（被打断", brain.captured[0]["last_agent_history"],
                      "主脑调用时历史已是被截断的半句")
        self.assertIn("上一句被打断", brain.captured[0]["guideline"] or "",
                      "连续打断后主脑收到让话准则")
        self.assertIn("「你好，」", brain.captured[0]["guideline"] or "",
                      "让话准则里带上一句实际播出的半句")
        self.assertIn("上一句被打断", brain.captured[1]["guideline"] or "",
                      "第二次打断后让话准则仍在注入")

        # 对手每轮收到的仍是上一轮 agent 的原话（现网循环契约不变：截断发生在
        # 历史与打断协议里，不改变对手听到的上一轮原文）。
        self.assertEqual(
            supplier.seen_agent_texts,
            ["你好，请问是优易电脑租赁吗？", "那月租多少钱？", "那供货时间呢？"],
        )

    def test_repeated_interruptions_drive_turn_policy_yield_not_hangup(self) -> None:
        """连续两次打断按现网引擎行为：递增 interruption_streak、触发让话准则、不挂断。

        （原 R-04「连续被打断让话」已并入档案 on=interrupted 准则——现网可观察
        行为是 interrupted 准则状态与 streak 递增；plan_turn 的 directive 分支
        在现网 evaluate_user_turn 中不产出 interruption_directive。）
        """
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        policy.interruption_streak = 2  # 两次连续打断后引擎持有的计数
        plan = plan_turn(policy, "有现货，你先说。")
        self.assertEqual(plan.decision.interruption_streak, 2, "连续打断计数被引擎接住")
        self.assertFalse(plan.decision.should_hangup, "两次打断是让话不是挂断（golden E6 同口径）")
        self.assertEqual(plan.action, "llm")
        self.assertEqual(active_guideline_state(policy), "interrupted",
                         "streak≥1 触发档案 on=interrupted 的让话准则状态")


class RunTextCallPureStrRegressionTests(SimEnvCase):
    """特征测试（锁定现状）：supplier_fn 返回纯 str 时与改动前 HEAD 行为逐字段一致。"""

    def test_pure_str_supplier_keeps_head_behavior(self) -> None:
        core = PhoneSessionCore(_t4_task(), extractor=HeuristicRuleExtractor())
        brain = GuidelineSpyBrain(["那月租多少钱？", "那供货时间呢？"])

        class PureStrSupplier:
            model = "stub-supplier"

            def __init__(self) -> None:
                self.lines = ["4070 有现货。", "付款后三天到。", "【挂了】不聊了。"]

            async def next_line(self, agent_text: str, step: int):
                if self.lines:
                    return self.lines.pop(0)
                return "行，你说。"

        async def scenario():
            return await run_text_call(
                core, brain=brain, supplier_fn=PureStrSupplier().next_line,
                supplier_hangup=is_supplier_hangup, max_turns=6,
            )

        result = asyncio.run(scenario())
        self.assertEqual(result["opening"], "你好，请问是优易电脑租赁吗？")
        self.assertEqual(result["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(result.get("interrupt_count", 0), 0, "纯 str 路径零打断")

        record_keys = {"step", "supplier_text", "agent_reply", "skipped",
                       "hangup_reason", "can_finish", "ledger_diff"}
        turns = result["turns"]
        self.assertEqual(len(turns), 3)
        self.assertEqual(
            [(t["step"], t["supplier_text"], t["agent_reply"], t["skipped"]) for t in turns],
            [
                (1, "4070 有现货。", "那月租多少钱？", False),
                (2, "付款后三天到。", "那供货时间呢？", False),
                (3, "【挂了】不聊了。", "", False),
            ],
            "逐轮对方/主脑的话与改动前完全一致",
        )
        self.assertEqual(set(turns[0].keys()), record_keys, "普通轮记录字段与 HEAD 一致")
        self.assertEqual(set(turns[2].keys()), record_keys | {"ended"}, "挂断轮多了 ended 字段")
        self.assertEqual(
            list(core.turns),
            [
                ("agent", "你好，请问是优易电脑租赁吗？"),
                ("supplier", "4070 有现货。"),
                ("agent", "那月租多少钱？"),
                ("supplier", "付款后三天到。"),
                ("agent", "那供货时间呢？"),
                ("supplier", "【挂了】不聊了。"),
            ],
            "账本轨迹与 HEAD 完全一致",
        )


class FakeGenerateBrain:
    """替身对手脑：记录每次收到的 request，按台本回话（mock brain.generate）。"""

    def __init__(self, replies) -> None:
        self.replies = list(replies)
        self.requests: list = []

    async def generate(self, request):
        self.requests.append(request)
        if self.replies:
            return self.replies.pop(0)
        return '{"text": "行。"}'


def _last_user_content(request) -> str:
    message = request.messages[-1]
    assert message["role"] == "user", f"最后一层应是 user 消息：{message['role']}"
    return message["content"]


class PhenomenonOpponentTests(unittest.TestCase):
    """现象事件卡驱动的动态对手：动态回应、触发跟踪、纯文本优雅降级。"""

    def _opponent(self, fake):
        from services.conversation.simulated_call import PhenomenonOpponent

        opponent = PhenomenonOpponent(
            opening_line="喂，你好，哪位？",
            persona={"identity": "深圳行政小刘", "style": "说话快，没耐心"},
            events=[
                {"tag": "interruption", "trigger_hint": "对方一句没说完时抢话",
                 "example_tone": "哎哎哎你先别说"},
                {"phenomenon_tag": "multi_question", "trigger_hint": "一口气抛两个问题",
                 "example_tone": "多少钱？多久到？"},
            ],
            model="stub-opponent",
        )
        opponent.brain = fake
        return opponent

    def test_phenomenon_opponent_tracks_triggered_events_and_responds_dynamically(self) -> None:
        fake = FakeGenerateBrain([
            '{"text": "等一下，你先别说，你找谁？", '
            '"interrupt_prev_turn": true, "triggered_event": "interruption"}',
            "你说的这个我听不太懂，你到底是要干嘛？",  # 纯文本：优雅降级
        ])
        opponent = self._opponent(fake)

        # 第一轮：开场定调，不调模型。
        opening = asyncio.run(opponent.next_line("你好，请问是这边负责设备租赁的吗？", 1))
        self.assertEqual(opening, "喂，你好，哪位？")
        self.assertEqual(fake.requests, [], "开场白直接用 opening_line，不调模型")

        # 第二轮：解析 JSON → 返回打断 dict 并记录已触发事件标签。
        out2 = asyncio.run(
            opponent.next_line("我这边想咨询一下设备租赁的事，想问下有没有现货。", 2)
        )
        self.assertEqual(
            out2,
            {"text": "等一下，你先别说，你找谁？", "interrupt_prev_turn": True,
             "triggered_event": "interruption"},
        )
        self.assertEqual(opponent.triggered_events, ["interruption"])
        self.assertEqual([e["tag"] for e in opponent.pending_events], ["multi_question"],
                         "已触发事件从 pending 移除")

        # 每轮都把上一轮 agent_text 送进对话历史（从 mock 收到的 prompt 断言）。
        content2 = _last_user_content(fake.requests[0])
        self.assertIn("我这边想咨询一下设备租赁的事", content2)
        self.assertIn("一口气抛两个问题", content2, "未触发事件的提示要进 prompt（跟踪 pending）")

        # 第三轮：模型只回纯文本 → 整段当普通对手台词，不崩、不误记触发。
        out3 = asyncio.run(opponent.next_line("不好意思，刚才信号不好。", 3))
        self.assertEqual(out3, "你说的这个我听不太懂，你到底是要干嘛？")
        self.assertEqual(opponent.triggered_events, ["interruption"], "纯文本不得误记触发")
        self.assertIn("不好意思，刚才信号不好", _last_user_content(fake.requests[-1]),
                      "上一轮 agent_text 仍要进 prompt")

    def test_json_unknown_tag_and_plain_text_are_not_recorded_as_triggered(self) -> None:
        fake = FakeGenerateBrain([
            '{"text": "哦哦。", "triggered_event": "not_in_case"}',
        ])
        opponent = self._opponent(fake)
        asyncio.run(opponent.next_line("你好。", 1))
        out = asyncio.run(opponent.next_line("想问下租赁。", 2))
        self.assertEqual(out, "哦哦。")
        self.assertEqual(opponent.triggered_events, [], "事件卡之外的 tag 不得记为已触发")

    def test_persona_derived_opening_when_opening_line_missing(self) -> None:
        from services.conversation.simulated_call import PhenomenonOpponent

        opponent = PhenomenonOpponent(
            persona={"identity": "深圳行政小刘"},
            events=[{"tag": "interruption", "trigger_hint": "伺机抢话", "example_tone": "哎"}],
            model="stub-opponent",
        )
        opening = asyncio.run(opponent.next_line("喂？", 1))
        self.assertTrue(opponent.opening_line, "无 opening_line 时从 persona 推导开场")
        self.assertEqual(opening, opponent.opening_line)


if __name__ == "__main__":
    unittest.main()
