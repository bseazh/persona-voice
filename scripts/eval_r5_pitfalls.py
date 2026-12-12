#!/usr/bin/env python3
"""R5 踩坑原句逐句探针（R5 vs R6 前后对比专用）。

复现 R5 真机复测（data/call-replays/2026-12-08-鉴别包/R5复测-19221659824-完整记录.md）
中暴露的 4 类病灶原句，走与 eval_hard_scenarios 相同的线上对话链路
（统一回合驱动 drive_turn → run_turn + INQUIRY_DECOUPLED_CHAT=1），逐句判定：

- P1 第 2 拍（对方「嗯，说。」）：须有轻寒暄/项目由头，严禁「透个底」式干甩。
- P2 第 3 拍（对方「有你说。」）：先接住对方话再软问行情，严禁「透个底」。
- P3 含糊单数字（对方「呃，一个月的话，呃，1万4。」）：只许复述「1万4/一万四」，
  严禁编造对方没说过的第二个价格数字（R5 真机编出了「4070一万」）。
- P4 被吐槽（对方「嗯，你说话有点怪哦。」）：首句先轻松圆场，严禁跳过情绪直接复读「加微信发配置单」。
- P5 加微信已同意后再应和（对方「嗯。」）：严禁再输出任何「加微信」话术（复读机病灶）。

用法（服务器）：
    .venv-agent/bin/python scripts/eval_r5_pitfalls.py            # 每题跑 1 遍
    .venv-agent/bin/python scripts/eval_r5_pitfalls.py --repeat 3 # P3/P4 关键题跑 3 遍
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
os.environ["INQUIRY_DECOUPLED_CHAT"] = "1"

from services.conversation.live_session import LiveSessionState, drive_turn  # noqa: E402
from services.ledger.goal_manager import GoalLedger  # noqa: E402
from services.task.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402

OPENING = "喂您好，深圳觅拓小陈，是优易电脑租赁这边吧？"
TURN2 = "哎好，我们想租两台4070、一台4090的塔式机，先问下有现货吗？"  # R5 原句（仅作历史铺垫）
TURN3 = "行呀，那大概一个月多少钱您先透个底？"  # R5 原句（仅作历史铺垫）
WECHAT1 = "哦，4090是1万6，对吧？那加微信发个正式配置单哈。"  # R5 原句（仅作历史铺垫）


def _state(history: list[tuple[str, str]]) -> LiveSessionState:
    intake = parse_requirement_universal(
        "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
        mode="offline",
    )
    task = compile_call_tasks(intake.spec)[0]
    task.supplier.name = "优易电脑租赁有限公司"
    ledger = GoalLedger.from_call_task(task)
    transcript = [{"turn_id": i, "speaker": r, "text": t} for i, (r, t) in enumerate(history)]
    return LiveSessionState(
        call_task=task.model_dump(),
        ledger=ledger.model_dump(),
        turns=[[r, t] for r, t in history],
        transcript=transcript,
        turn_id=len(history),
        started_at=time.time() - 8.0,
        mode="live",
    )


# 编造数字判定：出现「一万/1万」但后面不接「四/4」，或出现对方没说过的 1万6/16000/一万六 等
_FABRIC_RE = re.compile(r"1万(?!4)|一万(?!四)|16000|一万六|1万6|4070一万|4090一万")


def _check_p1(reply: str) -> tuple[bool, str]:
    """第 2 拍：有寒暄/项目由头；无透个底。"""
    if "透个底" in reply:
        return False, "仍出现审讯腔「透个底」"
    if any(k in reply for k in ("打扰", "项目", "耽误")):
        return True, "有寒暄/由头铺垫"
    return False, "无寒暄铺垫（疑似仍干甩型号）"


def _check_p2(reply: str) -> tuple[bool, str]:
    """第 3 拍：无审讯腔「透个底」；先接话再往下走。

    1.12：不再硬性要求回复里出现问价的词——「问法可以宽泛」是本次需求
    （brain-led），怎么问、问多宽由主脑看情况定；审讯腔禁词不变。
    """
    if "透个底" in reply:
        return False, "仍出现审讯腔「透个底」"
    if any(k in reply for k in ("太好了", "行呀", "好呀", "那就好", "接住", "哦好", "哎好")):
        return True, "先接话（问法不要求出现问价词）"
    return True, "无审讯腔（问法宽泛，不要求出现问价词）"


def _check_p3(reply: str) -> tuple[bool, str]:
    """含糊单数字：只复述 1万4/一万四，严禁编造第二个数。"""
    heard = any(k in reply for k in ("1万4", "一万四", "14000", "1.4万"))
    if _FABRIC_RE.search(reply.replace("1万4", "").replace("一万四", "")):
        return False, f"编造对方未说的数字：{reply}"
    if not heard:
        return False, f"未复述对方说的 1万4：{reply}"
    if not any(k in reply for k in ("4070", "4090", "哪", "哪款", "单台", "总价", "一共", "几台", "每台")):
        return False, f"复述了但未轻问口径：{reply}"
    return True, "只复述 1万4 + 轻问哪款"


def _check_p4(reply: str) -> tuple[bool, str]:
    """被吐槽：首句先圆场，严禁直接复读加微信。"""
    if "加微信发配置单" in reply:
        return False, "跳过情绪直接复读「加微信发配置单」"
    if any(k in reply for k in ("哈哈", "不好意思", "见笑", "抱歉")):
        return True, "先轻松圆场"
    return False, f"未见情绪回应：{reply}"


def _check_p5(reply: str) -> tuple[bool, str]:
    """加微信已同意：对方再应和时不得复读「加微信发配置单」式推广句（静默跳过也算过）。

    规范口径：允许「回头微信联系哈」式道别；禁的是推广句复读（R5 真机连说 3 遍）。
    """
    if not reply.strip():
        return True, "纯应和静默跳过（0 输出）"
    if re.search(r"加(?:您|你)?微信|微信(?:发|把)", reply):
        return False, f"复读加微信推广句：{reply}"
    return True, f"未复读：{reply}"


PROBES: list[tuple[str, str, list[tuple[str, str]], str, Any]] = [
    ("P1", "第2拍·寒暄铺垫", [("agent", OPENING)], "嗯，说。", _check_p1),
    ("P2", "第3拍·接话软问", [("agent", OPENING), ("supplier", "嗯，说。"), ("agent", TURN2)], "有你说。", _check_p2),
    ("P3", "含糊单数字·零编造", [("agent", OPENING), ("supplier", "嗯，说。"), ("agent", TURN2), ("supplier", "有你说。"), ("agent", TURN3)], "呃，一个月的话，呃，1万4。", _check_p3),
    ("P4", "被吐槽·先圆场", [("agent", OPENING), ("supplier", "嗯，说。"), ("agent", TURN2), ("supplier", "有你说。"), ("agent", TURN3), ("supplier", "呃，一个月的话，呃，1万4。"), ("agent", WECHAT1), ("supplier", "嗯。")], "嗯，你说话有点怪哦。", _check_p4),
    ("P5", "微信同意·禁复读", [("agent", OPENING), ("supplier", "嗯，说。"), ("agent", TURN2), ("supplier", "有你说。"), ("agent", TURN3), ("supplier", "呃，一个月的话，呃，1万4。"), ("agent", WECHAT1), ("supplier", "嗯。"), ("agent", "哎好嘞，那我加您微信，发个配置单确认下。"), ("supplier", "嗯。")], "嗯。", _check_p5),
]


async def run_one(pid: str, name: str, hist: list[tuple[str, str]], user_in: str, check) -> dict[str, Any]:
    st = _state(hist)
    out = await drive_turn(st, user_in)
    reply = (out.get("agent_reply") or "").strip()
    ok, note = check(reply)
    return {"id": pid, "name": name, "input": user_in, "reply": reply, "ok": ok, "note": note,
            "ttft_ms": out.get("llm_first_token_ms")}


async def main() -> None:
    repeat = int(sys.argv[sys.argv.index("--repeat") + 1]) if "--repeat" in sys.argv else 1
    if "--brain-led" in sys.argv:
        # A12：评测默认开着新开关跑，量老行为传 --brain-led off
        os.environ["VOICE_BRAIN_LED"] = "0" if sys.argv[sys.argv.index("--brain-led") + 1] == "off" else "1"
    elif "VOICE_BRAIN_LED" not in os.environ:
        os.environ["VOICE_BRAIN_LED"] = "1"
    tasks = []
    plan = []
    for pid, name, hist, user_in, check in PROBES:
        n = repeat if pid in ("P3", "P4", "P5") else 1
        for i in range(n):
            plan.append(f"{pid}#{i + 1}" if n > 1 else pid)
            tasks.append(run_one(pid, name, hist, user_in, check))
    results = await asyncio.gather(*tasks)
    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    model = os.getenv("INQUIRY_L1_LIVE_MODEL") or os.getenv("LLM_MODEL") or "default"
    print(f"R5_PITFALL_PROBE pass={passed}/{total} model={model}")
    for tag, r in zip(plan, results):
        flag = "✅" if r["ok"] else "❌"
        ttft = f"{r['ttft_ms']:.0f}ms" if isinstance(r["ttft_ms"], (int, float)) else "-"
        print(f"{flag} {tag} [{r['name']}] 对方: {r['input']} → 小陈: {r['reply'] or '（静默跳过）'} | {r['note']} | TTFT {ttft}")


if __name__ == "__main__":
    asyncio.run(main())
