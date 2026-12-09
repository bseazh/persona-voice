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


if __name__ == "__main__":
    unittest.main()
