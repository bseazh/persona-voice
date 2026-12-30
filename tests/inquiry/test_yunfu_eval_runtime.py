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


# ── 云蝠基准 Task 5：轨道 B 通用整通执行器与校准 5 维评委（零模型调用替身测试）──

# 轨道 B 案例（cases_multiturn.json 里 track=="B" 一条的最小同构样本；
# 人设词全部与采购无关，便于断言系统 prompt 不被采购业务词污染）。
TRACK_B_CASE = {
    "case_id": "asset_x-MTB1",
    "asset_id": "asset_x",
    "track": "B",
    "split": "dev",
    "phenomenon_tags": ["interruption", "multi_question"],
    "opening_line": "您好，这里是前台，请问您找哪位？",
    "opponent_persona": "来办事的人，说话直接，事情多，没耐心。",
    "events": [
        {"tag": "interruption", "trigger_hint": "对方一句没说完时抢话",
         "example_tone": "哎哎哎你先别说"},
    ],
    "generic_role": {
        "identity": "社区诊所的前台接待",
        "objective": "确认对方来电意图并判断是否转接",
        "facts": ["营业时间是九点到十八点", "店长下午三点后才有空"],
        "boundaries": ["不透露店长私人联系方式", "不确定的信息不能编造"],
        "opening_template": "您好，这里是前台，请问您找哪位？",
    },
}

# mock 主脑的原始回复：含机器人腔「贵司」（generic 规则要替换成「你们」）
# 与采购专属词「对应款」（procurement 规则会换成「替换型号」，generic 必须不动）。
TRACK_B_RAW_REPLY_1 = "请问贵司这边现在方便吗？这个月的对应款还在的。"
TRACK_B_RAW_REPLY_2 = "哎，是这样，您说，我看着呢。"

# 校准锚点（judge_anchors.json 同构样本：高分自然 vs 机器味两段）。
FLUENCY_TEST_ANCHORS = [
    {"asset_id": "asset_a", "kind": "natural",
     "turns": ["这个我帮您登记一下，您稍等。", "好嘞，麻烦您了。"],
     "note": "一来一回节奏自然，接话不抢不拖。"},
    {"asset_id": "asset_a", "kind": "robotic",
     "turns": ["请问您是否方便提供相关信息，以便进行后续确认。"],
     "note": "书面腔堆叠，像念问卷。"},
]

VALID_5DIM_JSON = (
    '{"like_human": 8, "natural_transition": 7, "not_formlike": 9, '
    '"recovery_under_friction": 6, "spoken_rhythm": 8, '
    '"reasons": {"like_human": "像真人接电话"}, '
    '"quotes": {"like_human": "您稍等"}}'
)


class ScriptedTrackBOpponent:
    """替身对手（next_line 协议）：第 2 轮抢话打断，第 3~5 轮连喂，随后静默。"""

    model = "stub-trackb-opponent"

    def __init__(self) -> None:
        self.seen_agent_texts: list[str] = []
        # 模拟 PhenomenonOpponent 的事件归因产物（运行结束后由执行器读走）。
        self.triggered_events = ["interruption"]

    async def next_line(self, agent_text: str, step: int):
        self.seen_agent_texts.append(agent_text)
        if step == 1:
            return "哎你好，我想问下你们店长在不在，前两天联系过的事。"
        if step == 2:
            return {"text": "哎哎哎你先别说这个，我问你事呢。",
                    "interrupt_prev_turn": True, "triggered_event": "interruption"}
        if step == 3:
            return "喂？"
        if step == 4:
            return "喂？喂？"
        if step == 5:
            return "喂？？？"
        return None


class ScriptedLinesOpponent:
    """替身对手（next_line 协议）：按台本逐轮回话，台本走完即挂断（返回 None）。

    记录被调用次数与剩余台本，供断言「收尾后绝不再问对手下一轮」。
    """

    model = "stub-trackb-opponent"

    def __init__(self, lines) -> None:
        self.lines = list(lines)
        self.calls = 0

    async def next_line(self, agent_text: str, step: int):
        self.calls += 1
        if self.lines:
            return self.lines.pop(0)
        return None


class GenericTrackCallTests(unittest.TestCase):
    """轨道 B 整通执行器：generic 规则 + 去采购词 + 合成打断 + 三级连喂通用收尾。"""

    def test_generic_track_call_uses_core_rules_without_procurement_words(self) -> None:
        from services.conversation.de_robotize import de_robotize_text
        from services.conversation.prompt_builder import SPOKEN_STYLE_CORE
        from services.conversation.rules import (
            HELLO_STEP1_REPLY,
            HELLO_STEP2_REPLY,
            HELLO_STEP3_GENERIC_HANGUP,
            INTERRUPTED_TAG,
        )
        from services.conversation.simulated_call import (
            END_POLICY_HANGUP,
            run_generic_track_call,
        )

        brain = FakeGenerateBrain([TRACK_B_RAW_REPLY_1, TRACK_B_RAW_REPLY_2])
        opponent = ScriptedTrackBOpponent()

        result = asyncio.run(
            run_generic_track_call(TRACK_B_CASE, brain=brain, opponent=opponent, max_turns=8)
        )

        # 返回结构与轨道 A 同构：逐字稿 + 硬指标字段齐全。
        for key in ("case_id", "track", "opening", "end_reason", "hangup_reason",
                    "turns", "turn_count", "hello_streak", "interruption_streak",
                    "interrupt_count", "interrupt_steps", "triggered_events"):
            self.assertIn(key, result)
        self.assertEqual(result["case_id"], TRACK_B_CASE["case_id"])
        self.assertEqual(result["track"], "B")
        self.assertEqual(result["opening"], "您好，这里是前台，请问您找哪位？")
        self.assertEqual(result["triggered_events"], ["interruption"], "对手触发归因读自 opponent")

        # 系统 prompt：SPOKEN_STYLE_CORE 在、人设五字段在、采购业务词绝不在。
        system_prompt = brain.requests[0].messages[0]["content"]
        self.assertIn(SPOKEN_STYLE_CORE, system_prompt)
        self.assertIn("社区诊所的前台接待", system_prompt)
        self.assertIn("确认对方来电意图并判断是否转接", system_prompt)
        self.assertIn("营业时间是九点到十八点", system_prompt)
        self.assertIn("不透露店长私人联系方式", system_prompt)
        for word in ("4070", "4090", "觅拓", "工作站", "配置单", "采购小陈", "租赁"):
            self.assertNotIn(word, system_prompt)

        # 主脑回复经 de_robotize_text(domain="generic") 清洗入逐字稿：
        # 「贵司」被通用规则替换成「你们」；采购专属替换词（替换型号/采购小陈/
        # 语音选型助手）不得被注入——证明走的是 generic 而不是默认 procurement。
        expected_first, expected_hits = de_robotize_text(TRACK_B_RAW_REPLY_1, domain="generic")
        self.assertIn("你们这边", expected_first)
        first_record = result["turns"][0]
        self.assertEqual(first_record.get("robotic_hits"), ["贵司"])
        all_agent_text = "\n".join(t["agent_reply"] for t in result["turns"])
        self.assertNotIn("替换型号", all_agent_text)
        self.assertNotIn("采购小陈", all_agent_text)
        self.assertNotIn("语音选型助手", all_agent_text)
        self.assertNotIn("贵司", all_agent_text)

        # 合成打断（call_loop 钩子）：上一轮 agent 逐字稿被截断并带一次打断标记。
        self.assertEqual(result["interrupt_count"], 1)
        self.assertEqual(result["interrupt_steps"], [2])
        self.assertGreaterEqual(result["interruption_streak"], 1)
        self.assertEqual(first_record["step"], 1)
        self.assertTrue(first_record["agent_reply"].startswith(expected_first[:2]),
                        "截断保留的是清洗后回复的前半句")
        self.assertEqual(first_record["agent_reply"].count("（被打断"), 1, "标记只追加一次")
        kept = first_record["agent_reply"][: -len(INTERRUPTED_TAG)]
        self.assertTrue(expected_first.startswith(kept), "保留部分是清洗后回复的前缀")
        self.assertLess(len(kept), len(expected_first), "确实截短了（不含标记本体）")
        self.assertTrue(result["turns"][1].get("interrupt_prev_turn"),
                        "打断轮记录带打断标记")
        self.assertEqual(result["turns"][1]["agent_reply"], TRACK_B_RAW_REPLY_2,
                         "第 2 轮回复清洗后原样入稿")

        # 三级连喂：第 1/2 次固定轻应（不调主脑），第 3 次按 generic 通用收尾挂断。
        self.assertEqual(result["turns"][2]["agent_reply"], HELLO_STEP1_REPLY)
        self.assertEqual(result["turns"][3]["agent_reply"], HELLO_STEP2_REPLY)
        third_hello = result["turns"][4]
        self.assertEqual(third_hello["agent_reply"], HELLO_STEP3_GENERIC_HANGUP)
        self.assertNotIn("微信", third_hello["agent_reply"], "通用收尾不提转微信")
        self.assertNotIn("同事", third_hello["agent_reply"], "通用收尾不提同事")
        self.assertEqual(third_hello.get("hangup_reason"), "hello_ladder")
        self.assertEqual(result["hello_streak"], 3)
        self.assertEqual(result["end_reason"], END_POLICY_HANGUP)
        self.assertEqual(result["hangup_reason"], "hello_ladder")
        self.assertEqual(len(result["turns"]), 5)
        self.assertEqual(len(brain.requests), 2, "连喂轮走固定句，不调主脑")

    def test_threat_hangup_phrases_do_not_end_call(self) -> None:
        """对手施压式威胁（「先挂了啊」「不租了，别打了」）不再提前掐线（Wave 2）。

        云蝠 Wave 1 dev 集 asset_ebccb1b73b15-MTB2 实测：对手施压式威胁
        「你要是没什么正事，那我就先挂了啊，我这儿还忙着呢」被挂断短语收尾
        误判成真挂断，通话当场被掐、AI 只剩「（没说话）」没机会接话——而
        干净基线里同一威胁 AI 自然接住并收尾（8.2 分 vs Wave 1 的 3.0 分）。
        Wave 2 起 ``run_generic_track_call`` 的对手侧提前收尾收紧为**结论性
        挂断标记**（叙事完成式：挂了挂了/电话已挂/通话结束/（挂断））：
        威胁式/条件式台词照常入逐字稿、当轮照常进主脑。共享的
        ``is_supplier_hangup`` 本体（线上语义）一字不动。
        """
        from services.conversation.simulated_call import run_generic_track_call

        first_line = "哎你好，我想问下你们店长在不在，前两天联系过的事。"
        for threat_line in (
            "行吧，你要是没什么正事，那我就先挂了啊，我这儿还忙着呢。",
            "我们不租了，别打了。",
        ):
            with self.subTest(threat_line=threat_line):
                brain = FakeGenerateBrain(["哎，您先别急，我就说两句话。"])
                opponent = ScriptedLinesOpponent(
                    [first_line, threat_line, "喂？怎么不说话了？"]
                )
                result = asyncio.run(
                    run_generic_track_call(
                        TRACK_B_CASE, brain=brain, opponent=opponent, max_turns=8
                    )
                )
                self.assertEqual(
                    opponent.calls, 4,
                    "威胁台词后循环照常推进（第 4 次询问对手无台本 → None 自然挂断）",
                )
                self.assertEqual(result["turn_count"], 3, "不提前收尾，远不到 max_turns")
                threat_turn = result["turns"][1]
                self.assertEqual(
                    threat_turn["supplier_text"], threat_line, "威胁台词如实入逐字稿"
                )
                self.assertTrue(
                    threat_turn["agent_reply"], "威胁当轮主脑照常接话（recovery 考点）"
                )
                self.assertGreaterEqual(
                    len(brain.requests), 2, "威胁当轮照常进主脑"
                )
                self.assertIn(
                    threat_line, brain.requests[1].messages[-1]["content"],
                    "主脑第 2 次收到的正是威胁台词（recovery 考点当轮送达）",
                )
                self.assertEqual(
                    result["end_reason"], END_SUPPLIER_HANGUP, "整通到对手台本走完才自然挂断"
                )
                self.assertTrue(
                    any(t["supplier_text"] == threat_line for t in result["turns"]),
                    "威胁台词留在逐字稿里",
                )

    def test_generic_track_call_ends_cleanly_on_hangup_phrase(self) -> None:
        """对手/主脑说出结论性挂断标记 → 整通立即收尾，不空转到 max_turns。

        云蝠干净基线 asset_a63a13d5aaf6-MTB2 实测双方连说 6 轮「通话已结束」
        空转到 max_turns——本测试锁死：对手说「行了挂了挂了，微信聊」或
        「（电话已挂断）」这类叙事完成式标记时以 supplier_hangup 口径立即收尾
        （触发台词如实留在逐字稿末尾，不再调主脑与对手）；对手说「您别挂，
        我还没说完」这类挽留话绝不误触发；主脑自己说出明确挂断语句以
        agent_farewell 口径收尾。Wave 2 起对手侧收尾收紧为结论性标记
        （威胁式「先挂了啊」不收尾，见 test_threat_hangup_phrases_do_not_end_call），
        主脑侧判定不变。
        """
        from services.conversation.call_loop import END_AGENT_FAREWELL
        from services.conversation.simulated_call import run_generic_track_call

        first_line = "哎你好，我想问下你们店长在不在，前两天联系过的事。"
        step1_reply = "在的，您稍等，我问一下。"

        # 两分支：对手说出明确挂断语句 → 立即收尾。
        for hangup_line in ("行了挂了挂了，微信聊", "（电话已挂断）"):
            with self.subTest(hangup_line=hangup_line):
                brain = FakeGenerateBrain([step1_reply])
                opponent = ScriptedLinesOpponent(
                    [first_line, hangup_line, "喂？怎么没声了？"]
                )
                result = asyncio.run(
                    run_generic_track_call(
                        TRACK_B_CASE, brain=brain, opponent=opponent, max_turns=8
                    )
                )
                self.assertEqual(result["end_reason"], END_SUPPLIER_HANGUP)
                self.assertEqual(result["turn_count"], 2, "收尾轮数必须远小于 max_turns=8")
                self.assertEqual(opponent.calls, 2, "收尾后绝不再问对手下一轮")
                self.assertEqual(opponent.lines, ["喂？怎么没声了？"], "挂断语句后的台本未被消费")
                self.assertEqual(len(brain.requests), 1, "挂断语句不得再送主脑")
                last = result["turns"][-1]
                self.assertEqual(last["step"], 2)
                self.assertEqual(last["supplier_text"], hangup_line, "触发收尾的台词如实入逐字稿末尾")
                self.assertEqual(last["agent_reply"], "")
                self.assertIsNone(
                    last["hangup_reason"], "supplier_hangup 口径不写 hangup_reason（同轨道 A）"
                )
                self.assertIsNone(result["hangup_reason"])

        # 防误伤：对手挽留话（「别挂」）不是挂断语句，循环照常推进到对手自然挂断。
        brain = FakeGenerateBrain([step1_reply, "哎好，您说，我听着呢。"])
        opponent = ScriptedLinesOpponent([first_line, "您别挂，我还没说完。"])
        result = asyncio.run(
            run_generic_track_call(TRACK_B_CASE, brain=brain, opponent=opponent, max_turns=8)
        )
        self.assertEqual(opponent.calls, 3, "挽留话不触发收尾，推进到对手台本走完")
        self.assertEqual(result["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(result["turn_count"], 2)
        second = result["turns"][1]
        self.assertEqual(second["supplier_text"], "您别挂，我还没说完。")
        self.assertTrue(second["agent_reply"], "挽留话当轮主脑正常接话，不被提前收尾")
        self.assertEqual(len(brain.requests), 2)

        # 主脑自己说出明确挂断语句 → agent_farewell 口径收尾，不再等对手回应。
        brain = FakeGenerateBrain(["行，那先这样，通话结束了啊。"])
        opponent = ScriptedLinesOpponent([first_line])
        result = asyncio.run(
            run_generic_track_call(TRACK_B_CASE, brain=brain, opponent=opponent, max_turns=8)
        )
        self.assertEqual(result["end_reason"], END_AGENT_FAREWELL)
        self.assertEqual(result["turn_count"], 1, "主脑说出挂断语句当轮立即收尾")
        self.assertEqual(opponent.calls, 1, "收尾后绝不再问对手下一轮")
        self.assertEqual(result["turns"][-1]["hangup_reason"], "ai_farewell")
        self.assertEqual(result["hangup_reason"], "ai_farewell")
        self.assertIn("通话结束", result["turns"][-1]["agent_reply"])


class CalibratedFluencyJudgeTests(unittest.TestCase):
    """校准 5 维评委：锚点注入 system prompt、5 维解析、非法 JSON 返回 None 不抛异常。"""

    def test_calibrated_fluency_judge_injects_anchors_and_parses_5_dims(self) -> None:
        from services.conversation.simulated_call import (
            FLUENCY_JUDGE_DIMENSIONS,
            CalibratedFluencyJudge,
        )

        # 1) 传入 anchors：锚点文本进 system prompt，5 维评分说明也在。
        judge = CalibratedFluencyJudge("stub-judge", anchors=FLUENCY_TEST_ANCHORS)
        fake = FakeGenerateBrain([VALID_5DIM_JSON])
        judge.brain = fake

        result = asyncio.run(judge.judge_transcript(
            "AI：您好，这里是前台。\n对方：我想问下店长在吗？",
            phenomenon_tags=["interruption", "multi_question"],
        ))

        system_prompt = fake.requests[0].messages[0]["content"]
        self.assertIn("这个我帮您登记一下，您稍等。", system_prompt, "高分自然锚点进 prompt")
        self.assertIn("请问您是否方便提供相关信息", system_prompt, "机器味锚点进 prompt")
        self.assertIn("书面腔堆叠", system_prompt, "锚点理由进 prompt")
        for dim in FLUENCY_JUDGE_DIMENSIONS:
            self.assertIn(dim, system_prompt)
        user_content = fake.requests[0].messages[-1]["content"]
        self.assertIn("我想问下店长在吗", user_content, "逐字稿进 user 消息")
        self.assertIn("interruption", user_content, "现象标签进 user 消息")

        # 2) 合法 5 维 JSON → 分数与 reasons/quotes 正确解析。
        self.assertEqual(result["like_human"], 8)
        self.assertEqual(result["natural_transition"], 7)
        self.assertEqual(result["not_formlike"], 9)
        self.assertEqual(result["recovery_under_friction"], 6)
        self.assertEqual(result["spoken_rhythm"], 8)
        self.assertEqual(result["reasons"]["like_human"], "像真人接电话")
        self.assertEqual(result["quotes"]["like_human"], "您稍等")

        # 3) 非法 JSON → None，不抛异常。
        judge.brain = FakeGenerateBrain(["这不是 JSON，模型跑偏了"])
        self.assertIsNone(
            asyncio.run(judge.judge_transcript("AI：你好。\n对方：嗯。")),
            "非法 JSON 按评审失败降级为 None",
        )

        # 4) 缺维度 → None，不抛异常。
        judge.brain = FakeGenerateBrain(
            ['{"like_human": 8, "natural_transition": 7, "not_formlike": 9}']
        )
        self.assertIsNone(
            asyncio.run(judge.judge_transcript("AI：你好。\n对方：嗯。")),
            "5 维不全按评审失败降级为 None",
        )

        # 5) 无 anchors 也能工作：system prompt 不含锚点段且解析正常。
        plain_judge = CalibratedFluencyJudge("stub-judge")
        plain_fake = FakeGenerateBrain([VALID_5DIM_JSON])
        plain_judge.brain = plain_fake
        plain_result = asyncio.run(plain_judge.judge_transcript("AI：你好。\n对方：请讲。"))
        self.assertEqual(plain_result["spoken_rhythm"], 8)
        self.assertNotIn("校准锚点", plain_fake.requests[0].messages[0]["content"],
                         "无锚点时 prompt 不含锚点段")


# ── 云蝠基准 Task 6：统一评测入口（报告纯函数 + 快照确定性断言；全部离线替身，
#    不触网、不读写 scripts/yunfu-benchmark/ 与 data/yunfu-benchmark/ 真实内容）──

def _task6_item(case_id, split, score, *, transcript="", track="A",
                tags=("interruption",), kind="multiturn",
                hard_failures=(), assertion_failures=()):
    """results.json 单案例结果的最小同构样本（render_reports 的输入契约）。"""
    return {
        "case_id": case_id,
        "kind": kind,
        "track": track,
        "split": split,
        "phenomenon_tags": list(tags),
        "score": score,
        "hard_failures": list(hard_failures),
        "assertion_failures": list(assertion_failures),
        "transcript": transcript,
    }


class EvalReportTests(unittest.TestCase):
    """坏案例防泄漏 / 过拟合预警 / 缺失分容错（render_reports 纯函数契约）。"""

    def test_bad_cases_report_never_leaks_holdout_transcripts(self) -> None:
        from scripts.yunfu_eval import render_reports

        dev_line = "帮您把低配高配两档的月租都列一下，您看哪档合适。"
        holdout_line = "这批精密仪器的检修窗口我们只定在周三下午三点。"
        results = {
            "generated_at": "2026-12-30T00:00:00+00:00",
            "items": [
                _task6_item("case_dev_low", "dev", 3.0,
                            transcript=f"AI：您好，想问下工作站租赁。\nAI：{dev_line}"),
                _task6_item("case_holdout_low", "holdout", 2.5,
                            transcript=f"AI：您好。\nAI：{holdout_line}"),
            ],
        }

        summary_md, bad_cases_md = render_reports(results)

        # dev 坏案例：逐字稿与归因完整展开。
        self.assertIn("case_dev_low", bad_cases_md)
        self.assertIn(dev_line, bad_cases_md, "dev 坏案例必须展开逐字稿")
        # holdout 坏案例：只按 case_id/分数/标签聚合列出，绝不出现任何具体台词。
        self.assertIn("case_holdout_low", bad_cases_md,
                      "holdout 坏案例仍按 case_id 列入聚合视图")
        self.assertNotIn(holdout_line, bad_cases_md, "holdout 台词原句不得出现")
        self.assertNotIn("检修窗口", bad_cases_md, "holdout 台词子串不得出现")
        self.assertNotIn("您好。\nAI：", bad_cases_md, "holdout 逐字稿结构不得出现")
        self.assertIn("防泄漏", bad_cases_md, "报告要写明 holdout 防泄漏口径")
        # summary：dev 与 holdout 聚合分同时展示。
        self.assertIn("dev", summary_md)
        self.assertIn("holdout", summary_md)
        self.assertIn("3.000", summary_md, "dev 聚合分出现在 summary")
        self.assertIn("2.500", summary_md, "holdout 聚合分出现在 summary")

    def test_compare_report_flags_overfitting_and_handles_missing_scores(self) -> None:
        from scripts.yunfu_eval import render_reports

        # dev +0.8（3.2 → 4.0）且 holdout -0.5（5.5 → 5.0）→ 顶部过拟合预警。
        current = {"items": [
            _task6_item("d1", "dev", 4.0),
            _task6_item("d2", "dev", 4.0),
            _task6_item("h1", "holdout", 5.0),
        ]}
        baseline = {"items": [
            _task6_item("d1", "dev", 3.2),
            _task6_item("d2", "dev", 3.2),
            _task6_item("h1", "holdout", 5.5),
        ]}
        summary_md, _ = render_reports(current, baseline=baseline)
        self.assertIn("疑似过拟合预警", summary_md.splitlines()[0],
                      "过拟合预警必须出现在 summary 顶部第一行")
        self.assertIn("+0.800", summary_md, "dev 涨幅进对比表")
        self.assertIn("-0.500", summary_md, "holdout 跌幅进对比表")

        # 评委 null / 缺 split / 空 baseline：不除零不崩溃，缺失优雅显示、不误报。
        broken = {"items": [
            _task6_item("x1", "dev", None),
            {"case_id": "x2", "kind": "multiturn", "track": "A", "score": 6.0},
            _task6_item("x3", "holdout", None,
                        assertion_failures=["命中禁语「加微信」"]),
        ]}
        summary2, bad2 = render_reports(broken, baseline={"items": []})
        self.assertIn("—", summary2, "缺失分数显示占位符而不是崩溃")
        self.assertNotIn("疑似过拟合预警", summary2, "任一侧缺失时不得误报预警")
        self.assertIn("x3", bad2, "断言失败的案例仍进坏案例报告")

    def test_missing_split_items_are_never_expanded_as_dev(self) -> None:
        from scripts.yunfu_eval import render_reports

        leak_line = "未标注切分案例的台词也不能当 dev 展开。"
        results = {"items": [
            {"case_id": "case_nosplit", "kind": "multiturn", "track": "A",
             "phenomenon_tags": ["interruption"], "score": 1.0,
             "hard_failures": [], "assertion_failures": [],
             "transcript": f"AI：{leak_line}"},
        ]}
        _, bad_cases_md = render_reports(results)
        self.assertNotIn(leak_line, bad_cases_md,
                         "split 缺失的案例按非 dev 处理，只进聚合视图")


# ── 云蝠基准 Task 1：diff_showcase 前后对比档（防 holdout 泄漏 + 打分规则说明）──

_DIFF_JUDGE_DIMS = (
    "like_human",
    "natural_transition",
    "not_formlike",
    "recovery_under_friction",
    "spoken_rhythm",
)


def _diff_judge(score, reason):
    """与 CalibratedFluencyJudge 输出同构的最小评委分（5 维等分 + reasons）。"""
    judge = {dim: score for dim in _DIFF_JUDGE_DIMS}
    judge["reasons"] = {"like_human": reason}
    return judge


def _diff_item(case_id, split, score, *, transcript="", track="A",
               tags=("multi_question",), judge=None):
    """results.json 单案例最小同构样本（render_diff_showcase 的输入契约）。"""
    return {
        "case_id": case_id,
        "kind": "multiturn",
        "track": track,
        "split": split,
        "phenomenon_tags": list(tags),
        "score": score,
        "judge": judge,
        "hard_failures": [],
        "assertion_failures": [],
        "transcript": transcript,
    }


class DiffShowcaseTests(unittest.TestCase):
    """diff_showcase：打分规则说明 + dev 前后逐字稿对比 + 防 holdout 泄漏铁律。"""

    def test_diff_showcase_only_includes_dev_transcripts_and_scoring_rubric(self) -> None:
        from scripts.yunfu_eval import render_diff_showcase

        before_line = "直接报月租/半年租/年租价，有无现货、多久能送到深圳南山？"
        after_line = "行，数我记下了。您先看哪一档？我按档给您报个实在价。"
        before_reason = "一句连抛五个问题，像念清单不像对话。"
        after_reason = "轻确认不逐字复读，顺着对方话头推进。"
        holdout_line = "这批精密设备的检修窗口只定在周三下午三点。"

        baseline = {"items": [
            _diff_item("dev_gain", "dev", 3.0, transcript=f"AI：{before_line}",
                       judge=_diff_judge(3.0, before_reason)),
            _diff_item("dev_drop", "dev", 8.0, transcript="AI：退步案例修改前的完整台词呀。",
                       judge=_diff_judge(8.0, "修改前接话自然。")),
            _diff_item("dev_tb", "dev", 6.0, track="B", transcript="AI：轨道 B 修改前台词。",
                       judge=_diff_judge(6.0, "修改前节奏尚可。")),
            _diff_item("holdout_jump", "holdout", 2.0, transcript=f"AI：{holdout_line}",
                       judge=_diff_judge(2.0, "holdout 修改前理由。")),
        ]}
        current = {"items": [
            _diff_item("dev_gain", "dev", 7.5, transcript=f"AI：{after_line}",
                       judge=_diff_judge(7.5, after_reason)),
            _diff_item("dev_drop", "dev", 5.5, transcript="AI：退步案例修改后的台词呢。",
                       judge=_diff_judge(5.5, "修改后开始复读对方报价。")),
            _diff_item("dev_tb", "dev", 6.5, track="B", transcript="AI：轨道 B 修改后台词。",
                       judge=_diff_judge(6.5, "修改后节奏更顺。")),
            _diff_item("holdout_jump", "holdout", 9.0, transcript=f"AI：{holdout_line}",
                       judge=_diff_judge(9.0, "holdout 修改后理由。")),
        ]}

        doc = render_diff_showcase(current, baseline)

        # 1) 打分规则说明放开头：5 维名 + 0–10 口径 + 阈值 + 硬指标 + 预警 + 锚点。
        rubric = doc.split("## 前后整体分数对比")[0]
        for dim in _DIFF_JUDGE_DIMS:
            self.assertIn(dim, rubric, f"维度名 {dim} 必须写进打分规则说明")
        self.assertIn("0–10", rubric, "5 维 0–10 分口径说明")
        self.assertIn("< 5.0", rubric, "低分坏案例阈值 < 5.0")
        self.assertIn("> 80 字", rubric, "超长轮字数阈值口径")
        self.assertIn("0.3", rubric, "超长轮占比阈值")
        self.assertIn("0.8", rubric, "相邻轮重复度 jaccard 阈值")
        self.assertIn("≥ 5", rubric, "机器人腔命中阈值")
        self.assertIn("+0.5", rubric, "过拟合预警 dev 涨幅阈值")
        self.assertIn("-0.3", rubric, "过拟合预警 holdout 跌幅阈值")
        self.assertIn("过拟合", rubric)
        self.assertIn("锚点", rubric, "评委校准锚点机制说明")

        # 2) 前后整体分数对比：总分 / 分轨 / 分切分都在聚合表（holdout 只进聚合）。
        self.assertIn("| 总分 |", doc)
        self.assertIn("| Track A |", doc)
        self.assertIn("| Track B |", doc)
        self.assertIn("| dev |", doc)
        self.assertIn("| holdout |", doc)
        self.assertIn("+4.500", doc, "dev 进步案例的涨跌 Δ")

        # 3) dev 案例前后完整逐字稿与评委理由展开（进步按幅度降序，退步也有）。
        self.assertIn("dev_gain", doc)
        self.assertIn(before_line, doc, "dev 进步案例的修改前逐字稿")
        self.assertIn(after_line, doc, "dev 进步案例的修改后逐字稿")
        self.assertIn(before_reason, doc)
        self.assertIn(after_reason, doc)
        self.assertIn("dev_drop", doc, "退步案例也要展示（最多 2 例）")
        self.assertIn("退步案例修改前的完整台词呀。", doc)
        self.assertIn("退步案例修改后的台词呢。", doc)
        self.assertLess(doc.index("dev_gain"), doc.index("dev_drop"),
                        "进步案例按提升幅度降序排在退步案例之前")

        # 4) 防泄漏铁律：holdout 台词与其评委理由绝不出现（涨得再猛也不展开）。
        self.assertNotIn(holdout_line, doc, "holdout 台词不得出现")
        self.assertNotIn("检修窗口", doc, "holdout 台词子串不得出现")
        self.assertNotIn("holdout 修改前理由", doc)
        self.assertNotIn("holdout 修改后理由", doc)

    def test_diff_showcase_tolerates_missing_pairs_and_none_scores(self) -> None:
        from scripts.yunfu_eval import render_diff_showcase

        baseline = {"items": [
            _diff_item("only_base", "dev", 4.0, transcript="AI：只在基线出现的 dev 台词。"),
            _diff_item("none_score", "dev", 6.0, transcript="AI：任一侧 None 分的台词一。"),
        ]}
        current = {"items": [
            _diff_item("only_cur", "dev", 9.0, transcript="AI：只在当前出现的 dev 台词。"),
            _diff_item("none_score", "dev", None, transcript="AI：任一侧 None 分的台词二。"),
            {"case_id": None, "kind": "multiturn", "track": "A", "split": "dev",
             "phenomenon_tags": [], "score": 8.0, "judge": None,
             "hard_failures": [], "assertion_failures": [],
             "transcript": "AI：case_id 缺失的台词。"},
        ]}

        doc = render_diff_showcase(current, baseline, max_cases=3)

        self.assertIn("打分规则", doc, "缺配对时文档结构仍然完整")
        self.assertIn("| dev |", doc, "聚合分数表仍在")
        self.assertNotIn("只在基线出现的 dev 台词。", doc, "无配对对象的基线案例不展开")
        self.assertNotIn("只在当前出现的 dev 台词。", doc, "无配对对象的当前案例不展开")
        self.assertNotIn("任一侧 None 分的台词", doc, "None 分配对不展开逐字稿")
        self.assertNotIn("case_id 缺失的台词。", doc, "case_id 缺失的案例不展开")


class SnapshotAssertionTests(unittest.TestCase):
    """单轮快照确定性断言：长度 / 禁语 / 不得挂断 / expected_action。"""

    def test_snapshot_assertions_check_length_forbidden_and_hangup(self) -> None:
        from scripts.yunfu_eval import evaluate_snapshot_assertions

        # 1) 超长：max_chars 上限 10，回复 21 字 → 恰一条超长失败原因。
        ok, fails = evaluate_snapshot_assertions(
            "这轮回复远远超过十个字的上限，还在往下说。", {}, {"max_chars": 10})
        self.assertFalse(ok)
        self.assertEqual(len(fails), 1, "单项违规只给一条失败原因")
        self.assertIn("超过", fails[0])

        # 2) 禁语：命中一条 → 恰一条失败原因并点名禁语。
        ok, fails = evaluate_snapshot_assertions(
            "方便的话加微信聊？", {}, {"forbidden_phrases": ["加微信", "稍后联系"]})
        self.assertFalse(ok)
        self.assertEqual(len(fails), 1)
        self.assertIn("加微信", fails[0])

        # 3) 违规挂断：must_not_hangup 且 outcome 挂断 → 失败原因带挂断原因。
        ok, fails = evaluate_snapshot_assertions(
            "那好吧，先这样。", {"hungup": True, "hangup_reason": "hello_ladder"},
            {"must_not_hangup": True})
        self.assertFalse(ok)
        self.assertEqual(len(fails), 1)
        self.assertIn("挂断", fails[0])
        self.assertIn("hello_ladder", fails[0], "失败原因要能归因到挂断原因")

        # 4) expected_action 不符：该回应却给了空回复 → 失败。
        ok, fails = evaluate_snapshot_assertions(
            "", {"hungup": False},
            {"expected_action": "先逐条给出两档月租再问对比表"})
        self.assertFalse(ok)
        self.assertEqual(len(fails), 1)
        self.assertIn("expected_action", fails[0])

        # 5) 全部通过：长度合规、无禁语、未挂断、有实质回应。
        ok, fails = evaluate_snapshot_assertions(
            "低配月租八百、高配一千二，都有现货，需要我发个对比表吗？",
            {"hungup": False},
            {"max_chars": 80, "forbidden_phrases": ["加微信"],
             "must_not_hangup": True,
             "expected_action": "先逐条给出两档月租再问对比表"})
        self.assertTrue(ok)
        self.assertEqual(fails, [])

    def test_track_a_phenomenon_opponent_receives_supplier_role_and_stock_facts(self) -> None:
        from scripts.yunfu_eval import _phenomenon_opponent

        case = {
            "case_id": "asset_demo-MTA1",
            "track": "A",
            "opening_line": "喂，你好，优易这边。",
            "opponent_persona": "深圳工作站租赁档口老板，说话冲但会报真价。",
            "events": [
                {"tag": "multi_question", "trigger_hint": "追问台数和租期", "example_tone": "要几台租多久？"},
                {"tag": "rushed_wechat", "trigger_hint": "催加微信", "example_tone": "加微信发你报价单"},
            ],
        }
        opponent = _phenomenon_opponent(case)
        self.assertIn("供应商", opponent.system)
        self.assertIn("4070", opponent.system)
        self.assertIn("4090", opponent.system)
        self.assertIn("月租", opponent.system)

    def test_compare_report_aligns_baseline_to_matched_case_ids_on_subset(self) -> None:
        from scripts.yunfu_eval import render_reports

        current = {
            "generated_at": "2026-12-30T14:00:00+00:00",
            "items": [
                {"case_id": "c1", "kind": "multiturn", "track": "B", "split": "dev", "score": 7.0, "phenomenon_tags": ["multi_question"]},
                {"case_id": "c2", "kind": "multiturn", "track": "B", "split": "holdout", "score": 7.0, "phenomenon_tags": ["multi_question"]},
            ],
        }
        baseline = {
            "items": [
                {"case_id": "c1", "kind": "multiturn", "track": "B", "split": "dev", "score": 6.0, "phenomenon_tags": ["multi_question"]},
                {"case_id": "c2", "kind": "multiturn", "track": "B", "split": "holdout", "score": 6.0, "phenomenon_tags": ["multi_question"]},
                {"case_id": "c3_extra", "kind": "multiturn", "track": "B", "split": "dev", "score": 9.5, "phenomenon_tags": ["multi_question"]},
                {"case_id": "c4_extra", "kind": "multiturn", "track": "B", "split": "holdout", "score": 9.5, "phenomenon_tags": ["multi_question"]},
            ],
        }
        summary_md, _ = render_reports(current, baseline=baseline)
        self.assertIn("基线总分：6.000，Δ +1.000", summary_md)
        self.assertNotIn("7.750", summary_md)


if __name__ == "__main__":
    unittest.main()
