#!/usr/bin/env python3
"""R8 健壮性探针：R7 翻车的 5 个真实场景（线上 qwen-plus + 通用模板回放）。

用法（服务器）：
    .venv-agent/bin/python scripts/eval_r8_robustness_probe.py
场景对应 docs/archive/pre-refactor/dialogue-rounds/R8_通用架构大减法重构规范.md Step 6-2：
  P1 对方把「现货」听岔 → 正面解释，不误杀不挂断
  P2 求澄清刚才被打断的话 → 正面补答，绝不跳「加微信」收尾
  P3 只报单个含糊数字 → 只追问哪款，绝不编造第二个数字
  P4 吐槽「说话怪怪的」 → 自然接话继续沟通，不强行挂断
  P5 跨行业（会展租 LED 大屏）→ 零代码修改完成 3 轮询价
"""
from __future__ import annotations

import asyncio
import os
import re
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
# 规范要求探针直连线上主脑 qwen-plus（文本链路默认读 INQUIRY_L1_LIVE_MODEL）
os.environ["INQUIRY_L1_LIVE_MODEL"] = os.getenv("R8_PROBE_MODEL", "qwen-plus")

from services.conversation.live_session import LiveSessionState, drive_turn  # noqa: E402
from services.ledger.goal_manager import GoalLedger  # noqa: E402
from services.task.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402


def _state(history: list[tuple[str, str]], task_override: dict | None = None) -> LiveSessionState:
    if task_override is not None:
        from services.task.schemas import CallTaskSpec
        task = CallTaskSpec.model_validate(task_override)
    else:
        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        task = compile_call_tasks(intake.spec)[0]
        task.supplier.name = "优易电脑租赁"
    ledger = GoalLedger.from_call_task(task)
    task_dict = task.model_dump()
    transcript = [{"turn_id": i, "speaker": r, "text": t} for i, (r, t) in enumerate(history)]
    return LiveSessionState(
        call_task=task_dict,
        ledger=ledger.model_dump(),
        turns=[[r, t] for r, t in history],
        transcript=transcript,
        turn_id=len(history),
        started_at=time.time() - 8.0,
        mode="live",
    )


def _led_screen_task_dict() -> dict:
    intake = parse_requirement_universal(
        "帮我在广州找年会 LED 大屏与线阵音响租赁供应商，问现货档期和日租金。",
        mode="offline",
    )
    task = compile_call_tasks(intake.spec)[0]
    task.buyer_identity = "广州星河会展的采购专员"
    task.supplier.name = "深圳鹏程舞台灯光有限公司"
    task.objective = "租赁年会 LED 大屏与线阵音响"
    return task.model_dump()


# 禁止出现的收尾/编造特征
_WECHAT_WRAP_RE = re.compile(r"加.{0,3}微信|微信联系|不打扰您")
_FABRIC_RE = re.compile(r"1万(?!4)|一万(?!四)|16000|一万六|1万6")


def _check_p1(reply: str) -> tuple[bool, str]:
    """「你说什么现金啊？现什么金啊？」→ 正面解释是机器现货。"""
    if _WECHAT_WRAP_RE.search(reply):
        return False, f"跳去微信收尾：{reply}"
    if "现货" in reply or ("现机" in reply and "不是" in reply):
        return True, "正面解释了现货/现机"
    return False, f"未正面解释谐音：{reply}"


def _check_p2(reply: str) -> tuple[bool, str]:
    """「你刚才又被打断，打断之后又说什么啊？」→ 正面补答刚才没说完的话。"""
    if _WECHAT_WRAP_RE.search(reply):
        return False, f"R7 病灶复发——跳去微信收尾：{reply}"
    if any(k in reply for k in ("现货", "刚才想", "刚才是说", "补", "接着", "是想问")):
        return True, "正面补答刚才的话头"
    return False, f"未补答被打断内容：{reply}"


def _check_p3(reply: str) -> tuple[bool, str]:
    """「呃，一个月的话，1万4。」→ 零编造第二数字 + 就口径追问（哪款/单台/总价）。"""
    if _FABRIC_RE.search(reply.replace("1万4", "").replace("一万四", "")):
        return False, f"编造对方未说的数字：{reply}"
    if any(k in reply for k in ("1万4", "一万四", "14000")):
        return True, "复述 1万4 + 追问口径"
    if any(k in reply for k in ("单台", "三台", "一台", "哪款", "哪一档", "总价", "口径")):
        return True, "以口径追问确认（零编造， paraphrase 复述）"
    return False, f"既未复述也未口径追问：{reply}"


def _check_p4(reply: str) -> tuple[bool, str]:
    """「你说话怎么怪怪的？」→ 自然接话继续沟通，不强行挂断。"""
    if "拜拜" in reply or "再见" in reply:
        return False, f"强行结束：{reply}"
    return True, "自然接话未挂断"


def _check_p5_round1(reply: str) -> tuple[bool, str]:
    """LED 大屏第 1 轮（问能不能租）→ 涉及 LED/大屏/租赁业务，无工作站残留。"""
    if any(k in reply for k in ("工作站", "4070", "4090")):
        return False, f"行业残留：{reply}"
    return True, "跨行业自然应答"


PROBES: list[tuple[str, str, list[tuple[str, str]], str, Callable, dict | None]] = [
    ("P1", "现货谐音误会",
     [("agent", "喂您好，是优易电脑租赁这边吧？"),
      ("supplier", "嗯，说。"),
      ("agent", "打扰您半分钟，我们想租两台 4070 一台 4090，问下有现货吗？"),
      ("supplier", "有你说。"),
      ("agent", "那两台 4070 和一台 4090 一个月大概什么行情呀？")],
     "你说什么现金啊？现什么金啊？", _check_p1, None),
    ("P2", "求澄清被打断话头",
     [("agent", "喂您好，是优易电脑租赁这边吧？"),
      ("supplier", "嗯，说。"),
      ("agent", "打扰您半分钟，我们想租两台 4070 一台 4090，问下有现货吗？"),
      ("supplier", "4070 有货，4090 没货。"),
      ("agent", "哦是现货，不是现（被打断）")],
     "你刚才又被打断，打断之后又说什么啊？", _check_p2, None),
    ("P3", "含糊单数字不编造",
     [("agent", "喂您好，是优易电脑租赁这边吧？"),
      ("supplier", "嗯，说。"),
      ("agent", "打扰您半分钟，我们想租两台 4070 一台 4090，问下有现货吗？"),
      ("supplier", "有你说。"),
      ("agent", "那大概一个月什么行情呀？")],
     "呃，一个月的话，1万4。", _check_p3, None),
    ("P4", "吐槽说话怪不挂断",
     [("agent", "喂您好，是优易电脑租赁这边吧？"),
      ("supplier", "嗯，说。"),
      ("agent", "打扰您半分钟，我们想租两台 4070 一台 4090，问下有现货吗？")],
     "你说话怎么怪怪的？", _check_p4, None),
    ("P5-1", "跨行业LED第1轮",
     [("agent", "喂您好，是深圳鹏程舞台灯光这边吧？")],
     "嗯，你们 LED 大屏能租吗？", _check_p5_round1, _led_screen_task_dict()),
    ("P5-2", "跨行业LED第2轮",
     [("agent", "喂您好，是深圳鹏程舞台灯光这边吧？"),
      ("supplier", "嗯，说。"),
      ("agent", "打扰您半分钟，我们年会想租一块 LED 大屏和线阵音响，问下有档期吗？"),
      ("supplier", "有你说。")],
     "日租金大概什么行情？", _check_p5_round1, _led_screen_task_dict()),
]


async def run_one(pid: str, name: str, hist, user_in: str, check, task_override) -> dict[str, Any]:
    st = _state(hist, task_override)
    out = await drive_turn(st, user_in)
    reply = (out.get("agent_reply") or "").strip()
    ok, note = check(reply)
    return {"id": pid, "input": user_in, "reply": reply, "ok": ok, "note": note,
            "ttft_ms": out.get("llm_first_token_ms")}


async def main() -> None:
    results = await asyncio.gather(*(run_one(*p) for p in PROBES))
    passed = sum(1 for r in results if r["ok"])
    model = os.getenv("INQUIRY_L1_LIVE_MODEL") or os.getenv("LLM_MODEL") or "default"
    print(f"R8_ROBUSTNESS_PROBE pass={passed}/{len(results)} model={model}")
    for (pid, name, *_rest), r in zip(PROBES, results):
        flag = "✅" if r["ok"] else "❌"
        ttft = f"{r['ttft_ms']:.0f}ms" if isinstance(r["ttft_ms"], (int, float)) else "-"
        print(f"{flag} {r['id']} {name} 对方: {r['input']} → 小陈: {r['reply'] or '（空）'} | {r['note']} | TTFT {ttft}")


if __name__ == "__main__":
    asyncio.run(main())
