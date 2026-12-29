from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, TurnHandlingOptions, cli
from livekit.plugins import openai, silero
from qwen_stt import QwenSTT
from qwen_streaming_stt import QwenStreamingSTT
from phone_transcript import attach_phone_transcript
from consultation_voice import VoiceJournal, VoiceController, ConsultationAssistant, SPOKEN_STYLE, build_turn_latency_payload
from turn_profile import turn_profile
from preflight import preflight_enabled
from minimax_tts import MinimaxTTS
# Phase 0（FR-010）：真机房间分类收敛到纯函数，改正三处把 sim-ai-* 当非真机的判断。
from room_kind import (
    NoopVoiceJournal,
    channel_mode_for_room,
    is_real_device_room,
    is_web_test_room,
    prefer_phone_for_room,
    should_play_v2_opening,
    should_wait_for_hello,
    uses_phone_voice_controller,
)

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Phase 1 公共底座（FR-003/FR-006）：回合规则阈值与主脑参数统一从清单/配置对象读取。
from services.conversation.call_state import CallSettings
from services.conversation.context import TurnParams
from services.conversation.rules import (
    FALSE_INTERRUPTION_TIMEOUT_S,
    INTERRUPTION_MIN_WORDS,
    VAD_TIMEOUT_S,
    WAIT_FOR_HELLO_WINDOW_S,
)
# W1 Day 4：编译规格 → STT 领域热词的纯助手（提取逻辑只在 agent_store 一份）。
from services.task.agent_store import (
    extract_hotwords_from_call_task_spec,
    extract_tts_voice_from_call_task_spec,
)

logger = logging.getLogger("persona-voice-agent")

# W1 Day 3：试麦房间 metadata 的硬上限（与路由侧 20KB 护栏同值）。
WEB_TEST_METADATA_MAX_CHARS = 20 * 1024


def _configuration_for_web_test_room(room_name: str, room_metadata: str | None) -> dict:
    """web-test-* 试麦房间：从房间 metadata 解出 open() 的 configuration。

    网页试麦（POST /api/inquiry-v2/voice/token）把编译好的规格
    ``{call_task_spec}`` 以 JSON 字符串挂在房间 metadata 上；worker 接房时
    在这里解出来，让真机同款回合链路拿到配置。行为边界：
    - 仅 web-test-* 生效（判断唯一来源是 room_kind.is_web_test_room）；
    - metadata 必须是 JSON 对象（dict），其余类型一律 {}；
    - 任何解析失败或超过 ``WEB_TEST_METADATA_MAX_CHARS`` 硬上限 → {}
      （宁可空配，不可坏配，绝不打断 worker 接房）。
    """
    if not is_web_test_room(room_name):
        return {}
    if not isinstance(room_metadata, str) or not room_metadata:
        return {}
    if len(room_metadata) > WEB_TEST_METADATA_MAX_CHARS:
        return {}
    try:
        parsed = json.loads(room_metadata)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _resolve_vad_timeout_s(
    skill_overrides: dict | None = None,
    settings: CallSettings | None = None,
) -> float:
    """解析 VAD / 判停推理超时阈值：skill_overrides > CallSettings.vad_timeout_s > VAD_TIMEOUT_S。"""
    if isinstance(skill_overrides, dict):
        vad_cfg = skill_overrides.get("vad")
        raw = vad_cfg.get("timeout_s") if isinstance(vad_cfg, dict) else None
        if raw is None:
            raw = skill_overrides.get("vad_timeout_s")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
            return float(raw)
    effective_settings = settings or CallSettings.from_env()
    val = getattr(effective_settings, "vad_timeout_s", None)
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
        return float(val)
    return float(VAD_TIMEOUT_S)


def _extract_finite_number(raw) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _resolve_interruption_min_duration_s(
    skill_overrides: dict | None = None,
    *,
    default_s: float = 0.45,
) -> float:
    """Resolve interruption.min_duration (seconds) from skill_overrides interruption_ms."""
    if isinstance(skill_overrides, dict):
        raw = None
        intr_cfg = skill_overrides.get("interruption")
        if isinstance(intr_cfg, dict):
            raw = intr_cfg.get("interruption_ms")
            if raw is None:
                raw = intr_cfg.get("min_duration_ms")
        if raw is None:
            voice_cfg = skill_overrides.get("voice")
            if isinstance(voice_cfg, dict):
                raw = voice_cfg.get("interruption_ms")
        if raw is None:
            raw = skill_overrides.get("interruption_ms")
        ms = _extract_finite_number(raw)
        if ms is not None and ms > 0:
            clamped_ms = max(100.0, min(5000.0, ms))
            return round(clamped_ms / 1000.0, 4)
    return float(os.getenv("VOICE_INTERRUPTION_MIN_S", str(default_s)))


def _resolve_endpoint_max_delay_s(
    skill_overrides: dict | None = None,
    *,
    default_s: float = 1.5,
) -> float:
    """Resolve endpointing.max_delay (seconds) from skill_overrides max_pause_ms."""
    if isinstance(skill_overrides, dict):
        raw = None
        ep_cfg = skill_overrides.get("endpointing")
        if isinstance(ep_cfg, dict):
            raw = ep_cfg.get("max_pause_ms")
        if raw is None:
            voice_cfg = skill_overrides.get("voice")
            if isinstance(voice_cfg, dict):
                raw = voice_cfg.get("max_pause_ms")
        if raw is None:
            raw = skill_overrides.get("max_pause_ms")
        ms = _extract_finite_number(raw)
        if ms is not None and ms > 0:
            clamped_ms = max(300.0, min(2000.0, ms))
            return round(clamped_ms / 1000.0, 4)
    return float(os.getenv("VOICE_ENDPOINT_MAX_S", str(default_s)))


def _resolve_tts_speed(skill_overrides: dict | None = None) -> float | None:
    """Resolve optional TTS speech_rate from skill_overrides (None -> MinimaxTTS env fallback)."""
    if isinstance(skill_overrides, dict):
        raw = None
        tts_cfg = skill_overrides.get("tts")
        if isinstance(tts_cfg, dict):
            raw = tts_cfg.get("tts_speed")
            if raw is None:
                raw = tts_cfg.get("speed")
        if raw is None:
            voice_cfg = skill_overrides.get("voice")
            if isinstance(voice_cfg, dict):
                raw = voice_cfg.get("tts_speed")
        if raw is None:
            raw = skill_overrides.get("tts_speed")
        val = _extract_finite_number(raw)
        if val is not None and val > 0:
            return max(0.5, min(2.0, val))
    return None


class TimeoutProtectedTurnDetector:
    """CCGPT 3.0 P0 #4：异步语义判停超时保护壳（超时或异常立即降级返回 1.0，不阻塞音频流）。"""

    def __init__(self, inner, *, timeout_s: float = VAD_TIMEOUT_S, audit=None) -> None:
        self._inner = inner
        self.timeout_s = max(0.01, float(timeout_s))
        self._audit = audit

    @property
    def model(self):
        return getattr(self._inner, "model", None)

    @property
    def provider(self):
        return getattr(self._inner, "provider", None)

    def supports_language(self, language: str | None) -> bool:
        fn = getattr(self._inner, "supports_language", None)
        return bool(fn(language)) if callable(fn) else True

    async def unlikely_threshold(self, language: str | None) -> float | None:
        fn = getattr(self._inner, "unlikely_threshold", None)
        if not callable(fn):
            return None
        res = fn(language)
        if asyncio.iscoroutine(res):
            return await res
        return res

    async def predict_end_of_turn(self, chat_ctx, *, timeout: float | None = None) -> float:
        effective_timeout = (
            min(self.timeout_s, float(timeout))
            if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout > 0
            else self.timeout_s
        )
        started = time.monotonic()
        try:
            coro = self._inner.predict_end_of_turn(chat_ctx, timeout=effective_timeout)
        except TypeError:
            coro = self._inner.predict_end_of_turn(chat_ctx)
        try:
            return float(await asyncio.wait_for(coro, timeout=effective_timeout))
        except asyncio.TimeoutError:
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            if callable(self._audit):
                self._audit("vad_timeout_skipped", {
                    "stage": "turn_detector",
                    "timeout_s": effective_timeout,
                    "elapsed_ms": elapsed_ms,
                    "reason": "timeout",
                })
            return 1.0
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            if callable(self._audit):
                self._audit("vad_timeout_skipped", {
                    "stage": "turn_detector",
                    "timeout_s": effective_timeout,
                    "elapsed_ms": elapsed_ms,
                    "reason": type(exc).__name__,
                })
            return 1.0


def observe_vad_inference_latency(
    metrics_obj,
    *,
    timeout_s: float = VAD_TIMEOUT_S,
    audit=None,
) -> bool:
    """CCGPT 3.0 P0 #4：观测 VADMetrics 推理耗时，超阈值轻量记审计而不阻塞音频流。"""
    if metrics_obj is None:
        return False
    total = getattr(metrics_obj, "inference_duration_total", None)
    count = getattr(metrics_obj, "inference_count", None)
    single = getattr(metrics_obj, "inference_duration", None)
    max_dur = getattr(metrics_obj, "max_inference_duration", None)

    avg_s: float | None = None
    if (
        isinstance(total, (int, float))
        and not isinstance(total, bool)
        and isinstance(count, (int, float))
        and not isinstance(count, bool)
        and count > 0
    ):
        avg_s = float(total) / float(count)
    elif isinstance(single, (int, float)) and not isinstance(single, bool):
        avg_s = float(single)

    max_s: float | None = (
        float(max_dur)
        if isinstance(max_dur, (int, float)) and not isinstance(max_dur, bool)
        else None
    )
    candidates = [v for v in (avg_s, max_s) if v is not None]
    if not candidates:
        return False
    observed_s = max(candidates)
    if observed_s > float(timeout_s):
        if callable(audit):
            audit("vad_timeout_skipped", {
                "stage": "vad_metrics",
                "timeout_s": float(timeout_s),
                "observed_s": round(observed_s, 4),
                "avg_s": round(avg_s, 4) if avg_s is not None else None,
                "max_s": round(max_s, 4) if max_s is not None else None,
            })
        return True
    return False


def _build_turn_detector(*, timeout_s: float = VAD_TIMEOUT_S, audit=None):
    """R8 Step 5：LiveKit 原生多语言语义判停器（带优雅降级与超时保护，无权重环境回落 VAD）。"""
    if os.getenv("VOICE_SEMANTIC_EOU", "0").strip().lower() in ("0", "false", "off", "no"):
        return "vad"
    try:
        from livekit.plugins.turn_detector.multilingual import MultilingualModel
        return TimeoutProtectedTurnDetector(
            MultilingualModel(), timeout_s=timeout_s, audit=audit
        )
    except Exception as exc:
        logger.warning("multilingual_turn_detector_unavailable_fallback_vad: %s", exc)
        return "vad"


def _brief_buyer(buyer_identity: str) -> str:
    """R8 Step 5：从 CallTaskSpec.buyer_identity 提取开场自报短称呼（零硬编码公司/人名）。

    「深圳觅拓机器人采购这边的采购专员」→「深圳觅拓机器人采购」；
    「广州星河会展的采购专员」→「广州星河会展」。
    """
    identity = (buyer_identity or "").strip()
    if not identity:
        return ""
    cleaned = identity
    for suffix in ("采购专员", "采购助理", "采购负责人", "专员", "助理", "这边", "的"):
        while cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
    cleaned = cleaned.strip("的地")
    if not cleaned:
        return ""
    if "公司" in cleaned:
        cleaned = cleaned.split("公司")[0] + "公司"
    return cleaned[:12]
AGENT_NAME = os.getenv("LIVEKIT_AGENT_NAME", "persona-voice-agent")


def required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def should_attach_r7_turn_trace(journal, controller, room_name: str | None) -> bool:
    """真机房间与 web-test-* 试麦房间均挂 r7_turn_trace（保证 _wd.note_interrupted 生效）。"""
    return isinstance(controller, VoiceController) and (
        journal is not None or is_web_test_room(room_name)
    )


def should_mount_knowledge_base(
    route: str,
    room_name: str | None,
    business_instructions: str | None,
    v2_task,
) -> bool:
    """档案显式声明 knowledge_base 时，真机 pipeline-minimax 与 web-test-* 试麦房间均挂载知识库。"""
    if not business_instructions:
        return False
    if route != 'pipeline-minimax' and not is_web_test_room(room_name):
        return False
    return bool(
        v2_task is not None
        and v2_task.prompt_config is not None
        and v2_task.prompt_config.knowledge_base
    )


def resolve_orchestrator_route(
    route: str,
    journal,
    business_instructions,
    configuration: dict,
    *,
    is_web_test: bool = False,
) -> str | None:
    """M8 routing (pure; unit-tested in tests/inquiry/test_m8_route_b.py).

    Returns 'v2_goal_adapter' when the open() configuration carries a dict
    call_task_spec (V2 brain on LiveKitGoalAdapter), else None.
    阶段 6.3 删除 V1 路线 A（ProcurementOrchestrator / question_outline 编排）后，
    不再回退 V1：无 call_task_spec 的会话（自由对话）不挂编排器。
    W1 Day 3（裁定追加）：web-test-* 试麦房间不走 VoiceJournal（journal=None、
    route 停留 'pipeline'），但「直连线上同款 worker」要求编译规格驱动 V2 脑
    ——只要带 dict call_task_spec 就挂 v2_goal_adapter。``is_web_test`` 由调用方
    经 room_kind.is_web_test_room 派生；缺省 False 时其余房间行为与今天完全一致
    （journal + pipeline-minimax 双门槛照旧）。
    """
    has_spec = isinstance(configuration.get('call_task_spec'), dict)
    if is_web_test:
        return 'v2_goal_adapter' if has_spec else None
    if not journal or route != 'pipeline-minimax':
        return None
    return 'v2_goal_adapter' if has_spec else None


def _load_silero_vad(silence_s: float):
    return silero.VAD.load(
        min_speech_duration=0.08,
        min_silence_duration=silence_s,
        prefix_padding_duration=0.3,
        activation_threshold=0.5,
        deactivation_threshold=0.35,
    )


def prewarm(proc) -> None:
    """Pre-load Silero VAD ONNX models once per worker process (0ms cold-start lag)."""
    proc.userdata["vad_cache"] = {
        0.40: _load_silero_vad(0.40),
        0.45: _load_silero_vad(0.45),
        0.52: _load_silero_vad(0.52),
    }


server = AgentServer(
    setup_fnc=prewarm,
    num_idle_processes=int(os.getenv('LIVEKIT_AGENT_IDLE_PROCESSES', '1')),
)


def publish_web_test_transcript(room, role: str, text: str):
    """Best-effort DataChannel transcript push for web-test-* rooms (never blocks audio)."""
    clean = (text or "").strip()
    if not clean:
        return None
    local_participant = getattr(room, "local_participant", None)
    publish_data = getattr(local_participant, "publish_data", None)
    if not callable(publish_data):
        return None
    payload = json.dumps({"role": role, "text": clean}, ensure_ascii=False).encode("utf-8")

    async def _send() -> None:
        try:
            await publish_data(payload, reliable=True)
        except Exception:
            logger.debug("web_test_transcript_publish_failed", exc_info=True)

    return asyncio.create_task(_send())


@server.rtc_session(agent_name=AGENT_NAME)
async def persona_voice(ctx: JobContext) -> None:
    await ctx.connect()
    ctx.log_context_fields = {"room": ctx.room.name}
    consultation=is_real_device_room(ctx.room.name)
    journal=VoiceJournal(ctx.room.name) if consultation else None
    speech={}
    route='pipeline'
    business_instructions=None
    configuration={}
    if journal:
        try:
            consultation_id = None
            if ctx.room.name.startswith('sim-ai-'):
                participant = await ctx.wait_for_participant()
                consultation_id = participant.attributes.get('persona.consultation_id')
            configuration=await journal.start(consultation_id)
            speech=configuration['speech']
            route=configuration.get('voice_route','pipeline')
            business_instructions=configuration.get('business_instructions')
        except Exception:
            await journal.close()
            raise
    elif is_web_test_room(ctx.room.name):
        # W1 Day 3：浏览器试麦房间（web-test-*）不走 VoiceJournal，配置直接来自
        # 房间 metadata 里的编译规格（POST /api/inquiry-v2/voice/token 挂上去的）。
        # 解析失败/超限一律得 {}，其余房间维持今天的原样（configuration 恒 {}）。
        configuration = _configuration_for_web_test_room(
            ctx.room.name, getattr(ctx.room, "metadata", None)
        )
        # 等待浏览器用户入房后再开播开场白，防止 createDispatch 先于浏览器 connect 导致开场白播空。
        await ctx.wait_for_participant()
    # W1 Day 4：编译规格里的领域热词 → STT（显式 hotwords 键优先，缺了回落 subjects）。
    # 任何房间种类都安全：无规格/脏形状 → 空元组，适配器自然默认，行为不变。
    stt_hotwords = extract_hotwords_from_call_task_spec(
        configuration.get('call_task_spec') if isinstance(configuration, dict) else None
    )
    speech_to_text=None
    if route in ('pipeline', 'pipeline-minimax'):
        # M8.5: real-phone rooms default to the phone-balanced VAD profile (0.70s
        # silence) unless VOICE_TURN_PROFILE pins one. FR-010: sim-ai-* 是真机房间，
        # 与 consult-* 一样用 phone-balanced profile（不再当作非真机）。
        profile = turn_profile(
            prefer_phone=prefer_phone_for_room(ctx.room.name)
        )
        _raw_spec = configuration.get('call_task_spec') if isinstance(configuration, dict) else None
        _raw_overrides = (
            (_raw_spec.get('prompt_config') or {}).get('skill_overrides')
            if isinstance(_raw_spec, dict) and isinstance(_raw_spec.get('prompt_config'), dict)
            else None
        )
        compiled_tts_voice = extract_tts_voice_from_call_task_spec(_raw_spec)
        compiled_tts_speed = _resolve_tts_speed(_raw_overrides)
        synthesis = MinimaxTTS(
            audit=journal.emit if journal else None,
            key=speech.get('key'),
            tts_voice=compiled_tts_voice or speech.get('voice'),
            speech_rate=compiled_tts_speed,
        )
        ctx.add_shutdown_callback(synthesis.aclose)
        if route == 'pipeline-minimax':
            # TTS key comes from open (MiniMax); ASR uses the saved Qwen key via stt_key.
            # W1 Day 4：带编译规格的会话把领域热词透传给 STT（无规格 → 空元组）。
            speech_to_text = QwenStreamingSTT(audit=journal.emit if journal else None,
                                              key=speech.get('stt_key'), workspace=speech.get('workspace'),
                                              hotwords=stt_hotwords) if consultation else QwenSTT()
        else:
            # W1 Day 4：同上，非 consultation 的流式路径（含 web-test 试麦）同样透传。
            speech_to_text = QwenStreamingSTT(audit=journal.emit if journal else None, hotwords=stt_hotwords, **speech) if consultation or os.getenv('ASR_MODE', 'streaming') == 'streaming' else QwenSTT()
        vad_cache = ctx.proc.userdata.get("vad_cache") if hasattr(ctx, "proc") else None
        vad_silence = profile['vad_silence']
        vad = (vad_cache.get(vad_silence) if isinstance(vad_cache, dict) else None) or _load_silero_vad(vad_silence)
        vad_timeout_s = _resolve_vad_timeout_s(_raw_overrides)
        endpoint_max_s = _resolve_endpoint_max_delay_s(
            _raw_overrides, default_s=profile['endpoint_max']
        )
        endpoint_min_s = min(
            float(os.getenv("VOICE_ENDPOINT_MIN_S", str(profile['endpoint_min']))),
            endpoint_max_s,
        )
        interruption_min_s = _resolve_interruption_min_duration_s(
            _raw_overrides, default_s=profile.get('interruption_min', 0.45)
        )
        session = AgentSession(
            stt=speech_to_text,
            # R4 改动 1：改用泛型 openai.LLM 构造（with_deepseek 不透传 max_tokens/extra_body）。
            # max_completion_tokens=80：电话短句场景硬顶回复长度，压 TTFT 与生成时长；
            # extra_body 关闭 DashScope 兼容入口的思考模式（qwen 系模型必关，deepseek 系忽略该字段）。
            llm=openai.LLM(
                model=os.getenv("LLM_MODEL", "qwen-plus"),
                api_key=required("DEEPSEEK_API_KEY"),
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
                temperature=float(os.getenv("LLM_TEMPERATURE", str(TurnParams().temperature))),
                max_completion_tokens=int(os.getenv("LLM_MAX_TOKENS", str(TurnParams().max_tokens))),
                extra_body={"enable_thinking": False},
            ),
            tts=synthesis,
            vad=vad,
            transcription_timeout=4.0,
            aec_warmup_duration=2.0,
            turn_handling=TurnHandlingOptions(
                turn_detection=_build_turn_detector(
                    timeout_s=vad_timeout_s,
                    audit=journal.emit if journal else None,
                ),
                endpointing={
                    "mode": "dynamic",
                    "min_delay": endpoint_min_s,
                    "max_delay": endpoint_max_s,
                    "alpha": 0.9,
                },
                interruption={
                    "enabled": True,
                    "mode": "vad",
                    "min_duration": interruption_min_s,
                    # R8：LiveKit 1.8.10 中文按单汉字计词（split_character=True）——
                    # min_words=2 使单字口癖（「嗯/喂/啊」）不掐断 AI，静默后由
                    # resume_false_interruption 自动断点续播；≥2 字真实说话正常打断。
                    "min_words": int(os.getenv("VOICE_INTERRUPTION_MIN_WORDS", str(INTERRUPTION_MIN_WORDS))),
                    "false_interruption_timeout": float(os.getenv("VOICE_FALSE_INTERRUPTION_S", str(FALSE_INTERRUPTION_TIMEOUT_S))),
                    "resume_false_interruption": True,
                    # CCGPT 3.0 P0：不可打断播报（开场白）期间继续送 ASR，供 on_opening_asr 并行拦截小助理/语音信箱。
                    "discard_audio_if_uninterruptible": False,
                },
                preemptive_generation={"enabled": preflight_enabled(), "preemptive_tts": False,
                                       "max_retries": 2, "max_speech_duration": 10.0},
            ),
        )
        # R7：orchestrator.core.turn_id 在后面才创建，用引用字典回填。声明提到
        # journal 块之外：W1 Day 3 起 web-test-* 试麦房间（journal=None）挂编排器
        # 时也要回填；闭包与回填共享同一个 dict，真机路径行为不变。
        orch_ref: dict = {}
        if journal and route == 'pipeline-minimax':
            user_stage: dict = {}
            @session.on('agent_false_interruption')
            def false_interruption(event):
                # R8 Step 5：LiveKit 原生假打断（单字口癖不掐断，静默后断点续播）观测。
                journal.emit('false_interruption', {'resumed': bool(getattr(event, 'resumed', False))})
            @session.on('metrics_collected')
            def eou_capture(event):
                # R4 改动 3：EOU（end_of_turn_delay）只出现在 metrics_collected 的 EOUMetrics
                # 上（assistant item.metrics 不带），先暂存，随下一条 assistant turn_latency 一起落盘。
                metrics_obj = getattr(event, 'metrics', None)
                if type(metrics_obj).__name__ == 'VADMetrics':
                    observe_vad_inference_latency(
                        metrics_obj, timeout_s=vad_timeout_s, audit=journal.emit
                    )
                    return
                if type(metrics_obj).__name__ != 'EOUMetrics':
                    return
                # 对外字段名是 end_of_utterance_delay（内部 _EndOfTurnMetrics 才叫 end_of_turn_delay）
                value = getattr(metrics_obj, 'end_of_utterance_delay', None)
                if isinstance(value, (int, float)):
                    user_stage['end_of_turn_delay'] = round(value, 3)
                for key in ('transcription_delay', 'on_user_turn_completed_delay'):
                    value = getattr(metrics_obj, key, None)
                    if isinstance(value, (int, float)):
                        user_stage[key] = round(value, 3)
            @session.on('conversation_item_added')
            def turn_metrics(event):
                # Per-turn latency (seconds) for the phone latency test; numbers
                # only — no transcript text in audit payloads.
                item = getattr(event, 'item', None)
                metrics = getattr(item, 'metrics', None)
                if getattr(item, 'role', None) != 'assistant' or not metrics:
                    return
                # R7 改动 5：turn_latency 补 turn_id / interrupted / message_id——
                # 区分正常轮与被掐轮（时延 P50/P95 不再被碎片轮污染），并与
                # consult_messages(message_id)、v2_extract_latency(turn_id) 对齐。
                core = orch_ref.get('core')
                payload = build_turn_latency_payload(
                    metrics, user_stage,
                    turn_id=getattr(core, 'turn_id', None),
                    interrupted=bool(getattr(item, 'interrupted', False)),
                    message_id=getattr(item, 'id', None),
                )
                user_stage.clear()
                journal.emit('turn_latency', payload=payload)
    else:
        raise ValueError('Unsupported voice route')

    if isinstance(speech_to_text, QwenStreamingSTT):
        @session.on('user_state_changed')
        def user_state_changed(event):
            # With turn_detection='vad', these transitions come from VAD hooks.
            if event.new_state in ('speaking', 'listening'):
                speech_to_text.set_user_speaking(event.new_state == 'speaking')

    attach_phone_transcript(session, ctx.room.name)
    controller_journal = journal if journal is not None else (
        NoopVoiceJournal() if uses_phone_voice_controller(ctx.room.name) else None
    )
    controller = VoiceController(ctx, session, controller_journal) if controller_journal is not None else None
    if controller:
        controller.voice_route = route
        controller._r7_last_tts_discard_ms = None  # R7：捕获最近一次 TTS 丢弃毫秒数。
        controller.attach()
        @session.on('user_input_transcribed')
        def _opening_asr_intercept(event):
            transcript = getattr(event, 'transcript', '') or ''
            is_final = bool(getattr(event, 'is_final', False))
            if not controller.handle_opening_transcript(transcript, is_final=is_final):
                controller.handle_barge_in_transcript(transcript, is_final=is_final)
        # R7 改动 5：tee journal.emit 捕获 tts_interrupted_ms（供 turn_interrupted.discarded_ms）。
        if journal is not None:
            _base_emit = journal.emit
            def _r7_emit_capture(action, payload=None):
                if action == 'tts_interrupted_ms':
                    try:
                        controller._r7_last_tts_discard_ms = (payload or {}).get('ms')
                    except Exception:
                        pass
                return _base_emit(action, payload)
            journal.emit = _r7_emit_capture
    # 动态问题大纲：V2 GoalAdapter（call_task_spec）。阶段 6.3 已删除 V1 路线 A
    # （ProcurementOrchestrator / question_outline 编排），无 call_task_spec 的
    # 会话（电话自由对话）直接用 business_instructions，不挂编排器。
    orchestrator=None
    v2_opening=None
    opening_audio=None
    v2_task=None  # brain-led（1.8）：知识库按档案声明挂载时要读 prompt_config
    orch_mode=resolve_orchestrator_route(route,journal,business_instructions,configuration,
                                         is_web_test=is_web_test_room(ctx.room.name))
    if orch_mode=='v2_goal_adapter':
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from services.conversation.livekit_adapter import LiveKitGoalAdapter
        from services.task.schemas import CallTaskSpec
        v2_task = CallTaskSpec.model_validate(configuration['call_task_spec'])
        if v2_task.prompt_config and v2_task.prompt_config.opening_template.strip():
            from services.conversation.prompt_builder import render_opening_template
            v2_opening = render_opening_template(v2_task).strip()
        channel_mode = channel_mode_for_room(ctx.room.name)  # FR-010: sim-ai-* 真机记为 l3_sip_phone；web-test-* 自动得 l2_web_voice
        # W1 Day 3：试麦房间 journal=None → audit=None（adapter 内部对 None 已有守卫，
        # 不上报账本事件）；真机房间仍传 journal.emit，行为不变。
        orchestrator = LiveKitGoalAdapter(v2_task, audit=journal.emit if journal else None, channel=channel_mode)
        orch_ref['core'] = orchestrator.core  # R7：供 turn_latency 回填 turn_id。
        decoupled_chat = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")
        if decoupled_chat:
            from services.conversation.prompt_builder import build_chat_brain_prompt
            business_instructions = build_chat_brain_prompt(v2_task)
        else:
            business_instructions = orchestrator.core.system_prompt
        ctx.add_shutdown_callback(orchestrator.aclose)
        if controller:
            controller.orchestrator = orchestrator
            # M8.5: flush v2_call_result BEFORE voice.closed (close_room hook);
            # aclose is idempotent so the shutdown callback stays as backstop.
            controller.before_close = orchestrator.aclose
        @session.on('conversation_item_added')
        def v2_outline_turn(event):
            item = getattr(event, 'item', None)
            text = getattr(item, 'text_content', None) if item else None
            if not text:
                return
            if getattr(item, 'role', None) == 'user':
                orchestrator.on_user_transcript(text)
                if is_web_test_room(ctx.room.name):
                    publish_web_test_transcript(ctx.room, 'customer', text)
            elif getattr(item, 'role', None) == 'assistant':
                orchestrator.note_assistant(text)
                if is_web_test_room(ctx.room.name):
                    publish_web_test_transcript(ctx.room, 'ai', text)
        # R7 改动 5：话轮因果追踪（注册在 v2_outline_turn 之后——保证本 handler 读到的
        # core.turn_id 已含当前用户话轮，与 v2_extract_latency / consult_messages 对齐）。
        # assistant 在本块之后才创建，经 controller.assistant 回引（session.start 前必已就位）。
        if should_attach_r7_turn_trace(journal, controller, ctx.room.name):
            @session.on('conversation_item_added')
            def r7_turn_trace(event):
                item = getattr(event, 'item', None)
                role = getattr(item, 'role', None)
                text = (getattr(item, 'text_content', '') or '').strip()
                if not text or role not in ('user', 'assistant'):
                    return
                trace_assistant = getattr(controller, 'assistant', None)
                if trace_assistant is None:
                    return
                metrics = getattr(item, 'metrics', {}) or {}
                turn_id_now = getattr(orchestrator.core, 'turn_id', None)
                if role == 'assistant':
                    interrupted = bool(getattr(item, 'interrupted', False))
                    trace_assistant.note_ai_played(text)
                    if journal is not None:
                        from consultation_voice import emit_turn_played_summary
                        emit_turn_played_summary(
                            journal, turn_id=turn_id_now,
                            filler_text=trace_assistant._last_filler_text,
                            body_text=trace_assistant._last_generated_text or text,
                            interrupted=interrupted,
                            actual_played_text=text,
                            message_id=getattr(item, 'id', None),
                        )
                    if interrupted:
                        controller._r7_pending_interrupt = {
                            'turn_id': turn_id_now,
                            'played_text': text,
                            'message_id': getattr(item, 'id', None),
                            'stopped_speaking_at': metrics.get('stopped_speaking_at'),
                        }
                    else:
                        controller._r7_pending_interrupt = None
                else:
                    pending = getattr(controller, '_r7_pending_interrupt', None)
                    controller._r7_pending_interrupt = None
                    if pending:
                        user_started = metrics.get('started_speaking_at')
                        ai_stopped = pending.get('stopped_speaking_at')
                        overlap_ms = None
                        if isinstance(user_started, (int, float)) and isinstance(ai_stopped, (int, float)):
                            overlap_ms = round(max(0.0, (ai_stopped - user_started)) * 1000, 1)
                        if journal is not None:
                            from consultation_voice import emit_turn_interrupted
                            emit_turn_interrupted(
                                journal, turn_id=pending.get('turn_id'),
                                played_text=pending.get('played_text'),
                                discarded_ms=getattr(controller, '_r7_last_tts_discard_ms', None),
                                trigger_asr_text=text,
                                trigger_turn_id=turn_id_now,
                                overlap_with_ai_ms=overlap_ms,
                            )
                        _wd = getattr(controller, 'silence_watchdog', None)
                        if _wd is not None:
                            # brain-led（2.4）：被打断 → 下一段静默按「刚被打断」处理（1.5s 接话）。
                            _wd.note_interrupted()
    knowledge=None
    if should_mount_knowledge_base(route, ctx.room.name, business_instructions, v2_task):
        from procurement_knowledge import ProcurementKnowledge
        knowledge=ProcurementKnowledge(audit=journal.emit if journal else None)  # 试麦房间无账簿
        ctx.add_shutdown_callback(knowledge.aclose)
    assistant=ConsultationAssistant(controller,business_instructions,knowledge)
    if orchestrator and isinstance(assistant,ConsultationAssistant):assistant.orchestrator=orchestrator
    if controller and isinstance(assistant,ConsultationAssistant):controller.assistant=assistant  # R7：r7_turn_trace 回引。
    if (
        v2_task is not None
        and v2_task.prompt_config is not None
        and hasattr(assistant, 'turn_policy')
        and v2_task.prompt_config.skill_overrides
    ):
        assistant.turn_policy.set_skill_overrides(v2_task.prompt_config.skill_overrides)
    # P0-1 Wait-for-Hello：真机（含 sim-ai-*）接通后先听对方是否先说「喂」，避免撞车导致连环喂喂喂。
    # FR-010: sim-ai-* 是真机，接通后等对方先开口在真机上生效。
    from services.conversation.ivr import should_listen_for_ivr
    hello_window_s = float(os.getenv('HELLO_WINDOW_SECONDS', str(WAIT_FOR_HELLO_WINDOW_S)))
    if (
        hello_window_s <= 0
        and v2_task is not None
        and should_listen_for_ivr(
            getattr(v2_task.supplier, 'phone', None),
            getattr(v2_task.supplier, 'extension', None),
        )
    ):
        # 400/座机/分机号保留短暂静听窗防抢话 IVR；1xx 手机直拨仍保持 0s 接通即说。
        hello_window_s = float(os.getenv('IVR_LISTEN_WINDOW_S', '1.5'))
    hello_gate = None
    if hello_window_s > 0 and should_wait_for_hello(route, v2_opening, ctx.room.name):
        from wait_for_hello import HelloGate
        hello_gate = HelloGate()

        @session.on('user_state_changed')
        def _hello_state(event):
            hello_gate.on_user_state(event.new_state)
    await session.start(agent=assistant, room=ctx.room)
    if should_play_v2_opening(route, ctx.room.name, v2_opening):
        # R4 改动 2：开场句改「先报自己 + 最后确认对方」的极短句（~18 字，2.2s 说完），
        # 问句放最后：对方抢答「是的」不会切掉关键信息；整体 allow_interruptions=False
        # 防接通瞬间杂音/误识别截断开场（仅开场这一句，后续轮次保持可打断）。
        from services.conversation.prompt_builder import _brief_supplier
        supplier_short = _brief_supplier(v2_task.supplier.name) if v2_task else "你们"
        buyer_short = _brief_buyer(v2_task.buyer_identity) if v2_task else ""
        # R8 Step 5：开场白参数化——优先用 CallTaskSpec.prompt_config.opening_template
        #（支持 {supplier_name}/{supplier_short}/{buyer_identity} 模板变量）；
        # 无模板时从 buyer_identity 动态提取买方短称呼，零硬编码公司/人名。
        opening_template = ((v2_task.prompt_config.opening_template if v2_task and v2_task.prompt_config else "") or "").strip()
        if not opening_template:
            # buyer-talk 4.12（D14）：档案没有开场模板不许拨号——记事件、直接关房。
            journal.emit('dial_rejected', {'reason': 'opening_template_missing'}) if journal else None
            await ctx.room.disconnect()
            return
        from services.conversation.prompt_builder import render_opening_template

        opening_text = render_opening_template(v2_task)  # 与文字侧同一份渲染
        if hasattr(assistant, 'turn_policy'):
            assistant.turn_policy.supplier_short = supplier_short
            assistant.turn_policy.buyer_short = buyer_short
            assistant.turn_policy.opening_line = opening_text
        # 0ms 开场音频预缓存：利用振铃期后台渲染/读盘（OPENING_AUDIO_CACHE=1）；
        # 等待窗放宽到 1.5s，保证首通（无磁盘缓存）也能命中渲染结果。
        from opening_audio import OpeningAudio, resolve_opening_lead_silence_s
        lead_silence_s = resolve_opening_lead_silence_s(
            v2_task.prompt_config.skill_overrides if v2_task and v2_task.prompt_config else None
        )
        pre_opening = OpeningAudio(
            session.tts, opening_text,
            audit=journal.emit if journal else None,
            lead_silence_s=lead_silence_s,
        )
        pre_opening.start()
        # R5：0ms 预缓存微垫音音频池（price/long/general），随开场音频同步在振铃期后台预热。
        if isinstance(assistant, ConsultationAssistant):
            from filler_audio import FillerAudioPool
            filler_pool = FillerAudioPool(session.tts, audit=journal.emit if journal else None)
            assistant.filler_pool = filler_pool
            filler_pool.start()
        if hello_gate is not None and await hello_gate.callee_spoke_first(hello_window_s):
            # 对方先喊了「喂」：不在 agent.py 抢播，交给 llm_node → TurnPolicyEngine
            #（opening_delivered=False → 立刻 0ms 吐出 opening_text 主动完成开场）。
            journal.emit('hello_gate', {'callee_first': True}) if journal else None
            return
        if hello_gate is not None and journal:
            journal.emit('hello_gate', {'callee_first': False})
        # 1.2s 内对方没先开口：主叫直接播预缓存开场，不再走 session.generate_reply 调一次 LLM。
        if hasattr(assistant, 'turn_policy'):
            assistant.turn_policy.mark_opening_delivered()
        frames = await pre_opening.frames(timeout=1.5)
        opening_handle = session.say(opening_text, audio=frames, allow_interruptions=False)
        if controller is not None:
            controller.begin_opening_playout(opening_handle)
            add_done = getattr(opening_handle, 'add_done_callback', None)
            if callable(add_done):
                add_done(lambda _h: controller.end_opening_playout())


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    cli.run_app(server)
