"""Start KAREN automatically when the user signs in to Windows.

Uses the per-user Run key (HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run):
no administrator rights, affects only this Windows account, fully reversible.
KAREN starts minimised to the system tray.
"""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "KAREN"


def launch_command(home: Path | None = None, *, minimized: bool = True) -> str:
    """Command line that starts KAREN (packaged exe, or pythonw -m karen.ui in a dev install)."""
    flags = " --minimized" if minimized else ""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"{flags}'
    exe = Path(sys.executable).resolve()
    pythonw = exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.is_file() else exe
    home = (home or Path.cwd()).resolve()
    return f'"{runner}" -m karen.ui{flags} --home "{home}"'


def quit_command(home: Path | None = None) -> str:
    """Command line that tells a running KAREN to turn itself off."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --quit'
    exe = Path(sys.executable).resolve()
    pythonw = exe.with_name("pythonw.exe")
    return f'"{pythonw if pythonw.is_file() else exe}" -m karen.ui --quit'


class AutoStart:
    """Read/modify the Run-key entry. ``registry`` is injectable for tests."""

    def __init__(self, registry=None) -> None:
        if registry is None:
            import winreg as registry  # noqa: PLW0127 - Windows only
        self._reg = registry

    def command(self) -> str | None:
        try:
            with self._reg.OpenKey(self._reg.HKEY_CURRENT_USER, RUN_KEY, 0, self._reg.KEY_READ) as key:
                value, _ = self._reg.QueryValueEx(key, VALUE_NAME)
                return str(value)
        except OSError:
            return None

    def is_enabled(self) -> bool:
        return self.command() is not None

    def enable(self, command: str) -> None:
        with self._reg.CreateKeyEx(self._reg.HKEY_CURRENT_USER, RUN_KEY, 0, self._reg.KEY_SET_VALUE) as key:
            self._reg.SetValueEx(key, VALUE_NAME, 0, self._reg.REG_SZ, command)

    def disable(self) -> None:
        try:
            with self._reg.OpenKey(self._reg.HKEY_CURRENT_USER, RUN_KEY, 0, self._reg.KEY_SET_VALUE) as key:
                self._reg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass
