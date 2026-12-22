"""仓库卫生脚本的接口测试：文档路径检查、文件地图生成与过期检查、测试卫生检查。

全部用临时目录里搭的小仓库验证行为，不读本仓库源码文本做断言。
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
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

from scripts import check_repo  # noqa: E402


ROUTE_TS = """
import { NextRequest } from "next/server";

export async function GET(req: NextRequest) { return json({ ok: true }); }
export async function POST(req: NextRequest) { return json({}); }
"""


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


class CheckRepoMapTests(unittest.TestCase):
    """scripts/check_repo.py：文件地图怎么读出每个文件的说明和测试数。"""

    def test_python_summary_is_first_docstring_line(self) -> None:
        text = '"""统一回合函数。\n\n第二行不进地图。"""\ndef run(): ...\n'
        self.assertEqual(check_repo.module_summary("services/conversation/turn.py", text), "统一回合函数。")

    def test_file_without_docstring_says_so(self) -> None:
        # 没写说明就照实写「无说明」，不替它编。
        self.assertEqual(check_repo.module_summary("services/x/y.py", "def f(): ...\n"), check_repo.NO_SUMMARY)
        self.assertEqual(
            check_repo.module_summary("web/lib/x.ts", 'import a from "b";\nexport const x = 1;\n'),
            check_repo.NO_SUMMARY,
        )

    def test_comment_line_is_summary_for_non_python_files(self) -> None:
        sh = "#!/usr/bin/env bash\n# 拨号控制台一键启动\nset -euo pipefail\n"
        self.assertEqual(check_repo.module_summary("scripts/open-phone-console.sh", sh), "拨号控制台一键启动")

    def test_route_summary_is_url_and_handlers(self) -> None:
        # 路由文件基本不写说明；地址和导出的方法就是它的说明。
        self.assertEqual(
            check_repo.module_summary("web/app/api/inquiry-v2/tasks/route.ts", ROUTE_TS),
            "路由 /api/inquiry-v2/tasks：GET、POST",
        )

    def test_page_summary_is_url(self) -> None:
        self.assertEqual(
            check_repo.module_summary("web/app/consult-v2/phone/page.tsx", '"use client";\n'),
            "页面 /consult-v2/phone",
        )

    def test_count_tests_py_counts_only_test_functions(self) -> None:
        text = (
            "class A(TestCase):\n"
            "    def helper(self): ...\n"
            "    def test_one(self): ...\n"
            "    async def test_two(self): ...\n"
            "def test_module_level(): ...\n"
            "def testing_not_a_test(): ...\n"
        )
        self.assertEqual(check_repo.count_tests_py(text), 3)

    def test_count_tests_mjs_counts_node_test_calls(self) -> None:
        text = 'test("a", () => {});\n  test("b", () => {});\nconst test = 1;\n'
        self.assertEqual(check_repo.count_tests_mjs(text), 2)


GAP_HEADING = "## 3. 没有任何测试引用的源码文件"


def _section(doc: str, heading: str) -> str:
    return doc.split(heading, 1)[1].split("\n## ", 1)[0]


def _rows(section: str) -> list[str]:
    # 只取清单条目（表格行、列表项），不看说明文字。
    return [line for line in section.splitlines() if line.startswith(("| `", "- `"))]


def _git_track(root: Path) -> None:
    # 地图只认 git 跟踪的文件，临时目录得先是个 git 仓库。
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class CheckRepoRefsTests(unittest.TestCase):
    """scripts/check_repo.py：测试文件静态引用了哪些源码文件。"""

    def test_services_import_resolves_to_the_source_file(self) -> None:
        tracked = {
            "services/conversation/__init__.py": "",
            "services/conversation/rules.py": "",
            "services/conversation/turn.py": "",
            "services/task/schemas/__init__.py": "",
            "tests/inquiry/test_rules.py": (
                "from services.conversation.rules import RULES\n"
                "from services.conversation import turn\n"
                "import services.task.schemas\n"
                "from tests.inquiry.turn_harness import switches\n"
            ),
        }
        # from 包 import 模块：包的 __init__.py 也被引用了，两个都认。
        self.assertEqual(
            check_repo.source_refs("tests/inquiry/test_rules.py", tracked["tests/inquiry/test_rules.py"], set(tracked)),
            {
                "services/conversation/__init__.py",
                "services/conversation/rules.py",
                "services/conversation/turn.py",
                "services/task/schemas/__init__.py",
            },
        )

    def test_flat_sys_path_import_resolves_by_unique_file_name(self) -> None:
        # 根目录的测试把 services/agent 插进 sys.path 后直接 import consultation_voice。
        test = "import consultation_voice\nfrom agent import entrypoint\nimport utils\n"
        unique = {
            "services/agent/consultation_voice.py": "",
            "services/agent/agent.py": "",
            "tests/test_voice.py": test,
        }
        resolved = {"services/agent/consultation_voice.py", "services/agent/agent.py"}
        self.assertEqual(check_repo.source_refs("tests/test_voice.py", test, set(unique)), resolved)
        # 同名文件不止一个时，平铺导入认不出是哪个，不猜。
        ambiguous = set(unique) | {"services/a/utils.py", "services/b/utils.py"}
        self.assertEqual(check_repo.source_refs("tests/test_voice.py", test, ambiguous), resolved)

    def test_web_test_imports_resolve_relative_and_alias_paths(self) -> None:
        tracked = {
            "web/lib/inquiry-v2/call-archive.ts": "",
            "web/lib/inquiry-v2/types.ts": "",
            "web/app/api/inquiry-v2/tasks/route.ts": "",
            "web/app/api/inquiry-v2/plan/route.ts": "",
            "web/tests/helpers/alias-loader.mjs": "",
            "web/tests/call-archive.test.mjs": (
                'import { buildCallArchive } from "../lib/inquiry-v2/call-archive.ts";\n'
                'import type { CallArchive } from "@/lib/inquiry-v2/types";\n'
                'import { GET } from "../app/api/inquiry-v2/tasks/route.ts";\n'
                'import { resolve } from "./helpers/alias-loader.mjs";\n'
                'import test from "node:test";\n'
            ),
        }
        self.assertEqual(
            check_repo.source_refs("web/tests/call-archive.test.mjs", tracked["web/tests/call-archive.test.mjs"], set(tracked)),
            {
                "web/lib/inquiry-v2/call-archive.ts",
                "web/lib/inquiry-v2/types.ts",
                "web/app/api/inquiry-v2/tasks/route.ts",
                "web/tests/helpers/alias-loader.mjs",
            },
        )

    def test_render_map_lists_unreferenced_source_in_gap_section_only(self) -> None:
        files = {
            "services/conversation/__init__.py": "",
            "services/conversation/rules.py": '"""规则。"""\n',
            "services/conversation/turn.py": '"""回合。"""\n',
            "tests/inquiry/test_rules.py": "from services.conversation import rules\n",
        }
        doc = check_repo.render_map(sorted(files), files.__getitem__)
        gap = _section(doc, GAP_HEADING)
        self.assertIn("`services/conversation/turn.py`", gap)
        self.assertNotIn("rules.py", gap)
        # 没写说明的 __init__.py 只是包标记：不进文件清单，也不进缺口清单。
        self.assertFalse([row for row in _rows(_section(doc, "## 1. 源码文件与说明")) if "__init__.py" in row])
        self.assertFalse([row for row in _rows(gap) if "__init__.py" in row])
        self.assertIn("| `services/conversation/rules.py` | 规则。 |", doc)
        self.assertIn("| `tests/inquiry/test_rules.py` | 0 |", doc)
        self.assertIn("`tests/inquiry/test_rules.py`", _section(doc, "## 2. 源码文件 → 引用它的测试"))

    def test_path_literal_of_a_tracked_source_file_counts_as_reference(self) -> None:
        # 按路径加载的测试（spec_from_file_location）没有 import，但字面量里写着源码路径。
        test = (
            "import importlib.util\n"
            "spec = importlib.util.spec_from_file_location('phone_transcript', "
            "ROOT / 'services/agent/phone_transcript.py')\n"
        )
        tracked = {"services/agent/phone_transcript.py": "", "tests/test_phone_transcript.py": test}
        self.assertEqual(
            check_repo.source_refs("tests/test_phone_transcript.py", test, set(tracked)),
            {"services/agent/phone_transcript.py"},
        )

    def test_path_literal_used_as_plain_data_is_not_a_reference(self) -> None:
        # 夹具里的路径碰巧和仓库里的真路径同名，不能算引用，否则会把真缺口藏起来。
        test = (
            "FILES = {'services/conversation/rules.py': '', 'web/app/api/inquiry-v2/tasks/route.ts': ''}\n"
            "def test_x(): return summarize('web/app/consult-v2/phone/page.tsx', '')\n"
        )
        tracked = {
            "services/conversation/rules.py": "",
            "web/app/api/inquiry-v2/tasks/route.ts": "",
            "web/app/consult-v2/phone/page.tsx": "",
            "tests/inquiry/test_x.py": test,
        }
        self.assertEqual(check_repo.source_refs("tests/inquiry/test_x.py", test, set(tracked)), set())

    def test_literal_joined_onto_a_file_rooted_name_is_a_reference(self) -> None:
        # ROOT 这类由 __file__ 算出来的名字，拼上字面量就是真在指仓库里的文件。
        test = (
            "ROOT = Path(__file__).resolve().parents[2]\n"
            "PY = ROOT / 'services' / 'agent' / 'consultation_voice.py'\n"
        )
        tracked = {"services/agent/consultation_voice.py": "", "tests/inquiry/test_x.py": test}
        self.assertEqual(
            check_repo.source_refs("tests/inquiry/test_x.py", test, set(tracked)),
            {"services/agent/consultation_voice.py"},
        )

    def test_scripts_package_import_resolves(self) -> None:
        # 评测脚本的测试写成 from scripts.xxx import，脚本目录没有 __init__.py 也要认。
        test = "from scripts.eval_turn_metrics import compute_metrics\n"
        tracked = {"scripts/eval_turn_metrics.py": "", "tests/inquiry/test_phase0_turn_metrics.py": test}
        self.assertEqual(
            check_repo.source_refs("tests/inquiry/test_phase0_turn_metrics.py", test, set(tracked)),
            {"scripts/eval_turn_metrics.py"},
        )

    def test_bare_file_name_literal_resolves_when_unique_in_repo(self) -> None:
        # python_bridge 的测试用 parents[1] / "driver.py" 按路径加载，字面量里只有文件名。
        test = 'DRIVER_PATH = Path(__file__).resolve().parents[1] / "driver.py"\n'
        test_rel = "web/lib/inquiry-v2/python_bridge/tests/test_driver.py"
        tracked = {"web/lib/inquiry-v2/python_bridge/driver.py": "", test_rel: test}
        self.assertEqual(check_repo.source_refs(test_rel, test, set(tracked)), {"web/lib/inquiry-v2/python_bridge/driver.py"})
        # 同名文件不止一个就认不出是哪个，不猜。
        ambiguous = set(tracked) | {"services/x/driver.py"}
        self.assertEqual(check_repo.source_refs(test_rel, test, ambiguous), set())

    def test_test_helper_reference_expands_to_what_the_helper_imports(self) -> None:
        # 测试经共享的辅助模块用到被测代码，算在真正被测的文件上。
        files = {
            "tests/inquiry/turn_harness.py": "from services.conversation.turn import run_turn\n",
            "services/conversation/turn.py": '"""回合。"""\n',
            "tests/inquiry/test_equiv.py": "from tests.inquiry.turn_harness import switches\n",
        }
        doc = check_repo.render_map(sorted(files), files.__getitem__)
        self.assertIn("| `services/conversation/turn.py` | `tests/inquiry/test_equiv.py`（0） |", _section(doc, "## 2. 源码文件 → 引用它的测试"))
        self.assertNotIn("turn.py", _section(doc, GAP_HEADING))

    def test_package_facade_reference_counts_for_the_implementation_file(self) -> None:
        # 测试从包的出口导入（from services.task.runtime import Checkpointer），真正被测的是
        # __init__.py 转出来的 checkpointer.py，不能把它列成「没有任何测试引用」。
        files = {
            "services/task/runtime/__init__.py": "from .checkpointer import Checkpointer\n",
            "services/task/runtime/checkpointer.py": '"""任务队列。"""\n',
            "services/task/runtime/other.py": '"""没人测。"""\n',
            "tests/inquiry/test_checkpointer.py": "from services.task.runtime import Checkpointer\n",
        }
        doc = check_repo.render_map(sorted(files), files.__getitem__)
        self.assertIn("`services/task/runtime/other.py`", _section(doc, GAP_HEADING))
        self.assertNotIn("checkpointer.py", _section(doc, GAP_HEADING))
        refs = _section(doc, "## 2. 源码文件 → 引用它的测试")
        self.assertIn("| `services/task/runtime/checkpointer.py` | `tests/inquiry/test_checkpointer.py`（0） |", refs)

    def test_map_check_fails_when_source_changes_without_regenerating(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "services/conversation/rules.py", '"""规则。"""\n')
            _git_track(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check_repo.main(["map", "--root", str(root)]), 0)
                self.assertEqual(check_repo.main(["map", "--check", "--root", str(root)]), 0)
                _write(root, "services/conversation/new.py", '"""新文件，没重新生成地图。"""\n')
                _git_track(root)
                self.assertEqual(check_repo.main(["map", "--check", "--root", str(root)]), 1)
            self.assertTrue((root / check_repo.MAP_PATH).exists())
            self.assertIn("new.py", out.getvalue())


SNIFFING_LINES = [
    "import ast",                                                               # 1
    "import inspect",                                                           # 2
    "SOURCE = ROOT / 'services' / 'agent' / 'consultation_voice.py'",           # 3
    "PROFILE = ROOT / 'services' / 'task' / 'profiles' / 'x.json'",             # 4
    "def helper(module):",                                                      # 5
    "    source = SOURCE.read_text(encoding='utf-8')",                          # 6
    "    inspect.getsource(module)",                                            # 7
    "    ast.parse(source)",                                                    # 8
    "    exec(source)",                                                         # 9
    "    with open(SOURCE) as fh:",                                             # 10
    "        pass",                                                             # 11
    "    raw = json.loads(PROFILE.read_text(encoding='utf-8'))",                # 12
]


class CheckRepoHygieneTests(unittest.TestCase):
    """scripts/check_repo.py test-hygiene：新测试不许读源码文本做断言（AGENTS.md 第 5 节）。"""

    def test_sniffing_reports_each_source_text_read_with_its_line(self) -> None:
        # 读 .json 夹具是正常写法（第 12 行），不算。
        self.assertEqual(
            check_repo.source_sniffing("\n".join(SNIFFING_LINES)),
            [
                (6, "读 .py 源码文本"),
                (7, "inspect.getsource"),
                (8, "ast.parse"),
                (9, "exec"),
                (10, "读 .py 源码文本"),
            ],
        )

    def test_name_reused_for_a_non_source_path_is_flagged_only_while_bound_to_source(self) -> None:
        # 同一个变量名先后绑过 .py 和 .json：按行序看它当时绑的是什么，不能按名字一刀切。
        text = "\n".join([
            "path = ROOT / 'services' / 'agent' / 'consultation_voice.py'",   # 1
            "source = path.read_text(encoding='utf-8')",                      # 2
            "path = ROOT / 'tests' / 'fixture.json'",                         # 3
            "raw = json.loads(path.read_text(encoding='utf-8'))",             # 4
        ])
        self.assertEqual(check_repo.source_sniffing(text), [(2, "读 .py 源码文本")])

    def test_sniffing_mjs_flags_reading_page_source_text(self) -> None:
        # 网页测试把页面的 .tsx 源码读成文本再断言，是同一种写法；读 .json 夹具不算。
        text = "\n".join([
            'import { readFileSync } from "node:fs";',                                            # 1
            'const page = readFileSync(path.join(WEB_ROOT, "app/consult-v2/phone/page.tsx"), "utf8");',  # 2
            'const fixture = JSON.parse(readFileSync(new URL("../f/x.json", import.meta.url), "utf8"));', # 3
        ])
        self.assertEqual(check_repo.source_sniffing_mjs(text), [(2, "读 .ts/.tsx 源码文本")])

    def test_hygiene_cli_fails_and_lists_offenders_except_allowlisted_legacy(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "tests/inquiry/test_new.py", "\n".join(SNIFFING_LINES))
            _write(root, "tests/inquiry/test_legacy.py", "\n".join(SNIFFING_LINES))
            _write(root, "tests/inquiry/test_clean.py", "import json\nfrom services.x import y\n")
            _write(root, "web/tests/legacy.test.mjs", 'const page = readFileSync(path.join(WEB_ROOT, "app/x/page.tsx"), "utf8");\n')
            _write(root, "web/tests/fresh.test.mjs", 'const page = readFileSync(path.join(WEB_ROOT, "app/y/page.tsx"), "utf8");\n')
            _git_track(root)
            allow = mock.patch.object(
                check_repo, "SNIFF_ALLOWLIST", ("tests/inquiry/test_legacy.py", "web/tests/legacy.test.mjs")
            )
            out = io.StringIO()
            with allow, contextlib.redirect_stdout(out):
                self.assertEqual(check_repo.main(["test-hygiene", "--root", str(root)]), 1)
            self.assertIn("tests/inquiry/test_new.py:6", out.getvalue())
            self.assertIn("web/tests/fresh.test.mjs:1", out.getvalue())
            self.assertNotIn("test_legacy.py", out.getvalue())
            self.assertNotIn("legacy.test.mjs", out.getvalue())
            self.assertNotIn("test_clean.py", out.getvalue())

            _write(root, "tests/inquiry/test_new.py", "import json\n")
            _write(root, "web/tests/fresh.test.mjs", 'import test from "node:test";\n')
            _git_track(root)
            out = io.StringIO()
            with allow, contextlib.redirect_stdout(out):
                self.assertEqual(check_repo.main(["test-hygiene", "--root", str(root)]), 0)


if __name__ == "__main__":
    unittest.main()
