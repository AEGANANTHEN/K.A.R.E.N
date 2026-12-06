"""Render KAREN architecture/workflow diagrams to docs/diagrams/*.jpg (and .png) with Qt.

    .\\.venv\\Scripts\\python.exe tools\\make_diagrams.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPainterPath, QPen, QPolygonF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "diagrams"
BG, BOX, BORDER, TEXT, MUTED = "#ffffff", "#f3f0ff", "#7c3aed", "#1f2937", "#6b7280"
COLORS = {"ui": ("#ede9fe", "#7c3aed"), "core": ("#e0f2fe", "#0284c7"), "svc": ("#ecfdf5", "#059669"),
          "gov": ("#fef3c7", "#d97706"), "ext": ("#f3f4f6", "#6b7280"), "db": ("#fee2e2", "#dc2626")}


def _font(size, bold=False):
    f = QFont("Segoe UI", size)
    f.setBold(bold)
    return f


class Canvas:
    def __init__(self, w, h, title):
        self.img = QImage(w, h, QImage.Format_RGB32)
        self.img.fill(QColor(BG))
        self.p = QPainter(self.img)
        self.p.setRenderHint(QPainter.Antialiasing)
        self.p.setRenderHint(QPainter.TextAntialiasing)
        self.p.setPen(QColor(TEXT))
        self.p.setFont(_font(20, True))
        self.p.drawText(QRectF(0, 18, w, 40), Qt.AlignCenter, title)

    def box(self, x, y, w, h, text, kind="core", sub=""):
        fill, line = COLORS[kind]
        path = QPainterPath()
        path.addRoundedRect(QRectF(x, y, w, h), 12, 12)
        self.p.fillPath(path, QColor(fill))
        self.p.setPen(QPen(QColor(line), 2))
        self.p.drawPath(path)
        self.p.setPen(QColor(TEXT))
        self.p.setFont(_font(12, True))
        if sub:
            self.p.drawText(QRectF(x, y + 6, w, h / 2), Qt.AlignCenter, text)
            self.p.setFont(_font(9))
            self.p.setPen(QColor(MUTED))
            self.p.drawText(QRectF(x + 6, y + h / 2 - 2, w - 12, h / 2), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                            sub)
        else:
            self.p.drawText(QRectF(x, y, w, h), Qt.AlignCenter | Qt.TextWordWrap, text)
        return (x, y, w, h)

    def arrow(self, a, b, label="", color="#4b5563"):
        (x1, y1), (x2, y2) = a, b
        self.p.setPen(QPen(QColor(color), 2))
        self.p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        import math
        ang = math.atan2(y2 - y1, x2 - x1)
        head = QPolygonF([QPointF(x2, y2),
                          QPointF(x2 - 11 * math.cos(ang - 0.4), y2 - 11 * math.sin(ang - 0.4)),
                          QPointF(x2 - 11 * math.cos(ang + 0.4), y2 - 11 * math.sin(ang + 0.4))])
        self.p.setBrush(QColor(color))
        self.p.drawPolygon(head)
        self.p.setBrush(Qt.NoBrush)
        if label:
            self.p.setFont(_font(9))
            self.p.setPen(QColor(MUTED))
            self.p.drawText(QPointF((x1 + x2) / 2 + 6, (y1 + y2) / 2 - 4), label)

    def save(self, name):
        self.p.end()
        OUT.mkdir(parents=True, exist_ok=True)
        self.img.save(str(OUT / f"{name}.jpg"), "JPG", 90)
        self.img.save(str(OUT / f"{name}.png"), "PNG")


def bottom(b): return (b[0] + b[2] / 2, b[1] + b[3])
def top(b): return (b[0] + b[2] / 2, b[1])
def right(b): return (b[0] + b[2], b[1] + b[3] / 2)
def left(b): return (b[0], b[1] + b[3] / 2)


def architecture():
    c = Canvas(1400, 900, "KAREN v1.0 - System Architecture")
    gui = c.box(260, 80, 400, 70, "Desktop app (PySide6)", "ui", "chat, voice, tasks, documents, security, desktop, memory, settings")
    cli = c.box(740, 80, 400, 70, "Terminal chat / --doctor", "ui", "python -m karen.chat  |  python -m karen --doctor")
    app = c.box(450, 200, 500, 70, "KarenApp + command router", "core", "routes user words: local command or AI turn")
    c.arrow(bottom(gui), (600, 200))
    c.arrow(bottom(cli), (800, 200))
    xs = [40, 270, 500, 730, 960, 1190]
    names = [("AssistantSession", "AI turns, conversations"), ("Voice pipeline", "VAD, Whisper STT, Zira TTS, wake word"),
             ("Productivity", "tasks, reminders, briefing"), ("URL guardian", "offline phishing heuristics"),
             ("Documents", "PDF / DOCX / text, summary, Q&A"), ("Desktop actions", "allowlist, sandbox, confirm, undo")]
    svc = []
    for x, (n, s) in zip(xs, names):
        b = c.box(x, 340, 190, 80, n, "svc", s)
        svc.append(b)
        c.arrow(bottom(app), top(b))
    orch = c.box(40, 480, 190, 80, "AI orchestrator", "core", "prompts, bounded context, streaming")
    c.arrow(bottom(svc[0]), top(orch))
    router = c.box(40, 610, 190, 80, "Provider / router", "core", "local | auto | cloud (opt-in)")
    c.arrow(bottom(orch), top(router))
    ollama = c.box(40, 750, 190, 70, "Ollama llama3.2:3b", "ext", "local, num_ctx 8192")
    cloud = c.box(260, 750, 190, 70, "Anthropic Claude", "ext", "only with consent + key")
    c.arrow(bottom(router), top(ollama))
    c.arrow(right(router), top(cloud), "fallback")
    gov = c.box(500, 520, 650, 80, "Governance: PermissionPolicy + AuditLogger", "gov",
                "every memory / AI / voice / productivity / security / document / automation action is checked & audited")
    for b in svc[2:5]:
        c.arrow(bottom(b), (b[0] + b[2] / 2, 520))
    c.arrow(right(svc[0]), (500, 535))
    c.arrow(bottom(svc[1]), (500, 560))
    c.arrow((svc[5][0] + 20, svc[5][1] + svc[5][3]), (1150, 545))
    db = c.box(500, 680, 650, 80, "SQLite (schema v3)", "db",
               "conversations, messages, preferences, audit_events, tasks, reminders")
    c.arrow(bottom(gov), top(db))
    hw = c.box(1190, 660, 190, 90, "Windows", "ext", "microphone, speakers, approved apps, user folders")
    c.arrow((svc[5][0] + svc[5][2] / 2 + 40, svc[5][1] + svc[5][3]), (hw[0] + hw[2] / 2 + 40, hw[1]),
            "after Yes")
    c.save("architecture")


def voice_flow():
    c = Canvas(1400, 520, "Voice turn workflow (push-to-talk / hands-free / wake word)")
    steps = [("Consent", "click mic / start talk / enable wake word", "gov"),
             ("Record", "mic indicator RED; stops on 0.9 s silence", "svc"),
             ("Transcribe", "Whisper base.en offline; WAV deleted", "svc"),
             ("Check", "confidence >= 0.75 or user confirms; stop phrases", "gov"),
             ("Route", "local command or AI turn (session)", "core"),
             ("Speak", "sentence-by-sentence Zira; Ctrl+C / Stop", "svc")]
    boxes = []
    for i, (n, s, k) in enumerate(steps):
        boxes.append(c.box(30 + i * 228, 120, 200, 110, n, k, s))
        if i:
            c.arrow(right(boxes[i - 1]), left(boxes[i]))
    c.p.setPen(QPen(QColor("#4b5563"), 2, Qt.DashLine))
    c.p.drawLine(QPointF(1260, 230), QPointF(1260, 330))
    c.p.drawLine(QPointF(1260, 330), QPointF(130, 330))
    c.arrow((130, 330), (130, 232), "hands-free / wake mode: listen again (half-duplex)")
    c.p.setFont(_font(10))
    c.p.setPen(QColor(MUTED))
    c.p.drawText(QRectF(30, 370, 1340, 120), Qt.TextWordWrap,
                 "Privacy: no background recording outside an explicitly started mode; audio never leaves the PC; "
                 "audit entries contain durations, counts and confidence only (no transcripts). Low-confidence speech "
                 "is never sent automatically. Model replies are spoken/displayed only, never executed.")
    c.save("voice_flow")


def command_flow():
    c = Canvas(1400, 560, "Chat message routing and desktop-action governance")
    user = c.box(40, 120, 220, 80, "User text", "ui", "typed or transcribed")
    router = c.box(330, 120, 240, 80, "route_command()", "core", "regex: reminder, task, briefing, URL, desktop intent")
    c.arrow(right(user), left(router))
    local = c.box(640, 40, 300, 80, "Local handlers", "svc", "productivity / URL guardian (no AI call)")
    intent = c.box(640, 160, 300, 80, "Desktop intent (proposal)", "svc", "allowlisted action + params")
    ai = c.box(640, 300, 300, 80, "AI turn", "core", "AssistantSession -> orchestrator -> provider")
    c.arrow(right(router), left(local))
    c.arrow(right(router), left(intent))
    c.arrow(bottom(router), left(ai), "no match")
    gate = c.box(1010, 160, 340, 80, "Sandbox + PermissionPolicy", "gov", "paths in personal folders; open/modify -> confirm")
    c.arrow(right(intent), left(gate))
    run = c.box(1010, 300, 340, 80, "Execute + audit", "svc", "fixed argv, shell=False; organize never deletes; undo log")
    c.arrow(bottom(gate), top(run), "user said Yes")
    c.p.setFont(_font(10))
    c.p.setPen(QColor(MUTED))
    c.p.drawText(QRectF(40, 420, 1320, 100), Qt.TextWordWrap,
                 "Model output is never parsed into actions: only the user's own words reach the intent parser, and every "
                 "open/move still requires an explicit Yes. Declined or invalid requests are audited as denied.")
    c.save("command_flow")


if __name__ == "__main__":
    app = QApplication.instance() or QApplication(sys.argv)
    families = QFontDatabase.families()
    architecture()
    voice_flow()
    command_flow()
    print("Diagrams written to", OUT, "| fonts available:", len(families))
