"""Phase 0（0.3）行为测试：真机房间识别。

FR-010 要求改正三处「把 sim-ai-* 房间当成非真机」的判断：
sim-ai-* 是真机电话房间（网关手机），必须与 consult-* 一样被识别为真机，
用于渠道标签、VAD profile 与接通后等对方先开口（HelloGate）。

房间分类逻辑抽成 services/agent/room_kind.py 的纯函数，这里通过接口验证
行为，不切源码、不读源码断言文字。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from room_kind import (  # noqa: E402
    channel_mode_for_room,
    is_real_device_room,
    prefer_phone_for_room,
    should_wait_for_hello,
)


class RealDeviceRoomTests(unittest.TestCase):
    def test_sim_ai_room_is_real_device(self) -> None:
        self.assertTrue(is_real_device_room("sim-ai-abc123"))
        self.assertTrue(is_real_device_room("sim-ai-"))

    def test_consult_room_is_real_device(self) -> None:
        self.assertTrue(is_real_device_room("consult-abc123"))

    def test_web_room_is_not_real_device(self) -> None:
        self.assertFalse(is_real_device_room("web-demo-1"))
        self.assertFalse(is_real_device_room("text-sim-1"))

    def test_real_device_channel_label_is_sip_phone(self) -> None:
        self.assertEqual(channel_mode_for_room("sim-ai-abc123"), "l3_sip_phone")
        self.assertEqual(channel_mode_for_room("consult-abc123"), "l3_sip_phone")

    def test_web_room_channel_label_is_web_voice(self) -> None:
        self.assertEqual(channel_mode_for_room("web-demo-1"), "l2_web_voice")

    def test_real_device_uses_phone_profile(self) -> None:
        self.assertTrue(prefer_phone_for_room("sim-ai-abc123"))
        self.assertTrue(prefer_phone_for_room("consult-abc123"))

    def test_web_room_does_not_use_phone_profile(self) -> None:
        self.assertFalse(prefer_phone_for_room("web-demo-1"))


class WaitForHelloRoomTests(unittest.TestCase):
    """FR-010：sim-ai-* 不再被排除；其余房间保持原行为。

    原条件 ``... and not startswith('sim-ai-')`` 让 sim-ai-* 之外的房间都启用，
    改正只去掉 sim-ai 排除，因此 pipeline-minimax + v2 开场下所有房间都启用。
    """

    def test_sim_ai_minimax_v2_enables_hello_gate(self) -> None:
        self.assertTrue(should_wait_for_hello("pipeline-minimax", True))

    def test_consult_minimax_v2_enables_hello_gate(self) -> None:
        self.assertTrue(should_wait_for_hello("pipeline-minimax", True))

    def test_web_room_keeps_original_behavior(self) -> None:
        # 原逻辑对非 sim-ai 房间启用，这里不引入新的房间过滤。
        self.assertTrue(should_wait_for_hello("pipeline-minimax", True))

    def test_non_minimax_route_never_enables_hello_gate(self) -> None:
        self.assertFalse(should_wait_for_hello("pipeline", True))

    def test_non_v2_opening_never_enables_hello_gate(self) -> None:
        self.assertFalse(should_wait_for_hello("pipeline-minimax", False))


# ---------------------------------------------------------------------------
# W1 Day 3 追加：web-test-* 浏览器试麦房间分类。
# 只追加，不改上方 FR-010 守护测试的任何断言。
# ---------------------------------------------------------------------------

from room_kind import is_web_test_room, WEB_TEST_PREFIX  # noqa: E402


class WebTestRoomTests(unittest.TestCase):
    """浏览器试麦房间（web-test-*）：不是真机、不走 SIP，但 VAD 与真机同档。

    试麦的目的就是在浏览器里复刻真机打断手感，因此 prefer_phone_for_room
    对 web-test-* 返回 True；渠道标签仍是 l2_web_voice，永远不会触发
    SIP/Asterisk 拨号。
    """

    def test_web_test_room_is_web_test(self) -> None:
        self.assertTrue(is_web_test_room("web-test-abc"))
        self.assertTrue(is_web_test_room("web-test-"))

    def test_other_rooms_are_not_web_test(self) -> None:
        self.assertFalse(is_web_test_room("sim-ai-1"))
        self.assertFalse(is_web_test_room("consult-x"))
        self.assertFalse(is_web_test_room("demo-room"))
        # 前缀是 "web-test-"（带连字符），"web-testing-*" 不算试麦房间。
        self.assertFalse(is_web_test_room("web-testing-1"))

    def test_prefix_constant_matches_spec(self) -> None:
        self.assertEqual(WEB_TEST_PREFIX, "web-test-")

    def test_web_test_room_is_not_real_device(self) -> None:
        self.assertFalse(is_real_device_room("web-test-abc"))

    def test_real_device_rooms_still_real_device(self) -> None:
        # 回归守护：新增 web-test-* 分类不得影响真机识别。
        self.assertTrue(is_real_device_room("sim-ai-1"))
        self.assertTrue(is_real_device_room("consult-x"))

    def test_web_test_room_channel_is_web_voice(self) -> None:
        self.assertEqual(channel_mode_for_room("web-test-abc"), "l2_web_voice")

    def test_web_test_room_uses_phone_profile(self) -> None:
        self.assertTrue(prefer_phone_for_room("web-test-abc"))

    def test_generic_rooms_keep_no_phone_profile(self) -> None:
        # 回归守护：普通 web 演练房间保持原有 False。
        self.assertFalse(prefer_phone_for_room("demo-room"))
        self.assertFalse(prefer_phone_for_room("web-demo-1"))


# ---------------------------------------------------------------------------
# W1 Fri + W2 Task 3 追加：web-test-* 开场白播报判定（should_play_v2_opening）。
# ---------------------------------------------------------------------------

from room_kind import should_play_v2_opening  # noqa: E402


class ShouldPlayV2OpeningTests(unittest.TestCase):
    def test_web_test_room_plays_v2_opening_even_on_pipeline_route(self) -> None:
        self.assertTrue(should_play_v2_opening("pipeline", "web-test-123", "您好"))
        # 回归守护：web-test-* 仍然不是真机，渠道仍是 l2_web_voice。
        self.assertFalse(is_real_device_room("web-test-123"))
        self.assertEqual(channel_mode_for_room("web-test-123"), "l2_web_voice")

    def test_non_web_test_pipeline_room_does_not_play_v2_opening(self) -> None:
        self.assertFalse(should_play_v2_opening("pipeline", "demo-room", "您好"))

    def test_pipeline_minimax_plays_v2_opening(self) -> None:
        self.assertTrue(should_play_v2_opening("pipeline-minimax", "sim-ai-1", "您好"))

    def test_empty_opening_never_plays(self) -> None:
        self.assertFalse(should_play_v2_opening("pipeline", "web-test-123", ""))
        self.assertFalse(should_play_v2_opening("pipeline-minimax", "sim-ai-1", ""))
        self.assertFalse(should_play_v2_opening("pipeline", "web-test-123", "   "))


if __name__ == "__main__":
    unittest.main()
