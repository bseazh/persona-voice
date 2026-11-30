# /// script
# requires-python = ">=3.12"
# ///
"""M5/T5.2 真实 qwen-flash 跨行业盲测跑批（手动执行，不进 CI）。

每场景：parse_requirement_universal 真实编译 → GoalLedger → live_session(mode="live")
3~6 轮真实对话 → grounded 关键字段断言。串行限速：任意两次 LLM API 调用间隔 ≥2.5s
（patch 层全局节流）。成本账本：patch aiohttp.ClientResponse.json 精确记录每条
响应的 usage，汇总 {llm_calls, prompt_tokens, completion_tokens, estimated_cny}。

Usage:
    M5_LIVE_BLIND=1 .venv-agent/bin/python tests/inquiry/run_m5_cross_industry.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

import aiohttp  # noqa: E402

# ---------------------------------------------------------------------------
# 成本账本 + 串行限速：patch ClientResponse.json，读到的每条 LLM 响应 usage 计账。
# ---------------------------------------------------------------------------
LEDGER = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
# qwen-flash 阿里云百炼刊例（2026-08 降价后）：输入 ¥0.8/百万 tokens、输出 ¥2.7/百万 tokens。
PRICE_CNY_PER_M_TOKEN = {"input": 0.8, "output": 2.7}
MIN_CALL_INTERVAL_SECONDS = 2.5
_last_call_ts = [0.0]

_orig_client_response_json = aiohttp.ClientResponse.json


async def _counting_json(self, *args, **kwargs):
    data = await _orig_client_response_json(self, *args, **kwargs)
    if isinstance(data, dict) and isinstance(data.get("usage"), dict):
        usage = data["usage"]
        LEDGER["llm_calls"] += 1
        LEDGER["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        LEDGER["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        LEDGER["total_tokens"] += int(usage.get("total_tokens") or 0)
        elapsed = time.monotonic() - _last_call_ts[0]
        wait = MIN_CALL_INTERVAL_SECONDS - elapsed
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call_ts[0] = time.monotonic()
    return data


aiohttp.ClientResponse.json = _counting_json  # type: ignore[method-assign]


def estimated_cny() -> float:
    return round(
        LEDGER["prompt_tokens"] / 1e6 * PRICE_CNY_PER_M_TOKEN["input"]
        + LEDGER["completion_tokens"] / 1e6 * PRICE_CNY_PER_M_TOKEN["output"],
        6,
    )


# ---------------------------------------------------------------------------
# 真实 LLM 回调（同步适配 intake 编译；对话阶段走 brain 域 live_session）。
# ---------------------------------------------------------------------------
from services.inquiry.phone_agent.event_extractor import resolve_llm_endpoint  # noqa: E402

BASE_URL, API_KEY, MODEL = resolve_llm_endpoint(model=os.getenv("M5_BLIND_MODEL", "qwen-flash"))


async def _chat_once(prompt: str) -> str:
    body = json.dumps(
        {"model": MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2},
        ensure_ascii=False,
    ).encode("utf-8")
    async with aiohttp.ClientSession() as http:
        async with http.post(
            f"{BASE_URL}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
            timeout=aiohttp.ClientTimeout(total=120),
        ) as resp:
            payload = await resp.json()
    if resp.status != 200:
        raise RuntimeError(f"LLM HTTP {resp.status}: {payload}")
    return payload["choices"][0]["message"]["content"]


def real_llm_complete(prompt: str) -> str:
    return asyncio.run(_chat_once(prompt))


# ---------------------------------------------------------------------------
# 场景执行
# ---------------------------------------------------------------------------
from services.inquiry.channels.live_session import (  # noqa: E402
    LiveSessionState,
    finish_live_session,
    start_live_session,
    step_live_session,
)
from services.inquiry.goal_manager import StateReducer  # noqa: E402
from services.inquiry.main_agent import parse_requirement_universal  # noqa: E402
from services.inquiry.schemas import CallTaskSpec, SupplierRef  # noqa: E402

SCENARIOS_PATH = Path(__file__).resolve().parent / "l1_scenarios" / "cross_industry_4.json"

# ---------------------------------------------------------------------------
# 事件审计：patch StateReducer.apply 记录每个落账事件（报告证据 + extractor 诊断）。
# ---------------------------------------------------------------------------
EVENT_AUDIT: list[dict] = []
_orig_reducer_apply = StateReducer.apply


def _auditing_apply(cls, ledger, event):  # noqa: ANN001
    applied = _orig_reducer_apply(ledger, event)
    EVENT_AUDIT.append({
        "applied": applied,
        "event_type": event.event_type.value,
        "offer_id": event.offer_id,
        "field_id": event.field_id,
        "value": event.value,
        "value_type": type(event.value).__name__,
        "evidence": (event.evidence or "")[:60],
    })
    return applied


StateReducer.apply = classmethod(_auditing_apply)  # type: ignore[method-assign]


def run_scenario(scenario: dict) -> dict:
    print(f"\n{'=' * 72}\n[{scenario['id']}] {scenario['industry']}\n需求：{scenario['user_text']}")
    started = time.time()
    audit_start = len(EVENT_AUDIT)
    outcome: dict = {"id": scenario["id"], "industry": scenario["industry"], "checks": {}}

    # ---- 1. 真实动态编译 ----
    intake = parse_requirement_universal(
        scenario["user_text"], mode="live", llm_complete=real_llm_complete
    )
    spec = intake.spec
    compile_seconds = time.time() - started
    outcome["matched_profile"] = intake.matched_profile
    outcome["parser_source"] = intake.parser_source
    outcome["fields"] = [
        {"id": f.id, "label": f.label, "scope": f.scope.value,
         "depends_on": f.depends_on, "order": f.order}
        for f in sorted(spec.target_fields, key=lambda f: f.order)
    ]
    print(f"编译 {compile_seconds:.1f}s  matched_profile={intake.matched_profile}  "
          f"fields={len(outcome['fields'])}")
    outcome["checks"]["compile_legal"] = bool(spec.target_fields)
    if scenario["expected_profile"] is None:
        outcome["checks"]["profile_miss_dynamic"] = intake.matched_profile is None
    else:
        outcome["checks"]["profile_hit"] = intake.matched_profile == scenario["expected_profile"]

    # ---- 2. live_session 真实对话 ----
    call_task = CallTaskSpec.from_inquiry_task(
        spec,
        SupplierRef(
            supplier_id=f"sup_blind_{scenario['id'].lower()}",
            name=f"盲测供应商{scenario['id']}",
            phone="07550000000",
        ),
        call_task_id=f"blind_{scenario['id'].lower()}_{int(time.time())}",
    )

    async def _dialogue():
        opened = await start_live_session(call_task, mode="live")
        state = LiveSessionState.model_validate(opened["state"])
        replies = [opened["opening_text"]]
        for line in scenario["supplier_script"]:
            stepped = await step_live_session(state, line)
            state = LiveSessionState.model_validate(stepped["state"])
            replies.append(stepped["agent_reply"])
            print(f"  轮{state.turn_id}: agent「{(stepped['agent_reply'] or '')[:42]}…」")
        finished = await finish_live_session(state)
        return finished, replies

    dialogue_started = time.time()
    finished, agent_replies = asyncio.run(_dialogue())
    outcome["dialogue_seconds"] = round(time.time() - dialogue_started, 1)
    result = finished["call_result"]
    outcome["agent_replies"] = agent_replies
    outcome["goal_state"] = finished["goal_state"]

    # ---- 3. 断言 ----
    assertions = scenario["assertions"]
    dumped = json.dumps(result, ensure_ascii=False)
    evidence_text = " / ".join(
        quote for offer in result.get("offers", []) for quote in offer.get("evidence_quotes", [])
    )
    checks = outcome["checks"]
    checks["business_match"] = result.get("business_match") == assertions["business_match"]
    checks["must_quote_values"] = all(v in dumped for v in assertions["must_quote_values"])
    if assertions.get("must_evidence_values"):
        checks["must_evidence_values"] = all(
            v in evidence_text for v in assertions["must_evidence_values"]
        )
    if "offer_total_tax_included" in assertions:
        checks["offer_total_tax_included"] = any(
            offer.get("total_tax_included") == assertions["offer_total_tax_included"]
            for offer in result.get("offers", [])
        )
    outcome["offers_summary"] = [
        {
            "offer_id": o.get("offer_id"),
            "label": o.get("subject_label"),
            "total_tax_included": o.get("total_tax_included"),
            "evidence": (o.get("evidence_quotes") or [""])[0][:60],
        }
        for o in result.get("offers", [])
    ]
    outcome["event_audit"] = EVENT_AUDIT[audit_start:]
    outcome["passed"] = all(checks.values())
    outcome["elapsed_seconds"] = round(time.time() - started, 1)
    print(f"  offers={len(result.get('offers', []))}  checks={checks}  "
          f"PASSED={outcome['passed']}  ({outcome['elapsed_seconds']}s)")
    return outcome


def main() -> int:
    if os.getenv("M5_LIVE_BLIND") != "1":
        print("跳过：设置 M5_LIVE_BLIND=1 才执行真实 LLM 盲测（防 CI 误触发烧 token）。")
        return 0
    data = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    print(f"endpoint={BASE_URL} model={MODEL}  串行限速 {data['rate_limit_seconds']}s/调用")
    results = []
    for scenario in data["scenarios"]:
        try:
            results.append(run_scenario(scenario))
        except Exception as exc:  # noqa: BLE001 - 单场景失败不阻断其余盲测
            results.append({"id": scenario["id"], "passed": False, "error": repr(exc)})
            print(f"  [ERROR] {exc!r}")
        time.sleep(data["rate_limit_seconds"])

    passed = sum(1 for r in results if r.get("passed"))
    ledger_summary = {
        **LEDGER,
        "estimated_cny": estimated_cny(),
        "price_note": f"qwen-flash 刊例: 输入¥{PRICE_CNY_PER_M_TOKEN['input']}/百万tok、"
                      f"输出¥{PRICE_CNY_PER_M_TOKEN['output']}/百万tok",
    }
    summary = {
        "passed": passed,
        "total": len(results),
        "gate_4_of_4": passed == len(results),
        "cost_ledger": ledger_summary,
        "results": results,
    }
    out = Path("/tmp/m5-cross-industry-results.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{'=' * 72}\n盲测结果: {passed}/{len(results)}  硬门禁 4/4: {summary['gate_4_of_4']}")
    print(f"成本账本: {json.dumps(ledger_summary, ensure_ascii=False)}")
    print(f"结果存档: {out}")
    return 0 if summary["gate_4_of_4"] else 1


if __name__ == "__main__":
    sys.exit(main())
