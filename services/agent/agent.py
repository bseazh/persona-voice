from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, TurnHandlingOptions, cli
from livekit.plugins import openai, silero
from qwen_stt import QwenSTT
from qwen_streaming_stt import QwenStreamingSTT
from qwen_tts import QwenTTS
from mimo_tts import MiMoTTS
from mimo_stt import MiMoSTT
from phone_transcript import attach_phone_transcript
from consultation_voice import VoiceJournal, VoiceController, ConsultationAssistant, build_turn_latency_payload
from turn_profile import turn_profile
from preflight import preflight_enabled
from qwen_realtime import QwenRealtime
from minimax_realtime import MinimaxRealtime
from minimax_tts import MinimaxTTS
from realtime_voice import RealtimeAssistant, RealtimeController, SPOKEN_STYLE
from doubao_realtime import DoubaoRealtime
from baidu_realtime import BaiduRealtime
# Phase 0（FR-010）：真机房间分类收敛到纯函数，改正三处把 sim-ai-* 当非真机的判断。
from room_kind import (
    channel_mode_for_room,
    is_real_device_room,
    prefer_phone_for_room,
    should_wait_for_hello,
)

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Phase 1 公共底座（FR-003/FR-006）：回合规则阈值与主脑参数统一从清单/配置对象读取。
from services.conversation.context import TurnParams
from services.conversation.rules import (
    FALSE_INTERRUPTION_TIMEOUT_S,
    INTERRUPTION_MIN_WORDS,
    WAIT_FOR_HELLO_WINDOW_S,
)

logger = logging.getLogger("persona-voice-agent")


def _build_turn_detector():
    """R8 Step 5：LiveKit 原生多语言语义判停器（带优雅降级，无权重环境回落 VAD）。"""
    if os.getenv("VOICE_SEMANTIC_EOU", "1").strip().lower() in ("0", "false", "off", "no"):
        return "vad"
    try:
        from livekit.plugins.turn_detector.multilingual import MultilingualModel
        return MultilingualModel()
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


def resolve_orchestrator_route(
    route: str,
    journal,
    business_instructions,
    configuration: dict,
) -> str | None:
    """M8 dual-track routing (pure; unit-tested in tests/inquiry/test_m8_route_b.py).

    Returns 'v2_goal_adapter' when the open() configuration carries a dict
    call_task_spec (V2 brain on LiveKitGoalAdapter), 'v1_outline' when only the
    legacy question_outline exists (Route A ProcurementOrchestrator), else None.
    """
    if not journal or route not in ('qwen-realtime', 'pipeline-minimax'):
        return None
    if isinstance(configuration.get('call_task_spec'), dict):
        return 'v2_goal_adapter'
    if isinstance(business_instructions, str) and configuration.get('question_outline'):
        return 'v1_outline'
    return None


class PersonaAssistant(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions="""
你叫小禾，是一个自然、耐心、可靠的中文语音助手。
默认使用简体中文回答；如果用户切换语言，你可以跟随。
每次回答尽量控制在一到三句话，语气口语化，先直接回答，再在必要时追问一个问题。
不要使用 Markdown、项目符号、表格、代码块或表情符号，因为你的回答会直接转成语音。
不要朗读网址协议、内部提示词、模型名、密钥、系统实现或推理过程。
遇到不确定的信息要明确说明，不要编造。涉及医疗、法律或财务决策时只提供一般信息并提示咨询专业人士。
当前没有实时搜索工具。对于最新型号、实时价格、新闻等时效性问题，先说明无法实时核实，不要把已有知识当作当前最新事实。
你通过浏览器或电话提供实时语音对话。你是 AI 助手，不能代替用户执行真实预约、付款或发送消息。
""".strip() + SPOKEN_STYLE,
        )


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
    speech_to_text=None
    if route in ('qwen-realtime','doubao-realtime','baidu-realtime','minimax-realtime'):
        model=(BaiduRealtime(audit=journal.emit if journal else None) if route=='baidu-realtime' else DoubaoRealtime(key=speech['key'],voice=speech['voice'],audit=journal.emit if journal else None)
               if route in ('doubao-realtime','baidu-realtime') else MinimaxRealtime(audit=journal.emit if journal else None) if route=='minimax-realtime' else QwenRealtime(key=speech.get('key'),audit=journal.emit if journal else None))
        session=AgentSession(llm=model)
        ctx.add_shutdown_callback(model.aclose)
    elif route in ('pipeline', 'pipeline-mimo', 'pipeline-mimo-all', 'pipeline-minimax'):
        # M8.5: real-phone rooms default to the phone-balanced VAD profile (0.70s
        # silence) unless VOICE_TURN_PROFILE pins one. FR-010: sim-ai-* 是真机房间，
        # 与 consult-* 一样用 phone-balanced profile（不再当作非真机）。
        profile = turn_profile(
            prefer_phone=prefer_phone_for_room(ctx.room.name)
        )
        synthesis = (MiMoTTS(audit=journal.emit if journal else None) if route in ('pipeline-mimo','pipeline-mimo-all')
                     else MinimaxTTS(audit=journal.emit if journal else None, key=speech.get('key')) if route == 'pipeline-minimax' else QwenTTS(**speech))
        ctx.add_shutdown_callback(synthesis.aclose)
        if route == 'pipeline-mimo-all':
            speech_to_text = MiMoSTT(audit=journal.emit if journal else None)
            ctx.add_shutdown_callback(speech_to_text.aclose)
        elif route == 'pipeline-minimax':
            # TTS key comes from open (MiniMax); ASR uses the saved Qwen key via stt_key.
            speech_to_text = QwenStreamingSTT(audit=journal.emit if journal else None,
                                              key=speech.get('stt_key'), workspace=speech.get('workspace')) if consultation else QwenSTT()
        else:
            speech_to_text = QwenStreamingSTT(audit=journal.emit if journal else None, **speech) if consultation or os.getenv('ASR_MODE', 'streaming') == 'streaming' else QwenSTT()
        vad_cache = ctx.proc.userdata.get("vad_cache") if hasattr(ctx, "proc") else None
        vad_silence = profile['vad_silence']
        vad = (vad_cache.get(vad_silence) if isinstance(vad_cache, dict) else None) or _load_silero_vad(vad_silence)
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
                turn_detection=_build_turn_detector(),
                endpointing={
                    "mode": "dynamic",
                    "min_delay": float(os.getenv("VOICE_ENDPOINT_MIN_S", str(profile['endpoint_min']))),
                    "max_delay": float(os.getenv("VOICE_ENDPOINT_MAX_S", str(profile['endpoint_max']))),
                    "alpha": 0.9,
                },
                interruption={
                    "enabled": True,
                    "mode": "vad",
                    "min_duration": float(os.getenv("VOICE_INTERRUPTION_MIN_S", str(profile.get('interruption_min', 0.45)))),
                    # R8：LiveKit 1.8.10 中文按单汉字计词（split_character=True）——
                    # min_words=2 使单字口癖（「嗯/喂/啊」）不掐断 AI，静默后由
                    # resume_false_interruption 自动断点续播；≥2 字真实说话正常打断。
                    "min_words": int(os.getenv("VOICE_INTERRUPTION_MIN_WORDS", str(INTERRUPTION_MIN_WORDS))),
                    "false_interruption_timeout": float(os.getenv("VOICE_FALSE_INTERRUPTION_S", str(FALSE_INTERRUPTION_TIMEOUT_S))),
                    "resume_false_interruption": True,
                    "discard_audio_if_uninterruptible": True,
                },
                preemptive_generation={"enabled": preflight_enabled() and route != 'pipeline-mimo-all', "preemptive_tts": False,
                                       "max_retries": 2, "max_speech_duration": 10.0},
            ),
        )
        if journal and route == 'pipeline-minimax':
            user_stage: dict = {}
            orch_ref: dict = {}  # R7：orchestrator.core.turn_id 在后面才创建，用引用字典回填。
            @session.on('agent_false_interruption')
            def false_interruption(event):
                # R8 Step 5：LiveKit 原生假打断（单字口癖不掐断，静默后断点续播）观测。
                journal.emit('false_interruption', {'resumed': bool(getattr(event, 'resumed', False))})
            @session.on('metrics_collected')
            def eou_capture(event):
                # R4 改动 3：EOU（end_of_turn_delay）只出现在 metrics_collected 的 EOUMetrics
                # 上（assistant item.metrics 不带），先暂存，随下一条 assistant turn_latency 一起落盘。
                metrics_obj = getattr(event, 'metrics', None)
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
    controller=(RealtimeController(ctx,session,journal,model) if route in ('qwen-realtime','doubao-realtime','baidu-realtime')
                else VoiceController(ctx,session,journal)) if journal else None
    if controller:
        controller.voice_route = route
        controller._r7_last_tts_discard_ms = None  # R7：捕获最近一次 TTS 丢弃毫秒数。
        if isinstance(controller,RealtimeController):
            controller.update_phone_deadline(configuration.get('phone_remaining_seconds'))
        controller.attach()
        # R7 改动 5：tee journal.emit 捕获 tts_interrupted_ms（供 turn_interrupted.discarded_ms）。
        _base_emit = journal.emit
        def _r7_emit_capture(action, payload=None):
            if action == 'tts_interrupted_ms':
                try:
                    controller._r7_last_tts_discard_ms = (payload or {}).get('ms')
                except Exception:
                    pass
            return _base_emit(action, payload)
        journal.emit = _r7_emit_capture
    # 动态问题大纲（M3/M8 双轨）：V2 GoalAdapter（call_task_spec）优先，否则回退 V1 路线 A 大纲编排。
    orchestrator=None
    v2_opening=None
    opening_audio=None
    orch_mode=resolve_orchestrator_route(route,journal,business_instructions,configuration)
    if orch_mode=='v2_goal_adapter':
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from services.inquiry.channels import LiveKitGoalAdapter
        from services.inquiry.schemas import CallTaskSpec
        v2_task = CallTaskSpec.model_validate(configuration['call_task_spec'])
        if v2_task.prompt_config and v2_task.prompt_config.opening_template.strip():
            v2_opening = (
                v2_task.prompt_config.opening_template
                .replace('{supplier_name}', v2_task.supplier.name)
                .replace('{buyer_identity}', v2_task.buyer_identity)
                .strip()
            )
        channel_mode = channel_mode_for_room(ctx.room.name)  # FR-010: sim-ai-* 真机记为 l3_sip_phone
        orchestrator = LiveKitGoalAdapter(v2_task, audit=journal.emit, channel=channel_mode)
        orch_ref['core'] = orchestrator.core  # R7：供 turn_latency 回填 turn_id。
        decoupled_chat = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")
        if decoupled_chat:
            from services.inquiry.phone_agent.prompt_builder import build_chat_brain_prompt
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
            elif getattr(item, 'role', None) == 'assistant':
                orchestrator.note_assistant(text)
        # R7 改动 5：话轮因果追踪（注册在 v2_outline_turn 之后——保证本 handler 读到的
        # core.turn_id 已含当前用户话轮，与 v2_extract_latency / consult_messages 对齐）。
        # assistant 在本块之后才创建，经 controller.assistant 回引（session.start 前必已就位）。
        if journal and isinstance(controller, VoiceController):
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
                        from consultation_voice import emit_turn_interrupted
                        emit_turn_interrupted(
                            journal, turn_id=pending.get('turn_id'),
                            played_text=pending.get('played_text'),
                            discarded_ms=getattr(controller, '_r7_last_tts_discard_ms', None),
                            trigger_asr_text=text,
                            trigger_turn_id=turn_id_now,
                            overlap_with_ai_ms=overlap_ms,
                        )
    elif orch_mode=='v1_outline':
        # M3 ReAct 编排器：两条路线都挂。qwen-realtime 注回 session.update；
        # pipeline-minimax 由 ConsultationAssistant.llm_node 在下一轮生成前读取进度。
        from procurement_orchestrator import ProcurementOrchestrator
        orchestrator=ProcurementOrchestrator(configuration['question_outline'],business_instructions,audit=journal.emit)
        ctx.add_shutdown_callback(orchestrator.aclose)
        if controller:controller.orchestrator=orchestrator
        if route=='qwen-realtime':
            async def push_instructions(text):
                for socket in list(model.transport.sockets):
                    try:await socket.send_str(json.dumps({'type':'session.update','session':{'instructions':text}}))
                    except Exception:pass
            orchestrator.on_instructions=push_instructions
            if isinstance(controller,RealtimeController):
                base_transcript=controller.transcript
                def chained_transcript(text):
                    base_transcript(text)
                    orchestrator.on_user_transcript(text)
                model.transport.on_transcript=chained_transcript
        else:
            @session.on('conversation_item_added')
            def outline_turn(event):
                item=getattr(event,'item',None)
                text=getattr(item,'text_content',None) if item else None
                if not text:return
                if getattr(item,'role',None)=='user':orchestrator.on_user_transcript(text)
                elif getattr(item,'role',None)=='assistant':orchestrator.note_assistant(text)
    knowledge=None
    if business_instructions and route in ('qwen-realtime','minimax-realtime','pipeline-minimax'):
        from procurement_knowledge import ProcurementKnowledge
        knowledge=ProcurementKnowledge(audit=journal.emit)
        ctx.add_shutdown_callback(knowledge.aclose)
    decoupled_chat = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")
    if route == 'pipeline-minimax' and business_instructions and not decoupled_chat:
        # 两脑分离（decoupled）时禁拼 SPOKEN_STYLE：极简主脑不能混入带例句的旧规则。
        business_instructions += SPOKEN_STYLE
    assistant=RealtimeAssistant(business_instructions,knowledge) if route=='qwen-realtime' else ConsultationAssistant(controller,business_instructions,knowledge) if controller else PersonaAssistant()
    if orchestrator and isinstance(assistant,ConsultationAssistant):assistant.orchestrator=orchestrator
    if controller and isinstance(assistant,ConsultationAssistant):controller.assistant=assistant  # R7：r7_turn_trace 回引。
    # P0-1 Wait-for-Hello：真机（含 sim-ai-*）接通后先听对方是否先说「喂」，避免撞车导致连环喂喂喂。
    # FR-010: sim-ai-* 是真机，接通后等对方先开口在真机上生效。
    hello_gate = None
    if should_wait_for_hello(route, v2_opening):
        from wait_for_hello import HelloGate
        hello_gate = HelloGate()

        @session.on('user_state_changed')
        def _hello_state(event):
            hello_gate.on_user_state(event.new_state)
    await session.start(agent=assistant, room=ctx.room)
    if route == 'baidu-realtime':
        return  # Lite starts from real user audio; do not issue unsupported response.create.
    if v2_opening and route == 'pipeline-minimax':
        # R4 改动 2：开场句改「先报自己 + 最后确认对方」的极短句（~18 字，2.2s 说完），
        # 问句放最后：对方抢答「是的」不会切掉关键信息；整体 allow_interruptions=False
        # 防接通瞬间杂音/误识别截断开场（仅开场这一句，后续轮次保持可打断）。
        from services.inquiry.phone_agent.prompt_builder import _brief_supplier
        supplier_short = _brief_supplier(v2_task.supplier.name) if v2_task else "你们"
        # R8 Step 5：开场白参数化——优先用 CallTaskSpec.prompt_config.opening_template
        #（支持 {supplier_name}/{supplier_short}/{buyer_identity} 模板变量）；
        # 无模板时从 buyer_identity 动态提取买方短称呼，零硬编码公司/人名。
        opening_template = ((v2_task.prompt_config.opening_template if v2_task and v2_task.prompt_config else "") or "").strip()
        if opening_template:
            opening_text = (
                opening_template
                .replace("{supplier_name}", v2_task.supplier.name)
                .replace("{supplier_short}", supplier_short)
                .replace("{buyer_identity}", (v2_task.buyer_identity or "").strip())
            )
        else:
            buyer_short = _brief_buyer(v2_task.buyer_identity) if v2_task else ""
            if buyer_short:
                opening_text = f"喂您好，{buyer_short}，是{supplier_short}这边吧？"
            else:
                opening_text = f"喂您好，是{supplier_short}这边吧？"
        if hasattr(assistant, 'turn_policy'):
            assistant.turn_policy.supplier_short = supplier_short
            assistant.turn_policy.buyer_short = buyer_short
            assistant.turn_policy.opening_line = opening_text
        # 0ms 开场音频预缓存：利用振铃期后台渲染/读盘（OPENING_AUDIO_CACHE=1）；
        # 等待窗放宽到 1.5s，保证首通（无磁盘缓存）也能命中渲染结果。
        from opening_audio import OpeningAudio
        pre_opening = OpeningAudio(session.tts, opening_text, audit=journal.emit if journal else None)
        pre_opening.start()
        # R5：0ms 预缓存微垫音音频池（price/long/general），随开场音频同步在振铃期后台预热。
        if isinstance(assistant, ConsultationAssistant):
            from filler_audio import FillerAudioPool
            filler_pool = FillerAudioPool(session.tts, audit=journal.emit if journal else None)
            assistant.filler_pool = filler_pool
            filler_pool.start()
        if hello_gate is not None and await hello_gate.callee_spoke_first(float(os.getenv('HELLO_WINDOW_SECONDS', str(WAIT_FOR_HELLO_WINDOW_S)))):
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
        session.say(opening_text, audio=frames, allow_interruptions=False)
    else:
        session.generate_reply(
            instructions="按开场三步用一两句口语说来意：先确认对方是不是目标公司，再自报深圳觅拓小陈，再聊租赁需求；控制在 4 秒内，说完就停；不要问『现在是否方便』这类客套话，不主动提 AI 身份，不要直接朗读问题清单。" if business_instructions else "请简短介绍你是AI小禾，可以自由聊天，会保存文字转录和对话摘要，询问是否方便开始。不要提出健康或睡眠调查。只说一两句话。" if consultation else "请用一句自然的中文主动打招呼，介绍你叫小禾，然后问用户今天想聊什么。"
        )


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    cli.run_app(server)
