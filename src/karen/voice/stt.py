"""Speech-to-text for KAREN (Day 8).

``WindowsSTT`` transcribes WAV files offline with the built-in Windows
System.Speech dictation recognizer (no downloads). Accuracy is moderate;
the ``STTEngine`` interface allows a more accurate engine (e.g. Whisper)
to be added later without changing callers.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from karen.config import KarenConfig
from karen.voice._powershell import PowerShellRunner, SpeechError, run_powershell
from karen.voice.recorder import AudioValidationError, validate_wav_file


class NoSpeechDetectedError(SpeechError):
    """The recording contained no recognizable speech."""


@dataclass(frozen=True, slots=True)
class Transcription:
    text: str
    confidence: float          # mean confidence of recognized phrases (0..1)
    segments: int
    engine: str


class STTEngine(ABC):
    """Abstract speech-to-text engine operating on WAV files."""

    name = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """True when a recognizer for the configured language exists (never raises)."""

    @abstractmethod
    def transcribe(self, wav_path: Path | str) -> Transcription:
        """Transcribe a 16-bit PCM WAV file. Raises NoSpeechDetectedError if silent."""


_AVAILABLE_SCRIPT = r"""
  $ids = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
           ForEach-Object { "$($_.Culture)" })
  Send-Result @{ cultures = $ids }
"""

_TRANSCRIBE_SCRIPT = r"""
  $culture = New-Object System.Globalization.CultureInfo([string]$req.culture)
  $match = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
           Where-Object { $_.Culture.Name -eq $culture.Name } | Select-Object -First 1
  if ($null -eq $match) { throw "No recognizer installed for $($culture.Name)" }
  $r = New-Object System.Speech.Recognition.SpeechRecognitionEngine($match)
  try {
    $r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $r.SetInputToWaveFile([string]$req.path)
    $parts = @(); $conf = @()
    for ($i = 0; $i -lt 500; $i++) {
      try { $res = $r.Recognize() } catch [System.InvalidOperationException] { break }
      if ($null -eq $res) { break }
      if ($res.Text) { $parts += $res.Text; $conf += [double]$res.Confidence }
    }
    Send-Result @{ text = ($parts -join ' '); confidences = @($conf) }
  } finally { $r.Dispose() }
"""


class WindowsSTT(STTEngine):
    """Offline dictation with the built-in Windows recognizer."""

    name = "windows-sapi"

    def __init__(self, config: KarenConfig, *, runner: PowerShellRunner | None = None) -> None:
        self._speech = config.speech
        self._runner = runner or run_powershell

    def installed_cultures(self) -> list[str]:
        data = self._runner(_AVAILABLE_SCRIPT, {}, float(self._speech.timeout_seconds))
        cultures = data.get("cultures", []) if isinstance(data, dict) else []
        if isinstance(cultures, str):
            cultures = [cultures]
        return [str(c) for c in cultures]

    def is_available(self) -> bool:
        try:
            wanted = self._speech.stt_culture.lower()
            return any(c.lower() == wanted for c in self.installed_cultures())
        except SpeechError:
            return False

    def transcribe(self, wav_path: Path | str) -> Transcription:
        path = Path(wav_path).resolve()
        try:
            info = validate_wav_file(path)
        except AudioValidationError as exc:
            raise SpeechError(f"Cannot transcribe: {exc}") from exc
        timeout = float(self._speech.timeout_seconds) + float(info["duration_seconds"]) * 2
        data = self._runner(_TRANSCRIBE_SCRIPT, {"path": str(path), "culture": self._speech.stt_culture}, timeout)
        if not isinstance(data, dict):
            raise SpeechError("Unexpected transcription result from the speech helper")
        text = " ".join(str(data.get("text") or "").split())
        confidences = data.get("confidences") or []
        if not isinstance(confidences, list):
            confidences = [confidences]
        values = [float(c) for c in confidences if isinstance(c, (int, float))]
        if not text:
            raise NoSpeechDetectedError("No speech was recognized in the recording")
        return Transcription(
            text=text,
            confidence=round(sum(values) / len(values), 3) if values else 0.0,
            segments=len(values),
            engine=self.name,
        )
