"""Pre-rendered opening audio cache (M9-G task 3): disk hit / render / fallback / audit.

Transport is faked (no MiniMax connection); the SDK frame contract is exercised
through the real ``rtc.AudioFrame`` objects.
"""
import asyncio
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services' / 'agent'))

import opening_audio  # noqa: E402
from minimax_tts import MinimaxTTS  # noqa: E402
from opening_audio import OpeningAudio, load_wav, pcm_to_frames, save_wav, wav_path  # noqa: E402

# 环境注入挪到运行期：import 期改 os.environ 会泄漏到同进程 discover 的其他模块。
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

PCM_10_FRAMES = b'\x01\x00' * 4800  # 4800 samples @24k = 0.2s = 10 × 20ms frames


class FakeSession:
    """Stands in for SharedSession: one isolated session, fixed PCM per render."""

    def __init__(self, engine, pcm=PCM_10_FRAMES, delay=0.0):
        self.pcm, self.delay, self.finished, self.text, self.sink = pcm, delay, False, None, None

    async def ensure(self):
        if self.delay:
            await asyncio.sleep(self.delay)

    def set_sink(self, sink):
        self.sink = sink

    async def continue_text(self, text):
        self.text = text
        self.sink.push(self.pcm)

    async def flush(self):
        pass

    async def finish(self):
        self.finished = True


class OpeningAudioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            'OPENING_AUDIO_CACHE_DIR': self.tmp.name, 'OPENING_AUDIO_CACHE': '1',
            # scoped (not module-level) so sibling suites keep their own env expectations
            'MINIMAX_TTS_SAMPLE_RATE': '24000',
        })
        self.env.start()
        self.engine = MinimaxTTS(key='test-key')

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    async def test_disk_hit_needs_no_tts_connection(self):
        opening = OpeningAudio(self.engine, '带 4070 和 4090 的')
        save_wav(wav_path(opening._key), PCM_10_FRAMES, 24000)
        with mock.patch.object(opening_audio, 'SharedSession',
                               side_effect=AssertionError('cache hit must not open a TTS session')):
            opening.start()
            frames = await opening.frames(timeout=0)
        self.assertIsNotNone(frames)
        self.assertEqual(opening.source, 'disk')
        self.assertEqual(len([f async for f in frames]), 10)

    async def test_render_on_miss_then_cached_for_next_call(self):
        fake = FakeSession(self.engine)
        text = '我们想租几台带 4070 和 4090 的'
        with mock.patch.object(opening_audio, 'SharedSession', lambda engine: fake):
            first = OpeningAudio(self.engine, text)
            first.start()
            frames = await first.frames(timeout=2)
        self.assertIsNotNone(frames)
        self.assertEqual(first.source, 'rendered')
        self.assertTrue(fake.finished, 'isolated session must be closed (task_finish)')
        # Rendering uses the TTS spoken form — the cached WAV already says 四零七零.
        self.assertIn('四零七零', fake.text)
        self.assertIn('四零九零', fake.text)
        self.assertNotIn('4070', fake.text)
        self.assertTrue(wav_path(first._key).exists())

        second = OpeningAudio(self.engine, text)
        self.assertEqual(second._key, first._key, 'same text + voice params → same cache entry')
        second.start()
        self.assertEqual(second.source, None, 'not loaded before the task runs')
        self.assertIsNotNone(await second.frames(timeout=1))
        self.assertEqual(second.source, 'disk')

    async def test_timeout_falls_back_but_render_keeps_filling_cache(self):
        fake = FakeSession(self.engine, delay=0.3)
        events = []
        with mock.patch.object(opening_audio, 'SharedSession', lambda engine: fake):
            opening = OpeningAudio(self.engine, '你好', audit=lambda name, payload: events.append((name, payload)))
            opening.start()
            self.assertIsNone(await opening.frames(timeout=0.05), 'not ready in time → live TTS fallback')
            self.assertFalse(fake.finished, 'render must be shielded, not cancelled, by the timeout')
            await opening._task
        self.assertTrue(wav_path(opening._key).exists(), 'late render still fills the disk cache')
        self.assertEqual(opening.source, 'rendered')
        self.assertEqual([name for name, _ in events], ['opening_audio'])
        self.assertNotIn('text', events[0][1], 'audit payload must never carry transcript text')
        self.assertEqual(events[0][1]['duration_s'], 0.2)

    async def test_render_failure_is_reported_and_never_raises(self):
        class Boom:
            def __init__(self, engine):
                pass

            async def ensure(self):
                raise RuntimeError('boom')

            async def finish(self):
                pass

        events = []
        with mock.patch.object(opening_audio, 'SharedSession', Boom):
            opening = OpeningAudio(self.engine, '你好', audit=lambda name, payload: events.append((name, payload)))
            opening.start()
            self.assertIsNone(await opening.frames(timeout=1))
        self.assertEqual(opening.source, 'failed')
        self.assertEqual(events[0][1]['error_type'], 'RuntimeError')

    def test_frames_are_20ms_mono_at_engine_rate(self):
        frames = pcm_to_frames(b'\x00\x01' * 1000, 24000)
        self.assertEqual([f.samples_per_channel for f in frames], [480, 480, 40])
        self.assertTrue(all(f.sample_rate == 24000 and f.num_channels == 1 for f in frames))
        self.assertEqual(sum(len(bytes(f.data)) for f in frames), 2000)

    def test_cache_key_tracks_voice_speed_and_text(self):
        base = OpeningAudio(self.engine, '你好 4070')
        self.assertNotEqual(base._key, OpeningAudio(self.engine, '你好 4090')._key)
        self.assertEqual(base._key, OpeningAudio(self.engine, '你好 4070')._key)
        self.engine.speech_rate = 1.2
        self.assertNotEqual(base._key, OpeningAudio(self.engine, '你好 4070')._key,
                            'MINIMAX_TTS_SPEED change must invalidate the cache')

    def test_wrong_format_wav_is_ignored(self):
        path = Path(self.tmp.name) / 'x.wav'
        with wave.open(str(path), 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            out.writeframes(PCM_10_FRAMES)
        self.assertIsNone(load_wav(path, 24000))
        self.assertIsNone(load_wav(Path(self.tmp.name) / 'missing.wav', 24000))

    def test_disabled_via_env(self):
        os.environ['OPENING_AUDIO_CACHE'] = '0'
        opening = OpeningAudio(self.engine, '你好')
        opening.start()
        self.assertFalse(opening.enabled)
        self.assertIsNone(asyncio.run(opening.frames()))
        self.assertIsNone(opening._task, 'disabled → no background task')


if __name__ == '__main__':
    unittest.main()
