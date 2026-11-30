#!/usr/bin/env python3
"""Workbench V2 bridge: Next.js API routes -> offline deterministic inquiry pipeline.

One JSON command object on stdin -> one JSON result object on stdout. Logs go to stderr.

Commands:
  intake  {request, profile_id?}              -> IntakeResult dump (spec + clarification_questions)
  clarify {result, answers, follow_up_text?}  -> merged IntakeResult dump (multi-round answers)
  plan    {result? spec?}                     -> {call_tasks} (CallTaskSpec dumps, internal fields stripped)
  run     {result? spec?}                     -> {results, goal_states, ranked_rows, markdown, weights}

Deterministic 0-token only: DeterministicDemoResponder + HeuristicRuleExtractor over the
L1 text channel. This bridge NEVER dials a real phone and NEVER calls an LLM — L2/L3 and
live modes stay inside the brain domain tooling.
"""
from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

# Repo root discovery must not assume a fixed worktree directory name.
def _find_repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "services" / "inquiry" / "schemas").is_dir():
            return parent
    raise RuntimeError("inquiry-v2 repo root not found (services/inquiry/schemas missing)")


ROOT = _find_repo_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.inquiry.channels import (  # noqa: E402
    DeterministicDemoResponder,
    TextSimRunner,
)
from services.inquiry.phone_agent import HeuristicRuleExtractor  # noqa: E402
from services.inquiry.compare import (  # noqa: E402
    compare_rental_results,
    render_comparison_markdown,
)
from services.inquiry.main_agent import (  # noqa: E402
    apply_clarification_answers,
    compile_call_tasks,
    parse_requirement,
)
from services.inquiry.schemas import CallResult, InquiryTaskSpec  # noqa: E402

# Deterministic supplier reply scripts for the 4 first-round suppliers.
# Snapshot of scripts/run-inquiry-v2-demo.py DEMO_SUPPLIER_SCRIPTS (Main-domain fixture);
# duplicated here on purpose so this bridge stays self-contained inside web/lib/inquiry-v2/
# and never imports outside its ownership boundary.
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


def _resolve_spec(payload: dict[str, Any]) -> InquiryTaskSpec:
    """Re-validate the spec coming from the client; never trust a hand-built dict."""
    raw = payload.get("spec") or (payload.get("result") or {}).get("spec")
    if not isinstance(raw, dict):
        raise ValueError("payload requires `spec` or `result.spec` object")
    return InquiryTaskSpec.model_validate(raw)


def _cmd_intake(payload: dict[str, Any]) -> dict[str, Any]:
    request = str(payload.get("request") or "").strip()
    if not request:
        raise ValueError("payload requires non-empty `request`")
    profile_id = str(payload.get("profile_id") or "workstation_rental")
    result = parse_requirement(request, profile_id=profile_id)
    return {"ok": True, "result": result.model_dump(mode="json")}


def _cmd_clarify(payload: dict[str, Any]) -> dict[str, Any]:
    raw_result = payload.get("result")
    if not isinstance(raw_result, dict):
        raise ValueError("payload requires `result` object from a previous intake")
    answers = payload.get("answers") or {}
    if not isinstance(answers, dict):
        raise ValueError("`answers` must be an object of field -> value")
    from services.inquiry.main_agent import IntakeResult

    prior = IntakeResult.model_validate(raw_result)
    merged = apply_clarification_answers(
        prior,
        {str(k): v for k, v in answers.items()},
        follow_up_text=payload.get("follow_up_text"),
    )
    return {"ok": True, "result": merged.model_dump(mode="json")}


def _cmd_plan(payload: dict[str, Any]) -> dict[str, Any]:
    spec = _resolve_spec(payload)
    call_tasks = compile_call_tasks(spec)
    return {
        "ok": True,
        "call_tasks": [t.model_dump(mode="json") for t in call_tasks],
    }


def _goal_state_snapshot(ledger: Any, result: CallResult) -> dict[str, Any]:
    """Compact GoalState view for the workbench right column (per-field status)."""
    done, total = ledger.progress_counts()
    goals = [
        {
            "key": g.key,
            "offer_id": g.offer_id,
            "field_id": g.field_id,
            "label": g.label,
            "status": g.status.value,
            "priority": g.priority.value,
            "value": g.value,
            "unit": g.unit,
            "missing_detail": g.missing_detail,
            "dimension_key": g.dimension_key,
            "is_alternative": g.is_alternative,
            "ask_count": g.ask_count,
        }
        for g in ledger.goals.values()
    ]
    return {
        "supplier_id": ledger.supplier_id,
        "supplier_name": ledger.supplier_name,
        "business_match": result.business_match,
        "hangup_reason": result.hangup_reason.value,
        "duration_seconds": round(result.duration_seconds, 3),
        "turn_count": result.turn_count,
        "progress": {"done": done, "total": total},
        "goals": goals,
        "offer_labels": dict(ledger.offer_labels),
        "alternative_offer_ids": list(ledger.alternative_offer_ids),
        "contact_person": result.contact_person,
        "reply_channel": result.reply_channel,
        "followup_required": result.followup_required,
        "followup_reason": result.followup_reason,
    }


def _cmd_run(payload: dict[str, Any]) -> dict[str, Any]:
    spec = _resolve_spec(payload)
    call_tasks = compile_call_tasks(spec)

    results: list[CallResult] = []
    goal_states: list[dict[str, Any]] = []

    for task in call_tasks:
        lines = DEMO_SUPPLIER_SCRIPTS.get(task.supplier.supplier_id, [])
        runner = TextSimRunner(
            task,
            responder=DeterministicDemoResponder(),
            extractor=HeuristicRuleExtractor(),
            max_turns=len(lines) + 4,
        )

        async def supplier_fn(_agent_text: str, step: int, seq: list[str] = lines) -> str | None:
            idx = step - 1
            return seq[idx] if idx < len(seq) else None

        res = asyncio.run(runner.run_with_supplier(supplier_fn))
        results.append(res)
        goal_states.append(_goal_state_snapshot(runner.core.ledger, res))

    ranked = compare_rental_results(
        results,
        price_weight=spec.internal_scoring["price_weight"],
        delivery_weight=spec.internal_scoring["delivery_weight"],
    )
    return {
        "ok": True,
        "results": [r.model_dump(mode="json") for r in results],
        "goal_states": goal_states,
        "ranked_rows": [asdict(row) for row in ranked],
        "markdown": render_comparison_markdown(ranked),
        "weights": {
            "price_weight": spec.internal_scoring["price_weight"],
            "delivery_weight": spec.internal_scoring["delivery_weight"],
        },
    }


COMMANDS = {
    "intake": _cmd_intake,
    "clarify": _cmd_clarify,
    "plan": _cmd_plan,
    "run": _cmd_run,
}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in COMMANDS:
        print(f"usage: driver.py <{'|'.join(COMMANDS)}>  (JSON on stdin)", file=sys.stderr)
        return 2
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise ValueError("stdin JSON must be an object")
        out = COMMANDS[argv[1]](payload)
    except Exception as err:  # noqa: BLE001 — bridge contract: always JSON on stdout
        print(json.dumps({"ok": False, "error": f"{type(err).__name__}: {err}"}, ensure_ascii=False))
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
