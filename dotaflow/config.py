import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"
ASSETS = ROOT / "assets"  # hero/item art and constants, downloaded by setup
RUNTIME = ROOT / "runtime"  # llama.cpp and model files, downloaded by setup
SESSIONS = ROOT / "sessions"
DEBUG = ROOT / "debug"


def load() -> dict:
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)
