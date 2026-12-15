#!/usr/bin/env bash
# Quick Start 第 3 步：拨出验证（全自动）与接听验证（半自动，人拨一下）。
#
# 用法：
#   bash scripts/quickstart-dial.sh                 # 拨自测号 19221659824，自动确认接通+录音
#   bash scripts/quickstart-dial.sh --listen-incoming [网关号码]
#                                                  # 接听验证：提示你用手机拨网关号，
#                                                  # 脚本轮询检测到入呼通话后报 ✓
#
# 红线：只拨白名单自测号 19221659824；接听方向不主动拨任何号码。
set -uo pipefail

HOST="ubuntu@134.175.154.244"
KEYFILE="$HOME/.ssh/persona_voice_tunnel"
SSH_CMD="ssh -i $KEYFILE -o ConnectTimeout=8 $HOST"
SELF_TEST_NUMBER="19221659824"
MODE="dial"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --listen-incoming) MODE="listen"; shift;;
    --host) HOST="$2"; shift 2;;
    --key-file) KEYFILE="$2"; SSH_CMD="ssh -i $KEYFILE -o ConnectTimeout=8 $HOST"; shift 2;;
    *) GATEWAY_NUMBER="$1"; shift;;
  esac
done

poll_recording() {
  # 等最新录音出现且非空头（>44 字节），最多 30 秒；打印路径
  $SSH_CMD 'for i in $(seq 1 15); do f=$(ls -t /var/spool/asterisk/monitor/*.wav 2>/dev/null | head -1); \
    if [ -n "$f" ] && [ "$(stat -c%s "$f")" -gt 44 ]; then echo "$f $(stat -c%s "$f")"; exit 0; fi; sleep 2; done; exit 1' 2>/dev/null
}

wait_call_finish() {
  # 等通话结束（active calls 回到 0），最多 10 分钟
  $SSH_CMD 'for i in $(seq 1 150); do n=$(sudo asterisk -rx "core show channels" 2>/dev/null | grep -m1 "active channels" | awk "{print \$1}"); \
    [ "$n" = "0" ] && exit 0; sleep 4; done; exit 1' 2>/dev/null
}

if [[ "$MODE" == "dial" ]]; then
  echo "== 拨出验证：AI → $SELF_TEST_NUMBER（白名单自测号）=="
  RD=$($SSH_CMD 'cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only 2>&1 | head -1' 2>/dev/null)
  echo "[$RD]"
  [[ "$RD" == *dial_enabled=True* && "$RD" == *busy=False* ]] || { echo "[!!] 拨号未就绪：先跑 quickstart-check.sh 按指引处理"; exit 1; }

  echo "[..] 生成自测任务并在服务器上发起拨打…"
  OUT=$($SSH_CMD 'cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python -c "
from services.task.main_agent import load_profile
print(load_profile(\"workstation_rental_dual\").model_dump_json())
" > /tmp/quickstart-ct.json && .venv-agent/bin/python scripts/dial-v2-selftest.py --call-task /tmp/quickstart-ct.json 2>&1 | tail -5' 2>/dev/null)
  echo "$OUT"

  echo "[..] 轮询通话与录音（最长 10 分钟）…"
  if wait_call_finish; then
    REC=$(poll_recording)
    if [[ -n "$REC" ]]; then
      f=${REC%% *}; sz=${REC##* }
      echo "[✓] 已接通且录音落盘：$f（$sz 字节）— 可拉回本地听：scp -i $KEYFILE $HOST:$f ./"
      exit 0
    fi
    echo "[!!] 通话结束了但没找到有效录音——查手册第 4 步（录音段）"
    exit 1
  fi
  echo "[!!] 10 分钟内通话未结束——查 sudo asterisk -rx \"core show channels\" 与 Agent 日志"
  exit 1
fi

if [[ "$MODE" == "listen" ]]; then
  GW=${GATEWAY_NUMBER:-$(basename ${GATEWAY_NUMBER:-}) }
  echo "== 接听验证：AI 接听你拨进网关手机的电话 =="
  echo "    请现在用你自己的手机拨打网关手机的号码${GW:+（$GW）}，接通后随便说两句再挂断。"
  echo "[..] 轮询入呼通话（最长 3 分钟）…"
  if $SSH_CMD 'for i in $(seq 1 45); do n=$(sudo asterisk -rx "core show channels" 2>/dev/null | grep -cm1 "active channels" -); [ "${n:-0}" -ge 1 ] && exit 0; sleep 4; done; exit 1' 2>/dev/null; then
    echo "[✓] 检测到通话 — AI 正在接听。等通话结束…"
    if wait_call_finish; then
      REC=$(poll_recording)
      [[ -n "$REC" ]] && echo "[✓] 接听验证完成，录音：${REC%% *}" || echo "[✓] 接听验证完成（录音未检出，查手册第 4 步）"
      exit 0
    fi
  fi
  echo "[!!] 3 分钟内没有检测到来电——确认：手机来电接管已开启（setup 第 6 步）、你拨的是网关 SIM 2 的号码"
  exit 1
fi
