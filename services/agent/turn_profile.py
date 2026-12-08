"""Versioned local endpointing profiles; never manufacture ASR final transcripts."""
import os

PROFILES = {
    'baseline': {'vad_silence': 0.45, 'endpoint_min': 0.40, 'endpoint_max': 1.8,
                 'interruption_min': 0.40},
    'local-fast-v1': {'vad_silence': 0.35, 'endpoint_min': 0.30, 'endpoint_max': 1.5,
                      'interruption_min': 0.35},
    'phone-fast-v1': {'vad_silence': 0.30, 'endpoint_min': 0.25, 'endpoint_max': 1.2,
                      'interruption_min': 0.40},
    # Disfluent speakers pause mid-sentence ("呃…"): a 0.3s endpoint read those
    # pauses as turn ends and the reply kept self-interrupting (2026-11-19).
    # R2 复盘改动 4：真机 EOU 底座 0.70~1.02s 偏高，整体压缩一档
    #（vad_silence 0.52→0.40 / endpoint_min 0.40→0.30 / endpoint_max 1.8→1.5 /
    # interruption_min 0.45→0.40）；prewarm 的 vad_cache 已预载 0.40 避免 worker 冷启动。
    # R7 复盘：interruption_min 0.40→0.65——真机网关回声泄漏多为 0.3~0.5s 碎片脉冲
    #（R6 复测 4/7 轮被「打扰了」「一半的在的」类回声自掐），而真人主动插话通常 ≥0.65s。
    'phone-balanced-v1': {'vad_silence': 0.40, 'endpoint_min': 0.30, 'endpoint_max': 1.5,
                          'interruption_min': 0.65},
}

def turn_profile(prefer_phone=False):
    # Two phone trials found no demonstrated benefit; keep the experiment opt-in.
    # M8.5: real-phone rooms (not sim-ai-*) default to the phone-balanced profile
    # unless VOICE_TURN_PROFILE pins one explicitly; VOICE_VAD_SILENCE_MS still wins.
    name = os.getenv('VOICE_TURN_PROFILE') or ('phone-balanced-v1' if prefer_phone else 'baseline')
    if name not in PROFILES:
        raise ValueError('VOICE_TURN_PROFILE must be baseline, local-fast-v1, phone-fast-v1 or phone-balanced-v1')
    profile = {'name': name, **PROFILES[name]}
    # Phone VAD sweep (1200/1600/2000ms acceptance levels) without code edits.
    override = os.getenv('VOICE_VAD_SILENCE_MS')
    if override:
        ms = int(override)
        if not 200 <= ms <= 5000:
            raise ValueError('VOICE_VAD_SILENCE_MS must be 200-5000')
        profile['vad_silence'] = ms / 1000.0
        profile['name'] = f"{name}-vad{ms}"
    return profile
