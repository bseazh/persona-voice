"""0-token deterministic bridge tests for the `opening-preview` command (W1 Day 1).

Run: .venv-agent/bin/python -m unittest web/lib/inquiry-v2/python_bridge/tests/test_opening_preview_bridge.py -v
Pins: the bridge exposes `opening-preview`, renders opening templates through the
唯一渲染入口 prompt_builder.render_opening_text, reports placeholder_leaks, and
never leaks `{`/`}`（或残缺悬空句如「请问是吗」）into text destined for TTS.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

DRIVER_PATH = Path(__file__).resolve().parents[1] / "driver.py"


def _load_driver():
    spec = importlib.util.spec_from_file_location("inquiry_v2_driver", DRIVER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


driver = _load_driver()


class TestOpeningPreview(unittest.TestCase):
    def test_empty_variables_smooth_without_placeholder_leaks(self) -> None:
        self.assertIn("opening-preview", driver.COMMANDS)
        out = driver._cmd_opening_preview(
            {
                "opening_template": "你好，请问是{{supplier_short}}吗？找{{contact_name}}。",
                "variables": {"supplier_short": "", "contact_name": ""},
            }
        )
        self.assertTrue(out.get("ok"), out)
        rendered = out["rendered_text"]
        self.assertIsInstance(rendered, str)
        self.assertTrue(rendered.strip(), out)
        self.assertEqual(out["placeholder_leaks"], 0, out)
        self.assertNotIn("{", rendered)
        self.assertNotIn("}", rendered)
        self.assertNotIn("请问是吗", rendered)

    def test_non_empty_variables_render_verbatim(self) -> None:
        out = driver._cmd_opening_preview(
            {
                "opening_template": "你好，请问是{supplier_short}吗？找{contact_name}。",
                "variables": {"supplier_short": "智租", "contact_name": "王经理"},
            }
        )
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(out["rendered_text"], "你好，请问是智租吗？找王经理。")
        self.assertEqual(out["placeholder_leaks"], 0, out)

    def test_empty_template_falls_back_with_objective_and_identity(self) -> None:
        out = driver._cmd_opening_preview(
            {
                "opening_template": "",
                "fallback_objective": "租赁两台4090工作站",
                "fallback_identity": "深圳觅拓",
            }
        )
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(out["placeholder_leaks"], 0, out)
        self.assertIn("深圳觅拓", out["rendered_text"])
        self.assertIn("4090", out["rendered_text"])


if __name__ == "__main__":
    unittest.main()
