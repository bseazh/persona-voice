#!/usr/bin/env python3
"""大纲透传验收：插入带 outline 的模拟 session → consult-agent open → 校验。"""
import json
import secrets
import sys
import urllib.request
import uuid

import psycopg2

ROOT = "/home/ubuntu/Project/persona-voice"
env = {}
for line in open(ROOT + "/.env"):
    line = line.strip()
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        env[k] = v

conn = psycopg2.connect(env["CONSULTATION_DATABASE_URL"])
secret = env["CONSULTATION_AGENT_SECRET"]
cur = conn.cursor()

outline = {"questions": [
    {"id": "Q1", "goal": "确认20型供货与排期", "ask_variants": ["这款现在排产到哪了？", "货期怎么看？"], "followup": "含糊时问瓶颈环节"},
    {"id": "Q2", "goal": "粉尘渗滤液工况密封与寿命", "ask_variants": ["我们现场有渗滤液，密封这块怎么考虑？"], "followup": "无"},
    {"id": "Q3", "goal": "双源供应一致性", "ask_variants": ["如果做双供应商，两家技术一致怎么保证？"], "followup": "无"},
    {"id": "Q4", "goal": "压交期条件", "ask_variants": ["45 天压到 30 天需要什么条件？"], "followup": "无"},
    {"id": "Q5", "goal": "样机验证安排", "ask_variants": ["样机验证测试项怎么设？"], "followup": "无"},
], "wrapup": "型号排期、密封寿命、双源一致性、交期条件"}
template = {"id": "procurement-screening-v1", "title": "采购供应商沟通", "version": 1,
            "project": {"project": "大纲透传验收", "scenario": "粉尘渗滤液工况"}, "brief": "验收用要点", "outline": outline}
sid = str(uuid.uuid4())
room = "sim-ai-outline-pass-" + secrets.token_hex(4)
cur.execute(
    "INSERT INTO consult_sessions(id,title,template,mode,room_name,voice_state,voice_route) VALUES(%s,%s,%s,'phone',%s,'active','qwen-realtime')",
    (sid, "大纲透传验收", json.dumps(template), room))
conn.commit()

req = urllib.request.Request("http://127.0.0.1:5050/api/consult-agent",
    data=json.dumps({"room": room, "action": "open"}).encode(),
    headers={"Content-Type": "application/json", "Authorization": "Bearer " + secret})
with urllib.request.urlopen(req, timeout=30) as r:
    data = json.loads(r.read())

instructions = data.get("business_instructions") or ""
passed = data.get("question_outline")
checks = [
    ("open 200", True),
    ("instructions 含大纲节", "本通电话的问题大纲" in instructions),
    ("instructions 含 Q1 目标", "确认20型供货与排期" in instructions),
    ("instructions 含今日要点节", "今日通话要点" in instructions),
    ("question_outline 结构化下发", bool(passed) and len(passed.get("questions", [])) == 5),
]
ok = True
for name, result in checks:
    print(("PASS" if result else "FAIL"), name)
    ok = ok and result

cur.execute("DELETE FROM consult_sessions WHERE id=%s", (sid,))
conn.commit()
print("cleanup: 模拟 session 已删除")
sys.exit(0 if ok else 1)
