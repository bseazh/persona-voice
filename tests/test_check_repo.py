"""仓库卫生脚本的接口测试：文档路径检查、文件地图生成与过期检查、测试卫生检查。

全部用临时目录里搭的小仓库验证行为，不读本仓库源码文本做断言。
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_script(name: str, rel: str):
    # 文件名带连字符的脚本当不了模块名导入，按路径加载。
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_doc_paths = _load_script("check_doc_paths", "scripts/check-doc-paths.py")


def _write(root: Path, rel: str, text: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _run_checker(root: Path) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.object(check_doc_paths, "ROOT", root), contextlib.redirect_stdout(out):
        code = check_doc_paths.main()
    return code, out.getvalue()


class CheckDocPathsTests(unittest.TestCase):
    """scripts/check-doc-paths.py：文档里写的仓库路径必须还在。"""

    def test_gitignored_env_file_is_not_required_in_checkout(self) -> None:
        # CI 的检出里没有 .env（在 .gitignore 里），本机有。检查结果不能因此不同。
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, ".env.example", "")
            _write(root, "services/x/y.py", "")
            _write(root, "docs/current/GUIDE.md", "复制 `.env.example` 为 `.env`，然后跑 `services/x/y.py`。")
            code, out = _run_checker(root)
        self.assertEqual(code, 0, out)
        self.assertIn("[OK]", out)

    def test_tracked_env_template_is_still_required(self) -> None:
        # 只放过不进 git 的 .env / .env.local；.env.example 进 git，失效了要报。
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "docs/current/GUIDE.md", "照着 `.env.example` 填。")
            code, out = _run_checker(root)
        self.assertEqual(code, 1, out)
        self.assertIn("[MISS] .env.example", out)


if __name__ == "__main__":
    unittest.main()
