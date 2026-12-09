#!/usr/bin/env bash
set -euo pipefail

# Unified quality & ownership gate for Universal Inquiry Agent V2.
# Usage:
#   bash scripts/ci-inquiry-v2.sh --domain brain
#   bash scripts/ci-inquiry-v2.sh --domain main --skip-diff

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DOMAIN="main"
SKIP_DIFF=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:?missing domain name}"
      shift 2
      ;;
    --skip-diff)
      SKIP_DIFF=1
      shift
      ;;
    *)
      echo "[FAIL] Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

PYTHON="$ROOT/.venv-agent/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "[FAIL] Missing Python venv at $PYTHON" >&2
  exit 1
fi

echo "=== [1/4] Ownership Guard (domain=$DOMAIN) ==="
if [[ "$SKIP_DIFF" -eq 0 ]]; then
  "$PYTHON" - "$DOMAIN" "$ROOT/docs/spec/OWNERSHIP.json" <<'PY'
import json, subprocess, sys

domain, ownership_path = sys.argv[1], sys.argv[2]
cfg = json.load(open(ownership_path, encoding="utf-8"))
if domain not in cfg["domains"]:
    print(f"[FAIL] Unknown domain '{domain}' in {ownership_path}", file=sys.stderr)
    sys.exit(1)

base = cfg["base_branch"]
allowed = cfg["domains"][domain]["allowed_prefixes"]

# Collect changed files against base branch + working tree
changed = set()
for cmd in (
    ["git", "diff", "--name-only", f"{base}...HEAD"],
    ["git", "diff", "--name-only"],
    ["git", "ls-files", "--others", "--exclude-standard"],
):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            line = line.strip()
            if line:
                changed.add(line)

violations = []
for path in sorted(changed):
    if not any(path.startswith(prefix) for prefix in allowed):
        violations.append(path)

if violations:
    print(f"[FAIL] Ownership violation for domain '{domain}':", file=sys.stderr)
    for v in violations:
        print(f"  - {v}", file=sys.stderr)
    print(f"Allowed prefixes: {allowed}", file=sys.stderr)
    sys.exit(1)

print(f"[OK] Checked {len(changed)} changed file(s); 0 ownership violations.")
PY
else
  echo "[SKIP] Diff ownership check skipped (--skip-diff)."
fi

echo "=== [2/4] Compile & V2 Inquiry Test Suite ==="
"$PYTHON" -m compileall -q services/conversation services/ledger services/task services/delivery services/agent
"$PYTHON" -m unittest discover -s tests/inquiry -v

echo "=== [3/4] Baseline Zero-Regression Guard ==="
"$PYTHON" -m unittest discover -s tests -p 'test_preflight.py' -v
"$PYTHON" -m unittest discover -s tests -p 'test_realtime_control.py' -v
"$PYTHON" -m unittest discover -s tests -p 'test_opening_audio.py' -v
"$PYTHON" -m unittest discover -s tests -p 'test_qwen_duplex.py' -v
if command -v node >/dev/null 2>&1; then
  node scripts/test-templates.cjs
  echo "=== [3b] Web guardrails unit tests (M8 Route B) ==="
  node --test web/tests/*.test.mjs
else
  echo "[WARN] node not found; skipped scripts/test-templates.cjs"
fi

echo "=== [4/4] Offline E2E Walking Skeleton Smoke Check ==="
SMOKE_OUT="/tmp/inquiry-ci-smoke"
rm -rf "$SMOKE_OUT" && mkdir -p "$SMOKE_OUT"
"$PYTHON" scripts/run-inquiry-v2-demo.py --mode offline --out-dir "$SMOKE_OUT" >/dev/null
test -s "$SMOKE_OUT/demo-e2e-report.md"
echo "[OK] All gates passed for domain=$DOMAIN."
