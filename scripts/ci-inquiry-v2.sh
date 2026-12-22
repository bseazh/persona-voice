#!/usr/bin/env bash
set -euo pipefail

# Full regression gate for persona-voice（Phase 8，FR-019：全量回归不通过就不发布）。
# 发布流水线（.github/workflows/deploy.yml）在构建之前运行本脚本。
# Usage: bash scripts/ci-inquiry-v2.sh
#
# 所有权检查（原第 1 步，读 docs/spec/OWNERSHIP.json）已在阶段 8 删除：
# 它以旧分支 feat/inquiry-agent-v2 为基准，长期误报；目录归属由 8 个模块的
# 架构地图（AGENTS.md 第 6 节）约定。

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ $# -gt 0 ]]; then
  echo "[FAIL] Unknown argument: $1 (this gate takes no arguments)" >&2
  exit 2
fi

PYTHON="$ROOT/.venv-agent/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  # 本机开发用 .venv-agent；CI（deploy.yml 的 setup-python）回落到 python3。
  PYTHON="$(command -v python3 || true)"
fi
if [[ -z "$PYTHON" ]]; then
  echo "[FAIL] No Python interpreter found (looked for .venv-agent/bin/python, python3)" >&2
  exit 1
fi
echo "[INFO] Python: $PYTHON"

if ! command -v node >/dev/null 2>&1; then
  echo "[FAIL] node not found; web tests are part of this gate and cannot be skipped" >&2
  exit 1
fi

echo "=== [1/6] Compile ==="
"$PYTHON" -m compileall -q services/conversation services/ledger services/task services/delivery services/agent

echo "=== [2/6] Full Python regression (tests/, incl. tests/inquiry) ==="
"$PYTHON" -m unittest discover -s tests -p "test_*.py" -v

echo "=== [3/6] Python bridge regression ==="
"$PYTHON" -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -v

echo "=== [4/6] Web tests ==="
node --test web/tests/*.test.mjs

echo "=== [5/6] Repo hygiene (map, test-hygiene, doc-paths) ==="
"$PYTHON" scripts/check_repo.py map --check
"$PYTHON" scripts/check_repo.py test-hygiene
"$PYTHON" scripts/check-doc-paths.py

echo "=== [6/6] Offline E2E Walking Skeleton Smoke Check ==="
SMOKE_OUT="/tmp/inquiry-ci-smoke"
rm -rf "$SMOKE_OUT" && mkdir -p "$SMOKE_OUT"
"$PYTHON" scripts/run-inquiry-v2-demo.py --mode offline --out-dir "$SMOKE_OUT" >/dev/null
test -s "$SMOKE_OUT/demo-e2e-report.md"
echo "[OK] All gates passed."
