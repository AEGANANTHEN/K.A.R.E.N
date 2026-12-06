"""Ollama local AI provider using only the standard library (urllib)."""

from __future__ import annotations

import json
import logging
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urlparse

from karen.ai.errors import (
    AIConnectionError,
    AIEmptyResponseError,
    AIInputError,
    AIModelNotFoundError,
    AIResponseError,
    AITimeoutError,
)
from karen.ai.provider import AIProvider, AIResponse, ChatMessage, TokenCallback
from karen.config import LocalModelConfig

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class OllamaProvider(AIProvider):
    """Talks to a local Ollama server (/api/tags, /api/chat)."""

    name = "ollama"

    def __init__(self, config: LocalModelConfig, *, logger: logging.Logger | None = None) -> None:
        if config.provider != "ollama":
            raise ValueError(f"Unsupported local provider {config.provider!r}")
        parsed = urlparse(config.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"Invalid Ollama base URL: {config.base_url!r}")
        if not config.model.strip():
            raise ValueError("Ollama model name must not be empty")
        self._config = config
        self._base = config.base_url.rstrip("/")
        self._logger = logger or logging.getLogger("karen.ai.ollama")
        self._closed = False
        if parsed.hostname not in _LOCAL_HOSTS:
            self._logger.warning("Ollama URL is not local; prompts will leave this machine.")

    @property
    def model(self) -> str:
        return self._config.model

    # -- HTTP helper --------------------------------------------------
    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        raw = self._call(path, payload, timeout, lambda resp: resp.read())
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise AIResponseError("Ollama returned invalid JSON") from exc

    def _call(
        self,
        path: str,
        payload: dict | None,
        timeout: float | None,
        reader: Callable[[Any], Any],
    ) -> Any:
        """Open an HTTP request and run ``reader`` on the response.

        Network errors raised while connecting OR while reading (e.g. a timeout
        in the middle of a streamed reply) are mapped to AIError subclasses.
        """
        if self._closed:
            raise AIConnectionError("Provider has been closed")
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            self._base + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout or self._config.timeout_seconds) as resp:
                return reader(resp)
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            if exc.code == 404:
                raise AIModelNotFoundError(
                    f"Model {self.model!r} not found. Install it with: ollama pull {self.model}"
                ) from exc
            raise AIResponseError(f"Ollama returned HTTP {exc.code}: {body}") from exc
        except (socket.timeout, TimeoutError) as exc:
            raise AITimeoutError(f"Ollama did not respond within {self._config.timeout_seconds}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise AITimeoutError(
                    f"Ollama did not respond within {self._config.timeout_seconds}s"
                ) from exc
            raise AIConnectionError(
                f"Cannot reach Ollama at {self._base}. Is it installed and running?"
            ) from exc
        except OSError as exc:
            raise AIConnectionError(f"Network error talking to Ollama: {exc}") from exc

    # -- AIProvider API -----------------------------------------------
    def is_available(self) -> bool:
        try:
            self._request("/api/tags", timeout=min(5, self._config.timeout_seconds))
            return True
        except Exception:  # noqa: BLE001
            return False

    def list_models(self) -> list[str]:
        data = self._request("/api/tags", timeout=min(10, self._config.timeout_seconds))
        models = data.get("models")
        if not isinstance(models, list):
            raise AIResponseError("Unexpected /api/tags response shape")
        return [str(m.get("name", "")) for m in models if isinstance(m, dict) and m.get("name")]

    def check_model(self) -> None:
        installed = self.list_models()
        wanted = self.model
        candidates = {wanted, wanted if ":" in wanted else f"{wanted}:latest"}
        if not candidates & set(installed):
            have = ", ".join(installed) or "none"
            raise AIModelNotFoundError(
                f"Model {wanted!r} is not installed (installed: {have}). "
                f"Install with: ollama pull {wanted}"
            )

    def _payload(self, messages: list[ChatMessage], *, stream: bool) -> dict:
        if not isinstance(messages, list) or not messages:
            raise AIInputError("messages must be a non-empty list")
        if not all(isinstance(m, ChatMessage) for m in messages):
            raise AIInputError("messages must contain ChatMessage objects")
        if messages[-1].role != "user":
            raise AIInputError("The last message must come from the user")
        return {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": stream,
            "options": {"num_ctx": self._config.num_ctx},
            "keep_alive": self._config.keep_alive,
        }

    def _raise_for_error_field(self, data: dict) -> None:
        if data.get("error"):
            err = str(data["error"])[:200]
            if "not found" in err.lower():
                raise AIModelNotFoundError(f"{err}. Install with: ollama pull {self.model}")
            raise AIResponseError(f"Ollama error: {err}")

    def generate_stream(self, messages: list[ChatMessage], on_token: TokenCallback) -> AIResponse:
        """Stream a reply from /api/chat (NDJSON), calling ``on_token`` per chunk."""
        payload = self._payload(messages, stream=True)
        start = time.monotonic()

        def read_stream(resp: Any) -> str:
            parts: list[str] = []
            done = False
            for raw_line in resp:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as exc:
                    raise AIResponseError("Ollama returned invalid streaming JSON") from exc
                if not isinstance(data, dict):
                    raise AIResponseError("Unexpected streaming chunk from Ollama")
                self._raise_for_error_field(data)
                message = data.get("message")
                chunk = message.get("content") if isinstance(message, dict) else None
                if isinstance(chunk, str) and chunk:
                    parts.append(chunk)
                    on_token(chunk)
                if data.get("done"):
                    done = True
                    break
            if not done:
                raise AIResponseError("Ollama stream ended before the reply was complete")
            return "".join(parts)

        text = self._call("/api/chat", payload, None, read_stream)
        if not text.strip():
            raise AIEmptyResponseError("Ollama returned an empty response")
        return AIResponse(
            text=text.strip(),
            model=self.model,
            provider=self.name,
            duration_seconds=round(time.monotonic() - start, 3),
        )

    def generate(self, messages: list[ChatMessage]) -> AIResponse:
        payload = self._payload(messages, stream=False)
        start = time.monotonic()
        data = self._request("/api/chat", payload)
        self._raise_for_error_field(data)
        message = data.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise AIEmptyResponseError("Ollama returned an empty response")
        return AIResponse(
            text=text.strip(),
            model=self.model,
            provider=self.name,
            duration_seconds=round(time.monotonic() - start, 3),
        )

    def close(self) -> None:
        self._closed = True
