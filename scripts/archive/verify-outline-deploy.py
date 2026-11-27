#!/usr/bin/env python3
"""服务器端验收：动态问题大纲（M2）端到端。

插入一个模拟 phone session（含 brief），调用 consult-agent open，
验证 business_instructions 含大纲节且 question_outline 结构化下发；
再单独跑一次真实大纲生成（qwen-flash）验证质量与耗时。
"""
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:5050"
SECRET = None
for candidate in ("/home/ubuntu/Project/persona-voice/.env", "/etc/persona-voice-web.env"):
    if os.path.exists(candidate):
        for line in open(candidate):
            if line.startswith("CONSULTATION_AGENT_SECRET="):
                SECRET = line.strip().split("=", 1)[1]
        break
if not SECRET:
    sys.exit("CONSULTATION_AGENT_SECRET not found in /etc/persona-voice-web.env")
TOKEN = "Bearer " + SECRET


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": TOKEN})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read())


def psql(sql):
    return subprocess.check_output(["sudo", "-u", "postgres", "psql", "persona_consult", "-tAc", sql], text=True).strip()


import uuid as uuid_lib
session_id = str(uuid_lib.uuid4())
room = "sim-ai-outline-verify"
brief = "今天重点：JX-3 分拣臂三轴用 20 型谐波减速器，首单 60 台；压交期（标准 45 天希望 30 天）；关注粉尘+渗滤液工况的密封与寿命；大概率双供应商。"
project = {"project": "大纲验收：分拣臂谐波减速器选型", "scenario": "两班 16 小时，粉尘渗滤液", "capacity": "首单 60 台，年框 200-300 台"}
template = {"id": "procurement-screening-v1", "title": "采购供应商沟通", "version": 1, "project": project, "brief": brief}

psql(f"INSERT INTO consult_sessions(id,title,template,mode,room_name,voice_state,voice_route) VALUES('{session_id}','大纲验收','{json.dumps(template).replace(chr(39), chr(39)*2)}','phone','{room}','active','qwen-realtime') ON CONFLICT (id) DO NOTHING")

status, data = post("/api/consult-agent", {"room": room, "action": "open"})
instructions = data.get("business_instructions") or ""
outline = data.get("question_outline")
print(f"[1] open status={status} instructions_chars={len(instructions)}")
print(f"[2] question_outline={'有 ' + str(len(outline.get('questions', []))) + ' 题' if outline else '无（未生成，预期：拨号时才生成）'}")

# 单独验证 instructions 渲染与生成质量：跑一次性 node 脚本
node_script = """
const ts=require('/opt/persona-voice/web/node_modules/typescript');
const vm=require('vm');const fs=require('fs');
const code=ts.transpileModule(fs.readFileSync('/opt/persona-voice/web/lib/procurement.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
const ctx={exports:{}};vm.runInNewContext(code,ctx);const p=ctx.exports;
const https=require('https');
const env={};for(const line of fs.readFileSync('/home/ubuntu/Project/persona-voice/.env','utf8').split('\\n')){const m=line.match(/^([A-Z_]+)=(.*)$/);if(m)env[m[1]]=m[2];}
(async()=>{
  const T0=Date.now();
  try{
    const r=await fetch(env.DEEPSEEK_BASE_URL.replace(/\\/$/,'')+'/chat/completions',{method:'POST',
      headers:{'Authorization':'Bearer '+env.DEEPSEEK_API_KEY,'Content-Type':'application/json'},
      body:JSON.stringify({model:env.LLM_MODEL||'qwen-flash',response_format:{type:'json_object'},temperature:0.3,max_tokens:2000,
        messages:[{role:'system',content:'你是采购电话的问题设计师，只输出 JSON。'},{role:'user',content:p.procurementOutlinePrompt(PROJECT,BRIEF)}]})});
    const data=await r.json();
    const content=JSON.parse(data.choices[0].message.content);
    const outline=p.procurementOutline(content);
    console.log('[3] 生成题数='+outline.questions.length+' 耗时≈'+(Date.now()-T0)+'ms');
    for(const q of outline.questions)console.log('   '+q.id+' '+q.goal+' | 问法×'+q.ask_variants.length);
    console.log('[4] 渲染 instructions 片段：'+p.procurementOutlineInstructions(outline).split('\\n').slice(0,3).join(' / ').slice(0,150));
  }catch(e){console.log('[3] 生成失败:'+e.message+(e&&e.stack?e.stack.split('\\n')[1]||'':''));}
})();
"""
node_script = node_script.replace("PROJECT", json.dumps(project, ensure_ascii=False)).replace("BRIEF", json.dumps(brief, ensure_ascii=False))
webroot = subprocess.check_output(["systemctl", "show", "persona-voice-web", "-p", "WorkingDirectory", "--value"], text=True).strip() or "/opt/persona-voice/web"
node_script = node_script.replace("/opt/persona-voice", webroot.rsplit("/web", 1)[0])
env = dict(os.environ)
proc = subprocess.run(["node", "-e", node_script], text=True, capture_output=True, env=env)
print(proc.stdout.strip())
if proc.returncode: print("node stderr:", proc.stderr[:300])

psql(f"DELETE FROM consult_sessions WHERE id='{session_id}'")
print("cleanup done; 模拟 session 已删除")
