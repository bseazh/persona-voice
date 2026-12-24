"""CCGPT P1：大脑与语音增强测试（Task 1: 实时画像旁路 / 称呼适配）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.conversation import archive, supplier_memory
from services.conversation.call_state import (
    CallSettings,
    CallState,
    CallerProfile,
    infer_caller_profile,
)
from services.conversation.context import assemble_turn_context, build_situation_card
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.task.main_agent import (
    compile_call_tasks,
    extract_asr_hotwords,
    parse_requirement_universal,
)

REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)


def _core() -> PhoneSessionCore:
    intake = parse_requirement_universal(REQUEST, mode="offline")
    core = PhoneSessionCore(compile_call_tasks(intake.spec)[0], extractor=HeuristicRuleExtractor())
    core.note_agent_turn("您好，想了解一下工作站租赁的情况。")
    return core


class CallerProfileTests(unittest.TestCase):
    def test_infer_caller_profile_ambiguous_returns_unknown(self) -> None:
        profile = infer_caller_profile(["喂，哪位？"])
        self.assertIsInstance(profile, CallerProfile)
        self.assertEqual(profile.gender, "unknown")
        self.assertLess(profile.confidence, 0.7)
        self.assertEqual(profile.title_hint, "")

        empty_profile = infer_caller_profile([])
        self.assertEqual(empty_profile.gender, "unknown")
        self.assertEqual(empty_profile.confidence, 0.0)
        self.assertEqual(empty_profile.title_hint, "")

    def test_infer_caller_profile_explicit_female_and_male(self) -> None:
        female = infer_caller_profile([], explicit_hint="王女士")
        self.assertEqual(female.gender, "female")
        self.assertGreaterEqual(female.confidence, 0.9)
        self.assertEqual(female.title_hint, "王女士")

        neutral = infer_caller_profile([], explicit_hint="张总")
        self.assertEqual(neutral.gender, "unknown")
        self.assertLess(neutral.confidence, 0.7)
        self.assertEqual(neutral.title_hint, "张总")

        male = infer_caller_profile([], explicit_hint="李先生")
        self.assertEqual(male.gender, "male")
        self.assertGreaterEqual(male.confidence, 0.9)
        self.assertEqual(male.title_hint, "李先生")

        for title in ("王经理", "陈工", "李老板"):
            prof = infer_caller_profile([], explicit_hint=title)
            self.assertEqual(prof.gender, "unknown")
            self.assertLess(prof.confidence, 0.7)
            self.assertEqual(prof.title_hint, title)

        self_intro_female = infer_caller_profile(["喂你好，我姓王，叫我王女士"])
        self.assertEqual(self_intro_female.gender, "female")
        self.assertGreaterEqual(self_intro_female.confidence, 0.9)
        self.assertEqual(self_intro_female.title_hint, "王女士")

        self_intro_male = infer_caller_profile(["我是李先生，什么事？"])
        self.assertEqual(self_intro_male.gender, "male")
        self.assertGreaterEqual(self_intro_male.confidence, 0.9)
        self.assertEqual(self_intro_male.title_hint, "李先生")

    def test_context_injects_title_hint_only_when_confident_and_stays_under_1200(self) -> None:
        core = _core()
        core.call_state = CallState(
            settings=CallSettings(enable_turn_read_tag=False),
            caller_profile=CallerProfile(gender="unknown", confidence=0.5, title_hint="张总"),
        )
        low_card = build_situation_card(core)
        self.assertIsNone(low_card.caller_title_hint)
        low_ctx = assemble_turn_context(core)
        self.assertNotIn("对方称呼：", low_ctx.situation_text)
        self.assertNotIn("caller_title_hint", low_card.to_trace_dict())

        core.call_state.caller_profile = CallerProfile(
            gender="female", confidence=0.95, title_hint="王女士"
        )
        high_card = build_situation_card(core)
        self.assertEqual(high_card.caller_title_hint, "王女士")
        high_ctx = assemble_turn_context(core)
        self.assertIn("对方称呼：王女士", high_ctx.situation_text)
        self.assertEqual(high_card.to_trace_dict().get("caller_title_hint"), "王女士")
        self.assertLessEqual(len(high_ctx.task_brief), 1200)

    def test_call_state_and_settings_defaults(self) -> None:
        state = CallState()
        self.assertEqual(state.caller_profile, CallerProfile())
        self.assertEqual(state.backchannel_count, 0)
        self.assertEqual(state.tts_chars_total, 0)
        self.assertEqual(state.tts_cost_cny_est, 0.0)
        self.assertFalse(state.settings.backchannel_enabled)

        with patch.dict(os.environ, {"VOICE_BACKCHANNEL_ENABLED": "1"}):
            enabled_settings = CallSettings.from_env()
        self.assertTrue(enabled_settings.backchannel_enabled)


class HotwordExtractionTests(unittest.TestCase):
    def test_extract_asr_hotwords_dedups_filters_single_chars_and_caps_100(self) -> None:
        many_models = [f"型号{i:03d}" for i in range(150)]
        task_spec = {
            "subjects": [
                {
                    "id": "low",
                    "label": "低配版工作站，RTX 4070（的、了、有、是）",
                    "requirements": {"gpu": "RTX 4070 / 4090", "note": "、，。！"},
                    "reference_models": ["RTX 4070", "RTX 4090", "rtx 4070", *many_models],
                },
                {
                    "id": "high",
                    "label": "高配版，S7-1200 G2",
                    "requirements": {"brand": "西门子;联想;惠普"},
                    "reference_models": ["戴尔", "联想", "a", "的"],
                },
            ],
            "constraints": {
                "brand_scope": ["联想", "惠普", "戴尔", "HP"],
                "discovery": {"brand_keywords": ["英伟达", "西门子"]},
                "scene_word": "工作站租赁",
            },
            "target_fields": [
                {"id": "price", "label": "月租"},
                {"id": "delivery", "label": "供货时间"},
            ],
            "supplier": {"name": "深圳星辰算力科技"},
        }
        hotwords = extract_asr_hotwords(task_spec)
        self.assertIsInstance(hotwords, list)
        self.assertLessEqual(len(hotwords), 100)
        self.assertEqual(len(hotwords), len({w.casefold() for w in hotwords}))
        for word in hotwords:
            self.assertGreaterEqual(len(word), 2)
            self.assertNotIn(word, {"的", "了", "有", "是"})
        self.assertIn("RTX 4070", hotwords)
        self.assertIn("RTX 4090", hotwords)
        self.assertTrue(any(brand in hotwords for brand in ("联想", "惠普", "戴尔")))

    def test_extract_asr_hotwords_accepts_pydantic_specs_and_max_words(self) -> None:
        intake = parse_requirement_universal(REQUEST, mode="offline")
        call_task = compile_call_tasks(intake.spec)[0]

        from_inquiry = extract_asr_hotwords(intake.spec, max_words=5)
        self.assertLessEqual(len(from_inquiry), 5)
        self.assertTrue(all(len(w) >= 2 for w in from_inquiry))

        from_call = extract_asr_hotwords(call_task, max_words=100)
        self.assertLessEqual(len(from_call), 100)
        self.assertIn(call_task.supplier.name, from_call)

        self.assertEqual(extract_asr_hotwords(task_spec={}, max_words=0), [])


class SupplierMemoryTests(unittest.TestCase):
    def test_supplier_memory_missing_phone_returns_missing_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "memory.db"
            mem = supplier_memory.get("13800138000", db_path=db_path)
            self.assertEqual(mem.phone, "13800138000")
            self.assertEqual(mem.status, "missing")
            self.assertEqual(mem.reason, "no_record")
            self.assertEqual(mem.facts, {})
            self.assertEqual(mem.calls, [])

            blank = supplier_memory.get("   ", db_path=db_path)
            self.assertEqual(blank.phone, "")
            self.assertEqual(blank.status, "missing")
            self.assertEqual(blank.reason, "no_record")

    def test_supplier_memory_record_and_recall_merges_calls_and_facts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "memory.db"
            first = supplier_memory.record(
                "13800138000",
                call_id="call_001",
                facts={"monthly_rent": 900, "has_stock": True},
                summary="有现货，月租900",
                disposition="interested",
                task_id="task_ws",
                db_path=db_path,
            )
            self.assertEqual(first.status, "ok")
            self.assertEqual(first.calls, ["call_001"])

            second = supplier_memory.record(
                " 13800138000 ",
                call_id="call_002",
                facts={"monthly_rent": 880, "delivery": "3天"},
                summary="二通确认月租880，3天到货",
                task_id="task_ws",
                db_path=db_path,
            )
            self.assertEqual(second.calls, ["call_001", "call_002"])
            # Duplicate call_id should not be appended twice
            supplier_memory.record(
                "13800138000",
                call_id="call_002",
                facts={"tax_included": True},
                task_id="task_ws",
                db_path=db_path,
            )

            recalled = supplier_memory.get("13800138000", task_id="task_ws", db_path=db_path)
            self.assertEqual(recalled.status, "ok")
            self.assertEqual(recalled.reason, "recalled")
            self.assertEqual(recalled.calls, ["call_001", "call_002"])
            self.assertEqual(
                recalled.facts,
                {
                    "monthly_rent": 880,
                    "has_stock": True,
                    "delivery": "3天",
                    "tax_included": True,
                },
            )
            self.assertEqual(recalled.summary, "二通确认月租880，3天到货")
            self.assertEqual(recalled.disposition, "interested")
            self.assertTrue(recalled.updated_at)

            # Different task_id is isolated
            other_task = supplier_memory.get("13800138000", task_id="task_other", db_path=db_path)
            self.assertEqual(other_task.status, "missing")

    def test_supplier_memory_expired_record_ignored_after_ttl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "memory.db"
            old_ts = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
            supplier_memory.record(
                "13900139000",
                call_id="call_old",
                facts={"monthly_rent": 1000},
                summary="一个月前的报价",
                db_path=db_path,
                updated_at=old_ts,
            )

            expired = supplier_memory.get("13900139000", db_path=db_path, ttl_days=30)
            self.assertEqual(expired.phone, "13900139000")
            self.assertEqual(expired.status, "missing")
            self.assertEqual(expired.reason, "expired")
            self.assertEqual(expired.facts, {})
            self.assertEqual(expired.calls, [])

            within_ttl = supplier_memory.get("13900139000", db_path=db_path, ttl_days=60)
            self.assertEqual(within_ttl.status, "ok")

    def test_supplier_memory_db_error_degrades_gracefully_without_raising(self) -> None:
        with patch(
            "services.task.runtime.checkpointer.get_supplier_memory",
            side_effect=RuntimeError("sqlite locked"),
        ):
            mem = supplier_memory.get("13700137000")
        self.assertEqual(mem.phone, "13700137000")
        self.assertEqual(mem.status, "missing")
        self.assertEqual(mem.reason, "memory_unavailable")
        self.assertEqual(mem.facts, {})
        self.assertEqual(mem.calls, [])

    def test_context_injects_supplier_memory_only_when_ok_and_non_empty(self) -> None:
        core = _core()
        core.supplier_memory = supplier_memory.SupplierMemory(
            phone="13800138000",
            status="missing",
            reason="expired",
            summary="不应注入",
        )
        missing_card = build_situation_card(core)
        self.assertIsNone(missing_card.supplier_memory_summary)
        missing_ctx = assemble_turn_context(core)
        self.assertNotIn("历史记忆：", missing_ctx.situation_text)
        self.assertNotIn("supplier_memory_summary", missing_card.to_trace_dict())

        core.supplier_memory = supplier_memory.SupplierMemory(
            phone="13800138000",
            status="ok",
            reason="recalled",
            facts={"monthly_rent": 880},
            calls=["call_001"],
            summary="上次确认月租880元",
        )
        ok_card = build_situation_card(core)
        self.assertEqual(ok_card.supplier_memory_summary, "上次确认月租880元")
        ok_ctx = assemble_turn_context(core)
        self.assertIn("历史记忆：上次确认月租880元", ok_ctx.situation_text)
        self.assertEqual(ok_card.to_trace_dict().get("supplier_memory_summary"), "上次确认月租880元")
        self.assertLessEqual(len(ok_ctx.task_brief), 1200)

        # Fallback to compact facts when summary is empty
        core.supplier_memory = supplier_memory.SupplierMemory(
            phone="13800138000",
            status="ok",
            reason="recalled",
            facts={"月租": "880元"},
            calls=["call_001"],
            summary="",
        )
        facts_card = build_situation_card(core)
        self.assertEqual(facts_card.supplier_memory_summary, "月租=880元")


class ArchiveTelemetryTests(unittest.TestCase):
    def test_build_turn_trace_surfaces_asr_latency_ms_and_tts_cost(self) -> None:
        events = [
            {
                "seq": 1,
                "kind": "voice.turn_context_snapshot",
                "turn_id": 1,
                "payload": {
                    "turn_seq": 1,
                    "turn_id": 1,
                    "entry": "unified",
                    "user_text": "有现货，月租九百。",
                    "policy_action": "llm",
                },
            },
            {
                "seq": 2,
                "kind": "voice.turn_output_snapshot",
                "turn_id": 1,
                "payload": {
                    "turn_seq": 1,
                    "turn_id": 1,
                    "raw_llm_text": "好的，那含税吗？",
                    "tts_text": "好的，那含税吗？",
                    "final": True,
                },
            },
            {
                "seq": 3,
                "kind": "voice.turn_latency",
                "turn_id": 1,
                "payload": {
                    "e2e_latency": 1.2,
                    "transcription_delay": 0.245,
                },
            },
            {
                "seq": 4,
                "kind": "voice.turn_context_snapshot",
                "turn_id": 2,
                "payload": {
                    "turn_seq": 2,
                    "turn_id": 2,
                    "entry": "unified",
                    "user_text": "含税的。",
                    "policy_action": "llm",
                },
            },
            {
                "seq": 5,
                "kind": "voice.turn_output_snapshot",
                "turn_id": 2,
                "payload": {
                    "turn_seq": 2,
                    "turn_id": 2,
                    "raw_llm_text": "被丢弃的重复句",
                    "tts_text": "被丢弃的重复句",
                    "final": False,
                },
            },
            {
                "seq": 6,
                "kind": "voice.turn_output_snapshot",
                "turn_id": 2,
                "payload": {
                    "turn_seq": 2,
                    "turn_id": 2,
                    "raw_llm_text": "明白，谢谢。",
                    "tts_text": "明白，谢谢。",
                    "final": True,
                },
            },
            {
                "seq": 7,
                "kind": "voice.turn_latency",
                "turn_id": 2,
                "payload": {
                    "e2e_latency": 0.9,
                    "asr_latency_ms": 180.5,
                },
            },
        ]

        cards = archive.build_turn_trace(events)
        self.assertEqual(len(cards), 2)
        self.assertEqual(cards[0].get("asr_latency_ms"), 245.0)
        self.assertEqual(cards[1].get("asr_latency_ms"), 180.5)

        telemetry = archive.summarize_call_telemetry(events)
        # final=True texts: "好的，那含税吗？" (8 chars) + "明白，谢谢。" (6 chars) = 14 chars
        self.assertEqual(telemetry["tts_chars_total"], 14)
        self.assertEqual(telemetry["tts_cost_cny_est"], round((14 / 1000.0) * 0.03, 6))
        self.assertEqual(
            telemetry["turn_asr_latency_ms"],
            [
                {"turn_seq": 1, "turn_id": 1, "asr_latency_ms": 245.0},
                {"turn_seq": 2, "turn_id": 2, "asr_latency_ms": 180.5},
            ],
        )

        # Explicit voice.call_cost event overrides derived tts_cost_cny_est.
        events_with_cost = [
            *events,
            {
                "seq": 8,
                "kind": "voice.call_cost",
                "turn_id": 2,
                "payload": {"tts_chars_total": 1000, "tts_cost_cny_est": 0.03},
            },
        ]
        override_telemetry = archive.summarize_call_telemetry(events_with_cost)
        self.assertEqual(override_telemetry["tts_chars_total"], 1000)
        self.assertEqual(override_telemetry["tts_cost_cny_est"], 0.03)

        rendered = archive.render_turn_trace(cards, telemetry=telemetry)
        self.assertIn("asr_latency_ms 245.0ms", rendered)
        self.assertIn("tts_chars_total=14", rendered)
        self.assertIn(f"tts_cost_cny_est={telemetry['tts_cost_cny_est']}", rendered)


if __name__ == "__main__":
    unittest.main()
