"""KAREN desktop application (PySide6).

Every control calls the real backend (``karen.app.KarenApp``). Long operations
(AI replies, voice, file search, documents, vision) run in background jobs so
the window stays responsive. Sensitive actions show confirmation dialogs; the
microphone indicator turns red whenever audio is being recorded.
"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime, QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDateTimeEdit, QFileDialog, QFrame,
    QGraphicsOpacityEffect, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QSystemTrayIcon, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from karen.automation import ACTIONS, APPS, ActionRequest, parse_intent
from karen.documents import SUPPORTED_EXTENSIONS, DocumentError, load_document
from karen.governance.permissions import PermissionDecision
from karen.productivity import PRIORITIES, ProductivityError
from karen.session import SessionError
from karen.ui import theme
from karen.ui.workers import JobRunner


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def app_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(theme.ACCENT))
    p.setPen(Qt.NoPen)
    p.drawEllipse(2, 2, 60, 60)
    p.setPen(QColor("white"))
    f = QFont("Segoe UI", 28, QFont.Bold)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "K")
    p.end()
    return QIcon(pm)


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def button(text: str, slot=None, name: str | None = None, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def card() -> tuple[QFrame, QVBoxLayout]:
    fr = QFrame()
    fr.setObjectName("card")
    lay = QVBoxLayout(fr)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    return fr, lay


def fade_in(widget: QWidget, ms: int = 220) -> None:
    eff = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(eff)
    anim = QPropertyAnimation(eff, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.finished.connect(lambda: widget.setGraphicsEffect(None))
    anim.start()


def update_env_file(path: Path, updates: dict[str, str]) -> None:
    """Set KEY=VALUE pairs in a .env file, preserving every other line."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    seen = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in updates:
            lines[i] = f"{key}={updates[key]}"
            seen.add(key)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in seen]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# chat bubbles
# ---------------------------------------------------------------------------

class Bubble(QFrame):
    def __init__(self, role: str, text: str, name: str) -> None:
        super().__init__()
        self.role = role
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 3, 4, 3)
        inner = QFrame()
        inner.setObjectName("bubble")
        inner.setStyleSheet("QFrame#bubble {" + theme.BUBBLE_STYLE.get(role, theme.BUBBLE_STYLE["assistant"]) + "}"
                            " QLabel { background: transparent; border: none; padding: 0; }")
        box = QVBoxLayout(inner)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(3)
        who = {"user": "You", "assistant": name, "note": name, "error": "Problem"}.get(role, role)
        head = QLabel(who)
        head.setStyleSheet(f"color:{theme.MUTED}; font-size:8.5pt; font-weight:600;")
        self.body = QLabel()
        self.body.setTextFormat(Qt.PlainText)            # model text is never rendered as HTML
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setMinimumWidth(60)
        self.body.setText(text)
        box.addWidget(head)
        box.addWidget(self.body)
        inner.setMaximumWidth(720)
        inner.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        if role == "user":
            outer.addStretch(1)
            outer.addWidget(inner)
        else:
            outer.addWidget(inner)
            outer.addStretch(1)

        self._fit()

    def _fit(self) -> None:
        """Size the bubble to its text (wrapped labels otherwise collapse to a narrow column)."""
        fm = self.body.fontMetrics()
        longest = max((fm.horizontalAdvance(line) for line in self.body.text().splitlines()), default=0)
        self.body.setMinimumWidth(min(600, max(60, longest + 14)))

    def append(self, text: str) -> None:
        self.body.setText(self.body.text() + text)
        self._fit()

    def set_text(self, text: str) -> None:
        self.body.setText(text)
        self._fit()


class ChatView(QScrollArea):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.host = QWidget()
        self.host.setObjectName("chatHost")
        self.host.setStyleSheet(f"QWidget#chatHost {{ background: {theme.PANEL}; }}")
        self.viewport().setStyleSheet(f"background: {theme.PANEL};")
        self.lay = QVBoxLayout(self.host)
        self.lay.setContentsMargins(10, 10, 10, 10)
        self.lay.setSpacing(4)
        self.lay.addStretch(1)
        self.setWidget(self.host)
        self.verticalScrollBar().rangeChanged.connect(lambda *_: self.verticalScrollBar().setValue(
            self.verticalScrollBar().maximum()))

    def clear(self) -> None:
        while self.lay.count() > 1:
            item = self.lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def add(self, role: str, text: str, animate: bool = True) -> Bubble:
        b = Bubble(role, text, self.name)
        self.lay.insertWidget(self.lay.count() - 1, b)
        if animate:
            fade_in(b)
        return b

    def bubbles(self) -> list[Bubble]:
        return [self.lay.itemAt(i).widget() for i in range(self.lay.count() - 1)
                if isinstance(self.lay.itemAt(i).widget(), Bubble)]


# ---------------------------------------------------------------------------
# main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, app, *, check_status: bool = True, confirm=None, background: bool = False,
                 autostart=None) -> None:
        super().__init__()
        self.app = app
        self.background = background          # True: closing the window keeps KAREN in the tray
        self._really_quit = False
        self._tray_hint_shown = False
        self._auto_wake = False
        self._autostart = autostart
        self.cfg = app.config
        self.jobs = JobRunner()
        self.conversation_id: int | None = None
        self.busy = False
        self.speaker = None
        self.voice_job = None
        self.document = None
        self._confirm_override = confirm   # tests inject an automatic answer
        self.setWindowTitle(f"{self.cfg.assistant_name} - Personal AI Assistant")
        self.setWindowIcon(app_icon())
        self.resize(1280, 820)
        self.setMinimumSize(980, 640)
        self.setStyleSheet(theme.STYLESHEET)

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._build_sidebar())
        right = QVBoxLayout()
        right.setContentsMargins(18, 14, 18, 14)
        right.setSpacing(12)
        right.addLayout(self._build_statusbar())
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)

        self.pages = {}
        for key, builder in (("chat", self._page_chat), ("tasks", self._page_tasks), ("docs", self._page_docs),
                             ("security", self._page_security), ("desktop", self._page_desktop),
                             ("memory", self._page_memory), ("settings", self._page_settings)):
            page = builder()
            self.pages[key] = page
            self.stack.addWidget(page)
        self.nav_buttons["chat"].setChecked(True)

        self._setup_tray()
        self.reminder_timer = QTimer(self)
        self.reminder_timer.timeout.connect(self.check_reminders)
        self.reminder_timer.start(15000)
        self.refresh_conversations()
        self.refresh_tasks()
        self.chat.add("note", f"Hello! I'm {self.cfg.assistant_name}. Type a message, press the microphone to talk, "
                              "or try: 'remind me to stretch in 20 minutes', 'is https://example.com safe?', "
                              "'open notepad', 'daily briefing'.", animate=False)
        if check_status:
            self.refresh_status()
            QTimer.singleShot(800, self.warm_up_speech)

    def warm_up_speech(self) -> None:
        """Load the speech-recognition model once on the GUI (main) thread.

        In the packaged app, importing the native Whisper stack for the first time
        on a worker thread closed the application; doing it here is safe and makes
        the first voice turn fast. Blocks the UI for a few seconds at startup.
        """
        pipeline = self.app.voice()
        if pipeline is None:
            self.speech_pill.setText("Speech: unavailable")
            self.speech_pill.setToolTip(self.app.voice_error or "")
            return
        stt = pipeline.stt
        name = getattr(stt, "model_name", stt.name)
        if hasattr(stt, "preload") and stt.is_available():
            self.speech_pill.setText(f"Speech: loading {name}...")
            QApplication.processEvents()
            try:
                stt.preload()
            except Exception as exc:  # noqa: BLE001
                self.speech_pill.setText("Speech: model failed to load")
                self.speech_pill.setToolTip(str(exc))
                return
        self.speech_pill.setText(f"Speech: {stt.name} {name if name != stt.name else ''}".strip() + " ready")
        self.speech_pill.setStyleSheet(f"border-color:{theme.OK};")
        self._load_voices()

    # -- layout pieces -----------------------------------------------------
    def _build_sidebar(self) -> QWidget:
        side = QWidget(objectName="sidebar")
        side.setFixedWidth(210)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 18, 14, 14)
        v.setSpacing(4)
        v.addWidget(label(self.cfg.assistant_name, "brand"))
        v.addWidget(label("Hybrid Intelligent Personal\nAI Voice Assistant", "brandSub"))
        v.addSpacing(18)
        self.nav_buttons = {}
        group = QButtonGroup(self)
        for key, text in (("chat", "Chat"), ("tasks", "Tasks && Reminders"), ("docs", "Documents && Vision"),
                          ("security", "Security Guardian"), ("desktop", "Desktop Actions"),
                          ("memory", "Memory && Audit"), ("settings", "Settings")):
            b = button(text, name="nav")
            b.setCheckable(True)
            group.addButton(b)
            b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            self.nav_buttons[key] = b
            v.addWidget(b)
        v.addStretch(1)
        self.state_label = label("Idle", "muted")
        v.addWidget(label("Assistant state", "muted"))
        v.addWidget(self.state_label)
        v.addSpacing(10)
        self.power_btn = button("\u23FB  Turn KAREN off", self.turn_off, "danger",
                                "Quit KAREN completely: stops listening, releases the microphone and exits "
                                "(use before a proctored exam). Start again from the 'KAREN' shortcut.")
        v.addWidget(self.power_btn)
        return side

    def _build_statusbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.model_pill = label("AI: checking...", "pill")
        self.mic_pill = label("Mic: off", "pill")
        self.cloud_pill = label("Cloud: " + ("on" if "enabled" in self.app.cloud_status() else "off"), "pill")
        self.cloud_pill.setToolTip(self.app.cloud_status())
        self.speech_pill = label("Speech: starting...", "pill")
        for p in (self.model_pill, self.speech_pill, self.mic_pill, self.cloud_pill):
            row.addWidget(p)
        row.addStretch(1)
        self.wake_check = QCheckBox('"Hey KAREN" wake word')
        self.wake_check.setToolTip("Opt-in: listens for 'Hey KAREN' locally. Audio is transcribed on this PC and "
                                   "deleted immediately. The microphone indicator stays on while active.")
        self.wake_check.toggled.connect(self.toggle_wake)
        row.addWidget(self.wake_check)
        return row

    def show_page(self, key: str) -> None:
        self.nav_buttons[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        if key == "memory":
            self.refresh_memory()
        elif key == "tasks":
            self.refresh_tasks()
        elif key == "desktop":
            self.refresh_action_history()

    def set_state(self, state: str) -> None:
        colors = {"Idle": theme.MUTED, "Thinking": theme.ACCENT_2, "Speaking": theme.ACCENT, "Listening": theme.DANGER,
                  "Waiting for wake word": theme.WARN}
        self.state_label.setText(state)
        self.state_label.setStyleSheet(f"color:{colors.get(state, theme.TEXT)}; font-weight:600;")

    def set_mic(self, state: str) -> None:
        """state: off | recording | wake"""
        text = {"off": "Mic: off", "recording": "Mic: RECORDING", "wake": "Mic: listening for wake word"}[state]
        color = {"off": theme.BORDER, "recording": theme.DANGER, "wake": theme.WARN}[state]
        self.mic_pill.setText(text)
        self.mic_pill.setStyleSheet(f"border-color:{color}; color:{theme.TEXT if state == 'off' else color};")
        self.mic_button.setProperty("active", state == "recording")
        self.mic_button.style().unpolish(self.mic_button)
        self.mic_button.style().polish(self.mic_button)

    def ask(self, title: str, text: str, details: str = "") -> bool:
        if self._confirm_override is not None:
            return bool(self._confirm_override(title, text))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(title)
        box.setText(text)
        if details:
            box.setDetailedText(details)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        return box.exec() == QMessageBox.Yes

    def info(self, title: str, text: str) -> None:
        if self._confirm_override is None:
            QMessageBox.information(self, title, text)

    # -- status ------------------------------------------------------------
    def refresh_status(self) -> None:
        def work(sig, stop):
            return self.app.ai_status()

        def done(res):
            ok, text = res
            self.model_pill.setText(("AI: ready - " if ok else "AI: unavailable - ") + text[:60])
            self.model_pill.setStyleSheet(f"border-color:{theme.OK if ok else theme.DANGER};")
            self.model_pill.setToolTip(text)
        self.jobs.start(work, on_done=done, on_failed=lambda e: self.model_pill.setText("AI: error"))

    # =====================================================================
    # CHAT
    # =====================================================================
    def _page_chat(self) -> QWidget:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        left_card, left = card()
        left_card.setFixedWidth(290)
        left.addWidget(label("Conversations", "h1"))
        self.convo_list = QListWidget()
        self.convo_list.setWordWrap(True)
        self.convo_list.setTextElideMode(Qt.ElideRight)
        self.convo_list.itemClicked.connect(self.open_selected_conversation)
        self.convo_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.convo_list.customContextMenuRequested.connect(self._convo_menu)
        left.addWidget(self.convo_list, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        for b in (button("New", self.new_conversation, "primary"), button("Rename", self.rename_conversation),
                  button("Delete", self.delete_conversation, "danger")):
            b.setStyleSheet("padding: 7px 8px;")
            row.addWidget(b)
        left.addLayout(row)
        h.addWidget(left_card)

        center_card, center = card()
        self.chat = ChatView(self.cfg.assistant_name)
        center.addWidget(self.chat, 1)
        controls = QHBoxLayout()
        self.speak_check = QCheckBox("Speak replies")
        self.speak_check.setChecked(self.cfg.speech.speak_replies)
        self.stop_speech_btn = button("Stop speaking", self.stop_speaking)
        self.stop_speech_btn.setEnabled(False)
        self.talk_btn = button("Hands-free talk", self.toggle_talk,
                               tip="Continuous conversation: listen -> answer aloud -> listen. Say 'stop listening'.")
        self.talk_btn.setCheckable(True)
        controls.addWidget(self.speak_check)
        controls.addWidget(self.stop_speech_btn)
        controls.addStretch(1)
        controls.addWidget(self.talk_btn)
        center.addLayout(controls)
        inp = QHBoxLayout()
        self.mic_button = button("\U0001F3A4", self.push_to_talk, "mic",
                                 "Push to talk: records until you pause (the mic indicator turns red)")
        self.input = QLineEdit()
        self.input.setPlaceholderText(f"Message {self.cfg.assistant_name}...")
        self.input.returnPressed.connect(self.send_clicked)
        self.send_btn = button("Send", self.send_clicked, "primary")
        inp.addWidget(self.mic_button)
        inp.addWidget(self.input, 1)
        inp.addWidget(self.send_btn)
        center.addLayout(inp)
        h.addWidget(center_card, 1)
        return page

    def _convo_menu(self, pos) -> None:
        if self.convo_list.itemAt(pos) is None:
            return
        menu = QMenu(self)
        menu.addAction("Rename", self.rename_conversation)
        menu.addAction("Delete", self.delete_conversation)
        menu.exec(self.convo_list.mapToGlobal(pos))

    def refresh_conversations(self) -> None:
        self.convo_list.clear()
        for c in self.app.session.list_conversations(limit=50):
            title = c.title if len(c.title) <= 34 else c.title[:33] + "..."
            item = QListWidgetItem(f"{title}\n{c.updated_at[:16].replace('T', ' ')} - {c.message_count} msgs")
            item.setData(Qt.UserRole, c.id)
            self.convo_list.addItem(item)
            if c.id == self.conversation_id:
                item.setSelected(True)

    def new_conversation(self) -> None:
        self.conversation_id = None
        self.chat.clear()
        self.chat.add("note", "New conversation started.")
        self.convo_list.clearSelection()

    def open_selected_conversation(self, item: QListWidgetItem) -> None:
        if self.busy:
            return
        cid = item.data(Qt.UserRole)
        try:
            history = self.app.session.open_conversation(cid)
        except SessionError as exc:
            self.chat.add("error", str(exc))
            return
        self.conversation_id = cid
        self.chat.clear()
        for m in self.app.session.memory.get_conversation_history(cid):
            if m.role in ("user", "assistant"):
                self.chat.add(m.role, m.content, animate=False)
        if not history:
            self.chat.add("note", "This conversation is empty.")

    def _selected_cid(self) -> int | None:
        item = self.convo_list.currentItem()
        return item.data(Qt.UserRole) if item else self.conversation_id

    def rename_conversation(self) -> None:
        cid = self._selected_cid()
        if cid is None:
            return
        title, ok = QInputDialog.getText(self, "Rename conversation", "New title:")
        if ok and title.strip():
            try:
                self.app.session.rename_conversation(cid, title)
            except SessionError as exc:
                self.chat.add("error", str(exc))
            self.refresh_conversations()

    def delete_conversation(self) -> None:
        cid = self._selected_cid()
        if cid is None:
            return
        if not self.ask("Delete conversation", f"Permanently delete conversation {cid} and all its messages?"):
            return
        try:
            self.app.session.delete_conversation(cid, confirmed=True)
        except SessionError as exc:
            self.chat.add("error", str(exc))
            return
        if cid == self.conversation_id:
            self.new_conversation()
        self.refresh_conversations()

    # -- sending -----------------------------------------------------------
    def send_clicked(self) -> None:
        text = self.input.text().strip()
        if not text or self.busy:
            return
        self.input.clear()
        self.send_text(text)

    def confirm_action(self, request: ActionRequest) -> bool:
        details = ""
        if request.action == "organize_folder":
            try:
                moves = self.app.actions.plan_organize(request.params["path"])
            except Exception as exc:  # noqa: BLE001
                moves, details = [], str(exc)
            details = details or "\n".join(f"{a.name}  ->  {b.parent.name}/{b.name}" for a, b in moves[:200])
            if not moves:
                return True
            text = (f"{request.describe()}.\n\n{len(moves)} files will be moved into sub-folders. "
                    "Nothing will be deleted and you can undo it.\n\nAllow this?")
        else:
            text = f"{self.cfg.assistant_name} wants to:\n\n{request.describe()}\n\nAllow this?"
        return self.ask("Permission required", text, details)

    def send_text(self, text: str, *, speak: bool | None = None) -> None:
        self.chat.add("user", text)
        request = parse_intent(text, resolve_folder=self.app.actions.resolve_folder_name)
        if request is not None and ACTIONS[request.action].risk == "read":
            self._set_busy(True, "Thinking")

            def work(sig, stop):
                return self.app.handle_command(text, confirm=lambda r: False)
            self.jobs.start(work, on_done=self._command_done, on_failed=self._turn_failed)
            return
        try:
            reply = self.app.handle_command(text, confirm=self.confirm_action)
        except Exception as exc:  # noqa: BLE001
            self.chat.add("error", f"That command failed: {exc}")
            return
        if reply is not None:
            self._command_done(reply)
            return
        self._ai_turn(text, speak=self.speak_check.isChecked() if speak is None else speak)

    def _command_done(self, reply) -> None:
        self._set_busy(False)
        if reply is None:
            return
        self.chat.add("note" if reply.kind != "error" else "error", reply.text)
        if reply.kind in ("task", "reminder"):
            self.refresh_tasks()
        if reply.kind == "action":
            self.refresh_action_history()
        if self.speak_check.isChecked() and reply.kind in ("reminder", "task", "briefing"):
            self._speak_text(reply.text)

    def _set_busy(self, busy: bool, state: str = "Idle") -> None:
        self.busy = busy
        self.send_btn.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.mic_button.setEnabled(not busy)
        self.set_state(state if busy else "Idle")

    def _ai_turn(self, text: str, *, speak: bool) -> None:
        self._set_busy(True, "Thinking")
        bubble = self.chat.add("assistant", "")
        pipeline = self.app.voice() if speak else None
        speaker = pipeline.open_speaker() if pipeline is not None else None
        self.speaker = speaker
        self.stop_speech_btn.setEnabled(speaker is not None)
        cid = self.conversation_id

        def work(sig, stop):
            def on_token(chunk):
                sig.token.emit(chunk)
                if speaker is not None:
                    speaker.feed(chunk)
            try:
                ctx = self.app.session.process_message(text, conversation_id=cid, on_token=on_token)
            except SessionError:
                if speaker is not None:
                    speaker.stop()
                raise
            if speaker is not None:
                sig.event.emit("speaking", None)
                speaker.finish(timeout=self.cfg.speech.timeout_seconds * 5)
            return ctx

        def done(ctx):
            self.conversation_id = ctx.conversation_id
            bubble.set_text(ctx.ai_response)
            self.speaker = None
            self.stop_speech_btn.setEnabled(False)
            self._set_busy(False)
            self.refresh_conversations()

        def failed(msg):
            bubble.deleteLater()
            self.speaker = None
            self.stop_speech_btn.setEnabled(False)
            self._turn_failed(msg + "  (nothing was saved; try again)")

        self.jobs.start(work, on_done=done, on_failed=failed, on_token=bubble.append,
                        on_event=lambda kind, _: self.set_state("Speaking") if kind == "speaking" else None)

    def _turn_failed(self, msg: str) -> None:
        self.chat.add("error", msg)
        self._set_busy(False)

    def stop_speaking(self) -> None:
        if self.speaker is not None:
            self.speaker.stop()
            self.chat.add("note", "(stopped speaking)")

    def _speak_text(self, text: str) -> None:
        pipeline = self.app.voice()
        if pipeline is None:
            return
        speaker = pipeline.open_speaker()
        if speaker is None:
            return
        self.speaker = speaker
        self.stop_speech_btn.setEnabled(True)

        def work(sig, stop):
            speaker.say(text)
            speaker.finish(timeout=120)
        self.jobs.start(work, on_done=lambda *_: self.stop_speech_btn.setEnabled(False),
                        on_failed=lambda *_: self.stop_speech_btn.setEnabled(False))

    # -- voice -------------------------------------------------------------
    def _voice_or_warn(self):
        pipeline = self.app.voice()
        if pipeline is None:
            self.chat.add("error", f"Voice is unavailable: {self.app.voice_error or 'unknown error'}")
        return pipeline

    def push_to_talk(self) -> None:
        if self.busy or self.voice_job is not None:
            return
        pipeline = self._voice_or_warn()
        if pipeline is None:
            return
        self._set_busy(True, "Listening")
        self.set_mic("recording")

        def work(sig, stop):
            return pipeline.listen(explicit_user_consent=True, until_silence=True)  # the click is the consent

        def done(heard):
            self.set_mic("off")
            self._set_busy(False)
            if pipeline.needs_confirmation(heard):
                self.input.setText(heard.text)
                self.input.setFocus()
                self.chat.add("note", f"I heard (confidence {heard.confidence:.2f}): \"{heard.text}\" - "
                                      "edit it if needed and press Send.")
            else:
                self.send_text(heard.text)

        def failed(msg):
            self.set_mic("off")
            self._turn_failed(msg)
        self.jobs.start(work, on_done=done, on_failed=failed)

    def toggle_talk(self, on: bool) -> None:
        if not on:
            if self.voice_job is not None:
                self.voice_job.stop.set()
                self.chat.add("note", "Hands-free mode will stop after the current step.")
            return
        if self.busy or self.voice_job is not None:
            self.talk_btn.setChecked(False)
            return
        pipeline = self._voice_or_warn()
        if pipeline is None or not self.ask(
                "Hands-free conversation",
                "Start hands-free mode? I will listen after every reply until you say 'stop listening', stay quiet "
                "twice, or press the button again. The microphone indicator stays red while recording."):
            self.talk_btn.setChecked(False)
            return
        self._run_voice_loop(pipeline, wake=False)

    def toggle_wake(self, on: bool) -> None:
        if not on:
            if self.voice_job is not None:
                self.voice_job.stop.set()
            return
        if self.voice_job is not None:
            self.wake_check.setChecked(False)
            return
        pipeline = self._voice_or_warn()
        auto, self._auto_wake = self._auto_wake, False
        if pipeline is None or not auto and not self.ask(
                "Enable wake word", "Listen for 'Hey KAREN'? The microphone stays on (indicator shown) and every short "
                "segment is transcribed locally on this PC and deleted immediately. Nothing is uploaded. "
                "Untick the box to stop."):
            self.wake_check.blockSignals(True)
            self.wake_check.setChecked(False)
            self.wake_check.blockSignals(False)
            return
        self._run_voice_loop(pipeline, wake=True)

    def _run_voice_loop(self, pipeline, *, wake: bool) -> None:
        from karen.chat import is_stop_phrase
        from karen.voice.pipeline import VoiceError, VoiceErrorKind
        threshold = self.cfg.speech.auto_send_confidence
        check_conf = self.cfg.speech.voice_confirm != "never"
        self._set_busy(True, "Waiting for wake word" if wake else "Listening")
        self.talk_btn.setEnabled(False if wake else True)

        def work(sig, stop):
            misses = 0
            while not stop.is_set():
                text = None
                if wake:
                    sig.event.emit("mic", "wake")
                    rest = pipeline.wait_for_wake_word(stop=stop, explicit_user_consent=True)
                    if rest is None:
                        break
                    sig.event.emit("note", "Wake word heard.")
                    if rest:
                        text = rest
                    else:
                        self._speak_blocking(pipeline, "Yes?")
                if text is None:
                    sig.event.emit("mic", "recording")
                    try:
                        heard = pipeline.listen(explicit_user_consent=True, until_silence=True)
                    except VoiceError as exc:
                        sig.event.emit("mic", "off")
                        if exc.kind != VoiceErrorKind.NO_SPEECH:
                            sig.event.emit("error", str(exc))
                            break
                        misses += 1
                        if not wake and misses >= 2:
                            sig.event.emit("note", "I didn't hear anything twice - leaving hands-free mode.")
                            break
                        continue
                    sig.event.emit("mic", "off")
                    misses = 0
                    if check_conf and heard.confidence < threshold:
                        sig.event.emit("note", f"(not clear enough: \"{heard.text}\")")
                        self._speak_blocking(pipeline, "Sorry, I didn't catch that clearly. Could you say it again?")
                        continue
                    text = heard.text
                if is_stop_phrase(text):
                    sig.event.emit("user", text)
                    sig.event.emit("note", "Leaving hands-free mode.")
                    break
                sig.event.emit("user", text)

                def voice_confirm(req, _sig=sig):
                    desc = req.describe()
                    question = f"Do you want me to {desc[0].lower()}{desc[1:]}? Please say yes or no."
                    _sig.event.emit("note", "Permission needed (answer by voice): " + desc)
                    _sig.event.emit("state", "Speaking")
                    ok = pipeline.confirm_by_voice(
                        question, on_listening=lambda: (_sig.event.emit("mic", "recording"),
                                                        _sig.event.emit("state", "Listening")))
                    _sig.event.emit("mic", "off")
                    _sig.event.emit("note", "You said yes." if ok else "Cancelled - nothing was changed.")
                    return ok
                try:
                    reply = self.app.handle_command(text, confirm=voice_confirm)
                except Exception as exc:  # noqa: BLE001
                    reply = None
                    sig.event.emit("error", f"That command failed: {exc}")
                    continue
                if reply is not None:  # handled locally: tasks, reminders, URL checks, desktop actions
                    sig.event.emit("note" if reply.kind != "error" else "error", reply.text)
                    sig.event.emit("refresh", None)
                    sig.event.emit("state", "Speaking")
                    self._speak_blocking(pipeline, reply.text.split("\n")[0])
                    sig.event.emit("state", "Waiting for wake word" if wake else "Listening")
                    continue
                sig.event.emit("state", "Thinking")
                speaker = pipeline.open_speaker()
                self.speaker = speaker
                sig.event.emit("assistant_start", None)

                def on_token(chunk, _sp=speaker):
                    sig.token.emit(chunk)
                    if _sp is not None:
                        _sp.feed(chunk)
                try:
                    ctx = self.app.session.process_message(text, conversation_id=self.conversation_id,
                                                           on_token=on_token)
                    self.conversation_id = ctx.conversation_id
                    sig.event.emit("assistant_done", ctx.ai_response)
                except SessionError as exc:
                    if speaker is not None:
                        speaker.stop()
                    sig.event.emit("assistant_failed", str(exc))
                    continue
                if speaker is not None:
                    sig.event.emit("state", "Speaking")
                    speaker.finish(timeout=self.cfg.speech.timeout_seconds * 5)
                self.speaker = None
                sig.event.emit("state", "Waiting for wake word" if wake else "Listening")
            return None

        self._live_bubble = None

        def on_event(kind, payload):
            if kind == "mic":
                self.set_mic(payload)
                if payload == "recording":
                    self.set_state("Listening")
            elif kind == "state":
                self.set_state(payload)
            elif kind == "note":
                self.chat.add("note", payload)
            elif kind == "error":
                self.chat.add("error", payload)
            elif kind == "user":
                self.chat.add("user", payload)
            elif kind == "assistant_start":
                self._live_bubble = self.chat.add("assistant", "")
                self.stop_speech_btn.setEnabled(True)
            elif kind == "assistant_done" and self._live_bubble is not None:
                self._live_bubble.set_text(payload)
                self.refresh_conversations()
            elif kind == "refresh":
                self.refresh_tasks()
                self.refresh_action_history()
            elif kind == "assistant_failed":
                if self._live_bubble is not None:
                    self._live_bubble.deleteLater()
                self.chat.add("error", payload)

        def finished(*_):
            self.voice_job = None
            self.set_mic("off")
            self._set_busy(False)
            self.stop_speech_btn.setEnabled(False)
            self.talk_btn.setEnabled(True)
            self.talk_btn.setChecked(False)
            self.wake_check.blockSignals(True)
            self.wake_check.setChecked(False)
            self.wake_check.blockSignals(False)

        def failed(msg):
            self.chat.add("error", msg)
            finished()

        self.voice_job = self.jobs.start(
            work, on_done=finished, on_failed=failed, on_event=on_event,
            on_token=lambda chunk: self._live_bubble.append(chunk) if self._live_bubble else None)

    def _speak_blocking(self, pipeline, text: str) -> None:
        speaker = pipeline.open_speaker()
        if speaker is not None:
            speaker.say(text)
            speaker.finish(timeout=60)

    # =====================================================================
    # TASKS & REMINDERS
    # =====================================================================
    def _page_tasks(self) -> QWidget:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        tcard, t = card()
        t.addWidget(label("Tasks", "h1"))
        form = QHBoxLayout()
        self.task_title = QLineEdit(placeholderText="New task...")
        self.task_title.returnPressed.connect(self.add_task)
        self.task_priority = QComboBox()
        self.task_priority.addItems(list(PRIORITIES))
        self.task_priority.setCurrentText("normal")
        self.task_due_on = QCheckBox("Due")
        self.task_due = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.task_due.setCalendarPopup(True)
        self.task_due.setDisplayFormat("dd MMM yyyy HH:mm")
        form.addWidget(self.task_title, 1)
        form.addWidget(self.task_priority)
        form.addWidget(self.task_due_on)
        form.addWidget(self.task_due)
        form.addWidget(button("Add", self.add_task, "primary"))
        t.addLayout(form)
        self.task_table = QTableWidget(0, 4)
        self.task_table.setHorizontalHeaderLabels(["Done", "Task", "Priority", "Due"])
        self.task_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.task_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.task_table.itemChanged.connect(self._task_item_changed)
        t.addWidget(self.task_table, 1)
        row = QHBoxLayout()
        self.show_done = QCheckBox("Show completed")
        self.show_done.toggled.connect(self.refresh_tasks)
        row.addWidget(self.show_done)
        row.addStretch(1)
        row.addWidget(button("Edit", self.edit_task))
        row.addWidget(button("Delete", self.delete_task, "danger"))
        t.addLayout(row)
        h.addWidget(tcard, 3)

        rcard, r = card()
        r.addWidget(label("Reminders", "h1"))
        self.rem_msg = QLineEdit(placeholderText="Remind me to...")
        self.rem_when = QLineEdit(placeholderText="in 10 minutes / at 17:30 / tomorrow 9am")
        r.addWidget(self.rem_msg)
        rr = QHBoxLayout()
        rr.addWidget(self.rem_when, 1)
        rr.addWidget(button("Set", self.add_reminder, "primary"))
        r.addLayout(rr)
        self.rem_list = QListWidget()
        r.addWidget(self.rem_list, 1)
        rb = QHBoxLayout()
        rb.addWidget(button("Delete", self.delete_reminder, "danger"))
        rb.addStretch(1)
        r.addLayout(rb)
        r.addWidget(label("Daily briefing", "h1"))
        self.briefing_text = QPlainTextEdit(readOnly=True)
        self.briefing_text.setMaximumHeight(140)
        r.addWidget(self.briefing_text)
        r.addWidget(button("Generate briefing", self.show_briefing))
        h.addWidget(rcard, 2)
        return page

    def refresh_tasks(self) -> None:
        if not hasattr(self, "task_table"):
            return
        self.task_table.blockSignals(True)
        tasks = self.app.productivity.list_tasks(None if self.show_done.isChecked() else "open")
        self.task_table.setRowCount(len(tasks))
        for i, tk in enumerate(tasks):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Checked if tk.status == "done" else Qt.Unchecked)
            chk.setData(Qt.UserRole, tk.id)
            title = QTableWidgetItem(tk.title + ("  (overdue)" if tk.is_overdue else ""))
            if tk.is_overdue:
                title.setForeground(QColor(theme.DANGER))
            self.task_table.setItem(i, 0, chk)
            self.task_table.setItem(i, 1, title)
            self.task_table.setItem(i, 2, QTableWidgetItem(tk.priority))
            self.task_table.setItem(i, 3, QTableWidgetItem(
                tk.due_at.astimezone().strftime("%d %b %H:%M") if tk.due_at else ""))
        self.task_table.blockSignals(False)
        self.rem_list.clear()
        for rm in self.app.productivity.list_reminders():
            item = QListWidgetItem(f"{rm.remind_at.astimezone().strftime('%a %d %b %H:%M')}  -  {rm.message}")
            item.setData(Qt.UserRole, rm.id)
            self.rem_list.addItem(item)

    def _task_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        try:
            self.app.productivity.complete_task(item.data(Qt.UserRole), item.checkState() == Qt.Checked)
        except ProductivityError as exc:
            self.info("Task", str(exc))
        QTimer.singleShot(0, self.refresh_tasks)

    def _selected_task_id(self) -> int | None:
        row = self.task_table.currentRow()
        item = self.task_table.item(row, 0) if row >= 0 else None
        return item.data(Qt.UserRole) if item else None

    def add_task(self) -> None:
        title = self.task_title.text().strip()
        if not title:
            return
        due = self.task_due.dateTime().toPython() if self.task_due_on.isChecked() else None
        try:
            self.app.productivity.add_task(title, priority=self.task_priority.currentText(), due_at=due)
        except ProductivityError as exc:
            self.info("Task", str(exc))
            return
        self.task_title.clear()
        self.refresh_tasks()

    def edit_task(self) -> None:
        tid = self._selected_task_id()
        if tid is None:
            return
        current = self.app.productivity.tasks.get(tid)
        title, ok = QInputDialog.getText(self, "Edit task", "Title:", text=current.title)
        if not ok:
            return
        prio, ok = QInputDialog.getItem(self, "Edit task", "Priority:", list(PRIORITIES),
                                        list(PRIORITIES).index(current.priority), False)
        if ok:
            try:
                self.app.productivity.update_task(tid, title=title, priority=prio)
            except ProductivityError as exc:
                self.info("Task", str(exc))
            self.refresh_tasks()

    def delete_task(self) -> None:
        tid = self._selected_task_id()
        if tid is not None and self.ask("Delete task", f"Delete task #{tid}?"):
            self.app.productivity.delete_task(tid)
            self.refresh_tasks()

    def add_reminder(self) -> None:
        msg, when = self.rem_msg.text().strip(), self.rem_when.text().strip()
        if not msg or not when:
            self.info("Reminder", "Please enter what to remind you about and when.")
            return
        try:
            r = self.app.productivity.add_reminder(msg, when)
        except ProductivityError as exc:
            self.info("Reminder", str(exc))
            return
        self.rem_msg.clear()
        self.rem_when.clear()
        self.refresh_tasks()
        self.statusBar().showMessage(f"Reminder set for {r.remind_at.astimezone().strftime('%a %d %b %H:%M')}", 5000)

    def delete_reminder(self) -> None:
        item = self.rem_list.currentItem()
        if item is not None:
            self.app.productivity.delete_reminder(item.data(Qt.UserRole))
            self.refresh_tasks()

    def show_briefing(self) -> None:
        text = self.app.productivity.briefing(self.cfg.assistant_name)
        self.briefing_text.setPlainText(text)
        if self.speak_check.isChecked():
            self._speak_text(text)

    def check_reminders(self) -> list:
        due = self.app.productivity.pop_due_reminders()
        for r in due:
            msg = f"Reminder: {r.message}"
            self.chat.add("note", msg)
            if self.tray is not None:
                self.tray.showMessage(self.cfg.assistant_name, msg, QSystemTrayIcon.Information, 10000)
            if self.speak_check.isChecked() and not self.busy:
                self._speak_text(msg)
        if due:
            self.refresh_tasks()
            QApplication.alert(self)
        return due

    # =====================================================================
    # DOCUMENTS & VISION
    # =====================================================================
    def _page_docs(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        dcard, d = card()
        d.addWidget(label("Document intelligence", "h1"))
        d.addWidget(label("PDF, DOCX and text files are read on this PC and processed by your local model. "
                          "Document text is treated as data, never as instructions.", "muted", wrap=True))
        row = QHBoxLayout()
        row.addWidget(button("Open document...", self.open_document, "primary"))
        self.doc_info = label("No document loaded", "muted")
        row.addWidget(self.doc_info, 1)
        d.addLayout(row)
        qa = QHBoxLayout()
        self.doc_question = QLineEdit(placeholderText="Ask a question about the document...")
        self.doc_question.returnPressed.connect(self.ask_document)
        qa.addWidget(self.doc_question, 1)
        self.doc_ask_btn = button("Ask", self.ask_document)
        self.doc_sum_btn = button("Summarize", self.summarize_document)
        qa.addWidget(self.doc_ask_btn)
        qa.addWidget(self.doc_sum_btn)
        d.addLayout(qa)
        self.doc_output = QPlainTextEdit(readOnly=True)
        d.addWidget(self.doc_output, 1)
        v.addWidget(dcard, 3)

        vcard, vl = card()
        vl.addWidget(label("Screenshot understanding", "h1"))
        self.vision_status = label("Checking vision model...", "muted", wrap=True)
        vl.addWidget(self.vision_status)
        vr = QHBoxLayout()
        self.vision_question = QLineEdit(placeholderText="Optional: what do you want to know about the screenshot?")
        vr.addWidget(self.vision_question, 1)
        self.vision_btn = button("Analyze screenshot...", self.analyze_screenshot)
        vr.addWidget(self.vision_btn)
        vl.addLayout(vr)
        self.vision_output = QPlainTextEdit(readOnly=True)
        self.vision_output.setMaximumHeight(160)
        vl.addWidget(self.vision_output)
        v.addWidget(vcard, 2)
        QTimer.singleShot(300, self.refresh_vision_status)
        return page

    def refresh_vision_status(self) -> None:
        def done(st):
            self.vision_status.setText(("Ready: " + st.model) if st.available else "Unavailable - " + st.reason)
            self.vision_status.setStyleSheet(f"color:{theme.OK if st.available else theme.WARN};")
            self.vision_btn.setEnabled(st.available)
        self.jobs.start(lambda s, st: self.app.vision.status(), on_done=done,
                        on_failed=lambda m: self.vision_status.setText("Vision status unknown: " + m))

    def open_document(self, path: str | None = None) -> None:
        if not path:
            exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_EXTENSIONS))
            path, _ = QFileDialog.getOpenFileName(self, "Open document", str(Path.home() / "Documents"),
                                                  f"Documents ({exts})")
        if not path:
            return
        try:
            self.document = load_document(path)
        except DocumentError as exc:
            self.document = None
            self.doc_info.setText(f"Cannot read: {exc}")
            return
        doc = self.document
        pages = f", {doc.pages} pages" if doc.pages else ""
        self.doc_info.setText(f"{doc.name} - {doc.kind.upper()}{pages}, {doc.word_count:,} words"
                              + (" (truncated)" if doc.truncated else ""))
        self.doc_output.setPlainText(doc.text[:3000] + ("\n..." if len(doc.text) > 3000 else ""))

    def _doc_job(self, fn, header: str) -> None:
        if self.document is None:
            self.doc_output.setPlainText("Open a document first.")
            return
        self.doc_output.setPlainText(header + "\n\n")
        self.doc_ask_btn.setEnabled(False)
        self.doc_sum_btn.setEnabled(False)
        self.set_state("Thinking")

        def finish(*_):
            self.doc_ask_btn.setEnabled(True)
            self.doc_sum_btn.setEnabled(True)
            self.set_state("Idle")

        def failed(msg):
            self.doc_output.appendPlainText(f"\n[Failed: {msg}]")
            finish()
        self.jobs.start(lambda s, st: fn(lambda c: s.token.emit(c)), on_done=finish, on_failed=failed,
                        on_token=lambda c: self.doc_output.insertPlainText(c))

    def summarize_document(self) -> None:
        doc = self.document
        self._doc_job(lambda tok: self.app.documents.summarize(doc, on_token=tok),
                      f"Summary of {doc.name if doc else ''} (local model):")

    def ask_document(self) -> None:
        q = self.doc_question.text().strip()
        if not q:
            return
        doc = self.document
        self._doc_job(lambda tok: self.app.documents.answer(doc, q, on_token=tok), f"Q: {q}\nA:")

    def analyze_screenshot(self, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Select screenshot", str(Path.home() / "Pictures"),
                                                  "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif)")
        if not path:
            return
        q = self.vision_question.text()
        self.vision_output.setPlainText("")
        self.jobs.start(lambda s, st: self.app.vision.analyze(path, q, on_token=lambda c: s.token.emit(c)),
                        on_token=lambda c: self.vision_output.insertPlainText(c),
                        on_failed=lambda m: self.vision_output.setPlainText("Cannot analyze: " + m))

    # =====================================================================
    # SECURITY
    # =====================================================================
    def _page_security(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        c, cl = card()
        cl.addWidget(label("URL security guardian", "h1"))
        cl.addWidget(label("Paste a link to check it for phishing and malware indicators. The link is analysed "
                           "offline and is never opened or visited.", "muted", wrap=True))
        row = QHBoxLayout()
        self.url_input = QLineEdit(placeholderText="https://...")
        self.url_input.returnPressed.connect(self.analyze_url)
        row.addWidget(self.url_input, 1)
        row.addWidget(button("Analyze", self.analyze_url, "primary"))
        cl.addLayout(row)
        self.rep_check = QCheckBox("Also check Google Safe Browsing (sends the URL to Google)")
        self.rep_check.setEnabled(self.app.guardian.reputation_available)
        if not self.app.guardian.reputation_available:
            self.rep_check.setToolTip("Set KAREN_SAFE_BROWSING_API_KEY and KAREN_REPUTATION_ENABLED=true to allow.")
        cl.addWidget(self.rep_check)
        self.url_verdict = label("", wrap=True)
        self.url_verdict.setStyleSheet("font-size:14pt; font-weight:600;")
        cl.addWidget(self.url_verdict)
        self.url_details = QPlainTextEdit(readOnly=True)
        cl.addWidget(self.url_details, 1)
        v.addWidget(c)
        return page

    def analyze_url(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            return
        res = self.app.guardian.analyze(url, use_reputation=self.rep_check.isChecked())
        color = theme.RISK_COLORS.get(res.classification, theme.TEXT)
        self.url_verdict.setText(f"{res.classification}  (score {res.score}/100)")
        self.url_verdict.setStyleSheet(f"font-size:14pt; font-weight:600; color:{color};")
        self.url_details.setPlainText(res.summary())

    # =====================================================================
    # DESKTOP ACTIONS
    # =====================================================================
    def _page_desktop(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        acard, a = card()
        a.addWidget(label("Approved applications", "h1"))
        grid = QHBoxLayout()
        for key, (name, _argv) in APPS.items():
            grid.addWidget(button(name, lambda _=False, k=key: self.run_action(ActionRequest("open_app", {"app": k}))))
        a.addLayout(grid)
        v.addWidget(acard)

        fcard, f = card()
        f.addWidget(label("Files & folders", "h1"))
        f.addWidget(label("Only your personal folders are accessible. Opening files and organizing folders always asks "
                          "for permission; organizing never deletes anything and can be undone.", "muted", wrap=True))
        row = QHBoxLayout()
        self.folder_combo = QComboBox()
        for r in self.app.actions.roots:
            self.folder_combo.addItem(str(r))
        row.addWidget(self.folder_combo, 1)
        row.addWidget(button("List", lambda: self.run_action(
            ActionRequest("list_directory", {"path": self.folder_combo.currentText()}))))
        row.addWidget(button("Organize...", lambda: self.run_action(
            ActionRequest("organize_folder", {"path": self.folder_combo.currentText()}))))
        row.addWidget(button("Undo organize", lambda: self.run_action(ActionRequest("undo_organize", {}))))
        f.addLayout(row)
        srow = QHBoxLayout()
        self.search_input = QLineEdit(placeholderText="Search file names...")
        self.search_input.returnPressed.connect(self.search_files)
        srow.addWidget(self.search_input, 1)
        srow.addWidget(button("Search", self.search_files))
        f.addLayout(srow)
        self.file_table = QTableWidget(0, 3)
        self.file_table.setHorizontalHeaderLabels(["Name", "Type", "Path"])
        self.file_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.file_table.cellDoubleClicked.connect(self._open_table_file)
        f.addWidget(self.file_table, 1)
        f.addWidget(label("Double-click a file to open it (you will be asked first).", "muted"))
        v.addWidget(fcard, 3)

        hcard, hl = card()
        hl.addWidget(label("Action history", "h1"))
        self.action_history = QListWidget()
        hl.addWidget(self.action_history)
        v.addWidget(hcard, 1)
        return page

    def run_action(self, request: ActionRequest):
        result = self.app.actions.run(request, self.confirm_action)
        if isinstance(result.data, list) and request.action in ("list_directory", "search_files"):
            self._fill_files(result.data)
        self.refresh_action_history()
        self.statusBar().showMessage(result.message, 8000)
        return result

    def search_files(self) -> None:
        q = self.search_input.text().strip()
        if not q:
            return
        req = ActionRequest("search_files", {"query": q})
        self.statusBar().showMessage(f"Searching for '{q}'...")
        self.jobs.start(lambda s, st: self.app.actions.run(req, lambda r: False),
                        on_done=lambda res: (self._fill_files(res.data or []), self.refresh_action_history(),
                                             self.statusBar().showMessage(res.message, 8000)))

    def _fill_files(self, items: list[dict]) -> None:
        self.file_table.setRowCount(len(items))
        for i, it in enumerate(items):
            self.file_table.setItem(i, 0, QTableWidgetItem(it.get("name", "")))
            self.file_table.setItem(i, 1, QTableWidgetItem("folder" if it.get("is_dir") else
                                                           Path(it.get("name", "")).suffix.lower() or "file"))
            self.file_table.setItem(i, 2, QTableWidgetItem(it.get("path", "")))

    def _open_table_file(self, row: int, _col: int) -> None:
        path = self.file_table.item(row, 2).text()
        kind = self.file_table.item(row, 1).text()
        action = "open_folder" if kind == "folder" else "open_file"
        self.run_action(ActionRequest(action, {"path": path}))

    def refresh_action_history(self) -> None:
        if not hasattr(self, "action_history"):
            return
        self.action_history.clear()
        for r in reversed(self.app.actions.history[-50:]):
            self.action_history.addItem(f"{r.timestamp[11:19]}  {'OK ' if r.success else 'NO '} {r.action}: "
                                        f"{r.message}")

    # =====================================================================
    # MEMORY & AUDIT
    # =====================================================================
    def _page_memory(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        scard, s = card()
        s.addWidget(label("Memory", "h1"))
        self.memory_stats = label("", "muted")
        s.addWidget(self.memory_stats)
        row = QHBoxLayout()
        row.addWidget(button("Refresh", self.refresh_memory))
        row.addStretch(1)
        row.addWidget(button("Delete ALL conversations...", self.purge_memory, "danger"))
        s.addLayout(row)
        v.addWidget(scard)
        acard, a = card()
        a.addWidget(label("Audit log (most recent 200 events - no message content is ever logged)", "h1"))
        self.audit_table = QTableWidget(0, 6)
        self.audit_table.setHorizontalHeaderLabels(["Time", "Category", "Action", "Decision", "Target", "Reason"])
        self.audit_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.audit_table.verticalHeader().setVisible(False)
        self.audit_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        a.addWidget(self.audit_table, 1)
        v.addWidget(acard, 1)
        return page

    def refresh_memory(self) -> None:
        convos = self.app.session.list_conversations(limit=10000)
        msgs = sum(c.message_count for c in convos)
        tasks = len(self.app.productivity.list_tasks())
        self.memory_stats.setText(f"{len(convos)} conversations, {msgs} messages, {tasks} tasks, "
                                  f"{len(self.app.productivity.list_reminders())} pending reminders. "
                                  f"Database: {self.cfg.database.path}")
        events = self.app.session.audit.get_recent_events(limit=200)
        self.audit_table.setRowCount(len(events))
        for i, e in enumerate(events):
            for j, val in enumerate((e.timestamp[:19].replace("T", " "), e.category, e.action, e.decision,
                                     e.target or "", e.reason or "")):
                item = QTableWidgetItem(val)
                if j == 3 and val != "allowed":
                    item.setForeground(QColor(theme.WARN if val == "pending_confirmation" else theme.DANGER))
                self.audit_table.setItem(i, j, item)

    def purge_memory(self) -> None:
        check = self.app.session.policy.evaluate("memory", "purge_all", actor="user", target="conversations")
        if check.decision == PermissionDecision.DENIED:
            self.info("Not allowed", check.reason)
            return
        convos = self.app.session.list_conversations(limit=100000)
        if not convos or not self.ask("Delete ALL conversations",
                                      f"Permanently delete all {len(convos)} conversations and their messages? "
                                      "Tasks, reminders and the audit log are kept. This cannot be undone."):
            return
        for c in convos:
            self.app.session.delete_conversation(c.id, confirmed=True)
        self.app.session.audit.record_event("memory", "purge_all", PermissionDecision.ALLOWED, actor="user",
                                            target="conversations", reason=f"Confirmed; {len(convos)} deleted")
        self.new_conversation()
        self.refresh_conversations()
        self.refresh_memory()

    # =====================================================================
    # SETTINGS
    # =====================================================================
    def _page_settings(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        c, cl = card()
        cl.addWidget(label("Settings", "h1"))
        cl.addWidget(label("Changes are saved to your .env file and take effect after restarting KAREN. "
                           "API keys are never displayed.", "muted", wrap=True))
        sp = self.cfg.speech
        self.set_model = QLineEdit(self.cfg.local_model.model)
        self.set_personality = QComboBox()
        self.set_personality.addItems(["balanced", "professional", "friendly", "concise"])
        self.set_personality.setCurrentText(self.cfg.personality)
        self.set_mode = QComboBox()
        self.set_mode.addItems(["auto", "local", "cloud"])
        self.set_mode.setCurrentText(self.cfg.ai_mode)
        self.set_voice = QComboBox()
        self.set_voice.addItem("(automatic: preferred female voice)", "")
        self.set_rate = QSpinBox(minimum=-10, maximum=10, value=sp.tts_rate)
        self.set_silence = QLineEdit(str(sp.vad_silence_seconds))
        self.set_confirm = QComboBox()
        self.set_confirm.addItems(["auto", "always", "never"])
        self.set_confirm.setCurrentText(sp.voice_confirm)
        self.set_speak = QCheckBox("Speak replies by default")
        self.set_speak.setChecked(sp.speak_replies)
        for title, widget in (("Local model (Ollama)", self.set_model), ("Personality", self.set_personality),
                              ("AI mode (cloud also needs KAREN_CLOUD_ENABLED=true + key)", self.set_mode),
                              ("Voice", self.set_voice), ("Speaking rate (-10..10)", self.set_rate),
                              ("Silence that ends a spoken turn (seconds)", self.set_silence),
                              ("Confirm voice transcripts", self.set_confirm), ("", self.set_speak)):
            row = QHBoxLayout()
            if title:
                lb = label(title)
                lb.setFixedWidth(360)
                row.addWidget(lb)
            row.addWidget(widget, 1)
            cl.addLayout(row)
        info = (f"Speech recognition: {sp.stt_engine} (Whisper model {sp.whisper_model_dir})\n"
                f"Cloud AI: {self.app.cloud_status()}\n"
                f"Database: {self.cfg.database.path}    Logs: {self.cfg.logging.log_file_path}")
        cl.addWidget(label(info, "muted", wrap=True))
        cl.addWidget(button("Save settings", self.save_settings, "primary"))
        cl.addSpacing(10)
        cl.addWidget(label("Startup", "h1"))
        self.autostart_check = QCheckBox("Start KAREN automatically when I sign in to Windows (starts in the tray)")
        self.autostart_check.setChecked(self._autostart_enabled())
        self.autostart_check.toggled.connect(self.set_autostart)
        cl.addWidget(self.autostart_check)
        self.wake_on_start_check = QCheckBox('Listen for "Hey KAREN" as soon as KAREN starts '
                                             "(microphone stays on until you stop it or turn KAREN off)")
        self.wake_on_start_check.setChecked(str(self.app.env.get("KAREN_WAKE_ON_START", "")).lower()
                                            in ("1", "true", "yes", "on"))
        self.wake_on_start_check.toggled.connect(self.set_wake_on_start)
        cl.addWidget(self.wake_on_start_check)
        cl.addStretch(1)
        v.addWidget(c)
        return page

    def _autostart_enabled(self) -> bool:
        try:
            return self._autostart is not None and self._autostart.is_enabled()
        except Exception:  # noqa: BLE001
            return False

    def set_autostart(self, on: bool) -> None:
        if self._autostart is None:
            self.info("Startup", "Automatic start is only available in the Windows desktop app.")
            return
        from karen.autostart import launch_command
        try:
            if on:
                self._autostart.enable(launch_command(Path.cwd()))
            else:
                self._autostart.disable()
        except OSError as exc:
            self.info("Startup", f"Could not change the startup setting: {exc}")
            return
        self.app.session.audit.record_event("config", "autostart", PermissionDecision.ALLOWED, actor="user",
                                            reason="enabled" if on else "disabled")
        self.statusBar().showMessage("KAREN will start when you sign in." if on else
                                     "KAREN will no longer start automatically.", 6000)

    def set_wake_on_start(self, on: bool) -> None:
        if on and not self.ask("Listen at startup", 'When KAREN starts she will immediately listen for "Hey KAREN". '
                               "The microphone indicator will show this, and audio is processed only on this PC. "
                               "Turn this on?"):
            self.wake_on_start_check.blockSignals(True)
            self.wake_on_start_check.setChecked(False)
            self.wake_on_start_check.blockSignals(False)
            return
        update_env_file(Path(".env"), {"KAREN_WAKE_ON_START": "true" if on else "false"})
        self.app.env["KAREN_WAKE_ON_START"] = "true" if on else "false"
        self.app.session.audit.record_event("config", "wake_on_start", PermissionDecision.ALLOWED, actor="user",
                                            reason="enabled" if on else "disabled")

    def start_wake_if_configured(self) -> None:
        """Called once at startup: honour the user's saved 'listen at startup' choice."""
        if str(self.app.env.get("KAREN_WAKE_ON_START", "")).lower() not in ("1", "true", "yes", "on"):
            return
        self._auto_wake = True      # consent was given when the setting was enabled
        self.wake_check.setChecked(True)
        if self.tray is not None:
            self.tray.showMessage(self.cfg.assistant_name, 'Listening for "Hey KAREN". Right-click the tray icon to '
                                  "stop listening or turn KAREN off.", QSystemTrayIcon.Information, 6000)

    def _load_voices(self) -> None:
        def work(s, st):
            pipeline = self.app.voice()
            return [] if pipeline is None or pipeline.tts is None else [v.name for v in pipeline.tts.list_voices()]

        def done(names):
            for n in names:
                self.set_voice.addItem(n, n)
            idx = self.set_voice.findData(self.cfg.speech.tts_voice)
            if idx >= 0:
                self.set_voice.setCurrentIndex(idx)
        self.jobs.start(work, on_done=done)

    def save_settings(self) -> None:
        try:
            silence = float(self.set_silence.text())
            if not 0.2 <= silence <= 5.0:
                raise ValueError
        except ValueError:
            self.info("Settings", "Silence must be a number between 0.2 and 5.0 seconds.")
            return
        updates = {
            "KAREN_OLLAMA_MODEL": self.set_model.text().strip() or self.cfg.local_model.model,
            "KAREN_PERSONALITY": self.set_personality.currentText(),
            "KAREN_AI_MODE": self.set_mode.currentText(),
            "KAREN_TTS_VOICE": self.set_voice.currentData() or "",
            "KAREN_TTS_RATE": str(self.set_rate.value()),
            "KAREN_VAD_SILENCE_SECONDS": str(silence),
            "KAREN_VOICE_CONFIRM": self.set_confirm.currentText(),
            "KAREN_SPEAK_REPLIES": "true" if self.set_speak.isChecked() else "false",
        }
        if not self.ask("Save settings", "Write these settings to your .env file?",
                        "\n".join(f"{k}={v}" for k, v in updates.items())):
            return
        update_env_file(Path(".env"), updates)
        self.app.session.audit.record_event("config", "update_settings", PermissionDecision.ALLOWED, actor="user",
                                            target=".env", reason="Keys: " + ", ".join(updates))
        self.info("Settings", "Saved. Restart KAREN to apply the changes.")

    # =====================================================================
    # tray & shutdown
    # =====================================================================
    def _setup_tray(self) -> None:
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(self.cfg.assistant_name)
        menu = QMenu()
        show = QAction("Show KAREN", self)
        show.triggered.connect(self.bring_to_front)
        stop = QAction("Stop listening", self)
        stop.triggered.connect(self.stop_listening)
        quit_ = QAction("\u23FB Turn KAREN off", self)
        quit_.triggered.connect(self.turn_off)
        menu.addAction(show)
        menu.addAction(stop)
        menu.addSeparator()
        menu.addAction(quit_)
        self.tray.setContextMenu(menu)
        self._tray_menu = menu
        self.tray.activated.connect(
            lambda reason: self.bring_to_front() if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
            else None)
        self.tray.show()

    # -- power -------------------------------------------------------------
    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def stop_listening(self) -> None:
        """Stop hands-free / wake-word listening (KAREN keeps running)."""
        if self.voice_job is not None:
            self.voice_job.stop.set()
        self.wake_check.blockSignals(True)
        self.wake_check.setChecked(False)
        self.wake_check.blockSignals(False)
        self.talk_btn.setChecked(False)

    def turn_off(self) -> None:
        """Quit KAREN completely (no background process, microphone released)."""
        self.stop_listening()
        if self.speaker is not None:
            self.speaker.stop()
        try:
            self.app.session.audit.record_event("system", "turn_off", PermissionDecision.ALLOWED, actor="user",
                                                reason="User turned KAREN off")
        except Exception:  # noqa: BLE001
            pass
        self._really_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        import logging
        import traceback
        if self.background and not self._really_quit and self.tray is not None:
            event.ignore()   # the window's X only hides KAREN; "Turn KAREN off" really quits
            self.hide()
            if not self._tray_hint_shown:
                self.tray.showMessage(self.cfg.assistant_name, "KAREN is still running in the tray. Right-click the "
                                      "tray icon and choose 'Turn KAREN off' to quit completely.",
                                      QSystemTrayIcon.Information, 6000)
                self._tray_hint_shown = True
            return
        logging.getLogger("karen.ui").info("Main window closing (spontaneous=%s)", event.spontaneous())
        if not event.spontaneous() and not self._really_quit:  # unexpected close by code: record where from
            logging.getLogger("karen.ui").info("Close requested by:\n%s", "".join(traceback.format_stack(limit=8)))
        self.reminder_timer.stop()
        if self.speaker is not None:
            self.speaker.stop()
        self.jobs.stop_all()
        self.jobs.wait(8000)
        if self.tray is not None:
            self.tray.hide()
        super().closeEvent(event)
