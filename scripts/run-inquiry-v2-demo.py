#!/usr/bin/env python3
"""End-to-end Walking Skeleton Demo for Universal Inquiry Agent V2 (Workstation Rental L1).

Usage:
  .venv-agent/bin/python scripts/run-inquiry-v2-demo.py --mode offline
  .venv-agent/bin/python scripts/run-inquiry-v2-demo.py --mode live
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.text_sim import (
    DeterministicDemoResponder,
    OpenAICompatibleResponder,
    TextSimRunner,
)
from services.delivery.compare import (
    compare_rental_results,
    export_comparison_csv,
    render_comparison_markdown,
)
from services.task.main_agent import compile_call_tasks, parse_requirement
from services.ledger.phone_agent import HeuristicRuleExtractor, OpenAICompatibleExtractor
from services.task.schemas import CallResult
import os

# buyer-talk P13：CI 冒烟在第 7 步换路之前显式走 legacy 回合入口。
os.environ.setdefault('VOICE_TURN_ENGINE', 'legacy')

# Realistic scripted responses for the 4 first-round suppliers from the client docx
DEMO_SUPPLIER_SCRIPTS: dict[str, list[str]] = {
    "sup_youyi": [
        "你好，能做，我们优易专做深圳企业实体工作站租赁，低配4070和高配4090两档都能配齐，128G内存三块盘四口万兆网卡没问题。",
        "低配4070有2台整机现货，高配4090有1台整机现货。",
        "低配4070半年租每月1100含税，一年租每月950含税；高配4090半年租每月2100含税，一年租每月1850含税，开13%专票。",
        "押金低配1000高配2000，深圳市内免费送装免运费，九成新，价格15天有效。",
        "低配和高配都是付款后明天能到深圳现场，都是自然日。",
        "整机原厂保修三年，深圳4小时上门，修不好2个工作日换同档备用机，停机不算租金。",
        "报价单下午微信发您，微信号 youyi_sz。",
        "对，确认没问题。",
    ],
    "sup_lenovo_daas": [
        "您好，能做企业实体工作站租赁，ThinkStation P3 两档都能配齐。",
        "低配4070有1台现货，高配4090有1台现货。",
        "低配4070半年租一个月1000，不过1000是未税，开13%专票含税1130一个月，一年租含税980一个月。",
        "高配4090半年租含税2000一个月，一年租含税1780一个月。",
        "押金低配1500高配2500，深圳市内免运费免费送装。",
        "两档都是付款后3个工作日送到深圳现场。",
        "原厂三年上门保修，深圳当天响应，修不好3个工作日换备用机，停机不算租金。",
        "正式报价单发您邮箱。",
        "没错，确认无误。",
    ],
    "sup_edianyun": [
        "您好，能做企业实体工作站租赁，4070可以配齐128G内存和三块盘。",
        "低配4070需要现装，2天备货，半年租每月980含税，一年租每月860含税。",
        "高配4090没有现货，5080倒是有现货，一年租大概1500一个月含税。",
        "押金低配1000，深圳市内免运费，4070付款后4个自然日送到深圳现场。",
        "整机保修三年，深圳上门，2天换备用机。",
        "4090价格和交期我得问下库房，下午两点微信发您报价单。",
        "对，没错。",
    ],
    "sup_xinanyun": [
        "不好意思，我们目前只做云算力和多卡服务器托管，不做出租单卡实体塔式工作站。",
    ],
}


async def run_demo(mode: str) -> tuple[list[CallResult], str, str]:
    user_request = "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。"
    intake = parse_requirement(
        user_request,
        profile_id="workstation_rental",
        user_overrides={"internal_budget": {"low_monthly_cap": 1200, "high_monthly_cap": 2300}},
    )
    call_tasks = compile_call_tasks(intake.spec)

    results: list[CallResult] = []
    for task in call_tasks:
        lines = DEMO_SUPPLIER_SCRIPTS.get(task.supplier.supplier_id, [])
        if mode == "live":
            responder = OpenAICompatibleResponder()
            extractor = OpenAICompatibleExtractor()
        else:
            responder = DeterministicDemoResponder()
            extractor = HeuristicRuleExtractor()

        runner = TextSimRunner(
            task,
            responder=responder,
            extractor=extractor,
            max_turns=len(lines) + 4,
        )

        async def supplier_fn(_agent_text: str, step: int, seq=lines) -> str | None:
            idx = step - 1
            return seq[idx] if idx < len(seq) else None

        res = await runner.run_with_supplier(supplier_fn)
        results.append(res)

    ranked = compare_rental_results(
        results,
        price_weight=intake.spec.internal_scoring["price_weight"],
        delivery_weight=intake.spec.internal_scoring["delivery_weight"],
    )
    md_table = render_comparison_markdown(ranked)
    csv_content = export_comparison_csv(ranked)
    return results, md_table, csv_content


def main() -> None:
    parser = argparse.ArgumentParser(description="Run V2 Inquiry Agent Walking Skeleton Demo")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument(
        "--out-dir",
        default="data/reports/inquiry-v2-demo",
        help="报告输出目录（CI 门禁传 /tmp 路径以避免污染工作区，O3）",
    )
    args = parser.parse_args()

    results, md_table, csv_content = asyncio.run(run_demo(args.mode))

    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "demo-workstation-rental-compare.csv"
    md_path = out_dir / "demo-e2e-report.md"

    csv_path.write_text(csv_content, encoding="utf-8")

    summary_lines = [
        f"# 工作站租赁询价 Agent V2 · 端到端 Demo 运行报告（mode={args.mode}）",
        "",
        f"运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## 1. 首轮 4 家供应商模拟通话结果汇总",
        "",
        "| 供应商 | 业务匹配 | 挂断原因 | 轮次 | 有效报价行数 | 需跟进 | 跟进原因 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        summary_lines.append(
            f"| {r.supplier_name} | {r.business_match} | {r.hangup_reason.value} | "
            f"{r.turn_count} | {len(r.offers)} | {'是' if r.followup_required else '否'} | "
            f"{r.followup_reason or '—'} |"
        )
    summary_lines.extend(["", "## 2. 确定性 60/40 比价推荐表（含替代型号隔离）", "", md_table, ""])
    report_text = "\n".join(summary_lines)
    md_path.write_text(report_text, encoding="utf-8")

    print(report_text)
    print(f"\n[OK] 报告已输出：{md_path}")
    print(f"[OK] Excel CSV 已输出：{csv_path}")


if __name__ == "__main__":
    main()
