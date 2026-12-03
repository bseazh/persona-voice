"""MiniMax bidi streaming TTS transport tests (shared-session architecture)."""
import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services' / 'agent'))
import websockets  # noqa: E402
from minimax_tts import MinimaxTTS, MinimaxDuplex  # noqa: E402

# 环境注入挪到运行期（setUpModule/tearDownModule）：import 期改 os.environ 会
# 泄漏到同进程 discover 的其他测试模块（曾把 inquiry M4 的 speed 断言搞挂）。
_SAVED_ENV: dict[str, str | None] = {}


def setUpModule():
    for name, value in (('MINIMAX_API_KEY', 'test-key'), ('MINIMAX_TTS_SPEED', '1.0')):
        _SAVED_ENV[name] = os.environ.get(name)
        os.environ[name] = value


def tearDownModule():
    for name, saved in _SAVED_ENV.items():
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


class FakeEmitter:
    """Mirrors the SDK emitter contract: push before start_segment raises."""

    def __init__(self):
        self.frames = []
        self.initialized = None
        self.segments = 0
        self._segment_open = False

    def initialize(self, **kwargs):
        self.initialized = kwargs
        self._segment_open = not kwargs.get('stream')

    def push(self, frame):
        if not self._segment_open:
            raise RuntimeError('start_segment() must be called before pushing audio data')
        self.frames.append(frame)

    def end_segment(self):
        self.segments += 1

    def start_segment(self, segment_id=None):
        self._segment_open = True


class FakeWS:
    """Scripted MiniMax bidi server: replies per client event."""

    def __init__(self):
        self.inbox = asyncio.Queue()
        self.sent = []
        self.closed = False
        self.audio_hex = 'aabb'

    async def send(self, data):
        payload = json.loads(data)
        self.sent.append(payload)
        ev = payload.get('event')
        if ev == 'task_start':
            await self.inbox.put(json.dumps({'event': 'task_started'}))
        elif ev == 'task_continue':
            if self.audio_hex:
                await self.inbox.put(json.dumps(
                    {'event': 'task_continued', 'data': {'audio': self.audio_hex}}))
        elif ev == 'task_flush':
            await self.inbox.put(json.dumps({'event': 'task_flushed'}))
        elif ev == 'task_cancel':
            await self.inbox.put(json.dumps({'event': 'task_canceled'}))
        elif ev == 'task_finish':
            await self.inbox.put(json.dumps({'event': 'task_finished'}))

    async def recv(self):
        return await self.inbox.get()

    async def close(self):
        self.closed = True

    def events(self, name):
        return [m['event'] for m in self.sent if m.get('event') == name]


class InputCh:
    def __init__(self, items):
        self.items = list(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.items:
            raise StopAsyncIteration
        return self.items.pop(0)


async def run_duplex(engine, ws, texts):
    emitter = FakeEmitter()
    stream = MinimaxDuplex.__new__(MinimaxDuplex)
    stream._tts = engine
    stream._input_ch = InputCh(texts)
    stream._FlushSentinel = type('FlushSentinel', (), {})
    stream._mark_started = mock.Mock()

    connects = []

    async def fake_connect(url, headers, timeout, close_timeout=0.5):
        connects.append(1)
        return ws

    with mock.patch('minimax_tts._connect', fake_connect):
        await asyncio.wait_for(stream._run(emitter), timeout=12)
    return emitter, len(connects)


class SharedSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_connection_across_turns_no_finish_until_close(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()
        emitter1, connects1 = await run_duplex(engine, ws, ['第一轮'])
        emitter2, connects2 = await run_duplex(engine, ws, ['第二轮'])
        self.assertEqual(connects1, 1)
        self.assertEqual(connects2, 0)  # shared session reused, no reconnect
        self.assertEqual(len(ws.events('task_start')), 1)
        self.assertEqual(len(ws.events('task_continue')), 2)
        self.assertEqual(len(ws.events('task_flush')), 2)
        self.assertEqual(len(ws.events('task_finish')), 0)
        self.assertFalse(ws.closed)
        self.assertEqual(emitter1.frames, [bytes.fromhex('aabb')])
        self.assertEqual(emitter2.frames, [bytes.fromhex('aabb')])
        # teardown: aclose is the only thing that ends the session
        await engine.aclose()
        self.assertEqual(len(ws.events('task_finish')), 1)
        await asyncio.sleep(0.05)  # background close completes on a later tick
        self.assertTrue(ws.closed)

    async def test_start_payload_baseline_speed_pcm16k(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()
        await run_duplex(engine, ws, ['你好'])
        start = ws.sent[0]
        self.assertEqual(start['event'], 'task_start')
        self.assertEqual(start['model'], 'speech-2.8-hd')
        self.assertEqual(start['voice_setting']['speed'], 1.0)
        self.assertEqual(start['audio_setting'],
                         {'sample_rate': 16000, 'format': 'pcm', 'channel': 1})
        self.assertEqual(start['language_boost'], 'auto')

    async def test_backpressure_2205_is_soft(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()

        original_send = ws.send

        async def send(data):
            payload = json.loads(data)
            if payload.get('event') == 'task_continue' and not ws.sent:
                await ws.inbox.put(json.dumps(
                    {'base_resp': {'status_code': 2205, 'status_msg': 'backpressure'}}))
            await original_send(data)

        ws.send = send
        emitter, _ = await run_duplex(engine, ws, ['继续'])
        self.assertEqual(emitter.frames, [bytes.fromhex('aabb')])

    async def test_rate_limit_1002_backs_off_and_resends_same_session(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()
        # First task_continue gets 1002; the resent one goes through.
        original_send = ws.send
        state = {'first_continue': True}

        async def send(data):
            payload = json.loads(data)
            if payload.get('event') == 'task_continue' and state['first_continue']:
                state['first_continue'] = False
                await ws.inbox.put(json.dumps(
                    {'base_resp': {'status_code': 1002, 'status_msg': 'rate limit exceeded(RPM)'}}))
                return
            await original_send(data)

        ws.send = send
        emitter, _ = await run_duplex(engine, ws, ['第一句'])
        # Same session survived: the rejected first send never reached the
        # scripted server; the resend did and produced audio.
        self.assertEqual(len(ws.events('task_start')), 1)
        self.assertEqual(len(ws.events('task_continue')), 1)
        self.assertEqual(len(ws.events('task_finish')), 0)
        self.assertFalse(ws.closed)
        self.assertEqual(emitter.frames, [bytes.fromhex('aabb')])

    async def test_sentence_batching_reduces_continue_events(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()
        # Many small tokens: batching must fold them into few continues.
        tokens = ['您好', '，', '我是', '采购方的', '小禾', '。', '想了解', '滚筒筛', '，',
                  '选型', '有建议', '吗', '？']
        emitter, _ = await run_duplex(engine, ws, tokens)
        continues = len(ws.events('task_continue'))
        self.assertLessEqual(continues, 3)
        joined = ''.join(m.get('text', '') for m in ws.sent if m.get('event') == 'task_continue')
        self.assertIn('小禾', joined)
        self.assertIn('滚筒筛', joined)
        # The scripted server emits one audio block per accepted continue.
        self.assertEqual(emitter.frames, [bytes.fromhex('aabb')] * continues)

    async def test_barge_in_cancels_without_killing_session(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()
        emitter, _ = await run_duplex(engine, ws, ['一句话'])
        # Simulate SDK barge-in path: cancel the shared session directly.
        await engine._session.cancel()
        self.assertEqual(len(ws.events('task_cancel')), 1)
        self.assertEqual(len(ws.events('task_finish')), 0)
        self.assertFalse(ws.closed)

    async def test_server_close_at_flush_recovers_and_resends_tail(self):
        engine = MinimaxTTS(key='test-key')
        ws1 = FakeWS()
        ws2 = FakeWS()
        # ws1 accepts text but dies (code 1000) at flush time; reconnect lands
        # on ws2, the tail chunk is resent there and flushed.
        closes = {'at_flush': True}

        async def dying_send(data):
            payload = json.loads(data)
            if payload.get('event') == 'task_flush' and closes['at_flush']:
                closes['at_flush'] = False
                raise websockets.exceptions.ConnectionClosedOK(1000, 'server closed')
            await ws1.raw_send(data)

        ws1.raw_send = ws1.send
        ws1.send = dying_send

        async def fake_connect(url, headers, timeout, close_timeout=0.5):
            return ws2

        emitter = FakeEmitter()
        stream = MinimaxDuplex.__new__(MinimaxDuplex)
        stream._tts = engine
        stream._input_ch = InputCh(['第一句，', '后面这段是尾块。'])
        stream._FlushSentinel = type('FlushSentinel', (), {})
        stream._mark_started = mock.Mock()
        with mock.patch('minimax_tts._connect', fake_connect):
            await asyncio.wait_for(stream._run(emitter), timeout=12)
        # ws2 got the reopened session: start, resent tail, flush.
        self.assertEqual(len(ws2.events('task_start')), 1)
        self.assertEqual(len(ws2.events('task_continue')), 1)
        self.assertEqual(len(ws2.events('task_flush')), 1)
        self.assertIn('尾块', next(m for m in ws2.sent if m.get('event') == 'task_continue')['text'])
        self.assertEqual(emitter.frames, [bytes.fromhex('aabb')])

    async def test_audit_payloads_never_contain_text(self):
        events = []
        engine = MinimaxTTS(key='test-key', audit=lambda k, payload=None: events.append((k, payload)))
        ws = FakeWS()
        await run_duplex(engine, ws, ['这段话不应出现在审计里'])
        names = [name for name, _ in events]
        self.assertIn('tts_connect_ms', names)
        self.assertIn('tts_stream_done', names)
        for _, fields in events:
            self.assertNotIn('这段话不应出现在审计里', json.dumps(fields or {}))

    async def test_debounce_mode_coalesces_tokens_few_events(self):
        os.environ['MINIMAX_TTS_SEND_MODE'] = 'debounce'
        os.environ['MINIMAX_TTS_DEBOUNCE_MS'] = '400'
        try:
            engine = MinimaxTTS(key='test-key')
            ws = FakeWS()
            emitter, _ = await run_duplex(engine, ws, ['呃', '这个', '型号', '的话，',
                                                       '我们', '推荐', '标准', '配置。'])
            continues = len(ws.events('task_continue'))
            # Debounce must coalesce many tokens into a few events (RPM goal),
            # and the reply text must arrive complete, in order.
            self.assertLessEqual(continues, 4)
            joined = ''.join(m.get('text', '') for m in ws.sent
                             if m.get('event') == 'task_continue')
            self.assertIn('型号', joined)
            self.assertIn('标准配置', joined)
            self.assertEqual(emitter.segments, 1)
        finally:
            os.environ['MINIMAX_TTS_SEND_MODE'] = 'sentence'

    async def test_throttle_mode_bounds_event_rate(self):
        os.environ['MINIMAX_TTS_SEND_MODE'] = 'throttle'
        os.environ['MINIMAX_TTS_THROTTLE_MS'] = '300'
        os.environ['MINIMAX_TTS_MAX_PENDING_CHARS'] = '30'
        try:
            engine = MinimaxTTS(key='test-key')
            ws = FakeWS()
            emitter, _ = await run_duplex(engine, ws, ['好', '的', '，', '那', '交期',
                                                       '呢', '？', '大', '概', '多',
                                                       '少', '天', '能', '到', '？'])
            continues = len(ws.events('task_continue'))
            # Throttle paces emission; events stay well under token count.
            self.assertLessEqual(continues, 5)
            joined = ''.join(m.get('text', '') for m in ws.sent
                             if m.get('event') == 'task_continue')
            self.assertIn('交期', joined)
        finally:
            os.environ['MINIMAX_TTS_SEND_MODE'] = 'sentence'
            os.environ.pop('MINIMAX_TTS_MAX_PENDING_CHARS', None)

    async def test_speed_env_clamped(self):
        os.environ['MINIMAX_TTS_SPEED'] = '1.2'
        try:
            self.assertEqual(MinimaxTTS(key='k').speech_rate, 1.2)
        finally:
            os.environ['MINIMAX_TTS_SPEED'] = '1.0'
        self.assertEqual(MinimaxTTS(key='k').speech_rate, 1.0)
        os.environ['MINIMAX_TTS_SPEED'] = '9'
        try:
            self.assertEqual(MinimaxTTS(key='k').speech_rate, 2.0)
        finally:
            os.environ['MINIMAX_TTS_SPEED'] = '1.0'

    async def test_split_tokens_gpu_models_spoken_normalized(self):
        engine = MinimaxTTS(key='test-key')
        ws = FakeWS()
        tokens = ['我们想租几台带 ', '40', '70 和 ', 'RTX ', '4090', ' 以及 ', '3090 的，能做吗？']
        await run_duplex(engine, ws, tokens)
        joined = ''.join(m.get('text', '') for m in ws.sent if m.get('event') == 'task_continue')
        self.assertIn('四零七零', joined)
        self.assertIn('四零九零', joined)
        self.assertIn('三零九零', joined)
        self.assertNotIn('4070', joined)
        self.assertNotIn('4090', joined)
        self.assertNotIn('3090', joined)
        self.assertNotIn('RTX', joined)


if __name__ == '__main__':
    unittest.main()
