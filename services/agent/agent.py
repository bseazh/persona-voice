from __future__ import annotations

import asyncio
import json
import logging
import os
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
from consultation_voice import VoiceJournal, VoiceController, ConsultationAssistant
from turn_profile import turn_profile
from preflight import preflight_enabled
from qwen_realtime import QwenRealtime
from minimax_realtime import MinimaxRealtime
from minimax_tts import MinimaxTTS
from realtime_voice import RealtimeAssistant, RealtimeController, SPOKEN_STYLE
from doubao_realtime import DoubaoRealtime
from baidu_realtime import BaiduRealtime

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

logger = logging.getLogger("persona-voice-agent")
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
    consultation=ctx.room.name.startswith(('consult-','sim-ai-'))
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
        # silence) unless VOICE_TURN_PROFILE pins one; sim-ai-* keeps baseline.
        profile = turn_profile(
            prefer_phone=consultation and not ctx.room.name.startswith('sim-ai-')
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
            llm=openai.LLM.with_deepseek(
                api_key=required("DEEPSEEK_API_KEY"),
                model=os.getenv("LLM_MODEL", "deepseek-v4.1-flash-1017"),
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
                temperature=0.8,
            ),
            tts=synthesis,
            vad=vad,
            transcription_timeout=4.0,
            aec_warmup_duration=2.0,
            turn_handling=TurnHandlingOptions(
                turn_detection="vad",
                endpointing={
                    "mode": "dynamic",
                    "min_delay": profile['endpoint_min'],
                    "max_delay": profile['endpoint_max'],
                    "alpha": 0.9,
                },
                interruption={
                    "enabled": True,
                    "mode": "vad",
                    "min_duration": profile.get('interruption_min', 0.45),
                    "min_words": 0,
                    "false_interruption_timeout": 1.2,
                    "resume_false_interruption": True,
                    "discard_audio_if_uninterruptible": True,
                },
                preemptive_generation={"enabled": preflight_enabled() and route != 'pipeline-mimo-all', "preemptive_tts": False,
                                       "max_retries": 2, "max_speech_duration": 10.0},
            ),
        )
        if journal and route == 'pipeline-minimax':
            @session.on('conversation_item_added')
            def turn_metrics(event):
                # Per-turn latency (seconds) for the phone latency test; numbers
                # only — no transcript text in audit payloads.
                item = getattr(event, 'item', None)
                metrics = getattr(item, 'metrics', None)
                if getattr(item, 'role', None) != 'assistant' or not metrics:
                    return
                journal.emit('turn_latency', payload={
                    key: round(value, 3) for key in (
                        'e2e_latency', 'llm_node_ttft', 'llm_node_ttfs',
                        'tts_node_ttfb', 'end_of_turn_delay',
                        'transcription_delay', 'playback_latency',
                    ) if isinstance((value := metrics.get(key)), (int, float))
                })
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
        if isinstance(controller,RealtimeController):
            controller.update_phone_deadline(configuration.get('phone_remaining_seconds'))
        controller.attach()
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
        channel_mode = 'l2_web_voice' if ctx.room.name.startswith('sim-ai-') else 'l3_sip_phone'
        orchestrator = LiveKitGoalAdapter(v2_task, audit=journal.emit, channel=channel_mode)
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
    # P0-1 Wait-for-Hello：真机（非 sim-ai-*）接通后先听对方是否先说「喂」，避免撞车导致连环喂喂喂。
    hello_gate = None
    if v2_opening and route == 'pipeline-minimax' and not ctx.room.name.startswith('sim-ai-'):
        from wait_for_hello import HelloGate
        hello_gate = HelloGate()

        @session.on('user_state_changed')
        def _hello_state(event):
            hello_gate.on_user_state(event.new_state)
    await session.start(agent=assistant, room=ctx.room)
    if route == 'baidu-realtime':
        return  # Lite starts from real user audio; do not issue unsupported response.create.
    if v2_opening and route == 'pipeline-minimax':
        if hello_gate is not None and await hello_gate.callee_spoke_first(float(os.getenv('HELLO_WINDOW_SECONDS', '2.0'))):
            # 对方先喊了「喂」：不抢话，框架会在对方说完后由聊天主脑自然短回应。
            journal.emit('hello_gate', {'callee_first': True}) if journal else None
            return
        if hello_gate is not None and journal:
            journal.emit('hello_gate', {'callee_first': False})
        from services.inquiry.phone_agent.prompt_builder import _brief_supplier
        supplier_short = _brief_supplier(v2_task.supplier.name) if v2_task else "你们"
        session.generate_reply(
            instructions=(
                f"只用打电话口语说这一句短开场：「喂您好，是{supplier_short}那边吧？」"
                "说完立刻停下等对方接话；严禁说『请问这边是』、严禁报全称或一口气背需求。"
            ),
            allow_interruptions=True,
        )
    else:
        session.generate_reply(
            instructions="按开场三步用一两句口语说来意：先确认对方是不是目标公司，再自报深圳觅拓小陈，再聊租赁需求；控制在 4 秒内，说完就停；不要问『现在是否方便』这类客套话，不主动提 AI 身份，不要直接朗读问题清单。" if business_instructions else "请简短介绍你是AI小禾，可以自由聊天，会保存文字转录和对话摘要，询问是否方便开始。不要提出健康或睡眠调查。只说一两句话。" if consultation else "请用一句自然的中文主动打招呼，介绍你叫小禾，然后问用户今天想聊什么。"
        )


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    cli.run_app(server)
