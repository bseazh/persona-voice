"""Regression tests for the 4 root-cause fixes from live call ec4c10af."""
from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from services.conversation import rules
from services.conversation.call_state import CallSettings
from services.conversation.context import build_situation_card
from services.conversation.de_robotize import (
    TurnReadStreamFilter,
    de_robotize_text,
    holdback_length,
)
from services.conversation.prompt_builder import build_chat_brain_prompt
from services.task.main_agent import compile_call_tasks, parse_requirement_universal


def _run_stream_pipeline(chunks: list[str]) -> str:
    """Replicate llm_node's streaming TurnReadStreamFilter -> holdback -> de_robotize pipeline."""
    flt = TurnReadStreamFilter()
    pending = ""
    out: list[str] = []
    for chunk in chunks:
        piece = flt.feed(chunk)
        if not piece:
            continue
        pending += piece
        hold = holdback_length(pending)
        if len(pending) > hold:
            flush_text = pending[: len(pending) - hold]
            pending = pending[len(pending) - hold :]
            cleaned, _ = de_robotize_text(flush_text)
            if cleaned:
                out.append(cleaned)
    tail = flt.flush()
    if tail:
        pending += tail
    if pending:
        cleaned, _ = de_robotize_text(pending)
        if cleaned:
            out.append(cleaned)
    return "".join(out)


class Fix1InvoiceWordingTests(unittest.TestCase):
    def test_workstation_dual_profile_uses_plain_spoken_invoice_wording(self) -> None:
        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
            "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。",
            mode="offline",
        )
        self.assertEqual(intake.matched_profile, "workstation_rental_dual")
        task = compile_call_tasks(intake.spec)[0]
        self.assertIsNotNone(task.buyer_facts)
        self.assertNotIn("13%", task.buyer_facts.delivery_invoice)
        self.assertIn("需要开专票", task.buyer_facts.delivery_invoice)
        prompt = build_chat_brain_prompt(task)
        self.assertNotIn("13%", prompt)
        self.assertIn("需要开专票", prompt)

    def test_plc_replacement_profile_uses_plain_spoken_invoice_wording(self) -> None:
        intake = parse_requirement_universal(
            "深圳觅拓做智能分选设备，想找西门子 S7-1200 G2 的国产 PLC 替代。",
            mode="offline",
        )
        self.assertEqual(intake.matched_profile, "plc_replacement")
        task = compile_call_tasks(intake.spec)[0]
        self.assertIsNotNone(task.buyer_facts)
        self.assertNotIn("13%", task.buyer_facts.delivery_invoice)
        self.assertIn("需要开专票", task.buyer_facts.delivery_invoice)
        prompt = build_chat_brain_prompt(task)
        self.assertNotIn("13%", prompt)
        self.assertIn("需要开专票", prompt)


class Fix2TextFillerTimeoutTests(unittest.TestCase):
    def test_text_filler_timeout_raised_to_1_5s(self) -> None:
        self.assertEqual(rules.TEXT_FILLER_TIMEOUT_S, 1.5)
        self.assertGreater(rules.TEXT_FILLER_TIMEOUT_S, rules.AUDIO_FILLER_DELAY_S)
        r06 = next(r for r in rules.RULES if "R-08" in r["merged_from"])
        self.assertIn("TEXT_FILLER_TIMEOUT_S=1.5", r06["threshold"])
        self.assertIn("1.5s", r06["desc"])

    def test_call_settings_default_timeout_follows_rule_constant(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "VOICE_TIMEOUT_FILLER_S"}
        with patch.dict(os.environ, env, clear=True):
            settings = CallSettings.from_env()
        self.assertEqual(settings.timeout_filler_s, 1.5)


class Fix3Slot3AskedQuestionsBoundaryTests(unittest.TestCase):
    def _render_and_trace(self, agent_utterances: list[str]) -> tuple[str, list[dict]]:
        core = SimpleNamespace(
            turns=[("agent", u) for u in agent_utterances],
            ledger=None,
            call_task=None,
            last_caution_note=None,
        )
        card = build_situation_card(core)
        return card.render(), card.to_trace_dict()["asked_questions"]

    def test_does_not_slice_ascii_model_token_mid_word(self) -> None:
        rendered, traced = self._render_and_trace(
            ["想问下你们这边有没有RTX4070 和4090 各一款能报个价吗？"]
        )
        self.assertNotIn("「TX4070", rendered)
        self.assertIn("「RTX4070 和4090 各一款能报个价吗？」", rendered)
        self.assertEqual(traced[0]["q"], "RTX4070 和4090 各一款能报个价吗？")

    def test_snaps_to_clean_clause_boundary_without_dangling_prefix(self) -> None:
        rendered, traced = self._render_and_trace(
            ["好的，货送深圳南山；另外租半年的话价格怎么算？"]
        )
        self.assertNotIn("「的，", rendered)
        self.assertIn("「另外租半年的话价格怎么算？」", rendered)
        self.assertEqual(traced[0]["q"], "另外租半年的话价格怎么算？")

    def test_snaps_to_comma_boundary_when_no_semicolon(self) -> None:
        rendered, traced = self._render_and_trace(
            ["是的，我们想问下你们深圳南山这边能送货上门吗？"]
        )
        self.assertNotIn("「的，", rendered)
        self.assertIn("「我们想问下你们深圳南山这边能送货上门吗？」", rendered)
        self.assertEqual(traced[0]["q"], "我们想问下你们深圳南山这边能送货上门吗？")

    def test_short_questions_preserved_verbatim(self) -> None:
        rendered, traced = self._render_and_trace(["付款后几天能到深圳？"])
        self.assertIn("「付款后几天能到深圳？」", rendered)
        self.assertEqual(traced[0]["q"], "付款后几天能到深圳？")


class Fix4StreamingCommaPreservationTests(unittest.TestCase):
    def test_streaming_preserves_commas_in_turn4_and_turn11(self) -> None:
        turn4 = _run_stream_pipeline(["哦没现货啊", "，那付款后大概多久能到货？"])
        self.assertEqual(turn4, "哦没现货啊，那付款后大概多久能到货？")

        turn11 = _run_stream_pipeline(["好的", "，", "那先这样", "，", "谢谢您", "，", "您忙。"])
        self.assertEqual(turn11, "好的，那先这样，谢谢您，您忙。")

    def test_standalone_comma_and_leading_comma_chunks_untouched_without_robotic_hit(self) -> None:
        self.assertEqual(de_robotize_text("，"), ("，", []))
        self.assertEqual(de_robotize_text("，谢谢您"), ("，谢谢您", []))

    def test_robotic_replacement_still_cleans_leftover_leading_comma(self) -> None:
        cleaned, hits = de_robotize_text("先不打扰您了，再见。", clean_mode="legacy")
        self.assertEqual(cleaned, "再见。")
        self.assertIn("先不打扰您了", hits)


if __name__ == "__main__":
    unittest.main()
