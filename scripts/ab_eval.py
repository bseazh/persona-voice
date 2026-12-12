#!/usr/bin/env python3
"""P2: 四组 A/B 对比评测（批次 3），输出 Markdown 对比表。

组1  LLM   qwen-plus vs qwen-flash   （INQUIRY_L1_LIVE_MODEL，本地统一回合驱动直跑）
组2  TTS   speech-2.8-hd vs -turbo   （MINIMAX_TTS_MODEL，SSH 到服务器跑 bidi 首包探针）
组3  开场  接通立刻说 vs Wait-for-Hello（PG turn_latency + hello_gate 队列统计）
组4  话术  完整 8 问 vs quick_screen  （task.call_mode，本地统一回合驱动直跑）

统一指标：首包时延 P50（目标 ≤1.3s）、复读次数（目标 0）、抢话次数（目标 0）、
是否拿到价格/微信。6 轮话术固定；纯文本 session API，不拨打任何外部号码。

用法：
    .venv*/bin/python scripts/ab_eval.py [--out docs/current/AB评测结果.md]
                                         [--ssh ubuntu@134.175.154.244]
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务，不核对详细硬件参数。"
)
# 6 轮话术固定（批次 3 规格）
SCRIPT_LINES = [
    "喂喂喂。",
    "喂喂喂，能听到我说话吗？",
    "你吃饭了吗？怎么大中午打电话",
    "行吧，你要租什么配置",
    "多少钱一个月",
    "加个微信吧",
]
PRICE_RE = re.compile(r"\d{3,5}\s*(?:元|块)|\d+\s*(?:元|块)\s*/?\s*月")
WECHAT_RE = re.compile(r"微信")


# ---------- driver 装载（与 API 同一条代码路径：API 只是 spawn 这个 driver） ----------

def load_driver():
    spec = importlib.util.spec_from_file_location(
        "ab_driver", REPO / "web/lib/inquiry-v2/python_bridge/driver.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_dotenv_min() -> None:
    env_path = REPO / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip().strip("'\""), value.strip().strip("'\""))


def build_task(call_mode: str) -> dict:
    from services.task.main_agent import compile_call_tasks, parse_requirement_universal

    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    task = compile_call_tasks(intake.spec)[0]
    task.call_mode = call_mode
    return task.model_dump(mode="json")


def run_text_session(driver, env_overrides: dict[str, str], call_mode: str = "full") -> dict:
    """一组 6 轮文本 session；返回回复、时延与指标。"""
    saved = {k: os.environ.get(k) for k in env_overrides}
    os.environ.update(env_overrides)
    try:
        # Phase 2（FR-005）：逐轮驱动统一回合入口，不再走网页桥的旧循环。
        # 开场仍复用桥的 session-start；驱动对象在 env_overrides 生效后才导入。
        from services.conversation.live_session import LiveSessionState, drive_turn

        started = time.time()
        out = driver._cmd_session_start({"task": build_task(call_mode), "mode": "live"})
        state = out["state"]
        replies = [str(out.get("opening_text", ""))]
        llm_ms: list[float] = []
        turns_used = 0
        hangup_reason = None
        turn = {}
        for line in SCRIPT_LINES:
            if hangup_reason:
                break
            turn = asyncio.run(drive_turn(
                LiveSessionState.model_validate(state), line,
                remaining_seconds=45 if call_mode == "quick_screen" else None,
            ))
            state = turn["state"]
            replies.append(str(turn.get("agent_reply", "")))
            hangup_reason = turn.get("hangup_reason")
            value = turn.get("llm_latency_ms")
            if isinstance(value, (int, float)):
                llm_ms.append(float(value))
            turns_used += 1
        wall = time.time() - started
        return {
            "replies": replies, "llm_ms": llm_ms, "turns_used": turns_used,
            "hangup_reason": hangup_reason, "wall_s": round(wall, 1),
            "goal_state": turn.get("goal_state") if turns_used else out.get("goal_state"),
        }
    finally:
        for key, old in saved.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def normalize(text: str) -> str:
    return re.sub(r"[\s，。！？,.!?、]", "", text or "")


def repetition_count(replies: list[str]) -> int:
    """复读：归一化后完全相同或相似度 ≥0.85 的回复对数（含开场）。"""
    norms = [normalize(r) for r in replies if normalize(r)]
    pairs = 0
    for i in range(len(norms)):
        for j in range(i + 1, len(norms)):
            if norms[i] == norms[j]:
                pairs += 1
            elif difflib.SequenceMatcher(None, norms[i], norms[j]).ratio() >= 0.85:
                pairs += 1
    return pairs


def has_price(replies: list[str]) -> bool:
    return any(PRICE_RE.search(r) for r in replies)


def has_wechat(replies: list[str]) -> bool:
    return any(WECHAT_RE.search(r) for r in replies)


def percentile(values: list[float], p: int) -> float | None:
    if not values:
        return None
    values = sorted(values)
    idx = min(len(values) - 1, max(0, round(p / 100 * len(values)) - 1))
    return values[idx]


def fmt(v: float | None, scale: float = 1.0) -> str:
    return f"{v / scale:.2f}" if v is not None else "—"


# ---------- 组2：服务器上的 bidi 首包探针 ----------

TTS_PROBE = r'''
import json, os, time
from pathlib import Path
for line in (Path(".env").read_text(encoding="utf-8").splitlines() if Path(".env").exists() else []):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip("'\""))
from websockets.sync.client import connect
URL = os.getenv("MINIMAX_TTS_WS_URL", "wss://api.minimax.cn/ws/v1/t2a_v2_bidi")
KEY = os.getenv("MINIMAX_API_KEY", "")
VOICE = os.getenv("MINIMAX_VOICE_ID") or os.getenv("MINIMAX_VOICE") or "Chinese (Mandarin)_Southern_Young_Man"
MODEL = os.getenv("MINIMAX_TTS_MODEL", "speech-2.8-hd")
SENTENCES = ["我们想租几台带4070和4090的塔式工作站，你们这边能做吗？",
             "月租大概多少钱？含税吗？",
             "那您加我微信，配置单发我一下就行。"]
out = []
for text in SENTENCES:
    t0 = time.time()
    with connect(URL, additional_headers={"Authorization": "Bearer " + KEY},
                 proxy=None, open_timeout=10, close_timeout=1) as ws:
        json.loads(ws.recv(timeout=10))
        ws.send(json.dumps({"event": "task_start", "model": MODEL, "continuous_sound": True,
            "voice_setting": {"voice_id": VOICE, "speed": 1.0, "vol": 1.0, "pitch": 0},
            "audio_setting": {"sample_rate": 24000, "bitrate": 128000, "format": "mp3", "channel": 1},
            "language_boost": os.getenv("MINIMAX_TTS_LANG_BOOST", "auto")}))
        while True:
            ev = json.loads(ws.recv(timeout=10))
            if (ev.get("base_resp") or {}).get("status_code") not in (0, None):
                raise SystemExit("task_start error: " + str(ev)[:200])
            if ev.get("event") == "task_started":
                break
        ws.send(json.dumps({"event": "task_continue", "text": text}))
        ws.send(json.dumps({"event": "task_flush"}))
        first = None
        while True:
            ev = json.loads(ws.recv(timeout=20))
            if (ev.get("base_resp") or {}).get("status_code") not in (0, None):
                raise SystemExit("synth error: " + str(ev)[:200])
            if ev.get("event") == "task_continued" and (ev.get("data") or {}).get("audio"):
                first = (time.time() - t0) * 1000
                break
            if ev.get("event") in ("task_flushed", "task_finished"):
                break
        out.append(round(first, 0) if first else None)
print(json.dumps({"model": MODEL, "first_packet_ms": out}))
'''


def ssh_run(target: str, script: str, env_overrides: dict[str, str]) -> str:
    env_prefix = " ".join(f"{k}={v}" for k, v in env_overrides.items())
    cmd = f"cd /home/ubuntu/Project/persona-voice && {env_prefix} .venv-agent/bin/python -"
    proc = subprocess.run(
        ["ssh", "-i", str(Path.home() / ".ssh/persona_voice_tunnel"),
         "-o", "ConnectTimeout=10", target, cmd],
        input=script, capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ssh probe failed: {proc.stderr[-300:]}")
    return proc.stdout.strip().splitlines()[-1]


# ---------- 组3：PG 队列统计 ----------

def ssh_sql(target: str, sql: str) -> str:
    inner = (
        "DSN=$(grep '^CONSULTATION_DATABASE_URL=' /home/ubuntu/Project/persona-voice/.env "
        "| cut -d= -f2- | tr -d '\\\"' | tr -d \"'\"); psql \"$DSN\" -t -A -F '|' -c \"" + sql + "\""
    )
    proc = subprocess.run(
        ["ssh", "-i", str(Path.home() / ".ssh/persona_voice_tunnel"),
         "-o", "ConnectTimeout=10", target, inner],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"psql failed: {proc.stderr[-300:]}")
    return proc.stdout


def opening_cohorts(target: str) -> dict:
    rows = ssh_sql(
        target,
        "SELECT kind, session_id, payload FROM consult_events "
        "WHERE kind IN ('voice.turn_latency','voice.hello_gate') ORDER BY seq;",
    )
    gate: dict[str, bool] = {}
    lat: dict[str, list[float]] = {}
    for line in rows.splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        kind, room, payload = parts
        try:
            data = json.loads(payload)
        except ValueError:
            continue
        if kind == "voice.hello_gate":
            gate[room] = bool(data.get("callee_first"))
        elif kind == "voice.turn_latency":
            value = (data or {}).get("e2e_latency")
            if isinstance(value, (int, float)):
                lat.setdefault(room, []).append(float(value))
    cohorts = {
        "wait_for_hello_对方先说": [],
        "wait_for_hello_对方沉默": [],
        "legacy_立刻开场": [],
    }
    for room, values in lat.items():
        if room not in gate:
            cohorts["legacy_立刻开场"].extend(values)
        elif gate[room]:
            cohorts["wait_for_hello_对方先说"].extend(values)
        else:
            cohorts["wait_for_hello_对方沉默"].extend(values)
    return cohorts


# ---------- 组4B：供应商模拟对打（text_sim 供应商脑，月租指标可信化） ----------

SUPPLIER_SYSTEM = (
    "你在扮演深圳优易电脑租赁的销售小王，接一个陌生采购电话。"
    "隐藏事实（只有你知道，对方问才逐步说，不要一次倒完）："
    "低配4070塔式工作站月租1000元含税，高配4090月租1500元含税；半年租9折、年租8折；"
    "两档都有现货，付款后3天到深圳；押金押一付一，可开13%增值税发票；"
    "配置单和报价单可以加微信发，微信就是你的手机号 13800001234。"
    "风格：真实销售接陌生电话，前两轮有点防备（短句反问「哪位」「什么事」），"
    "确认对方是真实采购后才正常报价；对方问价就报；每轮只说一两句话。"
    "绝不承认自己是AI，也绝不扮演采购方。"
)


def run_supplier_sim_session(call_mode: str) -> dict:
    """AI（OpenAICompatibleResponder）↔ LLM 供应商（带隐藏底价）完整对打。

    强制 INQUIRY_DECOUPLED_CHAT=1：与线上配置一致（两脑分离 chat brain 主导对话）。
    """
    import asyncio

    from services.conversation.text_sim import OpenAICompatibleResponder, TextSimRunner
    from services.task.main_agent import compile_call_tasks, parse_requirement_universal
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    saved_env = os.environ.get("INQUIRY_DECOUPLED_CHAT")
    os.environ["INQUIRY_DECOUPLED_CHAT"] = "1"
    try:
        return _run_supplier_sim_session_inner(call_mode)
    finally:
        if saved_env is None:
            os.environ.pop("INQUIRY_DECOUPLED_CHAT", None)
        else:
            os.environ["INQUIRY_DECOUPLED_CHAT"] = saved_env


def _run_supplier_sim_session_inner(call_mode: str) -> dict:
    import asyncio

    from services.conversation.text_sim import OpenAICompatibleResponder, TextSimRunner
    from services.task.main_agent import compile_call_tasks, parse_requirement_universal
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    task = compile_call_tasks(intake.spec)[0]
    task.call_mode = call_mode
    responder = OpenAICompatibleResponder(model=os.getenv("INQUIRY_L1_LIVE_MODEL", "deepseek-v4.1-flash-1017"))
    base_url, api_key, supplier_model = resolve_llm_endpoint(model="deepseek-v4.1-flash-1017")
    history: list[dict] = []

    def supplier_llm(agent_text: str) -> str:
        from openai import OpenAI

        client = OpenAI(base_url=base_url, api_key=api_key, timeout=30)
        messages = [{"role": "system", "content": SUPPLIER_SYSTEM}, *history,
                    {"role": "user", "content": f"（采购方说）：{agent_text}"}]
        resp = client.chat.completions.create(model=supplier_model, messages=messages,
                                              temperature=0.9, max_tokens=120)
        return (resp.choices[0].message.content or "").strip()

    async def supplier_fn(agent_text: str, step: int) -> str | None:
        text = await asyncio.to_thread(supplier_llm, agent_text)
        history.append({"role": "user", "content": f"（采购方说）：{agent_text}"})
        history.append({"role": "assistant", "content": text})
        return text

    remaining_fn = (lambda step: max(0.0, 45 - 8 * (step - 1))) if call_mode == "quick_screen" else None
    # 记账脑提取器与线上 live 模式一致（LLM 语义抽取），不用规则兜底默认值。
    from services.ledger.phone_agent.event_extractor import OpenAICompatibleExtractor
    extractor = OpenAICompatibleExtractor(model=os.getenv("INQUIRY_L1_LIVE_MODEL", "deepseek-v4.1-flash-1017"))
    runner = TextSimRunner(task, responder=responder, extractor=extractor, max_turns=14,
                           simulated_remaining_seconds_fn=remaining_fn)
    result = asyncio.run(runner.run_with_supplier(supplier_fn))

    agent_texts = [
        str(entry.get("text", ""))
        for entry in (result.transcript or [])
        if isinstance(entry, dict) and entry.get("speaker") == "agent"
    ]
    rents = sorted({o.monthly_rent for o in result.offers if o.monthly_rent})
    return {
        "rents": rents,
        "got_rent": bool(rents),
        "turn_count": result.turn_count,
        "duration_s": round(result.duration_seconds, 1),
        "hangup": str(result.hangup_reason),
        "wechat": any("微信" in t for t in agent_texts),
        "repeat": repetition_count(agent_texts),
    }


# ---------- 主流程 ----------

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs/current/AB评测结果.md")
    parser.add_argument("--ssh", default="ubuntu@134.175.154.244")
    parser.add_argument(
        "--group",
        choices=("all", "1", "2", "3", "4a", "4b"),
        default="all",
        help="只跑指定组；4b 不碰 ssh、不连生产机（默认 all 整份跑）",
    )
    parser.add_argument(
        "--brain-led",
        choices=("on", "off"),
        default="on",
        help="VOICE_BRAIN_LED 开关（A12：评测默认开着新开关跑，量老行为传 off）",
    )
    args = parser.parse_args()
    os.environ["VOICE_BRAIN_LED"] = "1" if args.brain_led == "on" else "0"
    load_dotenv_min()
    run = lambda g: args.group in ("all", g)  # noqa: E731
    # driver 只有组1/4A 用；4b 走 text_sim 自己的入口，不要把网页桥拖进来。
    driver = load_driver() if run("1") or run("4a") else None
    lines: list[str] = []
    emit = lines.append

    emit("# AB 评测结果（P2 · 批次 3）")
    emit("")
    if args.group == "all":
        emit(f"- 时间：{time.strftime('%Y-%m-%d %H:%M')}　开关：brain-led {args.brain_led}　口径：6 轮固定话术 × 文本 session（live LLM），不拨外部号码")
    else:
        emit(f"- 时间：{time.strftime('%Y-%m-%d %H:%M')}　范围：只跑组 {args.group}　开关：brain-led {args.brain_led}　口径：6 轮固定话术 × 文本 session（live LLM），不拨外部号码")
    emit("- 统一指标：首包时延 P50（目标 ≤1.3s）、复读次数（目标 0）、抢话次数（目标 0）、是否拿到价格/微信")
    emit("- 说明：文本桥不经过音频层，组1/4 抢话记为 N/A；组3 用线上 voice 日志统计。")
    emit("")

    # ---- 组1 LLM ----
    emit("## 组1：LLM qwen-plus vs qwen-flash（INQUIRY_L1_LIVE_MODEL）")
    if run("1"):
        emit("")
        emit("| 模型 | 首包 P50(s) | 首包 P95(s) | 复读次数 | 抢话 | 拿到价格 | 拿到微信 | 轮数 |")
        emit("|---|---|---|---|---|---|---|---|")
        for model in ("qwen-plus", "qwen-flash"):
            try:
                session = run_text_session(driver, {"INQUIRY_L1_LIVE_MODEL": model})
                p50 = percentile(session["llm_ms"], 50)
                p95 = percentile(session["llm_ms"], 95)
                emit(f"| {model} | {fmt(p50, 1000)} | {fmt(p95, 1000)} | {repetition_count(session['replies'])} "
                     f"| N/A（文本桥） | {'✅' if has_price(session['replies']) else '❌'} "
                     f"| {'✅' if has_wechat(session['replies']) else '❌'} | {session['turns_used']} |")
            except Exception as err:
                emit(f"| {model} | 评测失败：{str(err)[:120]} | | | | | | |")
    else:
        emit("：本轮未跑（--group 只跑了别的组）。")
    emit("")

    # ---- 组2 TTS 首包 ----
    emit("## 组2：TTS speech-2.8-hd vs speech-2.8-turbo（MINIMAX_TTS_MODEL，服务器 bidi 首包）")
    if run("2"):
        emit("")
        emit("| 模型 | 每句首包 TTFB(ms) | P50(ms) |")
        emit("|---|---|---|")
        for model in ("speech-2.8-hd", "speech-2.8-turbo"):
            try:
                raw = ssh_run(args.ssh, TTS_PROBE, {"MINIMAX_TTS_MODEL": model})
                data = json.loads(raw.splitlines()[-1])
                packets = [v for v in data["first_packet_ms"] if v]
                p50 = percentile(packets, 50) if packets else None
                emit(f"| {model} | {data['first_packet_ms']} | {fmt(p50, 1)} |")
            except Exception as err:
                emit(f"| {model} | 探针失败：{str(err)[:120]} | |")
    else:
        emit("：本轮未跑（--group 只跑了别的组）。")
    emit("")

    # ---- 组3 开场策略（线上日志）----
    emit("## 组3：开场 接通立刻说 vs Wait-for-Hello 2s（线上 turn_latency 统计）")
    if run("3"):
        emit("")
        emit("| 队列 | 样本(e2e) | P50(s) | P95(s) |")
        emit("|---|---|---|---|")
        try:
            for name, values in opening_cohorts(args.ssh).items():
                emit(f"| {name} | {len(values)} | {fmt(percentile(values, 50))} | {fmt(percentile(values, 95))} |")
            emit("")
            emit("> legacy_立刻开场 = Wait-for-Hello 上线前的历史通话；wait_for_hello 队列来自 hello_gate 事件（今日上线，样本待积累）。")
        except Exception as err:
            emit(f"| 统计失败：{str(err)[:120]} | | | |")
    else:
        emit("：本轮未跑（--group 只跑了别的组）。")
    emit("")

    # ---- 组4 完整 vs quick_screen ----
    emit("## 组4：完整 8 问 vs quick_screen（task.call_mode）")
    emit("")
    emit("### 4A 固定对抗话术（ retention/不抢话压力测试，对方永不报价）")
    if run("4a"):
        emit("")
        emit("| 模式 | 用掉的轮数（上限6） | 是否拿到月租 | 是否引导微信 | 复读次数 | 首包 P50(s) |")
        emit("|---|---|---|---|---|---|")
        for mode in ("full", "quick_screen"):
            try:
                session = run_text_session(driver, {}, call_mode=mode)
                goal = session.get("goal_state") or {}
                rent_answered = "❌"
                goals = goal.get("goals") if isinstance(goal, dict) else None
                if isinstance(goals, list):
                    for g in goals:
                        if isinstance(g, dict) and "月租" in str(g.get("label", "")) \
                                and g.get("status") in ("answered", "partial"):
                            rent_answered = "✅"
                p50 = percentile(session["llm_ms"], 50)
                emit(f"| {mode} | {session['turns_used']} | {rent_answered} "
                     f"| {'✅' if has_wechat(session['replies']) else '❌'} "
                     f"| {repetition_count(session['replies'])} | {fmt(p50, 1000)} |")
            except Exception as err:
                emit(f"| {mode} | 评测失败：{str(err)[:120]} | | | | |")
    else:
        emit("：本轮未跑（--group 只跑了别的组）。")
    emit("")
    emit("### 4B 供应商模拟对打（LLM 销售带隐藏底价：低配1000/高配1500 含税，问价才报；每模式 2 局抗随机）")
    if run("4b"):
        emit("")
        emit("| 模式 | 拿到报价局数 | 报价并集(元/月) | 平均有效轮数 | 平均时长(s) | 挂断原因 | 引导微信局数 | 复读 |")
        emit("|---|---|---|---|---|---|---|---|")
        for mode in ("full", "quick_screen"):
            try:
                runs = [run_supplier_sim_session(mode) for _ in range(2)]
                rent_wins = sum(1 for r in runs if r["got_rent"])
                rents = sorted({v for r in runs for v in r["rents"]})
                turns = sum(r["turn_count"] for r in runs) / len(runs)
                durs = sum(r["duration_s"] for r in runs) / len(runs)
                hangs = "、".join(sorted({r["hangup"] for r in runs}))
                wechat_wins = sum(1 for r in runs if r["wechat"])
                repeat = sum(r["repeat"] for r in runs)
                emit(f"| {mode} | {rent_wins}/2 | {rents or '—'} | {turns:.1f} | {durs:.1f} "
                     f"| {hangs} | {wechat_wins}/2 | {repeat} |")
            except Exception as err:
                emit(f"| {mode} | 评测失败：{str(err)[:120]} | | | | | |")
    else:
        emit("：本轮未跑（--group 只跑了别的组）。")
    emit("")

    report = "\n".join(lines)
    print(report)
    out_path = REPO / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report + "\n", encoding="utf-8")
    print(f"\n[written] {out_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
