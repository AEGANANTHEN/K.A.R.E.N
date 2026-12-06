"""Safe runner for KAREN's built-in Windows speech scripts (Day 8).

Security model
--------------
- Scripts are fixed constants defined in KAREN's source and passed with
  ``-EncodedCommand``; they are never built from user or model text.
- All data (text to speak, file paths, voice names) is sent as base64-encoded
  UTF-8 JSON over stdin, so no value can be interpreted as PowerShell code.
- Results come back as base64-encoded UTF-8 JSON on stdout.
- ``-NoProfile -NonInteractive`` avoids loading user profiles or prompting.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

PowerShellRunner = Callable[[str, dict, float], Any]


class SpeechError(RuntimeError):
    """A speech (TTS/STT) operation failed."""


class SpeechUnavailableError(SpeechError):
    """Built-in Windows speech is not available on this system."""


class SpeechTimeoutError(SpeechError):
    """A speech operation did not finish within the configured timeout."""


# Shared PowerShell prologue/epilogue: decode request from stdin, emit result.
PS_PROLOGUE = r"""
$ErrorActionPreference = 'Stop'
function Send-Result($obj) {
  $json = ConvertTo-Json -InputObject $obj -Compress -Depth 5
  [Console]::Out.Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)))
}
try {
  $raw = [Console]::In.ReadToEnd().Trim()
  $req = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($raw)) | ConvertFrom-Json
  Add-Type -AssemblyName System.Speech
"""

PS_EPILOGUE = r"""
} catch {
  Send-Result @{ error = $_.Exception.Message }
}
"""


def _powershell_exe() -> str:
    found = shutil.which("powershell.exe") or shutil.which("powershell")
    if found:
        return found
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    raise SpeechUnavailableError("Windows PowerShell was not found; built-in speech is unavailable")


def run_powershell(script_body: str, payload: dict, timeout: float) -> Any:
    """Run a constant speech script with ``payload`` delivered over stdin.

    Raises:
        SpeechUnavailableError: not on Windows / PowerShell missing.
        SpeechTimeoutError:     the script exceeded ``timeout`` seconds.
        SpeechError:            non-zero exit, malformed output or script error.
    """
    if os.name != "nt":
        raise SpeechUnavailableError("Built-in speech requires Windows")
    script = PS_PROLOGUE + script_body + PS_EPILOGUE
    encoded_script = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    stdin_data = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    try:
        proc = subprocess.run(
            [_powershell_exe(), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script],
            input=stdin_data,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise SpeechTimeoutError(f"Speech operation timed out after {timeout:.0f}s") from exc
    except OSError as exc:
        raise SpeechUnavailableError(f"Could not start PowerShell: {exc}") from exc
    if proc.returncode != 0:
        raise SpeechError(f"Speech helper exited with code {proc.returncode}: {(proc.stderr or '')[:200].strip()}")
    return decode_result(proc.stdout)


def decode_result(stdout: str) -> Any:
    """Decode the helper's base64 JSON output and surface script errors."""
    try:
        data = json.loads(base64.b64decode(stdout.strip(), validate=True).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise SpeechError("Speech helper returned malformed output") from exc
    if isinstance(data, dict) and data.get("error"):
        message = str(data["error"])[:200]
        if "not installed" in message.lower() or "no recognizer" in message.lower():
            raise SpeechUnavailableError(message)
        raise SpeechError(message)
    return data


def start_powershell(script: str) -> subprocess.Popen:
    """Start a long-running constant script with line-based stdin/stdout (Day 9).

    The caller exchanges one base64 line per message; the script is never
    built from user or model text.
    """
    if os.name != "nt":
        raise SpeechUnavailableError("Built-in speech requires Windows")
    encoded_script = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        return subprocess.Popen(
            [_powershell_exe(), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="ascii",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise SpeechUnavailableError(f"Could not start PowerShell: {exc}") from exc


def encode_line(payload: dict) -> str:
    """Encode one message for a line-based helper (base64 UTF-8 JSON, no newlines)."""
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
