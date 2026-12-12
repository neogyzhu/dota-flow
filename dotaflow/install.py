"""Downloads the model runtime, the model, and Dota art and data. All files are pinned or checked."""

import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from .config import ASSETS, RUNTIME
from .trace import step

LLAMA = "b13171"
GITHUB = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA}/"
CONSTANTS = "https://raw.githubusercontent.com/odota/dotaconstants/master/build/"
CDN = "https://cdn.cloudflare.steamstatic.com"
PINS = json.loads((Path(__file__).parent / "data" / "pins.json").read_text())


def nvidia():
    """(total memory in GB, highest CUDA version the driver supports), or None."""
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    try:
        q = [exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits"]
        mem = subprocess.run(q, capture_output=True, text=True, timeout=20).stdout
        cuda = re.search(r"CUDA Version:\s*([\d.]+)", subprocess.run([exe], capture_output=True, text=True).stdout)
        return max(int(x) for x in mem.split()) / 1024, float(cuda[1]) if cuda else 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def pick_model(choice="auto"):
    """Leave about 4 GB of graphics memory for Dota itself."""
    if choice != "auto":
        return choice
    gpu = nvidia()
    gb = gpu[0] if gpu else 8
    return "9b" if gb >= 15 else "4b" if gb >= 7.5 else "2b"


def fetch(url, path, sha=None, size_note=""):
    """Download with resume. A file whose checksum is wrong is deleted, never used."""
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    for attempt in range(6):
        have = part.stat().st_size if part.exists() else 0
        try:
            headers = {"Range": f"bytes={have}-"} if have else {}
            with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=60) as r:
                if r.status_code == 416:
                    break
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0)) + (have if r.status_code == 206 else 0)
                with open(part, "ab" if r.status_code == 206 else "wb") as f:
                    done, last = f.tell(), 0.0
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if time.monotonic() - last > 1 and total:
                            last = time.monotonic()
                            print(f"\r  {path.name}: {done / total:.0%} of {total / 1e9:.1f} GB  ", end="", flush=True)
            break
        except httpx.HTTPError as e:
            if attempt == 5:
                raise
            print(f"\n  connection problem ({type(e).__name__}), resuming")
            time.sleep(3)
    if sha:
        with open(part, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                part.unlink()
                raise SystemExit(f"{path.name} did not match its checksum and was deleted. Run setup again.")
    part.rename(path)
    print(f"\r  {path.name}: done{' ' * 20}")
    return path


def runtime_builds():
    """Best first. The self-test moves on to the next one if a build doesn't run on this PC."""
    if sys.platform == "darwin":
        return [("metal", [f"llama-{LLAMA}-bin-macos-arm64.tar.gz"])]
    gpu, builds = nvidia(), []
    for v in ("13.5", "12.4"):
        if gpu and gpu[1] >= float(v):
            builds.append(
                (f"cuda{v}", [f"llama-{LLAMA}-bin-win-cuda-{v}-x64.zip", f"cudart-llama-bin-win-cuda-{v}-x64.zip"])
            )
    return [*builds, ("vulkan", [f"llama-{LLAMA}-bin-win-vulkan-x64.zip"])]


def install_runtime(name, files):
    folder = RUNTIME / f"{LLAMA}-{name}"
    if not (folder / "ok").exists():
        for f in files:
            archive = fetch(GITHUB + f, RUNTIME / f, PINS[f])
            if f.endswith(".zip"):
                with zipfile.ZipFile(archive) as z:
                    z.extractall(folder)
            else:
                with tarfile.open(archive) as t:
                    t.extractall(folder, filter="data")
            archive.unlink()
        (folder / "ok").touch()
    return next(p for p in folder.rglob("llama-server*") if p.suffix in ("", ".exe") and p.is_file())


def install_model(size):
    folder = RUNTIME / "models" / size
    base = f"https://huggingface.co/unsloth/Qwen3.5-{size.upper()}-GGUF/resolve/main/"
    names = (f"Qwen3.5-{size.upper()}-UD-Q4_K_XL.gguf", "mmproj-F16.gguf")
    return [fetch(base + n, folder / n, PINS[f"{size}/{n}"]) for n in names]


def install_assets(refresh=False):
    ASSETS.mkdir(exist_ok=True)
    with httpx.Client(timeout=40, follow_redirects=True) as c:

        def get(url, path):
            if path.exists() and not refresh:
                return True
            path.parent.mkdir(parents=True, exist_ok=True)
            for pause in (0, 2, 10):
                time.sleep(pause)
                try:
                    r = c.get(url)
                    if r.status_code == 200:
                        path.write_bytes(r.content)
                        return True
                    if r.status_code == 404:
                        return False
                except httpx.HTTPError:
                    pass
            return False

        for n in ("heroes", "items", "abilities", "hero_abilities"):
            if not get(f"{CONSTANTS}{n}.json", ASSETS / f"{n}.json"):
                raise SystemExit("Could not download Dota data. Check your connection and run setup again.")
        heroes = json.loads((ASSETS / "heroes.json").read_text(encoding="utf-8")).values()
        jobs = []
        for h in heroes:
            n = h["name"][14:]
            jobs += [(h["img"], ASSETS / "heroes" / f"{n}.png"), (h["icon"], ASSETS / "icons" / f"{n}.png")]
        for k, i in json.loads((ASSETS / "items.json").read_text(encoding="utf-8")).items():
            if i.get("img") and not k.startswith("recipe"):
                jobs.append((i["img"], ASSETS / "items" / f"{k}.png"))
        with ThreadPoolExecutor(8) as pool:
            ok = list(pool.map(lambda j: get(CDN + j[0].split("?")[0], j[1]), jobs))
        print(f"  hero and item art: {sum(ok)} of {len(ok)}")
        missing = [h for h in heroes if not (ASSETS / "popularity" / f"{h['name'][14:]}.json").exists() or refresh]
        if missing:
            print(f"  item builds for {len(missing)} heroes: a few minutes, OpenDota limits the speed")
        for h in missing:
            get(
                f"https://api.opendota.com/api/heroes/{h['id']}/itemPopularity",
                ASSETS / "popularity" / f"{h['name'][14:]}.json",
            )
            time.sleep(1.1)


# ---------- Dota's data feed ----------
FEED_FILE = "gamestate_integration/gamestate_integration_dotaflow.cfg"


def steam_folders():
    """Where Steam may be installed."""
    if sys.platform == "win32":
        import winreg

        for root, key, name in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(root, key) as k:
                    yield Path(winreg.QueryValueEx(k, name)[0])
            except OSError:
                pass
        yield Path(r"C:\Program Files (x86)\Steam")
    else:
        yield Path.home() / "Library/Application Support/Steam"
        yield Path.home() / ".steam/steam"


def dota_folder(chosen=""):
    """Dota's `game/dota/cfg` folder, or None. Steam can keep games on several drives."""
    libraries = []
    for steam in steam_folders():
        libraries.append(steam)
        listing = steam / "steamapps" / "libraryfolders.vdf"
        if listing.is_file():
            text = listing.read_text(encoding="utf-8", errors="replace")
            libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    options = [Path(chosen)] if chosen else []
    options += [x / "steamapps" / "common" / "dota 2 beta" for x in libraries]
    return next((cfg for o in options if (cfg := o / "game" / "dota" / "cfg").is_dir()), None)


def feed_token():
    """A password between Dota's settings file and us, so no other program can feed us false data."""
    path = RUNTIME / "gsi_token.txt"
    if not path.exists():
        RUNTIME.mkdir(exist_ok=True)
        path.write_text(secrets.token_hex(16))
    return path.read_text().strip()


def install_feed(cfg):
    """Add our settings file to Dota, the only file we ever write there. Returns what happened."""
    from .gsi import config_text

    folder = dota_folder(cfg["gsi"]["dota_path"])
    if not folder:
        return "not found"
    path, text = folder / FEED_FILE, config_text(cfg["gsi"]["port"], feed_token())
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return "ready"
    try:
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as e:
        return f"not written: {e}"
    return "added"


def remove_feed(cfg):
    folder = dota_folder(cfg["gsi"]["dota_path"])
    if folder:
        (folder / FEED_FILE).unlink(missing_ok=True)
    return folder


class Server:
    """Runs llama.cpp on this PC only (127.0.0.1)."""

    def __init__(self, exe, model, mmproj, port=8091):
        self.cmd = [str(exe), "-m", str(model), "--mmproj", str(mmproj), "--host", "127.0.0.1", "--port", str(port)]
        # Two slots: live calls keep flowing while a strategy update is being written.
        # 8k tokens each is plenty: the longest question plus answer measured so far is under 3k.
        self.cmd += ["-c", "16384", "-np", "2", "-ngl", "99", "--jinja", "--reasoning-budget", "0"]
        self.size = model.parent.name
        self.proc = None

    def start(self, brain, timeout=180):
        if brain.healthy():
            return True  # already running, for example left over from a crash
        flags = 0x08000000 if sys.platform == "win32" else 0  # no extra console window
        step("START", "model server: " + " ".join(self.cmd), detail=True)
        with open(RUNTIME / "server.log", "w") as log:
            self.proc = subprocess.Popen(self.cmd, stdout=log, stderr=log, creationflags=flags)
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.proc.poll() is None:
            if brain.healthy():
                return True
            time.sleep(0.5)
        self.close()
        return False

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def installed_server(size):
    """The server for the build that passed the self-test, or None if setup hasn't finished."""
    chosen = RUNTIME / "build.txt"
    if not chosen.exists():
        return None
    folder = RUNTIME / f"{LLAMA}-{chosen.read_text().strip()}"
    files = list((RUNTIME / "models" / size).glob("*.gguf"))
    # Tell them apart by name. Sorting gives a different order on Windows than on a Mac.
    vision = [f for f in files if "mmproj" in f.name]
    model = [f for f in files if "mmproj" not in f.name]
    if not folder.exists() or not vision or not model:
        return None
    exe = next(p for p in folder.rglob("llama-server*") if p.suffix in ("", ".exe") and p.is_file())
    return Server(exe, model[0], vision[0])
