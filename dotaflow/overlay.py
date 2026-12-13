"""The transparent window. Click-through, never takes focus, never covers the HUD."""

import html
import re
import sys
import time
from functools import lru_cache

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QTextDocument
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QLabel, QWidget

# Design tokens. Every colour has one meaning, the same as in the game where it has one there.
INK, SOFT, DIM = "#FFFFFF", "#E9EDF2", "#B9C2CE"
OURS, THEIRS = "#86EFA6", "#FFB1A4"  # heroes on our team, and enemies
GOLD, PLACE = "#FFD875", "#8FD3FF"  # items and money; times and objectives
PANEL = QColor(22, 27, 36)
SHADOW = QColor(0, 0, 0, 235)  # behind every letter, so the panel itself can be light
DANGER = {"low": ("", ""), "medium": ("#F2C14E", "CAREFUL"), "high": ("#FF6B5E", "DANGER")}
DANGER_INK = {word: color for color, word in DANGER.values()}
PAD = 14
GAP = "margin:0 0 5px 0"  # between rows; the small panel has none, so its lines scroll evenly
STALE, GONE = 25, 60  # seconds before a call is dimmed, then removed


def esc(s):
    return html.escape(str(s or ""))


OBJECTIVES = (
    r"(?:[Tt]op|[Mm]id|[Bb]ot|[Bb]ottom) (?:T[1-4]|tower|barracks|lane|river)|Roshan|Aegis|Tormentor|\b\d{1,2}:\d\d\b"
)
MONEY = r"\b[\d,]+ gold\b|\bbuy now\b|\bbuyback\b|\bBKB\b"


@lru_cache(maxsize=8)
def _highlighter(ours, theirs, items):
    """One pattern for everything worth a colour. Longest names first, so a short one can't split a long one."""
    colors = {esc(n): c for names, c in ((items, GOLD), (ours, OURS), (theirs, THEIRS)) for n in names}
    names = "|".join(re.escape(n) for n in sorted(colors, key=len, reverse=True)) or "(?!)"
    return re.compile(rf"(?P<name>\b(?:{names})\b)|(?P<gold>{MONEY})|(?P<place>{OBJECTIVES})"), colors


def paint(text, v):
    """Escape text from the model and colour heroes, items, money, times and objectives."""
    pattern, colors = _highlighter(*v["words"])

    def color(m):
        c = colors.get(m[0]) or (GOLD if m["gold"] else PLACE)
        return f'<span style="color:{c}">{m[0]}</span>' if m[0] else ""

    return pattern.sub(color, esc(text))


def badge_html(word):
    """Danger is a filled label, so it can't be mistaken for a red enemy name."""
    return f'<span style="background-color:{DANGER_INK[word]};color:#15181E"><b>&nbsp;{word}&nbsp;</b></span>'


def row(label, body, color=SOFT):
    head = f'<span style="color:{DIM}">{label}</span>&nbsp; ' if label else ""
    return f'<p style="{GAP}">{head}<span style="color:{color}">{body}</span></p>'


def clock_text(t):
    return f"{t // 60}:{t % 60:02d}"


def build_row(v):
    p = v["plan"]
    if p["next_item"] == "unknown":
        return ""
    cost, gold = p.get("item_cost"), v["gold"]
    need = ""
    if cost and gold is not None:
        need = " (buy now)" if gold >= cost else f" ({cost - gold} gold to go)"
    return row("Build", f"<b>{paint(p['next_item'], v)}</b>{paint(need, v)}: {paint(p['item_why'], v)}")


def soon_row(v):
    return row("Soon", " · ".join(paint(f"{n} {clock_text(t)}", v) for n, t in v["soon"])) if v["soon"] else ""


def small(v, history=3):
    """The small panel: (plan line, now line, danger level, is it stale, rows that scroll). The first two never move."""
    call, p = v["call"] if v["call_age"] < GONE else None, v["plan"]
    rows = []
    if v["problem"]:
        rows.append(row("Problem", f"{esc(v['problem'])}. See the terminal window."))
    if v["new_hero"] and not v["exact"]:  # once is enough: after that it only takes room from the advice
        rows.append(row("You", f"{paint(v['you'], v)}. Wrong? Click your hero, then Ctrl+Alt+N"))
    if v["recap"] and not v["recap"]["dead"]:
        rows += recap_rows(v, v["recap"])
    if call and call["why"]:
        rows.append(row("Why", paint(call["why"], v)))
    if p:
        rows += plan_rows(v, p, skip_job=not call)
    rows.append(soon_row(v))
    if not v["sure"]:
        rows.append(row("You", f"{esc(v['position'])}? Set your position with Ctrl+Alt+1 to 5"))
    if history:
        rows += [row(f"Earlier {esc(at)}", paint(text, v), DIM) for at, text in reversed(v["history"][-history:])]
    return (
        ("Plan", p["headline"] if p else "Working out the plan"),
        ("Now", call["call"] if call else p["my_job"] if p else "Reading the game"),
        call["danger"] if call else "low",
        bool(call) and v["call_age"] >= STALE,
        "".join(rows).replace(GAP, "margin:0"),
    )


def small_recap(v):
    """While dead the fight recap takes the whole small panel. Same shape as `small`."""
    r = v["recap"]
    back = f"Back in {clock_text(v['back_in'])}" if v["back_in"] else "You are dead"
    rows = [row("When back", paint(r["next"], v))] if r["next"] else []
    rows += [row("Record", paint(r["facts"], v)), row("", back, DIM)]
    if v["plan"]:
        rows.append(build_row(v))
    return (
        ("Fight", r["what"] or r["facts"]),
        ("Next time", r["lesson"] or "Looking at what happened"),
        "low",
        False,
        "".join(rows).replace(GAP, "margin:0"),
    )


def recap_rows(v, r):
    out = [row("Last fight", paint(r["what"] or r["facts"], v))]
    return out + ([row("Next time", paint(r["lesson"], v))] if r["lesson"] else [])


def plan_rows(v, p, skip_job=False):
    """The plan below the headline. Lines a rule took out are empty and left out."""
    fields = [("Your job", "my_job"), ("Where", "where"), ("Avoid", "avoid"), ("Fight when", "fight_when")]
    out = [row(label, paint(p[k], v)) for label, k in fields if p[k] and not (skip_job and k == "my_job")]
    out.append(build_row(v))
    if p["respect"] != "none" and p["respect_why"]:
        out.append(row("Respect", f"<b>{paint(p['respect'], v)}</b>: {paint(p['respect_why'], v)}"))
    return out


def render(v, size, history=6):
    """The full panel. Order never changes: now, win, fight, map, build, timers."""
    out = []
    if v["review"]:
        r = v["review"]
        out.append(f'<p style="font-size:{size + 4}pt;color:{INK};margin:0 0 6px 0"><b>Match review</b></p>')
        out.append(row("", paint(r["summary"], v)))
        for i, m in enumerate(r["mistakes"], 1):
            out.append(row(f"{i}. {esc(m['when'])}", f"{paint(m['what'], v)} <b>{paint(m['instead'], v)}</b>"))
        out.append(row("Next match", f"<b>{paint(r['goal'], v)}</b>", INK))
        return "".join(out)
    head = " · ".join(x for x in (v["clock"], v["numbers"]) if x)
    if not v["live"]:
        trouble = row("Problem", f"{esc(v['problem'])}. See the terminal window.") if v["problem"] else ""
        return f'<p style="color:{SOFT};margin:0">Dota Flow · {esc(v["status"])}</p>{trouble}'

    if v["recap"]:
        r = v["recap"]
        out += recap_rows(v, r) + ([row("When back", paint(r["next"], v))] if r["next"] else [])
    call, age = v["call"], v["call_age"]
    if call and age < GONE:
        word = DANGER[call["danger"]][1]
        # Low danger shows nothing: "safe" would be a promise we can't keep.
        badge = f"&nbsp; {badge_html(word)}" if word else ""
        ink = INK if age < STALE else DIM
        out.append(
            f'<p style="margin:0 0 3px 0;color:{DIM}">{head}{badge}</p>'
            f'<p style="margin:0;font-size:{size + 5}pt;color:{ink}"><b>{paint(call["call"], v)}</b></p>'
            f'<p style="margin:2px 0 8px 0;color:{SOFT if age < STALE else DIM}">{paint(call["why"], v)}</p>'
        )
    else:
        out.append(f'<p style="margin:0 0 6px 0;color:{DIM}">{head} · reading the game</p>')

    p = v["plan"]
    if p:
        out.append(row("Plan", f"<b>{paint(p['headline'], v)}</b>", INK))
        out += plan_rows(v, p)
        out.append(row("How we win", paint(p["win_condition"], v)) if p["win_condition"] else "")
    else:
        out.append(row("Plan", "working out the plan"))
    out.append(soon_row(v))
    if history and v["history"]:
        out.append(f'<p style="margin:6px 0 2px 0;color:{DIM}">Earlier calls</p>')
        for at, text in reversed(v["history"][-history:]):
            out.append(f'<p style="margin:0 0 1px 0;color:{DIM}">{esc(at)}&nbsp; {paint(text, v)}</p>')
    known = "from Dota" if v["exact"] else "wrong? Click your hero, then Ctrl+Alt+N"
    role = f", {v['position']}" if v["position"] else ""
    out.append(f'<p style="margin:6px 0 0 0;color:{DIM}">You: {esc(v["you"])}{role} · {known}</p>')
    return "".join(out)


class Ticker(QWidget):
    """A few lines of text that move up one line at a time and hold still in between, round and round."""

    GLIDE = 0.4  # seconds one move takes

    def __init__(self, parent, font, lines, hold):
        super().__init__(parent)
        self.lines, self.hold = lines, max(1.0, hold)
        self.doc = QTextDocument(self)
        self.doc.setDefaultFont(font)
        self.doc.setDocumentMargin(0)
        self.tops, self.line, self.moved_at, self.offset = [0.0], 0, time.monotonic(), 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(40)

    def set_text(self, text, restart):
        self.doc.setTextWidth(self.width())
        self.doc.setHtml(text)
        self.tops, block = [], self.doc.begin()
        while block.isValid():
            top = self.doc.documentLayout().blockBoundingRect(block).top()
            self.tops += [top + block.layout().lineAt(i).y() for i in range(block.layout().lineCount())]
            block = block.next()
        self.tops = self.tops or [0.0]
        if restart or self.line >= len(self.tops):
            self.jump(0)
        self.update()

    def moves(self):
        return len(self.tops) > self.lines

    def jump(self, line):
        self.line, self.moved_at = line % len(self.tops), time.monotonic()
        self.offset = self.tops[self.line]
        self.update()

    def tick(self):
        if not self.moves() or not self.isVisible():
            return
        t = time.monotonic() - self.moved_at - self.hold
        if t < 0:
            return  # holding still: nothing to draw
        here = self.tops[self.line]
        there = self.tops[self.line + 1] if self.line + 1 < len(self.tops) else self.doc.size().height()
        if t >= self.GLIDE:
            self.jump(self.line + 1)
        else:
            x = t / self.GLIDE
            self.offset = here + (there - here) * x * x * (3 - 2 * x)
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setClipRect(self.rect())
        p.translate(0, -self.offset)
        self.doc.drawContents(p)
        if self.moves():  # the start follows the end, without a jump
            p.translate(0, self.doc.size().height())
            self.doc.drawContents(p)


class Overlay(QWidget):
    hotkey = Signal(str)

    def __init__(self, coach, cfg, preview=False):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        flags |= Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Dota Flow")
        self.coach, self.cfg, self.small, self.hidden = coach, cfg["overlay"], True, False
        self.size_pt, self.shown, self.last_call = self.cfg["font_size"], None, None
        self.family = "Segoe UI" if sys.platform == "win32" else QGuiApplication.font().family()
        self.inner = self.cfg["width"] - 2 * PAD
        self.setFixedWidth(self.cfg["width"])
        self.label = QLabel(self)  # the full panel, and every state outside a match
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setFont(self.font_at(self.size_pt))
        self.plan_line, self.now_line = QLabel(self), QLabel(self)
        for w in (self.plan_line, self.now_line):
            w.setTextFormat(Qt.TextFormat.RichText)
        lines = max(1, self.cfg.get("lines", 2))
        self.ticker = Ticker(self, self.font_at(self.size_pt), lines, self.cfg.get("scroll_seconds", 3))
        for w in (self.label, self.plan_line, self.now_line, self.ticker):
            shadow = QGraphicsDropShadowEffect(w)
            shadow.setBlurRadius(5)
            shadow.setOffset(0, 1)
            shadow.setColor(SHADOW)
            w.setGraphicsEffect(shadow)
        self.hotkey.connect(self.on_hotkey)
        if not preview:
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.refresh)
            self.timer.start(100)

    def font_at(self, size, bold=False):
        font = QFont(self.family, size)
        font.setBold(bold)
        return font

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(PANEL)
        color.setAlphaF(self.cfg["opacity"])
        p.setBrush(color)
        p.setPen(QPen(QColor(255, 255, 255, 22)))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 10, 10)

    def one_line(self, v, label, name, text, size, ink, badge=""):
        """Fit text on exactly one line: a smaller font first, then an ellipsis. Returns True if it was cut."""
        small = QFontMetrics(self.font_at(self.size_pt))
        room = self.inner - small.horizontalAdvance(f"{name}   ")
        for s in range(size, self.size_pt - 1, -1):
            metrics = QFontMetrics(self.font_at(s, True))
            free = room - (metrics.horizontalAdvance(f"  {badge}    ") if badge else 0)
            if metrics.horizontalAdvance(text) <= free:
                break
        short = metrics.elidedText(text, Qt.TextElideMode.ElideRight, free)
        flag = f"{badge_html(badge)}&nbsp; " if badge else ""
        shown = esc(short) if ink == DIM else paint(short, v)  # old advice loses its colours
        label.setText(
            f'<span style="color:{DIM};font-size:{self.size_pt}pt">{name}</span>&nbsp; '
            f'<span style="font-size:{s}pt">{flag}<b style="color:{ink}">{shown}</b></span>'
        )
        return short != text

    def show_view(self, v):
        """Put a view on the panel. Only redraws what changed."""
        small_panel = self.small and v["live"] and not v["review"]
        for w in (self.plan_line, self.now_line, self.ticker):
            w.setVisible(small_panel)
        self.label.setVisible(not small_panel)
        if not small_panel:
            text = render(v, self.size_pt, self.cfg.get("history", 3))
            if text != self.shown:
                self.shown = text
                self.label.setText(text)
                height = self.label.heightForWidth(self.inner)
                self.label.setGeometry(PAD, 10, self.inner, height)
                self.setFixedHeight(height + 20)
            return
        dead = v["recap"] and v["recap"]["dead"]
        content = small_recap(v) if dead else small(v, self.cfg.get("history", 3))
        if content == self.shown:
            return
        self.shown = content
        (plan_name, plan), (now_name, now), danger, stale, rows = content
        cut = self.one_line(v, self.plan_line, plan_name, plan, self.size_pt + 1, INK)
        extra = row(plan_name, paint(plan, v)) if cut else ""
        word = DANGER[danger][1] if not stale else ""
        if self.one_line(v, self.now_line, now_name, now, self.size_pt + 4, DIM if stale else INK, word):
            extra += row(now_name, paint(now, v))
        y = 8
        for w, size in ((self.plan_line, self.size_pt + 1), (self.now_line, self.size_pt + 4)):
            height = QFontMetrics(self.font_at(size, True)).height()
            w.setGeometry(PAD, y, self.inner, height)
            y += height + 3
        line = QFontMetrics(self.font_at(self.size_pt)).lineSpacing()
        self.ticker.setGeometry(PAD, y + 1, self.inner, line * self.ticker.lines + 1)
        # A new call starts the scrolling over, so the newest information comes first.
        self.ticker.set_text(extra.replace(GAP, "margin:0") + rows, restart=now != self.last_call)
        self.last_call = now
        self.setFixedHeight(y + line * self.ticker.lines + 10)

    def refresh(self):
        self.show_view(self.coach.view())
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
            self.small, self.shown = not self.small, None
        elif name == "plan":
            self.coach.ask_plan("the player asked for a fresh plan")
        elif name in ("good", "bad"):
            self.coach.rate(name == "good")
        elif name == "hero":
            self.coach.next_hero()
        elif name.isdigit():
            self.coach.set_position(int(name))
        elif name == "quit":
            QGuiApplication.quit()


HOTKEYS = {"H": "hide", "C": "compact", "P": "plan", "N": "hero", "G": "good", "B": "bad", "Q": "quit"}
HOTKEYS |= {str(p): str(p) for p in range(1, 6)}  # the position you play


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
