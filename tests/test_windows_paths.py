"""Windows-only code run against stand-ins. Catches typos and logic slips, not real Windows behaviour."""

import ctypes
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dotaflow import install
from dotaflow.overlay import HOTKEYS, listen_hotkeys  # imported before any test pretends to be Windows


@pytest.fixture
def windows(monkeypatch):
    user32 = MagicMock()
    user32.FindWindowW.return_value = 42
    user32.GetForegroundWindow.return_value = 42

    def client_rect(hwnd, ref):
        ref._obj.right, ref._obj.bottom = 2560, 1440

    def to_screen(hwnd, ref):
        ref._obj.x, ref._obj.y = 100, 50

    user32.GetClientRect.side_effect, user32.ClientToScreen.side_effect = client_rect, to_screen
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32), raising=False)
    return user32


def test_captures_only_the_dota_window_and_only_in_front(windows):
    from dotaflow.capture import ScreenSource

    s = ScreenSource()
    s.mss_factory = lambda: SimpleNamespace(
        grab=lambda r: SimpleNamespace(bgra=bytes(r["width"] * r["height"] * 4), width=r["width"], height=r["height"])
    )
    assert s.grab().shape == (1440, 2560, 3) and s.rect == (100, 50, 2560, 1440)
    windows.GetForegroundWindow.return_value = 7  # alt-tabbed: never look at other windows
    assert s.grab() is None and s.rect is None


def test_hotkeys(windows):
    messages = [(0x0312, 1), (0x0312, 2)]

    def get(ref, *_):
        if not messages:
            return 0
        ref._obj.message, ref._obj.wParam = messages.pop(0)
        return 1

    windows.RegisterHotKey.return_value, windows.GetMessageW.side_effect = 1, get
    got = []
    listen_hotkeys(got.append)
    assert got == list(HOTKEYS.values())[:2]


@pytest.mark.parametrize(
    "memory,cuda,model,builds",
    [
        ("24564", "13.6", "9b", ["cuda13.5", "cuda12.4", "vulkan"]),
        ("8188", "12.8", "4b", ["cuda12.4", "vulkan"]),
        ("6144", "11.0", "2b", ["vulkan"]),
        (None, None, "4b", ["vulkan"]),
    ],
)
def test_model_and_build_for_each_graphics_card(monkeypatch, memory, cuda, model, builds):
    def run(cmd, **_):
        if memory is None:
            raise FileNotFoundError
        return SimpleNamespace(stdout=memory + "\n" if len(cmd) > 1 else f"| Driver 1.0  CUDA Version: {cuda} |")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(install.shutil, "which", lambda _: None)  # shutil itself needs real Windows
    monkeypatch.setattr(sys, "platform", "win32")
    assert install.pick_model() == model
    assert [name for name, _ in install.runtime_builds()] == builds
    assert all(f in install.PINS for _, files in install.runtime_builds() for f in files)


def test_wrong_checksum_is_never_kept(monkeypatch, tmp_path):
    import httpx

    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b"tampered"))
    monkeypatch.setattr(httpx, "stream", httpx.Client(transport=transport).stream)
    with pytest.raises(SystemExit):
        install.fetch("https://example.test/f", tmp_path / "f", "0" * 64)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("order", [1, -1])
def test_start_tells_model_and_vision_files_apart_in_any_order(monkeypatch, tmp_path, order):
    monkeypatch.setattr(install, "RUNTIME", tmp_path)
    names = ["Qwen3.5-9B-UD-Q4_K_XL.gguf", "mmproj-F16.gguf"]
    build, models = tmp_path / f"{install.LLAMA}-vulkan", tmp_path / "models" / "9b"
    build.mkdir()
    models.mkdir(parents=True)
    (tmp_path / "build.txt").write_text("vulkan")
    (build / "llama-server.exe").touch()
    for n in names:
        (models / n).touch()
    real = type(tmp_path).glob
    monkeypatch.setattr(type(tmp_path), "glob", lambda self, p, **kw: sorted(real(self, p, **kw), reverse=order < 0))
    cmd = install.installed_server("9b").cmd
    assert cmd[cmd.index("-m") + 1].endswith(names[0]) and cmd[cmd.index("--mmproj") + 1].endswith(names[1])
