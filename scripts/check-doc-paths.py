#!/usr/bin/env python
"""检查文档里写的仓库路径是否还存在（B7）。

只读文件、只查路径存在性，不是切源码式的测试：它验证「文档提到的路径都在」，
不看代码内容。用法（仓库根目录）：

    .venv-agent/bin/python scripts/check-doc-paths.py

输出每个缺失路径及引用它的文件；有缺失时退出码 1。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 只当候选路径看的前缀（仓库内相对路径）
PATH_PREFIXES = (
    "services/", "web/", "scripts/", "tests/", "docs/", "ops/", "data/",
    ".github/", ".venv-agent/", ".env", "AGENTS.md", "README.md",
)

# 反引号里的路径候选；以及 markdown 链接/图片的相对目标
BACKTICK_RE = re.compile(r"`([^`\n]+)`")
LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")

SKIP_URL_PREFIXES = ("http://", "https://", "mailto:", "@")

# 本机才有、检出里没有的路径：运行时目录，以及不进 git 的环境文件
# （.env.example 进 git，不在此列，失效了照样要报）
LOCAL_ONLY_PREFIXES = ("data/", ".venv", "vendor/")
LOCAL_ONLY_ENV_FILES = (".env", ".env.local")


def doc_files() -> list[Path]:
    """只查现行指引文档：AGENTS、README、docs/README、docs/current。

    docs/archive（历史记录）、docs/refactor 与 docs/architecture（已完成重构与
    12-09 研究快照，引用当时的旧结构）、docs/reference（历史性能报告）、
    docs/intent（引用本任务未来才建的歌文件）都是记录，不查。
    """
    files = [ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "docs" / "README.md"]
    files.extend(sorted((ROOT / "docs" / "current").rglob("*.md")))
    # 更新日志是历史记录，引用当时的脚本属正常，不查
    return [f for f in files if f.exists() and f.name != "更新日志.md"]


def extract_candidates(text: str) -> set[str]:
    found: set[str] = set()
    # 含删除/下线表述的行是「已确定删除清单」，路径是故意指给已删物的，跳过
    live_lines = "\n".join(
        line for line in text.split("\n")
        if not any(m in line for m in ("已删除", "已下线", "确定删除", "已随重构下线", "不入库"))
    )
    for match in BACKTICK_RE.finditer(live_lines):
        token = match.group(1).strip()
        if token.startswith(PATH_PREFIXES):
            token = token.split(" ")[0].rstrip(":,；。、）")
            token = re.sub(r":\d+(-\d+)?$", "", token)   # 去行号 file.py:12-34
            token = re.sub(r"::.*$", "", token)           # 去 ::test_name
            if "*" in token or "{" in token or "<" in token:
                continue  # 通配符/模板不查
            found.add(token)
    for match in LINK_RE.finditer(text):
        target = match.group(1).strip()
        if target.startswith(SKIP_URL_PREFIXES) or "*" in target:
            continue
        found.add(target)
    return found


def is_local_only(candidate: str) -> bool:
    """这个路径是不是本机才有、检出里可以没有的。"""
    name = candidate.rsplit("/", 1)[-1]
    return candidate.startswith(LOCAL_ONLY_PREFIXES) or name in LOCAL_ONLY_ENV_FILES


def main() -> int:
    missing: dict[str, list[str]] = {}
    checked = 0
    for doc in doc_files():
        rel_doc = doc.relative_to(ROOT)
        text = doc.read_text(encoding="utf-8")
        for candidate in sorted(extract_candidates(text)):
            checked += 1
            # 相对链接相对所在文档解析；带前缀的按仓库根解析
            if candidate.startswith(("./", "../")):
                target = (rel_doc.parent / candidate).resolve()
                ok = target.exists()
            elif candidate.startswith(PATH_PREFIXES):
                if is_local_only(candidate):
                    continue  # 运行时/本机才有的，不要求在检出里存在
                ok = (ROOT / candidate).exists()
            else:
                continue
            if not ok:
                missing.setdefault(candidate, []).append(str(rel_doc))

    print(f"checked {checked} paths in {len(list(doc_files()))} docs")
    if not missing:
        print("[OK] all documented paths exist")
        return 0
    for path, refs in sorted(missing.items()):
        print(f"[MISS] {path}")
        for ref in sorted(set(refs))[:3]:
            print(f"       ← {ref}")
    print(f"total missing: {len(missing)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
