"""Sentence-by-sentence speech while a reply is still streaming (Day 9).

``StreamingSpeaker`` receives text chunks (``feed``) as the model generates
them, cuts complete sentences, and speaks them in order on a background
worker, so KAREN starts talking after the first sentence instead of waiting
for the whole reply. ``stop()`` interrupts immediately.

Backends:
- ``CallableSpeechBackend``: wraps any ``speak(text)`` function (fallback).
- ``PowerShellSpeechServer``: ONE persistent built-in Windows synthesizer
  process per reply; sentences are sent as base64 JSON lines over stdin, so
  there is no per-sentence process start-up delay. The script is a constant.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
from typing import Callable

from karen.voice._powershell import SpeechError, SpeechTimeoutError, encode_line, start_powershell

_SENTENCE_END_RE = re.compile(r"[.!?…]+[\"')\]]*(?=\s)|\n+")


class SentenceSplitter:
    """Accumulates streamed text and returns complete sentences."""

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, chunk: str) -> list[str]:
        self._buffer += chunk
        sentences: list[str] = []
        while True:
            match = _SENTENCE_END_RE.search(self._buffer)
            if match is None:
                break
            sentence = self._buffer[: match.end()].strip()
            self._buffer = self._buffer[match.end():]
            if sentence:
                sentences.append(sentence)
        return sentences

    def flush(self) -> list[str]:
        rest, self._buffer = self._buffer.strip(), ""
        return [rest] if rest else []


class CallableSpeechBackend:
    def __init__(self, speak: Callable[[str], None]) -> None:
        self._speak = speak

    def speak(self, text: str) -> None:
        self._speak(text)

    def abort(self) -> None:
        pass

    def close(self) -> None:
        pass


_SERVER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
function Read-Msg {
  $l = [Console]::In.ReadLine()
  if ($null -eq $l -or $l -eq 'quit') { return $null }
  return ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($l)) | ConvertFrom-Json)
}
try {
  Add-Type -AssemblyName System.Speech
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  try {
    $init = Read-Msg
    if ($null -eq $init) { return }
    $s.SelectVoice([string]$init.voice)
    $s.Rate = [int]$init.rate
    $s.Volume = [int]$init.volume
    $s.SetOutputToDefaultAudioDevice()
    [Console]::Out.WriteLine('ready')
    while ($true) {
      $m = Read-Msg
      if ($null -eq $m) { break }
      try { $s.Speak([string]$m.text); [Console]::Out.WriteLine('ok') } catch { [Console]::Out.WriteLine('err') }
    }
  } finally { $s.Dispose() }
} catch { [Console]::Out.WriteLine('fatal') }
"""


class PowerShellSpeechServer:
    """Persistent built-in Windows synthesizer fed one sentence per line."""

    def __init__(self, voice: str, rate: int, volume: int, timeout_seconds: float,
                 *, launcher: Callable[[str], object] = start_powershell) -> None:
        self._init = {"voice": voice, "rate": rate, "volume": volume}
        self._timeout = timeout_seconds
        self._launcher = launcher
        self._proc = None
        self._lines: queue.Queue[str | None] = queue.Queue()

    def _start(self) -> None:
        self._proc = self._launcher(_SERVER_SCRIPT)

        def pump() -> None:
            try:
                for line in self._proc.stdout:  # type: ignore[union-attr]
                    self._lines.put(line.strip())
            except (OSError, ValueError):
                pass
            self._lines.put(None)

        threading.Thread(target=pump, daemon=True).start()
        self._send(encode_line(self._init))
        self._expect({"ready"}, self._timeout)

    def _send(self, line: str) -> None:
        try:
            self._proc.stdin.write(line + "\n")  # type: ignore[union-attr]
            self._proc.stdin.flush()  # type: ignore[union-attr]
        except (OSError, ValueError) as exc:
            raise SpeechError("The speech process is not running") from exc

    def _expect(self, ok: set[str], timeout: float) -> None:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty as exc:
            self.abort()
            raise SpeechTimeoutError(f"Speech did not finish within {timeout:.0f}s") from exc
        if line not in ok:
            raise SpeechError("The speech process reported an error" if line else "The speech process exited")

    def speak(self, text: str) -> None:
        if self._proc is None:
            self._start()
        self._send(encode_line({"text": text}))
        self._expect({"ok"}, self._timeout + len(text) / 12.0)

    def abort(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.kill()  # type: ignore[attr-defined]
            except OSError:
                pass

    def close(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            proc.stdin.write("quit\n")  # type: ignore[attr-defined]
            proc.stdin.flush()  # type: ignore[attr-defined]
            proc.wait(timeout=5)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            self.abort()
        self._proc = None


_STOP = object()


class StreamingSpeaker:
    """Speaks sentences in order on a worker thread; safe to feed from any thread."""

    def __init__(self, backend, *, max_chars: int = 1500, prepare: Callable[[str, int], str] | None = None,
                 logger: logging.Logger | None = None) -> None:
        from karen.voice.tts import prepare_speech_text

        self._backend = backend
        self._prepare = prepare or prepare_speech_text
        self._budget = max_chars
        self._splitter = SentenceSplitter()
        self._queue: queue.Queue = queue.Queue()
        self._stopped = threading.Event()
        self._logger = logger or logging.getLogger("karen.voice.speaker")
        self.spoken: list[str] = []
        self.error: str | None = None
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP or self._stopped.is_set():
                break
            if self.error is not None or self._budget <= 0:
                continue
            text = self._prepare(item, self._budget)
            if not text:
                continue
            try:
                self._backend.speak(text)
                self.spoken.append(text)
                self._budget -= len(text)
            except SpeechError as exc:
                if self._stopped.is_set():
                    break  # interrupted on purpose by stop(); not an error
                self.error = str(exc)
                self._logger.warning("Streaming speech failed: %s", type(exc).__name__)
        try:
            self._backend.close()
        except Exception:  # noqa: BLE001
            pass

    def feed(self, chunk: str) -> None:
        """Add streamed text; complete sentences are queued for speaking."""
        if self._stopped.is_set():
            return
        for sentence in self._splitter.feed(chunk):
            self._queue.put(sentence)

    def say(self, text: str) -> None:
        """Queue a complete text (split into sentences)."""
        self.feed(text)
        for sentence in self._splitter.flush():
            self._queue.put(sentence)

    def finish(self, timeout: float | None = None) -> bool:
        """Speak what remains, wait until done. Returns True if all speech succeeded."""
        for sentence in self._splitter.flush():
            self._queue.put(sentence)
        self._queue.put(_STOP)
        self._worker.join(timeout)
        if self._worker.is_alive():
            self.stop()
            self.error = self.error or "Speech did not finish in time"
        return self.error is None

    def stop(self) -> None:
        """Interrupt immediately: discard queued sentences and cut the current one."""
        self._stopped.set()
        self._splitter.flush()
        self._queue.put(_STOP)
        try:
            self._backend.abort()
        except Exception:  # noqa: BLE001
            pass
        self._worker.join(5)
