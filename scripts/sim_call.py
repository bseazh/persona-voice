#!/usr/bin/env python3
"""模拟通话命令行（buyer-talk 2.8，SPEC N3）。

用法：
    .venv-agent/bin/python scripts/sim_call.py                       # 跑 1 通（terse/in，带评审）
    .venv-agent/bin/python scripts/sim_call.py --persona a3 --stock mixed --count 3
    .venv-agent/bin/python scripts/sim_call.py --matrix              # 9 性格 × 3 库存 = 27 通
    .venv-agent/bin/python scripts/sim_call.py --no-judge            # 不跑评审
    .venv-agent/bin/python scripts/sim_call.py --profile-path <档案>  # 换档案对比

模型（P3，显式默认，可用 CLI/env 覆盖：SIM_BRAIN_MODEL / SIM_LEDGER_MODEL /
SIM_SUPPLIER_MODEL / SIM_JUDGE_MODEL）：主脑 qwen-plus、记账 qwen-plus、
供应商 deepseek-v4.1-flash-1017（温度 0.9）、评审 deepseek-v4.1-flash-1017（温度 0）。

进程启动即显式设 INQUIRY_DECOUPLED_CHAT=1、VOICE_BRAIN_LED=1（在 import services
之前，不读本机 .env 的这两个开关）；Key 照常从本地 .env 加载，绝不打印。
整批串行，一通之内主脑与记账并发（run_turn concurrent，最多两个请求在途）。
最后一行打印机器可读的 ``SIM_DONE …``；硬检查项（A1/A3/A4）没过退出码 1。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ── 开关先定（P4）：在 import services 之前设好，不读本机 .env 的这两个开关 ──
_PROTECTED_SWITCHES = {"INQUIRY_DECOUPLED_CHAT", "VOICE_BRAIN_LED"}
os.environ["INQUIRY_DECOUPLED_CHAT"] = "1"
os.environ["VOICE_BRAIN_LED"] = "1"


def _load_env_skip_protected(env_path: Path) -> None:
    """加载本地 .env 的 Key 等配置；两个回合开关跳过（上面已显式设）。"""
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().strip("'\"")
        if key in _PROTECTED_SWITCHES:
            continue
        os.environ.setdefault(key, value.strip().strip("'\""))


_load_env_skip_protected(ROOT / ".env")

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation import simulated_call as sc  # noqa: E402


def _resolve_model(cli_value: str | None, env_key: str, default: str) -> str:
    return cli_value or os.getenv(env_key) or default


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="模拟通话：AI 供应商 × 主脑，一通或整批")
    parser.add_argument(
        "--persona", default="terse",
        choices=["terse", "direct", "conditions",
                 "a1", "a2", "a3", "a4", "a5", "a6", "random"],
        help="供应商性格（默认 terse：话少只答不问；random 随机抽一种）",
    )
    parser.add_argument("--stock", default="in", choices=["in", "out", "mixed"],
                        help="供应商库存（默认 in：两档都有现货）")
    parser.add_argument("--count", type=int, default=1, help="同一组合跑几通（默认 1）")
    parser.add_argument("--matrix", action="store_true", help="9 性格 × 3 库存 = 27 通全跑")
    parser.add_argument("--no-judge", action="store_true", help="不跑评审")
    parser.add_argument("--profile-path", default=None, help="换一份询价档案（JSON）")
    parser.add_argument("--judge-model", default=None, help="评审模型（默认 deepseek-v4.1-flash-1017）")
    parser.add_argument("--brain-model", default=None, help="主脑模型（默认 qwen-plus）")
    parser.add_argument("--ledger-model", default=None, help="记账模型（默认 qwen-plus）")
    parser.add_argument("--supplier-model", default=None, help="供应商模型（默认 deepseek-v4.1-flash-1017）")
    parser.add_argument("--max-turns", type=int, default=16, help="单通轮数上限（默认 16）")
    parser.add_argument("--time-budget", type=float, default=600.0,
                        help="单通模拟时长预算秒（默认 600，用完即结束）")
    parser.add_argument("--out-dir", default=None, help="输出目录（默认 data/sim-calls/<日期-时间>/）")
    parser.add_argument("--supplier-name", default=None,
                        help="把档案任务绑到这家供应商（开场白、账本门槛都用它的名字），如：显控科技")
    parser.add_argument("--script-file", default=None,
                        help="对方台词本（JSON 数组）：前 N 句照本念，念完交给同性格 AI 供应商继续")
    return parser


async def main_async(args: argparse.Namespace) -> int:
    do_judge = not args.no_judge
    brain_model = _resolve_model(args.brain_model, "SIM_BRAIN_MODEL", sc.DEFAULT_BRAIN_MODEL)
    ledger_model = _resolve_model(args.ledger_model, "SIM_LEDGER_MODEL", sc.DEFAULT_LEDGER_MODEL)
    supplier_model = _resolve_model(args.supplier_model, "SIM_SUPPLIER_MODEL", sc.DEFAULT_SUPPLIER_MODEL)
    judge_model = _resolve_model(args.judge_model, "SIM_JUDGE_MODEL", sc.DEFAULT_JUDGE_MODEL)

    out_dir = (
        Path(args.out_dir)
        if args.out_dir
        else ROOT / "data" / "sim-calls" / datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    lib = sc.load_persona_library()
    persona_ids = [p["id"] for p in lib["personas"]]
    script_cfg = sc.load_script_config(args.script_file) if args.script_file else None
    task = None
    if args.profile_path and args.supplier_name:
        # 不绑名字的话 compile_call_tasks 会用工作站租赁的默认名单，PLC 档案的开场白就成了别家。
        base = sc.load_task_from_profile_path(args.profile_path)
        task = base.model_copy(update={
            "supplier": base.supplier.model_copy(update={"name": args.supplier_name}),
        })

    def supplier_factory(persona: dict, stock: dict, seq: int):
        if script_cfg is None:
            return None
        fallback = sc.SupplierClient(persona, stock, lib, model=supplier_model,
                                      temperature=sc.DEFAULT_SUPPLIER_TEMPERATURE)
        return sc.ScriptedSupplier(
            script_cfg["lines"],
            fallback=fallback,
            opening_asr=script_cfg["opening_asr"],
        )
    if args.matrix:
        combos = [
            {"persona_id": pid, "stock_id": sid}
            for sid in ("in", "out", "mixed")
            for pid in persona_ids
        ]
    else:
        combos = [{"persona_id": args.persona, "stock_id": args.stock}] * max(1, args.count)

    started = time.monotonic()
    judge = sc.JudgeClient(model=judge_model) if do_judge else None
    print(
        f"[sim] 主脑 {brain_model} / 记账 {ledger_model} / 供应商 {supplier_model} / "
        f"评审 {judge_model if do_judge else '关闭'}；输出 {out_dir}"
    )

    def echo(line: str) -> None:
        print(line, flush=True)

    batch = await sc.run_batch(
        combos=combos,
        out_dir=out_dir,
        do_judge=do_judge,
        brain_model=brain_model,
        ledger_model=ledger_model,
        supplier_model=supplier_model,
        judge_model=judge_model,
        task=task,
        profile_path=args.profile_path,
        max_turns=args.max_turns,
        time_budget_seconds=args.time_budget,
        judge=judge,
        echo=echo,
        supplier_factory=supplier_factory if script_cfg is not None else None,
    )

    calls = batch["calls"]
    ok_calls = [c for c in calls if c.get("status") == "ok"]
    hard_fail = [c for c in ok_calls if sc.hard_check_failures(c)]
    summary_line = (
        f"SIM_DONE total={len(calls)} ok={len(ok_calls)} "
        f"failed={len(calls) - len(ok_calls)} "
        f"hard_check_fail={len(hard_fail)} "
        f"out={batch['out_dir']} seconds={round(time.monotonic() - started, 1)}"
    )
    print(summary_line)
    return 1 if hard_fail else 0


def main() -> int:
    args = build_parser().parse_args()
    import asyncio

    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
