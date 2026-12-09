"""Phase 5 · 任务队列搬到服务端：现有行为钉住测试（code-align-tests）。

重构前钉住 ``supplier_sessions`` 表上任务队列将要依赖的现有保证：

1. ``status`` 列 DDL 默认 ``pending``，``save_session`` 默认 ``in_progress``；
2. ``load_sessions`` 支持按 status / supplier 过滤，按 updated_at 升序返回；
3. 旧状态值（``in_progress`` / ``completed``）原样读写——队列层的新五值约定
   只在读取侧做别名映射，写入路径行为不变；
4. ``restore_checkpoint`` 一次带回任务下全部会话。

全部使用 ``:memory:``，不在仓库里产生 ``data/*.db`` 文件。
"""
from __future__ import annotations

import unittest

from services.inquiry.main_agent import load_profile
from services.inquiry.runtime import SQLiteCheckpointer
from services.inquiry.schemas import CallResult, HangupReason, OfferQuote


def _make_result(task_id: str, supplier_id: str, supplier_name: str) -> CallResult:
    return CallResult(
        call_task_id=f"{task_id}__{supplier_id}",
        parent_task_id=task_id,
        supplier_id=supplier_id,
        supplier_name=supplier_name,
        channel="l1_text",
        business_match="matched",
        hangup_reason=HangupReason.NORMAL_COMPLETION,
        offers=[
            OfferQuote(
                offer_id="low_4070",
                subject_label="低配 · RTX 4070 12GB",
                term_months=12,
                monthly_rent=900.0,
            )
        ],
    )


class SupplierSessionStatusDefaultsTests(unittest.TestCase):
    """现有取值核对：DDL 默认 pending，save_session 默认 in_progress。"""

    def test_status_column_defaults_to_pending_in_ddl(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            cols = {
                row[1]: row[4]
                for row in cp._conn.execute("PRAGMA table_info(supplier_sessions)").fetchall()
            }
            self.assertEqual(cols["status"], "'pending'")

    def test_save_session_defaults_to_in_progress(self) -> None:
        spec = load_profile("workstation_rental")
        with SQLiteCheckpointer(":memory:") as cp:
            cp.save_task(spec)
            saved = cp.save_session("s1", spec.task_id, "sup_youyi")
            self.assertEqual(saved["status"], "in_progress")
            loaded = cp.load_sessions(spec.task_id)
            self.assertEqual(loaded[0]["status"], "in_progress")

    def test_legacy_status_values_round_trip_unchanged(self) -> None:
        """旧值 in_progress / completed 原样读写，队列层读取侧再做别名映射。"""
        spec = load_profile("workstation_rental")
        with SQLiteCheckpointer(":memory:") as cp:
            cp.save_task(spec)
            cp.save_session("s1", spec.task_id, "sup_youyi", status="in_progress")
            cp.save_session("s2", spec.task_id, "sup_lenovo_daas", status="completed")
            statuses = {s["session_id"]: s["status"] for s in cp.load_sessions(spec.task_id)}
            self.assertEqual(statuses, {"s1": "in_progress", "s2": "completed"})

    def test_load_sessions_filters_by_status(self) -> None:
        spec = load_profile("workstation_rental")
        with SQLiteCheckpointer(":memory:") as cp:
            cp.save_task(spec)
            cp.save_session("s1", spec.task_id, "sup_youyi", status="completed")
            cp.save_session("s2", spec.task_id, "sup_edianyun", status="in_progress")
            done = cp.load_sessions(spec.task_id, status="completed")
            self.assertEqual([s["session_id"] for s in done], ["s1"])
            active = cp.load_sessions(spec.task_id, status="in_progress")
            self.assertEqual([s["session_id"] for s in active], ["s2"])


class SessionOrderingTests(unittest.TestCase):
    """队列取「下一家」依赖的排序保证：updated_at 升序，session_id 升序兜底。"""

    def test_load_sessions_ordered_by_updated_at_asc(self) -> None:
        spec = load_profile("workstation_rental")
        with SQLiteCheckpointer(":memory:") as cp:
            cp.save_task(spec)
            cp.save_session("s_b", spec.task_id, "sup_lenovo_daas", status="in_progress")
            cp.save_session("s_a", spec.task_id, "sup_youyi", status="in_progress")
            # s_a 更新更晚，应排在 s_b 前面（updated_at 升序）。
            ordered = cp.load_sessions(spec.task_id)
            self.assertEqual([s["session_id"] for s in ordered], ["s_b", "s_a"])

    def test_restore_checkpoint_includes_all_sessions(self) -> None:
        spec = load_profile("workstation_rental")
        with SQLiteCheckpointer(":memory:") as cp:
            cp.save_task(spec)
            cp.save_session(
                "s1", spec.task_id, "sup_youyi", status="completed",
                result=_make_result(spec.task_id, "sup_youyi", "优易电脑租赁"),
            )
            cp.save_session("s2", spec.task_id, "sup_edianyun", status="in_progress")
            restored = cp.restore_checkpoint(spec.task_id)
            assert restored is not None
            self.assertEqual(len(restored["sessions"]), 2)
            by_id = {s["session_id"]: s for s in restored["sessions"]}
            self.assertEqual(by_id["s1"]["status"], "completed")
            self.assertIsNotNone(by_id["s1"]["result"])
            self.assertEqual(by_id["s2"]["status"], "in_progress")
            self.assertIsNone(by_id["s2"]["result"])


if __name__ == "__main__":
    unittest.main()
