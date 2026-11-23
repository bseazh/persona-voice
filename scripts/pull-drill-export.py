#!/usr/bin/env python3
"""拉取演练会话的报告/逐字稿 Markdown 导出。用法：pull-drill-export.py <session_id>"""
import json
import sys
import urllib.request
from http.cookiejar import CookieJar

BASE = "http://127.0.0.1:5050/api/consult"
sid = sys.argv[1] if len(sys.argv) > 1 else "ead486e6-a9bc-4c62-8850-6a3197b721f1"
ROOT = "/home/ubuntu/Project/persona-voice"

env_pw = ""
for line in open(ROOT + "/BigApple输出/consultation-access.txt", encoding="utf-8"):
    if "密码" in line or "password" in line.lower():
        env_pw = line.replace("：", ":").split(":")[-1].strip()
        break
if not env_pw:
    for line in open(ROOT + "/BigApple输出/consultation-access.txt", encoding="utf-8"):
        s = line.strip()
        if s and "@" not in s and "http" not in s and 8 <= len(s) <= 64:
            env_pw = s
            break

opener = urllib.request.build_opener()
cookie = {}


def call(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + "/" + path, data=data)
    req.add_header("Content-Type", "application/json")
    req.add_header("Origin", "https://phone.hehaizhao.site")
    req.add_header("x-consultation", "1")
    ck = cookie.get("consultation_session")
    if ck:
        req.add_header("Cookie", ck)
    # 生产 cookie 带 Secure 标志，http 回环下 CookieJar 拒收——手动回填。
    resp = opener.open(req, timeout=60)
    for sc in resp.headers.get_all("Set-Cookie") or []:
        if sc.startswith("consultation_session="):
            cookie["consultation_session"] = sc.split(";")[0]
    return resp.read().decode()


call("login", {"password": env_pw})
md_report = call("export?id=" + sid + "&kind=report")
md_transcript = call("export?id=" + sid + "&kind=transcript")
open("/tmp/drill-report.md", "w", encoding="utf-8").write(md_report)
open("/tmp/drill-transcript.md", "w", encoding="utf-8").write(md_transcript)
print("report chars:", len(md_report), "| transcript chars:", len(md_transcript))
