"""web-test-* 试麦房间的 open() 配置解析（W1 Day 3 Task 2，纯函数测试）。

锁定 services/agent/agent.py::_configuration_for_web_test_room 的行为边界：
- 仅 web-test-* 房间生效（判断唯一来源是 room_kind.is_web_test_room，
  这里只从 room_kind 借常量与函数，不另写前缀规则）；
- metadata 是合法 JSON 对象 → 原样返回（call_task_spec 透传给 entrypoint 的
  configuration，供后续挂 LiveKitGoalAdapter）；
- metadata 缺失 / 解析失败 / 不是 dict / 超过 20KB 硬上限 → {}（宁可空配，不可坏配）。

只测纯函数：不起 LiveKit、不跑 entrypoint、零网络。
Run: .venv-agent/bin/python -m unittest tests/test_web_test_room_configuration.py -v
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "services" / "agent"))

# 导入 agent 会执行模块级 load_dotenv(ROOT/.env)，把仓库 .env 的 API Key 注入
# os.environ。本模块必须立刻还原环境，否则同场 discovers 里「缺 Key 应报错」的
# 用例（bocha/lark/dashscope 等）会被污染失败——纯函数测试绝不留下环境副作用。
_ENV_SNAPSHOT = dict(os.environ)
from agent import _configuration_for_web_test_room  # noqa: E402
from room_kind import WEB_TEST_PREFIX  # noqa: E402


def _restore_env_after_agent_import() -> None:
    """把 agent 导入期间 load_dotenv 注入/改动过的环境变量还原到导入前状态。"""
    for key, value in list(os.environ.items()):
        if key not in _ENV_SNAPSHOT:
            del os.environ[key]
        elif os.environ[key] != _ENV_SNAPSHOT[key]:
            os.environ[key] = _ENV_SNAPSHOT[key]


_restore_env_after_agent_import()
del _ENV_SNAPSHOT


def _web_test_room() -> str:
    """样例房间名：前缀唯一来源是 room_kind.WEB_TEST_PREFIX。"""
    return WEB_TEST_PREFIX + "3f1c2a90-0000-4000-8000-000000000001"


class WebTestRoomConfigurationTests(unittest.TestCase):
    """五条裁定边界：非试麦房 / 合法透传 / 坏 JSON / 超 20KB / 缺 metadata。"""

    def test_non_web_test_room_returns_empty_even_with_valid_metadata(self) -> None:
        """非 web-test-* 房间一律 {}，房间行为与今天完全一致。"""
        payload = json.dumps({"call_task_spec": {"call_task_id": "call_x"}})
        for room in ("consult-abc123", "sim-ai-20260101", "web-testing-1", "random-room"):
            with self.subTest(room=room):
                self.assertEqual(_configuration_for_web_test_room(room, payload), {})

    def test_web_test_room_with_valid_metadata_passes_call_task_spec_through(self) -> None:
        """合法 JSON 对象 → 原样返回，call_task_spec 进 configuration。"""
        spec = {"call_task_id": "call_agt1", "objective": "询价", "prompt_config": None}
        metadata = json.dumps({"call_task_spec": spec})
        out = _configuration_for_web_test_room(_web_test_room(), metadata)
        self.assertEqual(out, {"call_task_spec": spec})

    def test_web_test_room_malformed_json_returns_empty(self) -> None:
        """metadata 不是合法 JSON → {}（绝不抛异常打断 worker 接房）。"""
        for bad in ("{not-json", "", "   ", "null"):
            with self.subTest(bad=bad):
                self.assertEqual(_configuration_for_web_test_room(_web_test_room(), bad), {})

    def test_web_test_room_non_dict_json_returns_empty(self) -> None:
        """合法 JSON 但顶层不是对象（list/str/数字）→ {}。"""
        for non_dict in ('["a", "b"]', '"plain string"', "42"):
            with self.subTest(non_dict=non_dict):
                self.assertEqual(_configuration_for_web_test_room(_web_test_room(), non_dict), {})

    def test_web_test_room_oversized_metadata_returns_empty(self) -> None:
        """超过 20*1024 字符的 metadata 硬拒 → {}（与路由侧 20KB 护栏对齐）。"""
        huge_spec = {"call_task_spec": {"objective": "x" * (21 * 1024)}}
        self.assertGreater(len(json.dumps(huge_spec)), 20 * 1024)
        self.assertEqual(
            _configuration_for_web_test_room(_web_test_room(), json.dumps(huge_spec)), {}
        )

    def test_web_test_room_missing_metadata_returns_empty(self) -> None:
        """metadata 缺失（None）或空白 → {}。"""
        self.assertEqual(_configuration_for_web_test_room(_web_test_room(), None), {})
        self.assertEqual(_configuration_for_web_test_room(_web_test_room(), ""), {})

    def test_metadata_without_call_task_spec_still_passes_other_keys(self) -> None:
        """合法对象但没带 call_task_spec → 整体照常透传（不删别的键）。"""
        metadata = json.dumps({"note": "manual join"})
        self.assertEqual(
            _configuration_for_web_test_room(_web_test_room(), metadata),
            {"note": "manual join"},
        )


if __name__ == "__main__":
    unittest.main()
