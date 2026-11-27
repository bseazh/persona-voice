"""MiniMax Realtime (S2S) bridge for the opt-in minimax-realtime route.

Protocol quirks patched at the transport layer (verified against the live API
on 2026-11-17, scripts/archive/probe-minimax-realtime.py):
- conversation.item.create requires an explicit item status or the server
  rejects the item; the OpenAI SDK omits it, so we inject 'completed'.
- session.update must not carry turn_detection/tool_choice; MiniMax does not
  implement server-side auto turns and requires a manual input_audio_buffer
  commit, so this transport performs silence-based auto commit + response.
- The session keeps any unknown `speed` field out; speech pace is guided via
  instructions only (no hard speed parameter exists on the S2S API).
"""
import asyncio
import base64
import collections
import json
import math
import os
import time

import aiohttp
from livekit.plugins.openai import realtime
from openai.types.beta.realtime.session import InputAudioTranscription

MODEL = 'abab6.5s-chat'
URL = 'wss://api.minimax.chat/ws/v1/realtime'
# MiniMax keeps the beta event names (response.audio.delta 等)；SDK 只认 GA 名。
EVENTS = {
    'response.audio.delta': 'response.output_audio.delta',
    'response.audio.done': 'response.output_audio.done',
    'response.audio_transcript.delta': 'response.output_audio_transcript.delta',
    'response.audio_transcript.done': 'response.output_audio_transcript.done',
    'response.text.delta': 'response.output_text.delta',
    'response.text.done': 'response.output_text.done',
}
VOICE = os.getenv('MINIMAX_VOICE', 'Chinese (Mandarin)_Reliable_Executive')
SPEED = os.getenv('MINIMAX_SPEED', '1.2')
# Silence endpointing: speech marks the buffer "dirty"; this much silence
# after speech commits it and asks for a reply. Mirrors a 500–700ms pause.
SILENCE_COMMIT_S = 0.6
SPEECH_RMS = 420
IDLE_CLEAR_S = 5.0
SAMPLE_RATE = 24000


def _rms(pcm: bytes) -> float:
    n = len(pcm) // 2
    if not n:
        return 0.0
    acc = 0
    for i in range(0, len(pcm) - 1, 2):
        v = int.from_bytes(pcm[i:i + 2], 'little', signed=True)
        acc += v * v
    return math.sqrt(acc / n)


def session_payload(session: dict) -> dict:
    keep = ('modalities', 'instructions', 'voice', 'input_audio_format',
            'output_audio_format', 'input_audio_transcription', 'temperature',
            'max_response_output_tokens')
    out = {k: session[k] for k in keep if k in session}
    out['instructions'] = (out.get('instructions', '') +
                           f'\n说话语速比正常快约{int((float(SPEED)-1)*100)}%，句间停顿短一些。')
    return out


class MinimaxSocket:
    def __init__(self, ws, audit=None):
        self.ws = ws
        self.audit = audit
        self.last_voice = 0.0
        self.silence_since = None
        self.pending_commit = False
        self.has_server_items = False
        self.seen_items = set()
        self.ready = collections.deque()
        self.active_response_id = None
        self.barge_in = False
        self.dropped_ids = set()

    async def send_json(self, payload):
        await self.ws.send_json(payload)

    async def send_str(self, data):
        e = json.loads(data)
        t = e.get('type')
        if t == 'session.update':
            e['session'] = session_payload(e['session'])
        elif t == 'conversation.item.create':
            item = e.get('item') or {}
            item.setdefault('status', 'completed')
            e['item'] = item
            self.has_server_items = True
        elif t == 'input_audio_buffer.append':
            audio = base64.b64decode(e.get('audio') or '')
            now = time.monotonic()
            if not self.last_voice:
                self.last_voice = now
            if _rms(audio) >= SPEECH_RMS:
                self.last_voice = now
                self.silence_since = None
                self.pending_commit = True
                if self.active_response_id and not self.barge_in:
                    # No server VAD and no response.cancel on this API: fake a
                    # barge-in by muting the AI's remaining audio frames while
                    # the caller is speaking (they stop hearing it immediately).
                    self.barge_in = True
                    self.dropped_ids.add(self.active_response_id)
                    if self.audit:
                        self.audit('minimax_barge_in', {'at': time.time(),
                            'response_id': self.active_response_id})
            elif self.pending_commit:
                self.silence_since = self.silence_since or now
                if now - self.silence_since >= SILENCE_COMMIT_S:
                    self.pending_commit = False
                    self.silence_since = None
                    self.last_voice = now
                    await self.send_json({'type': 'input_audio_buffer.commit'})
                    await self.send_json({'type': 'response.create'})
                    self.has_server_items = True
                    if self.audit:
                        self.audit('minimax_auto_commit', {'at': time.time()})
                    # Buffer is cleared server-side on commit; reset tracking.
                    self.last_voice = 0.0
            elif now - self.last_voice >= IDLE_CLEAR_S:
                self.last_voice = now
                await self.send_json({'type': 'input_audio_buffer.clear'})
        elif t == 'response.create' and not self.has_server_items:
            # MiniMax rejects response.create with an empty conversation
            # (2013 no context items); seed the turn with the instructions,
            # mirroring the Qwen bridge's opening reply workaround.
            text = (e.get('response') or {}).get('instructions') or '请按系统要求简短开场。'
            self.has_server_items = True
            await self.send_json({'type': 'conversation.item.create', 'item': {
                'type': 'message', 'status': 'completed', 'role': 'user',
                'content': [{'type': 'input_text', 'text': text[:500]}]}})
        await self.ws.send_str(json.dumps(e, ensure_ascii=False))

    async def receive(self):
        # MiniMax emits legacy (beta) event names; the SDK normalizes those only
        # for Azure, so rename here or every audio frame is silently dropped.
        # It also never emits response.output_item.added, but the SDK keys audio
        # and transcript deltas by an item registered through that event — so
        # synthesize one before the first delta of each new assistant item.
        while not self.ready:
            msg = await self.ws.receive()
            if msg.type != aiohttp.WSMsgType.TEXT:
                return msg
            e = json.loads(msg.data)
            e['type'] = EVENTS.get(e['type'], e['type'])
            rid = e.get('response_id') or (e.get('response') or {}).get('id')
            if e['type'] == 'response.created':
                self.seen_items.clear()
                if rid not in self.dropped_ids:
                    # A genuinely new response: user speech is over, unmute.
                    self.active_response_id = rid
                    self.barge_in = False
            elif e['type'] == 'response.done':
                self.seen_items.clear()
                self.dropped_ids.discard(rid)
                if self.active_response_id == rid:
                    self.active_response_id = None
            item_id = e.get('item_id')
            if (e['type'] in ('response.output_audio.delta', 'response.output_audio_transcript.delta')
                    and item_id and item_id not in self.seen_items):
                self.seen_items.add(item_id)
                self.ready.append({'type': 'response.output_item.added',
                                   'response_id': rid, 'output_index': 0,
                                   'item': {'id': item_id, 'object': 'realtime.item',
                                            'type': 'message', 'status': 'in_progress',
                                            'role': 'assistant', 'content': []}})
            if e['type'] == 'response.output_audio.delta' and rid in self.dropped_ids:
                continue  # muted by barge-in; server keeps generating until done
            self.ready.append(e)
        e = self.ready.popleft()
        return aiohttp.WSMessage(aiohttp.WSMsgType.TEXT, json.dumps(e), '')

    async def close(self):
        await self.ws.close()


class MinimaxTransport:
    def __init__(self, audit=None):
        self.client = aiohttp.ClientSession()
        self.audit = audit
        self.sockets = []

    async def ws_connect(self, *, url, headers):
        socket = MinimaxSocket(await self.client.ws_connect(url, headers=headers), self.audit)
        self.sockets.append(socket)
        return socket

    async def close(self):
        await self.client.close()


class MinimaxRealtime(realtime.RealtimeModel):
    def __init__(self, *, key=None, audit=None):
        self.transport = MinimaxTransport(audit)
        self.key = key or os.environ['MINIMAX_API_KEY']
        super().__init__(model=MODEL, voice=VOICE,
            api_key=self.key, base_url=URL,
            http_session=self.transport,
            input_audio_transcription=InputAudioTranscription(model='asr-01'))

    @property
    def provider(self):
        return 'MiniMax Realtime'

    @property
    def route(self):
        return 'minimax-realtime'

    async def aclose(self):
        await self.transport.close()
