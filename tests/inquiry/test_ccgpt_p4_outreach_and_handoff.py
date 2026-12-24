"""CCGPT P4 Task 3 tests: pluggable WeCom/SMS/Webhook outreach adapters and 4-strategy handoff router."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from services.delivery.crm_store import CrmStore
from services.delivery.handoff_router import AgentSeat, HandoffRouter
from services.delivery.outreach_adapters import (
    MockSmsSender,
    MockWebhookNotifier,
    MockWeComNotifier,
    OutreachDispatcher,
)


class _FailingAdapter:
    channel = "webhook"

    def send(self, event: str, payload: dict) -> str:
        raise RuntimeError("boom_timeout")


class TestOutreachAndHandoff(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "test-p4-outreach.db")
        self.store = CrmStore(db_path=self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_outreach_dispatcher_mock_logs_and_isolates_failing_adapter(self) -> None:
        dispatcher = OutreachDispatcher(
            store=self.store,
            adapters=[
                _FailingAdapter(),
                MockWeComNotifier(),
                MockSmsSender(),
                MockWebhookNotifier(),
            ],
        )

        records = dispatcher.dispatch(
            "A_intent",
            {"phone": "13800000000", "supplier": "优易科技", "summary": "有现货可加微信"},
        )

        self.assertEqual(len(records), 4)
        self.assertEqual(records[0].status, "failed")
        self.assertIn("boom_timeout", records[0].detail)
        for rec in records[1:]:
            self.assertEqual(rec.status, "ok")

        logs = self.store.list_outreach_logs()
        self.assertEqual(len(logs), 4)
        statuses = sorted(log["status"] for log in logs)
        self.assertEqual(statuses, ["failed", "ok", "ok", "ok"])

    def test_handoff_router_fixed_queue_round_robin_idle(self) -> None:
        cst = timezone(timedelta(hours=8))
        now = datetime(2026, 12, 24, 14, 0, tzinfo=cst)
        agents = [
            AgentSeat(agent_id="a1", name="坐席甲", available=True, active_calls=3, active_start_hour=9, active_end_hour=18),
            AgentSeat(agent_id="a2", name="坐席乙", available=True, active_calls=0, active_start_hour=9, active_end_hour=18),
            AgentSeat(agent_id="a3", name="坐席丙", available=True, active_calls=1, active_start_hour=9, active_end_hour=18),
        ]
        router = HandoffRouter()

        fixed = router.select_agent(agents, strategy="fixed", now=now, fixed_agent_id="a3")
        assert fixed is not None
        self.assertEqual(fixed.agent_id, "a3")

        queued = router.select_agent(agents, strategy="queue", now=now)
        assert queued is not None
        self.assertEqual(queued.agent_id, "a1")

        rr1 = router.select_agent(agents, strategy="round_robin", now=now)
        rr2 = router.select_agent(agents, strategy="round_robin", now=now)
        rr3 = router.select_agent(agents, strategy="round_robin", now=now)
        rr4 = router.select_agent(agents, strategy="round_robin", now=now)
        assert rr1 and rr2 and rr3 and rr4
        self.assertEqual([rr1.agent_id, rr2.agent_id, rr3.agent_id, rr4.agent_id], ["a1", "a2", "a3", "a1"])

        idle = router.select_agent(agents, strategy="idle", now=now)
        assert idle is not None
        self.assertEqual(idle.agent_id, "a2")

    def test_handoff_router_returns_none_outside_active_window(self) -> None:
        cst = timezone(timedelta(hours=8))
        night = datetime(2026, 12, 24, 22, 0, tzinfo=cst)
        agents = [
            AgentSeat(agent_id="a1", name="坐席甲", available=True, active_calls=0, active_start_hour=9, active_end_hour=18),
        ]
        router = HandoffRouter()
        self.assertIsNone(router.select_agent(agents, strategy="idle", now=night))


if __name__ == "__main__":
    unittest.main()
