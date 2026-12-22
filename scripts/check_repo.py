#!/usr/bin/env python3
"""仓库文件地图：生成、过期检查、测试卫生检查。

    python scripts/check_repo.py map            生成 docs/current/REPO_MAP.md
    python scripts/check_repo.py map --check    只比对，地图过期则退出码 1
    python scripts/check_repo.py test-hygiene   测试里出现读源码做断言的写法则退出码 1
"""
from __future__ import annotations

import argparse
import ast
import difflib
import posixpath
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = "docs/current/REPO_MAP.md"
NO_SUMMARY = "（无说明）"

# AGENTS.md 第 6 节是权威；这里只是给地图的分组标题
MODULE_TITLES = {
    "services/conversation": "通话循环与通话档案",
    "services/ledger": "记账脑",
    "services/task": "询价任务",
    "services/delivery": "核验与交付",
    "services/agent": "LiveKit 实时语音 Agent",
    "services/phone-console": "拨号控制台",
}
SOURCE_SUFFIXES = (".py", ".ts", ".tsx", ".mjs", ".sh", ".command")
LISTED_PREFIXES = ("services/", "web/", "scripts/")
GAP_HEADING = "## 3. 没有任何测试引用的源码文件"

TEST_MJS_RE = re.compile(r"^\s*(?:test|it)\(", re.M)
MJS_IMPORT_RE = re.compile(r"""(?:from|import)\s*\(?\s*["']([^"']+)["']""")
COMMENT_RE = re.compile(r"^(?://|#|/\*+|\*)\s*(.*?)\s*(?:\*/)?$")
ROUTE_HANDLER_RE = re.compile(r"export\s+(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b")
WEB_APP_KIND = {"route.ts": "路由", "page.tsx": "页面", "layout.tsx": "布局"}


def module_summary(rel: str, text: str) -> str:
    """文件的第一句说明：Python 取模块 docstring 首行；网页路由和页面取地址加导出的方法；
    其他文件取第一条注释。都没有就写「（无说明）」，不替它编。"""
    if rel.endswith(".py"):
        doc = ast.get_docstring(ast.parse(text)) or ""
        first = next((line.strip() for line in doc.splitlines() if line.strip()), "")
        return first or NO_SUMMARY
    if rel.startswith("web/app/"):
        return _web_app_summary(rel, text)
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#!"):
            continue
        match = COMMENT_RE.match(stripped)
        if not match:
            return NO_SUMMARY  # 碰到代码了，前面没有说明
        if match.group(1):
            return match.group(1)
    return NO_SUMMARY


def _web_app_summary(rel: str, text: str) -> str:
    parts = rel[len("web/app/"):].split("/")
    url = "/" + "/".join(parts[:-1])
    kind = WEB_APP_KIND.get(parts[-1], parts[-1])
    if parts[-1] != "route.ts":
        return f"{kind} {url}"
    handlers = ROUTE_HANDLER_RE.findall(text)
    return f"{kind} {url}：" + "、".join(handlers) if handlers else f"{kind} {url}"


def count_tests_py(text: str) -> int:
    """静态数 test_ 开头的函数（类里的方法和模块级函数都算）。"""
    tree = ast.parse(text)
    return sum(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        for node in ast.walk(tree)
    )


def count_tests_mjs(text: str) -> int:
    """静态数 node:test 的 test(...) / it(...) 调用。"""
    return len(TEST_MJS_RE.findall(text))


def _service_indexes(tracked: set[str]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """三个「名字 → 文件」索引，认不出唯一的一个就给空串：
    dotted：点分模块名（仓库里所有 .py）；
    flat：把 services/<包> 或 scripts/ 插进 sys.path 后平铺导入用的文件名，只在这两个目录里找；
    by_name：字面量里只写了文件名时用的，全仓唯一才认。"""
    dotted: dict[str, str] = {}
    names: dict[str, list[str]] = {}
    for rel in sorted(tracked):
        if not rel.endswith(".py"):
            continue
        dotted[rel[:-3].replace("/", ".")] = rel
        if rel.endswith("/__init__.py"):
            dotted[rel[: -len("/__init__.py")].replace("/", ".")] = rel
            continue
        names.setdefault(rel.rsplit("/", 1)[-1][:-3], []).append(rel)

    def unique(candidates: list[str]) -> str:
        return candidates[0] if len(candidates) == 1 else ""

    flat = {name: unique([f for f in files if f.startswith(("services/", "scripts/"))]) for name, files in names.items()}
    return dotted, flat, {name: unique(files) for name, files in names.items()}


def source_refs(test_rel: str, text: str, tracked: set[str]) -> set[str]:
    """一个测试文件静态引用到的源码文件（仓库相对路径）：import / from … import，
    以及按路径加载时写出来的目标文件路径。"""
    if test_rel.endswith(".py"):
        return _py_refs(text, tracked)
    refs: set[str] = set()
    for spec in MJS_IMPORT_RE.findall(text):
        ref = _resolve_web_import(spec, test_rel, tracked)
        if ref:
            refs.add(ref)
    return refs


def _py_refs(text: str, tracked: set[str], rel: str | None = None) -> set[str]:
    """一段 Python 源码引用到的仓库内 .py 文件。给了 rel（文件自己的路径）才能解析相对导入。"""
    dotted, flat, by_name = _service_indexes(tracked)
    refs: set[str] = set()
    tree = ast.parse(text)

    def add(name: str) -> None:
        target = dotted.get(name) or flat.get(name)
        if target:
            refs.add(target)

    # 按路径加载的测试没有 import。只认两种线索：由 __file__ 算出来的名字（ROOT、AGENT_DIR…）
    # 拼上字面量，以及 spec_from_file_location(...) 参数里的字面量。夹具里碰巧同名的字符串不算。
    literals: set[str] = set()
    rooted: set[str] = set()
    for _ in range(2):  # ROOT 先定义后使用，扫两遍
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(n, ast.Name) and (n.id == "__file__" or n.id in rooted) for n in ast.walk(node.value)
            ):
                literals |= _strings(node.value)
                rooted |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "spec_from_file_location":
            literals |= _strings(node)
    for literal in literals:
        if literal in tracked:
            refs.add(literal)
        elif literal.endswith(".py") and by_name.get(literal[:-3]):
            refs.add(by_name[literal[:-3]])

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if rel is None:
                    continue
                package = rel.split("/")[:-1]
                package = package[: len(package) - (node.level - 1)]
                base = package + (node.module.split(".") if node.module else [])
            elif node.module:
                base = node.module.split(".")
            else:
                continue
            add(".".join(base))
            for alias in node.names:
                add(".".join([*base, alias.name]))
    return refs


def _resolve_web_import(spec: str, test_rel: str, tracked: set[str]) -> str | None:
    if spec.startswith("@/"):
        base = "web/" + spec[2:]
    elif spec.startswith("."):
        base = posixpath.normpath(posixpath.join(posixpath.dirname(test_rel), spec))
    else:
        return None
    for candidate in (base, base + ".ts", base + ".tsx", base + ".mjs", base + "/index.ts"):
        if candidate in tracked:
            return candidate
    return None


def is_test_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") and rel.endswith(".py") or name.endswith(".test.mjs")


def is_gap_source(rel: str) -> bool:
    """「没有任何测试引用」清单只看业务源码：services/、web/lib/、接口路由。"""
    if rel.endswith(("__init__.py", ".d.ts")):
        return False
    return (
        rel.startswith("services/") and rel.endswith(".py")
        or rel.startswith("web/lib/") and rel.endswith((".ts", ".tsx"))
        or rel.startswith("web/app/api/") and rel.endswith("/route.ts")
    )


def _group(rel: str) -> str:
    parts = rel.split("/")
    if parts[0] == "services" and len(parts) > 2:
        key = "/".join(parts[:2])
        return f"{key}（{MODULE_TITLES[key]}）" if key in MODULE_TITLES else key
    if rel.startswith("web/app/"):
        return "web/app（页面与布局）" if parts[2] != "api" else "/".join(parts[:4])
    if parts[0] == "web" and len(parts) > 2 and parts[1] in ("lib", "scripts"):
        return "/".join(parts[:2]) if len(parts) == 3 else "/".join(parts[:3])
    if parts[0] == "scripts":
        return "scripts" if len(parts) == 2 else "/".join(parts[:2])
    return parts[0]


def _listed(rel: str) -> bool:
    if not (rel.startswith(LISTED_PREFIXES) and rel.endswith(SOURCE_SUFFIXES)) or rel.endswith(".d.ts"):
        return False
    if is_test_file(rel) or rel.startswith("web/tests/") or rel.startswith("scripts/llm-eval/results"):
        return False
    return True


def _shown_refs(refs: list[str]) -> list[str]:
    """列出来给人看的引用：去掉测试辅助文件；包的 __init__.py 只是转发时列它转出来的实现文件。"""
    kept = [ref for ref in refs if not ref.startswith(("tests/", "web/tests/"))]
    return [ref for ref in kept if not ref.endswith("__init__.py")] or kept


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _table(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + [
        "| " + " | ".join(row) + " |" for row in rows
    ]


def render_map(files: list[str], read) -> str:
    tracked = set(files)
    listed = sorted(f for f in files if _listed(f))
    summaries = {rel: module_summary(rel, read(rel)) for rel in listed}
    # 没写说明的 __init__.py 只是包标记，不列
    listed = [rel for rel in listed if not (rel.endswith("__init__.py") and summaries[rel] == NO_SUMMARY)]

    tests = sorted(f for f in files if is_test_file(f))
    counts = {rel: count_tests_py(read(rel)) if rel.endswith(".py") else count_tests_mjs(read(rel)) for rel in tests}

    def expanded(test_rel: str) -> set[str]:
        refs = source_refs(test_rel, read(test_rel), tracked)
        # 测试从包的出口或共享辅助模块进来，被测的是它们转发 / 导入的实现文件
        for ref in list(refs):
            is_facade = ref.endswith("/__init__.py")
            is_helper = ref.endswith(".py") and ref.startswith("tests/") and not is_test_file(ref)
            if is_facade or is_helper:
                refs |= _py_refs(read(ref), tracked, ref)
        return refs

    refs = {rel: sorted(expanded(rel)) for rel in tests}

    by_source: dict[str, list[tuple[str, int]]] = {}
    for test_rel, sources in refs.items():
        for source in sources:
            by_source.setdefault(source, []).append((test_rel, counts[test_rel]))
    covered = [s for s in sorted(by_source) if is_gap_source(s)]
    gaps = sorted(s for s in listed if is_gap_source(s) and s not in by_source)

    out = [
        "# 仓库文件地图",
        "",
        "> 由 `python scripts/check_repo.py map` 生成，不要手改。增删文件、改了模块说明或测试的 import 后重新生成；"
        "`python scripts/check_repo.py map --check` 不过就是过期了。",
        ">",
        "> 统计口径：「用例数」是静态数出来的 `test_` 函数 / `test(...)` 调用个数，也就是定义了多少条；"
        "整个类在 `setUpClass` 里被跳过时，它里面的用例不计入 unittest 的 `Ran`（只计入 skipped），所以两者会差几条。"
        "「引用它的测试」是静态分析 import 得出的，只说明测试代码引用了这个文件，**不等于执行覆盖**；"
        "从包的出口导入的算在它转发出来的实现文件上；按路径加载的，靠由 `__file__` 拼出来的路径"
        "或 `spec_from_file_location` 的参数认。",
        ">",
        "> 每个模块管什么以 AGENTS.md 第 6 节为准；文件级职责与提示词归属见 `docs/ARCHITECTURE_INDEX.md`。"
        "没写模块说明的 `__init__.py` 不列。",
        "",
        "## 1. 源码文件与说明",
        "",
    ]
    groups: dict[str, list[str]] = {}
    for rel in listed:
        groups.setdefault(_group(rel), []).append(rel)
    for group, members in sorted(groups.items()):
        out += [f"### {group}（{len(members)} 个）", ""]
        out += _table(("文件", "说明"), [(f"`{rel}`", _cell(summaries[rel])) for rel in members])
        out.append("")

    out += ["## 2. 源码文件 → 引用它的测试", ""]
    out += _table(
        ("源码文件", "引用它的测试（用例数）"),
        [
            (f"`{source}`", "、".join(f"`{test}`（{count}）" for test, count in sorted(by_source[source])))
            for source in covered
        ],
    )
    out += ["", GAP_HEADING, "",
            f"共 {len(gaps)} 个（只列 services/、web/lib/、web/app/api/ 下的源码；`__init__.py` 和脚本不在此列）。", ""]
    out += [f"- `{gap}`" for gap in gaps] or ["- （无）"]
    out += ["", f"## 4. 测试文件清单（{len(tests)} 个文件，共 {sum(counts.values())} 条用例）", ""]
    out += _table(
        ("测试文件", "用例数", "引用的源码"),
        [
            (f"`{rel}`", str(counts[rel]), "、".join(f"`{s}`" for s in _shown_refs(refs[rel])) or "（未认出）")
            for rel in tests
        ],
    )
    out.append("")
    return "\n".join(out)


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True).stdout
    return sorted(p for p in out.decode("utf-8").split("\0") if p)


def _print_diff(old: str, new: str, limit: int = 40) -> None:
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), "committed", "regenerated", n=0, lineterm=""))
    for line in lines[:limit]:
        print("   " + line)
    if len(lines) > limit:
        print(f"   … 还有 {len(lines) - limit} 行差异")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("map", "test-hygiene"))
    parser.add_argument("--check", action="store_true", help="只比对，不写文件")
    parser.add_argument("--root", default=str(ROOT), help="仓库根目录（默认是本脚本所在的仓库）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        files = tracked_files(root)
    except subprocess.CalledProcessError as exc:
        print(f"[FAIL] 拿不到 git 跟踪的文件列表：{exc.stderr.decode(errors='replace').strip()}", file=sys.stderr)
        return 2

    def read(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    try:
        if args.command == "map":
            return _map(root, files, read, check=args.check)
        return test_hygiene(files, read)
    except SyntaxError as exc:
        print(f"[FAIL] {exc.filename} 第 {exc.lineno} 行语法错误，检查没法做", file=sys.stderr)
        return 2


def _map(root: Path, files: list[str], read, *, check: bool) -> int:
    new = render_map(files, read)
    target = root / MAP_PATH
    old = target.read_text(encoding="utf-8") if target.exists() else ""
    if old == new:
        print(f"[OK] {MAP_PATH} 是最新的")
        return 0
    if not check:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new, encoding="utf-8")
        print(f"[WROTE] {MAP_PATH}")
        return 0
    _print_diff(old, new)
    print(f"[STALE] {MAP_PATH} 过期：跑 python scripts/check_repo.py map 重新生成后再提交")
    return 1


def _py_literal(node: ast.AST) -> bool:
    return any(
        isinstance(child, ast.Constant) and isinstance(child.value, str) and child.value.endswith(".py")
        for child in ast.walk(node)
    )


def _strings(node: ast.AST) -> set[str]:
    return {child.value for child in ast.walk(node) if isinstance(child, ast.Constant) and isinstance(child.value, str)}


def source_sniffing(text: str) -> list[tuple[int, str]]:
    """测试代码里「读源码文本做断言」的写法，返回 (行号, 原因)。"""
    tree = ast.parse(text)
    # 变量名 → 各次赋值的 (行号, 绑的是不是 .py)。同一个名字可能先后绑不同文件，按行序取最近一次。
    bindings: dict[str, list[tuple[int, bool]]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                bindings.setdefault(target.id, []).append((node.lineno, _py_literal(node.value)))

    def reads_source(expr: ast.AST, at: int) -> bool:
        if _py_literal(expr):
            return True
        if isinstance(expr, ast.Name):
            history = [is_py for line, is_py in bindings.get(expr.id, []) if line < at]
            return bool(history) and history[-1]
        return False

    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func, args = node.func, node.args
        reason = None
        if isinstance(func, ast.Name):
            if func.id == "exec":
                reason = "exec"
            elif func.id == "open" and args and reads_source(args[0], node.lineno):
                reason = "读 .py 源码文本"
        elif isinstance(func, ast.Attribute):
            owner = func.value
            if isinstance(owner, ast.Name) and owner.id == "inspect" and func.attr == "getsource":
                reason = "inspect.getsource"
            elif isinstance(owner, ast.Name) and owner.id == "ast" and func.attr == "parse":
                reason = "ast.parse"
            elif func.attr in ("read_text", "read") and reads_source(owner, node.lineno):
                reason = "读 .py 源码文本"
        if reason:
            found.append((node.lineno, reason))
    return sorted(found)


MJS_SOURCE_READ_RE = re.compile(r"""readFileSync\([^;\n]*?["'][^"'\n]*\.tsx?["']""")


def source_sniffing_mjs(text: str) -> list[tuple[int, str]]:
    """网页测试里把 .ts/.tsx 源码读成文本的写法（单行内的 readFileSync），返回 (行号, 原因)。"""
    return sorted((text.count("\n", 0, match.start()) + 1, "读 .ts/.tsx 源码文本") for match in MJS_SOURCE_READ_RE.finditer(text))


# 读源码做断言的旧测试（AGENTS.md 第 5 节禁止新增）。只豁免这些，不再往里加。
SNIFF_ALLOWLIST = (
    "tests/inquiry/test_discovery.py",
    "tests/inquiry/test_m9a.py",
    "tests/inquiry/test_m9d.py",
    "tests/inquiry/test_m9g_naturalness.py",
    "tests/inquiry/test_m10_llm_driven.py",
    "web/tests/m9c-phone-page.test.mjs",
)


def test_hygiene(files: list[str], read) -> int:
    offenders = 0
    for rel in sorted(f for f in files if is_test_file(f) and f not in SNIFF_ALLOWLIST):
        findings = source_sniffing(read(rel)) if rel.endswith(".py") else source_sniffing_mjs(read(rel))
        for lineno, reason in findings:
            print(f"[SNIFF] {rel}:{lineno} {reason}")
            offenders += 1
    if offenders:
        print(f"[FAIL] {offenders} 处读源码做断言。AGENTS.md 第 5 节：测试一律通过接口验证行为，不新增切源码式的测试。")
        return 1
    print(f"[OK] 测试里没有读源码做断言的写法（豁免 {len(SNIFF_ALLOWLIST)} 个旧文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
