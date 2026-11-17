"""Feasibility probe for the MiniMax Realtime (S2S) and bidi T2A WebSocket APIs.

Reads MINIMAX_API_KEY from the environment; never embeds or prints the key.
Writes evidence to BigApple输出/minimax-feasibility/ and audio samples next to it.
"""
import argparse, asyncio, base64, json, os, struct, time, wave
from pathlib import Path
import aiohttp

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'BigApple输出' / 'minimax-feasibility'
REALTIME_URL = 'wss://api.minimax.chat/ws/v1/realtime?model=abab6.5s-chat'
BIDI_URL = 'wss://api.minimax.chat/ws/v1/t2a_v2_bidi'
VOICE = os.getenv('MINIMAX_VOICE', 'female-yujie')
SPEED = float(os.getenv('MINIMAX_SPEED', '1.2'))
PERSONA = ('你是采购方的AI助手小禾，代表采购方沟通滚筒筛设备采购，回答简短口语化，'
           f'说话语速比正常快约{int((SPEED-1)*100)}%。')


async def realtime_turn(ws, user_text=None, user_pcm=None, collect_ms=None):
    """One streamed turn; returns (first_audio_s, pcm_bytes, events, usage)."""
    events, pcm, usage = [], bytearray(), {}
    first_audio_at = None
    started = time.monotonic()
    if user_text:
        await ws.send_json({'type': 'conversation.item.create', 'item': {
            'type': 'message', 'status': 'completed', 'role': 'user',
            'content': [{'type': 'input_text', 'text': user_text}]}})
    if user_pcm:
        await ws.send_json({'type': 'conversation.item.create', 'item': {
            'type': 'message', 'status': 'completed', 'role': 'user',
            'content': [{'type': 'input_audio', 'audio': base64.b64encode(user_pcm).decode()}]}})
    await ws.send_json({'type': 'response.create'})
    deadline = started + (collect_ms / 1000 if collect_ms else 25)
    while time.monotonic() < deadline:
        try:
            raw = await asyncio.wait_for(ws.receive(), timeout=2)
        except asyncio.TimeoutError:
            if usage or events:
                break
            continue
        if raw.type != aiohttp.WSMsgType.TEXT:
            break
        e = json.loads(raw.data)
        events.append({'type': e.get('type'), 'keys': sorted(e.keys())})
        if e['type'] == 'response.done':
            usage = e.get('response', {}).get('usage', {}) or {}
            break
        audio = None
        for k in ('delta', 'audio', 'audio_data'):
            v = e.get(k)
            if isinstance(v, str) and len(v) > 200:
                audio = v
        audio = audio or (e.get('response', {}) or {}).get('audio')
        if isinstance(audio, str) and len(audio) > 200:
            pcm.extend(base64.b64decode(audio))
            if first_audio_at is None:
                first_audio_at = time.monotonic() - started
            if collect_ms and (time.monotonic() - started) * 1000 >= collect_ms:
                break
    return (first_audio_at, bytes(pcm), events, usage)


async def realtime_probe(key, input_wav):
    timeout = aiohttp.ClientTimeout(total=90)
    results = {}
    async with aiohttp.ClientSession(timeout=timeout) as http:
        async with http.ws_connect(REALTIME_URL, headers={'Authorization': 'Bearer ' + key}) as ws:
            session = {'modalities': ['text', 'audio'], 'instructions': PERSONA,
                       'voice': VOICE, 'input_audio_format': 'pcm16',
                       'output_audio_format': 'pcm16', 'temperature': 0.8,
                       'speed': SPEED}
            await ws.send_json({'type': 'session.update', 'session': session})
            acked = None
            for _ in range(5):
                raw = await ws.receive()
                e = json.loads(raw.data) if raw.type == aiohttp.WSMsgType.TEXT else {}
                if e.get('type') in ('session.updated', 'error'):
                    acked = e
                    break
            results['session_ack'] = (acked or {}).get('type')
            results['session_effective'] = (acked or {}).get('session') or {}
            results['speed_accepted'] = 'speed' in json.dumps(results['session_effective'])
            results['error'] = (acked or {}).get('error')

            fa, pcm, events, usage = await realtime_turn(
                ws, user_text='你好，请用一句话介绍你们的滚筒筛。')
            results['text_turn'] = {'first_audio_s': round(fa or -1, 2),
                                    'audio_bytes': len(pcm),
                                    'audio_seconds': round(len(pcm) / 2 / 24000, 2),
                                    'usage': usage,
                                    'event_types': [e['type'] for e in events][:14]}
            with wave.open(str(OUT / 'minimax-text-turn.wav'), 'wb') as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
                w.writeframes(pcm)

            if input_wav:
                with wave.open(str(input_wav), 'rb') as w:
                    in_pcm = w.readframes(w.getnframes())
                fa2, pcm2, events2, usage2 = await realtime_turn(ws, user_pcm=in_pcm)
                results['audio_turn'] = {'first_audio_s': round(fa2 or -1, 2),
                                         'audio_bytes': len(pcm2),
                                         'audio_seconds': round(len(pcm2) / 2 / 24000, 2),
                                         'usage': usage2,
                                         'event_types': [e['type'] for e in events2][:14]}
                with wave.open(str(OUT / 'minimax-audio-turn.wav'), 'wb') as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
                    w.writeframes(pcm2)
    return results


async def bidi_t2a_probe(key, text):
    """Hard speed control lives here: t2a_v2_bidi accepts speed in task_start."""
    timeout = aiohttp.ClientTimeout(total=60)
    pcm = bytearray()
    async with aiohttp.ClientSession(timeout=timeout) as http:
        async with http.ws_connect(BIDI_URL, headers={'Authorization': 'Bearer ' + key}) as ws:
            await ws.send_json({'type': 'task_start', 'model': 'speech-02-hd-turbo',
                                'voice_setting': {'voice_id': VOICE, 'speed': SPEED},
                                'audio_setting': {'sample_rate': 24000, 'format': 'pcm'}})
            await ws.send_json({'type': 'task_continue', 'text': text})
            await ws.send_json({'type': 'task_finish'})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.receive(), timeout=3)
                except asyncio.TimeoutError:
                    break
                if raw.type != aiohttp.WSMsgType.TEXT:
                    break
                e = json.loads(raw.data)
                if e.get('type') in ('task_continued', 'task_finished'):
                    d = e.get('data') or {}
                    a = d.get('audio')
                    if isinstance(a, str):
                        pcm.extend(base64.b64decode(a))
                if e.get('type') == 'task_finished':
                    break
    return {'audio_bytes': len(pcm), 'audio_seconds': round(len(pcm) / 2 / 24000, 2)}


async def main():
    key = os.environ.get('MINIMAX_API_KEY', '')
    if not key:
        raise SystemExit('MINIMAX_API_KEY is required')
    OUT.mkdir(parents=True, exist_ok=True)
    results = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'voice': VOICE, 'speed': SPEED}
    results['realtime'] = await realtime_probe(key, input_wav=OUT / 'minimax-text-turn.wav'
                                               if (OUT / 'minimax-text-turn.wav').exists() else None)
    try:
        results['bidi_t2a'] = await bidi_t2a_probe(
            key, '您好，我是采购方的AI助手小禾，这款筛筒长度六点四五米，直径一点九四米。')
    except Exception as e:
        results['bidi_t2a'] = {'error': type(e).__name__ + ': ' + str(e)[:120]}
    (OUT / 'probe-result.json').write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    asyncio.run(main())
