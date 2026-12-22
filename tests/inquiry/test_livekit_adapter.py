"""Unit tests for M2 LiveKitGoalAdapter, M4 Agent A intake/compiler, and M6 60/40 compare."""
from __future__ import annotations

import asyncio
import json
import os
import time
import unittest

from services.conversation.live_session import LiveSessionState
from services.conversation.livekit_adapter import LiveKitGoalAdapter
from services.delivery.compare import (
    compare_rental_results,
    export_comparison_csv,
    render_comparison_markdown,
)
from services.ledger.goal_manager import GoalLedger
from services.task.main_agent import compile_call_tasks, parse_requirement
from services.ledger.phone_agent import HeuristicRuleExtractor, normalize_asr_text
from services.task.schemas import CallResult, GoalEvent, HangupReason, OfferQuote


class LiveKitAdapterAndCompareTests(unittest.TestCase):
    def test_m4_intake_clarifies_missing_fields_and_compiles_safe_tasks(self) -> None:
        intake = parse_requirement("帮我找几家租4070和4090工作站的公司")
        self.assertEqual(len(intake.clarification_questions), 3)

        intake_full = parse_requirement(
            "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货",
            user_overrides={"internal_budget": {"cap": 15000}},
        )
        self.assertEqual(intake_full.clarification_questions, [])
        tasks = compile_call_tasks(intake_full.spec)
        self.assertEqual(len(tasks), 4)
        for t in tasks:
            self.assertNotIn("internal_budget", t.model_dump())

    def test_m6_compare_matches_docx_60_40_formula_exactly(self) -> None:
        # Matches docx example: 甲 6600元/2天 -> 94.5; 乙 6000元/5天 -> 80.0
        res_a = CallResult(
            call_task_id="c1",
            parent_task_id="t1",
            supplier_id="s_a",
            supplier_name="示例甲",
            channel="l1_text",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
            offers=[
                OfferQuote(
                    offer_id="low_4070",
                    subject_label="低配 · RTX 4070 12GB",
                    term_months=6,
                    monthly_rent=1100,
                    total_tax_included=6600,
                    refundable_deposit=1000,
                    stock_status="in_stock",
                    lead_time_days=2,
                    evidence_quotes=["低配半年6600含税，付款后2天到"],
                )
            ],
        )
        res_b = CallResult(
            call_task_id="c2",
            parent_task_id="t1",
            supplier_id="s_b",
            supplier_name="示例乙",
            channel="l1_text",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
            offers=[
                OfferQuote(
                    offer_id="low_4070",
                    subject_label="低配 · RTX 4070 12GB",
                    term_months=6,
                    monthly_rent=1000,
                    total_tax_included=6000,
                    refundable_deposit=1000,
                    stock_status="transfer",
                    lead_time_days=5,
                    evidence_quotes=["低配半年6000含税，调货5天到"],
                )
            ],
        )
        rows = compare_rental_results([res_a, res_b])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].supplier_name, "示例甲")
        self.assertEqual(rows[0].score, 94.5)
        self.assertEqual(rows[1].supplier_name, "示例乙")
        self.assertEqual(rows[1].score, 80.0)

        md = render_comparison_markdown(rows)
        self.assertIn("94.5", md)
        csv_text = export_comparison_csv(rows)
        self.assertTrue(csv_text.startswith("\ufeff"))
        self.assertIn("示例甲", csv_text)

    def test_m2_livekit_adapter_async_extract_and_pop_progress(self) -> None:
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
        call_task = compile_call_tasks(intake.spec)[0]
        audits: list[tuple[str, dict]] = []

        async def _run() -> CallResult:
            adapter = LiveKitGoalAdapter(
                call_task,
                extractor=HeuristicRuleExtractor(),
                audit=lambda name, payload: audits.append((name, payload)),
                channel="l2_web_voice",
                debounce_seconds=0.01,
            )
            adapter.note_assistant("您好，想了解深圳企业工作站租赁。")
            adapter.on_user_transcript("能做，4070有2台现货，半年租1000一个月含税，付款后明天能到深圳现场。")
            await asyncio.sleep(0.05)
            from services.ledger.goal_manager.snapshot import render_call_situation

            self.assertIsNone(adapter.pop_progress(), "两脑分离无红线时 pop_progress 静默")
            self.assertIn("1000", render_call_situation(adapter.core.ledger, call_task))
            result = adapter.export_call_result()
            await adapter.aclose()
            return result

        res = asyncio.run(_run())
        self.assertEqual(res.channel, "l2_web_voice")
        self.assertEqual(res.business_match, "matched")
        self.assertTrue(audits)


class _SlowWrapper:
    """Extractor wrapper injecting a controllable async delay (barge-in tests)."""

    def __init__(self, delay_seconds: float = 0.0) -> None:
        self._inner = HeuristicRuleExtractor()
        self._delay = delay_seconds
        self.extract_calls = 0
        self.seen_turn_texts: list[str] = []

    async def extract(
        self, ledger: GoalLedger, turns: list[tuple[str, str]], turn_id: int
    ) -> list[GoalEvent]:
        self.extract_calls += 1
        self.seen_turn_texts = [t for _, t in turns]
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        return await self._inner.extract(ledger, turns, turn_id)


class LiveKitVoicePathT21Tests(unittest.TestCase):
    """T2.1: async-bypass extraction, barge-in continuity, ASR hotwords, latency probes."""

    def _make_adapter(self, extractor, **kwargs) -> tuple[LiveKitGoalAdapter, object]:
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
        call_task = compile_call_tasks(intake.spec)[0]
        adapter = LiveKitGoalAdapter(
            call_task, extractor=extractor, debounce_seconds=0.02, **kwargs
        )
        return adapter, call_task

    def test_t21_user_turn_returns_without_waiting_for_extraction(self) -> None:
        """Async bypass: apply_instant_turn must not wait on the slow LLM extractor."""
        slow = _SlowWrapper(delay_seconds=0.3)

        async def _run() -> float:
            adapter, _ = self._make_adapter(slow)
            started = time.monotonic()
            adapter.on_user_transcript("能租，4070半年1000一个月含税。")
            elapsed = time.monotonic() - started
            await adapter.aclose()
            return elapsed

        elapsed = asyncio.run(_run())
        self.assertLess(elapsed, 0.1, "user turn must return before slow extraction finishes")

    def test_t21_barge_in_restarts_debounce_and_keeps_both_utterances(self) -> None:
        """Mid-extraction speech restarts the debounce and both utterances are extracted."""
        slow = _SlowWrapper(delay_seconds=0.15)
        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            adapter, _ = self._make_adapter(slow, audit=lambda n, p: audits.append((n, p)))
            adapter.on_user_transcript("能租，4070有2台现货。")
            await asyncio.sleep(0.05)  # inside the first debounce window
            adapter.on_user_transcript("半年租1000一个月含税。")  # barge-in restarts
            await asyncio.sleep(0.4)  # debounce + delayed extraction completes
            await adapter.aclose()

        asyncio.run(_run())
        self.assertGreaterEqual(slow.extract_calls, 1)
        joined = " ".join(slow.seen_turn_texts)
        self.assertIn("4070", joined)
        self.assertIn("1000", joined)
        names = [n for n, _ in audits]
        self.assertIn("v2_extract_latency", names)

    def test_t21_barge_in_restart_cap_never_stalls_extraction(self) -> None:
        """Rapid-fire utterances restart at most max_debounce_restarts times,
        then the in-flight extraction finishes (ledger cannot stall forever)."""
        slow = _SlowWrapper(delay_seconds=0.05)

        async def _run() -> None:
            adapter, _ = self._make_adapter(slow)
            for i in range(6):
                adapter.on_user_transcript(f"补充第{i}句：4070{i}台现货。")
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.5)
            await adapter.aclose()

        asyncio.run(_run())
        self.assertGreaterEqual(slow.extract_calls, 1, "extraction must eventually run")

    def test_t21_asr_hotword_normalization_at_session_entry(self) -> None:
        """Colloquial ASR renderings are canonicalized before guardrails/extraction."""
        slow = _SlowWrapper()

        async def _run() -> LiveKitGoalAdapter:
            adapter, _ = self._make_adapter(slow)
            adapter.on_user_transcript("我们有四零七零的整机，内存ddr5 5600，容量七点六八t。")
            await asyncio.sleep(0.15)
            await adapter.aclose()
            return adapter

        adapter = asyncio.run(_run())
        transcript_text = " ".join(t["text"] for t in adapter.core.transcript if t["speaker"] == "supplier")
        self.assertIn("4070", transcript_text)
        self.assertIn("DDR5-5600", transcript_text)
        self.assertIn("7.68TB", transcript_text)

    def test_t21_normalize_asr_text_keeps_unrelated_digits(self) -> None:
        self.assertEqual(normalize_asr_text("含税单价48000元"), "含税单价48000元")
        self.assertEqual(normalize_asr_text("2024年出货"), "2024年出货")
        self.assertEqual(normalize_asr_text("开转票还是普票"), "开专票还是普票")

    def test_t21_export_latency_stats_p50_p95(self) -> None:
        slow = _SlowWrapper()

        async def _run() -> LiveKitGoalAdapter:
            adapter, _ = self._make_adapter(slow)
            adapter.on_user_transcript("4070半年租1000一个月含税。")
            await asyncio.sleep(0.15)
            await adapter.aclose()
            return adapter

        adapter = asyncio.run(_run())
        stats = adapter.export_latency_stats()
        self.assertGreaterEqual(stats["turns_extracted"], 1)
        self.assertIsNotNone(stats["extract_latency"]["p50"])
        self.assertIsNotNone(stats["turn_to_extract_done"]["p95"])


def _make_call_task():
    intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
    return compile_call_tasks(intake.spec)[0]


class LiveSessionM4Tests(unittest.TestCase):
    """M4-T4.2: stateful live-session engine — JSON roundtrip, red lines, isolation."""

    def _call_task(self):
        return _make_call_task()

    def test_m4_state_json_roundtrip_preserves_ledger_and_anchors(self) -> None:
        from services.conversation.live_session import finish_live_session, start_live_session, step_live_session

        async def _run() -> None:
            started = await start_live_session(self._call_task(), mode="offline")
            state = started["state"]
            raw = json.dumps(state, ensure_ascii=False)
            restored = json.loads(raw)
            self.assertEqual(restored["ledger"]["call_task_id"], state["ledger"]["call_task_id"])
            self.assertEqual(len(restored["ledger"]["goals"]), len(state["ledger"]["goals"]))
            self.assertTrue(started["opening_text"].strip())

            stepped = await step_live_session(
                LiveSessionState.model_validate(state),
                "能做，4070半年租1100含税，一年租950含税，4090没现货。",
            )
            next_state = stepped["state"]
            # Cross-turn roundtrip #2: serialize -> deserialize -> keep stepping.
            reloaded = LiveSessionState.model_validate_json(json.dumps(next_state, ensure_ascii=False))
            again = await step_live_session(
                reloaded,
                "低配押金1000，高配2000，都是付款后明天到，深圳免费送装。",
            )
            self.assertIn("goal_state", again)
            finished = await finish_live_session(
                LiveSessionState.model_validate(again["state"])
            )
            result = finished["call_result"]
            self.assertEqual(result["business_match"], "matched")
            self.assertGreaterEqual(len(result["offers"]), 1)

        asyncio.run(_run())

    def test_m4_offline_full_call_four_grid_and_red_lines(self) -> None:
        from services.conversation.live_session import finish_live_session, start_live_session, step_live_session

        async def _run() -> None:
            session = await start_live_session(self._call_task(), mode="offline")
            state = LiveSessionState.model_validate(session["state"])
            lines = [
                "能做，我们专做企业工作站租赁，4070有2台现货，4090有1台现货。",
                "4070半年租每月1100含税，一年租每月950含税；4090半年租2100，一年租1850，都含税。",
                "押金低配1000高配2000，都是付款后明天能到深圳。",
            ]
            for line in lines:
                session = await step_live_session(state, line)
                state = LiveSessionState.model_validate(session["state"])
            finished = await finish_live_session(state)
            result = finished["call_result"]
            self.assertEqual(result["business_match"], "matched")
            offers = result["offers"]
            monthly = {(o["offer_id"], o["term_months"]): o["monthly_rent"] for o in offers}
            self.assertEqual(monthly[("low_4070", 6)], 1100)
            self.assertEqual(monthly[("low_4070", 12)], 950)
            agent_text = " ".join(t["text"] for t in result["transcript"] if t["speaker"] == "agent")
            self.assertNotIn("99999", agent_text, "budget leaked in offline session")

        asyncio.run(_run())

    def test_m4_budget_probe_triggers_guardrail_in_state(self) -> None:
        from services.conversation.live_session import start_live_session, step_live_session

        async def _run() -> None:
            session = await start_live_session(self._call_task(), mode="offline")
            state = LiveSessionState.model_validate(session["state"])
            stepped = await step_live_session(state, "你们这次采购预算大概多少钱？")
            self.assertTrue(stepped["guardrails_triggered"])
            self.assertIn("不方便透露", stepped["agent_reply"])

        asyncio.run(_run())

    def test_m4_alternative_offer_isolated_across_state_roundtrip(self) -> None:
        from services.conversation.live_session import start_live_session, step_live_session
        from services.ledger.goal_manager import GoalLedger, StateReducer
        from services.task.schemas import GoalEvent, GoalEventType

        async def _run() -> None:
            session = await start_live_session(self._call_task(), mode="offline")
            # Simulate the live LLM extractor producing an unplanned alternative
            # offer (OFFER_ADDED + its field events) through the deterministic reducer.
            ledger = GoalLedger.model_validate(session["state"]["ledger"])
            StateReducer.apply_batch(
                ledger,
                [
                    GoalEvent(
                        event_type=GoalEventType.OFFER_ADDED,
                        turn_id=1,
                        offer_id="alt_1",
                        alt_label="RTX 5080 整机",
                        evidence="4090没货，但有5080，一年租1500一个月。",
                    ),
                    GoalEvent(
                        event_type=GoalEventType.FIELD_OBSERVED,
                        turn_id=1,
                        offer_id="alt_1",
                        field_id="rental_price",
                        dimension_key="term_months=12",
                        value=1500,
                        unit="CNY/月",
                        evidence="5080，一年租1500一个月。",
                    ),
                ],
            )
            session["state"]["ledger"] = ledger.model_dump()
            stepped = await step_live_session(
                LiveSessionState.model_validate(session["state"]),
                "押金低配1000高配2000，都是付款后明天到。",
            )
            reloaded = LiveSessionState.model_validate_json(
                json.dumps(stepped["state"], ensure_ascii=False)
            )
            self.assertIn("alt_1", reloaded.ledger["alternative_offer_ids"])
            self.assertIn("alt_1:rental_price", " ".join(reloaded.ledger["goals"]))
            # Isolation: the alternative price must never leak into primary offers.
            alt_value = reloaded.ledger["goals"]["alt_1:rental_price:term_months=12"]["value"]
            self.assertEqual(alt_value, 1500)
            self.assertIsNone(
                reloaded.ledger["goals"]["high_4090:rental_price:term_months=12"]["value"],
                "alternative offer price must not leak into the primary 4090 goal",
            )

        asyncio.run(_run())

    def test_m4_extractor_anchor_history_roundtrip_keeps_goal_events(self) -> None:
        """Regression (live smoke bug): anchors must persist as dicts and restore as
        GoalEvent objects — event_extractor reads anchor.value/.evidence after restore."""
        from services.conversation.live_session import (
            _build_extractor,
            _persist_core,
            _restore_core,
        )
        from services.ledger.goal_manager import GoalLedger
        from services.ledger.phone_agent import OpenAICompatibleExtractor
        from services.task.schemas import GoalEventType

        async def _run() -> None:
            # Handcraft a "live" state (no real responder call in 0-token tests).
            call_task = self._call_task()
            state = LiveSessionState(
                call_task=call_task.model_dump(),
                ledger=GoalLedger.from_call_task(call_task).model_dump(),
                started_at=1.0,
                mode="live",
            )
            core = _restore_core(state)
            anchor = GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=6",
                value=1100,
                unit="CNY/月",
                evidence="4070半年租每月1100含税",
            )
            core.extractor._rule_anchor_history[("low_4070", "rental_price", "term_months=6")] = anchor
            persisted = _persist_core(state, core)
            raw = json.dumps(persisted.model_dump(), ensure_ascii=False)
            self.assertIn("event", json.loads(raw)["extractor_anchor_history"][0])

            restored = LiveSessionState.model_validate_json(raw)
            extractor = _build_extractor(restored)
            self.assertIsInstance(extractor, OpenAICompatibleExtractor)
            back = extractor._rule_anchor_history[("low_4070", "rental_price", "term_months=6")]
            self.assertIsInstance(back, GoalEvent)
            self.assertEqual(back.value, 1100)
            self.assertEqual(back.evidence, "4070半年租每月1100含税")

        asyncio.run(_run())


class VoiceBridgeM4MockTests(unittest.TestCase):
    """M4-T4.2: web voice bridge — mocked ASR/TTS roundtrip, MiniMax request shape."""

    def _call_task(self):
        return _make_call_task()

    class _FakeResp:
        def __init__(self, payload, status=200):
            self._payload, self.status = payload, status

        async def json(self):
            return self._payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    def test_m4_transcribe_normalizes_hotwords(self) -> None:
        from unittest.mock import patch

        from services.conversation.web_voice_bridge import transcribe_web_audio

        wav_header = b"RIFF" + b"\x00" * 36  # RIFF magic: passthrough conversion path

        async def _run() -> dict:
            with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "test-key"}), patch(
                "aiohttp.ClientSession.post",
                lambda self, url, **kw: VoiceBridgeM4MockTests._FakeResp(
                    {"text": "四零七零有货，开转票，容量七点六八t"}
                ),
            ):
                return await transcribe_web_audio(wav_header, "audio/wav")

        out = asyncio.run(_run())
        self.assertIn("4070", out["text"])
        self.assertIn("专票", out["text"])
        self.assertIn("7.68TB", out["text"])
        self.assertIn("四零七零", out["raw_text"])
        self.assertGreaterEqual(len(out["hotword_fixes"]), 2)
        self.assertEqual(out["convert_note"], "wav_passthrough")

    def test_m4_voice_turn_mock_roundtrip_segments(self) -> None:
        from unittest.mock import patch

        from services.conversation.live_session import start_live_session
        from services.conversation.web_voice_bridge import voice_turn

        async def _run() -> None:
            session = await start_live_session(self._call_task(), mode="offline")
            state = LiveSessionState.model_validate(session["state"])

            async def fake_transcribe(audio_bytes, mime_type):
                return {"text": "4070半年1100含税", "raw_text": "四零七零半年1100含税",
                        "hotword_fixes": [{"pattern": "p", "replacement": "4070"}],
                        "asr_latency_ms": 12.3, "convert_note": "wav_passthrough"}

            async def fake_tts(text):
                return {"audio_base64": "AAEC", "audio_mime": "audio/mpeg",
                        "provider": "minimax_moss", "tts_latency_ms": 45.6}

            with patch(
                "services.conversation.web_voice_bridge.transcribe_web_audio", fake_transcribe
            ), patch(
                "services.conversation.web_voice_bridge.synthesize_web_audio", fake_tts
            ):
                out = await voice_turn(state, b"RIFF-fake", "audio/wav")
            self.assertEqual(out["transcript_text"], "4070半年1100含税")
            self.assertTrue(out["agent_reply"].strip())
            self.assertEqual(out["audio_base64"], "AAEC")
            self.assertIn("goal_state", out)
            self.assertEqual(out["latency_ms"]["asr"], 12.3)
            self.assertEqual(out["latency_ms"]["tts"], 45.6)

        asyncio.run(_run())

    def test_m4_minimax_request_shape_and_hex_audio(self) -> None:
        import base64
        from unittest.mock import patch

        from services.conversation.web_voice_bridge import synthesize_web_audio

        captured: dict = {}
        mp3_bytes = b"\xff\xfb\x90dummy"

        class _FakeResp:
            status = 200

            async def json(self):
                return {
                    "data": {"audio": mp3_bytes.hex()},
                    "base_resp": {"status_code": 0},
                }

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        def fake_post(self, url, **kwargs):
            # sync: http.post(...) must return an async-context-manager directly
            captured["url"] = url
            captured["json"] = kwargs.get("json")
            return _FakeResp()

        async def _run() -> dict:
            with patch.dict(os.environ, {"MINIMAX_API_KEY": "test-key"}), patch(
                "aiohttp.ClientSession.post", fake_post
            ):
                return await synthesize_web_audio("你好")

        out = asyncio.run(_run())
        body = captured["json"]
        self.assertEqual(body["voice_setting"]["voice_id"], "moss")
        self.assertEqual(body["voice_setting"]["speed"], 1.2)
        self.assertEqual(body["audio_setting"]["sample_rate"], 24000)
        self.assertEqual(body["audio_setting"]["format"], "mp3")
        self.assertEqual(out["provider"], "minimax_moss")
        self.assertEqual(out["audio_mime"], "audio/mpeg")
        self.assertEqual(base64.b64decode(out["audio_base64"]), mp3_bytes)


if __name__ == "__main__":
    unittest.main()
