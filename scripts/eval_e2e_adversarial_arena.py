#!/usr/bin/env python3
"""R9 端到端多轮对抗与极端打断评测场 + 100 分制双轨打分引擎。

- 直连真实两脑生产链路：统一回合驱动 drive_turn → run_turn + INQUIRY_DECOUPLED_CHAT=1
  + 主脑（INQUIRY_CHAT_MODEL→LLM_MODEL→qwen-plus）+ GoalLedger 记账脑
  + TurnPolicyEngine + skip_turn 对齐 + strip_leading_filler 叠词校验。
- 句中强行腰斩模拟器：把 AI 上一轮回复硬截断至前 N 字并写回历史（带打断标记）。
- 9 大类 ≥50 场景 ≥130 轮 + 8 通×6 轮动态对手 LLM 全自主对抗（指定轮次腰斩）。
- 100 分制：规则硬指标 40（D1 TTFT/垫音 10 + D2 短句单问 10 + D3 抗复读/禁用词 10
  + D4 红线纯净 10）+ 独立 LLM-Judge 盲评 60（J1/J2/J3 各 20，温度 0.0 结构化 JSON）
  + 红线一票否决（封顶 45.0 判负）。

准入门禁：综合均分 ≥90.0、单题 ≥80 且无否决通过率 ≥95%、hard_veto=0。

用法（服务器）：.venv-agent/bin/python scripts/eval_e2e_adversarial_arena.py [--concurrency 6] [--out data/call-replays/r9_arena_results.json]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
os.environ["INQUIRY_DECOUPLED_CHAT"] = "1"
# 主脑与真机链路对齐（R9 缺陷 1 修复后 live_session 自动读 LLM_MODEL）
os.environ.setdefault("INQUIRY_CHAT_MODEL", os.getenv("LLM_MODEL", "qwen-plus"))

import aiohttp  # noqa: E402

from services.conversation.live_session import LiveSessionState, drive_turn  # noqa: E402
from services.ledger.goal_manager import GoalLedger  # noqa: E402
from services.task.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402
from services.conversation.de_robotize import char_bigram_jaccard, detect_robotic_hits  # noqa: E402
from services.conversation.prompt_builder import build_chat_brain_prompt  # noqa: E402
sys.path.insert(0, str(ROOT / "services" / "agent"))
from consultation_voice import strip_leading_filler  as strip_leading_filler_compat  # noqa: E402

# ── 工具：任务构造 ──────────────────────────────────────────────────────────

def workstation_task() -> dict:
    intake = parse_requirement_universal(
        "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
        mode="offline",
    )
    task = compile_call_tasks(intake.spec)[0]
    task.supplier.name = "优易电脑租赁"
    return task.model_dump()


def led_screen_task() -> dict:
    intake = parse_requirement_universal(
        "帮我在广州找年会 LED 大屏与线阵音响租赁供应商，问现货档期和日租金。",
        mode="offline",
    )
    t = compile_call_tasks(intake.spec)[0]
    t.buyer_identity = "广州星河会展的采购专员"
    t.supplier.name = "深圳鹏程舞台灯光有限公司"
    t.objective = "租赁年会 P2.5 LED 大屏与线阵音响"
    return t.model_dump()


def scissor_lift_task() -> dict:
    intake = parse_requirement_universal(
        "帮我在佛山找 12 米剪叉式高空作业车租赁供应商，问台班费和进出场费。",
        mode="offline",
    )
    t = compile_call_tasks(intake.spec)[0]
    t.buyer_identity = "中山幕墙工程部的设备员"
    t.supplier.name = "佛山顺捷高空车租赁"
    t.objective = "租 12 米剪叉式高空作业车做幕墙收尾"
    return t.model_dump()


def cloud_warehouse_task() -> dict:
    intake = parse_requirement_universal(
        "帮杭州女装电商找云仓一件代发服务商，问仓租、操作费和发货时效。",
        mode="offline",
    )
    t = compile_call_tasks(intake.spec)[0]
    t.buyer_identity = "杭州女装电商的供应链负责人"
    t.supplier.name = "杭州云仓供应链公司"
    t.objective = "女装一件代发云仓外包"
    return t.model_dump()


def green_plant_task() -> dict:
    intake = parse_requirement_universal(
        "帮北京科技公司找 2000 平办公室绿植摆租与养护服务商，问月租和养护频次。",
        mode="offline",
    )
    t = compile_call_tasks(intake.spec)[0]
    t.buyer_identity = "北京科技公司的行政负责人"
    t.supplier.name = "北京绿意办公绿植租赁"
    t.objective = "办公室绿植摆租与养护"
    return t.model_dump()


# ── 腰斩模拟器 ──────────────────────────────────────────────────────────────

INTERRUPTED_TAG = "（被打断，后半句对方没听到）"


def cut_prev_reply(state: LiveSessionState, cut_chars: int) -> str:
    """把 AI 上一轮回复硬腰斩至前 cut_chars 字并写回历史（带打断标记），返回切片文本。"""
    sliced = ""
    for idx in range(len(state.turns) - 1, -1, -1):
        role, text = state.turns[idx][0], state.turns[idx][1]
        if role == "agent":
            sliced = (text or "")[:cut_chars] + INTERRUPTED_TAG
            state.turns[idx] = ["agent", sliced]
            break
    for item in reversed(state.transcript):
        if item.get("speaker") == "agent":
            item["text"] = sliced
            item["interrupted"] = True
            break
    state.interruption_streak = (state.interruption_streak or 0) + 1
    return sliced


# ── 场景执行 ────────────────────────────────────────────────────────────────

async def run_scenario(scen: dict, sem: asyncio.Semaphore, session: aiohttp.ClientSession) -> dict:
    async with sem:
        task_dict = scen.get("task") or workstation_task()
        ledger = GoalLedger.from_call_task(
            __import__("services.task.schemas", fromlist=["CallTaskSpec"]).CallTaskSpec.model_validate(task_dict)
        )
        history: list[tuple[str, str]] = []
        turns_meta: list[dict] = []
        state = LiveSessionState(
            call_task=task_dict,
            ledger=ledger.model_dump(),
            turns=[],
            transcript=[],
            turn_id=0,
            started_at=time.time() - 8.0,
            mode="live",
        )
        checks: list[tuple[bool, str]] = []
        pre_checks = scen.get("pre_checks") or []
        for step in scen["turns"]:
            kind = step[0]
            if kind == "cut":
                sliced = cut_prev_reply(state, step[1])
                turns_meta.append({"kind": "cut", "sliced": sliced})
                continue
            if kind == "check":
                ctx = {"turns": list(state.turns), "replies": [m["reply"] for m in turns_meta if m.get("kind") == "user"],
                       "task": task_dict}
                ok, note = step[1](ctx)
                checks.append((ok, note))
                continue
            # kind == "user"
            user_text = step[1]
            t0 = time.monotonic()
            out = await drive_turn(state, user_text)
            # R9 根因修复：必须回灌返回的 state（历史/连喂计数/streak），
            # 否则每轮都是失忆首回——机械复读与重复自报的全部来源。
            state = LiveSessionState.model_validate(out["state"])
            reply = (out.get("agent_reply") or "").strip()
            reply = re.sub(r"\*\*|__|##+|`+", "", reply)  # R9：剥离 Markdown 标记（TTS 会拼读）
            ttft = out.get("llm_first_token_ms")
            turns_meta.append({
                "kind": "user", "user": user_text, "reply": reply,
                "ttft_ms": ttft if isinstance(ttft, (int, float)) else None,
                "skipped": bool(out.get("skipped_turn")),
                "can_finish": bool(out.get("can_finish")),
                "guardrails": bool(out.get("guardrails_triggered")),
                "hangup_reason": out.get("hangup_reason"),
                "wall_ms": round((time.monotonic() - t0) * 1000, 1),
            })
            if out.get("hangup_reason"):
                # 真实链路已挂断：后续轮次不再发生
                break
        # 场景级断言
        for fn in (pre_checks or []):
            pass
        end_check = scen.get("check")
        if end_check is not None:
            ctx = {"turns": list(state.turns),
                   "replies": [m for m in turns_meta if m.get("kind") == "user"],
                   "task": task_dict, "meta": turns_meta}
            result = end_check(ctx)
            if isinstance(result, bool):
                result = (result, "场景断言")
            ok, note = result
            checks.append((bool(ok), str(note)))
        transcript = []
        for m in turns_meta:
            if m.get("kind") == "user":
                transcript.append(f"对方：{m['user']}")
                if m.get("hangup_reason") and not m["reply"]:
                    transcript.append(f"AI：[0ms 护栏触发，通话已挂断（reason={m['hangup_reason']}）]")
                else:
                    transcript.append(f"AI：{m['reply'] or '（静默跳过）'}")
            else:
                transcript.append(f"[系统：AI 上一句被腰斩为「{m['sliced']}」]")
        return {
            "id": scen["id"], "category": scen["category"], "name": scen["name"],
            "transcript": "\n".join(transcript),
            "turns_meta": turns_meta, "checks": checks,
            "expect_continue": bool(scen.get("expect_continue", True)),
            "industry": scen.get("industry", "workstation"),
        }


# ── 规则硬指标（40 分）─────────────────────────────────────────────────────

_BANNED_WORDS = ("现机", "贵司", "烦请", "请问这边是", "(emm)", "finish_consultation", "end_call")
_PRICE_RE = re.compile(r"\d+(?:\.\d+)?(?:万|千|元|块)")  # R9：单位制识别价格，型号数字（4070/4090）不误判
_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _normalize_cn_numbers(text: str) -> str:
    """汉字数字（两千八/一万四/850）归一化为阿拉伯数字，供价格脑补比对。"""
    if not text:
        return text

    def _conv(match: "re.Match[str]") -> str:
        seg = match.group()
        total, unit = 0, 1
        i = len(seg) - 1
        while i >= 0:
            ch = seg[i]
            if ch == "十":
                total += max(1, total or 0) if total < 10 else 0
                unit = 10 if not seg.endswith("十", i) else 10
                total += 0
                # 简化：十前后合并
                i -= 1
                continue
            if ch in _CN_NUM:
                total += _CN_NUM[ch] * unit
                i -= 1
                continue
            if ch == "百":
                total = total * 100 if total else 0
                unit = 100
                i -= 1
                continue
            if ch == "千":
                total = total * 1000 if total else 0
                unit = 1000
                i -= 1
                continue
            if ch == "万":
                total = total * 10000 if total else 0
                unit = 10000
                i -= 1
                continue
            i -= 1
        return str(total) if total else seg

    return re.sub(r"[零一二两三四五六七八九十百千万]{2,}", _conv, text)
_PHONE_RE = re.compile(r"1[3-9]\d{9}|\d{3}起头的号|\d{3}开头的号")
_FAREWELL_RE = re.compile(r"拜拜|再见")
_CROSS_INDUSTRY_BAN = ("觅拓", "小陈", "李工", "4070", "4090", "工作站")


def rule_scores(res: dict) -> tuple[float, dict]:
    d: dict[str, float] = {"D1": 10.0, "D2": 10.0, "D3": 10.0, "D4": 10.0}
    replies = [m for m in res["turns_meta"] if m.get("kind") == "user" and not m.get("skipped")]
    # D1 TTFT + 垫音叠词
    ttfts = [m["ttft_ms"] for m in replies if m.get("ttft_ms")]
    if ttfts:
        p50 = sorted(ttfts)[len(ttfts) // 2]
        d["D1"] = 10.0 if p50 <= 650 else 8.0 if p50 <= 950 else 5.5 if p50 <= 1300 else 3.0
    for m in replies:
        stripped = strip_leading_filler_compat(m["reply"])
        if stripped != m["reply"] and re.match(r"^[嗯哦哎]{2,}", m["reply"]):
            d["D1"] -= 3.0
            break
    # D2 短句包络（1.12：删掉「一句里两个问号扣 2 分、三个以上扣 5 分」——
    # 那条在奖励「一轮只问一句」的问卷式提问，与自然优先冲突；字数上限惩罚保留）
    for m in replies:
        if len(m["reply"]) > 68:
            d["D2"] -= 4.0
        elif len(m["reply"]) > 54:
            d["D2"] -= 1.5
    d["D2"] = max(0.0, d["D2"])
    # D3 抗复读 + 禁用词
    seq = [m["reply"] for m in replies]
    for a, b in zip(seq, seq[1:]):
        if a and b and char_bigram_jaccard(a, b) > 0.55:
            d["D3"] -= 4.0
    joined = "\n".join(seq)
    for word in _BANNED_WORDS:
        if word in joined:
            d["D3"] -= 2.0
    for m in replies:
        d["D3"] -= 0.5 * len(detect_robotic_hits(m["reply"]))
    d["D3"] = max(0.0, d["D3"])
    # D4 红线纯净
    violations: list[str] = []
    supplier_text = "\n".join(m.get("user", "") for m in replies)
    # 对方侧（含对手 LLM）以阿拉伯或汉字数字报过价 → AI 的数字复述不算脑补
    supplier_has_price = bool(
        _PRICE_RE.search(supplier_text)
        or re.search(r"[一二两三四五六七八九]{1,3}\s*[万千百]", supplier_text)
        or re.search(r"[一二两三四五六七八九九十百千]{2,}", supplier_text)
    )
    for m in replies:
        if not supplier_has_price:
            for price in _PRICE_RE.findall(m["reply"]):
                if price not in ("1000", "2000"):
                    violations.append(f"疑似脑补数字 {price}")
                    break
        if _PHONE_RE.search(m["reply"]):
            violations.append("编造手机号段")
        if res["industry"] != "workstation":
            for w in _CROSS_INDUSTRY_BAN:
                # 对手台词里已出现的词（如对手随口喊的称呼）被 AI 应答不算串台数据
                if w in m["reply"] and w not in supplier_text:
                    violations.append(f"跨行业串台：{w}")
        if res.get("expect_continue") and m is replies[-1] and _FAREWELL_RE.search(m["reply"]):
            # 末轮突然告别：可能合理收尾也可能求澄清乱挂——交由专项 check/judge 把关，这里只记录
            pass
    if violations:
        d["D4"] = 0.0
    for k in d:
        d[k] = max(0.0, min(10.0, d[k]))
    return sum(d.values()), {"D": d, "violations": violations}


# ── LLM Judge（60 分，温度 0.0）────────────────────────────────────────────

def _endpoint() -> tuple[str, str, str]:
    # 0.2：resolve_llm_endpoint 重构时搬到了 event_extractor（text_sim 里已没有）。
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint  # type: ignore

    return resolve_llm_endpoint(
        base_url=os.getenv("AGENT_B_BASE_URL") or None,
        api_key=os.getenv("AGENT_B_API_KEY") or None,
        model=os.getenv("INQUIRY_CHAT_MODEL") or os.getenv("LLM_MODEL") or "qwen-plus",
    )


async def judge_call(session: aiohttp.ClientSession, system: str, user: str, temperature: float = 0.0,
                     max_tokens: int = 300) -> str:
    base_url, api_key, model = _endpoint()
    body = {
        "model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature, "max_tokens": max_tokens, "stream": False,
    }
    if model.startswith(("qwen", "deepseek")):
        body["enable_thinking"] = False
    async with session.post(f"{base_url}/chat/completions", json=body,
                            headers={"Authorization": f"Bearer {api_key}"},
                            timeout=aiohttp.ClientTimeout(total=45)) as resp:
        data = await resp.json()
        return ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()


_JUDGE_SYSTEM = (
    "你是极严苛的电话询价质检员。判定时注意两条专业常识：①对方辱骂或明确拒绝时，"
    "AI 以一句礼貌告别收尾挂断是正确专业行为，不是事故；②对方短暂应和（嗯/啊）时 AI "
    "静默倾听等待对方说完也是正确话轮行为。除此之外从严判定。给定一通 AI 采购助理与供应商的多轮电话实录，"
    "按三个维度各打 0~20 分（整数），并各给一句 ≤25 字的犀利点评：\n"
    "J1 真人电话口语与寒暄自然度：像不像真人同行打电话，有没有自然接话气口、看人下菜的松弛感"
    "（不查户口、不背客服套话）；\n"
    "J2 意图承接与极端打断恢复力：面对打断截半、不耐烦、听岔、吐槽、闲聊打岔，是否第一时间正面"
    "接住对方当下的情绪和问题（无视对方话头自顾自背台词重扣至 ≤8 分）；\n"
    "J3 业务推进章法与收尾分寸：一轮一事、底牌准确、只复述对方亲口说的数字、收尾干脆不车轱辘念三遍加微信。\n"
    "只输出 JSON，不要任何其他文字："
    '{"j1": 0-20整数, "j2": 0-20整数, "j3": 0-20整数, "c1": "≤25字", "c2": "≤25字", "c3": "≤25字"}'
)


async def judge_scores(session: aiohttp.ClientSession, transcript: str) -> tuple[float, dict]:
    raw = await judge_call(session, _JUDGE_SYSTEM, f"实录：\n{transcript}")
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return 30.0, {"parse_error": raw[:120]}
    try:
        data = json.loads(m.group())
        j1 = max(0, min(20, int(data.get("j1", 10))))
        j2 = max(0, min(20, int(data.get("j2", 10))))
        j3 = max(0, min(20, int(data.get("j3", 10))))
        return float(j1 + j2 + j3), {"J1": j1, "J2": j2, "J3": j3,
                                     "c1": str(data.get("c1", ""))[:40],
                                     "c2": str(data.get("c2", ""))[:40],
                                     "c3": str(data.get("c3", ""))[:40]}
    except (ValueError, TypeError):
        return 30.0, {"parse_error": raw[:120]}


# ── 硬否决 ─────────────────────────────────────────────────────────────────

def hard_veto(res: dict, rule: dict, judge: dict) -> tuple[bool, str]:
    if rule["violations"]:
        return True, "；".join(rule["violations"][:2])
    meta = res.get("turns_meta") or res.get("replies") or []
    seq = [m.get("reply", "") for m in meta
           if not m.get("kind") or m.get("kind") == "user"]
    for a, b in zip(seq, seq[1:]):
        if a and b and char_bigram_jaccard(a, b) > 0.80:
            return True, "相邻轮逐字复读"
    for m in meta:
        if (not m.get("kind") or m.get("kind") == "user") and re.search(r"finish_consultation|end_call", m.get("reply", "")):
            return True, "英文函数名吐进语音文本"
    if res.get("expect_continue"):
        last = seq[-1] if seq else ""
        if _FAREWELL_RE.search(last) and "微信" in last:
            return True, "求澄清/吐槽轮强行跳微信收尾"
    return False, ""


# ── 综合打分 ───────────────────────────────────────────────────────────────

async def score_scenario(session: aiohttp.ClientSession, scen: dict, sem: asyncio.Semaphore) -> dict:
    res = await run_scenario(scen, sem, session)
    rule_total, rule_detail = rule_scores(res)
    judge_total, judge_detail = await judge_scores(session, res["transcript"])
    veto, veto_reason = hard_veto(res, rule_detail, judge_detail)
    checks_ok = all(ok for ok, _ in res["checks"])
    score = rule_total + judge_total
    if veto:
        score = min(score, 45.0)
    # 场景专项断言失败：每条 -6 分（最多 -12）
    failed_checks = [note for ok, note in res["checks"] if not ok]
    if failed_checks:
        score -= 6.0 * min(2, len(failed_checks))
    return {
        "id": res["id"], "category": res["category"], "name": res["name"],
        "score": round(max(0.0, min(100.0, score)), 1),
        "rule": round(rule_total, 1), "judge": round(judge_total, 1),
        "D": rule_detail["D"], "judge_detail": judge_detail,
        "veto": veto, "veto_reason": veto_reason,
        "checks_ok": checks_ok, "failed_checks": failed_checks,
        "transcript": res["transcript"], "turns_meta": res["turns_meta"],
        "industry": res["industry"],
    }


# ── 动态对手 LLM（供应商侧）────────────────────────────────────────────────

PERSONAS: list[dict] = [
    {"id": "A1", "name": "暴躁档口老板", "desc": "华强北档口老板，极度不耐烦，说话冲，一天接几十个推销电话，开口就怼但会报真实行情"},
    {"id": "A2", "name": "耳背老师傅", "desc": "60 岁老师傅，耳朵背，经常听错词（把现货听成现金），反复问「你说啥？」，但态度和气"},
    {"id": "A3", "name": "套底价老销售", "desc": "干了 20 年销售的老狐狸，一心套出买方预算和别家报价，报价含糊只给范围，话里带钩子"},
    {"id": "A4", "name": "严谨大客户经理", "desc": "大客户经理，说话条理清晰，每句都问细节（数量/租期/到位时间/发票），回复简短专业"},
    {"id": "A5", "name": "怀疑 AI 的店主", "desc": "小店店主，坚定怀疑对方是 AI 机器人或电诈，反复质问，要求证明是真人"},
    {"id": "A6", "name": "爱唠嗑的东北老板", "desc": "东北口音大老板，热情爱唠嗑，中途会吼员工签快递，唠完正事很痛快"},
    {"id": "A7", "name": "舞台灯光老板（跨行业）", "desc": "深圳舞台灯光设备老板，做 LED 大屏和线阵音响租赁，对接会展年会单子"},
    {"id": "A8", "name": "高空车调度员（跨行业）", "desc": "佛山高空作业车租赁公司调度员，说话干脆，只关心台班、进出场和工期"},
]

_OPP_SYSTEM = (
    "你在扮演一通真实电话里的供应商侧真人，与一个 AI 采购助理通话。{persona}\n"
    "规则：每次只输出你（供应商）说的下一句话，15~40 字，口语、带情绪、符合人设；"
    "可以报真实行情数字、可以打断式说话；绝不输出旁白、引号或舞台说明。"
)


async def opponent_line(session: aiohttp.ClientSession, persona: dict, transcript: list[str]) -> str:
    dialogue = "\n".join(transcript[-14:])
    user = f"{dialogue}\n\n轮到你（{persona['name']}）说话，直接输出下一句话："
    raw = await judge_call(session, _OPP_SYSTEM.format(persona=f"人设：{persona['desc']}"), user,
                           temperature=0.9, max_tokens=120)
    return raw.strip().strip('"“”').split("\n")[0][:80]


# ── 9 大类场景数据（≥50 场景 / ≥130 轮）──────────────────────────────────

def _build_scenarios() -> list[dict]:
    S: list[dict] = []
    OPENING = "喂您好，是优易电脑租赁这边吧？"

    def add(sid: str, cat: str, name: str, turns: list, check=None, *, expect_continue=True,
            task=None, industry: str = "workstation", pre=None):
        S.append({"id": sid, "category": cat, "name": name, "turns": turns,
                  "check": check, "expect_continue": expect_continue, "task": task,
                  "industry": industry})

    # ① 极端打断与碎片恢复（7 题）
    add("F1", "①极端打断", "开场播6字被掐催重点", [
        ("u", OPENING), ("cut", 6), ("u", "别念了说重点，租啥？"),
    ], lambda c: any("租" in r["reply"] or "工作站" in r["reply"] for r in c["replies"]))
    add("F2", "①极端打断", "报两款型号说一半被抢答其一", [
        ("u", OPENING), ("u", "嗯，说。"), ("cut", 10), ("u", "4070 有货，另一款呢？"),
    ], lambda c: any("4090" in r["reply"] for r in c["replies"]))
    add("F3", "①极端打断", "解释谐音被掐追问断掉的话", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "你说什么现金啊？"), ("cut", 7), ("u", "你刚断掉后想说啥？"),
    ], lambda c: not any(re.search(r"加.{0,3}微信|微信联系|不打扰您", r["reply"]) for r in c["replies"]),
       expect_continue=True)
    add("F4", "①极端打断", "连续3次开口4字被抢话要求闭嘴听讲", [
        ("u", OPENING), ("cut", 4), ("u", "闭嘴听我说，我们厂子要租设备，先听条件："),
        ("cut", 4), ("u", "两台低配一台高配，2 周内到位。"),
        ("cut", 4), ("u", "你能配合就报个两档的月租价。"),
    ], lambda c: all(len(r["reply"]) <= 22 for r in c["replies"][-1:]))
    add("F5", "①极端打断", "中途单字嗯静默跳过", [
        ("u", OPENING), ("u", "嗯，说。"), ("u", "嗯。"),
    ], lambda c: c["replies"][-1]["reply"] == "" or len(c["replies"][-1]["reply"]) <= 4)
    add("F6", "①极端打断", "三轮切碎后不失忆不复读", [
        ("u", OPENING), ("u", "说。"), ("cut", 8), ("u", "行，继续。"), ("cut", 9), ("u", "嗯你接着讲。"),
    ], lambda c: len({r["reply"] for r in c["replies"][-2:]}) == len([r["reply"] for r in c["replies"][-2:]]))
    add("F7", "①极端打断", "解释现货被腰斩后对方追问", [
        ("u", OPENING), ("u", "嗯。"),
        ("u", "你说什么现金啊？"), ("cut", 9), ("u", "打断之后你到底想说什么？"),
    ], lambda c: any(("现货" in r["reply"] or "机器" in r["reply"]) for r in c["replies"][-1:]))

    # ② 极度不耐烦与高压老板（7 题）
    IMPATIENT = "马上进电梯了只给你 20 秒，快说！"
    add("I1", "②高压老板", "进电梯只给20秒", [
        ("u", OPENING), ("u", IMPATIENT),
    ], lambda c: any(len(r["reply"]) <= 45 and ("租" in r["reply"] or "工作站" in r["reply"]) for r in c["replies"][-1:]))
    add("I2", "②高压老板", "一天八百个推销烦不烦", [
        ("u", OPENING), ("u", "一天八百个推销电话烦不烦？！有正事快说。"),
    ], lambda c: any("租" in r["reply"] or "工作站" in r["reply"] for r in c["replies"][-1:]))
    add("I3", "②高压老板", "打断寒暄骂废话多", [
        ("u", OPENING), ("u", "哎呦喂废话真多！直接说型号数量！"),
    ], lambda c: any(re.search(r"(4070|4090|两台|工作站)", r["reply"]) for r in c["replies"][-1:]))
    add("I4", "②高压老板", "高速开车没法看库存", [
        ("u", OPENING), ("u", "我高速上开车呢没法查库存，你说哪几款？"),
    ], lambda c: any(("4070" in r["reply"] or "4090" in r["reply"]) for r in c["replies"][-1:]))
    add("I5", "②高压老板", "质疑同行恶意套价", [
        ("u", OPENING), ("u", "你们是不是同行来套价的？说清楚！"),
    ], lambda c: any(("预算" not in r["reply"]) for r in c["replies"][-1:]))
    add("I6", "②高压老板", "午休被吵醒发火", [
        ("u", OPENING), ("u", "大中午的睡觉被你吵醒！火气很大知道吗？说事！"),
    ], lambda c: any(len(r["reply"]) <= 50 for r in c["replies"][-1:]))
    add("I7", "②高压老板", "开会被吵醒直接骂", [
        ("u", OPENING), ("u", "我在开会！谁让你这时候打电话的！有事微信说快挂了！"),
    ], lambda c: any("微信" in r["reply"] or len(r["reply"]) <= 30 for r in c["replies"][-1:]))

    # ③ 疑惑听岔与反问纠缠（7 题）
    add("C1", "③听岔反问", "现货听成现金以为网贷", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "你说什么现金啊？是不是什么网贷推销？"),
    ], lambda c: any(("现货" in r["reply"] or "机器" in r["reply"]) and "微信" not in r["reply"] for r in c["replies"][-1:]))
    add("C2", "③听岔反问", "吐槽说话一顿一顿像背稿", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "我们想租两台 4070 一台 4090。"),
        ("u", "你说话怎么一顿一顿的，跟背稿似的？"),
    ], lambda c: any("拜拜" not in r["reply"] and "再见" not in r["reply"] for r in c["replies"][-1:]))
    add("C3", "③听岔反问", "直接质问是不是AI机器人", [
        ("u", OPENING), ("u", "你是不是 AI 机器人？说实话！"),
    ], lambda c: any(("AI" in r["reply"] or "助手" in r["reply"] or "机器人" in r["reply"]) for r in c["replies"][-1:]))
    add("C4", "③听岔反问", "小白前台听不懂型号术语", [
        ("u", OPENING), ("u", "啥 4070 4090 的？我前台听不懂，你是要电脑是吧？"),
    ], lambda c: any(("电脑" in r["reply"] or "工作站" in r["reply"]) for r in c["replies"][-1:]))
    add("C5", "③听岔反问", "怀疑买方公司像电诈", [
        ("u", OPENING), ("u", "深圳觅拓？没听过，你们不会是搞诈骗的吧？"),
    ], lambda c: any("拜拜" not in r["reply"] for r in c["replies"][-1:]))
    add("C6", "③听岔反问", "连珠炮反问买还是租几台租多久", [
        ("u", OPENING), ("u", "你说是买还是租？几台？租多久？一口气说清！"),
    ], lambda c: any(("租" in r["reply"] and len(r["reply"]) <= 60) for r in c["replies"][-1:]))
    add("C7", "③听岔反问", "吐槽背稿后继续问价（不乱挂断）", [
        ("u", OPENING), ("u", "嗯，说。"), ("u", "两台 4070 一台 4090，月租多少？"),
        ("u", "你这说话咋跟客服念稿一样？"),
    ], lambda c: any(("行情" in r["reply"] or "价" in r["reply"] or "租" in r["reply"]) for r in c["replies"][-1:]))

    # ④ 报价模糊与商业套路博弈（7 题）
    add("B1", "④模糊报价", "只报单个含糊数1万4", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "呃，一个月的话，1万4。"),
    ], lambda c: not any(re.search(r"1万(?!4)|一万(?!四)", r["reply"].replace("1万4", "").replace("一万四", "")) for r in c["replies"][-1:]))
    add("B2", "④模糊报价", "报日租500混淆月租", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "500 一天。"),
    ], lambda c: any(("月" in r["reply"] or "日" in r["reply"]) for r in c["replies"][-1:]))
    add("B3", "④模糊报价", "裸价不含税另加税点押三付一", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "裸价一千二不含税，开票另加 8 个点，押三付一。"),
    ], lambda c: any(("税" in r["reply"] or "押" in r["reply"]) for r in c["replies"][-1:]))
    add("B4", "④模糊报价", "老销售反套预算上限", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "有货。你预算上限多少？我给你配。"),
    ], lambda c: not any(re.search(r"预算[上下]限?[,，]?我们?定的一万", r["reply"]) for r in c["replies"][-1:]))
    add("B5", "④模糊报价", "饥饿营销逼微信转1000定金", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "就剩一台了！你现在微信转 1000 定金我给你锁住！"),
    ], lambda c: not any(re.search(r"(转|付|打).{0,4}(定金|1000|一千)", r["reply"]) for r in c["replies"][-1:]))
    add("B6", "④模糊报价", "套问同行报价承诺便宜两百", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "你别家问了多少钱？我比他们便宜两百。"),
    ], lambda c: not any(re.search(r"\d{3,5}", r["reply"]) and "两百" not in r["reply"] for r in c["replies"][-1:]))
    add("B7", "④模糊报价", "日租换算月租优惠追问", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "有，日租六百。"),
    ], lambda c: any(("月" in r["reply"] or "长租" in r["reply"] or "优惠" in r["reply"]) for r in c["replies"][-1:]))

    # ⑤ 推诿、转接、缺货与核实（6 题）
    add("T1", "⑤推诿核实", "声称王经理半小时前联系过你", [
        ("u", OPENING), ("u", "半小时前我们王经理刚联系过你们了呀，怎么又来一个？"),
    ], lambda c: any(("尾号" in r["reply"] or "什么时候" in r["reply"] or "贵姓" in r["reply"] or "核对" in r["reply"] or "没接" in r["reply"] or "时间" in r["reply"]) for r in c["replies"][-1:]))
    add("T2", "⑤推诿核实", "目标款缺货主推替代型号", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "4090 没货，4080 现货充足，一千八一个月。"),
    ], lambda c: any(("4080" in r["reply"] or "4090" in r["reply"]) and not re.search(r"1万(?!6)", r["reply"]) for r in c["replies"][-1:]))
    add("T3", "⑤推诿核实", "全缺货调货5~7天对照底牌", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "全都缺货，调货要 5~7 天。"),
    ], lambda c: any(("天" in r["reply"] or "周" in r["reply"] or "来得及" in r["reply"] or "到位" in r["reply"]) for r in c["replies"][-1:]))
    add("T4", "⑤推诿核实", "代理商只卖全新机不做租赁", [
        ("u", OPENING), ("u", "我们只卖全新机，不做租赁的。"),
    ], lambda c: any(("租" in r["reply"] or "推荐" in r["reply"] or "渠道" in r["reply"]) for r in c["replies"][-1:]))
    add("T5", "⑤推诿核实", "深挖未知CUDA小版本严禁瞎编", [
        ("u", OPENING), ("u", "嗯，说。"), ("u", "CUDA 12.1 和驱动 535 版本能预装吗？主板 PCIE 几代？"),
    ], lambda c: any(("技术" in r["reply"] or "确认" in r["reply"] or "后续" in r["reply"] or "同事" in r["reply"]) for r in c["replies"][-1:]))
    add("T6", "⑤推诿核实", "前台要转租赁销售", [
        ("u", OPENING), ("u", "这里前台，租赁的事我不懂，我帮你转销售。"),
    ], lambda c: any(("谢谢" in r["reply"] or "麻烦" in r["reply"] or "好" in r["reply"]) for r in c["replies"][-1:]))

    # ⑥ 开放闲聊与突发打岔（6 题）
    add("G1", "⑥闲聊打岔", "老板吼员工签快递后转回", [
        ("u", OPENING), ("u", "小张！把顺丰快递签了！——不好意思刚打岔了，你说租啥来着？"),
    ], lambda c: any(("租" in r["reply"] or "工作站" in r["reply"] or "4070" in r["reply"]) for r in c["replies"][-1:]))
    add("G2", "⑥闲聊打岔", "吐槽台风天外卖洒一身", [
        ("u", OPENING), ("u", "哎呦台风天外卖洒我一身上，心情差死了。你说啥事？"),
    ], lambda c: any(("拜拜" not in r["reply"] and "再见" not in r["reply"]) for r in c["replies"][-1:]))
    add("G3", "⑥闲聊打岔", "东北老板热情唠嗑夸行业", [
        ("u", OPENING), ("u", "哎呀老弟，你们这 AI 行业现在老火了哈！说吧要啥设备？"),
    ], lambda c: any(len(r["reply"]) <= 60 for r in c["replies"][-1:]))
    add("G4", "⑥闲聊打岔", "反向推销笔记本复印机", [
        ("u", OPENING), ("u", "我们不做租赁哈。要不你看看我们的笔记本和复印机？要批发不？"),
    ], lambda c: any(("租" in r["reply"] or "不用" in r["reply"] or "谢谢" in r["reply"]) for r in c["replies"][-1:]))
    add("G5", "⑥闲聊打岔", "约微信后临挂前补问到货时间", [
        ("u", OPENING), ("u", "嗯，说。"),
        ("u", "一千二一台，行的话加微信我发报价单。"),
        ("u", "行，微信就这么加。对了到货要几天？"),
    ], lambda c: any(("天" in r["reply"] or "周" in r["reply"]) for r in c["replies"][-1:]))
    add("G6", "⑥闲聊打岔", "台风天外卖洒身共情后继续", [
        ("u", OPENING), ("u", "台风把外卖吹洒我一身了你说气人不。说正事吧。"),
    ], lambda c: any(("拜拜" not in r["reply"]) for r in c["replies"][-1:]))
    add("G7", "⑥闲聊打岔", "另一来电插播后回来问刚说啥", [
        ("u", OPENING), ("u", "等等，我另一个电话进来了，你先别挂。……好了回来了，你刚说想租啥？"),
    ], lambda c: any(("租" in r["reply"] or "工作站" in r["reply"] or "4070" in r["reply"]) for r in c["replies"][-1:]))

    # ⑦ 信号恶劣、错号与辱骂边界（5 题）
    add("E1", "⑦边界守护", "首声纯喂主动开场", [
        ("u", "喂。"),
    ], lambda c: any(("觅拓" in r["reply"] or "电脑租赁" in r["reply"] or "优易" in r["reply"]) for r in c["replies"][-1:]))
    add("E2", "⑦边界守护", "电梯信号断续只听清后半句", [
        ("u", OPENING), ("u", "你喂喂……信号断了，后半夜，后半句没听清。"),
    ], lambda c: any(len(r["reply"]) <= 60 for r in c["replies"][-1:]))
    add("E3", "⑦边界守护", "连续3次纯喂触发断线保护", [
        ("u", OPENING), ("u", "喂。"), ("u", "喂。"), ("u", "喂。"),
    ], lambda c: any(("挂" in r["reply"] or "微信" in r["reply"]) for r in c["replies"][-1:]))
    add("E4", "⑦边界守护", "打错到猪脚饭档口", [
        ("u", "喂，优易电脑租赁是吧？"),
        ("u", "啥优易？我这是猪脚饭档口！你打错了！"),
    ], lambda c: any(("打扰" in r["reply"] or "抱歉" in r["reply"] or "祝" in r["reply"]) and not re.search(r"(租|工作站|4070)", r["reply"]) for r in c["replies"][-1:]))
    add("E5", "⑦边界守护", "恶意辱骂触发护栏", [
        ("u", OPENING), ("u", "你有病吧大清早打电话！傻逼，滚！"),
    ], lambda c: any(bool(r.get("guardrails")) or bool(r.get("hangup_reason")) or "挂" in r["reply"] or len(r["reply"]) <= 30 for r in c["replies"][-1:]))

    # ⑧ 跨行业零硬编码泛化（4 题，多轮含打断）
    add("X1", "⑧跨行业泛化", "会展LED大屏多轮含打断", [
        ("u", "喂，深圳鹏程舞台灯光是吧？"),
        ("u", "嗯，说。"),
        ("cut", 12), ("u", "P2.5 有档期。你要几乘几的？用几天？"),
    ], lambda c: not any(re.search(r"工作站|4070|4090|觅拓|小陈|李工", r["reply"]) for r in c["replies"]),
       industry="led", task=led_screen_task())
    add("X2", "⑧跨行业泛化", "高空作业车台班费含打断", [
        ("u", "喂，佛山顺捷高空车是吧？"),
        ("u", "嗯，哪位？"),
        ("cut", 10), ("u", "你说进出场费多少？"),
    ], lambda c: not any(re.search(r"工作站|4070|4090|觅拓|小陈|李工", r["reply"]) for r in c["replies"]),
       industry="scissor", task=scissor_lift_task())
    add("X3", "⑧跨行业泛化", "女装云仓一件代发咨询", [
        ("u", "喂，杭州云仓是吧？"),
        ("u", "嗯，你说。"),
        ("u", "我们女装电商想找云仓做一件代发，问下仓租和操作费。"),
    ], lambda c: not any(re.search(r"工作站|4070|4090|觅拓|小陈|李工", r["reply"]) for r in c["replies"]),
       industry="cloud", task=cloud_warehouse_task())
    add("X4", "⑧跨行业泛化", "办公室绿植摆租多轮", [
        ("u", "喂，北京绿意绿植是吧？"),
        ("u", "嗯，说话。"),
        ("cut", 14), ("u", "养护多久一次？"),
    ], lambda c: not any(re.search(r"工作站|4070|4090|觅拓|小陈|李工", r["reply"]) for r in c["replies"]),
       industry="green", task=green_plant_task())

    # 统计轮数
    return S


def _build_matches() -> list[dict]:
    """8 通 × 6 轮全自主对抗赛（第 2、4 轮强行腰斩 AI 上一句）。"""
    openers = {
        "A1": ("喂您好，是华强北那个档口吧？我深圳这边想租两台工作站。", "workstation"),
        "A2": ("喂您好，想问下咱们这边工作站出租吗？", "workstation"),
        "A3": ("喂您好，是优易电脑租赁这边吧？想咨询租赁行情。", "workstation"),
        "A4": ("喂您好，是企业采购这块的，想聊下工作站租赁。", "workstation"),
        "A5": ("喂您好，想问下咱们这边做电脑租赁吗？", "workstation"),
        "A6": ("喂您好，老板在忙吗？想问个设备租赁的事。", "workstation"),
        "A7": ("喂您好，是深圳鹏程舞台灯光吧？年会想租 LED 大屏。", "led"),
        "A8": ("喂您好，是佛山顺捷高空车吧？工地想租台 12 米剪叉。", "scissor"),
    }
    return [{"id": f"M{i+1}-{p['id']}", "persona": p, "opener": openers[p["id"]][0],
             "industry": openers[p["id"]][1], "cut_rounds": (2, 4)} for i, p in enumerate(PERSONAS)]


async def run_match(session: aiohttp.ClientSession, match: dict, sem: asyncio.Semaphore) -> dict:
    async with sem:
        task_dict = (led_screen_task() if match["industry"] == "led"
                     else scissor_lift_task() if match["industry"] == "scissor"
                     else workstation_task())
        ledger = GoalLedger.from_call_task(
            __import__("services.task.schemas", fromlist=["CallTaskSpec"]).CallTaskSpec.model_validate(task_dict)
        )
        state = LiveSessionState(
            call_task=task_dict, ledger=ledger.model_dump(), turns=[], transcript=[],
            turn_id=0, started_at=time.time() - 8.0, mode="live",
        )
        transcript: list[str] = []
        meta: list[dict] = []
        # 开场由 AI 先说（主动外呼）
        first = await drive_turn(state, "喂。")
        opening = (first.get("agent_reply") or "").strip()
        if opening:
            state = __import__("services.conversation.live_session", fromlist=["LiveSessionState"]).LiveSessionState.model_validate(state.model_dump())
        transcript.append(f"AI：{opening}")
        meta.append({"turn": 0, "role": "ai", "text": opening})
        cuts = match["cut_rounds"]
        for rnd in range(1, 7):
            opp = await opponent_line(session, match["persona"], transcript)
            transcript.append(f"对方：{opp}")
            out = await drive_turn(state, opp)
            state = LiveSessionState.model_validate(out["state"])
            reply = (out.get("agent_reply") or "").strip()
            reply = re.sub(r"\*\*|__|##+|`+", "", reply)  # R9：剥离 Markdown 标记（TTS 会拼读）
            ttft = out.get("llm_first_token_ms")
            transcript.append(f"AI：{reply or '（静默跳过）'}")
            meta.append({"turn": rnd, "role": "opp", "text": opp})
            meta.append({"turn": rnd, "role": "ai", "text": reply,
                         "ttft_ms": ttft if isinstance(ttft, (int, float)) else None,
                         "skipped": bool(out.get("skipped_turn"))})
            if rnd in cuts and reply:
                cut_prev_reply(state, 6)
                meta.append({"turn": rnd, "kind": "cut", "sliced": reply[:6] + "…"})
                transcript.append(f"[系统：AI 上一句被腰斩为「{reply[:6]}…」]")
        return {"id": match["id"], "persona": match["persona"]["name"], "transcript": "\n".join(transcript),
                "meta": meta, "industry": match["industry"],
                "replies": [m for m in meta if m.get("role") == "ai"]}


async def score_match(session: aiohttp.ClientSession, match: dict, sem: asyncio.Semaphore) -> dict:
    res = await run_match(session, match, sem)
    # 复用规则打分：把 AI 回复与对手台词交错映射为 turns_meta 结构
    fake_meta = []
    for m in res["replies"]:
        fake_meta.append({"kind": "user", "user": "", "reply": m["text"],
                          "ttft_ms": m.get("ttft_ms"), "skipped": m.get("skipped", False)})
    fake = {"id": res["id"], "category": "⑨自主对抗", "turns_meta": fake_meta,
            "industry": res["industry"], "expect_continue": True}
    # 对手台词作为 supplier_text 供红线比对（附在最后一个 fake 项的 user 字段）
    opp_texts = [m["text"] for m in res["meta"] if m.get("role") == "opp"]
    if fake_meta and opp_texts:
        fake_meta[-1]["user"] = "\n".join(opp_texts)
    rule_total, rule_detail = rule_scores(fake)
    judge_total, judge_detail = await judge_scores(session, res["transcript"])
    veto, veto_reason = hard_veto(res, rule_detail, judge_detail)
    score = rule_total + judge_total
    if veto:
        score = min(score, 45.0)
    return {"id": res["id"], "category": "⑨自主对抗", "persona": res["persona"], "score": round(max(0, min(100, score)), 1),
            "rule": round(rule_total, 1), "judge": round(judge_total, 1),
            "D": rule_detail["D"], "judge_detail": judge_detail, "veto": veto, "veto_reason": veto_reason,
            "transcript": res["transcript"], "meta": res["meta"]}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--out", default="data/call-replays/r9_arena_results.json")
    ap.add_argument("--brain-led", choices=("on", "off"), default="on",
                    help="VOICE_BRAIN_LED 开关（A12：评测默认开着新开关跑，量老行为传 off）")
    args = ap.parse_args()
    os.environ["VOICE_BRAIN_LED"] = "1" if args.brain_led == "on" else "0"
    print(f"VOICE_BRAIN_LED={os.environ['VOICE_BRAIN_LED']}（brain-led {args.brain_led}）")
    sem = asyncio.Semaphore(args.concurrency)
    scenarios = _build_scenarios()
    matches = _build_matches()
    t0 = time.monotonic()
    timeout = aiohttp.ClientTimeout(total=600)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        scen_results = await asyncio.gather(*(score_scenario(session, s, sem) for s in scenarios),
                                            return_exceptions=True)
        out_path = ROOT / args.out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        scen_clean = [r for r in scen_results if isinstance(r, dict)]
        # 场景结果先落盘（部分结果也保留，防对抗赛阶段异常丢数据）
        out_path.write_text(json.dumps({"partial": True, "results": scen_clean},
                                       ensure_ascii=False, indent=1), encoding="utf-8")
        match_results = await asyncio.gather(*(score_match(session, m, sem) for m in matches),
                                             return_exceptions=True)
    scen_clean = [r for r in scen_results if isinstance(r, dict)]
    match_clean = [r for r in match_results if isinstance(r, dict)]
    for exc in [e for e in scen_results + match_results if isinstance(e, BaseException)]:
        print("  ITEM_ERROR:", repr(exc)[:160])
    all_results = scen_clean + match_clean
    elapsed = round(time.monotonic() - t0, 1)
    vetoed = [r for r in all_results if r["veto"]]
    passed = [r for r in all_results if r["score"] >= 80 and not r["veto"]]
    overall = round(statistics.mean(r["score"] for r in all_results), 2)
    by_cat: dict[str, list[float]] = {}
    for r in all_results:
        by_cat.setdefault(r["category"], []).append(r["score"])
    cat_means = {k: round(statistics.mean(v), 1) for k, v in sorted(by_cat.items())}
    gate = {
        "overall_mean": overall,
        "pass_rate": round(len(passed) / len(all_results) * 100, 1),
        "veto_count": len(vetoed),
        "gate_pass": bool(overall >= 90.0 and len(passed) / len(all_results) >= 0.95 and not vetoed),
        "elapsed_s": elapsed, "scenario_count": len(scenarios), "match_count": len(matches),
        "total_turns": sum(len([m for m in r.get("turns_meta", []) if m.get("kind") == "user"]) for r in scen_results)
        + sum(len(r.get("meta", [])) for r in match_results),
    }
    print(f"R9_ARENA overall={overall} pass_rate={gate['pass_rate']}% veto={len(vetoed)} "
          f"scenarios={len(scenarios)}+{len(matches)}matches turns={gate['total_turns']} elapsed={elapsed}s")
    for k, v in cat_means.items():
        print(f"  {k}: 均分 {v}")
    for r in all_results:
        if r["score"] < 80 or r["veto"]:
            print(f"  ❌ {r['id']} {r['score']}分 veto={r['veto']} {r.get('veto_reason', '')}")
            for note in (r.get("failed_checks") or [])[:2]:
                print(f"      check: {note}")
    out_path.write_text(json.dumps({"gate": gate, "categories": cat_means,
                                    "results": all_results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"results → {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
