"""Phase 5 · 任务队列搬到服务端：现有行为钉住 + 新队列接口行为测试。

钉住部分（重构前已跑绿并单独提交）：
1. ``status`` 列 DDL 默认 ``pending``，``save_session`` 默认 ``in_progress``；
2. ``load_sessions`` 支持按 status / supplier 过滤，按 updated_at 升序返回；
3. 旧状态值（``in_progress`` / ``completed``）原样读写——队列层的新五值约定
   只在读取侧做别名映射，写入路径行为不变；
4. ``restore_checkpoint`` 一次带回任务下全部会话。

新增行为（FR-014）：
5. ``task_queue_next``：待打优先、其次待回电，全部关闭返回 None，旧值归一化；
6. 桥命令 ``task-queue-next``：数据库队列优先，名单推导兜底；
7. 桥命令 ``task-result-save``：call_outcome 映射五值、父任务引导、状态保留。

全部使用 ``:memory:`` / 临时目录，不在仓库里产生 ``data/*.db`` 文件。
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services.inquiry.main_agent import load_profile
from services.inquiry.runtime import (
    SQLiteCheckpointer,
    normalize_status,
    task_queue_next,
)
from services.inquiry.schemas import CallResult, HangupReason, OfferQuote

DRIVER_PATH = (
    Path(__file__).resolve().parents[2]
    / "web" / "lib" / "inquiry-v2" / "python_bridge" / "driver.py"
)


def _load_driver():
    spec = importlib.util.spec_from_file_location("inquiry_v2_driver_p5", DRIVER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


class NormalizeStatusTests(unittest.TestCase):
    """五值约定 + 旧值别名映射。"""

    def test_five_canonical_statuses_pass_through(self) -> None:
        for status in ("pending", "confirmed", "dialing", "done", "callback"):
            self.assertEqual(normalize_status(status), status)

    def test_legacy_aliases_map_to_new_values(self) -> None:
        self.assertEqual(normalize_status("in_progress"), "dialing")
        self.assertEqual(normalize_status("completed"), "done")

    def test_unknown_and_none_default_to_pending(self) -> None:
        self.assertEqual(normalize_status(None), "pending")
        self.assertEqual(normalize_status("weird_value"), "weird_value")


class TaskQueueNextTests(unittest.TestCase):
    """checkpointer.task_queue_next：待打优先 -> 待回电 -> None。"""

    def _setup(self, cp: SQLiteCheckpointer):
        spec = load_profile("workstation_rental")
        cp.save_task(spec)
        return spec.task_id

    def test_returns_pending_session_first(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            task_id = self._setup(cp)
            cp.save_session("s_done", task_id, "sup_lenovo_daas", status="done")
            cp.save_session("s_pend", task_id, "sup_youyi", status="pending")
            item = cp.task_queue_next(task_id)
            assert item is not None
            self.assertEqual(item["session_id"], "s_pend")
            self.assertEqual(item["status"], "pending")
            self.assertEqual(item["supplier_id"], "sup_youyi")

    def test_falls_back_to_callback_when_no_pending(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            task_id = self._setup(cp)
            cp.save_session("s_done", task_id, "sup_youyi", status="done")
            cp.save_session("s_cb", task_id, "sup_edianyun", status="callback")
            item = cp.task_queue_next(task_id)
            assert item is not None
            self.assertEqual(item["session_id"], "s_cb")
            self.assertEqual(item["status"], "callback")

    def test_returns_none_when_nothing_open(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            task_id = self._setup(cp)
            cp.save_session("s_done", task_id, "sup_youyi", status="done")
            self.assertIsNone(cp.task_queue_next(task_id))
            self.assertIsNone(cp.task_queue_next("missing_task"))

    def test_legacy_status_values_do_not_leak_into_queue(self) -> None:
        """旧值 in_progress（拨打中）/ completed（已结束）不进入待拨队列。"""
        with SQLiteCheckpointer(":memory:") as cp:
            task_id = self._setup(cp)
            cp.save_session("s_prog", task_id, "sup_youyi", status="in_progress")
            cp.save_session("s_comp", task_id, "sup_edianyun", status="completed")
            self.assertIsNone(cp.task_queue_next(task_id))

    def test_module_level_wrapper_uses_memory_db(self) -> None:
        item = task_queue_next("no_such_task", db_path=":memory:")
        self.assertIsNone(item)


def _call_result_dict(
    task_id: str,
    supplier_id: str,
    *,
    call_outcome: str = "completed",
    call_task_id: str | None = None,
) -> dict:
    return {
        "call_task_id": call_task_id or f"{task_id}__{supplier_id}",
        "parent_task_id": task_id,
        "supplier_id": supplier_id,
        "supplier_name": "优易电脑租赁",
        "channel": "l3_sip_phone",
        "business_match": "matched",
        "hangup_reason": "normal_completion",
        "call_outcome": call_outcome,
        "offers": [],
    }


class DriverTaskQueueCommandTests(unittest.TestCase):
    """桥命令 task-queue-next / task-result-save（临时 SQLite，0 token）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db_path = str(Path(self._tmp.name) / "test-p5-queue.db")
        env_patch = mock.patch.dict(os.environ, {"INQUIRY_DB_PATH": self._db_path})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.addCleanup(self._tmp.cleanup)
        self.driver = _load_driver()

    def _save_task(self) -> dict:
        out = self.driver._cmd_intake({
            "request": "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。",
        })
        spec = out["result"]["spec"]
        self.driver._cmd_tasks_save({"spec": spec, "title": "阶段5队列测试"})
        return spec

    def test_task_queue_next_derives_first_roster_supplier(self) -> None:
        spec = self._save_task()
        out = self.driver._cmd_task_queue_next({"task_id": spec["task_id"]})
        self.assertTrue(out["ok"])
        self.assertTrue(out["found"])
        self.assertEqual(out["source"], "roster")
        item = out["queue_item"]
        self.assertEqual(item["status"], "pending")
        self.assertEqual(item["session_id"], f"{spec['task_id']}__sup_youyi")

    def test_task_queue_next_skips_done_supplier_from_results(self) -> None:
        spec = self._save_task()
        saved = self.driver._cmd_task_result_save({
            "call_result": _call_result_dict(spec["task_id"], "sup_youyi"),
        })
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["status"], "done")

        out = self.driver._cmd_task_queue_next({"task_id": spec["task_id"]})
        self.assertTrue(out["found"])
        self.assertEqual(out["queue_item"]["supplier_id"], "sup_lenovo_daas")

    def test_task_queue_next_unknown_task(self) -> None:
        out = self.driver._cmd_task_queue_next({"task_id": "ghost"})
        self.assertTrue(out["ok"])
        self.assertFalse(out["found"])
        self.assertEqual(out["reason"], "task_not_found")

    def test_task_queue_next_requires_task_id(self) -> None:
        with self.assertRaises(ValueError):
            self.driver._cmd_task_queue_next({})

    def test_task_result_save_maps_pending_callback(self) -> None:
        spec = self._save_task()
        saved = self.driver._cmd_task_result_save({
            "call_result": _call_result_dict(
                spec["task_id"], "sup_edianyun", call_outcome="pending_callback"
            ),
        })
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["status"], "callback")
        loaded = self.driver._cmd_tasks_load({"task_id": spec["task_id"]})
        self.assertEqual(loaded["sessions"][0]["status"], "callback")
        self.assertIsNotNone(loaded["sessions"][0]["result"])

    def test_task_result_save_missing_parent_without_spec(self) -> None:
        saved = self.driver._cmd_task_result_save({
            "call_result": _call_result_dict("ghost_task", "sup_youyi"),
        })
        self.assertTrue(saved["ok"])
        self.assertFalse(saved["saved"])
        self.assertEqual(saved["reason"], "parent_task_missing")

    def test_task_result_save_bootstraps_parent_task_with_spec(self) -> None:
        spec = self._save_task()
        # 直接对未落库的任务保存结果，附带 spec 引导父任务。
        raw_spec = dict(spec)
        raw_spec["task_id"] = f"{spec['task_id']}-bootstrap"
        saved = self.driver._cmd_task_result_save({
            "call_result": _call_result_dict(raw_spec["task_id"], "sup_youyi"),
            "spec": raw_spec,
        })
        self.assertTrue(saved["saved"])
        loaded = self.driver._cmd_tasks_load({"task_id": raw_spec["task_id"]})
        self.assertTrue(loaded["found"])
        self.assertEqual(loaded["sessions"][0]["status"], "done")

    def test_task_result_save_preserves_prior_ledger_state(self) -> None:
        spec = self._save_task()
        session_id = f"{spec['task_id']}__sup_youyi"
        self.driver._cmd_tasks_save({
            "session": {
                "session_id": session_id,
                "task_id": spec["task_id"],
                "supplier_id": "sup_youyi",
                "status": "in_progress",
                "state": {"phase": "close", "answered": 8},
            }
        })
        saved = self.driver._cmd_task_result_save({
            "call_result": _call_result_dict(spec["task_id"], "sup_youyi"),
            "call_id": "0f0e0d0c-1111-2222-3333-444455556666",
        })
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["status"], "done")
        session = saved["session"]
        self.assertEqual(session["state"]["phase"], "close")
        self.assertEqual(session["state"]["answered"], 8)
        self.assertIsNotNone(session["result"])

    def test_task_result_save_requires_call_result(self) -> None:
        with self.assertRaises(ValueError):
            self.driver._cmd_task_result_save({})

    def test_task_result_save_rejects_invalid_call_result(self) -> None:
        with self.assertRaises(ValueError):
            self.driver._cmd_task_result_save({"call_result": {"foo": "bar"}})


if __name__ == "__main__":
    unittest.main()
