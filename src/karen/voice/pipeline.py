"""Voice turn pipeline for KAREN (Day 8).

    push-to-talk record (explicit consent) -> offline transcription
    -> [optional user confirmation] -> AssistantSession -> spoken reply

Governance
----------
- Every step is evaluated by the session's PermissionPolicy and audited
  (``voice.record_audio``, ``voice.transcribe``, ``voice.speak``).
- Recording only happens with ``explicit_user_consent=True``; it is never
  started silently or in the background.
- Audit records hold counts/confidence only, never transcripts or replies.
- Recordings are deleted after transcription unless KAREN_KEEP_RECORDINGS=true.
- Text turns still go through ``AssistantSession.process_message``.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import Callable

from karen.governance.permissions import PermissionDecision
from karen.session import AssistantSession, ResponseContext
from karen.voice._powershell import SpeechError, SpeechUnavailableError
from karen.voice.microphone import MicrophoneError
from karen.voice.recorder import AudioRecorder, AudioRecordingError, AudioValidationError, cleanup_recording
from karen.voice.stt import NoSpeechDetectedError, STTEngine, Transcription
from karen.voice.tts import TTSEngine


# "Hey KAREN" and common Whisper spellings of the name. The wake phrase must START
# the utterance, so KAREN is not triggered by her name in the middle of a sentence.
_WAKE_RE = re.compile(r"^\W*(?:(?:hey|hi|hello|ok|okay)\W+)(?:karen|caren|karin|carin|kieran|corran)\b\W*(?P<rest>.*)$",
                      re.IGNORECASE | re.DOTALL)


_YES_RE = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm(?:ed)?|please do|"
                     r"correct|affirmative|of course|yes please)\b", re.IGNORECASE)
# Any refusal word ANYWHERE wins (safety): "yes, no wait" means no.
_NO_RE = re.compile(r"\b(?:no|nope|nah|don'?t|do not|not|cancel|stop|wait|never|negative|hold on)\b", re.IGNORECASE)


def parse_yes_no(text: str) -> bool | None:
    """True for a clear yes, False for any refusal word, None if unclear (callers treat None as no)."""
    if _NO_RE.search(text or ""):
        return False
    if _YES_RE.match(text or ""):
        return True
    return None


def match_wake_word(text: str) -> str | None:
    """Return the words after "Hey KAREN" ('' if none), or None if the phrase is absent."""
    m = _WAKE_RE.match(text or "")
    return None if m is None else m.group("rest").strip()


class VoiceErrorKind:
    NO_CONSENT = "no_consent"
    PERMISSION = "permission_denied"
    RECORDING = "recording_failed"
    NO_SPEECH = "no_speech"
    STT_UNAVAILABLE = "stt_unavailable"
    STT_FAILED = "stt_failed"


class VoiceError(RuntimeError):
    """A voice step failed; ``kind`` is one of :class:`VoiceErrorKind`."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class VoiceTurnResult:
    transcription: Transcription
    response: ResponseContext | None   # None when the user declined to send
    spoken: bool
    speak_error: str | None = None


class VoicePipeline:
    """Coordinates recorder, STT, session and TTS for spoken turns."""

    def __init__(
        self,
        session: AssistantSession,
        *,
        stt: STTEngine,
        tts: TTSEngine | None = None,
        recorder: AudioRecorder | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._session = session
        self._stt = stt
        self._tts = tts
        self._recorder = recorder or AudioRecorder.from_config(session.config)
        self._keep = session.config.speech.keep_recordings
        self._logger = logger or logging.getLogger("karen.voice.pipeline")

    @property
    def tts(self) -> TTSEngine | None:
        return self._tts

    @property
    def stt(self) -> STTEngine:
        return self._stt

    def _require(self, action: str) -> None:
        check = self._session.policy.evaluate("voice", action, actor="user", target="microphone"
                                              if action == "record_audio" else None)
        if check.decision != PermissionDecision.ALLOWED:
            raise VoiceError(VoiceErrorKind.PERMISSION, f"Permission {check.decision} for voice.{action}")

    # -- listening ----------------------------------------------------
    def needs_confirmation(self, transcription: Transcription) -> bool:
        """Day 9: should the user confirm this transcript before it is sent?"""
        policy = self._session.config.speech.voice_confirm
        if policy == "always":
            return True
        if policy == "never":
            return False
        return transcription.confidence < self._session.config.speech.auto_send_confidence

    def listen(
        self,
        *,
        duration_seconds: float | None = None,
        explicit_user_consent: bool = False,
        until_silence: bool = False,
    ) -> Transcription:
        """Record one push-to-talk clip and transcribe it.

        ``until_silence=True`` (Day 9) stops when the speaker stops talking
        (capped by ``duration_seconds`` or the configured maximum); a turn with no
        speech at all is reported without running speech recognition.
        """
        if not explicit_user_consent:
            self._session.audit.record_event(
                "voice", "record_audio", PermissionDecision.PENDING_CONFIRMATION, actor="user",
                target="microphone", reason="Recording refused: no explicit user consent.",
            )
            raise VoiceError(VoiceErrorKind.NO_CONSENT, "Recording requires explicit user consent")
        self._require("record_audio")
        self._require("transcribe")
        detector = None
        try:
            if until_silence and hasattr(self._recorder, "record_until_silence"):
                from karen.voice.vad import VADSettings

                speech = self._session.config.speech
                recording, detector = self._recorder.record_until_silence(
                    max_duration_seconds=duration_seconds,
                    explicit_user_consent=True,
                    vad_settings=VADSettings(silence_seconds=speech.vad_silence_seconds,
                                             no_speech_timeout=speech.vad_no_speech_timeout),
                )
            else:
                recording = self._recorder.record(duration_seconds=duration_seconds, explicit_user_consent=True)
        except (AudioRecordingError, AudioValidationError, MicrophoneError, ValueError) as exc:
            raise VoiceError(VoiceErrorKind.RECORDING, f"Recording failed: {exc}") from exc
        if detector is not None and detector.end_reason == "no_speech":
            if not self._keep:
                try:
                    cleanup_recording(recording.file_path)
                except OSError:
                    self._logger.warning("Could not delete a temporary recording")
            self._audit_transcription(None, recording.duration_seconds)
            raise VoiceError(VoiceErrorKind.NO_SPEECH, "I didn't hear anything. Please try again.")
        try:
            transcription = self._stt.transcribe(recording.file_path)
        except NoSpeechDetectedError as exc:
            self._audit_transcription(None, recording.duration_seconds)
            raise VoiceError(VoiceErrorKind.NO_SPEECH, "I didn't catch any speech. Please try again.") from exc
        except SpeechUnavailableError as exc:
            raise VoiceError(VoiceErrorKind.STT_UNAVAILABLE, f"Speech recognition unavailable: {exc}") from exc
        except SpeechError as exc:
            raise VoiceError(VoiceErrorKind.STT_FAILED, f"Transcription failed: {exc}") from exc
        finally:
            if not self._keep:
                try:
                    cleanup_recording(recording.file_path)
                except OSError:
                    self._logger.warning("Could not delete a temporary recording")
        self._audit_transcription(transcription, recording.duration_seconds)
        return transcription

    def _audit_transcription(self, t: Transcription | None, seconds: float) -> None:
        reason = (f"audio={seconds:.1f}s; no speech recognized" if t is None else
                  f"audio={seconds:.1f}s; chars={len(t.text)}; segments={t.segments}; "
                  f"confidence={t.confidence:.2f}; engine={t.engine}; kept={self._keep}")
        self._session.audit.record_event("voice", "transcribe_result", PermissionDecision.ALLOWED,
                                         actor="assistant", target="microphone", reason=reason)

    # -- speaking -----------------------------------------------------
    def open_speaker(self):
        """Day 9: a governed StreamingSpeaker for one reply, or None if unavailable/denied."""
        if self._tts is None:
            return None
        try:
            self._require("speak")
            return self._tts.open_stream(self._session.config.speech.tts_max_chars)
        except (VoiceError, SpeechError) as exc:
            self._logger.warning("Cannot open speaker: %s", type(exc).__name__)
            return None

    def speak(self, text: str) -> tuple[bool, str | None]:
        """Speak ``text``. Returns (spoken, error_message); never raises."""
        if self._tts is None:
            return False, "Text-to-speech is not configured"
        try:
            self._require("speak")
            self._tts.speak(text)
            return True, None
        except VoiceError as exc:
            return False, str(exc)
        except SpeechError as exc:
            self._logger.warning("Text-to-speech failed: %s", type(exc).__name__)
            return False, f"Could not speak the reply: {exc}"

    def confirm_by_voice(self, question: str, *, on_listening: Callable[[], None] | None = None,
                         attempts: int = 2) -> bool:
        """Ask a yes/no question aloud and listen for the answer.

        Safe by default: silence, errors or an unclear answer all count as NO.
        """
        for attempt in range(attempts):
            prompt = question if attempt == 0 else "Sorry, please say yes or no."
            speaker = self.open_speaker()
            if speaker is not None:
                speaker.say(prompt)
                speaker.finish(timeout=60)
            if on_listening is not None:
                on_listening()
            try:
                heard = self.listen(explicit_user_consent=True, until_silence=True, duration_seconds=8.0)
            except VoiceError:
                return False
            answer = parse_yes_no(heard.text)
            if answer is not None:
                return answer
        return False

    # -- wake word ------------------------------------------------------
    def wait_for_wake_word(
        self,
        *,
        stop: threading.Event,
        explicit_user_consent: bool = False,
        on_listening: Callable[[], None] | None = None,
    ) -> str | None:
        """Listen in short segments until "Hey KAREN" is heard (opt-in, local only).

        Returns the words spoken after the wake phrase ('' if none) or None when
        ``stop`` is set. Each segment is transcribed locally and deleted at once;
        segments without the wake phrase are discarded and never stored or logged.
        """
        if not explicit_user_consent:
            raise VoiceError(VoiceErrorKind.NO_CONSENT, "Wake-word listening requires explicit user consent")
        self._require("record_audio")
        from karen.voice.vad import VADSettings
        settings = VADSettings(silence_seconds=0.6, no_speech_timeout=3.0)
        while not stop.is_set():
            if on_listening is not None:
                on_listening()
            try:
                recording, detector = self._recorder.record_until_silence(
                    max_duration_seconds=6.0, explicit_user_consent=True, vad_settings=settings)
            except (AudioRecordingError, AudioValidationError, MicrophoneError, ValueError) as exc:
                raise VoiceError(VoiceErrorKind.RECORDING, f"Recording failed: {exc}") from exc
            try:
                if detector.end_reason == "no_speech" or stop.is_set():
                    continue
                try:
                    heard = self._stt.transcribe(recording.file_path).text
                except SpeechError:
                    continue
            finally:
                try:
                    cleanup_recording(recording.file_path)
                except OSError:
                    pass
            rest = match_wake_word(heard)
            if rest is not None:
                self._session.audit.record_event("voice", "wake_word", PermissionDecision.ALLOWED, actor="user",
                                                 target="microphone", reason="Wake phrase detected locally")
                return rest
        return None

    # -- full turn ----------------------------------------------------
    def run_turn(
        self,
        *,
        conversation_id: int | None = None,
        duration_seconds: float | None = None,
        explicit_user_consent: bool = False,
        confirm: Callable[[Transcription], bool] | None = None,
        on_token: Callable[[str], None] | None = None,
        speak_reply: bool = True,
    ) -> VoiceTurnResult:
        """Listen, (optionally) confirm, send to the session, and speak the reply.

        Raises VoiceError for voice failures and SessionError for AI/session failures.
        """
        transcription = self.listen(duration_seconds=duration_seconds,
                                    explicit_user_consent=explicit_user_consent)
        if confirm is not None and not confirm(transcription):
            return VoiceTurnResult(transcription, None, False)
        response = self._session.process_message(transcription.text, conversation_id=conversation_id,
                                                 on_token=on_token)
        spoken, error = (self.speak(response.ai_response) if speak_reply else (False, None))
        return VoiceTurnResult(transcription, response, spoken, error)
