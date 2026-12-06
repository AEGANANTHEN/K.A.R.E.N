"""Optional cloud AI provider (Anthropic Claude) and the hybrid local/cloud router.

Privacy rules
-------------
- Cloud is used ONLY when ``KAREN_CLOUD_ENABLED=true`` AND an API key is set.
  Without both, KAREN is local-only regardless of ``KAREN_AI_MODE``.
- Before anything is sent, secrets (API keys, passwords, bearer tokens,
  known key prefixes) are redacted from every message.
- Every cloud request is audited (provider, model, message count - no content).
- The API key is read from the environment/.env, never logged or shown.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request

from karen.ai.errors import (
    AIConnectionError,
    AIEmptyResponseError,
    AIError,
    AIInputError,
    AIModelNotFoundError,
    AIResponseError,
    AITimeoutError,
)
from karen.ai.provider import AIProvider, AIResponse, ChatMessage
from karen.governance.audit import _BEARER_TOKEN_RE, _KNOWN_SECRET_PREFIX_RE, _SENSITIVE_KEY_VALUE_RE

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_CLOUD_MODEL = "claude-haiku-5-5"


def redact_secrets(text: str) -> str:
    """Remove credential-looking values before text leaves the machine."""
    text = _SENSITIVE_KEY_VALUE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    text = _BEARER_TOKEN_RE.sub("Bearer [REDACTED]", text)
    return _KNOWN_SECRET_PREFIX_RE.sub("[REDACTED]", text)


class AnthropicProvider(AIProvider):
    """Claude via the Anthropic Messages API (standard library HTTP)."""

    name = "anthropic"

    def __init__(self, api_key: str, model: str = DEFAULT_CLOUD_MODEL, *, timeout: float = 60.0,
                 max_tokens: int = 1024, opener=None) -> None:
        if not api_key:
            raise ValueError("An Anthropic API key is required for the cloud provider")
        self._key, self._model, self._timeout, self._max_tokens = api_key, model, timeout, max_tokens
        self._open = opener or urllib.request.urlopen

    @property
    def model(self) -> str:
        return self._model

    def _post(self, payload: dict) -> dict:
        req = urllib.request.Request(ANTHROPIC_URL, data=json.dumps(payload).encode("utf-8"), method="POST", headers={
            "x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with self._open(req, timeout=self._timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise AIConnectionError("The cloud API key was rejected") from exc
            if exc.code == 404:
                raise AIModelNotFoundError(f"Cloud model {self._model!r} is not available") from exc
            if exc.code in (429, 529):
                raise AIResponseError("The cloud service is busy or rate-limited; try again later") from exc
            raise AIResponseError(f"Cloud service returned HTTP {exc.code}") from exc
        except (TimeoutError, OSError) as exc:
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                raise AITimeoutError("The cloud service did not answer in time") from exc
            raise AIConnectionError("Cannot reach the cloud service (offline?)") from exc
        except ValueError as exc:
            raise AIResponseError("The cloud service returned invalid JSON") from exc

    def is_available(self) -> bool:
        return True  # cannot be checked without spending a request; failures surface per call

    def list_models(self) -> list[str]:
        return [self._model]

    def check_model(self) -> None:
        return None

    def generate(self, messages: list[ChatMessage]) -> AIResponse:
        if not messages or messages[-1].role != "user":
            raise AIInputError("The last message must come from the user")
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        convo = [{"role": m.role, "content": redact_secrets(m.content)} for m in messages if m.role != "system"]
        while convo and convo[0]["role"] != "user":
            convo.pop(0)
        payload = {"model": self._model, "max_tokens": self._max_tokens, "messages": convo}
        if system:
            payload["system"] = redact_secrets(system)
        start = time.monotonic()
        data = self._post(payload)
        text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict)
                       and b.get("type") == "text").strip()
        if not text:
            raise AIEmptyResponseError("The cloud model returned an empty response")
        return AIResponse(text=text, model=self._model, provider=self.name,
                          duration_seconds=round(time.monotonic() - start, 3))


_FALLBACK_ERRORS = (AIConnectionError, AIModelNotFoundError, AITimeoutError)


class HybridRouter(AIProvider):
    """Routes between the local provider and an (optional, consented) cloud provider.

    Modes: ``local`` - local only; ``cloud`` - cloud only (requires consent+key);
    ``auto`` - local first, cloud only as a fallback when local is unreachable.
    """

    name = "router"

    def __init__(self, local: AIProvider, cloud: AIProvider | None, mode: str, *, audit=None,
                 logger: logging.Logger | None = None) -> None:
        if mode not in ("local", "cloud", "auto"):
            raise ValueError(f"Invalid AI mode {mode!r}")
        self.local, self.cloud, self.mode = local, cloud, mode
        self._audit = audit
        self._logger = logger or logging.getLogger("karen.ai.router")
        self.last_provider = local.name

    @property
    def model(self) -> str:
        if self.mode == "cloud" and self.cloud is not None:
            return self.cloud.model
        return getattr(self.local, "model", "local")

    def describe(self) -> str:
        cloud = f"{self.cloud.name}/{self.cloud.model}" if self.cloud else "disabled"
        return f"mode={self.mode}; local={self.local.name}/{getattr(self.local, 'model', '?')}; cloud={cloud}"

    def _cloud_call(self, fn, messages, *args):
        if self.cloud is None:
            raise AIConnectionError("Cloud AI is disabled (set KAREN_CLOUD_ENABLED=true and an API key to allow it)")
        if self._audit is not None:
            self._audit.record_event("ai", "cloud_request", "allowed", actor="assistant",
                                     target=f"{self.cloud.name}/{self.cloud.model}",
                                     reason=f"User-enabled cloud AI; {len(messages)} messages sent after secret redaction")
        self.last_provider = self.cloud.name
        return getattr(self.cloud, fn)(messages, *args)

    def _route(self, fn: str, messages, *args):
        if self.mode == "cloud":
            return self._cloud_call(fn, messages, *args)
        try:
            self.last_provider = self.local.name
            return getattr(self.local, fn)(messages, *args)
        except _FALLBACK_ERRORS as exc:
            if self.mode == "auto" and self.cloud is not None:
                self._logger.warning("Local AI unavailable (%s); falling back to cloud", type(exc).__name__)
                return self._cloud_call(fn, messages, *args)
            raise

    def generate(self, messages):
        return self._route("generate", messages)

    def generate_stream(self, messages, on_token):
        return self._route("generate_stream", messages, on_token)

    def is_available(self) -> bool:
        if self.mode == "cloud":
            return self.cloud is not None
        return self.local.is_available() or (self.mode == "auto" and self.cloud is not None)

    def list_models(self) -> list[str]:
        models = [] if self.mode == "cloud" else self.local.list_models()
        return models + ([self.cloud.model] if self.cloud else [])

    def check_model(self) -> None:
        if self.mode == "cloud":
            if self.cloud is None:
                raise AIConnectionError("Cloud mode needs KAREN_CLOUD_ENABLED=true and ANTHROPIC_API_KEY")
            return
        try:
            self.local.check_model()
        except AIError:
            if self.mode == "auto" and self.cloud is not None:
                return
            raise

    def close(self) -> None:
        for p in (self.local, self.cloud):
            if p is not None:
                p.close()


def create_provider(config, *, env: dict | None = None, audit=None) -> AIProvider:
    """Build the provider for ``config.ai_mode`` (local-only unless cloud is explicitly enabled)."""
    import os

    from karen.ai.ollama import OllamaProvider
    from karen.config import _parse_env_file

    merged = {**_parse_env_file(__import__("pathlib").Path(".env")), **os.environ} if env is None else env
    local = OllamaProvider(config.local_model)
    enabled = str(merged.get("KAREN_CLOUD_ENABLED", "false")).strip().lower() in ("1", "true", "yes", "on")
    key = str(merged.get("ANTHROPIC_API_KEY", "")).strip()
    cloud = None
    if enabled and key:
        cloud = AnthropicProvider(key, str(merged.get("KAREN_CLOUD_MODEL", DEFAULT_CLOUD_MODEL)).strip()
                                  or DEFAULT_CLOUD_MODEL, timeout=float(config.local_model.timeout_seconds))
    if config.ai_mode == "local" or (config.ai_mode == "auto" and cloud is None):
        return local
    return HybridRouter(local, cloud, config.ai_mode, audit=audit)
