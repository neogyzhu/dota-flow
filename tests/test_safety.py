"""Player safety rules from CLAUDE.md, enforced. Don't weaken this test to make a feature fit."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = {
    "reading or changing another process": r"ReadProcessMemory|WriteProcessMemory|OpenProcess\b|VirtualAllocEx"
    r"|CreateRemoteThread|\bpymem\b|\bfrida\b",
    "hooking other programs": r"SetWindowsHookEx|\bpyWinhook\b|\bpynput\b|^\s*import keyboard",
    "sending input": r"SendInput|keybd_event|mouse_event|PostMessage|pyautogui|pydirectinput|SendKeys",
    "hiding from capture": r"SetWindowDisplayAffinity|WDA_EXCLUDEFROMCAPTURE",
    "looking up players": r"api\.opendota\.com/api/players|GetPlayerSummaries|steamid",
}


def test_no_forbidden_apis():
    hits = [
        f"{path.name}: {why}"
        for path in (ROOT / "dotaflow").rglob("*.py")
        for why, pattern in FORBIDDEN.items()
        if re.search(pattern, path.read_text(encoding="utf-8"), re.I | re.M)
    ]
    assert not hits, hits


def test_no_safety_promises():
    text = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "dotaflow").rglob("*.py"))
    assert not re.search(r"vac.safe|undetect|ban.?proof", text, re.I)


def test_data_feed_stays_on_this_pc_and_asks_only_for_what_we_use():
    from dotaflow import gsi

    assert gsi.HOST == "127.0.0.1"
    # No draft (opponent scouting), no other players' blocks, no chat events.
    assert set(gsi.BLOCKS) == {"provider", "map", "player", "hero", "abilities", "items", "buildings", "minimap"}
