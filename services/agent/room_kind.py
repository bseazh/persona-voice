"""真机房间分类（Phase 0 / FR-010）。

真机电话房间的名字以 ``sim-ai-``（网关手机通话）或 ``consult-``（会话房间）
开头；其余（web 演练、文字演练）不是真机。agent.py 里三处曾把 ``sim-ai-*``
额外当成非真机：VAD profile、渠道标签、接通后等对方先开口（HelloGate）。
这里把判断收敛成纯函数，供 agent.py 调用，也便于通过接口测试行为。
W1 Day 3 起新增 ``web-test-*``（浏览器试麦）分类：不是真机、不走 SIP，
但 VAD 与真机同档。
"""
from __future__ import annotations

REAL_DEVICE_PREFIXES = ("consult-", "sim-ai-")

WEB_TEST_PREFIX = "web-test-"


def is_real_device_room(room_name: str) -> bool:
    """True = 真机电话房间（sim-ai-* 与 consult-* 都是真机）。"""
    return str(room_name).startswith(REAL_DEVICE_PREFIXES)


def is_web_test_room(room_name: str) -> bool:
    """True = 浏览器试麦房间（web-test-*）。

    试麦房间永远不是电话房间：不进 is_real_device_room，渠道标签仍是
    l2_web_voice，因此不会触发 SIP/Asterisk 拨号。
    """
    return str(room_name).startswith(WEB_TEST_PREFIX)


def channel_mode_for_room(room_name: str) -> str:
    """真机渠道标签记为电话 l3_sip_phone，否则为网页语音 l2_web_voice。"""
    return "l3_sip_phone" if is_real_device_room(room_name) else "l2_web_voice"


def prefer_phone_for_room(room_name: str) -> bool:
    """真机房间与 web-test-* 试麦房间启用 phone-balanced VAD profile。

    浏览器试麦要复刻真机打断手感，所以 web-test-* 与真机一样走
    phone-balanced 档位；但它不是真机房间，渠道标签与 SIP 行为不变。
    其余 web 演练房间保持 False 不变。
    """
    return is_real_device_room(room_name) or is_web_test_room(room_name)


def uses_phone_voice_controller(room_name: str) -> bool:
    """真机房间与 web-test-* 试麦房间共用同一套 VoiceController 防呆链路（绝不碰 SIP/写库）。"""
    return is_real_device_room(room_name) or is_web_test_room(room_name)


def should_wait_for_hello(route: str, v2_opening: bool, room_name: str = "") -> bool:
    """pipeline-minimax 或 web-test-* + v2 开场时启用接通后等对方先开口（与真机同源）。"""
    return bool(v2_opening) and (route == "pipeline-minimax" or is_web_test_room(room_name))


def should_play_v2_opening(route: str, room_name: str, v2_opening: str | None) -> bool:
    """True when v2_opening is non-empty AND (route == 'pipeline-minimax' OR web-test-*)."""
    if not v2_opening or not str(v2_opening).strip():
        return False
    return route == "pipeline-minimax" or is_web_test_room(room_name)


class NoopVoiceJournal:
    """In-memory no-op journal for web-test-* rooms so VoiceController runs 1:1 with real phone
    (2s start guard, <=2-char backchannel filter, 0ms assistant/hostile hangup, silence watchdog,
    farewell auto-close) without touching PostgreSQL or SIP."""

    def emit(self, action: str, payload: dict | None = None) -> None:
        return None

    async def request(self, action: str, payload: dict | None = None) -> dict:
        if action == "heartbeat":
            return {"closed": False, "ending": False, "phone_remaining_seconds": None}
        return {}

    async def flush(self) -> None:
        return None

    async def close(self) -> None:
        return None
