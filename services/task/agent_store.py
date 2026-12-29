"""First-class Agent & AgentGroup SQLite store (CCGPT S1)."""
from __future__ import annotations

import inspect
import math
import os
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

import requests

from services.conversation.prompt_builder import build_chat_brain_prompt
from services.task.main_agent.intake import (
    IntakeResult,
    load_profile,
    parse_requirement_universal,
)
from services.task.runtime.checkpointer import SQLiteCheckpointer
from services.task.schemas import (
    CallTaskSpec,
    FieldScope,
    FieldSpec,
    InquiryTaskSpec,
    SubjectSpec,
    SupplierRef,
    TransactionType,
)
from services.task.schemas.prompt_config import (
    CONVERSATION_PRESET_IDS,
    DEFAULT_CONVERSATION_PRESETS,
    PromptConfig,
)

MAX_AGENT_NAME_CHARS = 80
MAX_SYSTEM_PROMPT_CHARS = 1200
VALID_DIRECTIONS = ("outbound", "inbound")
VALID_STATUSES = ("draft", "published")

_LIVE_LLM_PROVIDER_DEFAULTS: tuple[tuple[str, str, str, str], ...] = (
    # (api key env, base URL override env, default base URL, default model)
    ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "https://api.deepseek.com", "deepseek-chat"),
    ("OPENAI_API_KEY", "OPENAI_BASE_URL", "https://api.openai.com/v1", "gpt-4o-mini"),
    (
        "DASHSCOPE_API_KEY",
        "",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen-plus",
    ),
)

_INTAKE_LLM_DEFAULT_TIMEOUT_S = 25


def _intake_llm_timeout_s() -> int:
    """INTAKE_LLM_TIMEOUT_S 环境变量，未设置/非法值一律安全回落 25s。

    12s 曾把生产推理模型拖到每次超时回退离线（2026-12-28 验收实测）；
    默认放宽到 25s，把开关交给环境变量。
    """
    raw = (os.environ.get("INTAKE_LLM_TIMEOUT_S") or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _INTAKE_LLM_DEFAULT_TIMEOUT_S
    if value <= 0:
        return _INTAKE_LLM_DEFAULT_TIMEOUT_S
    # 同步网页请求在等它：钳到 1~120s，防爆配值挂死路由
    return min(value, 120)


def _is_dashscope_compatible(base_url: str) -> bool:
    """按官方主机名判定 dashscope 兼容端点（自建网关 URL 含 dashscope 字样不受影响）。"""
    return "dashscope.aliyuncs.com" in (base_url or "")


def _intake_llm_model(default_model: str, base_url: str) -> str:
    """解析 intake 专用模型：INTAKE_LLM_MODEL > LLM_MODEL > 按端点选快模型默认。

    - INTAKE_LLM_MODEL 显式指定时无条件优先；
    - LLM_MODEL（生产主脑模型）继续可用作默认：配合 ``_intake_llm_extra_body``
      在 dashscope 兼容端点关闭 thinking 后，实测 deepseek-v4.1-flash-1017
      从 32s 降到 2~5s 完成整份结构化编译；
    - 两者都未设置时：dashscope 兼容端点回落 qwen-plus（deepseek-chat /
      qwen-turbo 等名字在该端点实测 404），其他端点用各 provider 行默认。
    """
    explicit = (os.environ.get("INTAKE_LLM_MODEL") or "").strip()
    if explicit:
        return explicit
    from_env = (os.environ.get("LLM_MODEL") or "").strip()
    if from_env:
        return from_env
    if _is_dashscope_compatible(base_url):
        return "qwen-plus"
    return default_model


def _intake_llm_extra_body(base_url: str) -> dict[str, Any]:
    """dashscope 官方兼容端点对混合推理模型关闭 thinking；其他端点不带该参数。"""
    if _is_dashscope_compatible(base_url):
        return {"enable_thinking": False}
    return {}

_PROMPT_CLAMP_SEPARATORS = ("\n", "。", "！", "？", "；", "! ", "? ", ". ")
_PROMPT_CLAMP_MIN_KEEP_CHARS = 200


_ADVANCED_VOICE_ACOUSTIC_SPECS: dict[str, tuple[str, str, float, float, bool]] = {
    # param_key: (skill_overrides_section, inner_key, min_val, max_val, as_int)
    # Bounds match services/conversation/eval_script_store.py & skill_registry.py.
    "interruption_ms": ("interruption", "interruption_ms", 100.0, 5000.0, True),
    "max_pause_ms": ("endpointing", "max_pause_ms", 300.0, 2000.0, True),
    "barge_in_guard_s": ("barge_in", "guard_s", 0.0, 5.0, False),
    "opening_lead_silence_s": ("opening", "lead_silence_s", 0.0, 3.0, False),
    "tts_speed": ("tts", "tts_speed", 0.7, 1.4, False),
}


def _merge_advanced_voice_skill_overrides(
    existing_overrides: dict[str, dict[str, Any]] | None,
    advanced_voice: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """Propagate Bucket A advanced_voice acoustic params into skill_overrides safely.

    Clamps values to valid bounds and merges into nested section dicts without
    clobbering existing top-level or sibling keys.
    """
    merged: dict[str, dict[str, Any]] = {
        str(k): dict(v)
        for k, v in (existing_overrides or {}).items()
        if isinstance(v, dict)
    }
    if not isinstance(advanced_voice, dict):
        return merged
    for key, (section, inner_key, low, high, as_int) in _ADVANCED_VOICE_ACOUSTIC_SPECS.items():
        if key not in advanced_voice:
            continue
        raw = advanced_voice.get(key)
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            num = float(raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(num):
            continue
        clamped = max(low, min(high, num))
        value: int | float = int(round(clamped)) if as_int else round(clamped, 3)
        sec_dict = dict(merged.get(section) or {})
        sec_dict[inner_key] = value
        merged[section] = sec_dict
    return merged


def default_advanced_voice() -> dict[str, Any]:
    return {
        "max_pause_ms": 900,
        "interruption_ms": 350,
        "barge_in_guard_s": 0.6,
        "opening_lead_silence_s": 0.35,
        "asr_provider": "default",
        "tts_voice": "default",
        "tts_speed": 1.0,
    }


class AgentRecord(BaseModel):
    """Persistent first-class Agent entity."""

    agent_id: str = Field(..., min_length=1)
    group_id: str = Field(default="default")
    name: str = Field(..., min_length=1, max_length=MAX_AGENT_NAME_CHARS)
    direction: Literal["outbound", "inbound"] = "outbound"
    status: Literal["draft", "published"] = "draft"
    source_profile_id: str = ""
    opening_template: str = ""
    system_prompt: str = ""
    conversation_presets: list[str] = Field(
        default_factory=lambda: list(DEFAULT_CONVERSATION_PRESETS)
    )
    skill_ids: list[str] = Field(default_factory=list)
    kb_ids: list[str] = Field(default_factory=list)
    qa_template_id: str = "default"
    intake_source: Literal["profile", "llm", "offline_fallback", ""] = ""  # 空=非 intake 创建（克隆/手工）
    used_llm: bool = False
    advanced_voice: dict[str, Any] = Field(default_factory=default_advanced_voice)
    task_spec: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""


def _validate_agent_inputs(*, name: str, direction: str, status: str = "draft") -> str:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("agent name is required")
    if len(clean_name) > MAX_AGENT_NAME_CHARS:
        raise ValueError(f"agent name must be <= {MAX_AGENT_NAME_CHARS} chars")
    if direction not in VALID_DIRECTIONS:
        raise ValueError(f"invalid direction: {direction!r}")
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status: {status!r}")
    return clean_name


def _normalize_presets(raw_presets: list[str] | None) -> list[str]:
    if not raw_presets:
        return list(DEFAULT_CONVERSATION_PRESETS)
    valid = [p for p in raw_presets if p in CONVERSATION_PRESET_IDS]
    return valid or list(DEFAULT_CONVERSATION_PRESETS)


def _clamp_system_prompt(rendered: str) -> str:
    """Hard budget <= 1,200 chars, cut at the last line/sentence boundary inside it."""
    if len(rendered) <= MAX_SYSTEM_PROMPT_CHARS:
        return rendered
    cut = rendered[:MAX_SYSTEM_PROMPT_CHARS]
    boundary = max(cut.rfind(sep) for sep in _PROMPT_CLAMP_SEPARATORS)
    if boundary + 1 >= _PROMPT_CLAMP_MIN_KEEP_CHARS:
        return cut[: boundary + 1].rstrip()
    return cut.rstrip()


def _render_system_prompt_from_spec(spec: InquiryTaskSpec) -> str:
    """Render a concise static system prompt (<= 1,200 chars) from an InquiryTaskSpec."""
    preview_supplier = SupplierRef(
        supplier_id="sup_preview",
        name="供应商",
        phone="19221659824",
    )
    call_spec = CallTaskSpec.from_inquiry_task(
        spec,
        supplier=preview_supplier,
        call_task_id=f"preview_{spec.task_id}",
    )
    return _clamp_system_prompt(build_chat_brain_prompt(call_spec).strip())


def _resolve_live_llm_complete() -> Callable[[str], str] | None:
    """Env-keyed OpenAI-compatible chat-completion callable; None when no key is set.

    Resolution order: DEEPSEEK_API_KEY → OPENAI_API_KEY → DASHSCOPE_API_KEY.
    Only os.environ is read (never .env files); timeout via INTAKE_LLM_TIMEOUT_S
    (default 25s), no retries — callers must fall back to offline intake on any
    exception.
    """
    for key_env, base_url_env, default_base_url, default_model in _LIVE_LLM_PROVIDER_DEFAULTS:
        api_key = os.environ.get(key_env)
        if not api_key:
            continue
        base_url = (os.environ.get(base_url_env) if base_url_env else "") or default_base_url
        model = _intake_llm_model(default_model, base_url)
        extra_body = _intake_llm_extra_body(base_url)

        def _complete(
            prompt: str,
            _api_key: str = api_key,
            _base_url: str = base_url,
            _model: str = model,
            _extra_body: dict[str, Any] = extra_body,
        ) -> str:
            response = requests.post(
                f"{_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {_api_key}"},
                json={
                    **_extra_body,
                    "model": _model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "stream": False,
                },
                timeout=_intake_llm_timeout_s(),
            )
            response.raise_for_status()
            payload = response.json()
            return str(payload["choices"][0]["message"]["content"] or "")

        return _complete
    return None


def _adapt_llm_complete(fn: Callable[..., str], request_text: str) -> Callable[[str], str]:
    """Normalize an injected completion callable to intake's one-arg LLMComplete contract.

    Intake calls ``fn(rendered_prompt)``; callables accepting two or more REQUIRED
    positional args (e.g. ``(system_prompt, user_prompt)``) are wrapped as
    ``fn(rendered_prompt, request_text)`` — rendered intake prompt first, raw request
    text second. Params bound by default do not count: the env-resolved ``_complete``
    binds api_key/base_url/model that way, and counting them would misroute
    ``request_text`` into the Authorization header.
    """
    try:
        params = list(inspect.signature(fn).parameters.values())
        required_positional = sum(
            1
            for p in params
            if p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            and p.default is inspect.Parameter.empty
        )
        accepts_extra = any(
            p.kind is inspect.Parameter.VAR_POSITIONAL for p in params
        )
    except (TypeError, ValueError):
        return fn  # non-introspectable callable: assume the one-arg contract
    if required_positional >= 2 or accepts_extra:
        return lambda prompt: fn(prompt, request_text)
    return fn


def _derive_name_from_request(request_text: str, spec: InquiryTaskSpec) -> str:
    raw = (request_text or "").strip() or spec.objective.strip() or "新建询价智能体"
    first_line = raw.splitlines()[0].strip()
    if len(first_line) <= 40:
        return first_line
    return first_line[:39].rstrip() + "…"


def _build_default_opening(spec: InquiryTaskSpec) -> str:
    if spec.prompt_config and spec.prompt_config.opening_template.strip():
        return spec.prompt_config.opening_template.strip()
    return "你好，请问是{supplier_short}吗？"


def _with_base_phone_guidelines(spec: InquiryTaskSpec) -> InquiryTaskSpec:
    """统一合并 _base_phone_guidelines.json（16 条跨行业通用真人电话口语准则）。

    真机拨打与网页语音测试共用此单一入口，确保新建人设与旧草稿人设都带上同一套
    短句/接话/防复述/被打断/加微信/收尾准则，且不会重复叠加同 id 准则。
    """
    from services.task.main_agent.intake import merge_base_guidelines

    raw = spec.model_dump(mode="json")
    prompt_cfg = dict(raw.get("prompt_config") or {})
    prompt_cfg["inherit_base_guidelines"] = True
    raw["prompt_config"] = prompt_cfg
    return InquiryTaskSpec.model_validate(merge_base_guidelines(raw))


AGENT_HOTWORDS_CAP = 100


def _clean_hotword_tokens(raw_items: Any, *, limit: int = AGENT_HOTWORDS_CAP) -> list[str]:
    """热词候选清洗：只收 str、strip、丢空白/单字、casefold 去重、首现顺序、截 limit。

    语义对齐 ``services/agent/qwen_streaming_stt._normalize_hotwords``（适配器侧
    还会再钳一次，这里提前清洗让桥/路由拿到同一形状）；任何脏项逐个跳过不抛。
    """
    cap = max(0, int(limit))
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_items or []:
        if len(result) >= cap:
            break
        if not isinstance(item, str):
            continue
        token = item.strip()
        if len(token) < 2:
            continue
        key = token.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(token)
    return result


def _subject_hotword_candidates(subjects: Any) -> list[str]:
    """收集 subject 的标签与参考型号候选；dict / pydantic 两形状都收，脏行逐项跳过。"""
    if not isinstance(subjects, (list, tuple)):
        return []
    candidates: list[str] = []
    for subject in subjects:
        if isinstance(subject, dict):
            label = subject.get("label")
            models = subject.get("reference_models")
        else:
            label = getattr(subject, "label", None)
            models = getattr(subject, "reference_models", None)
        if isinstance(label, str):
            candidates.append(label)
        if isinstance(models, (list, tuple)):
            candidates.extend(item for item in models if isinstance(item, str))
    return candidates


def extract_agent_hotwords(agent: AgentRecord, call_spec: CallTaskSpec) -> list[str]:
    """提取智能体的领域 ASR 热词：subject 标签/参考型号 + 显式 advanced_voice.hotwords。

    顺序：编译规格里 subjects 的标签与参考型号在前，操作员在 ``advanced_voice``
    里配的显式热词在后；strip、casefold 去重、保持首现顺序、封顶 100
    （``AGENT_HOTWORDS_CAP``，与 STT 适配器 ``_normalize_hotwords`` 的上限同值）。
    ``agent-compile-spec`` 桥命令与 STT 热词透传共用本函数，提取逻辑只此一份。
    """
    candidates = _subject_hotword_candidates(getattr(call_spec, "subjects", None))
    explicit = (agent.advanced_voice or {}).get("hotwords")
    if isinstance(explicit, (list, tuple)):
        candidates.extend(explicit)
    return _clean_hotword_tokens(candidates)


def extract_hotwords_from_call_task_spec(raw_spec: dict | None) -> tuple[str, ...]:
    """worker 接房配置里的编译规格 → STT 热词元组（纯助手，agent.py 导入使用）。

    显式 ``hotwords`` 键（list/tuple 且清洗后非空）优先；缺键、非 list、清洗后为空
    一律回落 ``subjects`` 标签/型号。``None``、非 dict、任何脏形状都返回空元组，
    绝不抛——热词缺失不允许打断 STT 启动（W1 Day 4）。
    """
    if not isinstance(raw_spec, dict):
        return ()
    explicit = raw_spec.get("hotwords")
    if isinstance(explicit, (list, tuple)):
        cleaned = _clean_hotword_tokens(explicit)
        if cleaned:
            return tuple(cleaned)
    return tuple(
        _clean_hotword_tokens(_subject_hotword_candidates(raw_spec.get("subjects")))
    )


def extract_tts_voice_from_call_task_spec(raw_spec: dict | None) -> str:
    """Extract custom TTS voice_id from compiled call_task_spec (empty if unset or 'default')."""
    if not isinstance(raw_spec, dict):
        return ""
    prompt_cfg = raw_spec.get("prompt_config")
    if not isinstance(prompt_cfg, dict):
        return ""
    raw_voice = str(prompt_cfg.get("tts_voice") or "").strip()
    if not raw_voice or raw_voice.lower() == "default":
        return ""
    return raw_voice


class AgentStore:
    """SQLite-backed CRUD, template cloning, offline intake & publish validation for Agents."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = db_path
        self._cp = SQLiteCheckpointer(db_path=db_path)

    def close(self) -> None:
        self._cp.close()

    def __enter__(self) -> "AgentStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _ensure_default_group(self) -> None:
        existing = self._cp.list_agent_groups()
        if not any(g["group_id"] == "default" for g in existing):
            self._cp.save_agent_group(
                "default",
                name="默认分组",
                description="系统默认智能体分组",
                sort_order=0,
            )

    def list_groups(self) -> list[dict[str, Any]]:
        self._ensure_default_group()
        return self._cp.list_agent_groups()

    def save_group(
        self,
        group_id: str,
        *,
        name: str,
        description: str = "",
        sort_order: int = 0,
    ) -> dict[str, Any]:
        return self._cp.save_agent_group(
            group_id,
            name=name,
            description=description,
            sort_order=sort_order,
        )

    def _row_to_record(self, row: dict[str, Any]) -> AgentRecord:
        cfg = dict(row.get("config") or {})
        adv = default_advanced_voice()
        adv.update(cfg.get("advanced_voice") or {})
        return AgentRecord(
            agent_id=row["agent_id"],
            group_id=row.get("group_id") or "default",
            name=row["name"],
            direction=row.get("direction") or "outbound",
            status=row.get("status") or "draft",
            source_profile_id=row.get("source_profile_id") or "",
            opening_template=cfg.get("opening_template") or "",
            system_prompt=cfg.get("system_prompt") or "",
            conversation_presets=_normalize_presets(cfg.get("conversation_presets")),
            skill_ids=list(cfg.get("skill_ids") or []),
            kb_ids=list(cfg.get("kb_ids") or []),
            qa_template_id=cfg.get("qa_template_id") or "default",
            intake_source=str(cfg.get("intake_source") or ""),
            used_llm=bool(cfg.get("used_llm") or False),
            advanced_voice=adv,
            task_spec=dict(cfg.get("task_spec") or {}),
            created_at=row.get("created_at") or "",
            updated_at=row.get("updated_at") or "",
        )

    def create_agent(
        self,
        *,
        name: str,
        group_id: str = "default",
        direction: Literal["outbound", "inbound"] = "outbound",
        status: Literal["draft", "published"] = "draft",
        source_profile_id: str = "",
        opening_template: str = "",
        system_prompt: str = "",
        conversation_presets: list[str] | None = None,
        skill_ids: list[str] | None = None,
        kb_ids: list[str] | None = None,
        qa_template_id: str = "default",
        advanced_voice: dict[str, Any] | None = None,
        task_spec: dict[str, Any] | None = None,
        agent_id: str | None = None,
        intake_source: str = "",
        used_llm: bool = False,
    ) -> AgentRecord:
        clean_name = _validate_agent_inputs(name=name, direction=direction, status=status)
        adv = default_advanced_voice()
        if advanced_voice:
            adv.update(advanced_voice)
        record = AgentRecord(
            agent_id=(agent_id or "").strip() or f"agent_{uuid4().hex[:12]}",
            group_id=(group_id or "").strip() or "default",
            name=clean_name,
            direction=direction,
            status=status,
            source_profile_id=source_profile_id or "",
            opening_template=opening_template or "",
            system_prompt=system_prompt or "",
            conversation_presets=_normalize_presets(conversation_presets),
            skill_ids=list(skill_ids or []),
            kb_ids=list(kb_ids or []),
            qa_template_id=qa_template_id or "default",
            advanced_voice=adv,
            task_spec=dict(task_spec or {}),
            intake_source=intake_source or "",
            used_llm=bool(used_llm),
        )
        return self.save_agent(record)

    def save_agent(self, agent: AgentRecord | dict[str, Any]) -> AgentRecord:
        if isinstance(agent, dict):
            raw_name = str(agent.get("name") or "")
            raw_direction = str(agent.get("direction") or "outbound")
            raw_status = str(agent.get("status") or "draft")
            clean_name = _validate_agent_inputs(
                name=raw_name,
                direction=raw_direction,
                status=raw_status,
            )
            payload = dict(agent)
            payload["name"] = clean_name
            payload.setdefault("agent_id", f"agent_{uuid4().hex[:12]}")
            record = AgentRecord.model_validate(payload)
        else:
            clean_name = _validate_agent_inputs(
                name=agent.name,
                direction=agent.direction,
                status=agent.status,
            )
            record = agent.model_copy(update={"name": clean_name})

        if record.status == "published" and not (record.opening_template or "").strip():
            raise ValueError("opening_template_required")

        adv = default_advanced_voice()
        adv.update(record.advanced_voice or {})
        config_payload = {
            "opening_template": record.opening_template,
            "system_prompt": record.system_prompt,
            "conversation_presets": _normalize_presets(record.conversation_presets),
            "skill_ids": list(record.skill_ids),
            "kb_ids": list(record.kb_ids),
            "qa_template_id": record.qa_template_id or "default",
            "advanced_voice": adv,
            "task_spec": dict(record.task_spec or {}),
            "intake_source": record.intake_source or "",
            "used_llm": bool(record.used_llm),
        }
        saved = self._cp.save_agent(
            record.agent_id,
            group_id=record.group_id or "default",
            name=record.name,
            direction=record.direction,
            status=record.status,
            source_profile_id=record.source_profile_id,
            config=config_payload,
            created_at=record.created_at or None,
        )
        return self._row_to_record(saved)

    def get_agent(self, agent_id: str) -> AgentRecord | None:
        row = self._cp.get_agent(agent_id)
        if row is None:
            return None
        return self._row_to_record(row)

    def list_agents(
        self,
        *,
        group_id: str | None = None,
        status: str | None = None,
        direction: str | None = None,
        query: str | None = None,
    ) -> list[AgentRecord]:
        rows = self._cp.list_agents(
            group_id=group_id,
            status=status,
            direction=direction,
            query=query,
        )
        return [self._row_to_record(r) for r in rows]

    def delete_agent(self, agent_id: str) -> bool:
        return self._cp.delete_agent(agent_id)

    def clone_from_profile(
        self,
        profile_id: str,
        *,
        name: str | None = None,
        group_id: str = "default",
        direction: Literal["outbound", "inbound"] = "outbound",
    ) -> AgentRecord:
        spec = load_profile(profile_id)
        opening = _build_default_opening(spec)
        presets = (
            list(spec.prompt_config.conversation_presets)
            if spec.prompt_config
            else list(DEFAULT_CONVERSATION_PRESETS)
        )
        system_prompt = _render_system_prompt_from_spec(spec)
        agent_name = (name or "").strip() or f"{spec.objective[:30].strip()}（克隆）"
        return self.create_agent(
            name=agent_name,
            group_id=group_id,
            direction=direction,
            status="draft",
            source_profile_id=profile_id,
            opening_template=opening,
            system_prompt=system_prompt,
            conversation_presets=presets,
            task_spec=spec.model_dump(mode="json"),
        )

    def _intake_result(
        self,
        text: str,
        *,
        mode: Literal["auto", "live", "offline"],
        llm_complete: Callable[..., str] | None,
    ) -> IntakeResult:
        """Resolve intake for `mode`: live LLM when available, offline otherwise/always.

        - `offline` is deterministic and 0-token; an injected `llm_complete` is ignored.
        - `auto`/`live` use the injected callable or the env-resolved one; with none
          configured (or on any LLM error: timeout, bad key, malformed payload) they
          fall back cleanly to offline template parsing — never raise out of here.
        """
        fn = llm_complete
        if fn is None and mode in ("auto", "live"):
            fn = _resolve_live_llm_complete()
        if mode == "offline" or fn is None:
            return parse_requirement_universal(text, mode="offline")
        try:
            return parse_requirement_universal(
                text,
                mode="live",
                llm_complete=_adapt_llm_complete(fn, text),
                fallback_to_template=True,
            )
        except Exception:
            return parse_requirement_universal(text, mode="offline")

    def create_from_request(
        self,
        request_text: str,
        *,
        name: str | None = None,
        direction: Literal["outbound", "inbound"] = "outbound",
        group_id: str = "default",
        mode: Literal["auto", "live", "offline"] = "auto",
        llm_complete: Callable[..., str] | None = None,
    ) -> AgentRecord:
        text = (request_text or "").strip()
        if not text and not (name or "").strip():
            raise ValueError("request_text or name is required")
        intake_result = self._intake_result(text, mode=mode, llm_complete=llm_complete)
        spec = _with_base_phone_guidelines(intake_result.spec)
        if intake_result.matched_profile:
            intake_source, used_llm = "profile", False
        elif intake_result.parser_source == "llm":
            intake_source, used_llm = "llm", True
        else:
            intake_source, used_llm = "offline_fallback", False
        agent_name = (name or "").strip() or _derive_name_from_request(text, spec)
        opening = _build_default_opening(spec)
        presets = (
            list(spec.prompt_config.conversation_presets)
            if spec.prompt_config
            else list(DEFAULT_CONVERSATION_PRESETS)
        )
        system_prompt = _render_system_prompt_from_spec(spec)
        return self.create_agent(
            name=agent_name,
            group_id=group_id,
            direction=direction,
            status="draft",
            source_profile_id=intake_result.matched_profile or "",
            opening_template=opening,
            system_prompt=system_prompt,
            conversation_presets=presets,
            task_spec=spec.model_dump(mode="json"),
            intake_source=intake_source,
            used_llm=used_llm,
        )

    def publish_agent(self, agent_id: str) -> AgentRecord:
        agent = self.get_agent(agent_id)
        if agent is None:
            raise ValueError(f"Unknown agent: {agent_id}")
        if not (agent.opening_template or "").strip():
            raise ValueError("opening_template_required")
        updated = agent.model_copy(update={"status": "published"})
        return self.save_agent(updated)

    @staticmethod
    def compile_agent_record_to_call_spec(
        agent: AgentRecord,
        supplier: SupplierRef | None = None,
    ) -> CallTaskSpec:
        """把一条 AgentRecord（内存对象，可来自快照而非 store）编译成 CallTaskSpec。

        识别级拆分（勿增实体）：原本是 ``compile_agent_to_call_spec`` 的方法体，
        拆出记录级入口供「改前配置快照」离线编译使用（回归基线必须按采纳前的
        配置跑），id 级入口只做 get_agent 查找后委托，行为对既有调用方不变。"""
        if agent.task_spec:
            inquiry = InquiryTaskSpec.model_validate(agent.task_spec)
        else:
            # 修复一处潜伏崩溃（W1 Day 4 热词透传测试期间发现，Task 2 直拨编译依赖
            # 本分支）：原写法用了不存在的 TransactionType.OTHER 与 FieldSpec 的旧
            # 字段名（key/data_type/required），任何空 task_spec 智能体一编译就
            # AttributeError/ValidationError。按现 schema 补最小合法形状，语义不变：
            # 单 subject 锚定智能体名 + 一个 quote_summary 目标字段；枚举无 OTHER，
            # 取系统默认业务场景 rental（prompt_builder 不渲染该字段，不影响话术），
            # 报价类字段按档案惯例用 offer scope。
            inquiry = InquiryTaskSpec(
                task_id=f"task_{agent.agent_id}",
                profile_id=agent.source_profile_id or "custom_agent",
                objective=agent.name,
                transaction_type=TransactionType.RENTAL,
                subjects=[SubjectSpec(id="item_1", label=agent.name)],
                target_fields=[
                    FieldSpec(
                        id="quote_summary",
                        label="核心报价",
                        scope=FieldScope.OFFER,
                    )
                ],
            )

        base_prompt_cfg = (
            inquiry.prompt_config.model_copy(deep=True)
            if inquiry.prompt_config is not None
            else PromptConfig()
        )
        base_prompt_cfg.opening_template = agent.opening_template or base_prompt_cfg.opening_template
        base_prompt_cfg.conversation_presets = [
            p for p in _normalize_presets(agent.conversation_presets) if p in CONVERSATION_PRESET_IDS
        ]  # type: ignore[assignment]
        base_prompt_cfg.decision_mode = "llm_driven"
        base_prompt_cfg.inherit_base_guidelines = True
        raw_tts_voice = str((agent.advanced_voice or {}).get("tts_voice") or "").strip()
        base_prompt_cfg.tts_voice = "" if raw_tts_voice.lower() == "default" else raw_tts_voice
        base_prompt_cfg.skill_overrides = _merge_advanced_voice_skill_overrides(
            base_prompt_cfg.skill_overrides,
            agent.advanced_voice,
        )
        inquiry = _with_base_phone_guidelines(
            inquiry.model_copy(update={"prompt_config": base_prompt_cfg})
        )
        edited_prompt = _clamp_system_prompt((agent.system_prompt or "").strip())
        if edited_prompt and edited_prompt != _render_system_prompt_from_spec(inquiry):
            updated_cfg = (
                inquiry.prompt_config.model_copy(update={"custom_system_prompt": edited_prompt})
                if inquiry.prompt_config is not None
                else base_prompt_cfg.model_copy(update={"custom_system_prompt": edited_prompt})
            )
            inquiry = inquiry.model_copy(update={"prompt_config": updated_cfg})

        target_supplier = supplier or SupplierRef(
            supplier_id="sup_preview",
            name="智回",
            phone="19221659824",
        )
        return CallTaskSpec.from_inquiry_task(
            inquiry,
            supplier=target_supplier,
            call_task_id=f"call_{agent.agent_id}",
        )

    def compile_agent_to_call_spec(
        self,
        agent_id: str,
        supplier: SupplierRef | None = None,
    ) -> CallTaskSpec:
        agent = self.get_agent(agent_id)
        if agent is None:
            raise ValueError(f"Unknown agent: {agent_id}")
        return AgentStore.compile_agent_record_to_call_spec(agent, supplier)
