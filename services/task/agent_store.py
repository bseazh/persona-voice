"""First-class Agent & AgentGroup SQLite store (CCGPT S1)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from services.conversation.prompt_builder import build_chat_brain_prompt
from services.task.main_agent.intake import load_profile, parse_requirement_universal
from services.task.runtime.checkpointer import SQLiteCheckpointer
from services.task.schemas import (
    CallTaskSpec,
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
    rendered = build_chat_brain_prompt(call_spec).strip()
    if len(rendered) <= MAX_SYSTEM_PROMPT_CHARS:
        return rendered
    return rendered[: MAX_SYSTEM_PROMPT_CHARS - 1].rstrip() + "…"


def _derive_name_from_request(request_text: str, spec: InquiryTaskSpec) -> str:
    raw = (request_text or "").strip() or spec.objective.strip() or "新建询价智能体"
    first_line = raw.splitlines()[0].strip()
    if len(first_line) <= 40:
        return first_line
    return first_line[:39].rstrip() + "…"


def _build_default_opening(spec: InquiryTaskSpec) -> str:
    if spec.prompt_config and spec.prompt_config.opening_template.strip():
        return spec.prompt_config.opening_template.strip()
    subject_label = spec.subjects[0].label if spec.subjects else "相关产品"
    buyer = (spec.buyer_identity or "采购专员").strip()
    return f"您好，我是{buyer}，想咨询一下{subject_label}的报价和供货情况，您现在方便吗？"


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

    def create_from_request(
        self,
        request_text: str,
        *,
        name: str | None = None,
        direction: Literal["outbound", "inbound"] = "outbound",
        group_id: str = "default",
    ) -> AgentRecord:
        text = (request_text or "").strip()
        if not text and not (name or "").strip():
            raise ValueError("request_text or name is required")
        intake_result = parse_requirement_universal(text, mode="offline")
        spec = intake_result.spec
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
        )

    def publish_agent(self, agent_id: str) -> AgentRecord:
        agent = self.get_agent(agent_id)
        if agent is None:
            raise ValueError(f"Unknown agent: {agent_id}")
        if not (agent.opening_template or "").strip():
            raise ValueError("opening_template_required")
        updated = agent.model_copy(update={"status": "published"})
        return self.save_agent(updated)

    def compile_agent_to_call_spec(
        self,
        agent_id: str,
        supplier: SupplierRef | None = None,
    ) -> CallTaskSpec:
        agent = self.get_agent(agent_id)
        if agent is None:
            raise ValueError(f"Unknown agent: {agent_id}")

        if agent.task_spec:
            inquiry = InquiryTaskSpec.model_validate(agent.task_spec)
        else:
            inquiry = InquiryTaskSpec(
                task_id=f"task_{agent.agent_id}",
                profile_id=agent.source_profile_id or "custom_agent",
                objective=agent.name,
                transaction_type=TransactionType.OTHER,
                subjects=[SubjectSpec(id="item_1", label=agent.name)],
                target_fields=[
                    FieldSpec(
                        key="quote_summary",
                        label="核心报价",
                        data_type="string",
                        required=True,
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
        inquiry = inquiry.model_copy(update={"prompt_config": base_prompt_cfg})

        target_supplier = supplier or SupplierRef(
            supplier_id="sup_preview",
            name="测试供应商",
            phone="19221659824",
        )
        return CallTaskSpec.from_inquiry_task(
            inquiry,
            supplier=target_supplier,
            call_task_id=f"call_{agent.agent_id}",
        )
