#!/usr/bin/env bash
set -euo pipefail

# Idempotent headless server bootstrap for Universal Inquiry Agent V2 Legion.
# Run on haizhao:
#   bash legion-setup.sh [REPO_URL] [BASE_DIR]
# Defaults:
#   REPO_URL = https://github.com/bseazh/persona-voice.git
#   BASE_DIR = /Users/haizhao/project/phone

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
REPO_URL="${1:-https://github.com/bseazh/persona-voice.git}"
BASE_DIR="${2:-/Users/haizhao/project/phone}"
BASE_BRANCH="feat/inquiry-agent-v2"
MAIN_DIR="$BASE_DIR/persona-voice"
WT_ROOT="$BASE_DIR/wt-inquiry"
LOG_DIR="$BASE_DIR/logs"

mkdir -p "$BASE_DIR" "$WT_ROOT" "$LOG_DIR"

echo "=== [1/5] Clone or update main repo at $MAIN_DIR ==="
if [[ ! -d "$MAIN_DIR/.git" ]]; then
  git clone --branch "$BASE_BRANCH" "$REPO_URL" "$MAIN_DIR"
else
  git -C "$MAIN_DIR" fetch origin
  git -C "$MAIN_DIR" checkout "$BASE_BRANCH"
  git -C "$MAIN_DIR" pull --ff-only origin "$BASE_BRANCH"
fi

echo "=== [2/5] Setup shared Python 3.12 venv (.venv-agent) ==="
PY_BIN=""
for cand in python3.12 python3 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12; do
  if command -v "$cand" >/dev/null 2>&1; then
    PY_BIN="$(command -v "$cand")"
    break
  fi
done
if [[ -z "$PY_BIN" ]]; then
  echo "[FAIL] No python3 found on host." >&2
  exit 1
fi

if [[ ! -x "$MAIN_DIR/.venv-agent/bin/python" ]]; then
  "$PY_BIN" -m venv "$MAIN_DIR/.venv-agent"
fi
"$MAIN_DIR/.venv-agent/bin/pip" install --upgrade pip -q
"$MAIN_DIR/.venv-agent/bin/pip" install -q pydantic aiohttp python-dotenv
if [[ -f "$MAIN_DIR/services/agent/requirements.txt" ]]; then
  "$MAIN_DIR/.venv-agent/bin/pip" install -q -r "$MAIN_DIR/services/agent/requirements.txt" || \
    echo "[WARN] Optional full livekit requirements install had warnings; core V2 deps installed."
fi

echo "=== [3/5] Create 4 isolated Git Worktrees ==="
cd "$MAIN_DIR"
for dom in brain orchestrator discovery workbench; do
  WT_PATH="$WT_ROOT/wt-$dom"
  BR="wt/$dom"
  if [[ ! -d "$WT_PATH" ]]; then
    if git show-ref --verify --quiet "refs/heads/$BR"; then
      git worktree add "$WT_PATH" "$BR"
    else
      git worktree add -b "$BR" "$WT_PATH" "$BASE_BRANCH"
    fi
  fi
  # Symlink shared venv, .env, and tracked legion Claude skills into every worktree
  ln -sfn "$MAIN_DIR/.venv-agent" "$WT_PATH/.venv-agent"
  if [[ -f "$MAIN_DIR/.env" ]]; then
    ln -sfn "$MAIN_DIR/.env" "$WT_PATH/.env"
  fi
  mkdir -p "$WT_PATH/.claude/skills"
  for sk in inquiry-main-commander inquiry-domain-worker; do
    if [[ -d "$MAIN_DIR/docs/archive/spec/skills/$sk" ]]; then
      ln -sfn "$MAIN_DIR/docs/archive/spec/skills/$sk" "$WT_PATH/.claude/skills/$sk"
    fi
  done
done

mkdir -p "$MAIN_DIR/.claude/skills"
for sk in inquiry-main-commander inquiry-domain-worker; do
  if [[ -d "$MAIN_DIR/docs/archive/spec/skills/$sk" ]]; then
    ln -sfn "$MAIN_DIR/docs/archive/spec/skills/$sk" "$MAIN_DIR/.claude/skills/$sk"
  fi
done

echo "=== [4/5] Verify git worktree list ==="
git worktree list

echo "=== [5/5] Run V2 smoke test ==="
"$MAIN_DIR/.venv-agent/bin/python" -m unittest discover -s "$MAIN_DIR/tests/inquiry" -v
"$MAIN_DIR/.venv-agent/bin/python" "$MAIN_DIR/scripts/run-inquiry-v2-demo.py" --mode offline >/dev/null
echo "[OK] Headless legion environment ready at $BASE_DIR"
