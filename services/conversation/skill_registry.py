"""CCGPT P2: Extensible 22x34 typed Skill Trigger/Action Registry & default outbound templates.

Keeps ``services/conversation/rules.py`` lean (9 built-in safety rules) while exposing a
user-configurable 6-category x 22-trigger by 6-category x 34-action plugin catalog.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

TriggerCategory = Literal["semantic", "temporal", "call", "profile", "rule", "special"]
ActionCategory = Literal[
    "flow", "dialogue", "outreach", "model_override", "tool_call", "environment"
]


@dataclass(frozen=True)
class TriggerSpec:
    id: str
    label: str
    category: TriggerCategory
    description: str
    param_keys: tuple[str, ...] = ()
    default_params: dict[str, Any] | None = None


@dataclass(frozen=True)
class ActionSpec:
    id: str
    label: str
    category: ActionCategory
    description: str
    param_keys: tuple[str, ...] = ()
    async_mock: bool = False
    default_params: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# 6 categories x 22 Triggers
# ---------------------------------------------------------------------------

TRIGGER_CATALOG: dict[str, TriggerSpec] = {
    # semantic (5)
    "keyword_match": TriggerSpec(
        id="keyword_match",
        label="关键词命中",
        category="semantic",
        description="当对方话语命中指定关键词列表或词组时触发",
        param_keys=("any", "group"),
    ),
    "intent_match": TriggerSpec(
        id="intent_match",
        label="意图识别命中",
        category="semantic",
        description="当语义判别命中询价、拒绝、约回电等业务意图时触发",
        param_keys=("intent", "min_confidence"),
    ),
    "sentiment_detect": TriggerSpec(
        id="sentiment_detect",
        label="情绪/暴躁识别",
        category="semantic",
        description="检测到强暴躁、厌烦或投诉威胁语气时触发",
        param_keys=("group", "min_score"),
    ),
    "entity_extracted": TriggerSpec(
        id="entity_extracted",
        label="槽位实体抽取",
        category="semantic",
        description="当记账脑从话轮中抽取出价格、数量、型号或微信号等实体时触发",
        param_keys=("field_id",),
    ),
    "question_type": TriggerSpec(
        id="question_type",
        label="反问类型命中",
        category="semantic",
        description="对方反问身份、资质、用途或加微信方式时触发",
        param_keys=("question_kind",),
    ),
    # temporal (4)
    "silence_timeout": TriggerSpec(
        id="silence_timeout",
        label="静默超时",
        category="temporal",
        description="对方持续未发声超过设定秒数时触发",
        param_keys=("min_seconds",),
        default_params={"min_seconds": 8.0},
    ),
    "call_duration": TriggerSpec(
        id="call_duration",
        label="通话时长阈值",
        category="temporal",
        description="整通电话累计时长超过设定秒数时触发",
        param_keys=("min_seconds",),
        default_params={"min_seconds": 140.0},
    ),
    "speech_rate_window": TriggerSpec(
        id="speech_rate_window",
        label="语速区间窗口",
        category="temporal",
        description="检测对方短时语速过快或过慢时触发",
        param_keys=("min_cps", "max_cps"),
    ),
    "time_of_day": TriggerSpec(
        id="time_of_day",
        label="拨打时段条件",
        category="temporal",
        description="命中午休、非工作时间或指定时间窗时触发",
        param_keys=("start_hour", "end_hour"),
    ),
    # call (4)
    "opening_not_delivered": TriggerSpec(
        id="opening_not_delivered",
        label="开场白未播完",
        category="call",
        description="在开场白尚未完成播报的窗口期触发",
    ),
    "barge_in_detected": TriggerSpec(
        id="barge_in_detected",
        label="播报期插话",
        category="call",
        description="AI 播报期间检测到对方开口插话时触发",
        param_keys=("max_chars",),
    ),
    "hello_ladder_probe": TriggerSpec(
        id="hello_ladder_probe",
        label="连喂试探",
        category="call",
        description="对方连续说喂/听得到吗等线路试探语时触发",
        param_keys=("streak",),
    ),
    "assistant_voicemail": TriggerSpec(
        id="assistant_voicemail",
        label="小助理/语音信箱",
        category="call",
        description="开场并行识别手机智能助理、来电秘书或空号关机播报",
        param_keys=("group",),
    ),
    # profile (3)
    "caller_tag_match": TriggerSpec(
        id="caller_tag_match",
        label="供应商标签匹配",
        category="profile",
        description="命中供应商预设标签（VIP/同行/重点客户等）时触发",
        param_keys=("tags",),
    ),
    "gender_detected": TriggerSpec(
        id="gender_detected",
        label="对方性别画像",
        category="profile",
        description="旁路识别对方称呼/声线性别后触发动态话术分支",
        param_keys=("gender",),
    ),
    "repeat_caller_history": TriggerSpec(
        id="repeat_caller_history",
        label="历史重呼记录",
        category="profile",
        description="该号码曾有过往通话或跟进状态时触发",
        param_keys=("min_calls", "last_grade"),
    ),
    # rule (3)
    "turn_count_reached": TriggerSpec(
        id="turn_count_reached",
        label="对话轮次到达",
        category="rule",
        description="通话已进行到第 N 轮或以上时触发",
        param_keys=("min_turns",),
        default_params={"min_turns": 2},
    ),
    "goal_progress_state": TriggerSpec(
        id="goal_progress_state",
        label="目标账本状态",
        category="rule",
        description="GoalLedger 达到指定完成度或关键缺口状态时触发",
        param_keys=("status", "field_id"),
    ),
    "max_hits_guard": TriggerSpec(
        id="max_hits_guard",
        label="命中次数守卫",
        category="rule",
        description="控制本技能在单通电话内的最大触发次数",
        param_keys=("max_hits",),
    ),
    # special (3)
    "thinking_ack": TriggerSpec(
        id="thinking_ack",
        label="思考口癖静默",
        category="special",
        description="已开场后对方单说嗯/啊/呃等思考口癖时触发",
    ),
    "wrong_number_signal": TriggerSpec(
        id="wrong_number_signal",
        label="打错号信号",
        category="special",
        description="明确打错电话、查无此人或私人号码声明时触发",
        param_keys=("group",),
    ),
    "ai_farewell_output": TriggerSpec(
        id="ai_farewell_output",
        label="AI 说出告别语",
        category="special",
        description="主脑输出含礼貌道别关键词且满足轮次条件时触发",
    ),
}

# ---------------------------------------------------------------------------
# 6 categories x 34 Actions
# ---------------------------------------------------------------------------

ACTION_CATALOG: dict[str, ActionSpec] = {
    # flow (6)
    "hangup": ActionSpec(
        id="hangup",
        label="挂断通话",
        category="flow",
        description="播完当前短句（可选）后安全挂断并打上处置标签",
        param_keys=("disposition", "delay_s"),
    ),
    "transfer_human": ActionSpec(
        id="transfer_human",
        label="转人工队列",
        category="flow",
        description="将当前通话推送至人工坐席或主管跟进队列",
        param_keys=("queue", "strategy"),
        async_mock=True,
    ),
    "skip_turn": ActionSpec(
        id="skip_turn",
        label="静默跳过本轮",
        category="flow",
        description="不调用 LLM 与 TTS，等待对方继续说完",
    ),
    "block_interruption": ActionSpec(
        id="block_interruption",
        label="拦截误打断",
        category="flow",
        description="忽略短听讲语气词或回声碎片，保持 AI 正常播报",
    ),
    "goto_step": ActionSpec(
        id="goto_step",
        label="跳转规则步骤",
        category="flow",
        description="将技能状态机跳转到指定步骤编号",
        param_keys=("target_step",),
    ),
    "schedule_callback": ActionSpec(
        id="schedule_callback",
        label="创建定时重呼",
        category="flow",
        description="异步写入定时重呼任务队列，不阻塞当前通话",
        param_keys=("delay_minutes", "reason"),
        async_mock=True,
    ),
    # dialogue (6)
    "canned_reply": ActionSpec(
        id="canned_reply",
        label="播报固定短句",
        category="dialogue",
        description="0ms 直接播报配置的简短回应，不走 LLM",
        param_keys=("text", "event_key"),
    ),
    "inject_attention": ActionSpec(
        id="inject_attention",
        label="注入单轮注意力",
        category="dialogue",
        description="将一次性提醒写入 Slot 4，仅作用于本轮主脑生成",
        param_keys=("text",),
    ),
    "play_pre_audio": ActionSpec(
        id="play_pre_audio",
        label="播报前置变体音频",
        category="dialogue",
        description="从技能前置多变体音频池中防连重挑选一条播放",
        param_keys=("variants",),
    ),
    "play_post_audio": ActionSpec(
        id="play_post_audio",
        label="播报后置变体音频",
        category="dialogue",
        description="主回应结束后从后置多变体音频池播放一条收尾音",
        param_keys=("variants",),
    ),
    "append_disclaimer": ActionSpec(
        id="append_disclaimer",
        label="追加合规说明",
        category="dialogue",
        description="在当前话轮末尾追加合规声明或身份补充说明",
        param_keys=("text",),
    ),
    "switch_preset": ActionSpec(
        id="switch_preset",
        label="切换对话预设",
        category="dialogue",
        description="在通话中途切换模块化 conversation_presets 组合",
        param_keys=("preset_id",),
    ),
    # outreach (6)
    "send_sms_mock": ActionSpec(
        id="send_sms_mock",
        label="发送短信 (Mock)",
        category="outreach",
        description="异步触发短信通知模板，默认 Mock 且超时 <= 3s",
        param_keys=("template_id", "timeout_s"),
        async_mock=True,
        default_params={"timeout_s": 2.0},
    ),
    "send_wecom_mock": ActionSpec(
        id="send_wecom_mock",
        label="企微通知 (Mock)",
        category="outreach",
        description="异步推送企业微信消息提醒销售跟进",
        param_keys=("webhook_id", "timeout_s"),
        async_mock=True,
        default_params={"timeout_s": 2.0},
    ),
    "create_crm_note_mock": ActionSpec(
        id="create_crm_note_mock",
        label="写入 CRM 跟进记录",
        category="outreach",
        description="异步在 CRM 线索下追加本轮关键结论备注",
        param_keys=("note_template", "timeout_s"),
        async_mock=True,
        default_params={"timeout_s": 2.0},
    ),
    "push_callback_queue": ActionSpec(
        id="push_callback_queue",
        label="推入回访队列",
        category="outreach",
        description="将线索异步推入人工回访队列等待复核",
        param_keys=("priority", "timeout_s"),
        async_mock=True,
        default_params={"timeout_s": 2.0},
    ),
    "send_email_mock": ActionSpec(
        id="send_email_mock",
        label="发送邮件 (Mock)",
        category="outreach",
        description="异步发送报价需求汇总邮件，默认 Mock",
        param_keys=("template_id", "timeout_s"),
        async_mock=True,
        default_params={"timeout_s": 2.0},
    ),
    "tag_lead_grade": ActionSpec(
        id="tag_lead_grade",
        label="标记线索等级",
        category="outreach",
        description="按 A-F 级别预设当前通话的线索处置标签",
        param_keys=("grade", "tag"),
    ),
    # model_override (6)
    "switch_llm_model": ActionSpec(
        id="switch_llm_model",
        label="热切 LLM 模型",
        category="model_override",
        description="在通话中途切换主脑推理模型标识",
        param_keys=("model",),
    ),
    "switch_asr_provider": ActionSpec(
        id="switch_asr_provider",
        label="热切 ASR 引擎",
        category="model_override",
        description="切换实时语音识别服务商或 8kHz 模型档位",
        param_keys=("provider",),
    ),
    "switch_tts_voice": ActionSpec(
        id="switch_tts_voice",
        label="热切 TTS 音色",
        category="model_override",
        description="动态切换语音合成音色 ID",
        param_keys=("voice_id",),
    ),
    "switch_tts_speed": ActionSpec(
        id="switch_tts_speed",
        label="调节 TTS 语速",
        category="model_override",
        description="安全钳制语速至 [0.7, 1.4] 区间",
        param_keys=("tts_speed",),
        default_params={"tts_speed": 1.0},
    ),
    "switch_tts_volume": ActionSpec(
        id="switch_tts_volume",
        label="调节 TTS 音量",
        category="model_override",
        description="安全钳制音量至 [0.2, 2.0] 区间",
        param_keys=("tts_volume",),
        default_params={"tts_volume": 1.0},
    ),
    "boost_volume": ActionSpec(
        id="boost_volume",
        label="提音量防听不清",
        category="model_override",
        description="将音量上调一档（安全上限 2.0）",
        param_keys=("factor",),
        default_params={"factor": 1.25},
    ),
    # tool_call (5)
    "call_webhook": ActionSpec(
        id="call_webhook",
        label="调用 Webhook",
        category="tool_call",
        description="异步 HTTP 回调外部系统，默认超时 <= 3s 且 Mock 安全",
        param_keys=("endpoint", "method", "timeout_s"),
        async_mock=True,
        default_params={"method": "POST", "timeout_s": 2.5},
    ),
    "call_client_action": ActionSpec(
        id="call_client_action",
        label="调用端侧动作",
        category="tool_call",
        description="向工作台或坐席端下发自定义事件指令",
        param_keys=("action_name", "timeout_s"),
        async_mock=True,
        default_params={"timeout_s": 2.0},
    ),
    "call_mcp_tool": ActionSpec(
        id="call_mcp_tool",
        label="调用 MCP 工具",
        category="tool_call",
        description="通过 MCP 插件协议调用外部工具，支持 loading_voice",
        param_keys=("server", "tool", "timeout_s", "loading_voice"),
        async_mock=True,
        default_params={"timeout_s": 3.0},
    ),
    "lookup_knowledge_base": ActionSpec(
        id="lookup_knowledge_base",
        label="检索知识库",
        category="tool_call",
        description="根据对方问题检索企业产品/常见问答知识库",
        param_keys=("query_slot", "top_k"),
        async_mock=True,
    ),
    "play_loading_voice": ActionSpec(
        id="play_loading_voice",
        label="播放工具等待垫音",
        category="tool_call",
        description="外部工具执行期间播报自然过渡音防冷场",
        param_keys=("text",),
    ),
    # environment (5)
    "set_max_pause_ms": ActionSpec(
        id="set_max_pause_ms",
        label="调整最大停顿时长",
        category="environment",
        description="安全钳制判停最大等待时间至 [300, 2000]ms",
        param_keys=("max_pause_ms",),
        default_params={"max_pause_ms": 800},
    ),
    "set_vad_threshold": ActionSpec(
        id="set_vad_threshold",
        label="调整 VAD 灵敏度",
        category="environment",
        description="安全钳制 VAD 阈值至 [0, 1000] 区间",
        param_keys=("vad_threshold",),
        default_params={"vad_threshold": 500},
    ),
    "set_barge_in_guard": ActionSpec(
        id="set_barge_in_guard",
        label="调整起手保护窗",
        category="environment",
        description="动态调整 AI 开口初期防误打断保护时长",
        param_keys=("guard_s",),
        default_params={"guard_s": 2.0},
    ),
    "set_hotwords": ActionSpec(
        id="set_hotwords",
        label="热更新 ASR 热词",
        category="environment",
        description="按当前业务场景动态增补专业名词热词列表",
        param_keys=("words",),
    ),
    "log_custom_event": ActionSpec(
        id="log_custom_event",
        label="记录自定义埋点",
        category="environment",
        description="向通话事件流写入一条结构化诊断标签",
        param_keys=("event_name", "payload"),
    ),
}


# ---------------------------------------------------------------------------
# Pydantic Validation Models
# ---------------------------------------------------------------------------


class SkillTriggerInput(BaseModel):
    trigger_type: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("trigger_type")
    @classmethod
    def _validate_trigger_type(cls, value: str) -> str:
        clean = value.strip()
        if clean not in TRIGGER_CATALOG:
            raise ValueError(f"Unknown trigger_type: {clean!r}")
        return clean


class SkillActionInput(BaseModel):
    action_type: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("action_type")
    @classmethod
    def _validate_action_type(cls, value: str) -> str:
        clean = value.strip()
        if clean not in ACTION_CATALOG:
            raise ValueError(f"Unknown action_type: {clean!r}")
        return clean

    @model_validator(mode="after")
    def _validate_timeout_param(self) -> "SkillActionInput":
        if "timeout_s" in self.params and self.params["timeout_s"] is not None:
            raw = self.params["timeout_s"]
            try:
                timeout_val = float(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"timeout_s must be numeric, got {raw!r}") from exc
            if timeout_val <= 0 or timeout_val > 30.0:
                raise ValueError(
                    f"timeout_s must be in (0, 30.0], got {timeout_val}"
                )
            self.params["timeout_s"] = timeout_val
        return self


class SkillStepInput(BaseModel):
    action_index: int = Field(..., ge=1)
    actions: list[SkillActionInput] = Field(..., min_length=1)


class SkillItemSpec(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    group_id: str = Field(default="default_outbound")
    enabled: bool = True
    priority: int = Field(default=100, ge=1, le=9999)
    match_count: int = Field(default=-1, ge=-1)
    logic: Literal["AND", "OR"] = "AND"
    triggers: list[SkillTriggerInput] = Field(..., min_length=1)
    steps: list[SkillStepInput] = Field(..., min_length=1)
    pre_audio_variants: list[str] = Field(default_factory=list)
    post_audio_variants: list[str] = Field(default_factory=list)
    description: str = ""

    @field_validator("pre_audio_variants", "post_audio_variants")
    @classmethod
    def _cap_audio_variants(cls, value: list[str]) -> list[str]:
        return [str(v).strip() for v in value if str(v).strip()][:100]


def validate_skill_item_payload(payload: dict[str, Any]) -> SkillItemSpec:
    """Validate an untrusted Skill payload and raise ValueError on any schema error."""
    if not isinstance(payload, dict):
        raise ValueError("Skill payload must be a dict")
    try:
        return SkillItemSpec.model_validate(payload)
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(str(exc)) from exc


class PluginSpec(BaseModel):
    """Typed Webhook / Client / MCP plugin configuration (CCGPT P2)."""

    id: str = Field(..., min_length=1)
    kind: Literal["webhook", "client", "mcp"]
    name: str = Field(..., min_length=1)
    endpoint: str = Field(..., min_length=1)
    method: str = Field(default="POST")
    timeout_s: float = Field(default=2.5, ge=0.5, le=30.0)
    loading_voice: str = Field(default="")
    headers: dict[str, str] = Field(default_factory=dict)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)

    @field_validator("endpoint")
    @classmethod
    def _validate_endpoint(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("endpoint must be non-empty")
        return clean

    @field_validator("method")
    @classmethod
    def _normalize_method(cls, value: str) -> str:
        return value.strip().upper() or "POST"


def validate_plugin_spec_payload(payload: dict[str, Any]) -> PluginSpec:
    """Validate an untrusted PluginSpec payload and raise ValueError on error."""
    if not isinstance(payload, dict):
        raise ValueError("Plugin payload must be a dict")
    try:
        return PluginSpec.model_validate(payload)
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(str(exc)) from exc


def mock_execute_plugin(
    plugin: PluginSpec | dict[str, Any],
    sample_input: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic zero-network mock execution for Webhook/Client/MCP plugins."""
    spec = plugin if isinstance(plugin, PluginSpec) else validate_plugin_spec_payload(plugin)
    effective_timeout = min(3.0, float(spec.timeout_s))
    return {
        "plugin_id": spec.id,
        "kind": spec.kind,
        "name": spec.name,
        "endpoint": spec.endpoint,
        "method": spec.method,
        "timeout_s": effective_timeout,
        "loading_voice": spec.loading_voice,
        "mock": True,
        "status": "ok",
        "latency_ms": 12,
        "echo_input": dict(sample_input or {}),
        "output": {
            "message": f"[MOCK] {spec.kind}:{spec.name} executed safely without network",
        },
    }


# ---------------------------------------------------------------------------
# Catalog & Default 8 Outbound Skill Templates
# ---------------------------------------------------------------------------


def export_skill_catalog() -> dict[str, Any]:
    """Export JSON-serializable catalog metadata for bridge & frontend."""
    return {
        "trigger_count": len(TRIGGER_CATALOG),
        "action_count": len(ACTION_CATALOG),
        "trigger_categories": [
            "semantic",
            "temporal",
            "call",
            "profile",
            "rule",
            "special",
        ],
        "action_categories": [
            "flow",
            "dialogue",
            "outreach",
            "model_override",
            "tool_call",
            "environment",
        ],
        "triggers": [asdict(spec) for spec in TRIGGER_CATALOG.values()],
        "actions": [asdict(spec) for spec in ACTION_CATALOG.values()],
    }


def export_default_outbound_skills() -> list[dict[str, Any]]:
    """Return 8 default outbound skill templates aligned with CCGPT 3.0."""
    return [
        {
            "id": "tpl_opening_assistant_hangup",
            "name": "开场小助理与空号秒挂",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 10,
            "match_count": 1,
            "logic": "OR",
            "description": "开场并行识别手机智能助理、语音信箱或空号关机播报，0ms 挂断并打 F 标签。",
            "triggers": [
                {"trigger_type": "assistant_voicemail", "params": {"group": "assistant"}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "hangup", "params": {"disposition": "F_assistant"}},
                        {"action_type": "tag_lead_grade", "params": {"grade": "F", "tag": "智能助理"}},
                    ],
                }
            ],
        },
        {
            "id": "tpl_backchannel_guard",
            "name": "听讲语气词防误打断",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 15,
            "match_count": -1,
            "logic": "AND",
            "description": "AI 播报期过滤短听讲语气词，防止对方点头附和误截断播报。",
            "triggers": [
                {"trigger_type": "barge_in_detected", "params": {"max_chars": 2}},
                {"trigger_type": "keyword_match", "params": {"group": "backchannel"}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "block_interruption", "params": {}},
                    ],
                }
            ],
        },
        {
            "id": "tpl_hello_ladder_boost",
            "name": "三级连喂提音量与转微信",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 20,
            "match_count": 3,
            "logic": "AND",
            "description": "连续试探喂声时：第1次轻应，第2次提音量，第3次转微信挂断。",
            "triggers": [
                {"trigger_type": "hello_ladder_probe", "params": {"streak": 1}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "canned_reply", "params": {"text": "哎，在的。"}},
                    ],
                },
                {
                    "action_index": 2,
                    "actions": [
                        {"action_type": "canned_reply", "params": {"text": "哎，听得到，您说。"}},
                        {"action_type": "boost_volume", "params": {"factor": 1.25}},
                    ],
                },
                {
                    "action_index": 3,
                    "actions": [
                        {"action_type": "canned_reply", "params": {"text": "可能信号不太好，稍后同事微信联系您。"}},
                        {"action_type": "hangup", "params": {"disposition": "signal_loss"}},
                    ],
                },
            ],
        },
        {
            "id": "tpl_hostile_breaker",
            "name": "强暴躁与投诉威胁熔断",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 25,
            "match_count": 1,
            "logic": "OR",
            "description": "检测到辱骂或投诉威胁时立即挂断并标记 E 级。",
            "triggers": [
                {"trigger_type": "sentiment_detect", "params": {"group": "hostile"}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "hangup", "params": {"disposition": "E_hostile"}},
                        {"action_type": "tag_lead_grade", "params": {"grade": "E", "tag": "强拒投诉"}},
                    ],
                }
            ],
        },
        {
            "id": "tpl_wrong_number_apology",
            "name": "打错号致歉秒挂",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 30,
            "match_count": 1,
            "logic": "OR",
            "description": "对方明确表示打错号或非目标公司时，极短致歉后挂断。",
            "triggers": [
                {"trigger_type": "wrong_number_signal", "params": {"group": "wrong_number"}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "canned_reply", "params": {"text": "不好意思打错了，打扰了。"}},
                        {"action_type": "hangup", "params": {"disposition": "F_wrong_number"}},
                    ],
                }
            ],
        },
        {
            "id": "tpl_silence_three_step",
            "name": "三次静默阶梯追问",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 40,
            "match_count": 3,
            "logic": "AND",
            "description": "连续静默 8s 时逐级温和提醒，第 3 次礼貌道别并入定时重呼队列。",
            "triggers": [
                {"trigger_type": "silence_timeout", "params": {"min_seconds": 8.0}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "inject_attention", "params": {"text": "对方较久未出声，简短自然确认是否还在听。"}},
                    ],
                },
                {
                    "action_index": 2,
                    "actions": [
                        {"action_type": "inject_attention", "params": {"text": "再次轻声确认信号或是否方便继续沟通。"}},
                        {"action_type": "set_max_pause_ms", "params": {"max_pause_ms": 1200}},
                    ],
                },
                {
                    "action_index": 3,
                    "actions": [
                        {"action_type": "schedule_callback", "params": {"delay_minutes": 120, "reason": "no_response"}},
                        {"action_type": "hangup", "params": {"disposition": "no_answer"}},
                    ],
                },
            ],
        },
        {
            "id": "tpl_quote_captured_notify",
            "name": "抽取报价异步通知企微",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 50,
            "match_count": 1,
            "logic": "AND",
            "description": "成功抽取含税报价字段后异步通知企业微信并打 A/B 级标签。",
            "triggers": [
                {"trigger_type": "entity_extracted", "params": {"field_id": "monthly_rent"}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "send_wecom_mock", "params": {"webhook_id": "sales_quotes", "timeout_s": 2.0}},
                        {"action_type": "create_crm_note_mock", "params": {"note_template": "已获取初步报价", "timeout_s": 2.0}},
                    ],
                }
            ],
        },
        {
            "id": "tpl_ai_farewell_close",
            "name": "礼貌告别兜底挂断",
            "group_id": "default_outbound",
            "enabled": True,
            "priority": 60,
            "match_count": 1,
            "logic": "AND",
            "description": "通话满 2 轮且 AI 输出告别语后安全挂断并归档。",
            "triggers": [
                {"trigger_type": "turn_count_reached", "params": {"min_turns": 2}},
                {"trigger_type": "ai_farewell_output", "params": {}},
            ],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {"action_type": "hangup", "params": {"disposition": "ai_farewell"}},
                    ],
                }
            ],
        },
    ]
