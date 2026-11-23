#!/usr/bin/env python3
"""首批 3 通询价任务一键拨号（P0 真实通话验收）。

在服务器上跑：python3 scripts/dial-inquiry-batch.py [--task N] [--watch]
流程：登录工作台 → 每条任务 inquiry-parse（LLM 解析成任务卡）→ phone-dial（询价模板，
大纲默认开）→ 可选轮询到通话结束并等报告 ready。网关单通互斥，任务串行。
先跑 --dry 看解析结果，确认任务卡后再真拨。
"""
import argparse
import json
import secrets
import sys
import time
import urllib.request
import uuid
from pathlib import Path

BASE = "http://127.0.0.1:5050/api/consult"
ACCESS = Path.home() / "Project/persona-voice/BigApple输出/consultation-access.txt"

TASKS = [
    {"name": "佛山燊辉智能", "text": "打给佛山燊辉智能，冯生 18925966706。并联机械臂：先测 1 台，在约 800mm 宽皮带上做吸盘跟踪抓取，参考型号 SHZN-1600，问跟踪抓取方案、样测和报价。"},
    {"name": "鼎达信", "text": "打给鼎达信 17722657299（先核实公司与对接人）。真空与阀：做四吸盘测试，问能否根据来料提供吸盘和真空发生器样件。"},
    {"name": "东莞时海", "text": "打给东莞时海 13686075838（先核实公司与产品；厂名另有东海时海写法，请其报全称）。直线模组：做往复取放测试，问能否按有效行程和负载选直线模组。"},
]


def password() -> str:
    for line in ACCESS.read_text(encoding="utf-8").splitlines():
        if "密码" in line or "password" in line.lower():
            parts = line.replace("：", ":").split(":")
            if len(parts) >= 2 and parts[-1].strip():
                return parts[-1].strip()
    for line in ACCESS.read_text(encoding="utf-8").splitlines():
        if line.strip() and "@" not in line and "http" not in line:
            candidate = line.strip()
            if 8 <= len(candidate) <= 64:
                return candidate
    raise SystemExit("password not found in access file")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", type=int, default=0, help="只拨第 N 条（1-3），默认全部串行")
    ap.add_argument("--dry", action="store_true", help="只解析任务卡，不真拨")
    ap.add_argument("--watch", action="store_true", help="拨后轮询到通话结束+报告 ready")
    args = ap.parse_args()

    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    headers = {"Origin": "https://phone.hehaizhao.site", "x-consultation: 1": "", "Content-Type": "application/json"}
    # urllib 的 CookieProcessor 会话内自动带 Secure cookie（https Origin 场景走回环 http 需手动）
    cookie = {"v": ""}

    def call(path, payload=None, method=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(BASE + "/" + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Origin", "https://phone.hehaizhao.site")
        req.add_header("x-consultation", "1")
        if cookie["v"]:
            req.add_header("Cookie", cookie["v"])
        resp = opener.open(req, timeout=60)
        set_cookie = resp.headers.get_all("Set-Cookie") or []
        for sc in set_cookie:
            if sc.startswith("consultation_session="):
                cookie["v"] = sc.split(";")[0]
        body = resp.read().decode()
        try:
            return json.loads(body or "{}")
        except json.JSONDecodeError:
            return {"raw": body}

    call("login", {"password": password()})
    if not cookie["v"]:
        raise SystemExit("login did not return a session cookie")
    print("login ok")

    selected = [TASKS[args.task - 1]] if args.task else TASKS
    results = []
    for i, t in enumerate(selected, 1):
        print(f"\n== 任务 {i}: {t['name']} ==")
        parsed = call("inquiry-parse", {"text": t["text"]})
        task = parsed.get("task") or {}
        print("任务卡:", json.dumps(task, ensure_ascii=False))
        if not task.get("phone") or not task.get("company"):
            print("!! 解析缺公司或电话，跳过（记 待补联系方式）")
            results.append({"task": t["name"], "status": "missing_fields"})
            continue
        if args.dry:
            results.append({"task": t["name"], "status": "dry_ok"})
            continue
        request_id = str(uuid.uuid4())
        dial = call("phone-dial", {
            "requestId": request_id, "number": task["phone"], "title": "询价-" + task["company"],
            "voiceRoute": "qwen-realtime", "template": "procurement-inquiry-v2",
            "task": task, "useOutline": True, "consent": True, "sim": 2,
        })
        if dial.get("error"):
            print("!! 拨号失败:", dial["error"])
            results.append({"task": t["name"], "status": "dial_failed", "error": dial["error"]})
            continue
        sid = dial.get("id")
        print("已提交:", sid)
        results.append({"task": t["name"], "status": "dialing", "id": sid})
        if args.watch:
            deadline = time.time() + 660
            while time.time() < deadline:
                time.sleep(20)
                s = call("sessions", None)
                rows = s.get("sessions") or s.get("rows") or []
                row = next((r for r in rows if r.get("id") == sid), None)
                state = (row or {}).get("phone_state") or (row or {}).get("status") or "?"
                print("  状态:", state)
                if state in ("ended", "closed", "failed"):
                    break
        # 网关单通互斥：上一通挂断后留缓冲再拨下一通
        if i < len(selected) and not args.dry:
            print("等待 30s 让网关释放线路…")
            time.sleep(30)
    print("\n==== 汇总 ====")
    print(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
