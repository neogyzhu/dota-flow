"""The transparent window. Click-through, never takes focus, never covers the HUD."""

import html
import sys

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

# Design tokens. Colour means danger and nothing else; everything else is white on dark.
INK, SOFT, DIM = "#F4F6F8", "#C3CAD3", "#8E98A5"
PANEL = QColor(12, 15, 20)
DANGER = {"low": ("", ""), "medium": ("#F2C14E", "CAREFUL"), "high": ("#FF6B5E", "DANGER")}
STALE, GONE = 25, 60  # seconds before a call is dimmed, then removed


def esc(s):
    return html.escape(str(s or ""))


def row(label, body, color=SOFT):
    head = f'<span style="color:{DIM}">{label}</span>&nbsp; ' if label else ""
    return f'<p style="margin:0 0 5px 0">{head}<span style="color:{color}">{body}</span></p>'


def render(v, compact, size, history=6):
    """View data in, rich text out. Order never changes: now, win, fight, map, build, timers."""
    out = []
    if v["review"]:
        r = v["review"]
        out.append(f'<p style="font-size:{size + 4}pt;color:{INK};margin:0 0 6px 0"><b>Match review</b></p>')
        out.append(row("", esc(r["summary"])))
        for i, m in enumerate(r["mistakes"], 1):
            out.append(row(f"{i}. {esc(m['when'])}", f"{esc(m['what'])} <b>{esc(m['instead'])}</b>"))
        out.append(row("Next match", f"<b>{esc(r['goal'])}</b>", INK))
        return "".join(out)
    head = " · ".join(x for x in (v["clock"], v["numbers"]) if x)
    if not v["live"]:
        trouble = row("Problem", f"{esc(v['problem'])}. See the terminal window.") if v["problem"] else ""
        return f'<p style="color:{SOFT};margin:0">Dota Flow · {esc(v["status"])}</p>{trouble}'

    call, age = v["call"], v["call_age"]
    if call and age < GONE:
        color, word = DANGER[call["danger"]]
        # Low danger shows nothing: "safe" would be a promise we can't keep.
        badge = f' · <span style="color:{color}"><b>{word}</b></span>' if word else ""
        ink = INK if age < STALE else DIM
        out.append(
            f'<p style="margin:0 0 3px 0;color:{DIM}">{head}{badge}</p>'
            f'<p style="margin:0;font-size:{size + 5}pt;color:{ink}"><b>{esc(call["call"])}</b></p>'
            f'<p style="margin:2px 0 8px 0;color:{SOFT if age < STALE else DIM}">{esc(call["why"])}</p>'
        )
        if not compact:
            out.append(row("Team", esc(call["team"])))
    else:
        out.append(f'<p style="margin:0 0 6px 0;color:{DIM}">{head} · reading the game</p>')

    p = v["plan"]
    if p and compact:
        out.append(row("Next", esc(p["objective"]), INK))
    elif p:
        steps = "".join(
            f'<p style="margin:0 0 2px 10px;color:{SOFT}">{i}. {esc(s)}</p>' for i, s in enumerate(p["route"], 1)
        )
        out.append(row("How we win", f"<b>{esc(p['win_condition'])}</b>", INK) + steps)
        out.append(row("They want", esc(p["enemy_wants"])))
        out.append(row("Next objective", f"<b>{esc(p['objective'])}</b>", INK))
        out.append(row("As a team", esc(p["team_tactic"])))
        out.append(row("Fight", f"{esc(p['fight'])} Kill first: <b>{esc(p['kill_first'])}</b>."))
        if p["respect"] != "none":
            out.append(row("Respect", f"<b>{esc(p['respect'])}</b>: {esc(p['respect_why'])}"))
        out.append(row("Your job", esc(p["my_job"])))
        out.append(row("On the map", esc(p["map_move"])))
        if p["next_item"] != "unknown":
            cost, gold = p.get("item_cost"), v["gold"]
            need = ""
            if cost and gold is not None:
                need = " (buy now)" if gold >= cost else f" ({cost - gold} gold to go)"
            out.append(row("Build", f"<b>{esc(p['next_item'])}</b>{need}: {esc(p['item_why'])}"))
        out.append(row("Avoid", esc(p["avoid"])))
    elif not compact:
        out.append(row("Plan", "working out how this line-up wins"))
    if v["soon"]:
        out.append(row("Soon", " · ".join(f"{esc(n)} {t // 60}:{t % 60:02d}" for n, t in v["soon"])))
    if history and not compact and v["history"]:
        out.append(f'<p style="margin:6px 0 2px 0;color:{DIM}">Earlier calls</p>')
        for at, text in reversed(v["history"][-history:]):
            out.append(f'<p style="margin:0 0 1px 0;color:{DIM}">{esc(at)}&nbsp; {esc(text)}</p>')
    if not compact:
        out.append(f'<p style="margin:6px 0 0 0;color:{DIM}">You: {esc(v["you"])} · wrong hero? Ctrl+Alt+N</p>')
    return "".join(out)


class Overlay(QWidget):
    hotkey = Signal(str)

    def __init__(self, coach, cfg, preview=False):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        flags |= Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Dota Flow")
        self.coach, self.cfg, self.compact, self.hidden = coach, cfg["overlay"], False, False
        self.size_pt, self.shown = self.cfg["font_size"], None
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        family = "Segoe UI" if sys.platform == "win32" else QGuiApplication.font().family()
        self.label.setFont(QFont(family, self.size_pt))
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 11, 14, 8)
        box.addWidget(self.label)
        self.setFixedWidth(self.cfg["width"])
        self.hotkey.connect(self.on_hotkey)
        if not preview:
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.refresh)
            self.timer.start(200)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(PANEL)
        color.setAlphaF(self.cfg["opacity"])
        p.setBrush(color)
        p.setPen(QPen(QColor(255, 255, 255, 22)))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 10, 10)

    def refresh(self):
        text = render(self.coach.view(), self.compact, self.size_pt, self.cfg.get("history", 6))
        if text != self.shown:
            self.shown = text
            self.label.setText(text)
            inner = self.cfg["width"] - 28
            self.setFixedHeight(self.label.heightForWidth(inner) + 20)
        self.place()
        if self.isVisible() == self.hidden:
            self.setVisible(not self.hidden)

    def place(self):
        """Top right of the Dota window, and tell the coach which pixels are ours."""
        rect = self.coach.source.rect
        screen, native = QGuiApplication.primaryScreen(), None
        if rect:
            for s in QGuiApplication.screens():
                g, d = s.geometry(), s.devicePixelRatio()
                n = QRect(g.x(), g.y(), round(g.width() * d), round(g.height() * d))
                if n.contains(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2):
                    screen, native = s, n
        g, d = screen.geometry(), screen.devicePixelRatio()
        if rect and native:
            right = g.x() + (rect[0] + rect[2] - native.x()) / d
            top = g.y() + (rect[1] - native.y()) / d
        else:
            right, top = g.x() + g.width(), g.y()
        x, y = round(right - self.width() - self.cfg["margin_right"]), round(top + self.cfg["margin_top"])
        if (self.x(), self.y()) != (x, y):
            self.move(x, y)
        if rect and not self.hidden:
            k = 1080 / rect[3]
            w, h = self.width() * d * k, self.height() * d * k
            full = rect[2] * k
            margin = self.cfg["margin_right"] * d * k
            self.coach.mask = (
                round(full - w - margin) - 2,
                round(self.cfg["margin_top"] * d * k) - 2,
                round(w) + 4,
                round(h) + 4,
            )
        else:
            self.coach.mask = None

    def on_hotkey(self, name):
        if name == "hide":
            self.hidden = not self.hidden
        elif name == "compact":
            self.compact = not self.compact
        elif name == "plan":
            self.coach.ask_plan("the player asked for a fresh plan")
        elif name in ("good", "bad"):
            self.coach.rate(name == "good")
        elif name == "hero":
            self.coach.next_hero()
        elif name == "quit":
            QGuiApplication.quit()


HOTKEYS = {"H": "hide", "C": "compact", "P": "plan", "N": "hero", "G": "good", "B": "bad", "Q": "quit"}


def listen_hotkeys(emit):
    """Ctrl+Alt+letter through Windows' own RegisterHotKey. Nothing is hooked or intercepted."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    names = {}
    for i, (key, name) in enumerate(HOTKEYS.items(), 1):
        if user32.RegisterHotKey(None, i, 0x0002 | 0x0001 | 0x4000, ord(key)):  # Ctrl | Alt | no repeat
            names[i] = name
        else:
            print(f"Ctrl+Alt+{key} is taken by another program, so '{name}' has no hotkey")
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:  # WM_HOTKEY
            emit(names.get(msg.wParam, ""))
