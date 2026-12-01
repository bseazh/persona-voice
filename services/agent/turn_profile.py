"""Versioned local endpointing profiles; never manufacture ASR final transcripts."""
import os

PROFILES = {
    'baseline': {'vad_silence': 0.5, 'endpoint_min': 0.45, 'endpoint_max': 1.5},
    'local-fast-v1': {'vad_silence': 0.35, 'endpoint_min': 0.30, 'endpoint_max': 1.5},
    'phone-fast-v1': {'vad_silence': 0.30, 'endpoint_min': 0.25, 'endpoint_max': 1.2},
    # Disfluent speakers pause mid-sentence ("呃…"): a 0.3s endpoint read those
    # pauses as turn ends and the reply kept self-interrupting (2026-11-19).
    # M8.5 首通真机复盘: 0.45s 仍把思考停顿当句尾，「呃……」被抢话 3 次 → 0.70s。
    'phone-balanced-v1': {'vad_silence': 0.70, 'endpoint_min': 0.55, 'endpoint_max': 1.2,
                          'interruption_min': 0.6},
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
