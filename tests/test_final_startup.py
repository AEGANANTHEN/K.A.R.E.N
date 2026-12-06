"""Tests for automatic start, the single-instance on/off channel and the
'Turn KAREN off' behaviour. The Windows registry is replaced by a fake."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False

from karen.autostart import RUN_KEY, VALUE_NAME, AutoStart, launch_command, quit_command


class FakeKey:
    def __init__(self, reg, path): self.reg, self.path = reg, path
    def __enter__(self): return self
    def __exit__(self, *a): return False


class FakeWinreg:
    HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_SZ = "HKCU", 1, 2, 1

    def __init__(self):
        self.values: dict[tuple[str, str], str] = {}

    def OpenKey(self, root, path, res, access): return FakeKey(self, path)  # noqa: N802
    def CreateKeyEx(self, root, path, res, access): return FakeKey(self, path)  # noqa: N802

    def QueryValueEx(self, key, name):  # noqa: N802
        if (key.path, name) not in self.values:
            raise FileNotFoundError(name)
        return self.values[(key.path, name)], 1

    def SetValueEx(self, key, name, res, kind, value):  # noqa: N802
        self.values[(key.path, name)] = value

    def DeleteValue(self, key, name):  # noqa: N802
        if (key.path, name) not in self.values:
            raise FileNotFoundError(name)
        del self.values[(key.path, name)]


class TestAutoStart(unittest.TestCase):
    def test_enable_disable_roundtrip(self):
        reg = FakeWinreg()
        a = AutoStart(reg)
        self.assertFalse(a.is_enabled())
        cmd = launch_command(Path("C:/KAREN"))
        a.enable(cmd)
        self.assertTrue(a.is_enabled())
        self.assertEqual(reg.values[(RUN_KEY, VALUE_NAME)], cmd)
        a.disable()
        self.assertFalse(a.is_enabled())
        a.disable()  # idempotent

    def test_commands(self):
        cmd = launch_command(Path("C:/KAREN"))
        self.assertIn("-m karen.ui --minimized --home", cmd)
        self.assertIn("pythonw.exe", cmd.lower())
        self.assertIn("--quit", quit_command())
        self.assertNotIn("--minimized", launch_command(Path("C:/KAREN"), minimized=False))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestInstanceChannel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def pump(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.qapp.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    def _send_from_other_process(self, command, name):
        """Like the 'Turn off KAREN' shortcut: a separate process sends the command."""
        import subprocess
        import sys
        code = ("import sys; from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]); "
                "from karen.ui.instance import send_command; "
                "sys.exit(0 if send_command(sys.argv[1], name=sys.argv[2], timeout_ms=4000) else 3)")
        return subprocess.Popen([sys.executable, "-c", code, command, name])

    def test_show_and_quit_commands(self):
        from karen.ui.instance import InstanceServer, send_command
        name = f"KAREN-test-{os.getpid()}"
        self.assertFalse(send_command("show", name=name, timeout_ms=200))  # nothing running yet
        server = InstanceServer(name=name)
        self.assertTrue(server.listen())
        got = []
        server.command.connect(got.append)
        for expected in (["show"], ["show", "quit"]):
            proc = self._send_from_other_process(expected[-1], name)
            self.assertTrue(self.pump(lambda: got == expected and proc.poll() is not None, timeout=20))
            self.assertEqual(proc.returncode, 0)
        with self.assertRaises(ValueError):
            send_command("format_c", name=name)
        server.close()


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestPowerButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        from karen.ai import AIProvider, AIResponse
        from karen.app import KarenApp
        from karen.config import load_config
        from karen.memory import DatabaseManager
        from karen.ui.main_window import MainWindow

        class Echo(AIProvider):
            name, model = "fake", "fake"
            def is_available(self): return True
            def list_models(self): return []
            def check_model(self): pass
            def generate(self, m): return AIResponse("ok", "fake", "fake")

        self._tmp = tempfile.TemporaryDirectory()
        self.app = KarenApp(load_config(env_file="missing.env", environ={}), provider=Echo(),
                            db=DatabaseManager(Path(self._tmp.name) / "p.db"), env={})
        self.reg = FakeWinreg()
        self.win = MainWindow(self.app, check_status=False, confirm=lambda t, x: True, background=True,
                              autostart=AutoStart(self.reg))
        self.win.show()

    def tearDown(self):
        self.win._really_quit = True
        self.win.close()
        self.app.close()
        self._tmp.cleanup()

    def test_close_button_hides_to_tray_but_turn_off_quits(self):
        if self.win.tray is None:
            self.skipTest("no system tray in this environment")
        self.win.close()
        self.assertTrue(self.win.isHidden())
        self.assertFalse(self.win._really_quit)
        self.win.bring_to_front()
        self.assertTrue(self.win.isVisible())
        self.win.turn_off()
        self.assertTrue(self.win._really_quit)
        self.assertTrue(self.win.isHidden())
        actions = [e.action for e in self.app.session.audit.get_recent_events(limit=10)]
        self.assertIn("turn_off", actions)

    def test_autostart_checkbox_uses_registry(self):
        self.win.autostart_check.setChecked(True)
        cmd = self.reg.values[(RUN_KEY, VALUE_NAME)]
        self.assertIn("--minimized", cmd)
        self.win.autostart_check.setChecked(False)
        self.assertNotIn((RUN_KEY, VALUE_NAME), self.reg.values)

    def test_wake_on_start_setting(self):
        cwd = os.getcwd()
        os.chdir(self._tmp.name)
        try:
            self.win.wake_on_start_check.setChecked(True)
            self.assertIn("KAREN_WAKE_ON_START=true", Path(".env").read_text(encoding="utf-8"))
        finally:
            os.chdir(cwd)
        started = []
        self.win.toggle_wake = lambda on: started.append((on, self.win._auto_wake))
        self.win.wake_check.toggled.disconnect()
        self.win.wake_check.toggled.connect(self.win.toggle_wake)
        self.win.start_wake_if_configured()
        self.assertEqual(started, [(True, True)])  # no extra consent dialog: consent given in Settings

    def test_stop_listening(self):
        class Job:
            def __init__(self):
                import threading
                self.stop = threading.Event()
        job = Job()
        self.win.voice_job = job
        self.win.stop_listening()
        self.assertTrue(job.stop.is_set())


if __name__ == "__main__":
    unittest.main()
