"""Deterministic 0-token tests for the M5/T5.2 cross-industry blind scenario set.

4 industries (C01 cleaning / C02 CNC / C03 compressor-profile / C04 team building):
scenario contract validation, mock-LLM dynamic compilation → GoalLedger
instantiation, offline live-session roundtrip on a dynamically compiled spec, and
the zero-new-industry-hardcoding static check over goal_manager/ + phone_agent/.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from services.inquiry.channels.live_session import (
    finish_live_session,
    start_live_session,
    step_live_session,
)
from services.inquiry.goal_manager import GoalLedger
from services.inquiry.main_agent import parse_requirement_universal, validate_dynamic_spec
from services.inquiry.schemas import CallTaskSpec, SupplierRef

SCENARIOS_PATH = Path(__file__).resolve().parent / "l1_scenarios" / "cross_industry_4.json"
GOAL_MANAGER_DIR = Path(__file__).resolve().parents[2] / "services/inquiry/goal_manager"
PHONE_AGENT_DIR = Path(__file__).resolve().parents[2] / "services/inquiry/phone_agent"

# M5 SPEC 硬门禁：测试集 2 的全新行业词不得出现在 goal_manager/ 与 phone_agent/ 源码中。
NEW_INDUSTRY_KEYWORDS = ("保洁", "团建", "CNC", "铝合金", "阿姨", "耗材", "公差", "阳极氧化")


def _load_scenarios() -> dict:
    return json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))


def _fake_llm(payload: dict):
    body = json.dumps(payload, ensure_ascii=False)
    return lambda prompt: body


def _compile_from_scenario(scenario: dict):
    """Compile the scenario's mock payload the exact way the live path would."""
    return parse_requirement_universal(
        scenario["user_text"],
        mode="live",
        llm_complete=_fake_llm(scenario["mock_compile"]),
    )


class ScenarioContractTests(unittest.TestCase):
    def test_four_scenarios_with_required_contract(self) -> None:
        data = _load_scenarios()
        ids = [s["id"] for s in data["scenarios"]]
        self.assertEqual(ids, ["C01", "C02", "C03", "C04"])
        for scenario in data["scenarios"]:
            self.assertTrue(scenario["user_text"].strip(), scenario["id"])
            # 真实对话轮数 3~6。
            self.assertTrue(3 <= len(scenario["supplier_script"]) <= 6, scenario["id"])
            self.assertIn("business_match", scenario["assertions"], scenario["id"])
            self.assertTrue(scenario["assertions"]["must_quote_values"], scenario["id"])
        expected_profiles = {
            "C01": None, "C02": None, "C03": "equipment_purchase", "C04": None,
        }
        actual = {s["id"]: s["expected_profile"] for s in data["scenarios"]}
        self.assertEqual(actual, expected_profiles)
        self.assertGreaterEqual(data["rate_limit_seconds"], 2.5)


class DynamicCompileBlindTests(unittest.TestCase):
    """C01/C02/C04 mock 编译 + C03 Profile 命中，全部可直接实例化 GoalLedger。"""

    def _assert_runnable(self, scenario: dict) -> None:
        intake = _compile_from_scenario(scenario)
        self.assertIsNone(intake.matched_profile, scenario["id"])
        self.assertEqual(intake.parser_source, "llm", scenario["id"])
        fields = intake.spec.target_fields
        self.assertGreaterEqual(len(fields), scenario["min_fields"], scenario["id"])
        self.assertLessEqual(len(fields), 8, scenario["id"])
        validate_dynamic_spec(intake.spec)
        call_task = CallTaskSpec.from_inquiry_task(
            intake.spec,
            SupplierRef(supplier_id="sup_blind", name="盲测供应商", phone="07550000000"),
            call_task_id=f"blind_{scenario['id']}",
        )
        ledger = GoalLedger.from_call_task(call_task)
        self.assertEqual(len(ledger.goals), len(fields), scenario["id"])

    def test_c01_cleaning_mock_compile_is_runnable(self) -> None:
        self._assert_runnable(self._scenario("C01"))

    def test_c02_cnc_mock_compile_is_runnable(self) -> None:
        self._assert_runnable(self._scenario("C02"))

    def test_c04_team_building_mock_compile_is_runnable(self) -> None:
        self._assert_runnable(self._scenario("C04"))

    def test_c03_hits_builtin_profile(self) -> None:
        scenario = self._scenario("C03")
        intake = parse_requirement_universal(scenario["user_text"], mode="offline")
        self.assertEqual(intake.matched_profile, "equipment_purchase")
        self.assertEqual(intake.spec.profile_id, "equipment_purchase")
        self.assertEqual(len(intake.spec.target_fields), 4)
        self.assertEqual(
            [f.id for f in intake.spec.target_fields],
            ["supply_available", "unit_price_tax_included", "delivery_lead_time", "warranty_terms"],
        )

    def _scenario(self, scenario_id: str) -> dict:
        data = _load_scenarios()
        return next(s for s in data["scenarios"] if s["id"] == scenario_id)


class OfflineLiveSessionRoundtripTests(unittest.TestCase):
    """动态编译 spec 喂入 live_session 离线模式：链路全程不抛、CallResult 可产出。"""

    def test_c01_dynamic_spec_survives_full_offline_session(self) -> None:
        scenario = self._scenario("C01")
        intake = _compile_from_scenario(scenario)
        call_task = CallTaskSpec.from_inquiry_task(
            intake.spec,
            SupplierRef(
                supplier_id="sup_clean_ut",
                name="深圳某保洁服务有限公司",
                phone="07550000001",
            ),
            call_task_id="ut_c01_session",
        )
        import asyncio
        from services.inquiry.channels.live_session import LiveSessionState

        async def _run():
            opened = await start_live_session(call_task, mode="offline")
            state = LiveSessionState.model_validate(opened["state"])
            self.assertTrue(state.transcript)  # Agent B 开场白已入稿
            for line in scenario["supplier_script"]:
                stepped = await step_live_session(state, line)
                state = LiveSessionState.model_validate(stepped["state"])
            return await finish_live_session(state)

        finished = asyncio.run(_run())
        result = finished["call_result"]
        self.assertEqual(result["call_task_id"], "ut_c01_session")
        # 动态字段的启发式提取器不认识，但 transcript 必须完整保留供应商原话。
        transcript_text = json.dumps(result["transcript"], ensure_ascii=False)
        self.assertIn("包月费用6000元", transcript_text)

    def _scenario(self, scenario_id: str) -> dict:
        data = _load_scenarios()
        return next(s for s in data["scenarios"] if s["id"] == scenario_id)


class ZeroHardcodingGateTests(unittest.TestCase):
    """硬门禁：goal_manager/ 与 phone_agent/ 不得包含新行业硬编码词。"""

    def test_no_new_industry_keywords_in_core_engines(self) -> None:
        offenders: list[str] = []
        for base in (GOAL_MANAGER_DIR, PHONE_AGENT_DIR):
            for py in sorted(base.glob("*.py")):
                text = py.read_text(encoding="utf-8")
                for keyword in NEW_INDUSTRY_KEYWORDS:
                    if re.search(keyword, text):
                        offenders.append(f"{py.name}:{keyword}")
        self.assertEqual(offenders, [], f"核心引擎出现新行业硬编码词: {offenders}")

    def test_dynamic_spec_needs_no_engine_changes(self) -> None:
        """C02 编译产物在零引擎改动前提下可跑通分派（goals 按 order/depends 实例化）。"""
        scenario = self._scenario("C02")
        intake = _compile_from_scenario(scenario)
        call_task = CallTaskSpec.from_inquiry_task(
            intake.spec,
            SupplierRef(supplier_id="sup_cnc_ut", name="东莞某CNC加工厂", phone="07550000002"),
            call_task_id="ut_c02_dispatch",
        )
        ledger = GoalLedger.from_call_task(call_task)
        supplier_goal_ids = {
            goal.field_id for goal in ledger.goals.values() if goal.offer_id == "supplier"
        }
        offer_goal_ids = {
            goal.field_id for goal in ledger.goals.values() if goal.offer_id != "supplier"
        }
        expected_offer = {f.id for f in intake.spec.target_fields if f.scope.value != "supplier"}
        self.assertEqual(offer_goal_ids, expected_offer)
        self.assertEqual(
            supplier_goal_ids,
            {f.id for f in intake.spec.target_fields if f.scope.value == "supplier"},
        )

    def _scenario(self, scenario_id: str) -> dict:
        data = _load_scenarios()
        return next(s for s in data["scenarios"] if s["id"] == scenario_id)


if __name__ == "__main__":
    unittest.main()
