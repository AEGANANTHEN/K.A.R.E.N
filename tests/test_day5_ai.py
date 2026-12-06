"""Day 5 tests: Ollama provider (fake local HTTP server) and session integration.

No real model is used. A tiny in-process HTTP server imitates Ollama's API.
"""

from __future__ import annotations

import json
import logging
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from karen.ai import (
    AIConnectionError, AIInputError, AIModelNotFoundError, AIProvider, AIResponse,
    AIResponseError, AITimeoutError, ChatMessage, OllamaProvider, build_system_prompt,
)
from karen.ai.errors import AIError
from karen.config import LocalModelConfig, load_config
from karen.memory import DatabaseManager
from karen.session import AssistantSession, SessionError


class _Handler(BaseHTTPRequestHandler):
    behavior = {"models": ["llama3.1:8b"], "mode": "ok", "last_payload": None}

    def log_message(self, *a):  # silence
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, {"models": [{"name": n} for n in self.behavior["models"]]})
        else:
            self._send(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(n))
        self.behavior["last_payload"] = payload
        mode = self.behavior["mode"]
        if mode == "slow":
            time.sleep(2)
        if mode == "500":
            return self._send(500, {"error": "boom"})
        if mode == "404":
            return self._send(404, {"error": "model not found"})
        if mode == "badjson":
            self.send_response(200); self.send_header("Content-Length", "3"); self.end_headers()
            self.wfile.write(b"???"); return
        if mode == "empty":
            return self._send(200, {"message": {"role": "assistant", "content": "  "}})
        n_msgs = len(payload["messages"])
        self._send(200, {"message": {"role": "assistant", "content": f"reply#{n_msgs}"}})


class _ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close()

    def setUp(self):
        _Handler.behavior.update(models=["llama3.1:8b"], mode="ok", last_payload=None)

    def provider(self, model="llama3.1:8b", timeout=5, port=None):
        cfg = LocalModelConfig(base_url=f"http://127.0.0.1:{port or self.port}",
                               model=model, timeout_seconds=timeout)
        return OllamaProvider(cfg)


class TestOllamaProvider(_ServerCase):
    def test_imports_and_abc(self):
        self.assertTrue(issubclass(OllamaProvider, AIProvider))

    def test_available_and_models(self):
        p = self.provider()
        self.assertTrue(p.is_available())
        self.assertEqual(p.list_models(), ["llama3.1:8b"])
        p.check_model()

    def test_latest_tag_matches(self):
        _Handler.behavior["models"] = ["qwen2.5:latest"]
        self.provider(model="qwen2.5").check_model()

    def test_model_missing(self):
        with self.assertRaises(AIModelNotFoundError):
            self.provider(model="nope:1b").check_model()

    def test_generate_success(self):
        r = self.provider().generate([ChatMessage("user", "hi")])
        self.assertEqual(r.text, "reply#1")
        self.assertEqual(r.provider, "ollama")
        self.assertFalse(_Handler.behavior["last_payload"]["stream"])

    def test_unavailable(self):
        p = self.provider(port=1)
        self.assertFalse(p.is_available())
        with self.assertRaises(AIConnectionError):
            p.generate([ChatMessage("user", "hi")])

    def test_timeout(self):
        _Handler.behavior["mode"] = "slow"
        with self.assertRaises(AITimeoutError):
            self.provider(timeout=1).generate([ChatMessage("user", "hi")])

    def test_api_errors(self):
        for mode, exc in (("500", AIResponseError), ("404", AIModelNotFoundError),
                          ("badjson", AIResponseError), ("empty", AIResponseError)):
            _Handler.behavior["mode"] = mode
            with self.assertRaises(exc, msg=mode):
                self.provider().generate([ChatMessage("user", "hi")])

    def test_invalid_inputs(self):
        p = self.provider()
        for bad in ([], None, ["x"], [ChatMessage("assistant", "x")]):
            with self.assertRaises(AIInputError):
                p.generate(bad)
        with self.assertRaises(ValueError):
            ChatMessage("user", "  ")
        with self.assertRaises(ValueError):
            ChatMessage("robot", "x")

    def test_config_validation(self):
        with self.assertRaises(ValueError):
            OllamaProvider(LocalModelConfig(base_url="ftp://x"))
        with self.assertRaises(ValueError):
            OllamaProvider(LocalModelConfig(model=" "))
        with self.assertRaises(ValueError):
            OllamaProvider(LocalModelConfig(provider="other"))

    def test_close(self):
        p = self.provider(); p.close(); p.close()
        with self.assertRaises(AIConnectionError):
            p.list_models()

    def test_system_prompt(self):
        cfg = load_config(env_file="missing.env", environ={"KAREN_PERSONALITY": "concise"})
        self.assertIn("KAREN", build_system_prompt(cfg))


class FakeProvider(AIProvider):
    name = "fake"

    def __init__(self, fail=None):
        self.fail, self.calls, self.closed = fail, [], False

    def is_available(self): return True
    def list_models(self): return ["fake"]
    def check_model(self): pass

    def generate(self, messages):
        self.calls.append(list(messages))
        if self.fail:
            raise self.fail
        return AIResponse(text=f"answer {len(self.calls)}", model="fake", provider="fake")

    def close(self): self.closed = True


class TestSessionIntegration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        cfg = load_config(env_file=root / "none", environ={})
        quiet = logging.getLogger("karen.test.d5"); quiet.propagate = False
        self.make = lambda ai: AssistantSession.create(
            config=cfg, db=DatabaseManager(root / "d5.db"), ai=ai, logger=quiet)

    def tearDown(self):
        self._tmp.cleanup()

    def test_response_and_persistence(self):
        ai = FakeProvider(); s = self.make(ai)
        ctx = s.process_message("Hello KAREN")
        self.assertEqual(ctx.ai_response, "answer 1")
        self.assertEqual([m.role for m in ctx.history], ["user", "assistant"])
        s.close(); self.assertTrue(ai.closed)

    def test_context_carried_across_turns(self):
        ai = FakeProvider(); s = self.make(ai)
        c1 = s.process_message("My name is Sam")
        s.process_message("What is my name?", conversation_id=c1.conversation_id)
        sent = [m.content for m in ai.calls[1]]
        self.assertEqual(ai.calls[1][0].role, "system")
        self.assertEqual(sent[1:], ["My name is Sam", "answer 1", "What is my name?"])
        self.assertEqual(len(s.memory.get_conversation_history(c1.conversation_id)), 4)
        s.close()

    def test_failure_leaves_no_records_new_conversation(self):
        s = self.make(FakeProvider(fail=AIConnectionError("down")))
        with self.assertRaises(SessionError):
            s.process_message("hi")
        self.assertEqual(s.memory.get_recent_conversations(), [])
        s.close()

    def test_failure_leaves_existing_conversation_unchanged(self):
        ai = FakeProvider(); s = self.make(ai)
        c = s.process_message("one")
        ai.fail = AITimeoutError("slow")
        with self.assertRaises(SessionError):
            s.process_message("two", conversation_id=c.conversation_id)
        self.assertEqual(len(s.memory.get_conversation_history(c.conversation_id)), 2)
        ai.fail = None
        s.process_message("two", conversation_id=c.conversation_id)
        self.assertEqual(len(s.memory.get_conversation_history(c.conversation_id)), 4)
        s.close()

    def test_empty_input_rejected(self):
        s = self.make(FakeProvider())
        with self.assertRaises(SessionError):
            s.process_message("   ")
        s.close()

    def test_no_provider_keeps_day3_behavior(self):
        s = self.make(None)
        self.assertIn("not yet implemented", s.process_message("hi").ai_response)
        s.close()

    def test_audit_has_no_message_content(self):
        s = self.make(FakeProvider()); s.process_message("TOPSECRETPHRASE")
        blob = json.dumps([e.__dict__ if hasattr(e, "__dict__") else str(e)
                           for e in s.audit.get_recent_events(limit=100)], default=str) \
            if hasattr(s.audit, "get_recent_events") else ""
        self.assertNotIn("TOPSECRETPHRASE", blob)
        s.close()


if __name__ == "__main__":
    unittest.main()
