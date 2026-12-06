"""Dark theme for the KAREN desktop app."""

BG = "#0e1016"
PANEL = "#161922"
PANEL_2 = "#1d212c"
BORDER = "#2a2f3d"
TEXT = "#e6e8ef"
MUTED = "#8b91a3"
ACCENT = "#8b5cf6"
ACCENT_2 = "#22d3ee"
OK = "#22c55e"
WARN = "#f59e0b"
DANGER = "#ef4444"
USER_BUBBLE = "#4c1d95"
ASSISTANT_BUBBLE = "#1f2433"
NOTE_BUBBLE = "#16303a"

STYLESHEET = f"""
* {{ font-family: 'Segoe UI', 'Segoe UI Variable', sans-serif; font-size: 10.5pt; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget#sidebar {{ background: {PANEL}; border-right: 1px solid {BORDER}; }}
QLabel#brand {{ font-size: 20pt; font-weight: 700; color: {TEXT}; letter-spacing: 2px; }}
QLabel#brandSub {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#h1 {{ font-size: 15pt; font-weight: 600; }}
QLabel#muted {{ color: {MUTED}; }}
QPushButton {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 9px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: {MUTED}; border-color: {PANEL_2}; }}
QPushButton#primary {{ background: {ACCENT}; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: #9d74f7; }}
QPushButton#danger {{ background: #3a1518; border-color: #5b1f24; color: #fca5a5; }}
QPushButton#nav {{ text-align: left; background: transparent; border: none; border-radius: 8px; padding: 10px 14px;
                   color: {MUTED}; font-weight: 500; }}
QPushButton#nav:hover {{ background: {PANEL_2}; color: {TEXT}; }}
QPushButton#nav:checked {{ background: {PANEL_2}; color: {TEXT}; border-left: 3px solid {ACCENT}; }}
QPushButton#mic {{ border-radius: 21px; min-width: 42px; max-width: 42px; min-height: 42px; max-height: 42px;
                   padding: 0; font-size: 15pt; background: {PANEL_2}; }}
QPushButton#mic[active="true"] {{ background: {DANGER}; border: none; }}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateTimeEdit {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 9px; padding: 7px 10px;
    selection-background-color: {ACCENT}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QListWidget, QTableWidget {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px;
                              gridline-color: {BORDER}; alternate-background-color: {PANEL_2}; }}
QListWidget::item {{ padding: 8px; border-radius: 7px; }}
QListWidget::item:selected, QTableWidget::item:selected {{ background: #2e2553; color: {TEXT}; }}
QHeaderView::section {{ background: {PANEL_2}; border: none; padding: 6px; color: {MUTED}; font-weight: 600; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 14px; }}
QLabel#pill {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 11px; padding: 4px 11px;
              font-size: 9pt; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; }}
QMessageBox, QInputDialog, QDialog {{ background: {PANEL}; }}
"""

BUBBLE_STYLE = {
    "user": f"background:{USER_BUBBLE}; border-radius:14px; padding:10px 14px;",
    "assistant": f"background:{ASSISTANT_BUBBLE}; border:1px solid {BORDER}; border-radius:14px; padding:10px 14px;",
    "note": f"background:{NOTE_BUBBLE}; border:1px solid #1f4b57; border-radius:12px; padding:9px 13px;",
    "error": "background:#3a1518; border:1px solid #5b1f24; border-radius:12px; padding:9px 13px; color:#fecaca;",
}

RISK_COLORS = {"Low observed risk": OK, "Suspicious indicators detected": WARN, "High observed risk": DANGER,
               "Unable to determine": MUTED}
