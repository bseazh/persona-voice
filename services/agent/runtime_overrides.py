"""CCGPT P2: Runtime dynamic parameter override controller with safe clamping.

Prevents out-of-range skill actions (e.g. ``max_pause_ms=99999``, ``tts_speed=5.0``,
``vad_threshold=-50``) from crashing or distorting live voice streams.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_PAUSE_MS_RANGE = (300, 2000)
VAD_THRESHOLD_RANGE = (0, 1000)
TTS_SPEED_RANGE = (0.7, 1.4)
TTS_VOLUME_RANGE = (0.2, 2.0)


@dataclass(frozen=True)
class OverrideResult:
    applied: bool
    clamped: bool
    effective_value: Any
    reason: str = ""


def _clamp_number(value: float, low: float, high: float) -> tuple[float, bool]:
    if value < low:
        return low, True
    if value > high:
        return high, True
    return value, False


@dataclass
class RuntimeOverrideController:
    """Applies runtime model/voice/VAD/pause overrides with strict safety bounds."""

    max_pause_ms: int = 800
    vad_threshold: int = 500
    tts_speed: float = 1.0
    tts_volume: float = 1.0
    llm_model: str = ""
    asr_provider: str = ""
    tts_voice: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)

    def apply_action(self, action_type: str, params: dict[str, Any] | None = None) -> OverrideResult:
        """Apply one runtime override action safely; never raises on unknown action."""
        cfg = params if isinstance(params, dict) else {}
        action = str(action_type or "").strip()

        if action == "set_max_pause_ms":
            raw = cfg.get("max_pause_ms")
            try:
                num = float(raw)
            except (TypeError, ValueError):
                return OverrideResult(False, False, None, f"invalid_max_pause_ms:{raw!r}")
            clamped_val, was_clamped = _clamp_number(num, *MAX_PAUSE_MS_RANGE)
            self.max_pause_ms = int(round(clamped_val))
            res = OverrideResult(
                True,
                was_clamped,
                self.max_pause_ms,
                "clamped_to_safe_range" if was_clamped else "ok",
            )
            self._record(action, res)
            return res

        if action == "set_vad_threshold":
            raw = cfg.get("vad_threshold")
            try:
                num = float(raw)
            except (TypeError, ValueError):
                return OverrideResult(False, False, None, f"invalid_vad_threshold:{raw!r}")
            clamped_val, was_clamped = _clamp_number(num, *VAD_THRESHOLD_RANGE)
            self.vad_threshold = int(round(clamped_val))
            res = OverrideResult(
                True,
                was_clamped,
                self.vad_threshold,
                "clamped_to_safe_range" if was_clamped else "ok",
            )
            self._record(action, res)
            return res

        if action == "switch_tts_speed":
            raw = cfg.get("tts_speed")
            try:
                num = float(raw)
            except (TypeError, ValueError):
                return OverrideResult(False, False, None, f"invalid_tts_speed:{raw!r}")
            clamped_val, was_clamped = _clamp_number(num, *TTS_SPEED_RANGE)
            self.tts_speed = round(clamped_val, 3)
            res = OverrideResult(
                True,
                was_clamped,
                self.tts_speed,
                "clamped_to_safe_range" if was_clamped else "ok",
            )
            self._record(action, res)
            return res

        if action == "switch_tts_volume":
            raw = cfg.get("tts_volume")
            try:
                num = float(raw)
            except (TypeError, ValueError):
                return OverrideResult(False, False, None, f"invalid_tts_volume:{raw!r}")
            clamped_val, was_clamped = _clamp_number(num, *TTS_VOLUME_RANGE)
            self.tts_volume = round(clamped_val, 3)
            res = OverrideResult(
                True,
                was_clamped,
                self.tts_volume,
                "clamped_to_safe_range" if was_clamped else "ok",
            )
            self._record(action, res)
            return res

        if action == "boost_volume":
            raw_factor = cfg.get("factor", 1.25)
            try:
                factor = float(raw_factor)
            except (TypeError, ValueError):
                factor = 1.25
            target = self.tts_volume * factor
            clamped_val, was_clamped = _clamp_number(target, *TTS_VOLUME_RANGE)
            self.tts_volume = round(clamped_val, 3)
            res = OverrideResult(
                True,
                was_clamped,
                self.tts_volume,
                "clamped_to_safe_range" if was_clamped else "ok",
            )
            self._record(action, res)
            return res

        if action == "switch_llm_model":
            model = str(cfg.get("model") or "").strip()
            if not model:
                return OverrideResult(False, False, None, "empty_llm_model")
            self.llm_model = model
            res = OverrideResult(True, False, model, "ok")
            self._record(action, res)
            return res

        if action == "switch_asr_provider":
            provider = str(cfg.get("provider") or "").strip()
            if not provider:
                return OverrideResult(False, False, None, "empty_asr_provider")
            self.asr_provider = provider
            res = OverrideResult(True, False, provider, "ok")
            self._record(action, res)
            return res

        if action == "switch_tts_voice":
            voice_id = str(cfg.get("voice_id") or "").strip()
            if not voice_id:
                return OverrideResult(False, False, None, "empty_tts_voice")
            self.tts_voice = voice_id
            res = OverrideResult(True, False, voice_id, "ok")
            self._record(action, res)
            return res

        return OverrideResult(False, False, None, f"unknown_action:{action}")

    def _record(self, action: str, result: OverrideResult) -> None:
        self.history.append(
            {
                "action_type": action,
                "applied": result.applied,
                "clamped": result.clamped,
                "effective_value": result.effective_value,
                "reason": result.reason,
            }
        )
