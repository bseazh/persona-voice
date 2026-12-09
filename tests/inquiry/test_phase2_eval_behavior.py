"""Phase 2 behavior tests for the evaluation harness (code-align-tests).

These tests document what the eval scripts do today through their public
interfaces, without slicing source code or requiring a model API key:

- each probe runner returns a stable result contract and applies its check;
- the metrics collector drives every hard scenario exactly once;
- multi-turn arena scenarios feed the returned state back into the next turn;
- ab_eval's pure comparison helpers keep their established semantics.

The turn engine is replaced by a fake ``run_turn`` at the module boundary, so
the same tests stay valid after the scripts switch from the old loop entry to
the shared eval driver that calls ``run_turn`` directly (FR-005).
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.turn import TurnOutcome  # noqa: E402


def _fake_run_turn_factory(text: str, ttft_ms: float = 120.0):
    calls: list[list[tuple[str, str]]] = []

    async def fake_run_turn(core, brain, **kwargs):  # noqa: ANN001, ANN003
        calls.append(list(core.turns))
        core.note_agent_turn(text)
        return TurnOutcome(reply=text, llm_ms=200.0, first_token_ms=ttft_ms)

    return fake_run_turn, calls


def _import_eval(name: str):
    """Import an eval script while restoring any env vars it mutates on import."""
    with patch.dict(os.environ, {}, clear=False):
        return __import__(f"scripts.{name}", fromlist=["*"])


class HardScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.hs = _import_eval("eval_hard_scenarios")

    def test_scenario_set_has_thirty_unique_ids(self) -> None:
        self.assertEqual(len(self.hs.SCENARIOS), 30)
        self.assertEqual(len({s[0] for s in self.hs.SCENARIOS}), 30)
        for scenario in self.hs.SCENARIOS:
            self.assertTrue(callable(scenario[7]))

    def test_run_one_returns_result_contract_and_applies_check(self) -> None:
        scenario = next(s for s in self.hs.SCENARIOS if s[0] == "S04")
        fake, _ = _fake_run_turn_factory("测试回复")
        with patch("services.conversation.turn.run_turn", new=fake):
            out = asyncio.run(self.hs.run_one(asyncio.Semaphore(1), scenario))
        self.assertEqual(out["id"], "S04")
        self.assertEqual(out["reply"], "测试回复")
        self.assertEqual(out["chars"], 4)
        self.assertEqual(out["ttft_ms"], 120.0)
        self.assertIsInstance(out["jaccard"], float)
        self.assertTrue(out["passed"])

    def test_run_one_marks_failed_check(self) -> None:
        scenario = next(s for s in self.hs.SCENARIOS if s[0] == "S04")
        fake, _ = _fake_run_turn_factory("请问这边是广州智租那边吧？好的好的好的好的好的好的好的好的")
        with patch("services.conversation.turn.run_turn", new=fake):
            out = asyncio.run(self.hs.run_one(asyncio.Semaphore(1), scenario))
        self.assertFalse(out["passed"])


class MetricsCollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _import_eval("eval_turn_metrics")
        cls.hs = _import_eval("eval_hard_scenarios")

    def test_result_mapping_preserves_latency_and_flags(self) -> None:
        record = self.m._result_to_record({
            "jaccard": 0.9,
            "robotic_hits": ["透个底"],
            "ttft_ms": 700,
            "wall_ms": 1200,
        })
        self.assertTrue(record["repeated"])
        self.assertEqual(record["robotic_hits"], 1)
        self.assertEqual(record["ttft_ms"], 700)
        self.assertEqual(record["e2e_ms"], 1200)
        self.assertFalse(record["interrupted"])
        self.assertIsNone(record["field_correct"])

    def test_collector_drives_every_scenario_once(self) -> None:
        seen: list[str] = []

        async def fake_run_one(sem, scenario):  # noqa: ANN001
            seen.append(scenario[0])
            return {"scenario_id": scenario[0], "ttft_ms": 100, "wall_ms": 200}

        with patch.object(self.hs, "run_one", new=fake_run_one):
            records = asyncio.run(self.m._collect_from_hard_scenarios())
        self.assertEqual(len(records), 30)
        self.assertEqual(len(set(seen)), 30)
        self.assertTrue(all(r["ttft_ms"] == 100 for r in records))


class ProbeRunnerTests(unittest.TestCase):
    def test_r5_probe_runner_applies_probe_check(self) -> None:
        r5 = _import_eval("eval_r5_pitfalls")
        probe = next(p for p in r5.PROBES if p[0] == "P4")
        fake, _ = _fake_run_turn_factory("哈哈，不好意思，我刚才说得有点生硬。")
        with patch("services.conversation.turn.run_turn", new=fake):
            out = asyncio.run(r5.run_one(*probe[:4], probe[4]))
        self.assertEqual(out["id"], "P4")
        self.assertTrue(out["ok"])
        self.assertEqual(out["ttft_ms"], 120.0)

    def test_r8_probe_runner_applies_probe_check(self) -> None:
        r8 = _import_eval("eval_r8_robustness_probe")
        probe = next(p for p in r8.PROBES if p[0] == "P4")
        fake, _ = _fake_run_turn_factory("不好意思，我说的是机器现货，没有别的意思。")
        with patch("services.conversation.turn.run_turn", new=fake):
            out = asyncio.run(r8.run_one(*probe[:4], probe[4], probe[5]))
        self.assertEqual(out["id"], "P4")
        self.assertTrue(out["ok"])


class ArenaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.arena = _import_eval("eval_e2e_adversarial_arena")

    def test_cut_marks_last_agent_turn_and_increments_streak(self) -> None:
        from services.inquiry.channels.live_session import LiveSessionState

        state = LiveSessionState(
            call_task=self.arena.workstation_task(),
            ledger={}, turns=[["agent", "这是一句很长的主脑回复，后面还有内容。"]],
            transcript=[{"turn_id": 0, "speaker": "agent", "text": "这是一句很长的主脑回复，后面还有内容。"}],
            started_at=1.0,
        )
        sliced = self.arena.cut_prev_reply(state, 6)
        self.assertEqual(sliced, "这是一句很长（被打断，后半句对方没听到）")
        self.assertEqual(state.interruption_streak, 1)
        self.assertTrue(state.transcript[0]["interrupted"])

    def test_multi_turn_scenario_feeds_state_back(self) -> None:
        fake, seen = _fake_run_turn_factory("第一轮回复")
        scen = {
            "id": "T1", "category": "契约", "name": "状态回灌",
            "turns": [("user", "想租两台4070工作站"), ("user", "月租多少钱")],
            "check": None,
        }
        with patch("services.conversation.turn.run_turn", new=fake):
            out = asyncio.run(self.arena.run_scenario(scen, asyncio.Semaphore(1), None))
        self.assertEqual(len(seen), 2, "每轮都应驱动一次统一回合函数")
        self.assertTrue(any("第一轮回复" == text for _, text in seen[1]),
                        "第二轮必须看到上一轮主脑回复（R9 状态回灌）")
        self.assertEqual(len(out["turns_meta"]), 2)


class AbEvalHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ab = _import_eval("ab_eval")

    def test_normalize_strips_punctuation(self) -> None:
        self.assertEqual(self.ab.normalize(" 1,400 元， 一个月。"), "1400元一个月")

    def test_repetition_count_counts_adjacent_duplicates(self) -> None:
        self.assertEqual(self.ab.repetition_count(["甲", "甲", "乙", "乙", "甲"]), 4)

    def test_price_and_wechat_detection(self) -> None:
        self.assertTrue(self.ab.has_price(["月租 1200 元"]))
        self.assertFalse(self.ab.has_price(["稍后给您发资料"]))
        self.assertTrue(self.ab.has_wechat(["加个微信吧"]))

    def test_percentile_uses_index_method(self) -> None:
        self.assertEqual(self.ab.percentile([100, 200, 300, 400], 50), 200)
        self.assertIsNone(self.ab.percentile([], 50))


if __name__ == "__main__":
    unittest.main()
