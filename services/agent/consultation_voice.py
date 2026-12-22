"""LiveKit consultation with durable outbox, playback transcripts and explicit ending."""
import asyncio
import json
import logging
import os
import re
from pathlib import Path
import time
from typing import Any
import uuid

import aiohttp
from livekit import api
from livekit.agents import Agent, RunContext, function_tool
from turn_profile import turn_profile
from preflight import preflight_enabled

ROOT = Path(__file__).resolve().parents[2]
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logger = logging.getLogger(__name__)

# Spoken-transition style shared by pipeline TTS routes: fillers and pauses
# must live in the TEXT (MiniMax synthesizes pauses from punctuation).
# M9-G 去AI味: prosody orders (say the numbers clearly / rising intonation) are gone —
# docs/archive/pre-refactor/实时语音自然度调优记录.md found they cause 逐字强调; the rules below
# follow scripts/llm-eval P2 (banned bookish words + few-shot beats abstract rules).
# （阶段 6.4 自 realtime_voice.py 迁入，供 pipeline-minimax 使用。）
SPOKEN_STYLE = (
    '\n说话方式（实时语音，必须遵守）：'
    '\n- 长句变短句，问什么答什么：每句尽量 10 到 20 个字，一轮只说一两句（通常不超过 35 字），说完就停下听对方讲；对方问什么就先直接答什么，不绕弯、不铺垫、不一次甩一堆问题。'
    '\n- 像普通人打电话，绝不死板背稿：整句连贯自然地说，不播音腔，不机械复述对方的话；如果被对方打断，立刻停下原本想说的，顺着对方刚说的话先简短接一句（比如「哎对」「哦是这样」「嗯您说」），严禁从头重念开场白。'
    '\n- 说话自然大白话，绝不硬凑语气词：严禁每句前后硬塞「哎对」「哈」「呀」，尤其严禁在问号后面拼语气词（如「？哈」）；去掉「请问」「贵司」「服务」这类书面客套词，直接说顺口的大白话（如「那深圳这边现在有现货吗？」）；严禁输出任何英文括号标签（如 (emm)），仅在句中需要微停顿时偶尔用 <#0.25#>。'
    '\n- 对方说没听清、一直「喂」时，别客套也别说「好，我记一下」，直接换一句更短的大白话把重点再说一遍。'
    '\n- 不用书面腔和客服腔：不说「首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」，'
    '不说「请问您是否方便」这种公文问法，不排比，不说「不是…而是…」，不堆客套。'
    '\n- 数字型号按口语写：金额写「一千二」，型号直接写 4070、4090（不要写成「四千零七十」）；'
    '不说「4070 级」，说「4070 的」。'
    '\n- 示例（只学语气和节奏，内容不照抄）：'
    '\n  问价 ✅「哎对，那 4070 和 4090 的，月租大概多少钱呀？」 ❌「针对两档配置，烦请告知相应月租报价及其含税情况。」'
    '\n  被打断 ✅「哦对对，我深圳觅拓这边的，就想问下工作站租不租。」 ❌「好的，请问你们这边工作站出租吗？我们想租几台带 4070 和 4090 的。」'
    '\n  思考过渡 ✅「嗯，我想想啊，我们大概先租半年，两周内要到位。」 ❌「根据我方采购计划，预计租期为半年，需在两周内交付。」'
    '\n  导流微信 ✅「行，那您加我微信发我就行，就这个手机号。」 ❌「烦请您通过微信将配置单发送至本人，以便进行后续确认。」'
)
# Phase 1 公共底座：回合策略与阈值统一从 services/conversation 读取（FR-001/FR-006）。
from services.conversation.brain import LiveKitBrainRequest, LiveKitPipelineBrain  # noqa: E402
from services.conversation.context import TurnParams  # noqa: E402
from services.conversation.rules import (  # noqa: E402
    FALSE_INTERRUPTION_TIMEOUT_S,
    FAREWELL_FORCE_CLOSE_S,
    HELLO_HANGUP_FORCE_CLOSE_S,
    HISTORY_MAX_ITEMS,
    INTERRUPTION_MIN_WORDS,
    TEXT_FILLER_MAX_PER_CALL,
    TEXT_FILLER_MIN_USER_CHARS,
    TEXT_FILLER_TIMEOUT_S,
    TRANSCRIPT_MAX_CHARS,
    TURN_FILLER_MIN_CHARS,
    WATCHDOG_GIVEUP_CLOSE_S,
    WATCHDOG_POLL_S,
    WRAPUP_MARGIN_S,
)
from services.conversation.turn import plan_turn  # noqa: E402
from services.conversation import archive as call_archive  # noqa: E402


def completed_farewell(speech, farewell):
    """Reuse only a complete, matching message from this tool's speech handle."""
    normalize = lambda value: ''.join(c.lower() for c in value if c.isalnum())
    target = normalize(farewell)
    if speech.interrupted:
        return None
    for item in reversed(speech.chat_items):
        if getattr(item, 'role', None) != 'assistant':
            continue
        if getattr(item, 'interrupted', False):
            return None
        text = item.text_content or ''
        spoken = normalize(text)
        # Covers a trailing "再见" added by the tool without matching old turns
        # or treating a short acknowledgement as a complete farewell.
        if len(spoken) >= 6 and target.startswith(spoken) and len(spoken) >= .7 * len(target):
            return text
        return None
    return None


class VoiceJournal:
    def __init__(self, room):
        self.room = room
        self.directory = ROOT / 'data/voice-outbox'
        self.directory.mkdir(parents=True, exist_ok=True)
        self.queue = asyncio.Queue()
        self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=70))
        self.worker = None
        # FR-008：通话编号（= consult_sessions.id，拨号时由 CONSULTATION_ID 传入）
        # 与当前轮次编号；事件顶层带上它们，一个编号就能查全六类记录。
        self.consultation_id = None
        self.turn_id = None

    def note_turn(self, turn_id):
        """记录当前轮次编号，后续事件在顶层带上它（只认非负整数）。"""
        if isinstance(turn_id, int) and not isinstance(turn_id, bool):
            self.turn_id = turn_id

    async def request(self, action, **kwargs):
        async with self.http.post('http://127.0.0.1:5050/api/consult-agent',
                json={'room': self.room, 'action': action, **kwargs},
                headers={'Authorization': 'Bearer ' + os.environ['CONSULTATION_AGENT_SECRET']}) as r:
            if r.status != 200:
                raise RuntimeError(f'consultation_backend_status_{r.status}')
            return await r.json()

    async def start(self, consultation_id=None):
        self.consultation_id = consultation_id
        result = await self.request('open', consultation_id=consultation_id)
        pending=[]
        for path in self.directory.glob('*.json'):
            try:pending.append((path.stat().st_mtime,path))
            except FileNotFoundError:pass
        for _,path in sorted(pending):self.queue.put_nowait(path)
        self.worker = asyncio.create_task(self._work())
        return result

    def emit(self, action, payload=None):
        payload = payload or {}
        event_id = str(uuid.uuid4())
        # FR-009：单条逐字稿超长时正文落文件，事件里只留引用（表里不存大块内容）。
        if action == 'message' and len(payload.get('text') or '') > call_archive.TEXT_LIMIT:
            payload = {**payload, 'text_ref': call_archive.spill_text(event_id, payload['text'])}
            payload['text'] = payload['text'][:call_archive.TEXT_LIMIT]
        # FR-009：整条 payload 超限时落文件，事件不再被整条拒收。
        if call_archive.oversized(payload):
            payload = call_archive.spill_payload(event_id, payload)
        record={'room':self.room,'action':action,'payload':payload,'event_id':event_id}
        if self.turn_id is not None:
            record['turn_id'] = self.turn_id
        # R7：4 类话轮因果日志同步透传 journald（ops 可 journalctl -u persona-voice-agent
        # | grep voice_turn_trace 直读，不必查 PG；事件本体仍走持久 outbox → consult_events）。
        if action in ('turn_policy_decision', 'turn_interrupted', 'turn_played_summary', 'turn_latency'):
            logger.info('voice_turn_trace %s %s', action,
                        json.dumps(payload or {}, ensure_ascii=False)[:600])
        path=self.directory/(record['event_id']+'.json')
        temporary=path.with_suffix('.pending')
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as out:
            json.dump(record,out,ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(path)
        self.queue.put_nowait(path)

    async def _work(self):
        while True:
            path=await self.queue.get()
            try:
                if not path.exists():continue
                record=json.loads(path.read_text(encoding='utf-8'))
                while True:
                    try:
                        async with self.http.post('http://127.0.0.1:5050/api/consult-agent',json=record,
                            headers={'Authorization':'Bearer '+os.environ['CONSULTATION_AGENT_SECRET']}) as r:
                            if r.status==404:
                                path.unlink(missing_ok=True)
                                break  # A deleted consultation must not be restored by replay.
                            if r.status!=200:raise RuntimeError('backend_unavailable')
                        path.unlink(missing_ok=True)
                        break
                    except asyncio.CancelledError:raise
                    except Exception:
                        logger.warning('voice_audit_retry_pending')
                        await asyncio.sleep(3)
            except FileNotFoundError:pass  # Another worker acknowledged the same durable event.
            finally:self.queue.task_done()

    async def flush(self):
        await asyncio.wait_for(self.queue.join(),timeout=75)

    async def close(self):
        try:await self.flush()
        except asyncio.TimeoutError:logger.error('voice_outbox_retained_for_recovery')
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker,return_exceptions=True)
        await self.http.close()


def chat_brain_facts_message(orchestrator) -> str | None:
    """decoupled 模式：从编排器账本生成「纯事实」system 消息（无可测副作用）。

    orchestrator.core 是 PhoneSessionCore；缺账本/任务时返回 None（不注入）。
    REQ-17 收口：拼装只此一份，直接委托 context.render_facts_message
    （与演练/评测共用同一拼装），本函数只负责从编排器取数。
    """
    core = getattr(orchestrator, "core", None)
    ledger = getattr(core, "ledger", None)
    call_task = getattr(core, "call_task", None)
    if ledger is None or call_task is None:
        return None
    from services.conversation.context import render_facts_message

    return render_facts_message(
        ledger, call_task, caution_note=getattr(core, "last_caution_note", None)
    )


# R2/R5：垫音（含 0ms 音频微垫音）触发后，对 LLM 首段输出做句首叹词去重，避免拼出「嗯…哎好嘞」。
_LEADING_FILLER_RE = re.compile(
    r"^(?:(?:哎好嘞|哦好嘞|好嘞|哎好|哦好|嗯嗯|行呀|行啊|好的)|[哎哦嗯那呃欸嘿呀啊噢行好]{1,2})[\s，,、]*"
)


def strip_leading_filler(piece: str) -> str:
    """去掉 LLM 首段输出的重复起手叹词（「嗯嗯，哎好」→「哎好」）；全叹词时返回空串继续等下一段。"""
    if not piece:
        return piece
    cleaned = _LEADING_FILLER_RE.sub("", piece, count=1)
    if cleaned == piece:
        return piece
    return cleaned.lstrip()


# R8 大减法：R7 的回声字符串猜测器（is_likely_echo + 白名单 + 正则组）已整体删除——
# 话轮语义 100% 交给 LiveKit 原生 min_words=2 / resume_false_interruption 与高智商主脑。


# ── R7 改动 5：4 条因果日志助手（统一 turn_id，journal.emit 直落 consult_events）──
def emit_turn_policy_decision(
    journal, *, turn_id, action, reason, user_text,
    hello_streak: int = 0, interruption_streak: int = 0,
) -> None:
    """回声过滤/跳过/canned/指令/LLM 每轮决策一条（对齐 v2_extract_latency.turn_id）。"""
    if journal is None:
        return
    journal.emit('turn_policy_decision', {
        'turn_id': turn_id, 'action': action, 'reason': reason,
        'user_text': (user_text or '')[:120],
        'hello_streak': hello_streak, 'interruption_streak': interruption_streak,
        'at': time.time(),
    })


def emit_turn_interrupted(
    journal, *, turn_id, played_text, discarded_ms, trigger_asr_text,
    trigger_turn_id=None, overlap_with_ai_ms=None,
) -> None:
    """谁掐断了谁：被打断回复的 turn_id + 触发 ASR 原文 + 丢弃音频毫秒 + 重叠毫秒。"""
    if journal is None:
        return
    journal.emit('turn_interrupted', {
        'turn_id': turn_id,
        'played_text': (played_text or '')[:400],
        'discarded_ms': discarded_ms,
        'trigger_asr_text': (trigger_asr_text or '')[:120],
        'trigger_turn_id': trigger_turn_id,
        'overlap_with_ai_ms': overlap_with_ai_ms,
        'at': time.time(),
    })


def emit_turn_played_summary(
    journal, *, turn_id, filler_text, body_text, interrupted,
    actual_played_text, message_id=None,
) -> None:
    """本轮实际播出摘要（垫音+正文+是否被掐），供自动统计碎片率。"""
    if journal is None:
        return
    journal.emit('turn_played_summary', {
        'turn_id': turn_id,
        'filler_text': filler_text or '',
        'body_text': (body_text or '')[:400],
        'interrupted': bool(interrupted),
        'actual_played_text': (actual_played_text or '')[:400],
        'fragmented': bool(interrupted),
        'message_id': message_id,
        'at': time.time(),
    })


_TURN_LATENCY_KEYS = (
    'e2e_latency', 'llm_node_ttft', 'llm_node_ttfs',
    'tts_node_ttfb', 'end_of_turn_delay',
    'transcription_delay', 'playback_latency',
)


def build_turn_latency_payload(metrics, user_stage=None, *, turn_id=None,
                               interrupted=False, message_id=None) -> dict:
    """R7 改动 5：turn_latency 载荷统一构建（数字白名单 + turn_id/interrupted/message_id）。

    interrupted 区分正常轮与被掐轮，避免时延 P50/P95 被碎片轮污染；
    turn_id 与 v2_extract_latency / consult_messages 对齐。
    """
    metrics = metrics or {}
    payload = {
        key: round(value, 3)
        for key in _TURN_LATENCY_KEYS
        if isinstance((value := metrics.get(key)), (int, float))
    }
    payload.update(user_stage or {})
    if isinstance(turn_id, int):
        payload['turn_id'] = turn_id
    payload['interrupted'] = bool(interrupted)
    payload['message_id'] = message_id
    return payload


# brain-led（2.4 修复）：代码让主脑开口的几种情形——没有对方的新发言，是代码用
# session.generate_reply(instructions=...) 请主脑说一句。每项是（原因，指令开头，指令后半）。
PROACTIVE_REPLY_INSTRUCTIONS = (
    ('watchdog_resume', '刚才好像断了一下', '，接着把没说完的说完。'),
    ('watchdog_check', '对方很久没出声', '，问一句「还在吗」。'),
    ('watchdog_giveup', '对方可能已经不在了', '：道谢告别并结束通话。'),
    ('time_limit', '电话即将到达时长上限', '。现在收尾。'),
    ('operator_end', '业务方请求结束', '。现在收尾。'),
)


def proactive_instruction(reason: str) -> str:
    """代码请主脑开口时说的那句话。发出去的指令只从这里出，和下面的认领用同一份。"""
    for known, head, tail in PROACTIVE_REPLY_INSTRUCTIONS:
        if known == reason:
            return head + tail
    raise ValueError(f'unknown_proactive_reason_{reason}')


def proactive_reply_reason(chat_ctx) -> str | None:
    """这一轮是代码请主脑开口的吗？是就返回是哪一种（PROACTIVE_REPLY_INSTRUCTIONS 的原因），不是返回 None。

    LiveKit 的 generate_reply(instructions=...) 不加对方发言，只把指令作为一条 system
    消息接在历史末尾（1.8.10 的 AgentActivity._pipeline_reply_task_impl），所以只看
    最后一条对方发言之后的 system 消息有没有以某条指令的开头起头。
    """
    items = list(getattr(chat_ctx, 'items', None) or [])
    last_user = max(
        (index for index, item in enumerate(items) if getattr(item, 'role', None) == 'user'),
        default=-1,
    )
    for item in items[last_user + 1:]:
        if getattr(item, 'role', None) != 'system':
            continue
        text = (getattr(item, 'text_content', '') or '').strip()
        for reason, head, _tail in PROACTIVE_REPLY_INSTRUCTIONS:
            if text.startswith(head):
                return reason
    return None


# 自由对话线（小禾）已删：真机 V2 的实际指令由 llm_node 走 build_chat_brain_prompt
# 组装；此兜底只防 instructions=None 时 Agent 构造失败，不承载任何业务话术。
CONSULTATION_FALLBACK_INSTRUCTIONS = "你是中文电话语音助理，用简短口语回答。"


class ConsultationAssistant(Agent):
    def __init__(self, controller, instructions=None, knowledge=None):
        if instructions:
            instructions += '\n对方明确要求结束或拒绝时必须调用finish_consultation，结束语只放farewell参数，不同时输出普通告别。不得声称已成交、已下单。'
        tools=[]
        if knowledge:
            from procurement_knowledge import INSTRUCTIONS as KNOWLEDGE_INSTRUCTIONS
            instructions = (instructions or CONSULTATION_FALLBACK_INSTRUCTIONS) + KNOWLEDGE_INSTRUCTIONS
            tools.append(knowledge.tool())
        super().__init__(instructions=instructions or CONSULTATION_FALLBACK_INSTRUCTIONS, tools=tools)
        self.controller=controller
        self.orchestrator=None  # pipeline 路线的 ReAct 编排器：每轮生成前注入最新进度
        # Phase 1：主脑调用统一走 ChatBrain 接口（FR-002）；策略逻辑来自 rules（FR-006）。
        from services.conversation.rules import HalloEchoGate, TurnPolicyEngine
        from services.conversation.de_robotize import PhraseFrequencyTracker
        from services.conversation.ivr import IvrNavigator
        self.chat_brain = LiveKitPipelineBrain(self)
        self.hallo_gate = HalloEchoGate()
        self.turn_policy = TurnPolicyEngine()
        self.freq_tracker = PhraseFrequencyTracker()
        self.ivr = IvrNavigator()
        self._last_ivr_text = ""
        self.filler_count = 0
        self.filler_pool = None
        self._turn_filler_eligible = False
        self._turn_filler_user_text = ""
        self._audio_filler_fired = False
        # R7：回声自检窗口（AI 刚播出文本 + monotonic 时间戳）与本轮播报摘要缓存。
        self._recent_ai_utterances: list[tuple[float, str]] = []
        self._last_filler_text = ""
        self._last_generated_text = ""
        # FR-011：三种回复处理的真机侧状态（去机器腔 / 复读重生成 / 打断标记）。
        self._robotic_hits: list[str] = []
        self._repeat_guard: str | None = None
        # 全链路白盒：本通第几次真正调用主脑（快照的 turn_seq；不依赖 core.turn_id，见 _emit_context_snapshot）。
        self._turn_seq = 0

    def note_ai_played(self, text: str) -> None:
        """R7：由 agent.py 的 conversation_item_added 钩子回填「AI 刚播出的文本」。"""
        clean = (text or "").strip()
        if clean:
            self._recent_ai_utterances.append((time.monotonic(), clean))
            if len(self._recent_ai_utterances) > 8:
                self._recent_ai_utterances = self._recent_ai_utterances[-8:]

    def _turn_id(self):
        """R7：统一 turn_id 来源（= orchestrator.core.turn_id，与 v2_extract_latency 对齐）。"""
        core = getattr(getattr(self, 'orchestrator', None), 'core', None)
        value = getattr(core, 'turn_id', None)
        return value if isinstance(value, int) else None

    # ── 全链路白盒：进 LLM 前后各记一条快照（只记录，不改任何对话行为）──────────
    @staticmethod
    def _chat_items_for_snapshot(chat_ctx) -> list[tuple[str, str, bool, Any]]:
        return [
            (
                getattr(item, 'role', None) or '',
                getattr(item, 'text_content', '') or '',
                bool(getattr(item, 'interrupted', False)),
                getattr(item, 'id', None),
            )
            for item in getattr(chat_ctx, 'items', None) or []
        ]

    def _emit_context_snapshot(
        self, chat_ctx, *, journal, entry: str, latest_text: str, latest_user,
        policy_action, policy_reason, trace, repeat_guard_fired: bool,
    ) -> dict:
        """进 LLM 前记「这一轮主脑收到了什么、代码为什么这么拼」。

        turn_seq 在这里分配（每次真正调主脑 +1），不用 core.turn_id：后者在
        on_user_transcript 里递增，而 LiveKit 先把对方的话交给 llm_node、之后才触发
        conversation_item_added（agent_activity.py 3563 vs 3746），回合函数里读到的
        core.turn_id 恒晚一轮——这正是旧日志里 turn_policy_decision 与 v2_extract_latency
        对不上 1 的原因。两条快照靠 turn_seq 配对，账本事件靠 output 里的 turn_id 对齐。
        """
        from services.conversation.context import (
            TURN_CONTEXT_SNAPSHOT,
            summarize_chat_context,
            turn_context_snapshot_payload,
        )
        from services.ledger.goal_manager.snapshot import ledger_goal_brief

        self._turn_seq += 1
        core = getattr(getattr(self, 'orchestrator', None), 'core', None)
        ledger = getattr(core, 'ledger', None)
        trace = trace or {}
        payload = turn_context_snapshot_payload(
            turn_seq=self._turn_seq,
            turn_id=self._turn_id(),
            entry=entry,
            user_text=latest_text,
            user_message_id=getattr(latest_user, 'id', None),
            policy_action=policy_action,
            policy_reason=policy_reason,
            turn_mode=trace.get('turn_mode'),
            turn_mode_reason=trace.get('turn_mode_reason'),
            state=trace.get('state'),
            repeat_guard_fired=repeat_guard_fired,
            chat_summary=summarize_chat_context(
                self._chat_items_for_snapshot(chat_ctx),
                include_static_head=self._turn_seq == 1,
            ),
            goal_brief=ledger_goal_brief(ledger) if ledger is not None else {},
            ledger_turn_id=getattr(core, 'turn_id', None),
        )
        if journal is not None:
            journal.emit(TURN_CONTEXT_SNAPSHOT, payload)
        return payload

    def _emit_output_snapshot(
        self, *, journal, snap: dict | None, raw_joined: str, tts_text: str, read_note,
        repeat_guard_next, cancelled: bool, started: float,
    ) -> None:
        """出 LLM 后记「原话 → 送 TTS 的文本 → 后处理命中」，与 context 快照同一 turn_seq。"""
        from services.conversation.context import TURN_OUTPUT_SNAPSHOT, turn_output_snapshot_payload

        if snap is None:
            return
        payload = turn_output_snapshot_payload(
            turn_seq=snap['turn_seq'],
            turn_id=self._turn_id(),
            user_message_id=snap.get('user_message_id'),
            raw_llm_text=raw_joined,
            tts_text=tts_text,
            robotic_hits=self._robotic_hits,
            read_note=read_note,
            repeat_guard_next=repeat_guard_next,
            cancelled=cancelled,
            elapsed_ms=round((time.monotonic() - started) * 1000),
        )
        if journal is not None:
            journal.emit(TURN_OUTPUT_SNAPSHOT, payload)

    async def _handle_ivr_before_llm(self, chat_ctx, latest_text: str, journal) -> tuple[bool, bool]:
        """IVR 按键菜单统一拦截段（legacy 与 unified 共用）。

        返回 (handled_immediately, is_ivr_llm_turn)：
        - handled_immediately=True：已完成规则直拨或熔断挂断，本轮不再调 LLM；
        - is_ivr_llm_turn=True：已注入 IVR 静默选键系统提示，交由 LLM 调 send_dtmf。
        """
        from services.conversation.ivr import is_ivr_prompt

        core = getattr(getattr(self, 'orchestrator', None), 'core', None)
        sup = getattr(getattr(core, 'call_task', None), 'supplier', None)
        ext = getattr(sup, 'extension', None) if sup is not None else None
        if ext and not self.ivr.known_extension:
            self.ivr.known_extension = ext

        if latest_text and is_ivr_prompt(latest_text):
            self._last_ivr_text = latest_text
            ok, err = self.ivr.note_menu_heard(latest_text)
            if not ok:
                if journal is not None:
                    journal.emit('ivr_abort', {'reason': err, 'press_count': self.ivr.press_count})
                if self.controller is not None:
                    asyncio.create_task(self.controller.force_close_after_farewell(0.5, f'ivr_no_human:{err}'))
                return True, False

            rule = self.ivr.rule_digits(latest_text)
            if rule is not None:
                raw_digits, reason = rule
                v_ok, val = self.ivr.validate_and_record(raw_digits, latest_text, reason=reason)
                if v_ok:
                    room = getattr(getattr(self.controller, 'ctx', None), 'room', None)
                    if room is not None:
                        from services.agent.dtmf import send_dtmf_digits
                        res = await send_dtmf_digits(room, val)
                        if journal is not None:
                            journal.emit('dtmf_sent', {
                                'digits': val, 'reason': reason,
                                'mode': res.get('mode'), 'press_count': self.ivr.press_count,
                            })
                    return True, False

            msg = self.ivr.ivr_system_message(latest_text)
            existing = next(
                (item for item in reversed(chat_ctx.items)
                 if getattr(item, 'role', None) == 'system'
                 and (getattr(item, 'text_content', '') or '').startswith('【通话情况】')),
                None,
            )
            if existing is None:
                chat_ctx.add_message(role='system', content=msg)
            else:
                existing.content = [msg]
            return False, True

        if latest_text and self.ivr.on_human_turn(latest_text):
            if journal is not None:
                journal.emit('ivr_exited_to_human', {
                    'press_count': self.ivr.press_count, 'text': latest_text[:60],
                })
        return False, False

    async def llm_node(self, chat_ctx, tools, model_settings):
        """buyer-talk 5.6（M1）：按总开关分派——unified 走三段组装的新入口，
        legacy 走今天的整段（改名保留，内容不改；第 7 步删）。"""
        core = getattr(getattr(self, 'orchestrator', None), 'core', None)
        settings = getattr(getattr(core, 'call_state', None), 'settings', None)
        engine = getattr(settings, 'engine', None) or os.getenv('VOICE_TURN_ENGINE', 'unified').strip().lower()
        if engine == 'legacy':
            async for piece in self.llm_node_legacy(chat_ctx, tools, model_settings):
                yield piece
            return
        async for piece in self.llm_node_unified(chat_ctx, tools, model_settings):
            yield piece

    async def llm_node_legacy(self, chat_ctx, tools, model_settings):
        if getattr(self.controller, 'finishing', False) or getattr(self.controller, 'closed', False):
            return
        decoupled = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")
        # 两脑分离时禁注编排器 progress：那是带「建议焦点」的旧快照，会掰回问卷腔。
        if self.orchestrator and not decoupled:
            progress=self.orchestrator.pop_progress()
            if progress:
                chat_ctx.add_message(role='system',content=progress)
        # 两脑分离：把「纯事实」只读快照注入主脑（含线索状态、我方对接人、完整底牌）。
        # brain-led（1.3）：开关打开时这条旧事实快照不再注入，改由下方准备段的
        # 「通话情况」（spec D4）接替——旧路径按 A13 保留。
        from services.conversation.rules import brain_led_enabled as _brain_led_on
        if decoupled and self.orchestrator is not None and not _brain_led_on():
            facts_message = chat_brain_facts_message(self.orchestrator)
            if facts_message:
                # R4 改动 1：全通只维护一条「事实快照」system 消息（有变化时末尾原位换新），
                # 不再每轮追加新条目，避免历史前缀反复变化打穿 LLM 的 Prefix KV Cache。
                existing = next(
                    (item for item in reversed(chat_ctx.items)
                     if getattr(item, 'role', None) == 'system'
                     and (getattr(item, 'text_content', '') or '').startswith('当前已确认事实')),
                    None,
                )
                if existing is None:
                    chat_ctx.add_message(role='system', content=facts_message)
                elif existing.text_content != facts_message:
                    chat_ctx.items.remove(existing)
                    chat_ctx.add_message(role='system', content=facts_message)
                # R4 改动 1：滑动窗口裁剪（保留最近约 8 轮 = HISTORY_MAX_ITEMS 条）；
                # truncate 自动保留首条 system 指令。
                chat_ctx.truncate(max_items=int(os.getenv("VOICE_HISTORY_MAX_ITEMS", str(HISTORY_MAX_ITEMS))))
        # 两脑分离：把「纯事实」只读快照注入主脑（含线索状态、我方对接人、完整底牌）。
        # brain-led（1.3）：开关打开时这条旧事实快照不再注入，改由下方准备段的
        # 「通话情况」（spec D4）接替——旧路径按 A13 保留。

        # 统计紧邻本轮之前连续被打断的 assistant 消息数，并记录最后实际播出的半句
        interruption_streak = 0
        last_interrupted_played = ""
        for item in reversed(chat_ctx.items):
            if getattr(item, 'role', None) != 'assistant':
                continue
            if getattr(item, 'interrupted', False):
                interruption_streak += 1
                if not last_interrupted_played:
                    last_interrupted_played = (getattr(item, 'text_content', '') or '').strip()
            else:
                break
        self.turn_policy.interruption_streak = interruption_streak

        latest_user = next((item for item in reversed(chat_ctx.items)
                            if getattr(item, 'role', None) == 'user'), None)
        latest_text = (getattr(latest_user, 'text_content', '') or '').strip() if latest_user else ''
        self._turn_filler_eligible = False
        self._turn_filler_user_text = latest_text
        self._audio_filler_fired = False
        self._last_filler_text = ""
        journal = getattr(self.controller, 'journal', None) if self.controller else None
        if journal is not None:
            note_turn = getattr(journal, 'note_turn', None)
            if callable(note_turn):
                note_turn(self._turn_id())
        # 全链路白盒：本轮回合策略与准备段的决策，进 LLM 前写进快照（只记录）。
        policy_action = policy_reason = None
        _trace: dict = {}
        _repeat_guard_fired = bool(self._repeat_guard)
        # FR-011 处理一：上一轮被判为逐字复读 → 本轮先注入「严禁重复」反例（流式无法回滚，
        # 因此改为下一轮强制换措辞，事件里记录触发，便于复盘）。
        if self._repeat_guard:
            chat_ctx.add_message(role='system', content=self._repeat_guard)
            if journal is not None:
                journal.emit('postprocess_repeat_guard', {'turn_id': self._turn_id()})
            self._repeat_guard = None
        # FR-011 处理三：本轮之前 AI 被打断 → 历史半句带标记＋事件可见（真机与评测同口径）。
        if interruption_streak >= 1 and last_interrupted_played and journal is not None:
            journal.emit('postprocess_interrupt_mark', {
                'turn_id': self._turn_id(),
                'streak': interruption_streak,
                'played_chars': len(last_interrupted_played),
            })
        self._robotic_hits = []
        # R8 大减法：删除 is_likely_echo 回声字符串猜测与防复读正则注入——
        # 话轮语义 100% 交给高智商主脑（qwen-plus）。
        # R5 审查修复：eligibility 不再提前置位——等 LLM 真正产出首个非空文本 piece
        # 才 arm（下方流循环内）。工具调用轮（finish_consultation/end_call）与空文本
        # 轮永远不会 arm，杜绝「告别时刻播出幽灵微垫音」。
        turn_filler_pending = (
            decoupled
            and self.filler_pool is not None
            and getattr(self.filler_pool, 'enabled', False)
            and len(latest_text) >= TURN_FILLER_MIN_CHARS
        )
        # brain-led（2.4 修复）：看门狗、到时限收尾这些「代码请主脑开口」的几轮没有对方的新发言。
        # 不能拿对方上一句再走一遍回合策略——上一句是「喂」会被当成又连着喂，是「嗯」会被当成
        # 想事情而整轮不说。直接交给主脑，事件里记明是哪一种原因。
        proactive = proactive_reply_reason(chat_ctx) if decoupled and _brain_led_on() else None
        ivr_llm_turn = False
        if not proactive and latest_text:
            ivr_done, ivr_llm_turn = await self._handle_ivr_before_llm(chat_ctx, latest_text, journal)
            if ivr_done:
                return
        if proactive:
            policy_action, policy_reason = 'llm', 'proactive_' + proactive
            emit_turn_policy_decision(
                journal, turn_id=self._turn_id(), action='llm',
                reason='proactive_' + proactive, user_text='',
                hello_streak=self.turn_policy.hello_streak,
                interruption_streak=interruption_streak,
            )
        elif ivr_llm_turn:
            _trace.update(turn_mode='ivr', turn_mode_reason='ivr_prompt')
        elif latest_text and decoupled:
            # Phase 1：决策映射统一走 services.conversation.turn.plan_turn（FR-001），
            # 与评测场/文字演练共用同一份 skip/canned/directive/llm 归一。
            plan = plan_turn(self.turn_policy, latest_text)
            decision = plan.decision
            # R7 改动 5（保留）：本轮回合策略决策日志（skip/canned/directive/llm 全覆盖）。
            policy_action, policy_reason = plan.action, plan.reason
            emit_turn_policy_decision(
                journal, turn_id=self._turn_id(), action=policy_action,
                reason=policy_reason, user_text=latest_text,
                hello_streak=decision.hello_streak,
                interruption_streak=decision.interruption_streak,
            )
            if decision.skip_turn:
                if self.controller is not None:
                    self.controller.journal.emit('turn_skipped', {
                        'reason': 'pure_backchannel_ack',
                        'text': latest_text,
                    })
                return
            if decision.boost_volume and self.controller is not None:
                # R8：第 2 次喂不再 canned，仅稍微提音量后照常走 LLM。
                tts_obj = getattr(getattr(self.controller, 'session', None), 'tts', None)
                if tts_obj is not None and hasattr(tts_obj, 'volume'):
                    tts_obj.volume = min(2.0, round(float(tts_obj.volume) * 1.25, 2))
            if decision.canned_reply is not None:
                self._last_generated_text = decision.canned_reply
                self.note_ai_played(decision.canned_reply)
                yield decision.canned_reply
                if decision.should_hangup and self.controller is not None:
                    asyncio.create_task(
                        self.controller.force_close_after_farewell(HELLO_HANGUP_FORCE_CLOSE_S, 'hello_streak_wechat_hangup')
                    )
                return
            if decision.interruption_directive:
                # REQ-17 收口：让话指令消息的拼装只此一份（context.interruption_message）；
                # 真机传实际播出的半句，演练/评测传空时退化为指令本身。
                from services.conversation.context import interruption_message

                chat_ctx.add_message(
                    role='system',
                    content=interruption_message(decision.interruption_directive, last_interrupted_played),
                )
        elif latest_text:
            echo = self.hallo_gate.on_turn(latest_text)
            if echo:
                yield echo
                return

        # brain-led（1.3/1.7/1.9）：开关打开时用共用准备段拼「通话情况 + 本轮准则」，
        # 与统一回合函数逐字同源；两种消息各自只维护一条、有变化原位换新（R4 语义）。
        # 注入点在 plan_turn 之后：状态类准则要看 opening/interrupted 的当轮判定。
        if decoupled and self.orchestrator is not None and _brain_led_on() and not ivr_llm_turn:
            from services.conversation.turn import prepare_brain_led_messages

            _core = getattr(self.orchestrator, 'core', None)
            _deadline = getattr(self.controller, 'phone_deadline', None) if self.controller else None
            _remaining = max(0.0, _deadline - time.monotonic()) if _deadline is not None else None
            _limit = getattr(
                getattr(getattr(_core, 'call_task', None), 'guardrails', None),
                'max_duration_seconds', None,
            )
            _silent_due = bool(getattr(self.controller, 'silent_due', False))
            _thinking_due = bool(getattr(self.controller, 'thinking_due', False))
            situation_message, guideline_message = prepare_brain_led_messages(
                _core, policy=self.turn_policy,
                time_low=bool(getattr(self.controller, 'time_low_due', False)),
                silent_due=_silent_due, thinking_due=_thinking_due,
                remaining_seconds=_remaining, limit_seconds=_limit,
                user_text=latest_text, trace=_trace,
            )
            if self.controller is not None and (_silent_due or _thinking_due):
                # due 标志只服务这一轮，消费即清。
                self.controller.silent_due = False
                self.controller.thinking_due = False
            for _prefix, _content in (('【通话情况】', situation_message), ('【本轮准则】', guideline_message)):
                _existing = next(
                    (item for item in reversed(chat_ctx.items)
                     if getattr(item, 'role', None) == 'system'
                     and (getattr(item, 'text_content', '') or '').startswith(_prefix)),
                    None,
                )
                if _content:
                    if _existing is None:
                        chat_ctx.add_message(role='system', content=_content)
                    elif _existing.text_content != _content:
                        chat_ctx.items.remove(_existing)
                        chat_ctx.add_message(role='system', content=_content)
                elif _existing is not None:
                    chat_ctx.items.remove(_existing)
            chat_ctx.truncate(max_items=int(os.getenv("VOICE_HISTORY_MAX_ITEMS", str(HISTORY_MAX_ITEMS))))

        import random
        generated=[]
        started=time.monotonic()
        cancelled=False
        tts_parts: list[str] = []
        # Phase 1：主脑调用统一经 ChatBrain 接口（FR-002）——LiveKit pipeline 实现内
        # 部仍是 Agent.default.llm_node，流式输出/工具调用/打断处理不动。
        # 全链路白盒：chat_ctx 此刻的样子就是主脑收到的样子，先记一条快照再调。
        _snap = self._emit_context_snapshot(
            chat_ctx, journal=journal, entry='legacy', latest_text=latest_text,
            latest_user=latest_user, policy_action=policy_action, policy_reason=policy_reason,
            trace=_trace, repeat_guard_fired=_repeat_guard_fired,
        )
        stream = self.chat_brain.stream(LiveKitBrainRequest(chat_ctx, tools, model_settings)).__aiter__()
        # R8 大减法：取消 prefix_buf 攒 5 字阻塞缓冲（token 直通 TTS，压首包延迟），
        # 仅保留句首叹词去重防与 0ms 微垫音叠词。
        # R5：0ms 音频级微垫音由 tts_node 竞态播报（eligibility 见上方 turn_filler_pending），
        # 文字垫音与音频垫音互斥，避免「嗯…哎好嘞」双垫词。
        filler_budget_ok = (
            decoupled
            and self.filler_count < TEXT_FILLER_MAX_PER_CALL
            and len(latest_text) >= TEXT_FILLER_MIN_USER_CHARS
            and os.getenv("VOICE_TIMEOUT_FILLER", "1").strip().lower() not in ("0", "false", "no")
        )
        # R2 复盘改动 3：垫音阈值从 0.50s 提到 TEXT_FILLER_TIMEOUT_S（默认 1.0s，可用
        # VOICE_TIMEOUT_FILLER_S 配置），避免撞上 LLM 正常 0.50~0.65s 首字时间，
        # 硬拼出「哦对，哎您好」双垫词。
        filler_timeout_s = float(os.getenv("VOICE_TIMEOUT_FILLER_S", str(TEXT_FILLER_TIMEOUT_S)))
        strip_next_filler = False
        first_pull = True
        # FR-011 处理二：流式输出按「安全刷新点」暂扣尾部，再做 0ms 机器腔替换；
        # R7：流式剥离句首 `<r>...</r>` 隐藏判读段，只把口语正文送入 TTS。
        from services.conversation.de_robotize import (
            TurnReadStreamFilter,
            de_robotize_text,
            holdback_length,
            strip_turn_read_tag,
        )
        read_filter = TurnReadStreamFilter()
        pending_text = ""
        try:
            while True:
                if first_pull and filler_budget_ok:
                    first_pull = False
                    next_task = asyncio.ensure_future(stream.__anext__())
                    try:
                        chunk = await asyncio.wait_for(asyncio.shield(next_task), timeout=filler_timeout_s)
                    except asyncio.TimeoutError:
                        # 超 VOICE_TIMEOUT_FILLER_S（默认 1.0s）仍未出首字：先垫一句简短口语盖住空白（整通限 2 次）
                        self.filler_count += 1
                        # R4 改动 1：垫词精简为单字（避免垫音本身又拖长首包）
                        filler = random.choice(("嗯，", "哎，"))
                        yield filler
                        tts_parts.append(filler)
                        strip_next_filler = True
                        try:
                            chunk = await next_task
                        except StopAsyncIteration:
                            break
                    except StopAsyncIteration:
                        break
                else:
                    first_pull = False
                    try:
                        chunk = await stream.__anext__()
                    except StopAsyncIteration:
                        break

                piece = ""
                if isinstance(chunk, str):
                    piece = chunk
                elif getattr(chunk, 'delta', None) and chunk.delta.content:
                    piece = chunk.delta.content

                if not piece:
                    yield chunk
                    continue

                generated.append(piece)
                piece = read_filter.feed(piece)
                if not piece:
                    continue
                if turn_filler_pending and piece.strip():
                    self._turn_filler_eligible = True
                    self._turn_filler_user_text = latest_text
                    turn_filler_pending = False
                # 垫音（文字或 0ms 音频微垫音）已播过 → 对 LLM 首段输出做句首叹词去重，避免拼出「嗯…哎好嘞」。
                if (strip_next_filler or self._audio_filler_fired) and piece:
                    piece = strip_leading_filler(piece)
                    if not piece:
                        continue  # 整段都是叹词，继续等下一段再判断
                    strip_next_filler = False
                    self._audio_filler_fired = False
                    if not decoupled:
                        yield piece
                        continue
                elif not decoupled:
                    # 旧单脑分支（Phase 6 删除）保持原样：逐片直通，不做流式替换。
                    yield chunk
                    continue
                # FR-011 处理二：尾部若是半条机器人腔规则就暂扣到下一片，其余立即放出。
                pending_text += piece
                hold = holdback_length(pending_text)
                if len(pending_text) > hold:
                    flush_text = pending_text[: len(pending_text) - hold]
                    pending_text = pending_text[len(pending_text) - hold:]
                    cleaned, hits = de_robotize_text(flush_text)
                    if hits:
                        self._robotic_hits.extend(hits)
                    if cleaned:
                        yield cleaned
                        tts_parts.append(cleaned)
            # 流正常结束：冲掉隐藏判读缓冲与暂扣的尾巴。
            tail_after_filter = read_filter.flush()
            if tail_after_filter:
                pending_text += tail_after_filter
            if pending_text:
                cleaned, hits = de_robotize_text(pending_text)
                if hits:
                    self._robotic_hits.extend(hits)
                if cleaned:
                    yield cleaned
                    tts_parts.append(cleaned)
        except asyncio.CancelledError:
            cancelled=True
            raise
        finally:
            cleaned_gen, parsed_read_note = strip_turn_read_tag(''.join(generated))
            raw_text = cleaned_gen[:TRANSCRIPT_MAX_CHARS]
            final_read_note = read_filter.read_note or parsed_read_note
            if final_read_note and journal is not None:
                journal.emit('turn_read', {
                    'turn_id': self._turn_id(),
                    'note': final_read_note,
                })
            if decoupled and raw_text:
                self.freq_tracker.record_turn(raw_text)
            # FR-011 处理二：机器腔替换命中记录（真机事件可见，便于复盘话术）。
            if self._robotic_hits and journal is not None:
                journal.emit('postprocess_de_robotize', {
                    'turn_id': self._turn_id(),
                    'hits': sorted(set(self._robotic_hits)),
                })
            # FR-011 处理一：逐字复读检测。流式输出无法回滚重生成，改为给下一轮注入反例，
            # 事件记录本轮触发（与统一回合函数的重生成语义对齐：不让同一句再出现）。
            # REQ-17 收口：判定与提示语只此一份（turn.detect_verbatim_repeat /
            # turn.repeat_guard_text），评测场当场重生成用的是同一对函数。
            if decoupled and raw_text and self._recent_ai_utterances:
                from services.conversation.turn import detect_verbatim_repeat, repeat_guard_text

                prev_played = [prev for _at, prev in reversed(self._recent_ai_utterances[-2:])]
                quoted_full, similarity = detect_verbatim_repeat(prev_played, raw_text)
                if quoted_full is not None:
                    self._repeat_guard = repeat_guard_text(quoted_full[:60])
                    if journal is not None:
                        journal.emit('postprocess_repeat_detected', {
                            'turn_id': self._turn_id(),
                            'similarity': similarity,
                        })
            # 全链路白盒：原话 / 送 TTS 的文本 / 后处理命中，与进 LLM 前的快照同一 turn_seq。
            self._emit_output_snapshot(
                journal=journal, snap=_snap, raw_joined=''.join(generated),
                tts_text=''.join(tts_parts), read_note=final_read_note,
                repeat_guard_next=self._repeat_guard, cancelled=cancelled, started=started,
            )
            # R7：缓存本轮生成正文（供 turn_played_summary）。
            self._last_generated_text = raw_text
            if raw_text:
                self.note_ai_played(raw_text)
            user_ids=[item.id for item in chat_ctx.items if getattr(item,'role',None)=='user']
            self.controller.journal.emit('generated',{'text':raw_text,
                'elapsed_ms':round((time.monotonic()-started)*1000),'template':'free-chat-v1',
                'source_message_id':user_ids[-1] if user_ids else None,
                'cancelled':cancelled, 'at':time.time(), 'status':'generated_not_playback_confirmation'})

    async def llm_node_unified(self, chat_ctx, tools, model_settings):
        if getattr(self.controller, 'finishing', False) or getattr(self.controller, 'closed', False):
            return
        _core_u = getattr(getattr(self, 'orchestrator', None), 'core', None)
        _cs_u = getattr(_core_u, 'call_state', None)
        _settings_u = getattr(_cs_u, 'settings', None)
        decoupled = getattr(_settings_u, 'decoupled', True)
        brain_led = getattr(_settings_u, 'brain_led', True)
        # unified（恒 decoupled）：旧编排器 progress 永不注入。
        # unified（恒 brain_led）：旧事实快照永不注入；「通话情况」由下方准备段接替。
        # 两脑分离：把「纯事实」只读快照注入主脑（含线索状态、我方对接人、完整底牌）。
        # brain-led（1.3）：开关打开时这条旧事实快照不再注入，改由下方准备段的
        # 「通话情况」（spec D4）接替——旧路径按 A13 保留。

        # 统计紧邻本轮之前连续被打断的 assistant 消息数，并记录最后实际播出的半句
        interruption_streak = 0
        last_interrupted_played = ""
        for item in reversed(chat_ctx.items):
            if getattr(item, 'role', None) != 'assistant':
                continue
            if getattr(item, 'interrupted', False):
                interruption_streak += 1
                if not last_interrupted_played:
                    last_interrupted_played = (getattr(item, 'text_content', '') or '').strip()
            else:
                break
        if getattr(self.turn_policy, 'call_state', None) is None:
            self.turn_policy.call_state = getattr(_core_u, 'call_state', None)
        self.turn_policy.interruption_streak = interruption_streak

        latest_user = next((item for item in reversed(chat_ctx.items)
                            if getattr(item, 'role', None) == 'user'), None)
        latest_text = (getattr(latest_user, 'text_content', '') or '').strip() if latest_user else ''
        self._turn_filler_eligible = False
        self._turn_filler_user_text = latest_text
        self._audio_filler_fired = False
        self._last_filler_text = ""
        journal = getattr(self.controller, 'journal', None) if self.controller else None
        if journal is not None:
            note_turn = getattr(journal, 'note_turn', None)
            if callable(note_turn):
                note_turn(self._turn_id())
        # 全链路白盒：本轮回合策略与准备段的决策，进 LLM 前写进快照（只记录）。
        policy_action = policy_reason = None
        _trace: dict = {}
        _repeat_guard = getattr(_cs_u, 'repeat_guard', None)
        _repeat_guard_fired = bool(_repeat_guard)
        # FR-011 处理一：上一轮被判为逐字复读 → 本轮先注入「严禁重复」反例（流式无法回滚，
        # 因此改为下一轮强制换措辞，事件里记录触发，便于复盘）。
        if _repeat_guard:
            chat_ctx.add_message(role='system', content=_repeat_guard)
            if journal is not None:
                journal.emit('postprocess_repeat_guard', {'turn_id': self._turn_id()})
            if _cs_u is not None:
                _cs_u.repeat_guard = None
        # FR-011 处理三：本轮之前 AI 被打断 → 历史半句带标记＋事件可见（真机与评测同口径）。
        if interruption_streak >= 1 and last_interrupted_played and journal is not None:
            journal.emit('postprocess_interrupt_mark', {
                'turn_id': self._turn_id(),
                'streak': interruption_streak,
                'played_chars': len(last_interrupted_played),
            })
        self._robotic_hits = []
        # R8 大减法：删除 is_likely_echo 回声字符串猜测与防复读正则注入——
        # 话轮语义 100% 交给高智商主脑（qwen-plus）。
        # R5 审查修复：eligibility 不再提前置位——等 LLM 真正产出首个非空文本 piece
        # 才 arm（下方流循环内）。工具调用轮（finish_consultation/end_call）与空文本
        # 轮永远不会 arm，杜绝「告别时刻播出幽灵微垫音」。
        turn_filler_pending = (
            decoupled
            and self.filler_pool is not None
            and getattr(self.filler_pool, 'enabled', False)
            and len(latest_text) >= TURN_FILLER_MIN_CHARS
        )
        # brain-led（2.4 修复）：看门狗、到时限收尾这些「代码请主脑开口」的几轮没有对方的新发言。
        # 不能拿对方上一句再走一遍回合策略——上一句是「喂」会被当成又连着喂，是「嗯」会被当成
        # 想事情而整轮不说。直接交给主脑，事件里记明是哪一种原因。
        proactive = (_cs_u.take_pending_trigger() if _cs_u is not None else None) or (
            proactive_reply_reason(chat_ctx) if decoupled and brain_led else None
        )
        ivr_llm_turn = False
        if not proactive and latest_text:
            ivr_done, ivr_llm_turn = await self._handle_ivr_before_llm(chat_ctx, latest_text, journal)
            if ivr_done:
                return
        if proactive:
            policy_action, policy_reason = 'llm', 'proactive_' + proactive
            emit_turn_policy_decision(
                journal, turn_id=self._turn_id(), action='llm',
                reason='proactive_' + proactive, user_text='',
                hello_streak=self.turn_policy.hello_streak,
                interruption_streak=interruption_streak,
            )
        elif ivr_llm_turn:
            _trace.update(turn_mode='ivr', turn_mode_reason='ivr_prompt')
        elif latest_text and decoupled:
            # Phase 1：决策映射统一走 services.conversation.turn.plan_turn（FR-001），
            # 与评测场/文字演练共用同一份 skip/canned/directive/llm 归一。
            from services.conversation.turn import begin_turn

            outcome_u = begin_turn(
                _core_u, policy=self.turn_policy, user_text=latest_text,
                remaining_seconds=None, interruption_streak=interruption_streak,
            )
            plan = outcome_u.plan
            decision = plan.decision
            # R7 改动 5（保留）：本轮回合策略决策日志（skip/canned/directive/llm 全覆盖）。
            policy_action, policy_reason = plan.action, plan.reason
            emit_turn_policy_decision(
                journal, turn_id=self._turn_id(), action=policy_action,
                reason=policy_reason, user_text=latest_text,
                hello_streak=decision.hello_streak,
                interruption_streak=decision.interruption_streak,
            )
            if outcome_u.skipped:
                if self.controller is not None:
                    self.controller.journal.emit('turn_skipped', {
                        'reason': 'pure_backchannel_ack',
                        'text': latest_text,
                    })
                return
            if decision.boost_volume and self.controller is not None:
                # R8：第 2 次喂不再 canned，仅稍微提音量后照常走 LLM。
                tts_obj = getattr(getattr(self.controller, 'session', None), 'tts', None)
                if tts_obj is not None and hasattr(tts_obj, 'volume'):
                    tts_obj.volume = min(2.0, round(float(tts_obj.volume) * 1.25, 2))
            if outcome_u.action == "canned":
                decision.canned_reply = outcome_u.reply
                self._last_generated_text = decision.canned_reply
                self.note_ai_played(decision.canned_reply)
                yield decision.canned_reply
                if decision.should_hangup and self.controller is not None:
                    asyncio.create_task(
                        self.controller.force_close_after_farewell(HELLO_HANGUP_FORCE_CLOSE_S, 'hello_streak_wechat_hangup')
                    )
                return
            if outcome_u.action == "directive" and decision.interruption_directive:
                # REQ-17 收口：让话指令消息的拼装只此一份（context.interruption_message）；
                # 真机传实际播出的半句，演练/评测传空时退化为指令本身。
                from services.conversation.context import interruption_message

                chat_ctx.add_message(
                    role='system',
                    content=interruption_message(decision.interruption_directive, last_interrupted_played),
                )
        elif latest_text:
            echo = self.hallo_gate.on_turn(latest_text)
            if echo:
                yield echo
                return

        # brain-led（1.3/1.7/1.9）：开关打开时用共用准备段拼「通话情况 + 本轮准则」，
        # 与统一回合函数逐字同源；两种消息各自只维护一条、有变化原位换新（R4 语义）。
        # 注入点在 plan_turn 之后：状态类准则要看 opening/interrupted 的当轮判定。
        if True and not ivr_llm_turn:
            from services.conversation.turn import prepare_brain_led_messages

            _core = _core_u
            _deadline = getattr(self.controller, 'phone_deadline', None) if self.controller else None
            _remaining = max(0.0, _deadline - time.monotonic()) if _deadline is not None else None
            _limit = getattr(
                getattr(getattr(_core, 'call_task', None), 'guardrails', None),
                'max_duration_seconds', None,
            )
            _silent_due = bool(getattr(self.controller, 'silent_due', False))
            _thinking_due = bool(getattr(self.controller, 'thinking_due', False))
            situation_message, guideline_message = prepare_brain_led_messages(
                _core, policy=self.turn_policy,
                time_low=bool(getattr(self.controller, 'time_low_due', False)),
                silent_due=_silent_due, thinking_due=_thinking_due,
                remaining_seconds=_remaining, limit_seconds=_limit,
                user_text=latest_text, trace=_trace,
            )
            if self.controller is not None and (_silent_due or _thinking_due):
                # due 标志只服务这一轮，消费即清。
                self.controller.silent_due = False
                self.controller.thinking_due = False
            for _prefix, _content in (('【通话情况】', situation_message), ('【本轮准则】', guideline_message)):
                _existing = next(
                    (item for item in reversed(chat_ctx.items)
                     if getattr(item, 'role', None) == 'system'
                     and (getattr(item, 'text_content', '') or '').startswith(_prefix)),
                    None,
                )
                if _content:
                    if _existing is None:
                        chat_ctx.add_message(role='system', content=_content)
                    elif _existing.text_content != _content:
                        chat_ctx.items.remove(_existing)
                        chat_ctx.add_message(role='system', content=_content)
                elif _existing is not None:
                    chat_ctx.items.remove(_existing)
            chat_ctx.truncate(max_items=int(os.getenv("VOICE_HISTORY_MAX_ITEMS", str(HISTORY_MAX_ITEMS))))

        import random
        generated=[]
        started=time.monotonic()
        cancelled=False
        tts_parts: list[str] = []
        # Phase 1：主脑调用统一经 ChatBrain 接口（FR-002）——LiveKit pipeline 实现内
        # 部仍是 Agent.default.llm_node，流式输出/工具调用/打断处理不动。
        # 全链路白盒：chat_ctx 此刻的样子就是主脑收到的样子，先记一条快照再调。
        _snap = self._emit_context_snapshot(
            chat_ctx, journal=journal, entry='unified', latest_text=latest_text,
            latest_user=latest_user, policy_action=policy_action, policy_reason=policy_reason,
            trace=_trace, repeat_guard_fired=_repeat_guard_fired,
        )
        stream = self.chat_brain.stream(LiveKitBrainRequest(chat_ctx, tools, model_settings)).__aiter__()
        # R8 大减法：取消 prefix_buf 攒 5 字阻塞缓冲（token 直通 TTS，压首包延迟），
        # 仅保留句首叹词去重防与 0ms 微垫音叠词。
        # R5：0ms 音频级微垫音由 tts_node 竞态播报（eligibility 见上方 turn_filler_pending），
        # 文字垫音与音频垫音互斥，避免「嗯…哎好嘞」双垫词。
        filler_budget_ok = (
            decoupled
            and (getattr(_cs_u, 'filler_count', 0) or 0) < TEXT_FILLER_MAX_PER_CALL
            and len(latest_text) >= TEXT_FILLER_MIN_USER_CHARS
            and os.getenv("VOICE_TIMEOUT_FILLER", "1").strip().lower() not in ("0", "false", "no")
        )
        # R2 复盘改动 3：垫音阈值从 0.50s 提到 TEXT_FILLER_TIMEOUT_S（默认 1.0s，可用
        # VOICE_TIMEOUT_FILLER_S 配置），避免撞上 LLM 正常 0.50~0.65s 首字时间，
        # 硬拼出「哦对，哎您好」双垫词。
        filler_timeout_s = float(os.getenv("VOICE_TIMEOUT_FILLER_S", str(TEXT_FILLER_TIMEOUT_S)))
        strip_next_filler = False
        first_pull = True
        # FR-011 处理二：流式输出按「安全刷新点」暂扣尾部，再做 0ms 机器腔替换；
        # R7：流式剥离句首 `<r>...</r>` 隐藏判读段，只把口语正文送入 TTS。
        from services.conversation.de_robotize import (
            TurnReadStreamFilter,
            de_robotize_text,
            holdback_length,
            strip_turn_read_tag,
        )
        read_filter = TurnReadStreamFilter()
        pending_text = ""
        try:
            while True:
                if first_pull and filler_budget_ok:
                    first_pull = False
                    next_task = asyncio.ensure_future(stream.__anext__())
                    try:
                        chunk = await asyncio.wait_for(asyncio.shield(next_task), timeout=filler_timeout_s)
                    except asyncio.TimeoutError:
                        # 超 VOICE_TIMEOUT_FILLER_S（默认 1.0s）仍未出首字：先垫一句简短口语盖住空白（整通限 2 次）
                        _cs_u.filler_count = (getattr(_cs_u, 'filler_count', 0) or 0) + 1
                        # R4 改动 1：垫词精简为单字（避免垫音本身又拖长首包）
                        filler = random.choice(("嗯，", "哎，"))
                        yield filler
                        tts_parts.append(filler)
                        strip_next_filler = True
                        try:
                            chunk = await next_task
                        except StopAsyncIteration:
                            break
                    except StopAsyncIteration:
                        break
                else:
                    first_pull = False
                    try:
                        chunk = await stream.__anext__()
                    except StopAsyncIteration:
                        break

                piece = ""
                if isinstance(chunk, str):
                    piece = chunk
                elif getattr(chunk, 'delta', None) and chunk.delta.content:
                    piece = chunk.delta.content

                if not piece:
                    yield chunk
                    continue

                generated.append(piece)
                piece = read_filter.feed(piece)
                if not piece:
                    continue
                if turn_filler_pending and piece.strip():
                    self._turn_filler_eligible = True
                    self._turn_filler_user_text = latest_text
                    turn_filler_pending = False
                # 垫音（文字或 0ms 音频微垫音）已播过 → 对 LLM 首段输出做句首叹词去重，避免拼出「嗯…哎好嘞」。
                if (strip_next_filler or self._audio_filler_fired) and piece:
                    piece = strip_leading_filler(piece)
                    if not piece:
                        continue  # 整段都是叹词，继续等下一段再判断
                    strip_next_filler = False
                    self._audio_filler_fired = False
                    if not decoupled:
                        yield piece
                        continue
                elif not decoupled:
                    # 旧单脑分支（Phase 6 删除）保持原样：逐片直通，不做流式替换。
                    yield chunk
                    continue
                # FR-011 处理二：尾部若是半条机器人腔规则就暂扣到下一片，其余立即放出。
                pending_text += piece
                hold = holdback_length(pending_text)
                if len(pending_text) > hold:
                    flush_text = pending_text[: len(pending_text) - hold]
                    pending_text = pending_text[len(pending_text) - hold:]
                    cleaned, hits = de_robotize_text(flush_text)
                    if hits:
                        self._robotic_hits.extend(hits)
                    if cleaned:
                        yield cleaned
                        tts_parts.append(cleaned)
            # 流正常结束：冲掉隐藏判读缓冲与暂扣的尾巴。
            tail_after_filter = read_filter.flush()
            if tail_after_filter:
                pending_text += tail_after_filter
            if pending_text:
                cleaned, hits = de_robotize_text(pending_text)
                if hits:
                    self._robotic_hits.extend(hits)
                if cleaned:
                    yield cleaned
                    tts_parts.append(cleaned)
        except asyncio.CancelledError:
            cancelled=True
            raise
        finally:
            raw_joined = ''.join(generated)
            raw_text = strip_turn_read_tag(raw_joined)[0][:TRANSCRIPT_MAX_CHARS]
            repeat_guard_u = None
            if decoupled and raw_joined:
                from services.conversation.turn import finish_turn_streaming

                prev_played = [prev for _at, prev in reversed(self._recent_ai_utterances[-2:])]
                raw_text, repeat_guard_u = finish_turn_streaming(
                    _core_u, raw_joined, freq_tracker=self.freq_tracker,
                    recent_ai_utterances=prev_played, journal=journal,
                    turn_id=self._turn_id(), robotic_hits=self._robotic_hits,
                )
            # FR-011 处理二：机器腔替换命中记录（真机事件可见，便于复盘话术）。
            if self._robotic_hits and journal is not None:
                journal.emit('postprocess_de_robotize', {
                    'turn_id': self._turn_id(),
                    'hits': sorted(set(self._robotic_hits)),
                })
            # FR-011 处理一：逐字复读检测。流式输出无法回滚重生成，改为给下一轮注入反例，
            # 事件记录本轮触发（与统一回合函数的重生成语义对齐：不让同一句再出现）。
            # REQ-17 收口：判定与提示语只此一份（turn.detect_verbatim_repeat /
            # turn.repeat_guard_text），评测场当场重生成用的是同一对函数。

            if repeat_guard_u:
                if _cs_u is not None:
                    _cs_u.repeat_guard = repeat_guard_u
                else:
                    self._repeat_guard = repeat_guard_u
            # 全链路白盒：原话 / 送 TTS 的文本 / 后处理命中，与进 LLM 前的快照同一 turn_seq。
            self._emit_output_snapshot(
                journal=journal, snap=_snap, raw_joined=raw_joined,
                tts_text=''.join(tts_parts),
                read_note=read_filter.read_note or strip_turn_read_tag(raw_joined)[1],
                repeat_guard_next=repeat_guard_u, cancelled=cancelled, started=started,
            )
            # R7：缓存本轮生成正文（供 turn_played_summary）。
            self._last_generated_text = raw_text
            if raw_text:
                self.note_ai_played(raw_text)
            user_ids=[item.id for item in chat_ctx.items if getattr(item,'role',None)=='user']
            self.controller.journal.emit('generated',{'text':raw_text,
                'elapsed_ms':round((time.monotonic()-started)*1000),'template':'free-chat-v1',
                'source_message_id':user_ids[-1] if user_ids else None,
                'cancelled':cancelled, 'at':time.time(), 'status':'generated_not_playback_confirmation'})

    async def tts_node(self, text, model_settings):
        """R5：0ms 预缓存 PCM 微垫音竞态调度（超时即 0ms 吐内存微垫音，正文到达无缝续播）。

        text 是 LLM 文本流（AsyncIterable[str]，livekit 1.8 语义）。仅工具调用/空
        文本轮 livekit 不会调用 tts_node，因此不存在「幽灵垫音」场景——eligibility
        由 llm_node 在首个非空文本 piece 到达时 arm（勿在此对 text 做字符串操作：
        它是 async generator，任何 .strip() 都会让 TTS 任务崩溃、AI 全程哑巴）。
        """
        eligible = self._turn_filler_eligible
        user_text = self._turn_filler_user_text
        self._turn_filler_eligible = False
        self._turn_filler_user_text = ""

        body_stream = Agent.default.tts_node(self, text, model_settings).__aiter__()
        if not eligible or self.filler_pool is None:
            async for frame in body_stream:
                yield frame
            return

        from filler_audio import filler_delay_seconds
        delay_s = filler_delay_seconds()
        started = time.monotonic()
        next_frame_task = asyncio.ensure_future(body_stream.__anext__())
        first_body_frame = None
        filler_used = False
        filler_id = ""
        first_audio_ms = None
        try:
            first_body_frame = await asyncio.wait_for(asyncio.shield(next_frame_task), timeout=delay_s)
            first_audio_ms = round((time.monotonic() - started) * 1000, 1)
        except asyncio.TimeoutError:
            picked = self.filler_pool.pick(user_text)
            if picked is not None:
                filler_id, filler_text, filler_frames = picked
                self._audio_filler_fired = True
                filler_used = True
                self._last_filler_text = filler_text
                first_audio_ms = round((time.monotonic() - started) * 1000, 1)
                for f in filler_frames:
                    yield f
                if self.controller is not None:
                    self.controller.journal.emit('audio_filler', {
                        'filler_id': filler_id,
                        'text': filler_text,
                        'first_audio_ms': first_audio_ms,
                    })
            try:
                first_body_frame = await next_frame_task
            except StopAsyncIteration:
                first_body_frame = None
        except StopAsyncIteration:
            first_body_frame = None
        except BaseException:
            if not next_frame_task.done():
                next_frame_task.cancel()
            raise
        finally:
            # barge-in / aclose 时确保 pending 的 body 取数任务被回收，不阻塞下一轮。
            if not next_frame_task.done():
                next_frame_task.cancel()

        if first_body_frame is not None:
            body_ttfb_ms = round((time.monotonic() - started) * 1000, 1)
            if self.controller is not None and filler_used:
                self.controller.journal.emit('audio_filler_body_joined', {
                    'filler_id': filler_id,
                    'first_audio_ms': first_audio_ms,
                    'body_ttfb_ms': body_ttfb_ms,
                })
            yield first_body_frame
            async for frame in body_stream:
                yield frame

    @function_tool()
    async def finish_consultation(self, context: RunContext, farewell: str):
        """结束咨询。farewell为模型生成的简短中文结束语；播放完毕再归档、断开。"""
        if self.controller.finishing:return '正在结束'
        context.disallow_interruptions()
        await context.wait_for_playout()
        farewell = farewell[:500]
        await self.controller.finish(farewell,
            already_played=completed_farewell(context.speech_handle, farewell))
        return '咨询已结束'

    @function_tool
    async def end_call(self, context: RunContext, reason: str) -> str:
        """M10: LLM 自主挂断。当对方要挂/聊完所有话题/打错号时：先播一句简短告别，再调用本工具。

        Args:
            reason: 挂断原因简述，如 all_questions_answered / wrong_number / operator_hangup。
        """
        controller = getattr(self, 'controller', None)
        if controller is None:
            return '非电话会话，忽略挂断请求'
        if getattr(controller, 'finishing', False) or getattr(controller, 'closed', False):
            return '正在结束'
        context.disallow_interruptions()
        await context.wait_for_playout()
        # close_room 内部先跑 before_close（flush v2_call_result <20KB）再发 closed；
        # await sleep(0) 让 force_close_after_farewell 立刻置位 finishing=True，
        # 配合 llm_node 顶部守卫彻底阻止告别后再多说一句话。
        asyncio.create_task(controller.force_close_after_farewell(0.5, f'llm_end_call:{reason[:60]}'))
        await asyncio.sleep(0)
        return '正在挂断电话'

    @function_tool
    async def send_dtmf(self, context: RunContext, digits: str, reason: str = "") -> str:
        """向企业总机或 400 语音菜单发送 DTMF 按键（仅允许 0-9、*、#，如 '2' 或 '8001#'）。
        发送期间不要开口说话，静默等待下一段语音或人工接听。

        Args:
            digits: 要按的数字或分机号，如 '2'、'0'、'8001#'。
            reason: 选择该按键的原因简述，如 '商务询价'、'人工总机'。
        """
        controller = getattr(self, 'controller', None)
        journal = getattr(controller, 'journal', None) if controller else None
        ok, val = self.ivr.validate_and_record(digits, self._last_ivr_text, reason=reason)
        if not ok:
            if journal is not None:
                journal.emit('ivr_abort', {'reason': val, 'digits': digits, 'press_count': self.ivr.press_count})
            if controller is not None and val.startswith('ivr_'):
                asyncio.create_task(controller.force_close_after_farewell(0.5, f'ivr_no_human:{val}'))
                await asyncio.sleep(0)
            return f'按键被安全守卫拦截（{val}），不再继续按键'

        room = getattr(getattr(controller, 'ctx', None), 'room', None) if controller else None
        if room is None:
            return '非实时通话房间，跳过发键'
        from services.agent.dtmf import send_dtmf_digits
        res = await send_dtmf_digits(room, val)
        if journal is not None:
            journal.emit('dtmf_sent', {
                'digits': val, 'reason': reason[:40],
                'mode': res.get('mode'), 'press_count': self.ivr.press_count,
            })
        return f'已发送按键 {val}（{res.get("mode")}）。请保持完全静默等待对端转接，不要输出任何语音。'


class VoiceController:
    def __init__(self, ctx, session, journal):
        self.ctx,self.session,self.journal=ctx,session,journal
        self.finishing=False
        self.closed=False
        self.ending_requested=False
        self.end_deadline=None
        self.started=time.monotonic()
        self.poll_task=None
        self.phone_deadline=None  # 电话剩余时长折算的绝对截止；收尾预留 WRAPUP_MARGIN 秒
        # brain-led（1.9）：到时限让主脑开口时置位，回合准备段据此带上 on=time_low 准则
        self.time_low_due=False
        # brain-led（2.4/2.6）：静音看门狗——总开关 + 音频层子开关（VOICE_BRAIN_LED_AUDIO）
        # + 看门狗子开关（VOICE_AUDIO_WATCHDOG）都开才启用；看门狗默认再单独开。
        from services.agent.silence_watchdog import SilenceWatchdog
        from services.conversation.rules import brain_led_enabled
        _audio_on = brain_led_enabled() and os.getenv('VOICE_BRAIN_LED_AUDIO', '0').strip().lower() in ('1', 'true', 'yes')
        _wd_on = _audio_on and os.getenv('VOICE_AUDIO_WATCHDOG', '0').strip().lower() in ('1', 'true', 'yes')
        self.silence_watchdog = SilenceWatchdog() if _wd_on else None
        self.silent_due = False   # 看门狗判定「刚被打断双方静默」→ 下一轮带 on=silent 准则
        self.thinking_due = False  # 看门狗判定「对方久不出声」→ 下一轮带 on=thinking 准则
        self.orchestrator=None
        # M8.5: async hook (e.g. LiveKitGoalAdapter.aclose → v2_call_result) awaited by
        # close_room BEFORE the 'closed' event, so the final CallResult is always
        # persisted ahead of the ended flip (首通真机: voice.closed 抢跑丢结单).
        self.before_close=None

    # M9-D: explicit farewell close-out phrases (assistant actually spoke them).
    # buyer-talk 2.3：词表唯一来源挪到 services/conversation/rules.FAREWELL_PHRASES，
    # 此处留同名引用（真机与文字侧循环共用同一张词表）。
    from services.conversation.rules import FAREWELL_PHRASES as _FAREWELL_PHRASES
    FAREWELL_PHRASES = _FAREWELL_PHRASES

    def v2_wrapup_due(self):
        """M9-D insurance 1: returns 'hard_hangup' / 'wrapup_close' / None.

        The V2 ledger itself demanding close-out triggers insurance-1 hang-up;
        'hard_hangup' (wrong number / hard reject) gets an apology-only script.
        """
        core = getattr(getattr(self, 'orchestrator', None), 'core', None)
        if core is None:
            return None
        try:
            directive = core.next_directive(remaining_seconds=None)
            action = getattr(directive, 'action', None)
            return action if action in ('wrapup_close', 'hard_hangup') else None
        except Exception:
            return None

    def _current_turn_id(self):
        """Phase 4 回归修复：``_turn_id`` 定义在 ConsultationAssistant 上（经 R7 的
        assistant 回引可达）；VoiceController 直接调 self._turn_id 会 AttributeError，
        打断 message 事件与逐字稿落库。未接线时返回
        None（note_turn 只认非负整数，None 被安全忽略）。"""
        fn = getattr(getattr(self, 'assistant', None), '_turn_id', None)
        try:
            return fn() if callable(fn) else None
        except Exception:
            return None

    async def _finalize_participant_disconnect(self):
        """对端先挂的收尾：先 flush v2_call_result（before_close），再写归档事件。"""
        await self.run_before_close()
        call_archive.finalize(
            self.journal, reason='participant_disconnected',
            duration_seconds=time.monotonic()-self.started)
        self.journal.emit('closed',{'reason':'participant_disconnected'})

    async def force_close_after_farewell(self, delay_seconds: float = FAREWELL_FORCE_CLOSE_S, reason: str = 'farewell_detected'):
        """M9-D insurance 2: the assistant audibly said goodbye → hang up within 2s.

        close_room already flushes v2_call_result via before_close BEFORE emitting
        'closed', so the result can never be lost (M8.5 guarantee preserved).
        """
        if self.finishing or self.closed:
            return
        self.finishing = True
        self.ending_requested = True
        self.journal.emit('farewell_force_close', {'reason': reason, 'delay_seconds': delay_seconds})
        await asyncio.sleep(delay_seconds)
        await self.close_room(reason)

    async def run_before_close(self):
        # M8.5 保证「结果只落盘一次」：对端挂断与主动挂断两条路径都会跑这里，
        # 用完成标记做幂等（失败时不置位，允许另一条路径重试一次）。
        if getattr(self, '_before_close_done', False):
            return
        hook=self.before_close
        if not hook:
            self._before_close_done=True
            return
        try:
            await asyncio.wait_for(hook(),20)
            self._before_close_done=True
        except asyncio.CancelledError:
            raise
        except Exception as err:
            logger.warning('voice_before_close_failed: %s',err)

    def benchmark_config(self):
        config = {'stage': os.getenv('VOICE_BENCHMARK_STAGE', turn_profile()['name']),
            'measurement_version': 1, 'clock': 'sdk_source_timestamps',
            'endpoint': 'agent_room_output_not_handset', 'template': 'free-chat-v1',
            'turn_profile': turn_profile(), 'transcription_timeout': 4.0,
            'preemptive_generation': preflight_enabled(), 'preemptive_tts': False,
            'preflight_mode': 'vad-gated-v2',
            'preflight_stability_ms': 150, 'preflight_min_chars': 6,
            'preflight_max_candidates': 1, 'preemptive_max_speech_duration': 10.0}
        # Phase 0（FR-010）：通话开始时记录模型 / 温度 / 提示词版本 / 判停打断阈值。
        # 值与真机建模参数同源（TurnParams / rules），保证记录与实际行为一致。
        config['llm_model'] = os.getenv('LLM_MODEL', 'qwen-plus')
        config['llm_temperature'] = float(
            os.getenv('LLM_TEMPERATURE', str(TurnParams().temperature))
        )
        # brain-led（1.11）：开关打开时换新版本号，改前改后的电话在
        # voice.benchmark_config 里能分开算。
        from services.conversation.rules import BRAIN_LED_PROMPT_VERSION, brain_led_enabled
        default_version = BRAIN_LED_PROMPT_VERSION if brain_led_enabled() else 'decoupled-chat-v1'
        config['prompt_version'] = os.getenv('PROMPT_VERSION', default_version)
        config['vad_silence'] = config['turn_profile']['vad_silence']
        config['interruption_min_words'] = INTERRUPTION_MIN_WORDS
        config['false_interruption_timeout_s'] = FALSE_INTERRUPTION_TIMEOUT_S
        config['voice_route'] = getattr(self, 'voice_route', 'pipeline')
        return config

    def attach(self):
        self.journal.emit('benchmark_config', self.benchmark_config())
        # brain-led（2.4）：把双方说话状态喂给静音看门狗（基线=当前都还没说）。
        _wd = self.silence_watchdog
        if _wd is not None:
            _wd.note_ai_speaking(False)
            _wd.note_user_speaking(False)

            @self.session.on('agent_state_changed')
            def _wd_ai_state(event):
                _wd.note_ai_speaking(event.new_state == 'speaking')

            @self.session.on('user_state_changed')
            def _wd_user_state(event):
                _wd.note_user_speaking(event.new_state == 'speaking')
        @self.session.on('speech_created')
        def speech_created(event):
            handle = event.speech_handle
            self.journal.emit('speech_created', {'speech_id': handle.id, 'at': time.time(),
                'source': event.source})
            def completed(speech):
                self.journal.emit('speech_done', {'speech_id': speech.id, 'at': time.time(),
                    'scheduled': speech.scheduled, 'interrupted': speech.interrupted})
            handle.add_done_callback(completed)

        self._assistant_turns = 0

        @self.session.on('conversation_item_added')
        def message(event):
            item=event.item
            if getattr(item,'role',None) in ('user','assistant') and item.text_content:
                note_turn = getattr(self.journal, 'note_turn', None)
                if callable(note_turn):
                    note_turn(self._current_turn_id())
                self.journal.emit('message',{'id':item.id,'role':item.role,'text':item.text_content[:TRANSCRIPT_MAX_CHARS],
                    'interrupted':bool(getattr(item,'interrupted',False))})
                # M9-D insurance 2: after >=2 turns, an audible farewell MUST lead to a
                # real hang-up within 2s — even if the ledger is not yet full.
                if getattr(item,'role',None)=='assistant':
                    self._assistant_turns += 1
                    if (self._assistant_turns >= 2 and not self.finishing and not self.closed
                            and any(k in item.text_content for k in self.FAREWELL_PHRASES)):
                        self.journal.emit('farewell_detected', {'turns': self._assistant_turns})
                        asyncio.create_task(self.force_close_after_farewell())
                # SDK timestamps measure generation/playback, not delayed database delivery.
                values = getattr(item, 'metrics', {}) or {}
                self.journal.emit('turn_timing', {'message_id': item.id, 'role': item.role,
                    'interrupted': bool(getattr(item, 'interrupted', False)),
                    'metrics': {key: values[key] for key in (
                        'started_speaking_at', 'stopped_speaking_at', 'transcription_delay',
                        'end_of_turn_delay', 'on_user_turn_completed_delay', 'llm_node_ttft',
                        'llm_node_ttfs', 'tts_node_ttfb', 'playback_latency', 'e2e_latency')
                        if isinstance(values.get(key), (int, float))}})

        @self.session.on('metrics_collected')
        def metrics(event):
            m=event.metrics
            # Explicit numeric whitelist: never persist provider headers or credentials.
            self.journal.emit('metrics',{'type':type(m).__name__,**{name:getattr(m,name) for name in
                ('duration','ttfb','ttft','audio_duration','prompt_tokens','completion_tokens','total_tokens','end_of_utterance_delay','transcription_delay')
                if isinstance(getattr(m,name,None),(int,float))},**{name:str(getattr(m,name))[:100] for name in
                ('speech_id','request_id') if getattr(m,name,None)}})

        @self.session.on('agent_state_changed')
        def state(event):self.journal.emit('state',{'state':event.new_state})

        @self.session.on('error')
        def error(event):
            self.journal.emit('error',{'type':type(event.error).__name__,'recoverable':getattr(event.error,'recoverable',None)})
            if not getattr(event.error,'recoverable',True):asyncio.create_task(self.close_room('voice_provider_error'))

        @self.session.on('close')
        def closed(event):
            if not self.closed and not self.finishing:
                self.closed=True
                # 对端先挂（真实供应商挂断）也必须先 flush v2_call_result 再归档，
                # 顺序与 close_room 一致；否则价格数据只留在内存里就丢了。
                self._disconnect_flush_task=asyncio.create_task(
                    self._finalize_participant_disconnect())

        async def shutdown():
            if self.poll_task:self.poll_task.cancel()
            pending=getattr(self, '_disconnect_flush_task', None)
            if pending is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(pending), 20)
                except (asyncio.CancelledError, Exception):
                    pass
            if not self.closed:
                self.closed=True
                call_archive.finalize(
                    self.journal, reason='agent_shutdown',
                    duration_seconds=time.monotonic()-self.started)
                self.journal.emit('closed',{'reason':'agent_shutdown'})
            await self.journal.close()
        self.ctx.add_shutdown_callback(shutdown)
        self.poll_task=asyncio.create_task(self.watch())

    # R-19（rules.WRAPUP_MARGIN_S）：电话截止前预留的收尾余量，统一从规则清单读取。
    WRAPUP_MARGIN = WRAPUP_MARGIN_S

    def update_phone_deadline(self, remaining):
        if isinstance(remaining,(int,float)) and not isinstance(remaining,bool) and 0<=remaining<=180:
            deadline=time.monotonic()+remaining
            # 延迟到达的心跳不能延长安全截止
            self.phone_deadline=min(self.phone_deadline,deadline) if self.phone_deadline is not None else deadline

    def wrapup_instructions(self, operator_end=False):
        # brain-led（1.9）：开关打开时只告诉回合控制「是因为快到时限才开口」，
        # 不替主脑规定说什么——收尾准则（on=time_low）由准备段带上。
        from services.conversation.rules import brain_led_enabled
        if brain_led_enabled():
            return proactive_instruction('operator_end' if operator_end else 'time_limit')
        base='业务方请求结束。' if operator_end else '电话即将到达时长上限。'
        pending=self.orchestrator.wrapup_text() if self.orchestrator else ''
        return (base+'现在调用finish_consultation工具收尾：先用一两句自然的话逐项复述对方已确认的要点；'
                +('然后明确说「还有几点后续再向您补问」，不要补问；' if pending and not pending.startswith('所有') else '')
                +'结束语简短自然，不再提问，不承诺下单。')

    async def watch(self):
        if self.silence_watchdog is not None:
            self._watchdog_task = asyncio.create_task(self._watchdog_loop())
        while not self.closed:
            await asyncio.sleep(2)
            try:
                status=await self.journal.request('heartbeat')
                self.update_phone_deadline(status.get('phone_remaining_seconds'))
                if status['closed']:
                    await self.close_room('operator_force_end');return
                wrapup_due=self.phone_deadline is not None and time.monotonic()>=self.phone_deadline-self.WRAPUP_MARGIN
                # M9-D insurance 1: V2 ledger says wrapup_close / hard_hangup.
                # brain-led（1.6/N2）：开关打开时这条由账本触发的强制路径不再走——
                # 谁来判断该不该结束交给主脑；代码只留时间上限、说完再见必挂、线路保护。
                from services.conversation.rules import brain_led_enabled as _brain_led
                v2_action=None if _brain_led() else self.v2_wrapup_due()
                if v2_action and not self.ending_requested and not self.finishing:
                    self.ending_requested=True
                    if v2_action=='hard_hangup':
                        # FR-012 兜底保留：打错号/明确拒绝 → 只说一句致歉再挂断。
                        self.journal.emit('wrapup_due',{'reason':'v2_goal_hard_hangup','forced_close':True})
                        self.end_deadline=time.monotonic()+45
                        self.session.generate_reply(instructions='对方表示打错了或明确不匹配：只说一句「不好意思打扰您了，祝您工作顺利，再见」，语气礼貌，不追问任何业务。',allow_interruptions=False)
                    else:
                        # FR-012：账本判定问齐只向主脑发一条收尾提醒，由模型决定是否结束；
                        # 不再设置 45 秒强制关房（超时/告别/拒绝三类兜底仍保留在下方与 finish）。
                        self.journal.emit('wrapup_due',{'reason':'v2_goal_wrapup_close','forced_close':False})
                        self.session.generate_reply(instructions=self.wrapup_instructions(),allow_interruptions=False)
                if (status['ending'] or wrapup_due or time.monotonic()-self.started>900) and not self.ending_requested and not self.finishing:
                    self.ending_requested=True
                    self.time_low_due=True  # brain-led（1.9）：下一轮带 on=time_low 准则
                    self.journal.emit('wrapup_due',{'reason':'phone_duration_limit' if wrapup_due and not status['ending'] else 'operator_end',
                        'remaining_seconds':round(self.phone_deadline-time.monotonic()) if self.phone_deadline else None})
                    self.end_deadline=time.monotonic()+45
                    self.session.generate_reply(instructions=self.wrapup_instructions(operator_end=status['ending']),allow_interruptions=False)
                if self.end_deadline and time.monotonic()>self.end_deadline:
                    await self.close_room('farewell_timeout');return
            except asyncio.CancelledError:raise
            except Exception:
                logger.warning('voice_control_retry')

    async def _watchdog_loop(self):
        """brain-led（2.4）：每 0.25s 轮询静音看门狗，到点出声（垫音/接话/问在吗/收尾）。

        安全护栏（spec D5）：任何一方开口计时清零；收尾中、挂断后一律不出声；
        「问还在吗」整通最多 2 次（模块内钉住）；每次出声记事件可复盘。
        """
        wd = self.silence_watchdog
        if wd is None:
            return
        while not self.closed:
            await asyncio.sleep(WATCHDOG_POLL_S)
            action = None
            try:
                action = wd.poll()
                if action:
                    await self._act_on_watchdog(wd, action)
            except Exception as err:
                # 一步没做成（多半是会话正在关）不能让看门狗整通失效：
                # 事件和日志里都记下来，没发出去的那一轮也不再带准则，下一步到点照常。
                logger.warning('voice_watchdog_action_failed action=%s: %s', action, err)
                self.silent_due = False
                self.thinking_due = False
                try:
                    self.journal.emit('silence_watchdog', {
                        'action': action, 'failed': True, 'turn_id': self._current_turn_id(),
                    })
                except Exception:
                    pass

    async def _act_on_watchdog(self, wd, action: str):
        """到点的一步：垫音直接播；接话、问在吗、收尾都交给主脑，由主脑决定怎么说。"""
        silence_s = round(time.monotonic() - wd.silence_since, 2) if wd.silence_since is not None else None
        self.journal.emit('silence_watchdog', {
            'action': action, 'silence_s': silence_s,
            'checks_total': wd.checks_total, 'turn_id': self._current_turn_id(),
        })
        if action == 'filler':
            await self._play_watchdog_filler()
            return
        core = getattr(getattr(self, 'orchestrator', None), 'core', None)
        call_state = getattr(core, 'call_state', None)
        if action == 'resume':
            self.silent_due = True
        elif action == 'check':
            self.thinking_due = True
        else:  # giveup：两次都没人应，按对方可能不在收尾
            self.ending_requested = True
            self.end_deadline = time.monotonic() + WATCHDOG_GIVEUP_CLOSE_S
            wd.note_wrapup()
        # buyer-talk 5.7（M1.3）：unified 时原因直接写进 pending_trigger，
        # llm_node_unified 不再从聊天记录里反推；legacy 照旧走聊天标记。
        if call_state is not None and getattr(call_state.settings, 'engine', 'unified') == 'unified':
            call_state.pending_trigger = 'watchdog_' + action
        self.session.generate_reply(
            instructions=proactive_instruction('watchdog_' + action),
            allow_interruptions=action != 'giveup',
        )

    async def _play_watchdog_filler(self):
        """垫一声：优先预缓存垫音池（零延迟）；对方一开口即被打断停播。"""
        pool = getattr(getattr(self, 'assistant', None), 'filler_pool', None)
        if pool is not None and getattr(pool, 'enabled', False):
            picked = pool.pick('')
            if picked:
                _fid, text, frames = picked
                self.session.say(text, audio=frames, allow_interruptions=True)
                return
        self.session.say('嗯。', allow_interruptions=True)

    async def finish(self,farewell, *, already_played=None):
        if self.finishing or self.closed:
            return
        self.finishing=True
        self.session.input.set_audio_enabled(False)
        self.journal.emit('ending',{'reason':'farewell','text':farewell})
        reason='farewell_played'
        try:
            if already_played:
                self.journal.emit('farewell_reused', {'text': already_played,
                    'reason': 'same_turn_farewell_already_played'})
            else:
                handle=self.session.say(farewell,allow_interruptions=False)
                await asyncio.wait_for(handle.wait_for_playout(),timeout=35)
            self.journal.emit('farewell_played')
        except Exception:
            reason='farewell_playback_failed'
            self.journal.emit('farewell_failed')
        await self.close_room(reason)

    async def close_room(self,reason):
        if self.closed:return
        self.closed=True
        await self.run_before_close()
        # FR-009：挂断时写一条归档事件（带录音位置），与 closed 一并回传。
        call_archive.finalize(
            self.journal, reason=reason, duration_seconds=time.monotonic() - self.started
        )
        self.journal.emit('closed',{'reason':reason})
        try:await self.journal.flush()
        finally:
            self.session.shutdown(drain=False)
            try:await self.ctx.api.room.delete_room(api.DeleteRoomRequest(room=self.ctx.room.name))
            except Exception:logger.warning('voice_room_delete_failed')
