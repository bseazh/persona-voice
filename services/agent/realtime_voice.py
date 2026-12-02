"""Business ending for the opt-in duplex route, independent of model tools."""
import asyncio
import os
import time

from livekit import api
from livekit.agents import Agent
from consultation_voice import INSTRUCTIONS, VoiceController
from qwen_realtime import MODEL, REALTIME_VOICE
from realtime_control import explicit_end



# Spoken-transition style shared by pipeline TTS routes: fillers and pauses
# must live in the TEXT (MiniMax synthesizes pauses from punctuation).
# M9-G 去AI味: prosody orders (say the numbers clearly / rising intonation) are gone —
# docs/current/实时语音自然度调优记录.md found they cause 逐字强调; the rules below
# follow scripts/llm-eval P2 (banned bookish words + few-shot beats abstract rules).
SPOKEN_STYLE = (
    '\n说话方式（电话语音，必须遵守）：'
    '\n- 像普通人打电话：整句连贯地说，不一字一顿，不播音腔，不念稿，不机械复述对方的话。'
    '\n- 一轮一两句就停，说完就听对方讲；不刻意加语气词，不每句都用「嗯」「那个」开头。'
    '\n- 对方报出价格、交期这类有效信息时，顺口接一句「行」「明白」再往下；'
    '对方说没听清、听不到时，直接把重点再用一句话说一遍，不说「好，我记一下」，不道歉不客套。'
    '\n- 严禁说「让我想一下 / 请稍等我思考一下 / 嗯……让我想想」这类卡壳口癖。'
    '\n- 不用书面腔和客服腔：不说「首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」，'
    '不说「请问您是否方便」这种公文问法，不排比，不说「不是…而是…」，不堆客套。'
    '\n- 数字型号按口语写：金额写「一千二」，型号直接写 4070、4090（不要写成「四千零七十」）；'
    '不说「4070 级」，说「4070 的」。'
    '\n- 示例（只学语气和节奏，内容不照抄）：'
    '\n  问价 ✅「4070 的和 4090 的，月租分别多少钱？含税吗？」 ❌「针对两档配置，烦请告知相应月租报价及其含税情况。」'
    '\n  对方说没听清 ✅「我再说一下，我们想租几台带 4070 和 4090 的工作站，这边能做吗？」 ❌「好的，我记一下。关于您未能听清的问题，我将重新说明。」'
    '\n  导流微信 ✅「那您加我微信，配置单发我一下，号码就是我打的这个。」 ❌「烦请您通过微信将配置单发送至本人，以便进行后续确认。」'
)

class RealtimeAssistant(Agent):
    def __init__(self, instructions=None, knowledge=None):
        tools=[]
        instructions=instructions or INSTRUCTIONS.split('对方要求结束')[0]
        instructions+='\n开场说明只说一次；用户开始提问后直接回答问题，不再重复自我介绍或征求开始。用户明确说再见、挂断或聊到这里时，系统会负责告别和结束，请不要重复告别。不要声称已经挂断电话。'
        instructions+='\n你是「小禾」，一个真实存在的人——采购部的普通职员，说话像平时打电话那样：语气自然，整句连贯地说，不一字一顿，不播音腔，不用书面语，不复述对方的话，不堆客套；需要对方做事时用「方便」「麻烦」这类自然的口语说法。'
        if knowledge:
            from procurement_knowledge import INSTRUCTIONS as KNOWLEDGE_INSTRUCTIONS
            instructions += KNOWLEDGE_INSTRUCTIONS
            tools.append(knowledge.tool())
        super().__init__(instructions=instructions, tools=tools)


class RealtimeController(VoiceController):
    def __init__(self,ctx,session,journal,model):
        super().__init__(ctx,session,journal)
        self.model=model
        self.route=getattr(model,'route','qwen-realtime')
        self.end_task=None
        self.close_lock=asyncio.Lock()
        self.phone_deadline=None
        self.end_reason=None
        model.transport.on_transcript=self.transcript

    def update_phone_deadline(self, remaining):
        if isinstance(remaining,(int,float)) and not isinstance(remaining,bool) and 0 <= remaining <= 180:
            deadline=time.monotonic()+remaining
            # A delayed heartbeat must never extend the phone safety deadline.
            self.phone_deadline=min(self.phone_deadline,deadline) if self.phone_deadline is not None else deadline

    def phone_wrapup_due(self):
        return self.phone_deadline is not None and time.monotonic() >= self.phone_deadline-40

    def benchmark_config(self):
        if self.route=='baidu-realtime':
            return {'stage':'baidu-lite-v1','route':self.route,'model':self.model.model,
                'voice':self.model.voice,'input_sample_rate':16000,'output_sample_rate':24000,
                'endpoint':'agent_room_output_not_handset','separate_asr_llm_tts_metrics':False,
                'billing_source':'provider_response_usage_only','custom_instructions_supported':False}
        if self.route=='doubao-realtime':
            return {'stage':'doubao-duplex-v1','route':self.route,
                'model':self.model.model,'voice':self.model.voice,
                'input_sample_rate':16000,'output_sample_rate':24000,
                'endpoint':'agent_room_output_not_handset','measurement_version':3,
                'turn_boundary':'provider_transcription_completed',
                'separate_asr_llm_tts_metrics':False,'preemptive_generation':False}
        if self.route=='minimax-realtime':
            return {'stage':'minimax-realtime-v1','route':self.route,'model':self.model.model,
                'voice':self.model.voice,'input_sample_rate':16000,
                'output_sample_rate':24000,'turn_mode':'client_silence_commit',
                'endpoint':'agent_room_output_not_handset','measurement_version':3,
                'phone_wrapup_reserve_seconds':40 if self.phone_deadline is not None else None,
                'wire_phase_timestamps':True,
                'separate_asr_llm_tts_metrics':False,'preemptive_generation':False}
        return {'stage':'qwen-duplex-v1','route':'qwen-realtime',
            'model':MODEL,'voice':REALTIME_VOICE,'input_sample_rate':16000,
            'output_sample_rate':24000,'turn_mode':self.model.turn_mode,
            'server_vad_silence_ms':500 if self.model.turn_mode=='server_vad' else None,
            'endpoint':'agent_room_output_not_handset','measurement_version':3,
            'phone_wrapup_reserve_seconds':40 if self.phone_deadline is not None else None,
            'wire_phase_timestamps':True,
            'separate_asr_llm_tts_metrics':False,'preemptive_generation':False}

    def transcript(self,text):
        if explicit_end(text):self.request_end('explicit_user_end')

    def request_end(self,reason):
        if self.finishing or self.closed:return
        self.end_reason=reason
        if self.route=='baidu-realtime':
            self.finishing=True
            self.journal.emit('ending',{'reason':reason,'route':self.route,'farewell':'not_requested_unsupported'})
            self.end_task=asyncio.create_task(self._finish_baidu(reason))
            return
        self.finishing=True
        self.ending_requested=True
        # Gate provider output synchronously, before the next audio delta can
        # race with the async cancellation and goodbye work.
        if reason!='phone_duration_limit':self.model.mute_responses()
        self.session.input.set_audio_enabled(False)
        self.journal.emit('ending',{'reason':reason,'route':self.route})
        self.end_task=asyncio.create_task(self._finish())

    async def _finish_baidu(self,reason):
        if reason=='explicit_user_end':
            # Wait for the provider's current answer to be scheduled and played.
            # Do not claim that this is a prescribed farewell: Lite has no such API.
            try:
                async with asyncio.timeout(15):
                    while self.session.current_speech is None:
                        await asyncio.sleep(.05)
                    handle=self.session.current_speech
                    await handle.wait_for_playout()
                    self.journal.emit('native_end_reply_played',{'interrupted':handle.interrupted})
            except Exception:
                self.journal.emit('native_end_reply_timeout',{})
        await self.close_room(reason)

    async def _finish(self):
        reason='farewell_played'
        try:
            async with asyncio.timeout(25 if self.end_reason=='phone_duration_limit' else 40):
                if self.end_reason=='phone_duration_limit':
                    speech=getattr(self.session,'current_speech',None)
                    if speech:
                        try:await asyncio.wait_for(asyncio.shield(speech.wait_for_playout()),5)
                        except TimeoutError:self.journal.emit('wrapup_drain_timeout',{'seconds':5})
                self.model.mute_responses()
                await asyncio.wait_for(self.session.interrupt(force=True),5)
                if self.route=='qwen-realtime' and self.end_reason=='phone_duration_limit':
                    text,frames=await self.model.farewell(reason='duration_limit')
                else:text,frames=await self.model.farewell()
                async def audio():
                    for frame in frames:yield frame
                handle=self.session.say(text,audio=audio())
                await asyncio.wait_for(handle.wait_for_playout(),15)
                if handle.interrupted or handle.exception():raise RuntimeError('farewell_not_played')
                self.journal.emit('farewell_played',{'text':text,'provider':getattr(self.model,'provider',MODEL)})
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason='farewell_playback_failed'
            self.journal.emit('farewell_failed',{'error_type':type(error).__name__})
        await self.close_room('phone_duration_limit_farewell_played' if reason=='farewell_played' and self.end_reason=='phone_duration_limit' else reason)

    async def watch(self):
        while not self.closed:
            await asyncio.sleep(2)
            if self.phone_wrapup_due():self.request_end('phone_duration_limit')
            # M9-D insurance 1: V2 ledger says wrapup_close / hard_hangup.
            if self.v2_wrapup_due() and not self.finishing:
                self.request_end('v2_goal_wrapup')
            try:
                status=await asyncio.wait_for(self.journal.request('heartbeat'),3)
                self.update_phone_deadline(status.get('phone_remaining_seconds'))
                if status['closed']:
                    await self.close_room('operator_force_end')
                    return
                if status['ending'] or time.monotonic()-self.started>900:
                    self.request_end('operator_end' if status['ending'] else 'duration_limit')
            except asyncio.CancelledError:raise
            except Exception:
                self.journal.emit('control_retry',{'operation':'heartbeat'})

    async def close_room(self,reason):
        async with self.close_lock:
            if self.closed:return
            self.finishing=True
            await self.run_before_close()
            self.model.mute_responses()
            self.session.input.set_audio_enabled(False)
            if self.end_task and self.end_task is not asyncio.current_task():
                self.end_task.cancel()
            # Release the owned phone call before deleting the room, since
            # room teardown can start the LiveKit job's shutdown callbacks.
            try:
                release=await asyncio.wait_for(self.journal.request('release'),8 if self.end_reason=='phone_duration_limit' else 12)
                self.journal.emit('phone_release',release)
            except Exception:
                self.journal.emit('phone_release',{'confirmed':False,'error':'release_unconfirmed'})
            released=False
            for attempt in range(3):
                try:
                    await asyncio.wait_for(self.ctx.api.room.delete_room(
                        api.DeleteRoomRequest(room=self.ctx.room.name)),5)
                    released=True
                    break
                except Exception:
                    self.journal.emit('release_retry',{'attempt':attempt+1,'target':'livekit_room'})
                    await asyncio.sleep(.25)
            self.journal.emit('room_release',{'confirmed':released})
            self.closed=True
            self.journal.emit('closed',{'reason':reason if released else 'room_release_unconfirmed',
                'room_release_confirmed':released,'handset_release_confirmed':False})
            self.session.shutdown(drain=False)
            await self.journal.flush()
