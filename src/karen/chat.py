"""Interactive terminal chat with KAREN.

Run:  python -m karen.chat                    (new conversation)
      python -m karen.chat --conversation 12  (continue conversation 12)
      python -m karen.chat --no-stream        (print replies only when complete)
      python -m karen.chat --speak            (speak replies aloud, Day 8)

Commands:
  /new              start a fresh conversation
  /list             list recent conversations
  /open ID          switch to an existing conversation
  /rename TITLE     rename the current conversation
  /delete ID        delete a conversation (asks for confirmation)
  /history          show the current conversation
  /id               show the current conversation id
  /stream on|off    toggle live (streamed) replies
  /voice [SECONDS]  push-to-talk; stops when you pause (Day 9) or after SECONDS
  /talk             hands-free conversation until you say "stop listening" (Day 9)
  /wake             opt-in "Hey KAREN" wake word (Ctrl+C stops)
  /speak on|off     speak replies aloud with the female voice (Day 8)
  /voices           list installed text-to-speech voices
  /help             show this help
  exit              quit
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Callable

from karen.ai import AIError, OllamaProvider
from karen.config import KarenConfig, configure_logging, load_config
from karen.session import AssistantSession, SessionError

EXIT_WORDS = {"exit", "quit", "/exit", "/quit", "bye"}
HELP = (
    "Commands: /new, /list, /open ID, /rename TITLE, /delete ID, /history, /id, "
    "/stream on|off, /voice [SECONDS], /talk, /wake, /speak on|off, /voices, /help, exit\n"
    "Also try: 'remind me to stretch in 20 minutes', 'add task ...', 'daily briefing', "
    "'is https://... safe?', 'open notepad', 'list my downloads'"
)

STOP_PHRASES = {
    "stop", "stop listening", "stop talking", "goodbye", "goodbye karen", "bye", "bye karen",
    "exit", "quit", "that's all", "thats all", "that is all", "thank you that's all",
}


def is_stop_phrase(text: str) -> bool:
    """True when a spoken turn asks to leave hands-free mode."""
    normalized = " ".join("".join(c for c in text.lower() if c.isalnum() or c in " '").split())
    return normalized in STOP_PHRASES or normalized.startswith("stop listening")
MAX_VOICE_SECONDS_HINT = "Use /voice or /voice 1-30 (seconds)."


class ChatApp:
    """Terminal chat loop. Input/output are injectable for automated tests."""

    def __init__(
        self,
        session: AssistantSession,
        config: KarenConfig,
        *,
        input_fn: Callable[[str], str] = input,
        write: Callable[[str], None] | None = None,
        stream: bool = True,
        voice_factory: Callable[[], object] | None = None,
        speak_replies: bool = False,
        command_handler: Callable[[str], object] | None = None,
    ) -> None:
        self.session = session
        self.command_handler = command_handler
        self._voice_factory = voice_factory
        self._voice = None
        self.speak_replies = speak_replies
        self.name = config.assistant_name
        self.input_fn = input_fn
        self.write = write or (lambda text: (sys.stdout.write(text), sys.stdout.flush()))
        self.stream = stream
        self.conversation_id: int | None = None

    def say(self, text: str = "") -> None:
        self.write(text + "\n")

    # -- commands -----------------------------------------------------
    def _parse_id(self, arg: str) -> int | None:
        if not arg.strip().isdigit():
            self.say("[!] Please give a numeric conversation id, e.g. /open 3")
            return None
        return int(arg.strip())

    def cmd_list(self, _arg: str) -> None:
        items = self.session.list_conversations(limit=15)
        if not items:
            self.say("(no conversations yet)")
            return
        for c in items:
            marker = "*" if c.id == self.conversation_id else " "
            self.say(f" {marker}{c.id:>4}  {c.updated_at[:16].replace('T', ' ')}  "
                     f"{c.message_count:>3} msgs  {c.title}")

    def cmd_open(self, arg: str) -> None:
        cid = self._parse_id(arg)
        if cid is None:
            return
        history = self.session.open_conversation(cid)
        self.conversation_id = cid
        self.say(f"Opened conversation {cid} ({len(history)} recent messages). Last turns:")
        for m in history[-4:]:
            who = "YOU  " if m.role == "user" else self.name
            self.say(f"  {who}: {m.content}")

    def cmd_rename(self, arg: str) -> None:
        if self.conversation_id is None:
            self.say("[!] No active conversation to rename yet.")
            return
        convo = self.session.rename_conversation(self.conversation_id, arg)
        self.say(f"Renamed conversation {convo.id} to: {convo.title}")

    def cmd_delete(self, arg: str) -> None:
        cid = self._parse_id(arg)
        if cid is None:
            return
        answer = self.input_fn(f"Delete conversation {cid} and all its messages permanently? Type 'yes': ")
        if answer.strip().lower() != "yes":
            self.say("Deletion cancelled.")
            return
        self.session.delete_conversation(cid, confirmed=True)
        if self.conversation_id == cid:
            self.conversation_id = None
        self.say(f"Deleted conversation {cid}.")

    def cmd_history(self, _arg: str) -> None:
        if self.conversation_id is None:
            self.say("(no messages yet)")
            return
        for m in self.session.memory.get_conversation_history(self.conversation_id):
            self.say(f"  [{m.id}] {m.role:9}: {m.content}")

    def cmd_stream(self, arg: str) -> None:
        value = arg.strip().lower()
        if value not in ("on", "off"):
            self.say(f"Streaming is {'on' if self.stream else 'off'}. Use /stream on or /stream off.")
            return
        self.stream = value == "on"
        self.say(f"Streaming {value}.")

    # -- voice (Day 8) -------------------------------------------------
    def voice(self):
        """Create the voice pipeline on first use (None when unavailable)."""
        if self._voice is None and self._voice_factory is not None:
            try:
                self._voice = self._voice_factory()
            except Exception as exc:  # noqa: BLE001 - voice is optional
                self.say(f"[!] Voice features are unavailable: {exc}")
                self._voice_factory = None
        return self._voice

    def cmd_voices(self, _arg: str) -> None:
        pipeline = self.voice()
        if pipeline is None or pipeline.tts is None:
            self.say("[!] Text-to-speech is not available.")
            return
        from karen.voice import SpeechError
        try:
            selected = pipeline.tts.voice_name
            for v in pipeline.tts.list_voices():
                marker = "*" if v.name == selected else " "
                self.say(f" {marker} {v.name}  ({v.gender}, {v.culture})")
        except SpeechError as exc:
            self.say(f"[!] {exc}")

    def cmd_speak(self, arg: str) -> None:
        value = arg.strip().lower()
        if value not in ("on", "off"):
            self.say(f"Speaking replies is {'on' if self.speak_replies else 'off'}. Use /speak on or /speak off.")
            return
        if value == "on" and (self.voice() is None or self.voice().tts is None):
            self.say("[!] Text-to-speech is not available.")
            return
        self.speak_replies = value == "on"
        self.say(f"Speaking replies {value}.")

    def cmd_voice(self, arg: str) -> None:
        """Push-to-talk. ``/voice`` stops when you pause (Day 9); ``/voice N`` records N seconds."""
        from karen.voice.pipeline import VoiceError
        pipeline = self.voice()
        if pipeline is None:
            self.say("[!] Voice input is not available.")
            return
        limit = self.session.config.audio.max_duration_seconds
        seconds = None
        if arg.strip():
            try:
                seconds = float(arg.strip())
            except ValueError:
                self.say(f"[!] {MAX_VOICE_SECONDS_HINT}")
                return
            if not 0 < seconds <= limit:
                self.say(f"[!] Recording length must be between 0 and {limit:g} seconds.")
                return
            prompt = f"Press Enter to record {seconds:g}s from your microphone (or type 'cancel'): "
        else:
            prompt = "Press Enter, then speak - I'll stop when you pause (or type 'cancel'): "
        answer = self.input_fn(prompt)
        if answer.strip():
            self.say("Recording cancelled.")
            return
        self.say("Listening...")
        try:
            heard = pipeline.listen(duration_seconds=seconds, explicit_user_consent=True,
                                    until_silence=seconds is None)
        except VoiceError as exc:
            self.say(f"[!] {exc}")
            return
        self.say(f'Heard (confidence {heard.confidence:.2f}): "{heard.text}"')
        if pipeline.needs_confirmation(heard):
            answer = self.input_fn("Send this to KAREN? [Enter = send, n = discard]: ")
            if answer.strip().lower() in ("n", "no"):
                self.say("Discarded.")
                return
        self.send(heard.text)

    def cmd_talk(self, _arg: str) -> None:
        """Hands-free conversation (Day 9): listen -> answer aloud -> listen again."""
        from karen.voice.pipeline import VoiceError, VoiceErrorKind
        pipeline = self.voice()
        if pipeline is None:
            self.say("[!] Voice input is not available.")
            return
        answer = self.input_fn(
            "Hands-free mode: I'll listen again after every reply until you say 'stop listening' "
            "(or stay quiet twice, or press Ctrl+C). Press Enter to start (or type 'cancel'): ")
        if answer.strip():
            self.say("Hands-free mode cancelled.")
            return
        self.say("Hands-free mode on. Say 'stop listening' to end.\n")
        threshold = self.session.config.speech.auto_send_confidence
        check_confidence = self.session.config.speech.voice_confirm != "never"
        misses = 0
        try:
            while True:
                self.say("[listening...]")
                try:
                    heard = pipeline.listen(explicit_user_consent=True, until_silence=True)
                except VoiceError as exc:
                    if exc.kind != VoiceErrorKind.NO_SPEECH:
                        self.say(f"[!] {exc}")
                        break
                    misses += 1
                    if misses >= 2:
                        self.say("I didn't hear anything twice - leaving hands-free mode.")
                        break
                    self.say("(didn't hear anything - listening once more)")
                    continue
                misses = 0
                self.say(f"YOU   : {heard.text}   ({heard.confidence:.2f})")
                if is_stop_phrase(heard.text):
                    self.say("Leaving hands-free mode.")
                    break
                if check_confidence and heard.confidence < threshold:
                    self.announce("Sorry, I didn't catch that clearly. Could you say it again?")
                    continue
                self.send(heard.text, speak=True, voice=True)
        except KeyboardInterrupt:
            self.say("\nLeft hands-free mode.")

    def cmd_wake(self, _arg: str) -> None:
        """Opt-in "Hey KAREN" wake word (final sprint). Ctrl+C stops listening."""
        import threading
        from karen.voice.pipeline import VoiceError, VoiceErrorKind
        pipeline = self.voice()
        if pipeline is None:
            self.say("[!] Voice input is not available.")
            return
        answer = self.input_fn(
            "Wake-word mode: the microphone stays on and short segments are transcribed locally and deleted "
            "immediately. Say 'Hey KAREN ...'. Press Ctrl+C to stop. Press Enter to start (or type 'cancel'): ")
        if answer.strip():
            self.say("Wake-word mode cancelled.")
            return
        stop = threading.Event()
        self.say("[listening for 'Hey KAREN' - press Ctrl+C to stop]")
        try:
            while True:
                rest = pipeline.wait_for_wake_word(stop=stop, explicit_user_consent=True)
                if rest is None:
                    break
                if not rest:
                    self.announce("Yes?")
                    self.say("[listening...]")
                    try:
                        rest = pipeline.listen(explicit_user_consent=True, until_silence=True).text
                    except VoiceError as exc:
                        if exc.kind != VoiceErrorKind.NO_SPEECH:
                            self.say(f"[!] {exc}")
                        continue
                self.say(f"YOU   : {rest}")
                if is_stop_phrase(rest):
                    self.say("Leaving wake-word mode.")
                    break
                self.send(rest, speak=True, voice=True)
                self.say("[listening for 'Hey KAREN']")
        except KeyboardInterrupt:
            self.say("\nWake-word mode stopped.")
        except VoiceError as exc:
            self.say(f"[!] {exc}")

    # -- speech output (Day 9) ----------------------------------------
    def _open_speaker(self):
        pipeline = self.voice()
        if pipeline is None:
            return None
        speaker = pipeline.open_speaker()
        if speaker is None:
            self.say("[!] Could not start speech output.")
        return speaker

    def _finish_speaking(self, speaker) -> None:
        """Wait until KAREN has finished talking; Ctrl+C interrupts the speech."""
        try:
            ok = speaker.finish(timeout=self.session.config.speech.timeout_seconds * 5)
        except KeyboardInterrupt:
            speaker.stop()
            self.say("(stopped speaking)")
            return
        if not ok and speaker.error:
            self.say(f"[!] Could not speak the reply: {speaker.error}")

    def announce(self, text: str) -> None:
        """Print and (if possible) speak a short assistant message that is not an AI turn."""
        self.say(f"{self.name} : {text}")
        speaker = self._open_speaker()
        if speaker is not None:
            speaker.say(text)
            self._finish_speaking(speaker)

    # -- chat turn ----------------------------------------------------
    def _voice_confirm(self, request) -> bool:
        pipeline = self.voice()
        if pipeline is None:
            return False
        question = f"Do you want me to {request.describe()[0].lower()}{request.describe()[1:]}? Please say yes or no."
        self.say(f"{self.name} : {question}")
        ok = pipeline.confirm_by_voice(question, on_listening=lambda: self.say("[listening for yes / no...]"))
        self.say("(you said yes)" if ok else "(cancelled)")
        return ok

    def send(self, text: str, *, speak: bool | None = None, voice: bool = False) -> bool:
        """Send one message. Replies are streamed to the screen and, when speaking is
        on, spoken sentence by sentence while they are still being generated.
        ``voice=True`` (hands-free / wake word) asks permission questions out loud."""
        if self.command_handler is not None:
            reply = (self.command_handler(text, self._voice_confirm) if voice
                     else self.command_handler(text))
            if reply is not None:  # handled locally (task, reminder, URL check, desktop action...)
                self.say(f"{self.name} : {reply.text}\n")
                if self.speak_replies if speak is None else speak:
                    speaker = self._open_speaker()
                    if speaker is not None:
                        speaker.say(reply.text)
                        self._finish_speaking(speaker)
                return True
        speaker = self._open_speaker() if (self.speak_replies if speak is None else speak) else None
        started = False

        def on_token(chunk: str) -> None:
            nonlocal started
            if self.stream:
                if not started:
                    self.write(f"{self.name} : ")
                    started = True
                self.write(chunk)
            if speaker is not None:
                speaker.feed(chunk)

        try:
            ctx = self.session.process_message(
                text, conversation_id=self.conversation_id,
                on_token=on_token if (self.stream or speaker is not None) else None,
            )
        except SessionError as exc:
            if speaker is not None:
                speaker.stop()
            if started:
                self.say("")
            self.say(f"[!] {exc}\n    (nothing was saved for that message; try again)")
            return False
        self.conversation_id = ctx.conversation_id
        if started:
            self.say("\n")
        else:
            self.say(f"{self.name} : {ctx.ai_response}\n")
        if speaker is not None:
            self._finish_speaking(speaker)
        return True

    def handle(self, line: str) -> bool:
        """Process one input line. Returns False when the user wants to exit."""
        text = line.strip()
        if not text:
            return True
        if text.lower() in EXIT_WORDS:
            self.say(f"{self.name} : Goodbye!")
            return False
        if text.startswith("/"):
            command, _, arg = text.partition(" ")
            if command == "/new":
                self.conversation_id = None
                self.say(f"{self.name} : Started a new conversation.")
                return True
            if command == "/id":
                self.say(f"Conversation id: {self.conversation_id or '(none yet)'}")
                return True
            if command == "/help":
                self.say(HELP)
                return True
            handler = {
                "/list": self.cmd_list, "/open": self.cmd_open, "/rename": self.cmd_rename,
                "/delete": self.cmd_delete, "/history": self.cmd_history, "/stream": self.cmd_stream,
                "/voice": self.cmd_voice, "/speak": self.cmd_speak, "/voices": self.cmd_voices,
                "/talk": self.cmd_talk, "/wake": self.cmd_wake,
            }.get(command)
            if handler is None:
                self.say(f"[!] Unknown command {command}. {HELP}")
                return True
            try:
                handler(arg)
            except SessionError as exc:
                self.say(f"[!] {exc}")
            return True
        self.send(text)
        return True

    def run(self) -> int:
        self.say(HELP + "\n")
        while True:
            try:
                line = self.input_fn("YOU   : ")
            except (EOFError, KeyboardInterrupt):
                self.say("\nGoodbye!")
                return 0
            if not self.handle(line):
                return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m karen.chat", description="Chat with KAREN.")
    parser.add_argument("--conversation", type=int, default=None,
                        help="ID of an existing conversation to continue")
    parser.add_argument("--no-stream", action="store_true", help="print replies only when complete")
    parser.add_argument("--speak", action="store_true", help="speak replies aloud (female voice)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    config = load_config()
    configure_logging(config.logging, enable_file=True)
    # Keep the console clean: logs go to the log file only during chat.
    root_logger = logging.getLogger("karen")
    for handler in list(root_logger.handlers):
        if type(handler) is logging.StreamHandler:
            root_logger.removeHandler(handler)

    from karen.app import KarenApp

    app = KarenApp(config)
    print(f"{config.assistant_name} terminal chat | {app.ai_status()[1]}")
    try:
        app.provider.check_model()
    except AIError as exc:
        print(f"\n[!] Local AI is not ready: {exc}")
        try:
            installed = app.provider.list_models()
        except AIError:
            installed = []
        if installed:
            print(f"    Installed models: {', '.join(installed)}")
            print(f"    Set KAREN_OLLAMA_MODEL={installed[0]} in .env to use one of them.")
        print("    Run 'python -m karen --doctor' for a full health check.")
        app.close()
        return 1

    def confirm(request) -> bool:
        answer = input(f"{config.assistant_name} wants to: {request.describe()}. Allow? [y/N]: ")
        return answer.strip().lower() in ("y", "yes")

    session = app.session
    try:
        chat = ChatApp(session, config, stream=not args.no_stream, voice_factory=app.voice,
                       speak_replies=args.speak or config.speech.speak_replies,
                       command_handler=lambda text, voice_confirm=None: app.handle_command(
                           text, voice_confirm or confirm))
        if args.conversation is not None:
            try:
                chat.cmd_open(str(args.conversation))
            except SessionError as exc:
                print(f"[!] {exc}")
                return 1
        due = app.productivity.pop_due_reminders()
        for r in due:
            print(f"[reminder] {r.message}")
        return chat.run()
    finally:
        app.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
