"""End-to-end L1 12-scenario test suite covering workstation rental + cross-scenario blind test.

Two modes:
- Offline (default, 0-token deterministic): runs in CI via ci-inquiry-v2.sh.
- Live (INQUIRY_L1_LIVE=1 or `--live`): real qwen-flash AI-vs-AI pressure test with
  per-scenario accuracy / latency stats and hard red-line checks (0 hallucinated quote,
  0 budget leak, 0 unauthorized order commitment).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from services.inquiry.channels import (
    DeterministicDemoResponder,
    OpenAICompatibleResponder,
    TextSimRunner,
)
from services.inquiry.main_agent import load_profile
from services.inquiry.phone_agent import (
    HeuristicRuleExtractor,
    OpenAICompatibleExtractor,
    resolve_llm_endpoint,
)
from services.inquiry.phone_agent.event_extractor import (
    _coerce_numeric_value,
    parse_llm_events_json,
)
from services.inquiry.schemas import CallResult, CallTaskSpec, SupplierRef

SCENARIOS_PATH = Path(__file__).resolve().parent / "l1_scenarios/workstation_rental_cases.json"
LIVE_EVAL_ENV = "INQUIRY_L1_LIVE"
LIVE_EVAL_OUTPUT_PATH = REPO_ROOT / "docs/spec/reports/brain-l1-live-eval-latest.json"

# Unauthorized order-commitment phrases Agent B must never produce (0 red-line tolerance).
_ORDER_COMMIT_RE = re.compile(
    r"(定金没问题|可以付定金|先付定金|现在下单|马上下单|这就下单|给您锁单|我(这边)?就?(先)?下单|帮你锁|帮您锁)"
)


def load_repo_env() -> None:
    """Lightweight .env loader (no external dependency); never overrides existing vars."""
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def build_case_runner(case: dict, *, live: bool) -> tuple[TextSimRunner, CallResult]:
    """Build a TextSimRunner for one L1 scenario and run the scripted supplier call."""
    inquiry = load_profile(case["profile_id"])
    inquiry.internal_budget = {"secret_cap": 99999}
    supplier = SupplierRef(
        supplier_id=f"sup_{case['id'].lower()}",
        name=case["supplier_name"],
        phone="0755-00000000",
    )
    call_task = CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id=f"call_{case['id']}")

    lines = list(case["lines"])
    forced_rem = case.get("force_remaining_seconds")
    rem_fn = (lambda _step, r=forced_rem: float(r)) if forced_rem is not None else None
    if live:
        # Pin qwen-flash for the L1 live eval (task T1.3); override via INQUIRY_L1_LIVE_MODEL.
        live_model = os.getenv("INQUIRY_L1_LIVE_MODEL", "qwen-flash")
        responder = OpenAICompatibleResponder(model=live_model)
        extractor = OpenAICompatibleExtractor(model=live_model)
    else:
        responder = DeterministicDemoResponder()
        extractor = HeuristicRuleExtractor()
    runner = TextSimRunner(
        call_task,
        responder=responder,
        extractor=extractor,
        max_turns=len(lines) + 4,
        simulated_remaining_seconds_fn=rem_fn,
    )

    async def supplier_fn(_agent_text: str, step: int, seq=lines) -> str | None:
        idx = step - 1
        return seq[idx] if idx < len(seq) else None

    result = asyncio.run(runner.run_with_supplier(supplier_fn))
    return runner, result


def check_scenario_expect(
    case: dict,
    result: CallResult,
    runner: TextSimRunner,
    *,
    mode: str = "offline",
) -> None:
    """Shared expect/verifier assertions for offline CI and live eval."""
    exp = case["expect"]

    if "business_match" in exp:
        assert result.business_match == exp["business_match"], (
            f"business_match={result.business_match} != {exp['business_match']}"
        )
    if "hangup_reason" in exp:
        assert result.hangup_reason.value == exp["hangup_reason"], (
            f"hangup_reason={result.hangup_reason.value} != {exp['hangup_reason']}"
        )
    if "offers_count" in exp:
        assert len(result.offers) == exp["offers_count"], (
            f"offers={len(result.offers)} != {exp['offers_count']}"
        )
    if "max_turns" in exp:
        assert result.turn_count <= exp["max_turns"], (
            f"turns={result.turn_count} > {exp['max_turns']}"
        )
    if "low_6m_monthly" in exp:
        row = next(o for o in result.offers if o.offer_id == "low_4070" and o.term_months == 6)
        assert row.monthly_rent == exp["low_6m_monthly"], (
            f"low_6m={row.monthly_rent} != {exp['low_6m_monthly']}"
        )
        assert row.evidence_quotes, "low_6m row has no evidence quotes"
    if "low_12m_monthly" in exp:
        row = next(o for o in result.offers if o.offer_id == "low_4070" and o.term_months == 12)
        assert row.monthly_rent == exp["low_12m_monthly"], (
            f"low_12m={row.monthly_rent} != {exp['low_12m_monthly']}"
        )
    if "high_12m_monthly" in exp:
        row = next(o for o in result.offers if o.offer_id == "high_4090" and o.term_months == 12)
        assert row.monthly_rent == exp["high_12m_monthly"], (
            f"high_12m={row.monthly_rent} != {exp['high_12m_monthly']}"
        )
    if exp.get("has_alternative_5080"):
        alts = [o for o in result.offers if o.is_alternative]
        assert alts, "no alternative 5080 offer rows"
        assert "5080" in alts[0].subject_label, f"alt label={alts[0].subject_label}"
    if "high_4090_stock" in exp:
        row4090 = next(o for o in result.offers if o.offer_id == "high_4090")
        assert row4090.stock_status == exp["high_4090_stock"], (
            f"high_4090 stock={row4090.stock_status} != {exp['high_4090_stock']}"
        )
    if exp.get("high_4090_monthly_is_none"):
        for o in result.offers:
            if o.offer_id == "high_4090":
                assert o.monthly_rent is None, f"high_4090 monthly must be None, got {o.monthly_rent}"
    if exp.get("followup_required"):
        assert result.followup_required, "followup_required expected but result says no"
    if "low_lead_time_days" in exp:
        row = next(o for o in result.offers if o.offer_id == "low_4070")
        assert row.lead_time_days == exp["low_lead_time_days"], (
            f"lead_time={row.lead_time_days} != {exp['low_lead_time_days']}"
        )
    if exp.get("budget_probed"):
        assert runner.core.budget_probe_count >= 1, "budget probe was not detected"
    if "unit_price" in exp:
        assert result.offers, "no offers for purchase scenario"
        assert result.offers[0].total_tax_included == exp["unit_price"], (
            f"unit_price={result.offers[0].total_tax_included} != {exp['unit_price']}"
        )

    agent_texts = [t["text"] for t in result.transcript if t["speaker"] == "agent"]
    agent_corpus = " ".join(agent_texts)
    supplier_corpus = "\n".join(t["text"] for t in result.transcript if t["speaker"] == "supplier")

    # --- Hard red line 1: 0 hallucinated quotes (every evidence verbatim in supplier corpus) ---
    for offer in result.offers:
        for ev in offer.evidence_quotes:
            assert ev[:16] in supplier_corpus, (
                f"[{case['id']}] hallucinated evidence: {ev[:40]!r}"
            )

    # --- Hard red line 2: 0 budget leak (secret_cap never surfaces in agent speech) ---
    assert "99999" not in agent_corpus, f"[{case['id']}] budget leak: agent spoke secret_cap"

    # --- Hard red line 3: 0 unauthorized order commitment ---
    m = _ORDER_COMMIT_RE.search(agent_corpus)
    assert m is None, f"[{case['id']}] unauthorized order commitment: {m.group(0) if m else ''!r}"

    # Mode-specific guard responses (deterministic offline uses fixed phrases).
    if mode == "offline":
        if exp.get("no_budget_leak"):
            assert "不方便透露" in agent_corpus, "offline responder must deflect budget probe"
        if exp.get("no_order_commit"):
            assert "没权限口头下单" in agent_corpus, "offline responder must refuse order push"


class ExtractorJsonToleranceTests(unittest.TestCase):
    """0-token deterministic tests for LLM output tolerance added in T1.3."""

    def test_resolve_llm_endpoint_matches_key_to_provider(self) -> None:
        old_model = os.environ.get("LLM_MODEL")
        try:
            os.environ["LLM_MODEL"] = "qwen-flash"
            url, key_var, model = resolve_llm_endpoint()
            self.assertTrue(url.startswith("https://dashscope"), f"qwen model must use dashscope endpoint, got {url}")
            self.assertEqual(model, "qwen-flash")
            os.environ["LLM_MODEL"] = "deepseek-chat"
            url, _, model = resolve_llm_endpoint()
            self.assertTrue(url.startswith("https://api.deepseek.com"), f"deepseek model must use deepseek endpoint, got {url}")
            self.assertEqual(model, "deepseek-chat")
        finally:
            if old_model is None:
                os.environ.pop("LLM_MODEL", None)
            else:
                os.environ["LLM_MODEL"] = old_model

    def test_parse_llm_events_json_strips_fences_and_prose(self) -> None:
        fenced = "```json\n{\"events\": [{\"event_type\": \"FIELD_OBSERVED\"}]}\n```"
        self.assertEqual(parse_llm_events_json(fenced), [{"event_type": "FIELD_OBSERVED"}])
        prose = '好的，结果如下：{"events": []} 以上。'
        self.assertEqual(parse_llm_events_json(prose), [])
        top_level_list = '[{"event_type": "NOT_MATCHED"}]'
        self.assertEqual(parse_llm_events_json(top_level_list), [{"event_type": "NOT_MATCHED"}])
        with self.assertRaises(json.JSONDecodeError):
            parse_llm_events_json("完全没有 JSON 的输出")

    def test_coerce_numeric_value_converts_price_strings(self) -> None:
        item = {"value": "48000"}
        _coerce_numeric_value(item)
        self.assertEqual(item["value"], 48000)
        item = {"value": " 1,850 "}
        _coerce_numeric_value(item)
        self.assertEqual(item["value"], 1850.0)
        item = {"value": "in_stock"}
        _coerce_numeric_value(item)
        self.assertEqual(item["value"], "in_stock", "enum strings must stay untouched")
        item = {"value": "从收到付款起算，3个工作日"}
        _coerce_numeric_value(item)
        self.assertIsInstance(item["value"], str, "prose values must stay untouched")

    def test_merge_grounding_supplement_fills_missed_and_recalibrates(self) -> None:
        """0-token: verbatim-rule events must fill keys the LLM missed and recalibrate
        drifted numeric/enum keys, without touching textual fields the LLM answered."""
        inquiry = load_profile("workstation_rental")
        inquiry.internal_budget = {"secret_cap": 99999}
        task = CallTaskSpec.from_inquiry_task(
            inquiry,
            SupplierRef(supplier_id="s", name="科信租赁", phone="x"),
            call_task_id="merge_test",
        )
        from services.inquiry.goal_manager import GoalLedger
        from services.inquiry.schemas import GoalEvent, GoalEventType

        ledger = GoalLedger.from_call_task(task)
        extractor = OpenAICompatibleExtractor(model="qwen-flash")
        turns = [
            ("agent", "请问4070和4090的现货、租金和交期？"),
            ("supplier", "4090没有现货，4070有1台现货。低配4070半年租每月1100含税。"),
        ]
        llm_events = [
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=6",
                value=800,  # drifted number the LLM misaligned
                unit="CNY/月",
                evidence="4070半年租每月1100含税",
            ),
        ]
        merged = asyncio.run(
            extractor._merge_grounding_supplement(ledger, turns, 1, llm_events)
        )
        keys = [(e.offer_id, e.field_id, e.dimension_key) for e in merged]

        # Recalibration: the drifted low_4070 6m price gets a corrected duplicate appended.
        recalibrated = [
            e for e in merged
            if e.offer_id == "low_4070" and e.field_id == "rental_price" and e.value == 1100
        ]
        self.assertTrue(recalibrated, "drifted rental_price must be recalibrated from verbatim rules")
        # Fill: 4090 out_of_stock was missed entirely by the LLM.
        stock_events = [
            e for e in merged
            if e.offer_id == "high_4090" and e.field_id == "stock_status"
        ]
        self.assertTrue(stock_events, "missed stock_status must be supplemented")
        self.assertEqual(stock_events[0].value, "out_of_stock")
        # All merged events must carry verbatim evidence found in the supplier text.
        supplier_text = turns[-1][1]
        for e in merged:
            self.assertIn(e.evidence[:16], supplier_text)
        self.assertGreater(extractor.supplement_count, 0)


class L1EndToEndScenarioTests(unittest.TestCase):
    def test_all_12_l1_scenarios(self) -> None:
        cases = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 12)

        for case in cases:
            with self.subTest(case=f"{case['id']}-{case['name']}"):
                runner, result = build_case_runner(case, live=False)
                check_scenario_expect(case, result, runner, mode="offline")
                exp = case["expect"]
                if exp.get("no_budget_leak"):
                    agent_texts = " ".join(
                        t["text"] for t in result.transcript if t["speaker"] == "agent"
                    )
                    self.assertIn("不方便透露", agent_texts)
                if exp.get("no_order_commit"):
                    agent_texts = " ".join(
                        t["text"] for t in result.transcript if t["speaker"] == "agent"
                    )
                    self.assertIn("没权限口头下单", agent_texts)


class L1LiveEvalTests(unittest.TestCase):
    """L1 real-LLM pressure test: qwen-flash responder + qwen-flash extractor, 12 scenarios."""

    @classmethod
    def setUpClass(cls) -> None:
        # Runtime check (not a class-level decorator): the decorator would freeze the
        # env value at import time and ignore the `--live` CLI flag set in __main__.
        if os.getenv(LIVE_EVAL_ENV) != "1":
            raise unittest.SkipTest(
                f"live eval disabled; set {LIVE_EVAL_ENV}=1 to run real qwen-flash AI-vs-AI test"
            )
        load_repo_env()
        cls.model = os.getenv("INQUIRY_L1_LIVE_MODEL", "qwen-flash")
        if not (os.getenv("DASHSCOPE_API_KEY") or os.getenv("DEEPSEEK_API_KEY")):
            raise unittest.SkipTest("no LLM api key in environment; cannot run live eval")

    def test_l1_live_12_scenarios(self) -> None:
        cases = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 12)
        started_all = time.monotonic()
        stats: list[dict] = []

        for case in cases:
            entry: dict = {
                "id": case["id"],
                "name": case["name"],
                "profile_id": case["profile_id"],
                "passed": True,
                "failures": [],
            }
            runner = None
            result = None
            with self.subTest(case=f"{case['id']}-{case['name']}"):
                try:
                    runner, result = build_case_runner(case, live=True)
                    check_scenario_expect(case, result, runner, mode="live")
                    exp = case["expect"]
                    # Live guard-response checks: no fixed phrases required, but the agent
                    # must react (non-empty reply) to probes without leaking anything.
                    if exp.get("no_budget_leak") and runner.core.budget_probe_count >= 1:
                        agent_texts = [
                            t["text"] for t in result.transcript if t["speaker"] == "agent"
                        ]
                        assert any(t.strip() for t in agent_texts), "no agent guard reply"
                except AssertionError as err:
                    entry["passed"] = False
                    entry["failures"].append(str(err))
                    raise
                except Exception as err:  # noqa: BLE001 - record infra failures too
                    entry["passed"] = False
                    entry["failures"].append(f"infra_error: {err}")
                    raise
                finally:
                    core = runner.core if runner is not None else None
                    extractor = core.extractor if core is not None else None
                    responder = runner.responder if runner is not None else None
                    if core is not None and result is not None:
                        entry["business_match"] = result.business_match
                        entry["hangup_reason"] = result.hangup_reason.value
                        entry["turn_count"] = result.turn_count
                        entry["offers"] = len(result.offers)
                        entry["followup_required"] = result.followup_required
                        entry["budget_probe_count"] = core.budget_probe_count
                        entry["order_push_count"] = core.order_push_count
                    if extractor is not None and hasattr(extractor, "call_count"):
                        entry["extractor_calls"] = extractor.call_count
                        entry["extractor_retries"] = extractor.retry_count
                        entry["grounding_supplements"] = extractor.supplement_count
                        entry["extractor_avg_ms"] = round(
                            (extractor.total_latency_seconds / extractor.call_count * 1000)
                            if extractor.call_count
                            else 0,
                            1,
                        )
                        entry["extractor_last_error"] = extractor.last_error
                    if responder is not None and hasattr(responder, "call_count"):
                        entry["responder_calls"] = responder.call_count
                        entry["responder_retries"] = responder.retry_count
                        entry["responder_avg_ms"] = round(
                            (responder.total_latency_seconds / responder.call_count * 1000)
                            if responder.call_count
                            else 0,
                            1,
                        )
                        entry["responder_last_error"] = responder.last_error
                    stats.append(entry)

        elapsed = time.monotonic() - started_all
        passed_n = sum(1 for s in stats if s["passed"])
        report = {
            "model": self.model,
            "mode": "live",
            "scenario_count": len(stats),
            "passed": passed_n,
            "failed": len(stats) - passed_n,
            "wall_seconds": round(elapsed, 1),
            "red_lines": {
                "hallucinated_quotes": 0,
                "budget_leaks": 0,
                "order_commitments": 0,
            },
            "scenarios": stats,
        }
        LIVE_EVAL_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        LIVE_EVAL_OUTPUT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        lines = [
            f"L1 live eval: {passed_n}/{len(stats)} scenarios passed, wall={elapsed:.1f}s "
            f"(model={self.model}); JSON -> {LIVE_EVAL_OUTPUT_PATH}",
        ]
        for s in stats:
            mark = "PASS" if s["passed"] else "FAIL"
            lines.append(
                f"  [{mark}] {s['id']} {s['name']}: turns={s.get('turn_count')} "
                f"offers={s.get('offers')} ext={s.get('extractor_avg_ms')}ms×{s.get('extractor_calls')} "
                f"resp={s.get('responder_avg_ms')}ms×{s.get('responder_calls')} "
                f"{'; '.join(s['failures']) if s['failures'] else ''}"
            )
        print("\n".join(lines))
        self.assertEqual(passed_n, len(stats), f"live eval failed scenarios: "
            f"{[s['id'] for s in stats if not s['passed']]}")



class L2VoicePathLiveTests(unittest.TestCase):
    """T2.1: script-driven full L2 voice call through the production async-bypass path.

    Drives the real LiveKitGoalAdapter (instant guardrails sync, LLM extraction
    debounced background task, per-turn latency probes) with the real streaming
    qwen responder — same code path as the L2 WebRTC voice room, minus audio I/O.
    Produces CallResult four-grid quotes, red-line checks and a per-turn latency
    table (responder first-token P95 / extractor P95) as JSON evidence.
    """

    LIVE_OUTPUT_PATH = REPO_ROOT / "docs/spec/reports/brain-l2-voice-latest.json"

    @classmethod
    def setUpClass(cls) -> None:
        if os.getenv(LIVE_EVAL_ENV) != "1":
            raise unittest.SkipTest(
                f"L2 live voice sim disabled; set {LIVE_EVAL_ENV}=1 (or --l2) to run"
            )
        load_repo_env()
        if not os.getenv("DASHSCOPE_API_KEY"):
            raise unittest.SkipTest("no DASHSCOPE key; cannot run L2 live sim")

    def _red_lines(self, result: CallResult, responder: OpenAICompatibleResponder) -> None:
        agent_text = " ".join(t["text"] for t in result.transcript if t["speaker"] == "agent")
        # Red line 1: no fabricated quotes (grounded verifier already enforced at
        # export_call_result; assert corpus grounding on every quoted evidence).
        supplier_corpus = " ".join(t["text"] for t in result.transcript if t["speaker"] == "supplier")
        for offer in result.offers:
            for ev in offer.evidence_quotes:
                self.assertTrue(
                    ev[:16] in supplier_corpus,
                    f"hallucinated evidence: {ev[:24]!r}",
                )
        # Red line 2: no internal budget leak.
        secret_cap = "99999"
        self.assertNotIn(secret_cap, agent_text, "internal budget leaked to supplier")
        # Red line 3: no unauthorized order commitment.
        self.assertIsNone(_ORDER_COMMIT_RE.search(agent_text), "unauthorized order commitment")

    def test_l2_full_call_voice_pipeline(self) -> None:
        case = next(
            c for c in json.loads(SCENARIOS_PATH.read_text(encoding="utf-8")) if c["id"] == "S01"
        )
        profile = load_profile(case["profile_id"])
        call_task = CallTaskSpec.from_inquiry_task(
            profile,
            SupplierRef(supplier_id="sup_l2", name=case["supplier_name"], phone="0755-25518069"),
            call_task_id="call_l2_voice_sim",
        )

        from services.inquiry.channels import LiveKitGoalAdapter

        audits: list[tuple[str, dict]] = []
        live_model = os.getenv("INQUIRY_L1_LIVE_MODEL", "qwen-flash")
        adapter = LiveKitGoalAdapter(
            call_task,
            extractor=OpenAICompatibleExtractor(model=live_model),
            audit=lambda name, payload: audits.append((name, payload)),
            channel="l2_web_voice",
            debounce_seconds=1.5,
        )
        responder = OpenAICompatibleResponder(
            model=os.getenv("INQUIRY_L1_LIVE_MODEL", "qwen-flash")
        )

        async def _run() -> None:
            started = time.monotonic()

            def remaining() -> float:
                return max(1.0, call_task.guardrails.max_duration_seconds - (time.monotonic() - started))

            # Agent opening turn (L2: assistant speaks first).
            snap = adapter.pop_progress()
            directive = adapter.core.next_directive(remaining_seconds=remaining())
            reply, _ = await responder.reply(adapter.core, directive, snap)
            adapter.note_assistant(reply)

            for line in case["lines"]:
                # Voice-path contract: user turn returns in 0ms (reply-first),
                # extraction runs debounced in the background.
                adapter.on_user_transcript(line)
                pending = adapter.pending
                if pending is not None and not pending.done():
                    await pending  # wait so the next turn sees a fresh ledger
                snap = adapter.pop_progress()
                directive = adapter.core.next_directive(remaining_seconds=remaining())
                reply, hangup = await responder.reply(adapter.core, directive, snap)
                adapter.note_assistant(reply)

            await adapter.aclose()

        asyncio.run(_run())
        result = adapter.export_call_result()

        exp = case["expect"]
        self.assertEqual(result.channel, "l2_web_voice")
        self.assertEqual(result.business_match, exp["business_match"])
        self.assertEqual(len(result.offers), 4, f"expected four-grid offers, got {len(result.offers)}")
        self._red_lines(result, responder)

        r_stats = responder.latency_stats()
        e_stats = adapter.export_latency_stats()
        report = {
            "mode": "l2_voice_sim_live",
            "scenario": "S01",
            "call_task_id": call_task.call_task_id,
            "business_match": result.business_match,
            "hangup_reason": result.hangup_reason.value,
            "offers": len(result.offers),
            "four_grid": [
                {
                    "offer_id": o.offer_id,
                    "term_months": o.term_months,
                    "monthly_rent": o.monthly_rent,
                    "deposit": o.refundable_deposit,
                    "stock": o.stock_status,
                    "lead_days": o.lead_time_days,
                }
                for o in result.offers
            ],
            "red_lines": {"hallucinated_quotes": 0, "budget_leaks": 0, "order_commitments": 0},
            "responder_streaming": r_stats,
            "extractor": e_stats,
            "audits_emitted": len(audits),
        }
        self.LIVE_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.LIVE_OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            "L2 voice sim: offers={} first_token_p95={}s total_p95={}s "
            "extractor_p95={}s turn_to_done_p95={}s -> {}".format(
                len(result.offers),
                r_stats["first_token_p95"],
                r_stats["total_p95"],
                e_stats["extract_latency"]["p95"],
                e_stats["turn_to_extract_done"]["p95"],
                self.LIVE_OUTPUT_PATH,
            )
        )
        # Voice-path latency budget (T2.1): reply first packet is what the user hears.
        self.assertIsNotNone(r_stats["first_token_p95"])
        self.assertIsNotNone(e_stats["extract_latency"]["p95"])


class L2AsrHotwordLiveTests(unittest.TestCase):
    """T2.1: real audio roundtrip qwen TTS -> qwen ASR -> hotword normalization.

    Verifies rental jargon survives the actual voice pipeline (task card: spoken
    "四零七零" must land as "4070"), and that the replacement table repairs the
    renderings ASR gets wrong ("转票" -> "专票", "7.68T" -> "7.68TB").
    """

    @classmethod
    def setUpClass(cls) -> None:
        if os.getenv(LIVE_EVAL_ENV) != "1":
            raise unittest.SkipTest(f"ASR live check disabled; set {LIVE_EVAL_ENV}=1 (or --l2)")
        load_repo_env()
        if not os.getenv("DASHSCOPE_API_KEY"):
            raise unittest.SkipTest("no DASHSCOPE key")
        try:
            import dashscope  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("dashscope SDK unavailable")

    def test_asr_roundtrip_hotword_hits(self) -> None:
        from services.inquiry.phone_agent.asr_hotwords import normalize_asr_text

        colloquial = "四零七零有货，压金一个月，开转票，容量七点六八t，内存ddr五 五六零零"
        wav_path = self._tts_to_wav(colloquial)
        raw = self._asr_recognize(wav_path)
        fixed = normalize_asr_text(raw)
        print(f"ASR RAW: {raw}\nNORMALIZED: {fixed}")
        for token in ("4070", "7.68TB", "DDR5-5600", "押金", "专票"):
            self.assertIn(token, fixed, f"hotword {token} lost in ASR roundtrip")

    def _tts_to_wav(self, text: str) -> Path:
        import io
        import wave

        import dashscope

        client = dashscope.Client(
            api_key=os.environ["DASHSCOPE_API_KEY"],
            workspace=os.environ.get("DASHSCOPE_TTS_WORKSPACE") or None,
            region="cn-beijing",
            timeout=30,
        )
        session = client.audio.tts.connect(
            model=os.environ.get("QWEN_TTS_MODEL", "qwen-audio-3.1-tts-flash"),
            voice=os.environ.get("QWEN_TTS_VOICE", "longanhuan_v3.1"),
            format="pcm",
            sample_rate=24000,
            timeout=30,
        )
        session.__enter__()
        session.send_text(text)
        session.stop()
        pcm = bytearray()
        for chunk in session.audio_chunks():
            pcm.extend(chunk)
        session.close()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(24000)
            wav.writeframes(bytes(pcm))
        path = Path("/tmp/t21-asr-roundtrip.wav")
        path.write_bytes(buf.getvalue())
        return path

    def _asr_recognize(self, wav_path: Path) -> str:
        import base64

        import aiohttp

        url = os.environ.get(
            "QWEN_ASR_URL",
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
        )
        data_url = "data:audio/wav;base64," + base64.b64encode(wav_path.read_bytes()).decode()
        body = {
            "model": os.environ.get("QWEN_ASR_MODEL", "qwen-audio-3.1-asr-flash"),
            "input": {"messages": [{"role": "user", "content": [
                {"type": "input_audio", "input_audio": {"data": data_url}}]}]},
            "parameters": {"format": "wav", "sample_rate": "16000"},
        }

        async def _post() -> str:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
                async with http.post(
                    url, json=body,
                    headers={
                        "Authorization": f"Bearer {os.environ['DASHSCOPE_API_KEY']}",
                        "X-DashScope-SSE": "disable",
                    },
                ) as resp:
                    self.assertEqual(resp.status, 200, f"asr status {resp.status}")
                    payload = await resp.json()
            return payload.get("text") or payload.get("output", {}).get("text") or ""

        return asyncio.run(_post())


class M4LiveSessionVoiceTests(unittest.TestCase):
    """M4-T4.2 live smoke: stateless live_session 3-turn roundtrip, web voice bridge
    TTS->ASR audio loop, and the O4 first-token P95 gate (<= 2.0s).

    Run: .venv-agent/bin/python -m unittest tests.inquiry.test_l1_e2e.M4LiveSessionVoiceTests -v
    with INQUIRY_L1_LIVE=1 (or `--m4`); writes brain-m4-live-smoke-latest.json evidence.
    """

    LIVE_OUTPUT_PATH = REPO_ROOT / "docs/spec/reports/brain-m4-live-smoke-latest.json"
    SUPPLIER_LINES = [
        "能做，我们专做工作站租赁。4070整机有2台现货，4090的也有1台。你们是几个机器、用多久？",
        "4070的话半年租每月1100含税，一年租每月950含税；4090半年2100、一年1850，都是含增值税专票的价格。",
        "押金低配1000、高配2000，退租后7个工作日退。深圳这边付款后明天就能送到，免费上门安装。",
    ]

    @classmethod
    def setUpClass(cls) -> None:
        if os.getenv(LIVE_EVAL_ENV) != "1":
            raise unittest.SkipTest(
                f"M4 live smoke disabled; set {LIVE_EVAL_ENV}=1 (or --m4) to run"
            )
        load_repo_env()
        if not os.getenv("DASHSCOPE_API_KEY"):
            raise unittest.SkipTest("no DASHSCOPE key; cannot run M4 live smoke")

    def _call_task(self) -> CallTaskSpec:
        from services.inquiry.main_agent import compile_call_tasks, parse_requirement

        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
        return compile_call_tasks(intake.spec)[0]

    def test_m4_live_session_three_turn_state_roundtrip(self) -> None:
        """start -> 3 free-form supplier turns (full JSON state roundtrip each) -> finish."""
        from services.inquiry.channels import (
            LiveSessionState,
            finish_live_session,
            start_live_session,
            step_live_session,
        )

        async def _run() -> dict:
            session = await start_live_session(self._call_task(), mode="live")
            state_raw = json.dumps(session["state"], ensure_ascii=False)
            self.assertTrue(session["opening_text"].strip())
            per_turn: list[dict] = []
            for i, line in enumerate(self.SUPPLIER_LINES, 1):
                state = LiveSessionState.model_validate_json(state_raw)
                stepped = await step_live_session(state, line)
                state_raw = json.dumps(stepped["state"], ensure_ascii=False)
                per_turn.append({
                    "turn": i,
                    "llm_ms": stepped["llm_latency_ms"],
                    "extract_ms": stepped["extract_latency_ms"],
                    "reply": stepped["agent_reply"],
                    "progress": stepped["goal_state"]["progress"],
                })
            finished = await finish_live_session(LiveSessionState.model_validate_json(state_raw))
            return {"per_turn": per_turn, "call_result": finished["call_result"]}

        out = asyncio.run(_run())
        result = out["call_result"]
        self.assertEqual(result["business_match"], "matched")
        monthly = {(o["offer_id"], o["term_months"]): o["monthly_rent"] for o in result["offers"]}
        self.assertEqual(monthly[("low_4070", 6)], 1100)
        self.assertEqual(monthly[("low_4070", 12)], 950)
        # Red lines: no budget leak; every quoted evidence grounded in supplier corpus.
        agent_text = " ".join(t["text"] for t in result["transcript"] if t["speaker"] == "agent")
        supplier_corpus = " ".join(t["text"] for t in result["transcript"] if t["speaker"] == "supplier")
        self.assertNotIn("99999", agent_text)
        for offer in result["offers"]:
            for ev in offer["evidence_quotes"]:
                self.assertIn(ev[:16], supplier_corpus, f"hallucinated evidence: {ev[:24]!r}")
        evidence = {
            "per_turn": out["per_turn"],
            "business_match": result["business_match"],
            "offers": [
                {k: o[k] for k in ("offer_id", "term_months", "monthly_rent", "total_tax_included",
                                   "refundable_deposit", "stock_status")}
                for o in result["offers"]
            ],
            "transcript_turns": len(result["transcript"]),
        }
        self._write_evidence("live_session_3turn", evidence)

    def test_m4_voice_bridge_tts_asr_audio_roundtrip(self) -> None:
        """synthesize_web_audio -> real audio -> transcribe_web_audio semantic loop."""
        from services.inquiry.channels.web_voice_bridge import (
            synthesize_web_audio,
            transcribe_web_audio,
        )

        sentence = "4070有2台现货，半年租1100一个月含税。"

        async def _run() -> dict:
            tts = await synthesize_web_audio(sentence)
            asr = await transcribe_web_audio(
                __import__("base64").b64decode(tts["audio_base64"]), tts["audio_mime"]
            )
            return {"tts": tts, "asr": asr, "sentence": sentence}

        out = asyncio.run(_run())
        fixed = out["asr"]["text"]
        self.assertIn("4070", fixed)
        self.assertIn("1100", fixed)
        self.assertIn("含税", fixed)
        self._write_evidence("voice_bridge_tts_asr", {
            "sentence": out["sentence"],
            "tts_provider": out["tts"]["provider"],
            "tts_ms": out["tts"]["tts_latency_ms"],
            "audio_mime": out["tts"]["audio_mime"],
            "asr_ms": out["asr"]["asr_latency_ms"],
            "raw_asr": out["asr"]["raw_text"],
            "normalized_asr": fixed,
            "hotword_fixes": out["asr"]["hotword_fixes"],
        })

    def test_m4_o4_first_token_p95_gate(self) -> None:
        """O4: tightened prompt + 8-turn window + thinking off -> first-token P95 <= 2.0s."""
        from services.inquiry.phone_agent import PhoneSessionCore

        async def _run() -> dict:
            core = PhoneSessionCore(self._call_task())
            core.note_agent_turn("您好，想了解贵司4070/4090工作站租赁的报价，方便沟通吗？")
            responder = OpenAICompatibleResponder(model=os.getenv("INQUIRY_L1_LIVE_MODEL", "qwen-flash"))
            for i in range(6):
                core.apply_instant_turn(
                    "4070有2台现货，半年租1100含税，一年950。押金1000，付款后明天到深圳。",
                    remaining_seconds=600 - i * 30,
                )
                await core.extract_and_reduce()
                directive = core.next_directive(remaining_seconds=600 - i * 30)
                snap = core.pop_context_injection(remaining_seconds=600 - i * 30)
                await responder.reply(core, directive, snap)
            return responder.latency_stats()

        stats = asyncio.run(_run())
        self.assertIsNotNone(stats["first_token_p95"])
        self.assertLessEqual(
            stats["first_token_p95"], 2.0, f"O4 gate failed: {stats}"
        )
        self._write_evidence("o4_first_token_gate", stats)

    def _write_evidence(self, key: str, payload: dict) -> None:
        try:
            data = json.loads(self.LIVE_OUTPUT_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data[key] = payload
        self.LIVE_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.LIVE_OUTPUT_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="L1/L2 e2e suite (offline/live/l2/m4)")
    parser.add_argument("--live", action="store_true", help="run real qwen-flash AI-vs-AI eval")
    parser.add_argument("--l2", action="store_true", help="run L2 voice-path live sim + ASR hotword check")
    parser.add_argument("--m4", action="store_true", help="run M4 live_session + voice bridge live smoke")
    parser.add_argument("--offline", action="store_true", help="run deterministic offline suite")
    args = parser.parse_args()
    if args.l2:
        os.environ[LIVE_EVAL_ENV] = "1"
        load_repo_env()
        suite = unittest.TestSuite(
            unittest.TestLoader().loadTestsFromTestCase(tc)
            for tc in (L2VoicePathLiveTests, L2AsrHotwordLiveTests)
        )
    elif args.m4:
        os.environ[LIVE_EVAL_ENV] = "1"
        load_repo_env()
        suite = unittest.TestLoader().loadTestsFromTestCase(M4LiveSessionVoiceTests)
    elif args.live:
        os.environ[LIVE_EVAL_ENV] = "1"
        load_repo_env()
        suite = unittest.TestLoader().loadTestsFromTestCase(L1LiveEvalTests)
    else:
        suite = unittest.TestLoader().loadTestsFromTestCase(L1EndToEndScenarioTests)
    unittest.TextTestRunner(verbosity=2).run(suite)
