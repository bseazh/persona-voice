#!/usr/bin/env bash
# Quick Start 一键体检（buyer-talk）：判断「现在能不能跑一通电话」。
# 用法：bash scripts/quickstart-check.sh [--serial <ADB序列号>] [--host user@server]
# 退出码：0=全部就绪；1=有未就绪项（每项给出处置指引）。
set -uo pipefail

SERIAL="${2:-6324136e}"
HOST_ARG=""
MODE="local"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --serial) SERIAL="$2"; shift 2;;
    --host) HOST_ARG="$2"; MODE="remote"; shift 2;;
    *) shift;;
  esac
done

SSH_CMD="ssh -i ~/.ssh/persona_voice_tunnel -o ConnectTimeout=8 ${HOST_ARG:-ubuntu@134.175.154.244}"
FAIL=0
step() { echo; echo "== $1 =="; }

step "1/3 本机网关手机（ADB）"
if command -v adb >/dev/null 2>&1; then
  DEVICES=$(adb devices | awk 'NR>1 && $2=="device" {print $1}')
  if [[ -z "$DEVICES" ]]; then
    echo "[!!] 没有已授权的 ADB 设备 — 手机插 USB 并允许调试（或无线调试连接）"
    FAIL=1
  else
    echo "[ok] ADB 设备：$DEVICES"
    STATUS=$(adb -s "$SERIAL" shell am broadcast \
      -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
      --es op status 2>/dev/null | grep -oE "ready=(true|false)|shizuku=[A-Z]+|sip=(ready|down)|audioReady=(true|false)" | tr '\n' ' ')
    echo "     $STATUS"
    [[ "$STATUS" == *ready=true* && "$STATUS" == *shizuku=CONNECTED* && "$STATUS" == *sip=ready* ]] || {
      echo "[!!] 网关 App 未就绪 — 手机上启动 Shizuku → 打开 App → Grant Shizuku（见 docs/current/QUICK_START.md 第 2 节）"
      FAIL=1
    }
  fi
else
  echo "[!!] 本机没有 adb — brew install android-platform-tools"
  FAIL=1
fi

step "2/3 服务器服务"
if SERVER_OUT=$($SSH_CMD 'systemctl is-active persona-voice-agent persona-voice-web persona-phone-console asterisk | tr "\n" " "; sudo asterisk -rx "core show channels" 2>/dev/null | grep -m1 "active calls"' 2>/dev/null); then
  echo "[ok] $SERVER_OUT"
  [[ "$SERVER_OUT" == *active\ active\ active\ active* ]] || { echo "[!!] 有服务未激活 — systemctl restart 对应服务（见手册第 5 步）"; FAIL=1; }
else
  echo "[!!] 服务器连不上 — 检查 ~/.ssh/persona_voice_tunnel 与网络/代理"
  FAIL=1
fi

step "3/3 线路体检（readiness，不拨号）"
if RD=$($SSH_CMD 'cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only 2>&1 | head -1' 2>/dev/null); then
  echo "[..] $RD"
  [[ "$RD" == *dial_enabled=True* ]] || {
    echo "[!!] 拨号未就绪 — 多半是手机 SIP 未注册：手机联网/Shizuku/网关 App 三件核对后等 1 分钟再测"
    FAIL=1
  }
  [[ "$RD" == *busy=False* ]] || { echo "[!!] 有通话进行中 — 等结束再试"; FAIL=1; }
else
  echo "[!!] readiness 跑不了 — 服务器环境问题（见手册第 5 步）"
  FAIL=1
fi

echo
if [[ $FAIL -eq 0 ]]; then
  echo "[OK] 全部就绪 — 可以拨自测电话：ssh 服务器后跑"
  echo "     .venv-agent/bin/python scripts/dial-v2-selftest.py --call-task <任务文件>"
  echo "     （或工作台 /consult-v2/phone 页面勾选确认后拨打）"
else
  echo "[!!] 有 $FAIL 类未就绪项 — 按上面指引处理后重跑本脚本"
fi
exit $FAIL
