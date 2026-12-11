#!/usr/bin/env bash
# eot-service 保活：进程退出 5 秒后拉起。
#
# 推理机只能 ssh 进去（别名 haizhao），没有 GUI 会话也没有 sudo，launchd 的域进不去
# （gui/ 报 125、user/ 报 5），所以用最朴素的循环常驻。开机或重启后需要重新执行一次
# 启动命令，见 README「安装」。
set -u
cd "$(dirname "$0")"
mkdir -p logs
while true; do
  HF_HUB_OFFLINE=1 .venv/bin/python server.py >> logs/eot-service.log 2>&1
  echo "$(date '+%F %T') server exited (code=$?), restart in 5s" >> logs/eot-service.log
  sleep 5
done
