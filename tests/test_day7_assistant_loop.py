"""Day 7 tests: streaming replies, conversation management, auto titles,
health check (doctor) and the terminal chat loop.

No real model is used: streaming is tested against an in-process fake Ollama
HTTP server; everything else uses scripted fake providers.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from karen.ai import (
    AIConnectionError,
    AIEmptyResponseError,
    AIErrorKind,
    AIModelNotFoundError,
    AIProvider,
    AIResponse,
    AIResponseError,
    AITimeoutError,
    ChatMessage,
    OllamaProvider,
)
from karen.chat import ChatApp
from karen.config import LocalModelConfig, load_config
from karen.doctor import FAIL, OK, WARN, format_report, run_checks
from karen.governance.permissions import PermissionDecision
from karen.memory import ConversationMemory, DatabaseManager, migrate
from karen.memory.conversations import ConversationNotFoundError
from karen.session import AssistantSession, SessionError, make_conversation_title


def _cfg(**env: str):
    return load_config(env_file="definitely-missing.env", environ=env)


def _quiet(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    log.handlers[:] = [logging.NullHandler()]
    log.propagate = False
    return log


# ---------------------------------------------------------------------------
# Fake streaming Ollama server
# ---------------------------------------------------------------------------

class _StreamHandler(BaseHTTPRequestHandler):
    behavior: dict = {"mode": "ok", "chunks": ["Hel", "lo", " there"], "models": ["llama3.2:3b"]}

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._json(200, {"models": [{"name": n} for n in self.behavior["models"]]})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(n))
        mode = self.behavior["mode"]
        if mode == "404":
            return self._json(404, {"error": "model not found"})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        if not payload.get("stream"):
            self.wfile.write(json.dumps({"message": {"content": "".join(self.behavior["chunks"])},
                                         "done": True}).encode())
            return

        def line(obj):
            self.wfile.write(json.dumps(obj).encode() + b"\n")
            self.wfile.flush()

        if mode == "error_mid":
            line({"message": {"content": "partial"}, "done": False})
            line({"error": "model crashed"})
            return
        if mode == "garbage":
            self.wfile.write(b"not json\n")
            return
        for i, chunk in enumerate(self.behavior["chunks"]):
            line({"message": {"role": "assistant", "content": chunk}, "done": False})
            if mode == "slow" and i == 0:
                time.sleep(2.5)
        if mode == "no_done":
            return
        line({"message": {"role": "assistant", "content": ""}, "done": True})


class TestOllamaStreaming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _StreamHandler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _StreamHandler.behavior.update(mode="ok", chunks=["Hel", "lo", " there"])

    def provider(self, timeout=5):
        return OllamaProvider(LocalModelConfig(base_url=f"http://127.0.0.1:{self.port}",
                                               model="llama3.2:3b", timeout_seconds=timeout))

    def stream(self, **kw):
        tokens: list[str] = []
        resp = self.provider(**kw).generate_stream([ChatMessage("user", "hi")], tokens.append)
        return resp, tokens

    def test_stream_success_delivers_chunks_in_order(self):
        resp, tokens = self.stream()
        self.assertEqual(tokens, ["Hel", "lo", " there"])
        self.assertEqual(resp.text, "Hello there")
        self.assertEqual((resp.provider, resp.model), ("ollama", "llama3.2:3b"))

    def test_non_streaming_still_works(self):
        self.assertEqual(self.provider().generate([ChatMessage("user", "hi")]).text, "Hello there")

    def test_error_mid_stream(self):
        _StreamHandler.behavior["mode"] = "error_mid"
        with self.assertRaises(AIResponseError):
            self.stream()

    def test_stream_without_done_is_incomplete(self):
        _StreamHandler.behavior["mode"] = "no_done"
        with self.assertRaises(AIResponseError):
            self.stream()

    def test_invalid_stream_json(self):
        _StreamHandler.behavior["mode"] = "garbage"
        with self.assertRaises(AIResponseError):
            self.stream()

    def test_empty_stream(self):
        _StreamHandler.behavior["chunks"] = ["  "]
        with self.assertRaises(AIEmptyResponseError):
            self.stream()

    def test_timeout_mid_stream(self):
        _StreamHandler.behavior["mode"] = "slow"
        with self.assertRaises(AITimeoutError):
            self.stream(timeout=1)

    def test_model_missing(self):
        _StreamHandler.behavior["mode"] = "404"
        with self.assertRaises(AIModelNotFoundError):
            self.stream()

    def test_unreachable(self):
        p = OllamaProvider(LocalModelConfig(base_url="http://127.0.0.1:1", timeout_seconds=5))
        with self.assertRaises(AIConnectionError):
            p.generate_stream([ChatMessage("user", "hi")], lambda c: None)


# ---------------------------------------------------------------------------
# Fake providers
# ---------------------------------------------------------------------------

class StreamingFake(AIProvider):
    name = "fake"
    model = "fake-model"

    def __init__(self, chunks=None, fail=None, fail_after=None):
        self.chunks = chunks or ["Hi", " there", "!"]
        self.fail, self.fail_after = fail, fail_after
        self.calls: list[list[ChatMessage]] = []
        self.streamed = 0

    def is_available(self): return True
    def list_models(self): return [self.model]
    def check_model(self): pass

    def generate(self, messages):
        self.calls.append(list(messages))
        if self.fail:
            raise self.fail
        return AIResponse("".join(self.chunks), self.model, self.name)

    def generate_stream(self, messages, on_token):
        self.calls.append(list(messages))
        self.streamed += 1
        for i, c in enumerate(self.chunks):
            if self.fail_after is not None and i == self.fail_after:
                raise AITimeoutError("stalled")
            on_token(c)
        if self.fail:
            raise self.fail
        return AIResponse("".join(self.chunks), self.model, self.name)


class PlainFake(AIProvider):
    """Provider WITHOUT native streaming (uses the AIProvider default)."""
    name, model = "plain", "plain-model"

    def is_available(self): return True
    def list_models(self): return [self.model]
    def check_model(self): pass
    def generate(self, messages): return AIResponse("whole reply", self.model, self.name)


class _SessionCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "d7.db"

    def tearDown(self):
        self._tmp.cleanup()

    def make(self, ai=None, **env):
        return AssistantSession.create(config=_cfg(**env), db=DatabaseManager(self.db_path),
                                       ai=ai, logger=_quiet("karen.test.d7"))


# ---------------------------------------------------------------------------
# Streaming through orchestrator + session
# ---------------------------------------------------------------------------

class TestStreamingTurns(_SessionCase):
    def test_tokens_streamed_and_turn_persisted(self):
        tokens: list[str] = []
        with self.make(StreamingFake()) as s:
            ctx = s.process_message("Hello", on_token=tokens.append)
            self.assertEqual(tokens, ["Hi", " there", "!"])
            self.assertEqual(ctx.ai_response, "Hi there!")
            self.assertTrue(ctx.ai_result.success)
            self.assertEqual([m.content for m in ctx.history], ["Hello", "Hi there!"])

    def test_no_callback_uses_non_streaming_path(self):
        ai = StreamingFake()
        with self.make(ai) as s:
            s.process_message("Hello")
            self.assertEqual(ai.streamed, 0)

    def test_default_stream_fallback_for_plain_provider(self):
        tokens: list[str] = []
        with self.make(PlainFake()) as s:
            ctx = s.process_message("Hello", on_token=tokens.append)
            self.assertEqual(tokens, ["whole reply"])
            self.assertEqual(ctx.ai_response, "whole reply")

    def test_control_characters_stripped_from_stream(self):
        tokens: list[str] = []
        with self.make(StreamingFake(["\x1b[2J\x1b[31mred", "\x07 text"])) as s:
            ctx = s.process_message("Hello", on_token=tokens.append)
        self.assertNotIn("\x1b", "".join(tokens))
        self.assertNotIn("\x07", "".join(tokens))
        self.assertNotIn("\x1b", ctx.ai_response)

    def test_failure_mid_stream_saves_nothing(self):
        tokens: list[str] = []
        with self.make(StreamingFake(fail_after=1)) as s:
            with self.assertRaises(SessionError) as cm:
                s.process_message("Hello", on_token=tokens.append)
            self.assertEqual(tokens, ["Hi"])
            self.assertEqual(cm.exception.result.error_kind, AIErrorKind.TIMEOUT)
            self.assertEqual(s.memory.get_recent_conversations(), [])

    def test_broken_callback_does_not_lose_turn(self):
        def bad(_chunk):
            raise RuntimeError("display broke")
        with self.make(StreamingFake()) as s:
            ctx = s.process_message("Hello", on_token=bad)
            self.assertTrue(ctx.ai_result.success)
            self.assertEqual(len(ctx.history), 2)


# ---------------------------------------------------------------------------
# Auto titles
# ---------------------------------------------------------------------------

class TestAutoTitles(_SessionCase):
    def test_title_from_first_message(self):
        with self.make(StreamingFake()) as s:
            ctx = s.process_message("  Help me plan\nmy exam week  ")
            self.assertEqual(s.memory.get_conversation(ctx.conversation_id).title, "Help me plan my exam week")

    def test_long_title_truncated_and_explicit_title_kept(self):
        self.assertLessEqual(len(make_conversation_title("word " * 50)), 60)
        self.assertTrue(make_conversation_title("word " * 50).endswith("..."))
        self.assertTrue(make_conversation_title("\x00\x01").startswith("Session "))
        with self.make(None) as s:
            ctx = s.process_message("hello", conversation_title="My title")
            self.assertEqual(s.memory.get_conversation(ctx.conversation_id).title, "My title")


# ---------------------------------------------------------------------------
# Conversation management + governance
# ---------------------------------------------------------------------------

class TestConversationManagement(_SessionCase):
    def _seed(self, s, n=3):
        ids = []
        for i in range(n):
            ids.append(s.process_message(f"topic {i}").conversation_id)
        return ids

    def test_memory_rename_and_count(self):
        db = DatabaseManager(self.root / "m.db")
        migrate(db)
        mem = ConversationMemory(db)
        c = mem.create_conversation("old")
        mem.save_exchange(c.id, "q", "a")
        self.assertEqual(mem.count_messages(c.id), 2)
        self.assertEqual(mem.rename_conversation(c.id, "  new  ").title, "new")
        with self.assertRaises(ConversationNotFoundError):
            mem.rename_conversation(999, "x")
        with self.assertRaises(ValueError):
            mem.rename_conversation(c.id, "  ")
        db.close()

    def test_list_conversations_with_counts_newest_first(self):
        with self.make(StreamingFake()) as s:
            ids = self._seed(s)
            s.process_message("more", conversation_id=ids[0])
            items = s.list_conversations()
            self.assertEqual(items[0].id, ids[0])
            self.assertEqual(items[0].message_count, 4)
            self.assertEqual({i.id for i in items}, set(ids))

    def test_open_conversation(self):
        with self.make(StreamingFake()) as s:
            ids = self._seed(s, 2)
            history = s.open_conversation(ids[0])
            self.assertEqual(s.active_conversation.id, ids[0])
            self.assertEqual(history[0].content, "topic 0")
            with self.assertRaises(SessionError):
                s.open_conversation(9999)

    def test_rename_cleans_and_audits(self):
        with self.make(StreamingFake()) as s:
            cid = self._seed(s, 1)[0]
            self.assertEqual(s.rename_conversation(cid, " Exam\x00 prep ").title, "Exam prep")
            for bad in ("", "   ", "x" * 201):
                with self.assertRaises(SessionError):
                    s.rename_conversation(cid, bad)
            with self.assertRaises(SessionError):
                s.rename_conversation(9999, "x")
            events = s.audit.get_recent_events(limit=200)
            renames = [e for e in events if e.action == "rename_conversation"]
            self.assertTrue(renames and all(e.decision == PermissionDecision.ALLOWED for e in renames))
            self.assertNotIn("Exam prep", json.dumps([str(e) for e in events]))

    def test_delete_requires_confirmation(self):
        with self.make(StreamingFake()) as s:
            cid = self._seed(s, 1)[0]
            with self.assertRaises(SessionError):
                s.delete_conversation(cid)
            self.assertIsNotNone(s.memory.get_conversation(cid))
            pending = [e for e in s.audit.get_recent_events(limit=200)
                       if e.action == "delete_conversation"]
            self.assertEqual(pending[0].decision, PermissionDecision.PENDING_CONFIRMATION)

    def test_confirmed_delete_removes_messages(self):
        with self.make(StreamingFake()) as s:
            keep, gone = self._seed(s, 2)
            s.open_conversation(gone)
            self.assertTrue(s.delete_conversation(gone, confirmed=True))
            self.assertIsNone(s.memory.get_conversation(gone))
            self.assertIsNone(s.active_conversation)
            self.assertIsNotNone(s.memory.get_conversation(keep))
            with self.assertRaises(SessionError):
                s.delete_conversation(gone, confirmed=True)
        conn = sqlite3.connect(self.db_path)
        orphans = conn.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (gone,)).fetchone()[0]
        conn.close()
        self.assertEqual(orphans, 0)


# ---------------------------------------------------------------------------
# Doctor
# ---------------------------------------------------------------------------

class _DoctorProvider:
    def __init__(self, available=True, model_ok=True):
        self.available, self.model_ok, self.closed = available, model_ok, False

    def __call__(self, _cfg):
        return self

    def is_available(self): return self.available

    def check_model(self):
        if not self.model_ok:
            raise AIModelNotFoundError("Model 'x' is not installed")

    def close(self): self.closed = True


class TestDoctor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.env = self.root / ".env"

    def tearDown(self):
        self._tmp.cleanup()

    def cfg(self, **extra):
        env = {"KAREN_DB_PATH": str(self.root / "data" / "k.db"), "KAREN_LOG_DIR": str(self.root / "logs")}
        env.update(extra)
        return load_config(env_file=self.env, environ=env)

    def by_name(self, results):
        return {r.name: r for r in results}

    def test_missing_db_is_warning_and_not_created(self):
        cfg = self.cfg()
        r = self.by_name(run_checks(cfg, env_file=self.env, provider_factory=_DoctorProvider()))
        self.assertEqual(r["Database"].status, WARN)
        self.assertFalse(Path(cfg.database.path).exists())
        self.assertEqual(r["Ollama service"].status, OK)
        self.assertEqual(r["AI model"].status, OK)

    def test_healthy_database(self):
        cfg = self.cfg()
        db = DatabaseManager(cfg.database.path)
        migrate(db)
        db.close()
        r = self.by_name(run_checks(cfg, env_file=self.env, provider_factory=_DoctorProvider()))
        self.assertEqual(r["Database integrity"].status, OK)
        self.assertEqual(r["Schema version"].status, OK)
        self.assertIn("0 conversations", r["Stored data"].detail)

    def test_corrupt_database_fails(self):
        cfg = self.cfg()
        Path(cfg.database.path).parent.mkdir(parents=True)
        Path(cfg.database.path).write_bytes(b"this is not a sqlite database" * 100)
        results = run_checks(cfg, env_file=self.env, provider_factory=_DoctorProvider())
        self.assertTrue(any(r.status == FAIL and r.name.startswith("Database") for r in results))

    def test_ollama_down_and_model_missing(self):
        r = self.by_name(run_checks(self.cfg(), env_file=self.env,
                                    provider_factory=_DoctorProvider(available=False)))
        self.assertEqual(r["Ollama service"].status, FAIL)
        r = self.by_name(run_checks(self.cfg(), env_file=self.env,
                                    provider_factory=_DoctorProvider(model_ok=False)))
        self.assertEqual(r["AI model"].status, FAIL)
        self.assertIn("NOT READY", format_report(list(r.values())))

    def test_secret_values_never_reported(self):
        self.env.write_text("ANTHROPIC_API_KEY=sk-ant-SUPERSECRET123456\n", encoding="utf-8")
        results = run_checks(self.cfg(), env_file=self.env, provider_factory=_DoctorProvider())
        report = format_report(results)
        self.assertIn("ANTHROPIC_API_KEY", report)
        self.assertNotIn("SUPERSECRET", report)

    def test_invalid_config_reported(self):
        self.env.write_text("KAREN_MAX_HISTORY_MESSAGES=zero\n", encoding="utf-8")
        results = run_checks(env_file=self.env, provider_factory=_DoctorProvider())
        self.assertEqual(self.by_name(results)["Configuration"].status, FAIL)


# ---------------------------------------------------------------------------
# Terminal chat loop
# ---------------------------------------------------------------------------

class TestChatApp(_SessionCase):
    def run_chat(self, lines, ai=None, stream=True):
        inputs = iter(lines)
        out: list[str] = []
        with self.make(ai or StreamingFake()) as s:
            app = ChatApp(s, s.config, input_fn=lambda _p: next(inputs), write=out.append, stream=stream)
            code = app.run()
            convos = s.list_conversations()
        return code, "".join(out), convos

    def test_streamed_conversation_and_commands(self):
        code, out, convos = self.run_chat([
            "Hello KAREN!", "/id", "/rename Greeting chat", "/list", "/history", "exit"])
        self.assertEqual(code, 0)
        self.assertIn("KAREN : Hi there!", out)
        self.assertIn("Conversation id: 1", out)
        self.assertIn("Renamed conversation 1 to: Greeting chat", out)
        self.assertIn("2 msgs  Greeting chat", out)
        self.assertEqual(convos[0].title, "Greeting chat")

    def test_non_streaming_mode(self):
        ai = StreamingFake()
        _, out, _ = self.run_chat(["hi", "exit"], ai=ai, stream=False)
        self.assertIn("KAREN : Hi there!", out)
        self.assertEqual(ai.streamed, 0)

    def test_delete_with_and_without_confirmation(self):
        _, out, convos = self.run_chat(["one", "/new", "two", "/delete 1", "no", "/delete 1", "yes", "exit"])
        self.assertIn("Deletion cancelled.", out)
        self.assertIn("Deleted conversation 1.", out)
        self.assertEqual([c.id for c in convos], [2])

    def test_open_and_continue(self):
        ai = StreamingFake()
        _, out, convos = self.run_chat(["first", "/new", "second", "/open 1", "again", "exit"], ai=ai)
        self.assertIn("Opened conversation 1", out)
        self.assertEqual([m.content for m in ai.calls[-1][1:]], ["first", "Hi there!", "again"])
        self.assertEqual({c.id: c.message_count for c in convos}, {1: 4, 2: 2})

    def test_bad_commands_and_errors_are_friendly(self):
        _, out, _ = self.run_chat(["/open abc", "/open 42", "/rename x", "/bogus", "/stream maybe", "exit"])
        self.assertIn("numeric conversation id", out)
        self.assertIn("Conversation 42 does not exist", out)
        self.assertIn("No active conversation", out)
        self.assertIn("Unknown command /bogus", out)
        self.assertIn("Streaming is on", out)

    def test_ai_failure_message_and_eof_exit(self):
        def lines():
            yield "hello"
            raise EOFError
        gen = lines()
        out: list[str] = []
        with self.make(StreamingFake(fail=AIConnectionError("down"))) as s:
            code = ChatApp(s, s.config, input_fn=lambda _p: next(gen), write=out.append).run()
        text = "".join(out)
        self.assertEqual(code, 0)
        self.assertIn("not reachable", text)
        self.assertIn("nothing was saved", text)


if __name__ == "__main__":
    unittest.main()
