#!/usr/bin/env python3
"""Workbench V2 bridge: Next.js API routes -> inquiry-v2 engine (M3 offline + M4 live).

One JSON command object on stdin -> one JSON result object on stdout. Logs go to stderr.

Offline (0-token, deterministic) commands:
  prompt-preview {task}                          -> {static_prompt, static_chars, guidelines, ...} (B8)
  intake  {request, profile_id?, mode?}          -> IntakeResult dump (+ matched_profile)
  clarify {result, answers, follow_up_text?}     -> merged IntakeResult dump
  plan    {result? spec?, suppliers?}            -> {call_tasks} (custom roster supported)
  run     {result? spec?}                        -> {results, goal_states, ranked_rows, ...}
  discover   {spec}                              -> {keywords, source, candidates} (seed
                                                    fallback when SERPAPI_API_KEY absent)
  supplier-script {task}                         -> deterministic demo supplier lines
  compare   {spec, results}                      -> {ranked_rows, markdown} (60/40)

Live-session commands (M4-T4.2 bridge, stateless — the client passes `state` back):
  session-start      {task | spec+supplier, mode}   -> {state, opening_text, directive, goal_state}
  session-turn       {state, supplier_text}          -> {state, agent_reply, goal_state, ...}
  session-voice-turn {state, audio_base64, mime_type}-> voice bridge (ASR -> turn -> TTS)
  session-finish     {state}                         -> {call_result, goal_state}
  publish-feishu     {spec, results, ranked_rows?}   -> auto_report dry-run / real write

Task-queue commands (FR-014 · Phase 5, server-side queue in SQLite):
  task-queue-next    {task_id}                       -> {found, queue_item, source}
  task-result-save   {call_result, call_id?, spec?}  -> {saved, status, session}

Bad-case eval-script commands (W1 Day 2, hyphenated — unrelated to legacy
`eval_scripts_list` above; store/triage logic lives in
services/conversation/eval_script_store.py, driver maps payload <-> store):
  eval-scripts-list    {db_path?, agent_id?, limit?, script_id?} -> {scripts | script}
  eval-scripts-save    {script} | {session_id, transcript, title, agent_id?} -> {script}
  eval-scripts-export  {script_id}                       -> {script_json} (sim_call.py compatible)
  eval-scripts-run     {script_id, run_result? | execute?} -> {passed, diffs, run_result}
  eval-scripts-diagnose{script_id, trace_turns, use_llm?} -> {suggestion} (offline unless use_llm)
  eval-scripts-apply   {agent_id, suggestion, run_regression?} -> {version_id, agent, regression}
                       (run_regression=true: baseline + post-apply rerun, reports true PASS→FAIL flips)
  eval-scripts-rollback{agent_id, version_id}            -> {agent, version_id, version}

Agent-compile commands (W1 Day 3, web mic-test token route; never dials a phone):
  agent-compile-spec  {agent_id, supplier?, db_path?} -> {call_task, hotwords}
                      (compile via AgentStore.compile_agent_record_to_call_spec;
                       hotwords = extract_agent_hotwords：档案 subjects 的标签/参考型号
                       + 显式 advanced_voice.hotwords，去重、封顶 100)

mode="live" runs the real qwen responder/extractor (needs provider credentials in env);
when credentials are absent live intake degrades to the deterministic offline template
(`mode_effective="offline"` + `degraded_reason`) instead of failing the workbench.
This bridge NEVER dials a real phone.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
from dataclasses import asdict
import os
from pathlib import Path
from typing import Any

# Repo root discovery must not assume a fixed worktree directory name.
def _find_repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "services" / "task" / "schemas").is_dir():
            return parent
    raise RuntimeError("inquiry-v2 repo root not found (services/task/schemas missing)")


ROOT = _find_repo_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.text_sim import (  # noqa: E402
    DeterministicDemoResponder,
    TextSimRunner,
)
from services.ledger.phone_agent import HeuristicRuleExtractor  # noqa: E402
from services.delivery.compare import (  # noqa: E402
    compare_rental_results,
    render_comparison_markdown,
)
from services.task.main_agent import (  # noqa: E402
    apply_clarification_answers,
    compile_call_tasks,
    parse_requirement,
    parse_requirement_universal,
)
from services.task.main_agent.compiler import FIRST_ROUND_RENTAL_SUPPLIERS  # noqa: E402
from services.task.main_agent.feedback_advisor import (  # noqa: E402
    FeedbackSuggestion,
    analyze_call_feedback,
    apply_feedback_suggestions,
    recompile_remaining_call_tasks,
)
from services.task.runtime.checkpointer import (  # noqa: E402
    list_eval_runs as cp_list_eval_runs,
    list_plugin_configs as cp_list_plugin_configs,
    list_skill_groups as cp_list_skill_groups,
    list_skill_items as cp_list_skill_items,
    list_tasks as cp_list_tasks,
    load_sessions as cp_load_sessions,
    load_task as cp_load_task,
    normalize_status,
    restore_checkpoint as cp_restore_checkpoint,
    save_eval_run as cp_save_eval_run,
    save_plugin_config as cp_save_plugin_config,
    save_qa_report as cp_save_qa_report,
    save_session as cp_save_session,
    save_skill_group as cp_save_skill_group,
    save_skill_item as cp_save_skill_item,
    save_task as cp_save_task,
    task_queue_next as cp_task_queue_next,
)
from services.task.schemas import (  # noqa: E402
    CallResult,
    CallTaskSpec,
    InquiryTaskSpec,
    SupplierRef,
)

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

# Neutral lines for roster suppliers that have no demo script (manual/discovered ones),
# so "AI 自动对打" still works against an arbitrary third-party supplier.
GENERIC_SUPPLIER_SCRIPT: list[str] = [
    "您好，可以做企业工作站租赁，具体配置和数量您说一下。",
    "这个配置能配齐，不过库存和价格我得跟库房确认一下。",
    "价格可以谈，租期长有优惠，押金和运费按合同来。",
    "交期大概三到五个工作日，深圳市内可以送装。",
    "保修整机三年，深圳上门服务。",
    "好的，没问题，确认。",
]


def _resolve_spec(payload: dict[str, Any]) -> InquiryTaskSpec:
    """Re-validate the spec coming from the client; never trust a hand-built dict."""
    raw = payload.get("spec") or (payload.get("result") or {}).get("spec")
    if not isinstance(raw, dict):
        raise ValueError("payload requires `spec` or `result.spec` object")
    return InquiryTaskSpec.model_validate(raw)


def _resolve_live_state(payload: dict[str, Any]) -> Any:
    """Re-validate the JSON session state passed back by the client (stateless bridge)."""
    from services.conversation.live_session import LiveSessionState

    raw = payload.get("state")
    if not isinstance(raw, dict):
        raise ValueError("payload requires `state` object from a previous session call")
    return LiveSessionState.model_validate(raw)


def _make_llm_complete():
    """Build an OpenAI-compatible chat callable from env credentials, or None.

    resolve_llm_endpoint matches the provider key to the endpoint (qwen -> dashscope,
    deepseek -> deepseek) so live intake behaves like the live session channel.
    """
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    base_url, api_key, model = resolve_llm_endpoint()
    if not api_key:
        return None
    try:
        import aiohttp  # noqa: F401 — same dependency the live channel needs
    except ImportError:
        return None

    import aiohttp

    def complete(prompt: str) -> str:
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }

        async def _call() -> str:
            timeout = aiohttp.ClientTimeout(total=60)
            async with aiohttp.ClientSession(timeout=timeout) as http:
                async with http.post(
                    f"{base_url}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {api_key}"},
                ) as resp:
                    payload = await resp.json()
                    if resp.status != 200:
                        raise RuntimeError(f"llm_status_{resp.status}: {str(payload)[:200]}")
                    return payload["choices"][0]["message"]["content"]

        return asyncio.run(_call())

    return complete


def _cmd_intake(payload: dict[str, Any]) -> dict[str, Any]:
    request = str(payload.get("request") or "").strip()
    if not request:
        raise ValueError("payload requires non-empty `request`")
    profile_id = str(payload.get("profile_id") or "workstation_rental")
    mode = str(payload.get("mode") or "offline")
    if mode not in ("live", "offline"):
        raise ValueError("`mode` must be 'live' or 'offline'")
    edited_fields = payload.get("edited_fields")

    out: dict[str, Any] = {"ok": True, "mode_requested": mode}
    if mode == "offline":
        result = parse_requirement_universal(
            request, mode="offline", edited_fields=edited_fields
        )
        out["mode_effective"] = "offline"
        out["result"] = result.model_dump(mode="json")
        out["matched_profile"] = result.matched_profile
        return out

    # live: profile hit stays 0-token; miss needs an llm_complete callable.
    llm = _make_llm_complete()
    if llm is None:
        result = parse_requirement_universal(
            request, mode="offline", edited_fields=edited_fields
        )
        out["mode_effective"] = "offline"
        out["degraded_reason"] = "live_llm_credentials_missing"
        out["result"] = result.model_dump(mode="json")
        out["matched_profile"] = result.matched_profile
        return out
    result = parse_requirement_universal(
        request, mode="live", llm_complete=llm, edited_fields=edited_fields
    )
    out["mode_effective"] = "live"
    out["result"] = result.model_dump(mode="json")
    out["matched_profile"] = result.matched_profile
    return out


def _cmd_clarify(payload: dict[str, Any]) -> dict[str, Any]:
    raw_result = payload.get("result")
    if not isinstance(raw_result, dict):
        raise ValueError("payload requires `result` object from a previous intake")
    answers = payload.get("answers") or {}
    if not isinstance(answers, dict):
        raise ValueError("`answers` must be an object of field -> value")
    from services.task.main_agent import IntakeResult

    prior = IntakeResult.model_validate(raw_result)
    merged = apply_clarification_answers(
        prior,
        {str(k): v for k, v in answers.items()},
        follow_up_text=payload.get("follow_up_text"),
        edited_fields=payload.get("edited_fields"),
    )
    return {"ok": True, "result": merged.model_dump(mode="json")}


def _resolve_suppliers(payload: dict[str, Any]) -> list[SupplierRef] | None:
    """Optional custom roster (discover/manual sources) for compile_call_tasks."""
    raw = payload.get("suppliers")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("`suppliers` must be an array of SupplierRef objects")
    return [SupplierRef.model_validate(item) for item in raw]


def _cmd_plan(payload: dict[str, Any]) -> dict[str, Any]:
    spec = _resolve_spec(payload)
    call_tasks = compile_call_tasks(spec, suppliers=_resolve_suppliers(payload))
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
            "is_dynamic": bool(getattr(g, "is_dynamic", False)),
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
    call_tasks = compile_call_tasks(spec, suppliers=_resolve_suppliers(payload))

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


def _cmd_discover(payload: dict[str, Any]) -> dict[str, Any]:
    """M5 discovery bridge: real SerpApi search when keyed, else seed-list fallback."""
    from services.task.tools.discovery import derive_search_keywords

    spec = _resolve_spec(payload)
    keywords = derive_search_keywords(spec)
    out: dict[str, Any] = {
        "ok": True,
        "keywords": keywords,
        "source": None,
        "candidates": [],
    }
    if os.environ.get("BOCHA_API_KEY", "") or os.environ.get("SERPAPI_API_KEY", ""):
        try:
            from services.task.tools.discovery import (
                BochaSearchProvider,
                DiscoveryPipeline,
                HttpFetcher,
                SerpApiSearchProvider,
            )

            provider = (
                BochaSearchProvider()
                if os.environ.get("BOCHA_API_KEY", "")
                else SerpApiSearchProvider()
            )
            pipeline = DiscoveryPipeline(spec, search_provider=provider, fetcher=HttpFetcher())
            ledger = pipeline.run()
            out["source"] = "discovery_pipeline"
            out["ledger"] = ledger.to_dict()
            out["candidates"] = [
                {
                    "supplier_id": c.supplier_id or f"discovered_{c.candidate_id}",
                    "name": c.title,
                    "phone": (c.phones[0]["normalized"] if c.phones else ""),
                    "source_url": c.url,
                    "notes": f"status={c.status} category={c.category}",
                    "status": c.status,
                }
                for c in ledger.candidates
                if c.status == "kept"
            ]
            return out
        except Exception as err:  # noqa: BLE001 — degrade to seeds, never break the UI
            out["discovery_error"] = f"{type(err).__name__}: {err}"

    out["source"] = "seed_fallback"
    out["candidates"] = [
        {
            "supplier_id": s.supplier_id,
            "name": s.name,
            "phone": s.phone,
            "source_url": s.source_url,
            "notes": s.notes,
            "status": "kept",
        }
        for s in FIRST_ROUND_RENTAL_SUPPLIERS
    ]
    return out


def _cmd_supplier_script(payload: dict[str, Any]) -> dict[str, Any]:
    """Demo supplier lines for the workbench "AI 自动对打" switch."""
    task = payload.get("task")
    if not isinstance(task, dict):
        raise ValueError("payload requires `task` (CallTaskSpec object)")
    supplier_id = str((task.get("supplier") or {}).get("supplier_id") or "")
    scripted = DEMO_SUPPLIER_SCRIPTS.get(supplier_id)
    lines = scripted if scripted is not None else GENERIC_SUPPLIER_SCRIPT
    return {
        "ok": True,
        "supplier_id": supplier_id,
        "scripted": scripted is not None,
        "lines": lines,
    }


def _resolve_session_task(payload: dict[str, Any]) -> CallTaskSpec:
    """Accept either a full CallTaskSpec, or spec+supplier to compile one on demand."""
    raw_task = payload.get("task")
    if isinstance(raw_task, dict):
        return CallTaskSpec.model_validate(raw_task)
    spec = _resolve_spec(payload)
    raw_supplier = payload.get("supplier")
    if isinstance(raw_supplier, dict):
        supplier = SupplierRef.model_validate(raw_supplier)
    else:
        supplier_id = str(raw_supplier or "")
        match = next((s for s in FIRST_ROUND_RENTAL_SUPPLIERS if s.supplier_id == supplier_id), None)
        if match is None:
            raise ValueError("payload requires `task`, `supplier` object, or known `supplier` id")
        supplier = match
    tasks = compile_call_tasks(spec, suppliers=[supplier])
    return tasks[0]


def _persist_session_if_requested(
    payload: dict[str, Any],
    state_dict: dict[str, Any],
    *,
    status: str,
    result: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not payload.get("persist"):
        return None
    call_task = state_dict.get("call_task") if isinstance(state_dict, dict) else {}
    task_id = str(
        payload.get("task_id") or (call_task or {}).get("parent_task_id") or ""
    ).strip()
    supplier = (call_task or {}).get("supplier") or {}
    supplier_id = str(
        payload.get("supplier_id") or supplier.get("supplier_id") or ""
    ).strip()
    session_id = str(
        payload.get("session_id")
        or (call_task or {}).get("call_task_id")
        or (f"{task_id}__{supplier_id}" if task_id and supplier_id else "")
    ).strip()
    if not task_id or not supplier_id or not session_id:
        return None
    # Ensure parent task exists in SQLite before inserting child session (FK constraint).
    if cp_load_task(task_id) is None:
        raw_spec = payload.get("spec")
        if isinstance(raw_spec, dict):
            cp_save_task(InquiryTaskSpec.model_validate(raw_spec))
        else:
            return None
    saved = cp_save_session(
        session_id,
        task_id,
        supplier_id,
        status=status,
        state=state_dict,
        result=result,
    )
    return {
        "session_id": saved["session_id"],
        "task_id": saved["task_id"],
        "supplier_id": saved["supplier_id"],
        "status": saved["status"],
        "updated_at": saved["updated_at"],
    }


def _cmd_session_start(payload: dict[str, Any]) -> dict[str, Any]:
    from services.conversation.live_session import start_live_session

    mode = str(payload.get("mode") or "live")
    if mode not in ("live", "offline"):
        raise ValueError("`mode` must be 'live' or 'offline'")
    task = _resolve_session_task(payload)
    out = asyncio.run(start_live_session(task, mode=mode))
    checkpoint = _persist_session_if_requested(
        payload, out["state"], status="in_progress"
    )
    res: dict[str, Any] = {"ok": True, "call_task": task.model_dump(mode="json"), **out}
    if checkpoint is not None:
        res["checkpoint"] = checkpoint
    return res


def _cmd_session_turn(payload: dict[str, Any]) -> dict[str, Any]:
    from services.conversation.live_session import step_live_session

    state = _resolve_live_state(payload)
    supplier_text = str(payload.get("supplier_text") or "").strip()
    if not supplier_text:
        raise ValueError("payload requires non-empty `supplier_text`")
    remaining = payload.get("remaining_seconds")
    if remaining is not None and not isinstance(remaining, (int, float)):
        raise ValueError("`remaining_seconds` must be a number")
    out = asyncio.run(step_live_session(state, supplier_text, remaining_seconds=remaining))
    checkpoint = _persist_session_if_requested(
        payload, out["state"], status="in_progress"
    )
    res: dict[str, Any] = {"ok": True, **out}
    if checkpoint is not None:
        res["checkpoint"] = checkpoint
    return res


def _cmd_session_voice_turn(payload: dict[str, Any]) -> dict[str, Any]:
    from services.conversation.web_voice_bridge import voice_turn

    state = _resolve_live_state(payload)
    audio_b64 = payload.get("audio_base64")
    if not isinstance(audio_b64, str) or not audio_b64:
        raise ValueError("payload requires non-empty `audio_base64`")
    mime = str(payload.get("mime_type") or "audio/webm")
    try:
        audio = base64.b64decode(audio_b64, validate=True)
    except Exception as err:  # noqa: BLE001 — re-raised as bridge ValueError
        raise ValueError(f"`audio_base64` is not valid base64: {err}") from err
    out = asyncio.run(voice_turn(state, audio, mime_type=mime))
    checkpoint = _persist_session_if_requested(
        payload, out["state"], status="in_progress"
    )
    res: dict[str, Any] = {"ok": True, **out}
    if checkpoint is not None:
        res["checkpoint"] = checkpoint
    return res


def _cmd_session_finish(payload: dict[str, Any]) -> dict[str, Any]:
    from services.conversation.live_session import finish_live_session

    state = _resolve_live_state(payload)
    out = asyncio.run(finish_live_session(state))
    checkpoint = _persist_session_if_requested(
        payload,
        state.model_dump(mode="json"),
        status="completed",
        result=out["call_result"],
    )
    res: dict[str, Any] = {"ok": True, **out}
    if checkpoint is not None:
        res["checkpoint"] = checkpoint
    return res


def _serialize_session_record(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": rec["session_id"],
        "task_id": rec["task_id"],
        "supplier_id": rec["supplier_id"],
        "status": rec["status"],
        "state": rec["state"],
        "result": rec["result"],
        "updated_at": rec["updated_at"],
    }


def _cmd_tasks_list(payload: dict[str, Any]) -> dict[str, Any]:
    limit = int(payload.get("limit", 50))
    offset = int(payload.get("offset", 0))
    tasks = cp_list_tasks(limit=limit, offset=offset)
    return {"ok": True, "tasks": tasks}


def _cmd_tasks_save(payload: dict[str, Any]) -> dict[str, Any]:
    raw_spec = payload.get("spec")
    raw_session = payload.get("session")
    if raw_spec is None and raw_session is None:
        raise ValueError("payload requires `spec` and/or `session`")

    out: dict[str, Any] = {"ok": True}
    resolved_task_id = ""
    if raw_spec is not None:
        spec = InquiryTaskSpec.model_validate(raw_spec)
        saved = cp_save_task(
            spec,
            title=payload.get("title"),
            change_summary=payload.get("change_summary"),
        )
        resolved_task_id = saved["task_id"]
        out["task"] = {
            "task_id": saved["task_id"],
            "title": saved["title"],
            "profile_id": saved["profile_id"],
            "revision": saved["revision"],
            "spec": saved["spec"].model_dump(mode="json"),
            "updated_at": saved["updated_at"],
        }

    if raw_session is not None:
        if not isinstance(raw_session, dict):
            raise ValueError("`session` must be an object")
        task_id = str(raw_session.get("task_id") or resolved_task_id).strip()
        supplier_id = str(raw_session.get("supplier_id") or "").strip()
        session_id = str(
            raw_session.get("session_id")
            or (f"{task_id}__{supplier_id}" if task_id and supplier_id else "")
        ).strip()
        if not task_id or not supplier_id or not session_id:
            raise ValueError("`session` requires `task_id` and `supplier_id`")
        status = str(raw_session.get("status") or "in_progress")
        saved_sess = cp_save_session(
            session_id,
            task_id,
            supplier_id,
            status=status,
            state=raw_session.get("state"),
            result=raw_session.get("result"),
        )
        out["session"] = _serialize_session_record(saved_sess)

    return out


def _cmd_tasks_load(payload: dict[str, Any]) -> dict[str, Any]:
    task_id = str(payload.get("task_id") or "").strip()
    if not task_id:
        raise ValueError("payload requires non-empty `task_id`")
    restored = cp_restore_checkpoint(task_id)
    if restored is None:
        return {"ok": True, "found": False}
    task = restored["task"]
    return {
        "ok": True,
        "found": True,
        "task": {
            "task_id": task["task_id"],
            "title": task["title"],
            "profile_id": task["profile_id"],
            "revision": task["revision"],
            "spec": task["spec"].model_dump(mode="json"),
            "updated_at": task["updated_at"],
            "revisions": restored["revisions"],
        },
        "sessions": [_serialize_session_record(s) for s in restored["sessions"]],
        "revisions": restored["revisions"],
    }


def _cmd_task_queue_next(payload: dict[str, Any]) -> dict[str, Any]:
    """FR-014 · 「取下一家」：给定任务编号，返回下一家待拨打的供应商。

    优先数据库队列指针（pending -> callback，updated_at 升序）；数据库里没有
    待拨会话时，从任务 spec 的通话名单推导第一家还没有会话记录的供应商。
    """
    task_id = str(payload.get("task_id") or "").strip()
    if not task_id:
        raise ValueError("payload requires non-empty `task_id`")

    queued = cp_task_queue_next(task_id)
    if queued is not None:
        return {"ok": True, "found": True, "source": "db", "queue_item": queued}

    task = cp_load_task(task_id)
    if task is None:
        return {"ok": True, "found": False, "source": "db", "reason": "task_not_found"}

    spec: InquiryTaskSpec = task["spec"]
    sessions = cp_load_sessions(task_id)
    covered = {
        s["supplier_id"]
        for s in sessions
        if normalize_status(s["status"]) not in ("pending",)
    }
    call_tasks = compile_call_tasks(spec)
    for call_task in call_tasks:
        if call_task.supplier.supplier_id in covered:
            continue
        return {
            "ok": True,
            "found": True,
            "source": "roster",
            "queue_item": {
                "session_id": call_task.call_task_id,
                "task_id": task_id,
                "supplier_id": call_task.supplier.supplier_id,
                "supplier_name": call_task.supplier.name,
                "status": "pending",
                "state": None,
                "result": None,
            },
        }
    return {"ok": True, "found": False, "source": "roster", "reason": "roster_exhausted"}


# FR-014 · call_outcome -> 五值状态：待回电映射 callback，其余通话已结束映射 done。
CALL_OUTCOME_STATUS_MAP = {
    "pending_callback": "callback",
    "completed": "done",
    "pending_written_quote": "done",
    "not_matched": "done",
    "contact_only": "done",
}


def _cmd_task_result_save(payload: dict[str, Any]) -> dict[str, Any]:
    """FR-014 · 「保存通话结果」：把一通电话的 CallResult 写进供应商会话表。

    服务端自动归档入口（consult-agent 收到 v2_call_result 事件后调用）。
    不经过页面操作。父任务不存在且没有带 spec 时返回 saved=false，不抛错。
    """
    raw_result = payload.get("call_result")
    if not isinstance(raw_result, dict):
        raise ValueError("payload requires `call_result` object")
    result = CallResult.model_validate(raw_result)
    call_id = str(payload.get("call_id") or "").strip() or None

    task_id = result.parent_task_id
    supplier_id = result.supplier_id
    session_id = str(payload.get("session_id") or result.call_task_id).strip()
    if not task_id or not supplier_id or not session_id:
        raise ValueError("call_result requires parent_task_id, supplier_id and call_task_id")

    # Ensure parent task exists in SQLite before inserting child session (FK constraint).
    if cp_load_task(task_id) is None:
        raw_spec = payload.get("spec")
        if isinstance(raw_spec, dict):
            cp_save_task(InquiryTaskSpec.model_validate(raw_spec))
        else:
            return {"ok": True, "saved": False, "reason": "parent_task_missing"}

    # Preserve any prior session state (ledger snapshot); never clobber with {}.
    prior_state: Any = None
    for existing in cp_load_sessions(task_id, supplier_id=supplier_id):
        if existing["session_id"] == session_id:
            prior_state = existing["state"]
            break
    if prior_state is None:
        prior_state = {"source": "v2_call_result", **({"call_id": call_id} if call_id else {})}

    status = CALL_OUTCOME_STATUS_MAP.get(result.call_outcome, "done")
    saved = cp_save_session(
        session_id,
        task_id,
        supplier_id,
        status=status,
        state=prior_state,
        result=result,
    )
    return {
        "ok": True,
        "saved": True,
        "status": saved["status"],
        "session": _serialize_session_record(saved),
    }


def _cmd_feedback_analyze(payload: dict[str, Any]) -> dict[str, Any]:
    spec = _resolve_spec(payload)
    raw_results = payload.get("results") or []
    if not isinstance(raw_results, list):
        raise ValueError("`results` must be an array")
    dynamic_goals = payload.get("dynamic_goals")
    if dynamic_goals is not None and not isinstance(dynamic_goals, list):
        raise ValueError("`dynamic_goals` must be an array")
    suggestions = analyze_call_feedback(
        spec,
        raw_results,
        dynamic_goals=dynamic_goals,
    )
    return {
        "ok": True,
        "suggestions": [s.model_dump(mode="json") for s in suggestions],
    }


def _cmd_feedback_apply(payload: dict[str, Any]) -> dict[str, Any]:
    spec = _resolve_spec(payload)
    raw_accepted = payload.get("accepted_ids")
    if not isinstance(raw_accepted, list):
        raise ValueError("payload requires `accepted_ids` array")
    raw_suggestions = payload.get("suggestions")
    if not isinstance(raw_suggestions, list):
        raise ValueError("payload requires `suggestions` array")
    accepted_ids = [str(x) for x in raw_accepted]
    suggestions = [FeedbackSuggestion.model_validate(s) for s in raw_suggestions]
    selected = [s for s in suggestions if s.id in set(accepted_ids)]
    updated_spec = apply_feedback_suggestions(spec, accepted_ids, suggestions)
    change_summary = (
        "同步跨通话反馈：" + "；".join(s.title for s in selected)
        if selected
        else "未选择反馈项，版本不变"
    )
    if payload.get("persist", True) and updated_spec.task_revision > spec.task_revision:
        cp_save_task(
            updated_spec,
            title=payload.get("title"),
            change_summary=change_summary,
        )

    out: dict[str, Any] = {
        "ok": True,
        "spec": updated_spec.model_dump(mode="json"),
        "previous_revision": spec.task_revision,
        "new_revision": updated_spec.task_revision,
        "applied_count": len(selected),
        "change_summary": change_summary,
    }
    raw_remaining = payload.get("remaining_suppliers")
    if isinstance(raw_remaining, list) and raw_remaining:
        remaining = [SupplierRef.model_validate(s) for s in raw_remaining]
        recompiled = recompile_remaining_call_tasks(updated_spec, remaining)
        out["call_tasks"] = [t.model_dump(mode="json") for t in recompiled]
    return out


def _cmd_compare(payload: dict[str, Any]) -> dict[str, Any]:
    """60/40 comparison over live-session CallResults accumulated by the workbench."""
    spec = _resolve_spec(payload)
    raw_results = payload.get("results")
    if not isinstance(raw_results, list) or not raw_results:
        raise ValueError("payload requires non-empty `results` array of CallResult objects")
    results = [CallResult.model_validate(r) for r in raw_results]
    ranked = compare_rental_results(
        results,
        price_weight=spec.internal_scoring["price_weight"],
        delivery_weight=spec.internal_scoring["delivery_weight"],
    )
    return {
        "ok": True,
        "ranked_rows": [asdict(row) for row in ranked],
        "markdown": render_comparison_markdown(ranked),
        "weights": {
            "price_weight": spec.internal_scoring["price_weight"],
            "delivery_weight": spec.internal_scoring["delivery_weight"],
        },
    }


def _cmd_publish_feishu(payload: dict[str, Any]) -> dict[str, Any]:
    """One-click write-through to the Feishu bitable; degrades to dry-run without keys."""
    from services.task.main_agent.auto_report import publish_call_results_to_feishu
    from services.delivery.compare.rental_compare import RankedQuoteRow

    spec = _resolve_spec(payload)
    raw_results = payload.get("results")
    if not isinstance(raw_results, list) or not raw_results:
        raise ValueError("payload requires non-empty `results` array of CallResult objects")
    results = [CallResult.model_validate(r) for r in raw_results]

    ranked_rows = None
    raw_ranked = payload.get("ranked_rows")
    if isinstance(raw_ranked, list) and raw_ranked:
        # asdict() round-trip: rebuild the dataclass so auto_report keeps object access.
        ranked_rows = [RankedQuoteRow(**row) for row in raw_ranked]

    out = publish_call_results_to_feishu(
        spec,
        results,
        ranked_rows=ranked_rows,
        env=dict(os.environ),
    )
    # M8.5: keep the driver JSON lean — full memo lives at out["memo_path"].
    memo = out.get("memo_markdown")
    if memo and len(memo) > 1500:
        out["memo_markdown"] = memo[:1500] + "…（截断预览，完整见本地文件）"
    return {"ok": True, "publish": out}




def _cmd_profiles(_payload: dict[str, Any]) -> dict[str, Any]:
    """List available inquiry profiles from services/task/profiles/*.json (single source of truth)."""
    from services.task.main_agent.intake import list_profiles

    labels = {
        "plc_replacement": "国产 PLC 替代询价（对标西门子 S7-1200 G2）",
        "spider_robot_bracket": "蜘蛛手支架 · 勃肯特 D-1200 来图定制询价",
        "workstation_rental_dual": "工作站租赁 · 低配/高配双档询价",
        "workstation_rental": "工作站租赁 · 通用询价",
    }
    specs = list_profiles()
    return {
        "ok": True,
        "profiles": [
            {
                "profile_id": spec.profile_id,
                "label": labels.get(spec.profile_id, spec.objective[:28]),
                "spec": spec.model_dump(mode="json"),
            }
            for spec in specs
        ],
    }


def _cmd_prompt_preview(payload: dict[str, Any]) -> dict[str, Any]:
    """buyer-talk 4.10（B8）：配置台预览＝电话给主脑的同一份代码渲染。

    输入 {task: CallTaskSpec dump}（可带 mode 值不影响固定部分）；输出：
      static_prompt  电话每轮 system 的整通不变块（build_chat_brain_prompt 逐字）
      static_chars   其字数（预算 1200）
      guidelines     档案准则（when/do/on）与偏好（只读展示用）
    0-token、不调模型、不拨号。
    """
    from services.conversation.prompt_builder import build_chat_brain_prompt
    from services.task.schemas import CallTaskSpec

    task = CallTaskSpec.model_validate(payload.get("task") or {})
    static_prompt = build_chat_brain_prompt(task)
    # 唯一主路径：build_chat_brain_prompt 已直接包含静态头 + 偏好 + always 准则
    cfg = task.prompt_config
    budget_chars = len(static_prompt)
    guidelines = []
    preferences = None
    if cfg is not None:
        preferences = cfg.preferences.model_dump()
        guidelines = [
            {"id": g.id, "on": g.on, "when": g.when, "do": g.do}
            for g in cfg.guidelines
        ]
    return {
        "static_prompt": static_prompt,
        "static_chars": len(static_prompt),
        "budget_chars": budget_chars,
        "static_budget": 1200,
        "guidelines": guidelines,
        "preferences": preferences,
        "turn_variable_budget": 400,
        "target_fields": [
            {
                "id": f.id,
                "label": f.label,
                "priority": f.priority,
                "question_hint": f.question_hint,
                "completion_hint": f.completion_hint,
            }
            for f in task.target_fields
        ],
    }


def _load_sim_script_turns(script_name: str) -> list[str]:
    """Load customer turns from ROOT/scripts/sim-scripts/<script_name> with traversal guard."""
    name = str(script_name or "").strip()
    if (
        not name
        or not name.endswith(".json")
        or "/" in name
        or "\\" in name
        or ".." in name
        or Path(name).name != name
    ):
        raise ValueError(f"invalid script_name: {script_name!r}")
    sim_dir = (ROOT / "scripts" / "sim-scripts").resolve()
    target = (sim_dir / name).resolve()
    if target.parent != sim_dir or not target.is_file():
        raise ValueError(f"script not found: {name!r}")
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"script file must contain a JSON object: {name!r}")
    turns: list[str] = []
    opening_asr = str(data.get("opening_asr") or "").strip()
    if opening_asr:
        turns.append(opening_asr)
    raw_lines = data.get("lines")
    if isinstance(raw_lines, list):
        for line in raw_lines:
            text = str(line or "").strip()
            if text:
                turns.append(text)
    return turns


def _has_live_llm_credentials() -> bool:
    """Return True when an OpenAI-compatible LLM API key is configured in env."""
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    _base_url, api_key, _model = resolve_llm_endpoint()
    return bool(api_key)


def _call_draft_chat_completion(
    system_prompt: str,
    history: list[dict[str, str]],
    supplier_text: str,
    model: str,
) -> str:
    """Run one real OpenAI-compatible turn using the exact draft system_prompt."""
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    base_url, api_key, default_model = resolve_llm_endpoint()
    if not api_key:
        raise RuntimeError("missing_llm_api_key")
    import aiohttp

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt or "礼貌简洁完成询价。"}
    ]
    for item in history:
        speaker = str(item.get("speaker") or "").strip().lower()
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        role = "user" if speaker in ("customer", "user", "supplier") else "assistant"
        messages.append({"role": role, "content": text})
    if not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != supplier_text:
        messages.append({"role": "user", "content": supplier_text})

    resolved_model = (model or "").strip() or default_model
    body: dict[str, Any] = {
        "model": resolved_model,
        "messages": messages,
        "temperature": 0.2,
    }
    if "dashscope" in base_url.lower() or resolved_model.lower().startswith("qwen"):
        body["enable_thinking"] = False

    async def _call() -> str:
        timeout = aiohttp.ClientTimeout(total=25)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            async with http.post(
                f"{base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {api_key}"},
            ) as resp:
                data = await resp.json()
                if resp.status != 200:
                    raise RuntimeError(f"llm_status_{resp.status}: {str(data)[:200]}")
                return str(data["choices"][0]["message"]["content"] or "").strip()

    return asyncio.run(_call())


def _make_qa_llm_fn():
    """Build a fast non-reasoning LLM callable for post-call QA, or None when offline."""
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    base_url, api_key, default_model = resolve_llm_endpoint()
    if not api_key:
        return None
    try:
        import aiohttp  # noqa: F401
    except ImportError:
        return None

    import aiohttp

    qa_model = (
        os.environ.get("INQUIRY_QA_MODEL")
        or ("qwen-flash" if "dashscope" in base_url.lower() else default_model)
    )

    def _qa_complete(prompt: str) -> str:
        body: dict[str, Any] = {
            "model": qa_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }
        if "dashscope" in base_url.lower() or qa_model.lower().startswith("qwen"):
            body["enable_thinking"] = False

        async def _call() -> str:
            timeout = aiohttp.ClientTimeout(total=8)
            async with aiohttp.ClientSession(timeout=timeout) as http:
                async with http.post(
                    f"{base_url}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {api_key}"},
                ) as resp:
                    data = await resp.json()
                    if resp.status != 200:
                        raise RuntimeError(f"qa_llm_status_{resp.status}: {str(data)[:200]}")
                    return str(data["choices"][0]["message"]["content"] or "")

        return asyncio.run(_call())

    return _qa_complete


_PASS_COMPATIBLE_GRADES = frozenset({"A", "B", "C", "PASS"})
_FAIL_COMPATIBLE_GRADES = frozenset({"D", "E", "F", "FAIL"})


def _align_grade_for_expectation(
    actual_grade: str | None,
    expected_grade: str | None,
) -> str | None:
    """Converge A-F and PASS/FAIL vocabularies cleanly without causing false FAILs."""
    if not actual_grade or not expected_grade:
        return actual_grade
    act = str(actual_grade).strip().upper()
    exp = str(expected_grade).strip().upper()
    if act == exp:
        return actual_grade
    if exp == "PASS" and act in _PASS_COMPATIBLE_GRADES:
        return expected_grade
    if exp == "FAIL" and act in _FAIL_COMPATIBLE_GRADES:
        return expected_grade
    if act == "PASS" and exp in ("A", "B", "C"):
        return expected_grade
    if act == "FAIL" and exp in ("D", "E", "F"):
        return expected_grade
    return actual_grade


def _cmd_qa_analyze(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P3: customer-only anti-self-bias A-F QA + 5-dimension radar CallScore."""
    from services.conversation.scoring import evaluate_call_qa, score_call

    call_id = str(payload.get("call_id") or "").strip()
    if not call_id:
        raise ValueError("payload requires non-empty `call_id`")
    turns = payload.get("turns")
    if not isinstance(turns, list):
        raise ValueError("payload requires `turns` array")
    raw_duration = payload.get("duration_s")
    if isinstance(raw_duration, bool) or not isinstance(raw_duration, (int, float)):
        raise ValueError("payload requires numeric `duration_s`")
    duration_s = float(raw_duration)

    pre_disposition = payload.get("pre_disposition")
    if pre_disposition is not None:
        pre_disposition = str(pre_disposition)

    extraction_schema = payload.get("extraction_schema")
    if extraction_schema is not None and not isinstance(extraction_schema, dict):
        raise ValueError("`extraction_schema` must be an object")

    default_grade = str(payload.get("default_grade") or "C")
    use_offline = bool(payload.get("offline")) or os.environ.get("INQUIRY_QA_OFFLINE") == "1"
    llm_fn = None if use_offline else _make_qa_llm_fn()
    qa_report = evaluate_call_qa(
        call_id,
        turns,
        duration_s=duration_s,
        pre_disposition=pre_disposition,
        extraction_schema=extraction_schema,
        default_grade=default_grade,  # type: ignore[arg-type]
        llm_fn=llm_fn,
    )

    raw_result = payload.get("result")
    score_result = dict(raw_result) if isinstance(raw_result, dict) else {}
    score_result.setdefault("duration_s", duration_s)
    if pre_disposition is not None:
        score_result.setdefault("pre_disposition", pre_disposition)
    score_result.setdefault("qa_grade", qa_report.grade)
    call_score = score_call(call_id, transcript=turns, result=score_result)

    out: dict[str, Any] = {
        "ok": True,
        "qa_report": asdict(qa_report),
        "score": asdict(call_score),
    }
    if payload.get("save"):
        db_path = payload.get("db_path") or None
        cp_save_qa_report(call_id, qa_report, score=call_score, db_path=db_path)
        out["saved"] = True
    return out


def _cmd_eval_compare(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P3: run <= 6x6 prompt x model comparison matrix (draft-aware live or offline)."""
    from services.conversation.simulated_call import run_comparison_matrix

    prompts = payload.get("prompts")
    if not isinstance(prompts, list):
        raise ValueError("payload requires `prompts` array")
    models = payload.get("models")
    if not isinstance(models, list):
        raise ValueError("payload requires `models` array")

    script_name = str(payload.get("script_name") or "").strip()
    script_turns = payload.get("script_turns")
    if script_turns is None:
        script_turns = _load_sim_script_turns(script_name) if script_name else []
    elif not isinstance(script_turns, list):
        raise ValueError("`script_turns` must be an array")

    force_offline = bool(payload.get("offline")) or os.environ.get("EVAL_COMPARE_OFFLINE") == "1"
    responder_factory = None
    if not force_offline and _has_live_llm_credentials():

        def _draft_responder_factory(prompt_variant: Any, model: str):
            system_prompt = str(getattr(prompt_variant, "system_prompt", "") or "")

            def _reply(history: list[dict[str, Any]], supplier_text: str) -> str:
                return _call_draft_chat_completion(
                    system_prompt,
                    history,
                    supplier_text,
                    model,
                )

            _reply.__name__ = f"live_draft_{getattr(prompt_variant, 'id', 'draft')}_{model}"
            return _reply

        responder_factory = _draft_responder_factory

    comparison_result = run_comparison_matrix(
        prompts,
        models,
        script_turns,
        responder_factory=responder_factory,
    )
    result_dict = asdict(comparison_result)

    if payload.get("save"):
        db_path = payload.get("db_path") or None
        cp_save_eval_run(
            comparison_result.run_id,
            script_name=script_name or "inline",
            prompt_count=len(prompts),
            model_count=len(models),
            ok_cells=comparison_result.ok_cells,
            error_cells=comparison_result.error_cells,
            summary={
                "total_cells": comparison_result.total_cells,
                "ok_cells": comparison_result.ok_cells,
                "error_cells": comparison_result.error_cells,
            },
            db_path=db_path,
        )

    return {"ok": True, "result": result_dict}


def _cmd_eval_boundary_step(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P3: simulate one boundary event (no_response / noise / hangup) via SkillEngine."""
    from services.conversation.simulated_call import simulate_boundary_event

    event = str(payload.get("event") or "").strip()
    if not event:
        raise ValueError("payload requires non-empty `event`")
    raw_state = payload.get("state")
    if raw_state is not None and not isinstance(raw_state, dict):
        raise ValueError("`state` must be an object")

    state_copy: dict[str, Any] = {
        "silence_hits": int((raw_state or {}).get("silence_hits", 0) or 0),
    }
    result = simulate_boundary_event(event, state=state_copy)  # type: ignore[arg-type]
    # Never serialize state_copy["engine"] (SkillEngine instance) back to JSON.
    safe_state = {
        "silence_hits": int(state_copy.get("silence_hits", 0) or 0),
    }
    return {"ok": True, "result": result, "state": safe_state}


def _cmd_eval_scripts_list(_payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P3: list built-in simulation scripts under scripts/sim-scripts/*.json."""
    sim_dir = ROOT / "scripts" / "sim-scripts"
    scripts: list[dict[str, Any]] = []
    if sim_dir.is_dir():
        for path in sorted(sim_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            lines = data.get("lines") if isinstance(data.get("lines"), list) else []
            opening_asr = str(data.get("opening_asr") or "").strip()
            scripts.append(
                {
                    "name": path.name,
                    "comment": str(data.get("_comment") or ""),
                    "lines_count": len(lines),
                    "has_opening_asr": bool(opening_asr),
                }
            )
    return {"ok": True, "scripts": scripts}


def _cmd_eval_runs_list(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P3: list saved comparison matrix eval runs from SQLite checkpointer."""
    limit = int(payload.get("limit", 50))
    offset = int(payload.get("offset", 0))
    db_path = payload.get("db_path") or None
    runs = cp_list_eval_runs(limit=limit, offset=offset, db_path=db_path)
    return {"ok": True, "runs": runs}


def _cmd_skills_catalog(_payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P2: return 22x34 trigger/action catalog and 8 default outbound skill templates."""
    from services.conversation.skill_registry import (
        export_default_outbound_skills,
        export_skill_catalog,
    )

    return {
        "ok": True,
        "catalog": export_skill_catalog(),
        "default_skills": export_default_outbound_skills(),
    }


def _cmd_skills_list(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P2: list persisted skill groups and skill items from SQLite."""
    db_path = payload.get("db_path") or None
    group_id = payload.get("group_id") or None
    groups = cp_list_skill_groups(db_path=db_path)
    items = cp_list_skill_items(group_id=group_id, db_path=db_path)
    return {"ok": True, "groups": groups, "items": items}


def _cmd_skills_save(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P2: persist one skill group and/or validated skill item."""
    db_path = payload.get("db_path") or None
    out: dict[str, Any] = {"ok": True}
    raw_group = payload.get("group")
    raw_item = payload.get("item")
    if raw_group is None and raw_item is None:
        raise ValueError("payload requires `group` and/or `item`")
    if raw_group is not None:
        if not isinstance(raw_group, dict):
            raise ValueError("`group` must be an object")
        gid = str(raw_group.get("group_id") or raw_group.get("id") or "").strip()
        if not gid:
            raise ValueError("`group` requires non-empty `group_id`")
        out["group"] = cp_save_skill_group(
            gid,
            name=str(raw_group.get("name") or gid),
            description=str(raw_group.get("description") or ""),
            enabled=bool(raw_group.get("enabled", True)),
            db_path=db_path,
        )
    if raw_item is not None:
        if not isinstance(raw_item, dict):
            raise ValueError("`item` must be an object")
        out["item"] = cp_save_skill_item(
            raw_item,
            group_id=raw_item.get("group_id"),
            db_path=db_path,
        )
    return out


def _cmd_plugins_list(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P2: list persisted Webhook/Client/MCP plugin configs."""
    db_path = payload.get("db_path") or None
    kind = payload.get("kind") or None
    plugins = cp_list_plugin_configs(kind=kind, db_path=db_path)
    return {"ok": True, "plugins": plugins}


def _cmd_plugins_save(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P2: validate and persist one Webhook/Client/MCP plugin config."""
    db_path = payload.get("db_path") or None
    raw_plugin = payload.get("plugin")
    if not isinstance(raw_plugin, dict):
        raise ValueError("payload requires `plugin` object")
    saved = cp_save_plugin_config(raw_plugin, db_path=db_path)
    return {"ok": True, "plugin": saved}


def _cmd_plugins_test(payload: dict[str, Any]) -> dict[str, Any]:
    """CCGPT P2: mock-execute a plugin config with zero network access."""
    from services.conversation.skill_registry import mock_execute_plugin

    raw_plugin = payload.get("plugin")
    if not isinstance(raw_plugin, dict):
        raise ValueError("payload requires `plugin` object")
    sample_input = payload.get("sample_input")
    if sample_input is not None and not isinstance(sample_input, dict):
        raise ValueError("`sample_input` must be an object")
    res = mock_execute_plugin(raw_plugin, sample_input=sample_input)
    return {"ok": True, "result": res}


# ---------------------------------------------------------------------------
# CCGPT P4: CRM lead pool, blacklist, redial queue, outreach logs, KB review, KPI
# ---------------------------------------------------------------------------


def _cmd_crm_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    db_path = payload.get("db_path") or None
    grade = payload.get("grade") or None
    tag = payload.get("tag") or None
    search = payload.get("search") or None
    limit = int(payload.get("limit", 200))
    with CrmStore(db_path=db_path) as store:
        leads = store.list_leads(grade=grade, tag=tag, search=search, limit=limit)
        blacklist = store.list_blacklist()
        outreach_logs = store.list_outreach_logs(limit=100)
    return {
        "ok": True,
        "leads": leads,
        "blacklist": blacklist,
        "outreach_logs": outreach_logs,
    }


def _cmd_crm_filter_run(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    spec = payload.get("spec")
    filter_id = payload.get("filter_id")
    with CrmStore(db_path=payload.get("db_path") or None) as store:
        if filter_id:
            leads = store.run_saved_filter(str(filter_id))
        elif isinstance(spec, dict):
            leads = store.filter_leads(spec, limit=int(payload.get("limit", 500)))
        else:
            raise ValueError("payload requires `spec` object or `filter_id`")
    return {"ok": True, "leads": leads}


def _cmd_crm_filter_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    spec = payload.get("spec")
    if not isinstance(spec, dict):
        raise ValueError("payload requires `spec` object")
    with CrmStore(db_path=payload.get("db_path") or None) as store:
        saved = store.save_filter(str(payload.get("name") or ""), spec, filter_id=payload.get("filter_id"))
    return {"ok": True, "filter": saved}


def _cmd_crm_filter_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    with CrmStore(db_path=payload.get("db_path") or None) as store:
        filters = store.list_filters()
    return {"ok": True, "filters": filters}


def _cmd_crm_stage_update(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    phone = str(payload.get("phone") or "").strip()
    to_stage = str(payload.get("to_stage") or "").strip()
    if not phone or not to_stage:
        raise ValueError("payload requires `phone` and `to_stage`")
    with CrmStore(db_path=payload.get("db_path") or None) as store:
        lead = store.update_stage(
            phone,
            to_stage,
            owner=str(payload.get("owner") or ""),
            note=str(payload.get("note") or ""),
        )
    return {"ok": True, "lead": lead}


def _cmd_crm_follow_logs(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    phone = str(payload.get("phone") or "").strip()
    if not phone:
        raise ValueError("payload requires non-empty `phone`")
    with CrmStore(db_path=payload.get("db_path") or None) as store:
        logs = store.list_follow_logs(phone)
    return {"ok": True, "logs": logs}


def _cmd_crm_report(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    with CrmStore(db_path=payload.get("db_path") or None) as store:
        report = store.compute_crm_report(goal_target=int(payload.get("goal_target") or 10))
    return {"ok": True, "report": report}


def _cmd_crm_push_to_campaign(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    campaign_id = str(payload.get("campaign_id") or "").strip()
    phones = payload.get("phones")
    if not campaign_id or not isinstance(phones, list):
        raise ValueError("payload requires `campaign_id` and `phones` array")
    with CrmStore(db_path=payload.get("db_path") or None) as store:
        result = store.push_to_campaign(campaign_id, [str(p) for p in phones])
    return {"ok": True, "result": result}


def _cmd_crm_import(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValueError("payload requires `rows` array")
    db_path = payload.get("db_path") or None
    with CrmStore(db_path=db_path) as store:
        res = store.import_leads(rows)
    return {"ok": True, "result": asdict(res)}


def _cmd_crm_blacklist_toggle(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    phone = str(payload.get("phone") or "").strip()
    if not phone:
        raise ValueError("payload requires non-empty `phone`")
    blocked = bool(payload.get("blocked", True))
    reason = str(payload.get("reason") or "")
    db_path = payload.get("db_path") or None
    with CrmStore(db_path=db_path) as store:
        entry = store.set_blacklist(phone, blocked=blocked, reason=reason)
    return {"ok": True, "entry": entry}


def _cmd_redial_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    db_path = payload.get("db_path") or None
    status = payload.get("status") or None
    limit = int(payload.get("limit", 200))
    with CrmStore(db_path=db_path) as store:
        jobs = store.list_redial_jobs(status=status, limit=limit)
    return {"ok": True, "jobs": jobs}


def _cmd_outreach_send_test(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore
    from services.delivery.outreach_adapters import OutreachDispatcher

    event = str(payload.get("event") or "A_intent").strip()
    raw_payload = payload.get("payload")
    if raw_payload is not None and not isinstance(raw_payload, dict):
        raise ValueError("`payload` must be an object")
    db_path = payload.get("db_path") or None
    with CrmStore(db_path=db_path) as store:
        dispatcher = OutreachDispatcher(store=store)
        records = dispatcher.dispatch(event, raw_payload or {})
    return {"ok": True, "records": [asdict(r) for r in records]}


def _cmd_kb_candidates_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    db_path = payload.get("db_path") or None
    status = payload.get("status") or None
    with CrmStore(db_path=db_path) as store:
        candidates = store.list_kb_candidates(status=status)
    return {"ok": True, "candidates": candidates}


def _cmd_kb_candidate_review(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    candidate_id = str(payload.get("candidate_id") or "").strip()
    action = str(payload.get("action") or "").strip()
    if not candidate_id:
        raise ValueError("payload requires non-empty `candidate_id`")
    if action not in ("approve", "reject"):
        raise ValueError("`action` must be 'approve' or 'reject'")
    db_path = payload.get("db_path") or None
    with CrmStore(db_path=db_path) as store:
        candidate = store.review_kb_candidate(candidate_id, action)  # type: ignore[arg-type]
    return {"ok": True, "candidate": candidate}


def _cmd_dashboard_kpi(payload: dict[str, Any]) -> dict[str, Any]:
    from services.delivery.crm_store import CrmStore

    direction = str(payload.get("direction") or "outbound").strip()
    if direction not in ("outbound", "inbound"):
        direction = "outbound"
    db_path = payload.get("db_path") or None
    with CrmStore(db_path=db_path) as store:
        kpi = store.compute_dashboard_kpis(direction=direction)  # type: ignore[arg-type]
    return {"ok": True, "kpi": kpi}


# ---------------------------------------------------------------------------
# CCGPT S1: First-class Agents & AgentGroups
# ---------------------------------------------------------------------------


def _cmd_agents_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore
    from services.task.main_agent.intake import list_profiles

    db_path = payload.get("db_path") or None
    group_id = payload.get("group_id") or None
    status = payload.get("status") or None
    direction = payload.get("direction") or None
    search = payload.get("search") or None
    with AgentStore(db_path=db_path) as store:
        agents = [
            a.model_dump(mode="json")
            for a in store.list_agents(
                group_id=group_id,
                status=status,
                direction=direction,
                query=search,
            )
        ]
        groups = store.list_groups()
    profiles = [
        {"profile_id": spec.profile_id, "objective": spec.objective}
        for spec in list_profiles()
    ]
    return {"ok": True, "agents": agents, "groups": groups, "profiles": profiles}


def _cmd_agents_get(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore

    agent_id = str(payload.get("agent_id") or "").strip()
    if not agent_id:
        raise ValueError("payload requires non-empty `agent_id`")
    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        agent = store.get_agent(agent_id)
    if agent is None:
        return {"ok": False, "error": "agent_not_found"}
    return {"ok": True, "agent": agent.model_dump(mode="json")}


def _cmd_agents_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore

    db_path = payload.get("db_path") or None
    raw_agent = payload.get("agent")
    request_text = payload.get("request")
    with AgentStore(db_path=db_path) as store:
        if raw_agent is None and request_text is not None:
            record = store.create_from_request(
                str(request_text),
                name=payload.get("name"),
                direction=payload.get("direction") or "outbound",
                group_id=payload.get("group_id") or "default",
                mode=payload.get("mode") or "auto",
            )
        else:
            if not isinstance(raw_agent, dict):
                raise ValueError("payload requires `agent` object or `request`")
            agent_id = str(raw_agent.get("agent_id") or "").strip()
            existing = store.get_agent(agent_id) if agent_id else None
            if existing is not None:
                merged = existing.model_dump(mode="json")
                merged.update(raw_agent)
                record = store.save_agent(merged)
            else:
                record = store.save_agent(raw_agent)
    return {"ok": True, "agent": record.model_dump(mode="json")}


def _cmd_agents_clone_template(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore

    profile_id = str(payload.get("profile_id") or "").strip()
    if not profile_id:
        raise ValueError("payload requires non-empty `profile_id`")
    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        record = store.clone_from_profile(
            profile_id,
            name=payload.get("name"),
            group_id=payload.get("group_id") or "default",
            direction=payload.get("direction") or "outbound",
        )
    return {"ok": True, "agent": record.model_dump(mode="json")}


def _cmd_agents_publish(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore

    agent_id = str(payload.get("agent_id") or "").strip()
    if not agent_id:
        raise ValueError("payload requires non-empty `agent_id`")
    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        try:
            record = store.publish_agent(agent_id)
        except ValueError as exc:
            if str(exc) == "opening_template_required":
                return {"ok": False, "error": "opening_template_required"}
            if str(exc).startswith("Unknown agent:"):
                return {"ok": False, "error": "agent_not_found"}
            raise
    return {"ok": True, "agent": record.model_dump(mode="json")}


def _cmd_agents_delete(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore

    agent_id = str(payload.get("agent_id") or "").strip()
    if not agent_id:
        raise ValueError("payload requires non-empty `agent_id`")
    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        deleted = store.delete_agent(agent_id)
    return {"ok": True, "deleted": deleted}


def _cmd_agent_groups_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.agent_store import AgentStore

    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        groups = store.list_groups()
    return {"ok": True, "groups": groups}


def _cmd_agent_groups_save(payload: dict[str, Any]) -> dict[str, Any]:
    from uuid import uuid4
    from services.task.agent_store import AgentStore

    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("group name is required")
    group_id = str(payload.get("group_id") or "").strip() or f"grp_{uuid4().hex[:8]}"
    description = str(payload.get("description") or "")
    sort_order = int(payload.get("sort_order") or 0)
    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        group = store.save_group(
            group_id,
            name=name,
            description=description,
            sort_order=sort_order,
        )
    return {"ok": True, "group": group}


def _cmd_campaigns_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import list_campaign_groups, list_campaigns

    db_path = payload.get("db_path") or None
    group_id = payload.get("group_id") or None
    status = payload.get("status") or None
    return {
        "ok": True,
        "campaigns": list_campaigns(group_id=group_id, status=status, db_path=db_path),
        "groups": list_campaign_groups(db_path=db_path),
    }


def _cmd_campaigns_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import create_campaign, save_campaign_group

    db_path = payload.get("db_path") or None
    raw_group = payload.get("group")
    if isinstance(raw_group, dict):
        gid = str(raw_group.get("group_id") or "").strip() or "default"
        grp = save_campaign_group(
            gid,
            name=str(raw_group.get("name") or gid),
            description=str(raw_group.get("description") or ""),
            sort_order=int(raw_group.get("sort_order", 0)),
            db_path=db_path,
        )
        if not payload.get("campaign"):
            return {"ok": True, "group": grp}

    raw_camp = payload.get("campaign")
    if not isinstance(raw_camp, dict):
        raise ValueError("payload requires `campaign` or `group` object")

    saved = create_campaign(
        name=str(raw_camp.get("name") or ""),
        agent_id=str(raw_camp.get("agent_id") or ""),
        group_id=str(raw_camp.get("group_id") or "default"),
        leads=list(raw_camp.get("leads") or []),
        is_test=bool(raw_camp.get("is_test", False)),
        dry_run=bool(raw_camp.get("dry_run", True)),
        config=dict(raw_camp.get("config") or {}),
        campaign_id=raw_camp.get("campaign_id"),
        db_path=db_path,
    )
    return {"ok": True, "campaign": saved}


def _cmd_campaigns_status(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import update_campaign_status

    db_path = payload.get("db_path") or None
    campaign_id = str(payload.get("campaign_id") or "").strip()
    new_status = str(payload.get("status") or "").strip()
    if not campaign_id or not new_status:
        raise ValueError("payload requires `campaign_id` and `status`")
    res = update_campaign_status(campaign_id, new_status, db_path=db_path)  # type: ignore[arg-type]
    if not res.get("ok"):
        return {
            "ok": True,
            "started": False,
            "error": res.get("error"),
            "detail": res.get("detail", ""),
        }
    return {"ok": True, "started": True, "campaign": res["campaign"]}


def _cmd_workbench_stats(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import aggregate_workbench_stats

    db_path = payload.get("db_path") or None
    granularity = str(payload.get("granularity") or "day")
    if granularity not in ("day", "month", "year"):
        granularity = "day"
    include_test = bool(payload.get("include_test", True))
    stats = aggregate_workbench_stats(
        granularity=granularity,  # type: ignore[arg-type]
        include_test=include_test,
        db_path=db_path,
    )
    return {"ok": True, "stats": stats}


def _cmd_risk_rules_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import get_call_time_rule, list_risk_rules

    db_path = payload.get("db_path") or None
    return {
        "ok": True,
        "rules": list_risk_rules(db_path=db_path),
        "call_time": get_call_time_rule("default", db_path=db_path),
    }


def _cmd_risk_rules_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import save_risk_rule

    db_path = payload.get("db_path") or None
    raw_rule = payload.get("rule")
    if not isinstance(raw_rule, dict):
        raise ValueError("payload requires `rule` object")
    return {"ok": True, "rule": save_risk_rule(raw_rule, db_path=db_path)}


def _cmd_qa_templates_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import list_qa_templates

    db_path = payload.get("db_path") or None
    return {"ok": True, "templates": list_qa_templates(db_path=db_path)}


def _cmd_qa_templates_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import save_qa_template

    db_path = payload.get("db_path") or None
    raw_tpl = payload.get("template")
    if not isinstance(raw_tpl, dict):
        raise ValueError("payload requires `template` object")
    return {"ok": True, "template": save_qa_template(raw_tpl, db_path=db_path)}


def _cmd_call_time_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.campaign_store import save_call_time_rule

    db_path = payload.get("db_path") or None
    raw_rule = payload.get("rule")
    if not isinstance(raw_rule, dict):
        raise ValueError("payload requires `rule` object")
    return {"ok": True, "call_time": save_call_time_rule(raw_rule, db_path=db_path)}


# ---------------------------------------------------------------------------
# CCGPT S3: Knowledge bases, sentence-boundary chunking, intentions, templates
# ---------------------------------------------------------------------------


def _cmd_kb_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    kb_id = payload.get("kb_id") or None
    with KnowledgeStore(db_path=db_path) as store:
        bases = store.list_knowledge_bases()
        items = store.list_kb_items(kb_id=kb_id)
    return {"ok": True, "bases": bases, "items": items}


def _cmd_kb_base_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        kb = store.save_knowledge_base(
            name=str(payload.get("name") or ""),
            description=str(payload.get("description") or ""),
            kb_id=payload.get("kb_id"),
            sort_order=int(payload.get("sort_order") or 0),
        )
    return {"ok": True, "kb": kb}


def _cmd_kb_base_delete(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    kb_id = str(payload.get("kb_id") or "").strip()
    if not kb_id:
        raise ValueError("payload requires non-empty `kb_id`")
    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        deleted = store.delete_knowledge_base(kb_id)
    return {"ok": True, "deleted": deleted}


def _cmd_kb_item_add_qa(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    kb_id = str(payload.get("kb_id") or "").strip()
    if not kb_id:
        raise ValueError("payload requires non-empty `kb_id`")
    with KnowledgeStore(db_path=db_path) as store:
        item = store.add_qa_item(
            kb_id,
            question=str(payload.get("question") or ""),
            answer=str(payload.get("answer") or ""),
        )
    return {"ok": True, "item": item}


def _cmd_kb_item_add_doc(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    kb_id = str(payload.get("kb_id") or "").strip()
    if not kb_id:
        raise ValueError("payload requires non-empty `kb_id`")
    with KnowledgeStore(db_path=db_path) as store:
        chunks = store.add_document(
            kb_id,
            title=str(payload.get("title") or ""),
            content=str(payload.get("content") or ""),
            max_chars=int(payload.get("max_chars") or 500),
            overlap=int(payload.get("overlap") or 50),
        )
    return {"ok": True, "chunks": chunks}


def _cmd_kb_item_delete(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    item_id = str(payload.get("item_id") or "").strip()
    if not item_id:
        raise ValueError("payload requires non-empty `item_id`")
    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        deleted = store.delete_kb_item(item_id)
    return {"ok": True, "deleted": deleted}


def _cmd_kb_search(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    query = str(payload.get("query") or "")
    kb_id = payload.get("kb_id") or None
    limit = int(payload.get("limit") or 10)
    with KnowledgeStore(db_path=db_path) as store:
        results = store.search_kb(query, kb_id=kb_id, limit=limit)
    return {"ok": True, "results": results}


def _cmd_intentions_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    scope = payload.get("scope") or None
    with KnowledgeStore(db_path=db_path) as store:
        groups = store.list_intention_groups(scope=scope)
    return {"ok": True, "groups": groups}


def _cmd_intentions_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        group = store.save_intention_group(
            group_id=payload.get("group_id"),
            name=str(payload.get("name") or ""),
            scope=payload.get("scope") or "public",
            fallback_grade=str(payload.get("fallback_grade") or "C"),
            tags=payload.get("tags"),
        )
    return {"ok": True, "group": group}


def _cmd_intentions_delete(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    group_id = str(payload.get("group_id") or "").strip()
    if not group_id:
        raise ValueError("payload requires non-empty `group_id`")
    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        deleted = store.delete_intention_group(group_id)
    return {"ok": True, "deleted": deleted}


def _cmd_prompt_templates_list(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    category = payload.get("category") or None
    with KnowledgeStore(db_path=db_path) as store:
        templates = store.list_prompt_templates(category=category)
    return {"ok": True, "templates": templates}


def _cmd_prompt_templates_save(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        tpl = store.save_prompt_template(
            template_id=payload.get("template_id"),
            name=str(payload.get("name") or ""),
            category=str(payload.get("category") or "outbound"),
            description=str(payload.get("description") or ""),
            content=str(payload.get("content") or ""),
        )
    return {"ok": True, "template": tpl}


def _cmd_opening_preview(payload: dict[str, Any]) -> dict[str, Any]:
    """开场白模板渲染（W1 Day 1 一键试听）：真机、文字模拟、网页试听共用唯一入口。"""
    from services.conversation.prompt_builder import render_opening_text

    variables = payload.get("variables") or {}
    if not isinstance(variables, dict):
        raise ValueError("`variables` must be an object of string values")
    rendered = render_opening_text(
        str(payload.get("opening_template") or ""),
        variables,
        fallback_objective=str(payload.get("fallback_objective") or ""),
        fallback_identity=str(payload.get("fallback_identity") or ""),
    )
    return {
        "ok": True,
        "rendered_text": rendered,
        "placeholder_leaks": rendered.count("{") + rendered.count("}"),
    }


def _cmd_prompt_templates_delete(payload: dict[str, Any]) -> dict[str, Any]:
    from services.task.knowledge_store import KnowledgeStore

    template_id = str(payload.get("template_id") or "").strip()
    if not template_id:
        raise ValueError("payload requires non-empty `template_id`")
    db_path = payload.get("db_path") or None
    with KnowledgeStore(db_path=db_path) as store:
        deleted = store.delete_prompt_template(template_id)
    return {"ok": True, "deleted": deleted}


# ---------------------------------------------------------------------------
# W1 Day 2：坏案例台词本双模式存储 + 方案 B 四桶分诊闭环（eval-scripts-*）。
# 注意：与上方旧命令 `eval_scripts_list`（scripts/sim-scripts 内置台词本清单）无关，
# 新命令一律用连字符命名，互不冲突。业务逻辑全部在
# services/conversation/eval_script_store.py，这里只做 payload ↔ store 的薄映射。
# ---------------------------------------------------------------------------


def _execute_script_simulation(
    script: dict[str, Any],
    *,
    db_path: str | None = None,
    agent_id: str | None = None,
    max_turns: int | None = None,
    out_dir: Path | None = None,
    agent_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """复跑一例坏案例台词本（离线文字模拟），返回 ``run_result`` 形状的一通结果。

    模块级可替换钩子：``eval-scripts-run`` 的 ``execute`` 分支与采纳前基线/采纳后
    回归都只经由本函数进入模拟，测试 monkeypatch 这里即可，绝不触网。
    复用 ``scripts/sim_call.py`` 同一条链路（``simulated_call.run_simulated_call``
    + ``ScriptedSupplier`` 照本念）；有模型 Key 时走真主脑/真记账/评审，没有时
    回落 DeterministicDemoResponder + 规则记账 + 无评审（0-token 确定性）。

    ``agent_snapshot``（更正 #2）：采纳回归的基线阶段传入「改前」整档
    ``model_dump()``，模拟按快照配置编译（``AgentStore.compile_agent_record_to_call_spec``），
    完全跳过 store 读——保证 PASS→FAIL 对照的基线真的是采纳前的行为；
    缺省 ``None`` 走 ``agent_id`` 的 store 读（= 当时已保存配置）。

    ``hung_up_at_turn``（裁定 B）：只在客户还有台词没念完（``turn_count <
    len(lines)``）时记挂断轮数；台词念完才结束（对方台词耗尽 / 主脑自然道别）
    是剧本设计，一律 ``None``。
    ``qa_grade``：评审跑过且计分成功时给 ``"PASS"``/``"FAIL"``（评审总分 ≥7 为
    PASS），否则 ``None``——``expected_grade`` 的词表就是 PASS/FAIL（判分不区分
    大小写）。
    """
    from datetime import datetime

    from services.conversation import simulated_call as sc
    from services.conversation.text_sim import (
        DeterministicDemoResponder,
        OpenAICompatibleResponder,
    )
    from services.ledger.goal_manager.ledger import RESOLVED_STATUSES
    from services.ledger.phone_agent import (
        HeuristicRuleExtractor,
        OpenAICompatibleExtractor,
        PhoneSessionCore,
    )
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    lines = [
        str(line or "").strip()
        for line in (script.get("lines") or [])
        if str(line or "").strip()
    ]
    if not lines:
        raise ValueError("script_has_no_lines")

    task = None
    if agent_snapshot is not None:
        # 快照路径：按「改前」整档编译，完全跳过 store 读（更正 #2）。
        from services.task.agent_store import AgentRecord, AgentStore

        task = AgentStore.compile_agent_record_to_call_spec(
            AgentRecord.model_validate(agent_snapshot)
        )
    elif agent_id:
        from services.task.agent_store import AgentStore

        agents = AgentStore(db_path=db_path)
        try:
            if agents.get_agent(agent_id) is not None:
                task = agents.compile_agent_to_call_spec(agent_id)
        finally:
            agents.close()
    if task is None:
        task = sc.load_default_task()

    _base_url, api_key, _model = resolve_llm_endpoint()
    online = bool(api_key)
    brain = (
        OpenAICompatibleResponder(model=sc.DEFAULT_BRAIN_MODEL)
        if online
        else DeterministicDemoResponder()
    )
    session = PhoneSessionCore(
        task,
        extractor=(
            OpenAICompatibleExtractor(model=sc.DEFAULT_LEDGER_MODEL)
            if online
            else HeuristicRuleExtractor()
        ),
    )
    judge = sc.JudgeClient() if online else None
    resolved_out_dir = out_dir or (
        ROOT / "data" / "sim-calls" / "eval-scripts"
        / datetime.now().strftime("%Y%m%d-%H%M%S")
    )

    call = asyncio.run(
        sc.run_simulated_call(
            persona_id="terse",
            stock_id="in",
            out_dir=resolved_out_dir,
            task=task,
            brain=brain,
            supplier=sc.ScriptedSupplier(lines),
            judge=judge,
            do_judge=judge is not None,
            ledger_model=sc.DEFAULT_LEDGER_MODEL if online else None,
            max_turns=max_turns or max(len(lines) + 4, 8),
            echo=None,
            core=session,
        )
    )

    # hung_up_at_turn（裁定 B）：客户还有台词没念完（turn_count < len(lines)）
    # 才算提前挂断，记录结束时的轮数；台词念完才结束（台词耗尽 / 自然道别）
    # 是剧本设计，不算挂断。
    hung_up_at_turn = (
        call["turn_count"] if call["turn_count"] < len(lines) else None
    )
    judge_out = call.get("judge") or {}
    qa_grade = (
        ("PASS" if judge_out.get("pass") else "FAIL")
        if judge_out.get("status") == "ok"
        else None
    )
    extracted_fields = {
        goal.field_id: goal.value
        for goal in session.ledger.goals.values()
        if goal.status in RESOLVED_STATUSES
        and not goal.is_alternative
        and goal.value is not None
    }
    return {
        "hung_up_at_turn": hung_up_at_turn,
        "qa_grade": qa_grade,
        "extracted_fields": extracted_fields,
    }


def _cmd_eval_script_list(payload: dict[str, Any]) -> dict[str, Any]:
    """坏案例台词本清单 / 单条（连字符新链路；与旧命令 eval_scripts_list 无关）。"""
    from services.conversation.eval_script_store import EvalScriptStore

    db_path = payload.get("db_path") or None
    script_id = str(payload.get("script_id") or "").strip()
    with EvalScriptStore(db_path=db_path) as store:
        if script_id:
            record = store.get_script(script_id)
            if record is None:
                return {"ok": False, "error": "script_not_found"}
            return {"ok": True, "script": record.model_dump(mode="json")}
        agent_id = str(payload.get("agent_id") or "").strip() or None
        limit = int(payload.get("limit", 50))
        scripts = store.list_scripts(agent_id=agent_id, limit=limit)
    return {"ok": True, "scripts": [s.model_dump(mode="json") for s in scripts]}


def _cmd_eval_script_save(payload: dict[str, Any]) -> dict[str, Any]:
    """保存（``script`` 记录）或从通话逐字稿提取（``transcript``）坏案例台词本。"""
    from services.conversation.eval_script_store import EvalScriptStore

    db_path = payload.get("db_path") or None
    with EvalScriptStore(db_path=db_path) as store:
        raw_script = payload.get("script")
        if isinstance(raw_script, dict):
            record = store.save_script(raw_script)
            return {"ok": True, "script": record.model_dump(mode="json")}
        transcript = payload.get("transcript")
        if isinstance(transcript, list):
            session_id = str(payload.get("session_id") or "").strip()
            title = str(payload.get("title") or "").strip()
            agent_id = str(payload.get("agent_id") or "").strip()
            if not session_id or not title:
                raise ValueError(
                    "payload requires `session_id` and `title` with `transcript`"
                )
            record = store.extract_from_call(
                session_id,
                transcript,
                title=title,
                agent_id=agent_id,
                expectations=payload.get("expectations"),
            )
            return {"ok": True, "script": record.model_dump(mode="json")}
    raise ValueError("payload requires `script` object or `transcript` array")


def _cmd_eval_script_export(payload: dict[str, Any]) -> dict[str, Any]:
    """导出与 ``scripts/sim_call.py --script-file`` 100% 兼容的台词本 JSON。"""
    from services.conversation.eval_script_store import EvalScriptStore

    script_id = str(payload.get("script_id") or "").strip()
    if not script_id:
        raise ValueError("payload requires non-empty `script_id`")
    with EvalScriptStore(db_path=payload.get("db_path") or None) as store:
        script_json = store.export_sim_call_json(script_id)
    return {"ok": True, "script_json": script_json}


def _cmd_eval_script_run(payload: dict[str, Any]) -> dict[str, Any]:
    """双模式判分：注入 ``run_result`` 直接判分（离线确定性）；``execute=true``
    走离线模拟复跑（经 ``_execute_script_simulation`` 钩子）后判分。"""
    from services.conversation.eval_script_store import (
        EvalScriptStore,
        evaluate_script_expectations,
    )

    script_id = str(payload.get("script_id") or "").strip()
    if not script_id:
        raise ValueError("payload requires non-empty `script_id`")
    db_path = payload.get("db_path") or None

    with EvalScriptStore(db_path=db_path) as store:
        record = store.get_script(script_id)
        if record is None:
            raise KeyError(f"eval_script not found: {script_id}")
        raw_run_result = payload.get("run_result")
        if isinstance(raw_run_result, dict):
            run_result = raw_run_result
        elif payload.get("execute"):
            script_json = store.export_sim_call_json(script_id)
            run_result = _execute_script_simulation(
                script_json,
                db_path=db_path,
                agent_id=record.agent_id or None,
            )
        else:
            raise ValueError("run_result_or_execute_required")

    eval_input = dict(run_result)
    if record.expectations.expected_grade is not None and eval_input.get("qa_grade") is not None:
        eval_input["qa_grade"] = _align_grade_for_expectation(
            eval_input.get("qa_grade"),
            record.expectations.expected_grade,
        )
    grade = evaluate_script_expectations(eval_input, record.expectations)
    return {
        "ok": True,
        "script_id": script_id,
        "passed": grade["passed"],
        "diffs": grade["diffs"],
        "run_result": run_result,
    }


def _cmd_eval_script_diagnose(payload: dict[str, Any]) -> dict[str, Any]:
    """四桶白盒分诊：``use_llm`` 缺省/false 走离线规则兜底（0-token）。"""
    from services.conversation.eval_script_store import diagnose_bad_case

    script_id = str(payload.get("script_id") or "").strip()
    if not script_id:
        raise ValueError("payload requires non-empty `script_id`")
    trace_turns = payload.get("trace_turns")
    if not isinstance(trace_turns, list):
        raise ValueError("payload requires `trace_turns` array")
    db_path = payload.get("db_path") or None
    llm_complete = _make_llm_complete() if payload.get("use_llm") else None
    suggestion = diagnose_bad_case(
        script_id,
        trace_turns,
        llm_complete=llm_complete,
        db_path=db_path,
    )
    return {"ok": True, "suggestion": suggestion.model_dump(mode="json")}


def _grade_agent_scripts(
    agent_id: str,
    db_path: str | None,
    agent_snapshot: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """枚举该 agent 名下全部台词本，逐条复跑并判分（不统计，只给逐条结果）。

    回归枚举每 agent 上限 ``limit=200`` 本台词本。
    ``agent_snapshot``（更正 #2）：提供时每笔模拟按「改前」快照配置编译
    （基线阶段用）；缺省读 store 当时的已保存配置（复跑阶段用）。
    executor 走同一个可替换钩子 ``_execute_script_simulation``，测试 monkeypatch
    即可，绝不触网。"""
    from services.conversation.eval_script_store import (
        EvalScriptStore,
        evaluate_script_expectations,
    )

    results: list[dict[str, Any]] = []
    with EvalScriptStore(db_path=db_path) as store:
        records = store.list_scripts(agent_id=agent_id, limit=200)
        for record in records:
            script_json = store.export_sim_call_json(record.script_id)
            run_result = _execute_script_simulation(
                script_json,
                db_path=db_path,
                agent_id=agent_id,
                agent_snapshot=agent_snapshot,
            )
            grade = evaluate_script_expectations(run_result, record.expectations)
            results.append(
                {
                    "script_id": record.script_id,
                    "title": record.title,
                    "passed": grade["passed"],
                    "diffs": grade["diffs"],
                }
            )
    return results


def _cmd_eval_script_apply(payload: dict[str, Any]) -> dict[str, Any]:
    """采纳一条分诊建议：守卫 → 改前版本快照 → 落档 → 回归上报。

    ``run_regression`` 缺省 false：不注入 runner，回归 honest 全零。

    ``run_regression=true``（裁定 A，真 PASS→FAIL 语义）：调用 store **之前**先
    读一次 ``AgentStore.get_agent``，把「改前」整档 ``model_dump()`` 存成快照
    （更正 #2：闭包在 ``save_agent`` 之后才被调用， executor 又按执行时的
    store 配置编译——不锁改前快照，基线就会拿新配置冒充旧配置，真回归
    PASS→FAIL 不再被点名）。随后把「复跑（post）并与基线对照」的闭包交给
    ``apply_triage_suggestion``。基线**懒执行**（final-review #2）：首次进入闭包
    时才对该 agent 名下全部台词本按快照评分并就地 memoize——采纳被守卫拒绝
    （``bucket_not_auto_applicable`` / ``empty_patch`` 等）时闭包根本不会被调用，
    零模拟成本。``regressed_script_ids`` 只点名「基线（改前配置）PASS ∧
    复跑（改后配置）FAIL」的真回归，``passed``/``failed`` 取 post 计数。
    注意基线 + 复跑意味着每本台词本模拟两遍（成本 ×2）。

    基线跑挂不拦采纳：异常在闭包里转成 ``ValueError("regression_baseline_failed:
    ...")``，由 store 的 ``_run_regression`` 落成 ``regression.error``
    （``ran: false``），采纳照常返回 ``version_id``。agent 查不到时不在此拦，
    让 store 自己的 ``agent_not_found`` 照旧上抛。

    桶 C/D（或守卫违例）的 ``ValueError`` 原样上抛，由路由映射成 400。
    """
    from services.conversation.eval_script_store import apply_triage_suggestion

    agent_id = str(payload.get("agent_id") or "").strip()
    suggestion = payload.get("suggestion")
    if not agent_id or not isinstance(suggestion, dict):
        raise ValueError("payload requires `agent_id` and `suggestion` object")
    db_path = payload.get("db_path") or None

    run_regression_fn = None
    if payload.get("run_regression"):
        from services.task.agent_store import AgentStore

        # 改前配置快照（零模拟成本的一次读）；查不到 agent 时不拦，
        # 由 store 的 apply_triage_suggestion 报 agent_not_found（现状契约）。
        _agents = AgentStore(db_path=db_path)
        try:
            _pre_record = _agents.get_agent(agent_id)
        finally:
            _agents.close()
        pre_agent: dict[str, Any] | None = (
            _pre_record.model_dump() if _pre_record is not None else None
        )

        baseline: dict[str, dict[str, Any]] | None = None

        def _post_vs_baseline_runner(agent_id_inner: str) -> dict[str, Any]:
            # 基线懒执行 + 就地 memoize：守卫/拒绝（发生在 store 调用闭包之前）
            # 时这里根本不执行，零模拟成本（final-review #2）。基线一律按
            # 改前快照配置评分；复跑不带快照，读改后新配置（更正 #2）。
            nonlocal baseline
            if baseline is None:
                try:
                    baseline = {
                        row["script_id"]: row
                        for row in _grade_agent_scripts(
                            agent_id_inner, db_path, agent_snapshot=pre_agent
                        )
                    }
                except Exception as exc:  # noqa: BLE001 — 基线失败不拦采纳，收进 regression.error
                    raise ValueError(f"regression_baseline_failed: {exc}") from exc
            post = _grade_agent_scripts(agent_id_inner, db_path)
            regressed = [
                row["script_id"]
                for row in post
                if not row["passed"]
                and baseline.get(row["script_id"], {}).get("passed") is True
            ]
            return {
                "passed": sum(1 for row in post if row["passed"]),
                "failed": sum(1 for row in post if not row["passed"]),
                "regressed_script_ids": regressed,
                "results": post,
            }

        run_regression_fn = _post_vs_baseline_runner

    result = apply_triage_suggestion(
        agent_id,
        suggestion,
        db_path=db_path,
        run_regression_fn=run_regression_fn,
    )
    return {"ok": True, **result}


def _cmd_eval_script_rollback(payload: dict[str, Any]) -> dict[str, Any]:
    """把 agent 精确还原到指定版本快照的整档内容。"""
    from services.conversation.eval_script_store import rollback_agent_version

    agent_id = str(payload.get("agent_id") or "").strip()
    version_id = str(payload.get("version_id") or "").strip()
    if not agent_id or not version_id:
        raise ValueError("payload requires `agent_id` and `version_id`")
    result = rollback_agent_version(
        agent_id,
        version_id,
        db_path=payload.get("db_path") or None,
    )
    return {"ok": True, **result}


def _cmd_agent_compile_spec(payload: dict[str, Any]) -> dict[str, Any]:
    """W1 Day 3：把一个智能体编译成网页试麦房间用的 CallTaskSpec（0-token，纯本地）。

    输入 ``{agent_id, supplier?, db_path?}``（supplier 是 SupplierRef 形状的 dict，
    缺键用 preview 默认补齐）→ 输出 ``{ok: True, call_task: <model_dump>, hotwords}``。
    - 编译委托 ``AgentStore.compile_agent_record_to_call_spec``；未知 agent_id 抛
      与 store 同文案的 ``ValueError: Unknown agent: ...``（桥统一变 ok:false，
      路由映射 400 agent_not_found）；
    - agent 的 ``opening_template`` 空白 → ``ValueError: opening_template_required``
      （与 agents_publish 同款守卫，路由映射 400）；
    - hotwords 委托 ``extract_agent_hotwords``（W1 Day 4 Stage 3）：档案 subjects
      的标签/参考型号 + 显式 ``advanced_voice.hotwords``，casefold 去重、封顶 100。
    """
    from services.task.agent_store import AgentStore, extract_agent_hotwords

    agent_id = str(payload.get("agent_id") or "").strip()
    if not agent_id:
        raise ValueError("payload requires non-empty `agent_id`")
    db_path = payload.get("db_path") or None
    with AgentStore(db_path=db_path) as store:
        agent = store.get_agent(agent_id)
        if agent is None:
            # 与 store.compile_agent_to_call_spec 同文案：路由按前缀映射 agent_not_found。
            raise ValueError(f"Unknown agent: {agent_id}")
        if not (agent.opening_template or "").strip():
            raise ValueError("opening_template_required")
        supplier_raw = payload.get("supplier")
        supplier = None
        if isinstance(supplier_raw, dict) and supplier_raw:
            supplier = SupplierRef(
                supplier_id=str(supplier_raw.get("supplier_id") or "sup_preview"),
                name=str(supplier_raw.get("name") or "测试供应商"),
                phone=str(supplier_raw.get("phone") or "19221659824"),
            )
        spec = AgentStore.compile_agent_record_to_call_spec(agent, supplier)
    return {
        "ok": True,
        "call_task": spec.model_dump(mode="json"),
        "hotwords": extract_agent_hotwords(agent, spec),
    }


COMMANDS = {
    "profiles": _cmd_profiles,
    "prompt-preview": _cmd_prompt_preview,
    "opening-preview": _cmd_opening_preview,
    "intake": _cmd_intake,
    "clarify": _cmd_clarify,
    "plan": _cmd_plan,
    "run": _cmd_run,
    "discover": _cmd_discover,
    "supplier-script": _cmd_supplier_script,
    "session-start": _cmd_session_start,
    "session-turn": _cmd_session_turn,
    "session-voice-turn": _cmd_session_voice_turn,
    "session-finish": _cmd_session_finish,
    "compare": _cmd_compare,
    "publish-feishu": _cmd_publish_feishu,
    "tasks-list": _cmd_tasks_list,
    "tasks-save": _cmd_tasks_save,
    "tasks-load": _cmd_tasks_load,
    "task-queue-next": _cmd_task_queue_next,
    "task-result-save": _cmd_task_result_save,
    "feedback-analyze": _cmd_feedback_analyze,
    "feedback-apply": _cmd_feedback_apply,
    "qa_analyze": _cmd_qa_analyze,
    "eval_compare": _cmd_eval_compare,
    "eval_boundary_step": _cmd_eval_boundary_step,
    "eval_scripts_list": _cmd_eval_scripts_list,
    "eval_runs_list": _cmd_eval_runs_list,
    "skills_catalog": _cmd_skills_catalog,
    "skills_list": _cmd_skills_list,
    "skills_save": _cmd_skills_save,
    "plugins_list": _cmd_plugins_list,
    "plugins_save": _cmd_plugins_save,
    "plugins_test": _cmd_plugins_test,
    "crm_list": _cmd_crm_list,
    "crm_import": _cmd_crm_import,
    "crm_filter_run": _cmd_crm_filter_run,
    "crm_filter_save": _cmd_crm_filter_save,
    "crm_filter_list": _cmd_crm_filter_list,
    "crm_stage_update": _cmd_crm_stage_update,
    "crm_follow_logs": _cmd_crm_follow_logs,
    "crm_report": _cmd_crm_report,
    "crm_push_to_campaign": _cmd_crm_push_to_campaign,
    "crm_blacklist_toggle": _cmd_crm_blacklist_toggle,
    "redial_list": _cmd_redial_list,
    "outreach_send_test": _cmd_outreach_send_test,
    "kb_candidates_list": _cmd_kb_candidates_list,
    "kb_candidate_review": _cmd_kb_candidate_review,
    "dashboard_kpi": _cmd_dashboard_kpi,
    "agents_list": _cmd_agents_list,
    "agents_get": _cmd_agents_get,
    "agents_save": _cmd_agents_save,
    "agents_clone_template": _cmd_agents_clone_template,
    "agents_publish": _cmd_agents_publish,
    "agents_delete": _cmd_agents_delete,
    "agent_groups_list": _cmd_agent_groups_list,
    "agent_groups_save": _cmd_agent_groups_save,
    "campaigns_list": _cmd_campaigns_list,
    "campaigns_save": _cmd_campaigns_save,
    "campaigns_status": _cmd_campaigns_status,
    "workbench_stats": _cmd_workbench_stats,
    "risk_rules_list": _cmd_risk_rules_list,
    "risk_rules_save": _cmd_risk_rules_save,
    "qa_templates_list": _cmd_qa_templates_list,
    "qa_templates_save": _cmd_qa_templates_save,
    "call_time_save": _cmd_call_time_save,
    "kb_list": _cmd_kb_list,
    "kb_base_save": _cmd_kb_base_save,
    "kb_base_delete": _cmd_kb_base_delete,
    "kb_item_add_qa": _cmd_kb_item_add_qa,
    "kb_item_add_doc": _cmd_kb_item_add_doc,
    "kb_item_delete": _cmd_kb_item_delete,
    "kb_search": _cmd_kb_search,
    "intentions_list": _cmd_intentions_list,
    "intentions_save": _cmd_intentions_save,
    "intentions_delete": _cmd_intentions_delete,
    "prompt_templates_list": _cmd_prompt_templates_list,
    "prompt_templates_save": _cmd_prompt_templates_save,
    "prompt_templates_delete": _cmd_prompt_templates_delete,
    # W1 Day 2：坏案例台词本 + 方案 B 分诊（连字符命名，与 eval_scripts_list 无关）。
    "eval-scripts-list": _cmd_eval_script_list,
    "eval-scripts-save": _cmd_eval_script_save,
    "eval-scripts-export": _cmd_eval_script_export,
    "eval-scripts-run": _cmd_eval_script_run,
    "eval-scripts-diagnose": _cmd_eval_script_diagnose,
    "eval-scripts-apply": _cmd_eval_script_apply,
    "eval-scripts-rollback": _cmd_eval_script_rollback,
    # W1 Day 3：网页试麦令牌路由的编译入口（纯本地，绝不拨号）。
    "agent-compile-spec": _cmd_agent_compile_spec,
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
