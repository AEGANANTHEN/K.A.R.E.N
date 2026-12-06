"""Launch the KAREN desktop app:  python -m karen.ui"""

from __future__ import annotations

import datetime
import faulthandler
import os
import sys
import traceback


def _install_diagnostics() -> None:
    """Windowed builds have no console: send errors/crashes to logs/crash.log."""
    os.makedirs("logs", exist_ok=True)
    log = open(os.path.join("logs", "crash.log"), "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    log.write(f"\n=== KAREN start {datetime.datetime.now().isoformat(timespec='seconds')} ===\n")
    if sys.stderr is None:
        sys.stderr = log
    if sys.stdout is None:
        sys.stdout = log
    faulthandler.enable(log)

    def hook(exc_type, exc, tb):
        log.write("Unhandled exception:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))
    sys.excepthook = hook
    _install_diagnostics.log = log  # type: ignore[attr-defined]


def _note(message: str) -> None:
    log = getattr(_install_diagnostics, "log", None)
    if log is not None:
        log.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {message}\n")


def _parse_args(argv: list[str] | None):
    import argparse
    parser = argparse.ArgumentParser(prog="KAREN", add_help=True)
    parser.add_argument("--minimized", action="store_true", help="start hidden in the system tray")
    parser.add_argument("--quit", action="store_true", help="turn off a running KAREN and exit")
    parser.add_argument("--home", default=None, help="folder containing .env, data/ and logs/")
    args, _unknown = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    return args


def main(argv: list[str] | None = None) -> int:
    from karen.app import app_home

    args = _parse_args(argv)
    if args.home:
        os.chdir(args.home)                 # auto-start runs from System32; use the KAREN folder
    elif getattr(sys, "frozen", False):
        os.chdir(app_home())                # .env, data/ and logs/ live in %LOCALAPPDATA%\KAREN
    if getattr(sys, "frozen", False):
        example = os.path.join(getattr(sys, "_MEIPASS", ""), ".env.example")
        if not os.path.exists(".env") and os.path.exists(example):
            with open(example, encoding="utf-8") as src, open(".env", "w", encoding="utf-8") as dst:
                dst.write(src.read())

    from PySide6.QtWidgets import QApplication, QMessageBox

    from karen.ui.instance import InstanceServer, send_command

    qapp = QApplication.instance() or QApplication([sys.argv[0]])
    qapp.setApplicationName("KAREN")
    if args.quit:  # "Turn off KAREN" shortcut: tell the running instance to quit, never start a new one
        send_command("quit")
        return 0
    if send_command("show"):  # already running: bring that window to the front instead
        return 0
    _install_diagnostics()

    from karen.app import KarenApp

    qapp.setQuitOnLastWindowClosed(False)   # closing the window keeps KAREN in the tray
    qapp.aboutToQuit.connect(lambda: _note("Qt aboutToQuit"))
    try:
        app = KarenApp.create()
    except Exception as exc:  # noqa: BLE001 - show a readable startup error instead of crashing silently
        _note("Startup failed:\n" + traceback.format_exc())
        QMessageBox.critical(None, "KAREN could not start",
                             f"{exc}\n\nCheck your .env settings and run 'python -m karen --doctor'.")
        return 1

    from karen.ui.main_window import MainWindow
    autostart = None
    if os.name == "nt":
        from karen.autostart import AutoStart
        autostart = AutoStart()
    window = MainWindow(app, background=True, autostart=autostart)
    if window.tray is None:                 # no tray available: closing the window must quit
        window.background = False
        qapp.setQuitOnLastWindowClosed(True)
    server = InstanceServer(parent=window)
    server.command.connect(lambda cmd: window.bring_to_front() if cmd == "show" else window.turn_off())
    if not server.listen():
        _note("warning: could not open the single-instance channel")
    if args.minimized and window.tray is not None:
        _note("started minimised to the tray")
    else:
        window.show()
    _note("window shown")
    from PySide6.QtCore import QTimer
    QTimer.singleShot(3000, window.start_wake_if_configured)
    selftest = os.environ.get("KAREN_SELFTEST_WAV")
    if selftest:  # diagnostics: transcribe a WAV on a worker thread after the speech warm-up
        from PySide6.QtCore import QTimer

        def run_selftest():
            pipeline = window.app.voice()
            _note(f"selftest: engine={getattr(pipeline.stt, 'model_name', pipeline.stt.name)}")
            window.jobs.start(lambda sig, stop: pipeline.stt.transcribe(selftest),
                              on_done=lambda t: _note(f"selftest: heard {t.text!r} ({t.confidence:.2f})"),
                              on_failed=lambda m: _note(f"selftest: FAILED {m}"))
        QTimer.singleShot(6000, run_selftest)
    if os.environ.get("KAREN_IMPORT_PROBE"):  # diagnostics: import heavy modules one by one, logged
        import importlib

        from PySide6.QtCore import QTimer
        mods = ["tqdm", "huggingface_hub", "tokenizers", "onnxruntime", "av", "ctranslate2", "faster_whisper"]

        def step(i=0):
            if i < len(mods):
                _note(f"probe: importing {mods[i]}")
                try:
                    importlib.import_module(mods[i])
                    _note(f"probe: imported {mods[i]}")
                except Exception as exc:  # noqa: BLE001
                    _note(f"probe: FAILED {mods[i]}: {exc!r}")
                QTimer.singleShot(1500, lambda: step(i + 1))
        QTimer.singleShot(1500, step)
    try:
        code = qapp.exec()
        _note(f"event loop finished with code {code}")
        return code
    finally:
        app.close()


if __name__ == "__main__":
    sys.exit(main())
