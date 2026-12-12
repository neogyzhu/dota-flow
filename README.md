# Dota Flow

A local AI coach for Dota 2. It watches your screen and shows live calls, team strategy and a route to winning in a
transparent window at the top right. Everything runs on your PC.

**Read this first:** Valve has not approved this. It only looks at the screen, but Valve has said that applications reading data
from the Dota client during a match can lead to a permanent ban. Try it on a recorded video first. Playing with it is at your own risk.

## Windows

1. Download or clone this folder, then double-click `setup.bat` (about 4-8 GB of downloads, once).
2. Try it safely: `start.bat demo C:\path\to\match.mp4` with a recording of one of your matches.
3. In Dota: Settings, Video, choose **Borderless Window**, and keep the minimap on the left.
4. Double-click `start.bat`, then play. It finds your hero and starts coaching within about 20 seconds.

| Ctrl+Alt+ | |
|---|---|
| H | hide or show |
| C | compact or full |
| P | new plan now |
| G / B | good call / bad call (becomes training data) |
| Q | quit |

Settings are in `config.toml`. If Dota loses frames, lower `fps` first, then set `model = "2b"`.
If something looks wrong: take a screenshot and run `start.bat calibrate shot.png`, and look in `dotaflow.log`.

## Development

See `CLAUDE.md` and `docs/STATUS.md`. On a Mac: `./dev setup`, `./dev check`, `./dev eval`.
