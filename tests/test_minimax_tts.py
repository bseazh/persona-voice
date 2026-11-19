"""MiniMax bidi streaming TTS transport tests (fake WebSocket server)."""
import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services' / 'agent'))
os.environ['MINIMAX_API_KEY'] = os.environ.get('MINIMAX_API_KEY', 'test-key')
os.environ['MINIMAX_TTS_SPEED'] = '1.0'
from minimax_tts import MinimaxTTS, MinimaxDuplex  # noqa: E402


class FakeEmitter:
    def __init__(self):
        self.frames = []
        self.initialized = None
        self.segments = 0
        self._segment_open = False

    def initialize(self, **kwargs):
        self.initialized = kwargs
        self._segment_open = not kwargs.get("stream")

    def push(self, frame):
        if not self._segment_open:
            raise RuntimeError("start_segment() must be called before pushing audio data")
        self.frames.append(frame)

    def end_segment(self):
        self.segments += 1

    def start_segment(self, segment_id=None):
        self._segment_open = True


class FakeWS:
    """Scripted server: echoes scripted replies per client message."""

    def __init__(self, script):
        self.script = list(script)
        self.sent = []
        self.closed = False

    async def send(self, data):
        payload = json.loads(data)
        self.sent.append(payload)
        for step in self.script:
            event = step.get('on')
            if event is None or (self.sent and self.sent[-1].get('event') == event):
                self.script.remove(step)
                for reply in step.get('replies', []):
                    asyncio.get_event_loop().create_task(self._deliver(reply))
                break

    async def _deliver(self, reply):
        await asyncio.sleep(0.01)
        await self.handler(reply)

    async def recv(self):
        item = await self.inbox.get()
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        self.closed = True

    def handler(self, reply):
        raise NotImplementedError


async def run_duplex(engine, ws, texts):
    """Drive a MinimaxDuplex against a fake WS without livekit transport glue."""
    emitter = FakeEmitter()

    class InputCh:
        def __init__(self, items):
            self.items = list(items)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.items:
                raise StopAsyncIteration
            return self.items.pop(0)

    stream = MinimaxDuplex.__new__(MinimaxDuplex)
    stream._tts = engine
    stream._input_ch = InputCh(texts)
    stream._FlushSentinel = type('FlushSentinel', (), {})
    stream._mark_started = mock.Mock()

    async def fake_connect(url, headers, timeout, close_timeout=0.5):
        return ws

    with mock.patch('minimax_tts._connect', fake_connect):
        task = asyncio.create_task(stream._run(emitter))
        await asyncio.wait_for(task, timeout=5)
    return emitter


def make_engine(audit=None):
    engine = MinimaxTTS(key='test-key', audit=audit)
    return engine


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    def _server(self, audio_hex='00ff'):
        async def handler(reply, inbox):
            await inbox.put(json.dumps(reply))
        return handler

    async def test_task_start_payload_baseline_speed_and_pcm16k(self):
        inbox = asyncio.Queue()

        class Server(FakeWS):
            async def handler(self, reply):
                await inbox.put(json.dumps(reply))

        server = Server([
            {'on': 'task_start', 'replies': [
                {'event': 'task_started'},
                {'event': 'task_continued', 'data': {'audio': 'aabb'}},
                {'event': 'task_finished'},
            ]},
        ])
        server.inbox = inbox
        engine = make_engine()
        await run_duplex(engine, server, ['你好'])
        start = next(m for m in server.sent if m['event'] == 'task_start')
        self.assertEqual(start['model'], 'speech-2.8-hd')
        self.assertEqual(start['voice_setting']['speed'], 1.0)
        self.assertEqual(start['audio_setting'], {'sample_rate': 16000, 'format': 'pcm', 'channel': 1})
        self.assertEqual(start['language_boost'], 'auto')
        self.assertTrue(any(m['event'] == 'task_continue' for m in server.sent))
        self.assertTrue(any(m['event'] == 'task_finish' for m in server.sent))
        await asyncio.sleep(0.05)  # background close completes on a later tick
        self.assertTrue(server.closed)

    async def test_hex_audio_pushed_and_flush_sentinel(self):
        inbox = asyncio.Queue()

        class Server(FakeWS):
            async def handler(self, reply):
                await inbox.put(json.dumps(reply))

        server = Server([
            {'on': 'task_start', 'replies': [
                {'event': 'task_started'},
                {'event': 'task_continued', 'data': {'audio': 'deadbeef'}},
                {'event': 'task_flushed'},
                {'event': 'task_continued', 'data': {'audio': 'cafe'}},
                {'event': 'task_finished'},
            ]},
        ])
        server.inbox = inbox
        emitter = await run_duplex(make_engine(), server, ['第一句', None, '第二句'])
        self.assertEqual(emitter.frames, [bytes.fromhex('deadbeef'), bytes.fromhex('cafe')])
        self.assertEqual(emitter.segments, 1)

    async def test_backpressure_2205_is_soft(self):
        inbox = asyncio.Queue()

        class Server(FakeWS):
            async def handler(self, reply):
                await inbox.put(json.dumps(reply))

        server = Server([
            {'on': 'task_start', 'replies': [
                {'event': 'task_started'},
                {'base_resp': {'status_code': 2205, 'status_msg': 'backpressure'}},
                {'event': 'task_continued', 'data': {'audio': 'aa'}},
                {'event': 'task_finished'},
            ]},
        ])
        server.inbox = inbox
        emitter = await run_duplex(make_engine(), server, ['继续'])
        self.assertEqual(emitter.frames, [b'\xaa'])

    async def test_error_status_fails_stream(self):
        inbox = asyncio.Queue()

        class Server(FakeWS):
            async def handler(self, reply):
                await inbox.put(json.dumps(reply))

        server = Server([
            {'on': 'task_start', 'replies': [
                {'event': 'task_started'},
                {'base_resp': {'status_code': 2001, 'status_msg': 'bad voice'}},
                {'event': 'task_finished'},
            ]},
        ])
        server.inbox = inbox
        with self.assertRaises(Exception):
            await run_duplex(make_engine(), server, ['你好'])

    async def test_audit_events_no_text(self):
        events = []
        inbox = asyncio.Queue()

        class Server(FakeWS):
            async def handler(self, reply):
                await inbox.put(json.dumps(reply))

        server = Server([
            {'on': 'task_start', 'replies': [
                {'event': 'task_started'},
                {'event': 'task_continued', 'data': {'audio': 'aa00'}},
                {'event': 'task_finished'},
            ]},
        ])
        server.inbox = inbox

        def audit(action, **fields):
            events.append((action, fields))

        await run_duplex(make_engine(audit=audit), server, ['你好'])
        names = [name for name, _ in events]
        self.assertIn('tts_connect_ms', names)
        self.assertIn('tts_stream_done', names)
        for _, fields in events:
            blob = json.dumps(fields)
            self.assertNotIn('你好', blob)  # red line: no transcript in audit payloads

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


if __name__ == '__main__':
    unittest.main()
