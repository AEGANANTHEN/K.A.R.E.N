"""KAREN health check (Day 7): ``python -m karen --doctor``.

Read-only diagnostics. The doctor never creates, migrates or modifies the
database, never downloads models and never prints secret values (it only
reports whether cloud API keys are set).
"""

from __future__ import annotations

import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from karen.config import KarenConfig, load_config

OK, WARN, FAIL = "OK", "WARN", "FAIL"


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    status: str
    detail: str


def _check_python() -> CheckResult:
    v = sys.version_info
    ok = (v.major, v.minor) == (3, 11)
    return CheckResult("Python version", OK if ok else WARN,
                       f"{v.major}.{v.minor}.{v.micro}" + ("" if ok else " (project targets 3.11)"))


def _check_venv() -> CheckResult:
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    return CheckResult("Virtual environment", OK if in_venv else WARN,
                       sys.prefix if in_venv else "not running inside a virtual environment (.venv)")


def _check_database(config: KarenConfig) -> list[CheckResult]:
    from karen.memory.migrations import CURRENT_SCHEMA_VERSION

    path = Path(config.database.path)
    if not path.exists():
        return [CheckResult("Database", WARN, f"{path} not found (created on first chat)")]
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        return [CheckResult("Database", FAIL, f"cannot open {path}: {exc}")]
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = 0
        if "schema_migrations" in tables:
            version = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
        convos = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] if "conversations" in tables else 0
        msgs = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] if "messages" in tables else 0
    except sqlite3.Error as exc:
        return [CheckResult("Database", FAIL, f"read failed: {exc}")]
    finally:
        conn.close()
    results = [CheckResult("Database integrity", OK if integrity == "ok" else FAIL, f"{path}: {integrity}")]
    if version == CURRENT_SCHEMA_VERSION:
        results.append(CheckResult("Schema version", OK, f"v{version}"))
    elif version < CURRENT_SCHEMA_VERSION:
        results.append(CheckResult("Schema version", WARN,
                                   f"v{version} < v{CURRENT_SCHEMA_VERSION} (migrated automatically on next start)"))
    else:
        results.append(CheckResult("Schema version", FAIL,
                                   f"v{version} is newer than this code (v{CURRENT_SCHEMA_VERSION})"))
    results.append(CheckResult("Stored data", OK, f"{convos} conversations, {msgs} messages"))
    return results


def _check_logs(config: KarenConfig) -> CheckResult:
    probe = Path(config.logging.directory).resolve()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent  # the directory is created on demand by its nearest existing parent
    writable = os.access(probe, os.W_OK)
    return CheckResult("Log directory", OK if writable else FAIL,
                       f"{config.logging.log_file_path} ({'writable' if writable else 'NOT writable'})")


def _check_ollama(config: KarenConfig, provider_factory: Callable | None = None) -> list[CheckResult]:
    from karen.ai import AIError, OllamaProvider

    try:
        provider = (provider_factory or OllamaProvider)(config.local_model)
    except ValueError as exc:
        return [CheckResult("Ollama config", FAIL, str(exc))]
    try:
        if not provider.is_available():
            return [CheckResult("Ollama service", FAIL,
                                f"not reachable at {config.local_model.base_url} - start the Ollama app")]
        results = [CheckResult("Ollama service", OK, f"reachable at {config.local_model.base_url}")]
        try:
            provider.check_model()
            results.append(CheckResult("AI model", OK, f"{config.local_model.model} installed"))
        except AIError as exc:
            results.append(CheckResult("AI model", FAIL, str(exc)))
        return results
    finally:
        provider.close()


def _check_speech(
    config: KarenConfig,
    tts_factory: Callable | None = None,
    stt_factory: Callable | None = None,
    mic_probe: Callable | None = None,
) -> list[CheckResult]:
    """Day 8: voice output/input readiness (never records or speaks)."""
    from karen.voice import SpeechError, WindowsTTS, create_stt_engine

    results: list[CheckResult] = []
    try:
        voice = (tts_factory or WindowsTTS)(config).select_voice()
        results.append(CheckResult("Text-to-speech", OK, f"{voice.name} ({voice.gender}, {voice.culture})"))
    except SpeechError as exc:
        results.append(CheckResult("Text-to-speech", FAIL, str(exc)))
    try:
        stt = (stt_factory or create_stt_engine)(config)
        ok = stt.is_available()
        if stt.name == "whisper":
            detail = (f"Whisper ({config.speech.whisper_model_dir}, offline)" if ok else
                      f"Whisper model/package missing in {config.speech.whisper_model_dir}")
        else:
            detail = f"Windows {config.speech.stt_culture} recognizer " + (
                "installed (offline dictation)" if ok else "NOT installed")
        results.append(CheckResult("Speech recognition", OK if ok else FAIL, detail))
    except SpeechError as exc:
        results.append(CheckResult("Speech recognition", FAIL, str(exc)))
    try:
        if mic_probe is None:
            from karen.voice import get_default_input_device
            device = get_default_input_device()
        else:
            device = mic_probe()
        results.append(CheckResult("Microphone", OK if device else WARN,
                                   getattr(device, "name", str(device)) if device else "no default input device"))
    except Exception as exc:  # noqa: BLE001 - audio backends raise varied errors
        results.append(CheckResult("Microphone", WARN, f"could not query devices: {type(exc).__name__}"))
    return results


def run_checks(
    config: KarenConfig | None = None,
    *,
    env_file: Path | str | None = None,
    provider_factory: Callable | None = None,
    include_speech: bool = False,
    tts_factory: Callable | None = None,
    stt_factory: Callable | None = None,
    mic_probe: Callable | None = None,
) -> list[CheckResult]:
    """Run all checks and return their results (never raises for expected problems)."""
    results = [_check_python(), _check_venv()]
    env_path = Path(env_file) if env_file is not None else Path(".env")
    results.append(CheckResult(".env file", OK if env_path.is_file() else WARN,
                               str(env_path) if env_path.is_file() else "not found (defaults in use)"))
    if config is None:
        try:
            config = load_config(env_file=env_path)
        except ValueError as exc:
            results.append(CheckResult("Configuration", FAIL, str(exc)))
            return results
    conv = config.conversation
    results.append(CheckResult(
        "Configuration", OK,
        f"ai_mode={config.ai_mode}, model={config.local_model.model}, timeout={config.local_model.timeout_seconds}s, "
        f"history={conv.max_history_messages} msgs/{conv.max_context_chars} chars",
    ))
    from karen.config import _parse_env_file

    merged = {**_parse_env_file(env_path), **os.environ}
    keys = [k for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY") if merged.get(k, "").strip()]
    results.append(CheckResult("Cloud API keys", OK,
                               ("set: " + ", ".join(keys)) if keys else "none set (offline-only)"))
    results.extend(_check_database(config))
    results.append(_check_logs(config))
    results.extend(_check_ollama(config, provider_factory))
    if include_speech:
        results.extend(_check_speech(config, tts_factory, stt_factory, mic_probe))
    return results


def format_report(results: list[CheckResult]) -> str:
    width = max(len(r.name) for r in results)
    lines = [f"  [{r.status:<4}] {r.name:<{width}}  {r.detail}" for r in results]
    fails = sum(r.status == FAIL for r in results)
    warns = sum(r.status == WARN for r in results)
    verdict = "READY" if not fails else "NOT READY"
    lines.append(f"\n  Result: {verdict} ({fails} failed, {warns} warnings, {len(results)} checks)")
    return "\n".join(lines)


def main() -> int:
    print("KAREN doctor (read-only health check)\n")
    results = run_checks(include_speech=True)
    print(format_report(results))
    return 1 if any(r.status == FAIL for r in results) else 0
