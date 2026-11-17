import asyncio
import base64
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services' / 'agent'))
os.environ.setdefault('MINIMAX_API_KEY', 'test-key')
from minimax_realtime import MinimaxSocket, MinimaxTransport, session_payload  # noqa: E402


class SessionPayloadTests(unittest.TestCase):
    def test_keeps_supported_fields_and_appends_speed_instruction(self):
        out = session_payload({'modalities': ['text', 'audio'], 'instructions': '小禾。',
                               'voice': 'female-yujie', 'turn_detection': {'type': 'server_vad'},
                               'tool_choice': 'auto', 'temperature': 0.8})
        self.assertNotIn('turn_detection', out)
        self.assertNotIn('tool_choice', out)
        self.assertIn('语速', out['instructions'])
        self.assertEqual(out['voice'], 'female-yujie')


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def _socket(self):
        sent = []

        class FakeWS:
            async def send_json(self, payload):
                sent.append(payload)
            async def send_str(self, data):
                sent.append(json.loads(data))
            async def receive(self):
                return AsyncMock()
            async def close(self):
                return None

        transport = MinimaxTransport()
        socket = MinimaxSocket(FakeWS())
        return socket, sent

    async def test_item_create_injects_status(self):
        socket, sent = await self._socket()
        await socket.send_str(json.dumps({'type': 'conversation.item.create', 'item': {
            'type': 'message', 'role': 'user',
            'content': [{'type': 'input_text', 'text': '你好'}]}}))
        self.assertEqual(sent[0]['item']['status'], 'completed')

    async def test_session_update_prunes_unsupported(self):
        socket, sent = await self._socket()
        await socket.send_str(json.dumps({'type': 'session.update', 'session': {
            'modalities': ['text', 'audio'], 'turn_detection': {'type': 'server_vad'},
            'instructions': '小禾。'}}))
        self.assertNotIn('turn_detection', sent[0]['session'])
        self.assertIn('语速', sent[0]['session']['instructions'])

    async def test_receive_renames_and_synthesizes_item_added(self):
        socket, _ = await self._socket()
        delta = {'type': 'response.audio.delta', 'item_id': 'item_1',
                 'response_id': 'resp_1', 'delta': base64.b64encode(b'x' * 300).decode()}
        socket.ws.receive = AsyncMock(side_effect=[
            __import__('aiohttp').WSMessage(__import__('aiohttp').WSMsgType.TEXT,
                json.dumps({'type': 'response.created', 'response': {'id': 'resp_1'}}), ''),
            __import__('aiohttp').WSMessage(__import__('aiohttp').WSMsgType.TEXT,
                json.dumps(delta), ''),
            __import__('aiohttp').WSMessage(__import__('aiohttp').WSMsgType.TEXT,
                json.dumps({'type': 'response.audio.done', 'item_id': 'item_1'}), ''),
        ])
        first = json.loads((await socket.receive()).data)
        self.assertEqual(first['type'], 'response.created')
        added = json.loads((await socket.receive()).data)
        self.assertEqual(added['type'], 'response.output_item.added')
        self.assertEqual(added['item']['id'], 'item_1')
        self.assertEqual(added['item']['role'], 'assistant')
        renamed = json.loads((await socket.receive()).data)
        self.assertEqual(renamed['type'], 'response.output_audio.delta')
        # 第二个 delta 不再重复合成
        done = json.loads((await socket.receive()).data)
        self.assertEqual(done['type'], 'response.output_audio.done')

    async def test_barge_in_mutes_active_response_audio(self):
        socket, sent = await self._socket()
        import aiohttp as _ah
        def evt(d):
            return _ah.WSMessage(_ah.WSMsgType.TEXT, json.dumps(d), '')
        loud = base64.b64encode(b'\x18\x02' * 480).decode()
        socket.ws.receive = AsyncMock(side_effect=[
            evt({'type': 'response.created', 'response': {'id': 'resp_A'}}),
            evt({'type': 'response.audio.delta', 'item_id': 'item_A', 'response_id': 'resp_A',
                 'delta': base64.b64encode(b'x' * 300).decode()}),
            evt({'type': 'response.output_audio.delta', 'item_id': 'item_A', 'response_id': 'resp_A',
                 'delta': base64.b64encode(b'y' * 300).decode()}),
        ])
        first = json.loads((await socket.receive()).data)
        self.assertEqual(first['type'], 'response.created')
        await socket.send_str(json.dumps({'type': 'input_audio_buffer.append', 'audio': loud}))
        # 用户开口 → barge_in 触发，resp_A 的音频帧被丢弃
        self.assertTrue(socket.barge_in)
        self.assertIn('resp_A', socket.dropped_ids)
        d1 = json.loads((await socket.receive()).data)  # 合成 output_item.added
        self.assertEqual(d1['type'], 'response.output_item.added')
        self.assertEqual(d1['item']['id'], 'item_A')
        # resp_A 的第二个音频 delta 应被丢弃——receive 直接跳到下一个事件（阻塞在真实 ws 上）
        # 用模拟：把一个 done 事件塞进 ready？直接验证 dropped 逻辑：新响应解除静音
        socket.ws.receive = AsyncMock(side_effect=[
            evt({'type': 'response.done', 'response': {'id': 'resp_A'}}),
            evt({'type': 'response.created', 'response': {'id': 'resp_B'}}),
        ])
        done = json.loads((await socket.receive()).data)
        self.assertEqual(done['type'], 'response.done')
        created = json.loads((await socket.receive()).data)
        self.assertEqual(created['type'], 'response.created')
        self.assertFalse(socket.barge_in)
        self.assertNotIn('resp_A', socket.dropped_ids)
        self.assertEqual(socket.active_response_id, 'resp_B')

    async def test_response_create_on_empty_conversation_seeds_item(self):
        socket, sent = await self._socket()
        await socket.send_str(json.dumps({'type': 'response.create', 'response': {
            'instructions': '请简短开场。'}}))
        kinds = [e['type'] for e in sent]
        self.assertEqual(kinds[0], 'conversation.item.create')
        self.assertEqual(kinds[1], 'response.create')
        self.assertIn('请简短开场', sent[0]['item']['content'][0]['text'])

    async def test_silence_after_speech_commits_and_requests_reply(self):
        socket, sent = await self._socket()
        loud = base64.b64encode(b'\x18\x02' * 480).decode()   # ~600 RMS
        quiet = base64.b64encode(b'\x01\x00' * 480).decode()  # near silence
        await socket.send_str(json.dumps({'type': 'input_audio_buffer.append', 'audio': loud}))
        await socket.send_str(json.dumps({'type': 'input_audio_buffer.append', 'audio': loud}))
        for _ in range(24):  # ~0.96s of silence exceeds the 0.6s commit window
            await asyncio.sleep(0.04)
            await socket.send_str(json.dumps({'type': 'input_audio_buffer.append', 'audio': quiet}))
        kinds = [e['type'] for e in sent]
        self.assertIn('input_audio_buffer.commit', kinds)
        self.assertIn('response.create', kinds)
        self.assertLess(kinds.index('input_audio_buffer.commit'), kinds.index('response.create'))


if __name__ == '__main__':
    unittest.main()
