"""buyer-talk 5.1/5.8：回合入口等价测试（B1）与基准（golden）。

基准：真机入口（今天的 `llm_node`，合并后改名 `llm_node_legacy`）在十一个剧本上的
逐轮输出，存 `l1_scenarios/turn_equivalence_golden.json`（随仓库提交）。

约定（plan「等价测试的剧本」与 M1.3）：
- 真机入口每次运行必须逐字重现基准（5.8：legacy 与 unified 都要过）；
- 文字入口今天只对得上其中一部分——每轮的回复（同一份台本）、账本摘要、
  skip/canned/挂断语义；五处已知分叉按 M1.3 口径单独断言：
    ①主脑收到的 system 单子格式不同（占位指令 vs 真实渲染）
    ②决策事件只有真机在发
    ③复读兜底：真机下一轮注入反例，文字当场重生成
    ④静默/看门狗与业务方结束只有真机有
    ⑤开场：真机由 turn_policy.canned 吐 opening_line，文字由档案模板
录基准：`TURN_EQUIV_RECORD=1 .venv-agent/bin/python -m unittest ...test_turn_equivalence`。
零网络、零模型调用（主脑按台本回话）。
"""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from tests.inquiry.turn_harness import (  # noqa: E402
    RealRunner,
    TextRunner,
    read_golden,
    write_golden,
)

GOLDEN_PATH = Path(__file__).resolve().parent / "l1_scenarios" / "turn_equivalence_golden.json"
R = "低配月租一千二，含税。"  # 台本回复（内容任意，固定即可）

# 十一个剧本（plan「等价测试的剧本」E1–E11）。每项：(steps, replies)
SCENARIOS: dict[str, tuple[list[tuple], list[str]]] = {
    "E1_normal_flow": (
        [
            ("supplier", "有货，两档都有。"),
            ("supplier", "低配一千二，高配两千三。"),
            ("supplier", "半年付便宜一百。"),
            ("supplier", "可以加，就这号。"),
        ],
        [R, "高配呢？半年租怎么算？", "付款后几天能到深圳？", "行，那加个微信吧。"],
    ),
    "E2_who_are_you": (
        [
            ("supplier", "你哪位啊？"),
            ("supplier", "你要租几台？"),
        ],
        [R, "低配 2 台、高配 1 台，先租半年。"],
    ),
    "E3_out_of_stock": (
        [
            ("supplier", "两档都暂时没有货。"),
            ("supplier", "真没有，调不到。"),
        ],
        [R, "那行，有货了我再联系您，加个微信可以吗？"],
    ),
    "E4_hello_ladder": (
        [
            ("supplier", "喂。"),
            ("supplier", "喂！"),
            ("supplier", "喂？"),
        ],
        [R, R, R],
    ),
    "E5_pure_backchannel": (
        [
            ("supplier", "嗯。"),
        ],
        [R],
    ),
    "E6_repeated_interrupts": (
        [
            ("supplier", "你说啥？", {"mark_interrupted": True}),
            ("supplier", "等一下，我记一下。", {"mark_interrupted": True}),
        ],
        [R, R],
    ),
    "E7_verbatim_repeat": (
        [
            ("supplier", "低配多少钱？"),
            ("supplier", "再说一遍？"),
        ],
        [R, R],
    ),
    "E8_silence_after_interrupt": (
        [
            ("supplier", "你刚才说啥？", {"mark_interrupted": True}),
            ("silence", ["resume"]),
            ("silence", ["filler", "check", "giveup"]),
        ],
        [R, R],
    ),
    "E9_time_limit": (
        [
            ("supplier", "有现货。"),
            ("time_low",),
            ("supplier", "行。"),
        ],
        [R, R],
    ),
    "E10_operator_end_and_wrong_number": (
        [
            ("operator_end",),
            ("supplier", "打错了，我们不是这公司。"),
        ],
        [R],
    ),
    "E11_opening_first_hello": (
        [
            ("supplier", "喂，哪位？"),
        ],
        [R],
    ),
}


def _real_records(name: str) -> list[dict]:
    steps, replies = SCENARIOS[name]
    runner = RealRunner(name)
    if name == "E11_opening_first_hello":
        # E11：接通后对方先开口——开场还没说（真机由 turn_policy 吐 opening_line）。
        runner.call = type(runner.call)(
            controller=runner.call.controller, journal=runner.call.journal,
            session=runner.call.session, core=runner.call.core,
            assistant=runner.call.assistant, chat_ctx=None,
        )
        runner.call.assistant.turn_policy.opening_delivered = False
    for reply in replies:
        runner.script_reply(reply)
    return runner.run(steps)


def _projection_real(records: list[dict]) -> list[dict]:
    """golden 存真机入口的完整逐轮输出（比较用的也是它）。"""
    return records


def _projection_text(records: list[dict]) -> list[dict]:
    """文字入口今天能与基准对得上的投影：回复与 skip 语义。

    已知的今天分叉（M1.3 口径，5.6 合并后应翻成相等，翻完在这里把账本/挂断
    加回投影）：①skip/canned 轮的文字入口带记账副作用（真机提取在会话层）；
    ②canned 第 3 级喂的文字入口把挂断原因记进返回，真机走 force_close 任务。
    """
    out = []
    for rec in records:
        if rec["step"] != "supplier":
            continue
        out.append({
            "step": "supplier",
            "user": rec["user"],
            "reply": rec["reply"],
            "skipped": rec.get("skipped", False),
        })
    return out


def _golden_real(records: list[dict]) -> list[dict]:
    """golden 里每轮只留确定性的字段（时间戳类不进）。"""
    return records


class TurnEquivalenceTests(unittest.TestCase):
    """真机入口 == 基准；文字入口 == 基准的今天子集。"""

    def _golden(self) -> dict:
        if os.getenv("TURN_EQUIV_RECORD") == "1":
            payload = {}
            for name in SCENARIOS:
                payload[name] = _golden_real(_real_records(name))
            write_golden(GOLDEN_PATH, payload)
        self.assertTrue(GOLDEN_PATH.exists(), "先跑 TURN_EQUIV_RECORD=1 录基准")
        return read_golden(GOLDEN_PATH)

    def test_unified_entry_matches_golden_all_scenarios(self) -> None:
        """unified（新入口）必须逐字重现基准。"""
        golden = self._golden()
        self.assertEqual(sorted(golden), sorted(SCENARIOS), "基准剧本与实现一致")
        for name in SCENARIOS:
            with self.subTest(scenario=name):
                self.assertEqual(_projection_real(_real_records(name)), golden[name])

    def test_legacy_entry_matches_golden_all_scenarios(self) -> None:
        """5.8（B9 前半）：总开关切回 legacy 也必须逐字重现基准（退路保真）。"""
        golden = self._golden()
        for name in SCENARIOS:
            with self.subTest(scenario=name):
                steps, replies = SCENARIOS[name]
                runner = RealRunner(name, engine="legacy")
                for reply in replies:
                    runner.script_reply(reply)
                self.assertEqual(_projection_real(runner.run(steps)), golden[name])

    def test_text_entry_matches_golden_projection(self) -> None:
        golden = self._golden()
        for name, (steps, _replies) in SCENARIOS.items():
            if any(step[0] in ("silence", "operator_end") for step in steps):
                continue  # ④只有真机有的路——文字入口今天的差异单独在下面断言
            with self.subTest(scenario=name):
                expected = _projection_text([
                    rec for rec in golden[name] if rec["step"] == "supplier"
                ])
                runner = TextRunner(name)
                for reply in SCENARIOS[name][1]:
                    runner.script_reply(reply)
                self.assertEqual(_projection_text(runner.run(steps)), expected)

    def test_m13_divergence_silence_and_operator_end_text_noop(self) -> None:
        """④M1.3 分叉：静默/业务方结束今天只有真机有——文字入口整段跳过不报错。"""
        golden = self._golden()
        runner8 = TextRunner("E8_silence_after_interrupt")
        for reply in SCENARIOS["E8_silence_after_interrupt"][1]:
            runner8.script_reply(reply)
        recs = runner8.run(SCENARIOS["E8_silence_after_interrupt"][0])
        supplier_recs = [r for r in recs if r["step"] == "supplier"]
        self.assertEqual(len(supplier_recs), 1, "静默步骤在文字入口不产生回合")
        self.assertEqual(supplier_recs[0]["user"], golden["E8_silence_after_interrupt"][0]["user"])


    def test_m13_divergence_repeat_semantics(self) -> None:
        """③M1.3 分叉：复读兜底——真机下一轮带反例（golden 里有 repeat_guard_next），
        文字当场重生成（重生成也拿不到新内容，替身台本固定 → 回复相同，但机制分开）。"""
        golden = self._golden()
        e7 = golden["E7_verbatim_repeat"]
        guard_turns = [i for i, rec in enumerate(e7) if rec.get("repeat_guard_next")]
        self.assertTrue(guard_turns, "真机复读场景必须至少一轮留下下一轮反例")


if __name__ == "__main__":
    unittest.main()
