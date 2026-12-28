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


def should_wait_for_hello(route: str, v2_opening: bool) -> bool:
    """pipeline-minimax + v2 开场时启用接通后等对方先开口。

    FR-010 只改正「sim-ai-* 被排除」这一处：原条件为
    ``v2_opening and route == 'pipeline-minimax' and not startswith('sim-ai-')``，
    因此 sim-ai-* 之外的房间（含 web 演练）本来就启用。这里去掉 sim-ai 排除，
    只保留 route / v2_opening 两项，既让真机生效，又不改变其它房间的既有行为。
    """
    return bool(v2_opening) and route == "pipeline-minimax"


def should_play_v2_opening(route: str, room_name: str, v2_opening: str | None) -> bool:
    """True when v2_opening is non-empty AND (route == 'pipeline-minimax' OR web-test-*)."""
    if not v2_opening or not str(v2_opening).strip():
        return False
    return route == "pipeline-minimax" or is_web_test_room(room_name)
