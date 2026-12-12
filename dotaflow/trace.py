"""The running commentary in the terminal: what the program sees, decides and waits for.

Every line has a source so a stuck step is easy to find:
  START loading  GSI Dota's own data  EYES looking at the screen  READ numbers and hero name from the screen
  STATE what changed
  CALL live advice  PLAN strategy  REVIEW after the match  WAIT what is missing  ERROR what failed
The terminal shows steps. dotaflow.log also has the full questions sent to the model.
"""

import logging
import sys
import time

from . import config

log = logging.getLogger("dotaflow")
_last = {}


def setup(everything=False):
    log.setLevel(logging.DEBUG)
    log.propagate = False
    log.handlers.clear()
    file = logging.FileHandler(config.ROOT / "dotaflow.log", mode="w", encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if everything else logging.INFO)
    console.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # an odd character must not stop the coach
    log.addHandler(file)
    log.addHandler(console)


def step(source, text, *, detail=False, every=0.0, key=None):
    """`every` limits a repeated line to once per that many seconds, unless its text changed."""
    if every:
        k, now = key or source, time.monotonic()
        before = _last.get(k)
        if before and before[0] == text and now - before[1] < every:
            return
        _last[k] = (text, now)
    log.log(logging.DEBUG if detail else logging.INFO, "%-6s %s", source, text)


def error(text, every=0.0):
    now = time.monotonic()
    if every and now - _last.get(text, (None, -every))[1] < every:
        return
    _last[text] = (None, now)
    log.error("%-6s %s", "ERROR", text, exc_info=True)
