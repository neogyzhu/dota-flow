import argparse
import signal
import sys
import threading
import time

import cv2

from . import config, learn, trace
from .trace import step

NOTICE = """
BEFORE YOU PLAY WITH THIS
Dota Flow looks at your screen and listens to Game State Integration, a feature Dota has for sending match data to other
programs. For that it adds one small settings file to your Dota folder (remove it with:  start.bat gsi --remove).
It does not read the game's memory, change the game or press keys.
But Valve has NOT approved it. Valve has said that running an application that reads data from the Dota client
while you play can lead to a permanent ban, and has not said how that applies to tools like this one.
You can try it with no risk to your account on a recorded video first:  start.bat demo C:\\path\\to\\video.mp4
Play with it at your own risk. Frames and advice are saved on this PC only (folder: sessions).
"""


def make_brain(cfg):
    from .brain import Brain
    from .knowledge import Knowledge

    kb = Knowledge()
    if not kb.heroes:
        raise SystemExit("Setup has not been run yet. Windows: setup.bat   Mac: ./dev setup")
    return kb, Brain(kb, cfg["brain"]["url"])


def start_server(cfg, brain):
    from .install import installed_server, pick_model

    if not cfg["brain"]["start_server"]:
        if not brain.healthy():
            raise SystemExit(f"No model server is answering at {cfg['brain']['url']}")
        return None
    server = installed_server(pick_model(cfg["brain"]["model"]))
    if server is None:
        raise SystemExit("The model is not installed yet. Windows: setup.bat   Mac: ./dev setup")
    step("START", f"loading the {server.size} model (up to a minute the first time)")
    if not server.start(brain):
        lines = (config.RUNTIME / "server.log").read_text(encoding="utf-8", errors="replace").splitlines()
        raise SystemExit(
            "\n".join(["The model server did not start. The last lines of runtime/server.log:", *lines[-15:]])
        )
    return server


def data_feed(args, cfg):
    """Add or remove the settings file that makes Dota send us its data."""
    from . import install

    if getattr(args, "remove", False):
        folder = install.remove_feed(cfg)
        print("Removed. Also set  enabled = false  under [gsi] in config.toml." if folder else "Dota 2 was not found.")
        return
    result = install.install_feed(cfg)
    if result == "not found":
        step("GSI", "Dota 2 was not found. Set dota_path under [gsi] in config.toml. Until then: screen only")
    elif result == "added":
        step("GSI", "added our settings file to Dota. Restart Dota if it is open")
    else:
        step("GSI", f"settings file in Dota: {result}")
    if result in ("added", "ready"):
        step("GSI", "Dota also needs the launch option  -gamestateintegration  (Steam, Dota 2, Properties)")


def setup(args, cfg):
    from . import install

    size = install.pick_model(cfg["brain"]["model"])
    gpu = install.nvidia()
    print(f"Graphics card: {f'NVIDIA with {gpu[0]:.0f} GB' if gpu else 'no NVIDIA card found'}. Model size: {size}")
    if cfg["gsi"]["enabled"]:
        data_feed(args, cfg)
    print("1/3 Dota art and data")
    install.install_assets(args.refresh)
    print("2/3 AI model (a few GB, resumes if interrupted)")
    model = install.install_model(size)
    print("3/3 Model runtime")
    _, brain = make_brain(cfg)
    for name, files in install.runtime_builds():
        exe = install.install_runtime(name, files)
        server = install.Server(exe, *model)
        print(f"  testing {name}")
        try:
            if not server.start(brain):
                print("  it doesn't run on this PC, trying the next one")
                continue
            import numpy as np

            for _ in range(2):  # the first answer includes warm-up
                brain.read(np.zeros((320, 1100, 3), np.uint8), ["axe"])
            (config.RUNTIME / "build.txt").write_text(name)
            s = brain.ms["read"] / 1000
            print(f"  works: reading the screen takes {s:.1f} s")
            if s > 4:
                print('  That is slow. Set model = "2b" in config.toml and run setup again.')
            print("\nSetup finished.")
            return
        finally:
            server.close()
    raise SystemExit("No runtime worked on this PC. Update your graphics driver and run setup again.")


def play(args, cfg):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QImage, QPixmap
    from PySide6.QtWidgets import QApplication, QLabel

    from .capture import FileSource, ScreenSource
    from .coach import Coach
    from .overlay import Overlay, listen_hotkeys
    from .recorder import Recorder

    demo = args.command == "demo"
    if not demo:
        print(NOTICE)
        accepted = config.RUNTIME / "accepted.txt"
        if not accepted.exists():
            if input("Type yes to continue: ").strip().lower() != "yes":
                return
            config.RUNTIME.mkdir(exist_ok=True)
            accepted.write_text(time.ctime())
    kb, brain = make_brain(cfg)
    source = FileSource(args.path, args.hold) if demo else ScreenSource()
    hero = None
    if args.hero:
        hero = brain.match_name(args.hero, list(kb.heroes))
        if not hero:
            raise SystemExit(f"I don't know a hero called {args.hero!r}")
    step("START", f"model setting: {cfg['brain']['model']}, knowledge for patch {kb.timers['patch']}")
    server = start_server(cfg, brain)
    step("START", "the model is ready")
    feed = None
    if cfg["gsi"]["enabled"] and not demo:  # a video has nothing to do with the Dota running now
        from .gsi import Feed
        from .install import feed_token

        data_feed(args, cfg)
        feed = Feed(cfg["gsi"]["port"], feed_token())
        feed = feed if feed.start() else None
    brain.lessons = learn.load()
    coach = Coach(cfg, kb, source, brain, Recorder(cfg["record"]["enabled"] and not demo), hero, feed)
    if args.position:
        coach.set_position(args.position)
    try:
        if demo and args.headless:
            return headless(coach)
        app = QApplication(sys.argv[:1])
        app.setQuitOnLastWindowClosed(demo)
        signal.signal(signal.SIGINT, lambda *_: app.quit())
        overlay = Overlay(coach, cfg)
        if sys.platform == "win32":
            import ctypes

            kernel = ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), 0x4000)  # below normal: Dota first
            threading.Thread(target=listen_hotkeys, args=(overlay.hotkey.emit,), daemon=True).start()
        coach.start()
        if demo:
            viewer = QLabel("Dota Flow demo")
            viewer.setWindowTitle("Dota Flow demo")
            viewer.resize(1280, 720)

            def show():
                f = coach.frame
                if f is not None:
                    img = QImage(f.tobytes(), f.shape[1], f.shape[0], f.shape[1] * 3, QImage.Format.Format_BGR888)
                    fit = Qt.AspectRatioMode.KeepAspectRatio
                    viewer.setPixmap(QPixmap.fromImage(img).scaled(viewer.size(), fit))

            timer = QTimer(viewer)
            timer.timeout.connect(show)
            timer.start(100)
            viewer.show()
        step(
            "START",
            "running. Ctrl+Alt+ N wrong hero, 1-5 your position, H hide, C compact, P new plan, G good, B bad, Q quit",
        )
        app.exec()
    finally:
        coach.stop.set()
        if feed:
            feed.close()
        if server:
            server.close()


def headless(coach):
    """Only the terminal log, no window. For tests on machines without a screen."""
    coach.start()
    while coach.status != "Recording finished":
        time.sleep(0.2)
    if coach.review:
        print("REVIEW:", coach.review)


def evaluate(args, cfg):
    from .evaluate import run, scenarios

    kb, brain = make_brain(cfg)
    server = start_server(cfg, brain)
    try:
        if not args.scenarios:
            run(brain, kb, advice=not args.quick)
        if not args.quick:
            scenarios(brain, kb, args.scenarios or 1)
    finally:
        if server:
            server.close()


def calibrate(args, cfg):
    """Draw what the vision layer finds on a screenshot, to check it after a patch or on a new resolution."""
    from .eyes import Eyes, to1080
    from .knowledge import Knowledge

    kb = Knowledge()
    img = cv2.imread(args.path)
    if img is None:
        raise SystemExit(f"Cannot read {args.path}")
    f, eyes = to1080(img).copy(), Eyes(kb)
    heroes, dead, towers = eyes.heroes(f), eyes.dead(f), eyes.towers(f)
    where = eyes.map_heroes(f, list({h for h in heroes if h}))
    print("heroes ", heroes, "\ndead   ", dead, "\nhealth ", eyes.hp_width(f), "px\nitems  ", eyes.inventory(f))
    print("towers ", towers, "\nmap    ", where)
    cx, s = f.shape[1] // 2, eyes.map_scale or 1
    for i in range(10):
        x = int(cx + (-415, 105)[i // 5] + (i % 5) * 62.4)
        cv2.rectangle(f, (x + 10, 8), (x + 52, 36), (0, 255, 255), 1)
    cv2.rectangle(f, (cx + 120, 930), (cx + 370, 1045), (255, 255, 0), 1)
    cv2.rectangle(f, (cx - 400, 925), (cx + 460, 1079), (255, 0, 255), 1)
    cv2.rectangle(f, (0, 1080 - round(280 * s)), (round(290 * s), 1079), (0, 255, 0), 1)
    for x, y in where.values():
        cv2.circle(f, (round(x * s), round(1080 - 280 * s + y * s)), 14, (0, 255, 255), 2)
    cv2.imwrite("calibrate.png", f)
    print("wrote calibrate.png")


def shot(args, cfg):
    """Render the overlay over a screenshot without opening a window."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from .preview import render_shot

    render_shot(cfg, args.path)


def main():
    p = argparse.ArgumentParser(prog="dotaflow")
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="coach a live match, or a replay in the Dota client")
    a = sub.add_parser("setup", help="download the model, runtime and Dota data")
    a.add_argument("--refresh", action="store_true", help="download art and data again, for a new patch")
    a = sub.add_parser("demo", help="coach a recorded video or a folder of screenshots")
    a.add_argument("path")
    a.add_argument("--hold", type=float, default=40, help="seconds to show each image")
    a.add_argument("--headless", action="store_true")
    for x in (run, a):
        x.add_argument("--hero", help='your hero, if it isn\'t found by itself, for example --hero "faceless void"')
        x.add_argument("--position", type=int, choices=range(1, 6), help="1 carry, 2 mid, 3 offlane, 4/5 support")
        x.add_argument("--everything", action="store_true", help="also show the full questions sent to the model")
    a = sub.add_parser("eval", help="score vision and print advice on test frames")
    a.add_argument("--quick", action="store_true", help="vision only")
    a.add_argument("--scenarios", type=int, metavar="N", help="only the advice rules: every situation N times")
    a = sub.add_parser("calibrate", help="show what the vision layer finds on a screenshot")
    a.add_argument("path")
    a = sub.add_parser("shot", help="render the overlay to overlay.png")
    a.add_argument("path", nargs="?")
    a = sub.add_parser("gsi", help="make Dota send us its match data (adds one settings file to Dota)")
    a.add_argument("--remove", action="store_true", help="take that file out again")
    sub.add_parser("learn", help="what your recorded matches say about the advice, and lessons for the next match")
    for a in sub.choices.values():
        a.add_argument("--model", choices=["2b", "4b", "9b"], help="override the model size in config.toml")
    args = p.parse_args()
    cfg = config.load()
    cfg["brain"]["model"] = args.model or cfg["brain"]["model"]
    trace.setup(getattr(args, "everything", False) or cfg.get("debug", {}).get("everything", False))
    commands = {"run": play, "demo": play, "setup": setup, "eval": evaluate, "calibrate": calibrate, "shot": shot}
    commands["gsi"] = data_feed
    commands["learn"] = lambda args, cfg: learn.report()
    commands[args.command](args, cfg)


if __name__ == "__main__":
    main()
