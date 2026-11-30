#!/usr/bin/env bash
set -euo pipefail

# Tmux manager for the Universal Inquiry Agent V2 headless Claude Code Legion.
# Usage:
#   bash scripts/legion-tmux.sh start          # Create 6-window inquiry-legion session & launch cc-d
#   bash scripts/legion-tmux.sh status         # Show windows and git worktree status
#   bash scripts/legion-tmux.sh dispatch <domain> "<prompt>"  # Send task prompt to domain window
#   bash scripts/legion-tmux.sh stop           # Kill inquiry-legion session cleanly

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
SESSION="inquiry-legion"
BASE_DIR="${LEGION_BASE_DIR:-/Users/haizhao/project/phone}"
MAIN_DIR="$BASE_DIR/persona-voice"
WT_ROOT="$BASE_DIR/wt-inquiry"
LOG_DIR="$BASE_DIR/logs"
CLAUDE_CMD="${LEGION_CLAUDE_CMD:-cc-d}"

CMD="${1:-status}"

window_for_domain() {
  case "$1" in
    main) echo "main" ;;
    brain) echo "brain" ;;
    orchestrator|orch) echo "orch" ;;
    discovery|disc) echo "disc" ;;
    workbench|web) echo "web" ;;
    test|test-hub) echo "test-hub" ;;
    *) echo "" ;;
  esac
}

case "$CMD" in
  start)
    mkdir -p "$LOG_DIR"
    if tmux has-session -t "$SESSION" 2>/dev/null; then
      echo "[INFO] Session '$SESSION' already running. Attach with: tmux attach -t $SESSION"
      exit 0
    fi

    # Window 0: main commander
    tmux new-session -d -s "$SESSION" -n "main" -c "$MAIN_DIR"
    tmux pipe-pane -t "$SESSION:main" -o "cat >> $LOG_DIR/tmux-main.log"
    tmux send-keys -t "$SESSION:main" "$CLAUDE_CMD" C-m

    # Windows 1-4: domain workers
    for pair in "brain:wt-brain" "orch:wt-orchestrator" "disc:wt-discovery" "web:wt-workbench"; do
      win="${pair%%:*}"
      dir="$WT_ROOT/${pair##*:}"
      tmux new-window -t "$SESSION" -n "$win" -c "$dir"
      tmux pipe-pane -t "$SESSION:$win" -o "cat >> $LOG_DIR/tmux-$win.log"
      tmux send-keys -t "$SESSION:$win" "$CLAUDE_CMD" C-m
    done

    # Window 5: dedicated test & monitoring hub (plain shell, no Claude Code)
    tmux new-window -t "$SESSION" -n "test-hub" -c "$MAIN_DIR"
    tmux pipe-pane -t "$SESSION:test-hub" -o "cat >> $LOG_DIR/tmux-test-hub.log"
    tmux send-keys -t "$SESSION:test-hub" "git worktree list" C-m

    tmux select-window -t "$SESSION:main"
    echo "[OK] Started tmux session '$SESSION' with 6 windows (main, brain, orch, disc, web, test-hub)."
    echo "Attach with: tmux attach -t $SESSION"
    ;;

  dispatch)
    DOMAIN="${2:?Usage: legion-tmux.sh dispatch <domain> <message>}"
    MSG="${3:?Usage: legion-tmux.sh dispatch <domain> <message>}"
    WIN="$(window_for_domain "$DOMAIN")"
    if [[ -z "$WIN" ]]; then
      echo "[FAIL] Unknown domain: $DOMAIN" >&2
      exit 1
    fi
    if ! tmux has-session -t "$SESSION" 2>/dev/null; then
      echo "[FAIL] Session '$SESSION' is not running. Start it first: bash scripts/legion-tmux.sh start" >&2
      exit 1
    fi
    tmux send-keys -t "$SESSION:$WIN" "$MSG" C-m
    echo "[OK] Dispatched message to $SESSION:$WIN"
    ;;

  status)
    if tmux has-session -t "$SESSION" 2>/dev/null; then
      echo "=== Tmux Windows ($SESSION) ==="
      tmux list-windows -t "$SESSION"
    else
      echo "[INFO] Session '$SESSION' is not running."
    fi
    if [[ -d "$MAIN_DIR/.git" ]]; then
      echo "=== Git Worktrees ==="
      git -C "$MAIN_DIR" worktree list
    fi
    ;;

  stop)
    if tmux has-session -t "$SESSION" 2>/dev/null; then
      tmux kill-session -t "$SESSION"
      echo "[OK] Stopped tmux session '$SESSION'."
    else
      echo "[INFO] Session '$SESSION' was not running."
    fi
    ;;

  *)
    echo "Usage: $0 {start|status|dispatch <domain> <msg>|stop}" >&2
    exit 2
    ;;
esac
