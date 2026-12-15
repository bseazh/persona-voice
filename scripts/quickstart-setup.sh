#!/usr/bin/env bash
# Quick Start 第 1 步：环境搭建（buyer-talk）。
# 做完本脚本：手机装好两件套、Shizuku 授权、SIP/provision/白名单配好、API-key 已核。
# 之后跑 quickstart-check.sh 体检 → quickstart-dial.sh 拨打验证。
#
# 用法：
#   bash scripts/quickstart-setup.sh [--serial <ADB序列号>] \
#        [--host ubuntu@134.175.154.244] [--key-file ~/.ssh/persona_voice_tunnel] \
#        [--agent-apk <APK路径>] [--shizuku-apk <APK路径>] \
#        [--prefixes "19221659824,<号码2>"] [--gateway-number <接听自测用网关号码>]
#
# 需要人在手机上动手的只有一次：Shizuku 的授权弹窗（安全设计，无法绕过）。
set -uo pipefail

SERIAL="6324136e"
HOST="ubuntu@134.175.154.244"
KEYFILE="$HOME/.ssh/persona_voice_tunnel"
AGENT_APK=""
SHIZUKU_APK=""
PREFIXES="19221659824"
GATEWAY_NUMBER=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --serial) SERIAL="$2"; shift 2;;
    --host) HOST="$2"; shift 2;;
    --key-file) KEYFILE="$2"; shift 2;;
    --agent-apk) AGENT_APK="$2"; shift 2;;
    --shizuku-apk) SHIZUKU_APK="$2"; shift 2;;
    --prefixes) PREFIXES="$2"; shift 2;;
    --gateway-number) GATEWAY_NUMBER="$2"; shift 2;;
    *) echo "未知参数：$1"; exit 2;;
  esac
done

SSH_CMD="ssh -i $KEYFILE -o ConnectTimeout=8 $HOST"
RECEIVER="io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver"
SHIZUKU_PKG="moe.shizuku.privileged.api"
AGENT_PKG="io.github.sparkcyf.voicesipagent"
STEP=0
step() { STEP=$((STEP+1)); echo; echo "== $STEP/8 $1 =="; }
have_adb_device() {
  adb devices | awk 'NR>1 && $2=="device" {print $1}' | grep -qx "$SERIAL"
}

step "前置检查（adb + 设备）"
if ! command -v adb >/dev/null 2>&1; then
  echo "[!!] 本机没有 adb：brew install android-platform-tools（macOS）"; exit 1
fi
if ! have_adb_device; then
  echo "[!!] 设备 $SERIAL 不在 adb 列表：手机插 USB 并允许 USB 调试，或用无线调试配对后 adb connect <ip:port>"
  adb devices | tail -n +2
  exit 1
fi
echo "[ok] 设备 $SERIAL 在线"

step "安装 Shizuku APK（三级回退：本地→GitHub 下载→已装跳过）"
if adb -s "$SERIAL" shell pm list packages 2>/dev/null | grep -q "$SHIZUKU_PKG"; then
  echo "[ok] Shizuku 已安装，跳过"
else
  APK="$SHIZUKU_APK"
  if [[ -z "$APK" ]]; then
    for cand in "$HOME/Downloads/"moe.shizuku.privileged.api*.apk "$HOME/Downloads/"Shizuku*.apk; do
      [[ -f "$cand" ]] && APK="$cand" && break
    done
  fi
  if [[ -z "$APK" ]]; then
    echo "[..] 从 GitHub Releases 下载 Shizuku…"
    APK="/tmp/shizuku.apk"
    URL="https://github.com/RikkaApps/Shizuku/releases/latest/download/shizuku-v13.5.4.apk"
    curl -sL --max-time 120 -o "$APK" "$URL" || { echo "[!!] 下载失败：手动从 https://github.com/RikkaApps/Shizuku/releases 下载后用 --shizuku-apk 传入"; exit 1; }
  fi
  adb -s "$SERIAL" install -r "$APK" && echo "[ok] Shizuku 安装完成" || { echo "[!!] 安装失败"; exit 1; }
fi

step "启动 Shizuku（USB 模式，adb 直启）"
adb -s "$SERIAL" shell "sh /storage/emulated/0/Android/data/$SHIZUKU_PKG/start.sh" >/dev/null 2>&1 \
  || adb -s "$SERIAL" shell "sh /sdcard/Android/data/$SHIZUKU_PKG/start.sh" >/dev/null 2>&1
sleep 2
if adb -s "$SERIAL" shell dumpsys activity services 2>/dev/null | grep -qi shizuku; then
  echo "[ok] Shizuku 已运行"
else
  echo "[..] adb 直启未确认——请在手机上打开 Shizuku App 确认「运行中」（无线调试模式时按 App 内指引启动）"
fi

step "安装 Voice SIP Agent APK（三级回退：本地→vendor 源码构建→提示）"
if adb -s "$SERIAL" shell pm list packages 2>/dev/null | grep -q "$AGENT_PKG"; then
  echo "[ok] Agent 已安装（如需重装/升级用 --agent-apk 传入新版本）"
else
  APK="$AGENT_APK"
  if [[ -z "$APK" ]]; then
    for cand in "$HOME/Downloads/"voice-sip-agent*.apk "$HOME/Downloads/"*.apk; do
      [[ -f "$cand" ]] && APK="$cand" && break
    done
  fi
  if [[ -z "$APK" ]]; then
    ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    if [[ -f "$ROOT/vendor/android-voice-sip-agent/gradlew" ]]; then
      echo "[..] 用 vendor 源码构建 APK（首次需 Android SDK；gradle 会自动下载依赖）…"
      (cd "$ROOT/vendor/android-voice-sip-agent" && ./gradlew -q assembleDebug) || { echo "[!!] 构建失败：手动构建或从 Releases 获取 APK 后用 --agent-apk 传入"; exit 1; }
      APK=$(ls "$ROOT"/vendor/android-voice-sip-agent/app/build/outputs/apk/debug/*.apk 2>/dev/null | head -1)
    fi
  fi
  [[ -n "$APK" && -f "$APK" ]] || { echo "[!!] 没有 APK：从 vendor 项目 Releases 下载后用 --agent-apk <路径> 重跑"; exit 1; }
  adb -s "$SERIAL" install -r "$APK" && echo "[ok] Agent 安装完成" || { echo "[!!] Agent 安装失败"; exit 1; }
fi

step "⚠️ 唯一需要人动手的一步：授权 Shizuku"
echo "    请拿起手机：打开 Voice SIP Agent → Health → Grant Shizuku → 允许弹窗。"
read -r -p "    点完后回车继续…"
adb -s "$SERIAL" shell am start -n "$AGENT_PKG/.app.MainActivity" >/dev/null 2>&1
sleep 1

step "SIP/provision/白名单（凭据从服务器读取，不在屏幕显示）"
echo "[..] 从服务器 /etc/asterisk/pjsip.conf 读取 k60-test 账号…"
SIP_INFO=$($SSH_CMD "sudo grep -A8 '\[k60-test\]' /etc/asterisk/pjsip.conf | grep -E '^(username|password|remote_addr)=' | sed 's/^ *//'" 2>/dev/null)
SIP_USER=$(echo "$SIP_INFO" | awk -F= '/^username=/{print $2}' | head -1 | tr -d ' \r')
SIP_PASS=$(echo "$SIP_INFO" | awk -F= '/^password=/{print $2}' | head -1 | tr -d ' \r')
SIP_SRV=$(echo "$SIP_INFO" | awk -F= '/^remote_addr=/{print $2}' | head -1 | tr -d ' \r')
SIP_SRV=${SIP_SRV:-134.175.154.244}
[[ -n "$SIP_USER" && -n "$SIP_PASS" ]] || { echo "[!!] 没读到 k60-test 凭据：手动在 App 里配 SIP（服务器 $SIP_SRV，账号 k60-test）"; exit 1; }
adb -s "$SERIAL" shell am broadcast -n "$RECEIVER" --es op provision \
  --es server "$SIP_SRV" --ei port 5054 --es transport udp \
  --es user "$SIP_USER" --es password "'$SIP_PASS'" --es target "$SIP_USER" >/dev/null 2>&1
adb -s "$SERIAL" shell am broadcast -n "$RECEIVER" --es op provision --es prefixes "'$PREFIXES'" >/dev/null 2>&1
adb -s "$SERIAL" shell am broadcast -n "$RECEIVER" --es op takeover --ez on true >/dev/null 2>&1
echo "[ok] SIP 凭据已下发；拨出白名单 prefixes=$PREFIXES；来电接管已开启（接入方向：打到这张卡的全部来电由 AI 接听）"

step "API-key 检测（服务器 .env）"
KEYS=$($SSH_CMD "grep -cE '^(DASHSCOPE_API_KEY|DEEPSEEK_API_KEY)=..' /home/ubuntu/Project/persona-voice/.env" 2>/dev/null)
if [[ "${KEYS:-0}" -ge 1 ]]; then
  echo "[ok] API-key 已配置（DASHSCOPE/DEEPSEEK），跳过"
else
  cat <<'KV'

[!!] 服务器还没配 API-key。把下面的命令里的 <你的key> 换成真实 key 后粘贴运行（一条一条）：

  ssh -i KEYFILE ubuntu@134.175.154.244 "sed -i 's/^DASHSCOPE_API_KEY=.*/DASHSCOPE_API_KEY=<你的key>/' ~/Project/persona-voice/.env"
  ssh -i KEYFILE ubuntu@134.175.154.244 "sed -i 's/^DEEPSEEK_API_KEY=.*/DEEPSEEK_API_KEY=<你的key>/' ~/Project/persona-voice/.env"
  ssh -i KEYFILE ubuntu@134.175.154.244 "sudo systemctl restart persona-voice-agent"

（KEYFILE 换成你的私钥路径；key 只写入服务器 .env，不经过屏幕日志。）
KV
  FAIL=1
fi

echo
echo "== 完成。下一步 =="
echo "  1) bash scripts/quickstart-check.sh          # 体检（应全 [ok]）"
echo "  2) bash scripts/quickstart-dial.sh           # 拨自测号 19221659824 并自动确认接通"
[[ -n "$GATEWAY_NUMBER" ]] && echo "  3) bash scripts/quickstart-dial.sh --listen-incoming   # 接听自测：按提示用你的手机拨 $GATEWAY_NUMBER"
[[ "${FAIL:-0}" -eq 1 ]] && exit 1
exit 0
