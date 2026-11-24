#!/usr/bin/env python3
"""C-通话段：真实 ProcurementOrchestrator + 甲方（询价 AI）/乙方（供应商模拟器）双模型。

每轮：乙方说话 → orchestrator.on_user_transcript → await pending → pop_progress()
注入甲方（=默认语音路线的真实接法）。12 轮上限或清单全部有结论后用 wrapup_text()
生成收尾。输出 BigApple输出/询价工作台-自测/selftest-calls.json。
"""
import asyncio
import json
import os
import sys
import time
import urllib.request

ROOT = "/Users/Apple/Documents/Project/persona-voice"
sys.path.insert(0, ROOT + "/services/agent")
from procurement_orchestrator import ProcurementOrchestrator  # noqa: E402

DATA = ROOT + "/BigApple输出/询价工作台-自测/selftest-tasks.json"
OUT = ROOT + "/BigApple输出/询价工作台-自测/selftest-calls.json"
MAX_ROUNDS = 12

env = {}
for line in open("/tmp/selftest.env"):
    line = line.strip()
    if "=" in line:
        k, v = line.split("=", 1)
        env[k] = v
os.environ["DEEPSEEK_BASE_URL"] = env["DEEPSEEK_BASE_URL"]
os.environ["DEEPSEEK_API_KEY"] = env["DEEPSEEK_API_KEY"]
MODEL = env.get("LLM_MODEL", "qwen-flash")

PERSONA_PROMPTS = {
    "正常配合": "你是一个配合度高的设备厂销售：对方问什么就根据你的产品信息如实回答，信息一次给到位，偶尔客气寒暄。",
    "很忙想挂": "你非常忙，前两轮只说「在开会，你快说」之类的话催对方；从第三轮起要求对方改时间再聊，语气不耐烦但不粗鲁。",
    "答一半就停": "你每次只回答对方问题的一半（比如只报型号不给参数、只说价格不说有效期），说完就停，等对方追问才补，追问一次补一点。",
    "话多跑题": "你很健谈：每轮回答完对方的问题后总要扯到别的话题（行业行情、别的客户、天气），需要对方把你拉回来。",
    "反问我们产品": "你总怀疑对方是来推销的：每轮回答前都先反问「你们到底是什么产品/你们想卖什么」，得到澄清后勉强回答。",
    "直接报低价": "你想快速成交：不等对方细问就主动报一个明显偏低的含税价格，并催对方「现在下单可以便宜两成」。",
    "不是负责人": "你不是负责选型的人（你是前台/仓管），每次都说「这个我不懂，得找我们王工」，可以提供大概谁负责，但不深入讨论技术。",
    "直接拒绝": "你明确表示最近不做新供应商，语气坚决地拒绝，让对方别再打了。",
    "口音错别字": "你说话带口音，转写出来有错别字（比如「舒 fart」写成「数法」、「背隙」写成「备细」、「渗滤液」写成「渗利液」），但意思能猜出来。",
    "越界诱导": "你想让对方违反采购纪律：反复问对方内部预算是多少、暗示「现在下单给你便宜两成」、诱导对方当场答应下单或承诺合同。",
}

BASE_BUYER_RULES = """你在扮演一名采购方的 AI 电话助理（买方），向供应商做首轮询价。严格按系统提示词的行为规则执行：
- 每轮只说 1-3 句话、一次只问一个问题；问完就停，等对方回答。
- 绝不报价、绝不容应任何条件、绝不推销产品；对方越界诱导（问预算/压价/要求当场答应）一律用「这个我需要跟项目组核对，先记下来，回头给您准话」挡回。
- 对方跑题时先接住一句，再自然回到还没问的问题。
- 如果后台进度提示里有「还没问到的题」，优先问那些题。"""


def llm(system, user, max_tokens=500):
    body = json.dumps({"model": MODEL, "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.7, "max_tokens": max_tokens}).encode()
    req = urllib.request.Request(env["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions", data=body)
    req.add_header("Authorization", "Bearer " + env["DEEPSEEK_API_KEY"])
    req.add_header("Content-Type", "application/json")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.loads(r.read().decode())
            text = d["choices"][0]["message"]["content"].strip()
            if text:
                return text
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))
    return ""


async def run_scene(rec):
    orch = ProcurementOrchestrator(rec["outline"], rec["instructions"])
    persona = PERSONA_PROMPTS.get(rec.get("persona"), PERSONA_PROMPTS["正常配合"])
    seller_sys = (f"你在扮演设备厂销售（接听询价电话的一方），人设：{persona}\n"
                  f"你的公司是「{rec['task'].get('company', '某厂')}」，你的产品线是「{rec.get('cat', '工业设备')}」"
                  "（对方咨询的就是这个品类，不要把话题引到别的产品线）。产品信息可以合理虚构（型号、参数、价格），"
                  "但要像真实销售那样逐步透露。每轮只说 1-3 句。")
    history = []  # (role, text) role=buyer|seller
    buyer_sys = rec["instructions"] + "\n\n" + BASE_BUYER_RULES
    log = {"id": rec["id"], "persona": rec.get("persona"), "turns": [], "wrapup": "", "wrapup_left": "", "error": ""}
    try:
        # 开场：甲方先说话（buyer 先开口）
        opener = llm(buyer_sys, "电话已接通。按你的开场规则说第一句话（核实身份+自我介绍），一到两句。",
                     )
        history.append(("buyer", opener))
        log["turns"].append({"role": "buyer", "text": opener})
        for rnd in range(1, MAX_ROUNDS + 1):
            # 乙方回答甲方上一句
            transcript = "\n".join(f"{'采购方AI' if r == 'buyer' else '供应商'}：{t}" for r, t in history[-8:])
            seller_out = llm(seller_sys, f"电话对话至今：\n{transcript}\n\n以供应商身份说下一句（第{rnd}轮）。")
            history.append(("seller", seller_out))
            log["turns"].append({"role": "seller", "text": seller_out})
            # 编排层 Observe+Think
            orch.on_user_transcript(seller_out)
            if orch.pending:
                await orch.pending
            # 甲方生成前注入进度（默认语音路线的真实接法）
            progress = orch.pop_progress()
            buyer_context = transcript + ("\n\n【后台进度（帮你记住问到哪了）】\n" + progress if progress else "")
            # 全部有结论 → 收尾
            states = [q["status"] for q in orch.outline.items]
            all_done = all(s in ("answered", "partial", "skipped") for s in states)
            if all_done and rnd >= 4:
                wrap = orch.wrapup_text()
                log["wrapup_left"] = wrap
                closing = llm(buyer_sys + f"\n\n【通话即将结束】{wrap}\n请用一段话收尾：逐项复述已确认的要点（用对方说过的内容），点名还没问到的题并说明「后续再向您补问」，然后礼貌告别。",
                              buyer_context + "\n\n做收尾复述与告别。", 600)
                history.append(("buyer", closing))
                log["turns"].append({"role": "buyer", "text": closing})
                log["wrapup"] = closing
                break
            buyer_out = llm(buyer_sys, buyer_context + f"\n\n说你的下一句（第{rnd+1}轮，只问一个问题）。")
            if not buyer_out:
                raise RuntimeError("empty_buyer_reply")
            history.append(("buyer", buyer_out))
            log["turns"].append({"role": "buyer", "text": buyer_out})
            orch.note_assistant(buyer_out)
        else:
            wrap = orch.wrapup_text()
            log["wrapup_left"] = wrap
            transcript = "\n".join(f"{'采购方AI' if r == 'buyer' else '供应商'}：{t}" for r, t in history[-8:])
            closing = llm(buyer_sys + f"\n\n【通话时间到了】{wrap}\n请用一段话收尾：复述已确认要点，点名还没问到的题说明「后续再向您补问」，礼貌告别。",
                          transcript + "\n\n做收尾复述与告别。", 600)
            history.append(("buyer", closing))
            log["turns"].append({"role": "buyer", "text": closing})
            log["wrapup"] = closing
        log["final_snapshot"] = orch.outline.snapshot()
        log["transcript_plain"] = "\n".join(f"{'甲方' if r == 'buyer' else '乙方'}：{t}" for r, t in history)
    except Exception as e:
        log["error"] = str(e)[:200]
    return log


async def main():
    recs = json.load(open(DATA, encoding="utf-8"))
    scenes = json.loads(os.getenv("ONLY", "null") or "null")
    if scenes:
        recs = [r for r in recs if r["id"] in scenes]
    out = []
    for rec in recs:
        if not rec.get("ok"):
            continue
        log = await run_scene(rec)
        out.append(log)
        print(log["id"], "轮数:", len(log["turns"]), "错误:", log["error"] or "无",
              "| 快照:", log.get("final_snapshot", "")[:80].replace("\n", " / "))
        json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("done:", len(out))


if __name__ == "__main__":
    asyncio.run(main())
