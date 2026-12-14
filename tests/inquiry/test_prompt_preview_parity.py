"""buyer-talk 4.10（B8）：配置台预览与电话给主脑的固定部分逐字一致。

预览链路：网页 → driver `prompt-preview` 命令 → build_chat_brain_prompt。
电话链路：build_static_system_prompt(core, decoupled=True) → 同一个函数。
两个入口对同一份档案必须逐字相同，且 D1 预算口径 ≤1200。
全部走接口与替身，零模型调用。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

# driver 是 web 桥模块（不在包里），用路径导入；不改 sys.path 顺序，
# 避免全量 discover 时 `tests` 包出现双重身份（0fe 前车之鉴）。
import importlib.util as _ilu

_DRIVER_PATH = Path(__file__).resolve().parents[2] / "web" / "lib" / "inquiry-v2" / "python_bridge" / "driver.py"
_spec = _ilu.spec_from_file_location("pv_prompt_preview_driver", _DRIVER_PATH)
_mod = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
_cmd_prompt_preview = _mod._cmd_prompt_preview

from services.conversation.context import build_static_system_prompt  # noqa: E402
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore  # noqa: E402
from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402


def _dual_task():
    return compile_call_tasks(load_profile("workstation_rental_dual"))[0]


class PromptPreviewParityTests(unittest.TestCase):
    def test_preview_static_prompt_matches_phone_static_system(self) -> None:
        task = _dual_task()
        out = _cmd_prompt_preview({"task": task.model_dump()})
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
        phone_static = build_static_system_prompt(core, decoupled=True)
        self.assertEqual(out["static_prompt"], phone_static, "预览与电话的整通不变块必须逐字相同")

    def test_budget_chars_within_1200(self) -> None:
        out = _cmd_prompt_preview({"task": _dual_task().model_dump()})
        self.assertLessEqual(out["budget_chars"], out["static_budget"])

    def test_guidelines_count_matches_profile(self) -> None:
        out = _cmd_prompt_preview({"task": _dual_task().model_dump()})
        self.assertEqual(len(out["guidelines"]), 19)
        self.assertTrue(all(g["when"] and g["do"] for g in out["guidelines"]))


if __name__ == "__main__":
    unittest.main()
