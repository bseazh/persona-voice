"""Phase 0（0.1）行为测试：四类痛点指标聚合函数。

eval_turn_metrics.py 的四类指标计算抽成纯函数 compute_metrics，输入是回合
轨迹记录列表（与 eval_hard_scenarios 的 results 同构），输出四类指标。
这里通过接口验证聚合行为，不切源码、不读源码断言文字。

四类指标：
- 复读与机器腔：重复提问轮数占比；含机器腔表达回复轮数占比
- 被打断：被打断轮数占比；被打断后丢弃的音频时长
- 开场与接话：首字时延与端到端时延的中位数与 95 分位
- 记错漏记：已确认字段与标准答案一致率
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.eval_turn_metrics import compute_metrics, percentile  # noqa: E402


def _rec(**kwargs):
    base = {
        "repeated": False,
        "robotic_hits": 0,
        "interrupted": False,
        "discarded_audio_ms": 0.0,
        "ttft_ms": None,
        "e2e_ms": None,
        "field_correct": None,  # 记错漏记：本轮字段是否与标准答案一致（None=无标准答案）
    }
    base.update(kwargs)
    return base


class PercentileTests(unittest.TestCase):
    def test_empty_returns_zero(self) -> None:
        self.assertEqual(percentile([], 50), 0.0)

    def test_p50_and_p95(self) -> None:
        values = [100, 200, 300, 400, 500]
        self.assertEqual(percentile(values, 50), 300)
        self.assertEqual(percentile(values, 95), 500)

    def test_ignores_none(self) -> None:
        # 索引法口径（与 eval_hard_scenarios 一致）：[100, 300] 的 P50 取 int(2*0.5)=1 → 300。
        self.assertEqual(percentile([100, None, 300], 50), 300)


class ComputeMetricsTests(unittest.TestCase):
    def test_empty_records(self) -> None:
        m = compute_metrics([])
        self.assertEqual(m["total_turns"], 0)
        self.assertEqual(m["repetition_rate"], 0.0)
        self.assertEqual(m["robotic_rate"], 0.0)

    def test_repetition_and_robotic_rates(self) -> None:
        records = [
            _rec(repeated=True, robotic_hits=1),
            _rec(repeated=False, robotic_hits=0),
            _rec(repeated=True, robotic_hits=2),
            _rec(repeated=False, robotic_hits=0),
        ]
        m = compute_metrics(records)
        self.assertEqual(m["total_turns"], 4)
        self.assertAlmostEqual(m["repetition_rate"], 0.5)
        self.assertAlmostEqual(m["robotic_rate"], 0.5)

    def test_interruption_rate_and_discarded_audio(self) -> None:
        records = [
            _rec(interrupted=True, discarded_audio_ms=800),
            _rec(interrupted=True, discarded_audio_ms=400),
            _rec(interrupted=False, discarded_audio_ms=0),
            _rec(interrupted=False, discarded_audio_ms=0),
        ]
        m = compute_metrics(records)
        self.assertAlmostEqual(m["interruption_rate"], 0.5)
        self.assertEqual(m["discarded_audio_ms_total"], 1200)
        self.assertEqual(m["discarded_audio_ms_mean"], 300)

    def test_latency_median_and_p95(self) -> None:
        records = [
            _rec(ttft_ms=100, e2e_ms=500),
            _rec(ttft_ms=200, e2e_ms=600),
            _rec(ttft_ms=300, e2e_ms=700),
            _rec(ttft_ms=400, e2e_ms=800),
            _rec(ttft_ms=500, e2e_ms=900),
        ]
        m = compute_metrics(records)
        self.assertEqual(m["ttft_p50_ms"], 300)
        self.assertEqual(m["ttft_p95_ms"], 500)
        self.assertEqual(m["e2e_p50_ms"], 700)
        self.assertEqual(m["e2e_p95_ms"], 900)

    def test_field_accuracy(self) -> None:
        records = [
            _rec(field_correct=True),
            _rec(field_correct=True),
            _rec(field_correct=False),
            _rec(field_correct=None),  # 无标准答案的轮不参与分母
        ]
        m = compute_metrics(records)
        self.assertEqual(m["field_checked"], 3)
        self.assertAlmostEqual(m["field_accuracy"], 2 / 3, places=3)

    def test_field_accuracy_no_checked(self) -> None:
        m = compute_metrics([_rec(field_correct=None), _rec()])
        self.assertEqual(m["field_checked"], 0)
        self.assertEqual(m["field_accuracy"], 0.0)

    def test_metrics_have_four_groups(self) -> None:
        m = compute_metrics([_rec()])
        for key in (
            "repetition_rate", "robotic_rate",              # 复读与机器腔
            "interruption_rate", "discarded_audio_ms_mean",  # 被打断
            "ttft_p50_ms", "e2e_p95_ms",                     # 开场与接话
            "field_accuracy",                                # 记错漏记
        ):
            self.assertIn(key, m)


if __name__ == "__main__":
    unittest.main()
