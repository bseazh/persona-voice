"""M8 Route B hardening tests: payload size guards + agent.py dual-track routing.

Zero-token / zero-network: uses HeuristicRuleExtractor and the pure
``resolve_orchestrator_route`` function extracted from services/agent/agent.py
(AST-extracted so the test never imports livekit).
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.inquiry.channels import LiveKitGoalAdapter
from services.inquiry.main_agent import compile_call_tasks, parse_requirement
from services.inquiry.phone_agent import HeuristicRuleExtractor

AGENT_PY = Path(__file__).resolve().parents[2] / "services/agent/agent.py"
PAYLOAD_LIMIT = 20 * 1024  # consult-agent audit payload hard cap


def _load_resolve_orchestrator_route():
    """Real resolve_orchestrator_route via direct import（Phase 1 计划 1.9：删除切源码执行写法）。

    导入 agent.py 有模块级副作用（load_dotenv 会把 .env 灌进 os.environ），
    这会污染其它测试（例如 verifier 的「缺表 ID 必须报错」）。导入前后对
    os.environ 做快照还原，保证导入不改变测试进程的环境。
    """
    import os
    import sys

    before = set(os.environ.keys())
    agent_dir = AGENT_PY.parent
    if str(agent_dir) not in sys.path:
        sys.path.insert(0, str(agent_dir))
    from services.agent.agent import resolve_orchestrator_route

    for key in set(os.environ.keys()) - before:
        os.environ.pop(key, None)
    return resolve_orchestrator_route


def _make_adapter(audit) -> LiveKitGoalAdapter:
    intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
    call_task = compile_call_tasks(intake.spec)[0]
    return LiveKitGoalAdapter(
        call_task,
        extractor=HeuristicRuleExtractor(),
        audit=audit,
        channel="l3_sip_phone",
        debounce_seconds=0.01,
    )


class M8GoalPayloadSizeGuardTests(unittest.TestCase):
    """Route B 上报通道体积护栏：goal_manager_updated 精简、v2_call_result 剔 transcript。"""

    COMPACT_GOAL_KEYS = {"key", "offer_id", "label", "status", "value", "is_dynamic", "evidence"}

    def test_goal_manager_updated_is_compact_and_far_below_20kb(self) -> None:
        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            adapter = _make_adapter(lambda name, payload: audits.append((name, payload)))
            adapter.note_assistant("您好，想了解工作站租赁。")
            adapter.on_user_transcript(
                "能做，4070有2台现货，半年租1000一个月含税，付款后明天能到深圳现场，"
                "另外低配要另收200元管理费，押金押三付一。"
            )
            await asyncio.sleep(0.08)
            await adapter.aclose()

        asyncio.run(_run())

        updates = [p for name, p in audits if name == "goal_manager_updated"]
        self.assertTrue(updates, "每轮有账本变化时必须上报 goal_manager_updated")
        payload = updates[-1]
        # 精简版 goals：白名单字段 + 截断证据；offer_labels 必须在场。
        self.assertIn("goals", payload)
        self.assertIn("offer_labels", payload)
        self.assertIn("done", payload)
        self.assertIn("total", payload)
        self.assertIsInstance(payload["offer_labels"], dict)
        self.assertTrue(payload["goals"])
        for goal in payload["goals"]:
            self.assertEqual(set(goal.keys()), self.COMPACT_GOAL_KEYS)
            if goal["evidence"] is not None:
                self.assertLessEqual(len(goal["evidence"]), 80)
        serialized = json.dumps(payload, ensure_ascii=False)
        size = len(serialized.encode("utf-8"))
        self.assertLess(size, 8192, "goal_manager_updated 必须远小于 20KB（精简版 goals）")
        self.assertLess(size, PAYLOAD_LIMIT, "goal_manager_updated 硬上限 20KB")

    def test_aclose_v2_call_result_keeps_transcript_and_spills_over_20kb(self) -> None:
        """FR-009：逐字稿不再清空；整条事件超 20KB 时由事件账簿落文件、只回传引用。"""
        from services.agent import consultation_voice as cv

        long_filler = "这个配置的话我们是企业实体机，发票合同维保都可以，" * 25  # ~600+ chars/turn

        async def _run() -> tuple[dict, dict, int]:
            with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, {"INQUIRY_EVENT_SPILL_DIR": str(Path(tmp) / "spill")}
            ), patch.object(cv, "ROOT", Path(tmp)):
                journal = cv.VoiceJournal("room-m8")
                try:
                    adapter = _make_adapter(journal.emit)
                    adapter.note_assistant("您好，想了解工作站租赁。")
                    for i in range(45):
                        adapter.on_user_transcript(
                            f"{long_filler}低配4070半年租1000含税，第{i}轮补充说明。"
                        )
                        await asyncio.sleep(0.0)
                    await asyncio.sleep(0.05)
                    raw = adapter.export_call_result()
                    self.assertTrue(raw.transcript, "导出的 CallResult 必须带逐字稿")
                    await adapter.aclose()
                    records = [
                        json.loads(p.read_text("utf-8")) for p in journal.directory.glob("*.json")
                    ]
                    record = next(r for r in records if r["action"] == "v2_call_result")
                    stored = json.loads(
                        (Path(tmp) / "spill" / record["payload"]["ref"]).read_text("utf-8")
                    )
                    return record, stored, len(raw.transcript)
                finally:
                    await journal.http.close()

        record, stored, transcript_turns = asyncio.run(_run())

        self.assertTrue(record["payload"]["spilled"], "超过 20KB 的 payload 必须落文件")
        self.assertEqual(
            len(stored["call_result"]["transcript"]),
            transcript_turns,
            "落文件的逐字稿必须完整，不能再被清空",
        )
        self.assertLess(
            len(json.dumps(record["payload"], ensure_ascii=False)),
            PAYLOAD_LIMIT,
            "回传的事件本体必须严格 < 20KB，避免触发 consult-agent 上限",
        )


class M8DualTrackRoutingTests(unittest.TestCase):
    """agent.py 路由：dict call_task_spec → V2；阶段 6.3 删除 V1 路线 A 后无回退。"""

    def setUp(self) -> None:
        self.resolve = _load_resolve_orchestrator_route()

    def test_dict_call_task_spec_enables_v2_goal_adapter(self) -> None:
        for route in ("pipeline-minimax", "qwen-realtime"):
            self.assertEqual(
                self.resolve(route, object(), None, {"call_task_spec": {"supplier_id": "s1"}}),
                "v2_goal_adapter",
                f"route={route} 含 dict call_task_spec 必须启用 V2",
            )

    def test_without_call_task_spec_stays_unrouted(self) -> None:
        """V1 路线 A（question_outline 编排）已随阶段 6.3 删除：只剩自由对话，不挂编排器。"""
        self.assertIsNone(
            self.resolve(
                "pipeline-minimax", object(), "采购话术", {"question_outline": ["q1", "q2"]}
            ),
            "无 call_task_spec 时不再回退 V1 路线 A",
        )

    def test_non_dict_call_task_spec_falls_back_to_none(self) -> None:
        self.assertIsNone(
            self.resolve(
                "pipeline-minimax", object(), "采购话术",
                {"call_task_spec": "corrupt", "question_outline": ["q1"]},
            ),
            "非 dict 的 call_task_spec 视为无效，不挂任何编排器",
        )

    def test_plain_pipeline_route_and_no_journal_stay_unrouted(self) -> None:
        spec = {"call_task_spec": {"supplier_id": "s1"}}
        self.assertIsNone(self.resolve("pipeline", object(), None, spec), "非咨询路线不挂编排器")
        self.assertIsNone(self.resolve("pipeline-minimax", None, None, spec), "无 journal 不挂编排器")
        self.assertIsNone(
            self.resolve("pipeline-minimax", object(), None, {}),
            "既无 spec 也无 outline 时不挂任何编排器",
        )


if __name__ == "__main__":
    unittest.main()
