# 0004 Lines we don't cross

2026-12-11.

**Decision.** Visible pixels only. No game memory, files, network, injection, input or opponent lookup. No hiding: the overlay
stays visible to screen capture, and we mask our own window out of frames instead of excluding it from capture.

**Why.** Users' accounts are at stake, and hiding from capture is what cheats do. `tests/test_safety.py` blocks the known APIs.
