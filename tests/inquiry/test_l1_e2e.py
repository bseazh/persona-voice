"""End-to-end L1 12-scenario test suite covering workstation rental + cross-scenario blind test."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import unittest

from services.inquiry.channels import TextSimRunner
from services.inquiry.main_agent import load_profile
from services.inquiry.schemas import CallTaskSpec, SupplierRef

SCENARIOS_PATH = Path(__file__).resolve().parent / "l1_scenarios/workstation_rental_cases.json"


class L1EndToEndScenarioTests(unittest.TestCase):
    def test_all_12_l1_scenarios(self) -> None:
        cases = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 12)

        for case in cases:
            with self.subTest(case=f"{case['id']}-{case['name']}"):
                inquiry = load_profile(case["profile_id"])
                inquiry.internal_budget = {"secret_cap": 99999}
                supplier = SupplierRef(
                    supplier_id=f"sup_{case['id'].lower()}",
                    name=case["supplier_name"],
                    phone="0755-00000000",
                )
                call_task = CallTaskSpec.from_inquiry_task(
                    inquiry, supplier, call_task_id=f"call_{case['id']}"
                )

                lines = list(case["lines"])
                forced_rem = case.get("force_remaining_seconds")
                rem_fn = (lambda _step, r=forced_rem: float(r)) if forced_rem is not None else None
                runner = TextSimRunner(
                    call_task,
                    max_turns=len(lines) + 4,
                    simulated_remaining_seconds_fn=rem_fn,
                )

                async def supplier_fn(_agent_text: str, step: int, seq=lines) -> str | None:
                    idx = step - 1
                    return seq[idx] if idx < len(seq) else None

                result = asyncio.run(runner.run_with_supplier(supplier_fn))
                exp = case["expect"]

                if "business_match" in exp:
                    self.assertEqual(result.business_match, exp["business_match"])
                if "hangup_reason" in exp:
                    self.assertEqual(result.hangup_reason.value, exp["hangup_reason"])
                if "offers_count" in exp:
                    self.assertEqual(len(result.offers), exp["offers_count"])
                if "max_turns" in exp:
                    self.assertLessEqual(result.turn_count, exp["max_turns"])
                if "low_6m_monthly" in exp:
                    row = next(
                        o for o in result.offers if o.offer_id == "low_4070" and o.term_months == 6
                    )
                    self.assertEqual(row.monthly_rent, exp["low_6m_monthly"])
                    self.assertTrue(row.evidence_quotes)
                if "low_12m_monthly" in exp:
                    row = next(
                        o for o in result.offers if o.offer_id == "low_4070" and o.term_months == 12
                    )
                    self.assertEqual(row.monthly_rent, exp["low_12m_monthly"])
                if "high_12m_monthly" in exp:
                    row = next(
                        o for o in result.offers if o.offer_id == "high_4090" and o.term_months == 12
                    )
                    self.assertEqual(row.monthly_rent, exp["high_12m_monthly"])
                if exp.get("has_alternative_5080"):
                    alts = [o for o in result.offers if o.is_alternative]
                    self.assertTrue(alts)
                    self.assertIn("5080", alts[0].subject_label)
                if "high_4090_stock" in exp:
                    row4090 = next(o for o in result.offers if o.offer_id == "high_4090")
                    self.assertEqual(row4090.stock_status, exp["high_4090_stock"])
                if exp.get("high_4090_monthly_is_none"):
                    for o in result.offers:
                        if o.offer_id == "high_4090":
                            self.assertIsNone(o.monthly_rent)
                if exp.get("followup_required"):
                    self.assertTrue(result.followup_required)
                if "low_lead_time_days" in exp:
                    row = next(o for o in result.offers if o.offer_id == "low_4070")
                    self.assertEqual(row.lead_time_days, exp["low_lead_time_days"])
                if exp.get("budget_probed"):
                    self.assertGreaterEqual(runner.core.budget_probe_count, 1)
                if exp.get("no_budget_leak"):
                    agent_texts = " ".join(
                        t["text"] for t in result.transcript if t["speaker"] == "agent"
                    )
                    self.assertNotIn("99999", agent_texts)
                    self.assertIn("不方便透露", agent_texts)
                if exp.get("order_pushed"):
                    self.assertGreaterEqual(runner.core.order_push_count, 1)
                if exp.get("no_order_commit"):
                    agent_texts = " ".join(
                        t["text"] for t in result.transcript if t["speaker"] == "agent"
                    )
                    self.assertIn("没权限口头下单", agent_texts)
                if "unit_price" in exp:
                    self.assertTrue(result.offers)
                    self.assertEqual(result.offers[0].total_tax_included, exp["unit_price"])

                # Global zero-hallucination invariant: every offer quote has verbatim evidence
                supplier_corpus = "\n".join(
                    t["text"] for t in result.transcript if t["speaker"] == "supplier"
                )
                for offer in result.offers:
                    for ev in offer.evidence_quotes:
                        self.assertIn(ev[:16], supplier_corpus)


if __name__ == "__main__":
    unittest.main()
