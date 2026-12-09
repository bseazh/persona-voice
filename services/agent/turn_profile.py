"""Versioned local endpointing profiles; never manufacture ASR final transcripts.

Phase 1（FR-006）：profile 数值迁入 ``services/conversation/rules.ENDPOINTING_PROFILES``，
本模块只保留 env 覆盖与校验逻辑——改阈值只需改规则清单一处。
"""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.rules import ENDPOINTING_PROFILES as PROFILES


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
