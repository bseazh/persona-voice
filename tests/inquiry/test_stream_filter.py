"""Behavior tests for R4 (streaming de_robotize short-word boundary) & R7 (<r>...</r> stream filter)."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.conversation.de_robotize import (
    TurnReadStreamFilter,
    de_robotize_text,
    holdback_length,
    strip_turn_read_tag,
)


def _simulate_stream_pipeline(chunks: list[str]) -> tuple[str, str | None, list[str]]:
    """模拟真机流式管道：TurnReadStreamFilter -> holdback_length -> de_robotize_text。"""
    flt = TurnReadStreamFilter()
    pending = ""
    out: list[str] = []
    all_hits: list[str] = []
    for chunk in chunks:
        piece = flt.feed(chunk)
        if not piece:
            continue
        pending += piece
        hold = holdback_length(pending)
        if len(pending) > hold:
            flush_text = pending[: len(pending) - hold]
            pending = pending[len(pending) - hold :]
            cleaned, hits = de_robotize_text(flush_text)
            all_hits.extend(hits)
            if cleaned:
                out.append(cleaned)
    tail = flt.flush()
    if tail:
        pending += tail
    if pending:
        cleaned, hits = de_robotize_text(pending)
        all_hits.extend(hits)
        if cleaned:
            out.append(cleaned)
    return "".join(out), flt.read_note, all_hits


class TurnReadStreamFilterTests(unittest.TestCase):
    def test_strips_hidden_read_tag_across_arbitrary_chunks(self) -> None:
        chunks = ["<", "r", ">问身份", "|警觉|", "直答姓何</", "r>", "深圳觅拓的，", "姓何。"]
        spoken, note, _ = _simulate_stream_pipeline(chunks)
        self.assertEqual(spoken, "深圳觅拓的，姓何。")
        self.assertEqual(note, "问身份|警觉|直答姓何")
        self.assertNotIn("<r>", spoken)
        self.assertNotIn("</r>", spoken)

    def test_zero_delay_passthrough_without_tag(self) -> None:
        flt = TurnReadStreamFilter()
        self.assertEqual(flt.feed("深圳觅拓的"), "深圳觅拓的")
        self.assertEqual(flt.feed("，姓何。"), "，姓何。")
        self.assertEqual(flt.flush(), "")
        self.assertIsNone(flt.read_note)

    def test_unclosed_tag_aborts_cleanly_without_leaking(self) -> None:
        flt = TurnReadStreamFilter(max_tag_chars=20)
        part1 = flt.feed("<r>很长的未闭合内部判读内容超过二十个字符上限了还没闭合")
        self.assertEqual(part1, "")
        self.assertTrue(flt.aborted)
        part2 = flt.feed("好的，我姓何。")
        self.assertEqual(part2, "好的，我姓何。")
        self.assertNotIn("<r>", part2)

    def test_strip_turn_read_tag_cleans_mid_sentence_and_stray_tags(self) -> None:
        cleaned, note = strip_turn_read_tag("<r>转微信|赶时间|核对手机号</r>您这个手机号就是微信吗？")
        self.assertEqual(cleaned, "您这个手机号就是微信吗？")
        self.assertEqual(note, "转微信|赶时间|核对手机号")

        cleaned2, _ = strip_turn_read_tag("好的<r>残缺")
        self.assertNotIn("<r>", cleaned2)


class StreamingDeRobotizeBoundaryTests(unittest.TestCase):
    def test_short_forbidden_words_caught_across_single_char_chunks(self) -> None:
        """归档 legacy 模式下，短词跨单字 chunk 暂扣与替换机制仍正常。"""
        cases = [
            (["请问", "贵", "司是显控吗？"], "贵司", "你们"),
            (["你们有", "对", "应", "款吗？"], "对应款", "替换型号"),
            (["好的，", "不", "过", "先问一句，", "有现货吗？"], "不过先问一句", "有现货吗"),
            (["那", "先", "不打扰您了，再见。"], "先不打扰您了", "再见"),
            (["我是", "真", "人跟您沟通。"], "真人跟您沟通", "语音选型助手"),
            (["我", "稍后用", "这个号加您微信。"], "用这个号加您", "同事用工作微信加您"),
        ]
        with patch.dict(os.environ, {"VOICE_CLEAN_MODE": "legacy"}):
            for chunks, forbidden, expected in cases:
                with self.subTest(forbidden=forbidden):
                    spoken, _, hits = _simulate_stream_pipeline(chunks)
                    self.assertNotIn(forbidden, spoken)
                    self.assertIn(expected, spoken)
                    self.assertTrue(hits)

    def test_default_minimal_mode_preserves_words_and_strips_stage_tags(self) -> None:
        """默认 minimal 模式下不改写业务措辞，仅剥离舞台说明括号与换行。"""
        spoken, _, hits = _simulate_stream_pipeline(["请问", "贵", "司", "（停顿）", "有现货吗？"])
        self.assertIn("贵司", spoken)
        self.assertNotIn("（停顿）", spoken)
        self.assertIn("舞台说明括号", hits)

    def test_normal_text_has_zero_holdback(self) -> None:
        for text in ("深圳觅拓的，姓何。", "您好，", "好的，了解。", "有现货吗？"):
            with self.subTest(text=text):
                self.assertEqual(holdback_length(text), 0)


if __name__ == "__main__":
    unittest.main()
