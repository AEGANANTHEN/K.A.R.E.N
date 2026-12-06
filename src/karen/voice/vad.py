"""Energy-based end-of-speech detection for push-to-talk (Day 9).

``EndpointDetector`` is fed raw 16-bit mono PCM as it arrives from the
microphone and decides when a spoken turn has ended:

- **calibration**: the first ``calibration_seconds`` estimate the room's noise
  floor (a low percentile of frame energy, so speaking immediately does not
  inflate it); the speech threshold is ``noise * threshold_factor`` clamped to
  ``[min_threshold, max_threshold]``.
- **speech start**: ``min_speech_seconds`` of consecutive loud frames.
- **end**: ``silence_seconds`` of quiet after speech started  -> reason "silence".
- **give up**: no speech within ``no_speech_timeout`` seconds -> reason "no_speech".

Pure Python (``array``), no third-party dependencies.
"""

from __future__ import annotations

import math
from array import array
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class VADSettings:
    silence_seconds: float = 0.9
    no_speech_timeout: float = 6.0
    min_speech_seconds: float = 0.15
    calibration_seconds: float = 0.3
    threshold_factor: float = 3.0
    min_threshold: float = 250.0
    max_threshold: float = 2500.0
    # Highest plausible room-noise RMS. If the user is already talking during
    # calibration, the measured "noise" is really speech; capping it keeps the
    # threshold below normal speech levels.
    max_noise_floor: float = 500.0
    frame_ms: int = 30

    def __post_init__(self) -> None:
        if not 0.2 <= self.silence_seconds <= 5.0:
            raise ValueError("vad.silence_seconds must be between 0.2 and 5.0")
        if not 1.0 <= self.no_speech_timeout <= 60.0:
            raise ValueError("vad.no_speech_timeout must be between 1 and 60")
        if not 0 < self.min_threshold <= self.max_threshold:
            raise ValueError("vad thresholds are invalid")
        if self.frame_ms not in (10, 20, 30):
            raise ValueError("vad.frame_ms must be 10, 20 or 30")


def frame_rms(frame: bytes) -> float:
    """Root-mean-square amplitude of 16-bit little-endian mono PCM."""
    samples = array("h")
    samples.frombytes(frame[: len(frame) - (len(frame) % 2)])
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class EndpointDetector:
    """Stateful detector; call :meth:`feed` with each PCM chunk."""

    def __init__(self, sample_rate: int = 16000, settings: VADSettings | None = None) -> None:
        self.settings = settings or VADSettings()
        self._frame_bytes = int(sample_rate * self.settings.frame_ms / 1000) * 2
        self._frame_s = self.settings.frame_ms / 1000.0
        self._buffer = b""
        self._elapsed = 0.0
        self._calibration: list[float] = []
        self.threshold: float | None = None
        self._voiced_run = 0.0
        self._silence_run = 0.0
        self.speech_started = False
        self.speech_seconds = 0.0
        self.end_reason: str | None = None  # "silence" | "no_speech"

    @property
    def finished(self) -> bool:
        return self.end_reason is not None

    def feed(self, pcm: bytes) -> bool:
        """Consume a chunk; returns True once the turn has ended."""
        if self.finished:
            return True
        self._buffer += pcm
        while len(self._buffer) >= self._frame_bytes and not self.finished:
            frame, self._buffer = self._buffer[: self._frame_bytes], self._buffer[self._frame_bytes:]
            self._process(frame_rms(frame))
        return self.finished

    def _process(self, rms: float) -> None:
        s = self.settings
        self._elapsed += self._frame_s
        if self.threshold is None:
            self._calibration.append(rms)
            if self._elapsed + 1e-9 >= s.calibration_seconds:
                ordered = sorted(self._calibration)
                noise = min(ordered[len(ordered) // 5], s.max_noise_floor)  # 20th percentile, capped
                self.threshold = min(s.max_threshold, max(s.min_threshold, noise * s.threshold_factor))
                # Re-run calibration frames so speech that began immediately still counts.
                for value in self._calibration:
                    self._classify(value)
            return
        self._classify(rms)

    def _classify(self, rms: float) -> None:
        s = self.settings
        assert self.threshold is not None
        if rms >= self.threshold:
            self._voiced_run += self._frame_s
            self._silence_run = 0.0
            if self._voiced_run + 1e-9 >= s.min_speech_seconds:
                self.speech_started = True
            if self.speech_started:
                self.speech_seconds += self._frame_s
        else:
            self._voiced_run = 0.0
            if self.speech_started:
                self._silence_run += self._frame_s
                if self._silence_run + 1e-9 >= s.silence_seconds:
                    self.end_reason = "silence"
        if not self.speech_started and self._elapsed >= s.no_speech_timeout:
            self.end_reason = "no_speech"
