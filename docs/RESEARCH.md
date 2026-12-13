# Research log

Facts from outside the repo, with sources. Checked on 2026-12-11 unless noted. Use the `research` skill to update.

## Valve's rules and ban risk

- "If you are running any application that reads data from the Dota client as you're playing games, your account can be
  permanently banned from playing Dota." Valve, [2023-02-21](https://www.dota2.com/newsentry/5059268099256054054). Context:
  40,000 bans for software reading hidden client data. The wording makes no exception for overlays.
- The Steam [Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/) bans cheats, unauthorized
  third-party software that gives an unfair advantage, automation, *creating* cheats, and commercial use of Steam content.
- 2023-02-27: Valve disabled functions used by third-party draft tools. 2024-02-08: new detection and a ban wave.
  Overplus users (skin changer with camera and counter-pick features) were [reported banned](https://hawk.live/posts/what-is-overplus-dota-2).
- **Not found:** any Valve statement approving or banning screen-reading coaches. Treat the risk as real and unknown.
- GSI is Valve's own feature (needs `-gamestateintegration` since 2022-03-11).

## What GSI sends to a player in a match (checked 2026-12-12)

From other projects' captures, not our own test. Strongest source: a [real 15-block capture](https://github.com/Freshair129/kohbor/blob/main/crates/kohbor-gsi/tests/captured/in-progress-fifteen.json)
of a Radiant player at 8:47.

- **Own hero, exact:** gold, GPM, KDA, last hits, level, health, mana, position, items, ability cooldowns, buyback, stuns and silences.
- **Match:** clock, score, day or night, paused. Own team's buildings with health.
- **`minimap` block:** allied heroes and *visible* enemy heroes by name with position, towers of both sides, creeps, wards, outposts.
  This led to decision 0006. World position to minimap picture is a straight line, within 1.3 px on 18 towers.
- **Empty for a player:** `draft`, `roshan`, `couriers`, `neutralitems`. Nothing on enemy items, levels, health or respawn time.
- **Conflicts:** [one project](https://github.com/mystery4f/oh-my-dota2/blob/main/docs/TODO.md) got no minimap data at all. Valve has
  [open reports](https://github.com/ValveSoftware/Dota2-Gameplay/issues/28802) of wrong creep positions in it.
  [Another](https://github.com/muhamuttaqien/dota-ai-assistant) says not to judge enemy towers from it.
- **Spectators** get full data on all players ([source](https://github.com/xzion/dota2-gsi)). Not checked for replays.

## Competitors

| | Input | Notes |
|---|---|---|
| [GankAI](https://gankai.gg/) | GSI | Closed beta, "no subscription walls", claims "100% VAC safe" |
| [LaneMind](https://www.lanemind.com/dota-2-ai-coach) | GSI | Free tier, post-match review, bring your own key |
| [BigBro](https://mybigbro.com/) | GSI + draft screen scan | Windows and Mac, ask questions mid-game |
| [Dota Plus](https://www.dota2.com/plus) | Valve | CDN$5.45/month: item, ability, hero suggestions |

None of the three overlays says whether its model runs locally. LaneMind and BigBro paid prices: not checked.

## Models and engines

- Qwen3.5 2B / 4B / 9B: vision, Apache 2.0 ([4B GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF)). Q4 plus vision file: 1.9 / 3.3 / 6.4 GB.
- [Seppia](https://github.com/sfumato-ai/seppia): fast CUDA-only engine, "super early beta". Runs only Qwen4-35B-A3B and
  Inkling-2-Mini. 12-16 GB cards work with about 20 GB of weights held in RAM. BUSL-1.1: free below $1M
  revenue/funding/budget, and embedding in an end-user app is allowed. Not a model, not a training tool.
- Steam survey: 8 GB is the most common VRAM size (about a third); 24 GB is under 2%.

## How to keep a model inside rules (2026-12-12)

- Best practice is three layers: offer only legal actions (action masking), state the rules in the prompt, then check the answer with code and
  retry with the exact error. We do all three, see 0007.
- Playbook sources and measured timings: `docs/PLAYBOOK.md`. OpenDota's explorer (free, no key) allows a few queries a minute.

## Game AI papers

- [MOBA-VL](https://arxiv.org/abs/2609.38428): Qwen3.5-9B tuned on 860 pro matches (460 h) for live commentary. 1 frame per
  second; 559 ms median per turn on an H100. Telemetry as a training reward raised event recall from 34.5 to 42.1.
- [DirCast](https://arxiv.org/abs/2610.31734): Qwen3-VL-8B with LoRA, 27 Dota matches. Removing game-state text from the input cut
  accuracy from 27.0 to 22.6. Lesson: **give the model structured facts, not only pixels.**
- Neither measured made-up game facts. Both do commentary (what happened), not coaching (what to do).
- [Dota2-Commentary](https://arxiv.org/abs/2212.10935): 234 matches, 7,473 Chinese commentaries.
- Replay parsers: [Clarity](https://github.com/skadistats/clarity) (Java), [gem-dota](https://github.com/whanyu1212/gem-dota) (Python).

## Patch 7.42 / 7.42a (Nov 2026), what changes strategy

In `dotaflow/data/timers.json`, from Valve's notes. Rune timings there come from
[7.41 community guides](https://senseos.gg/guides/dota-2/objective-timers/), since 7.42 doesn't list changes.

## Training prices

- RTX 4090 about $0.45-0.90/hour, H100 about $2-4/hour ([snapshot, 2026-12-10](https://aliteq.com/runpod-vs-vast-vs-lambda-cheapest-gpu-cloud)).
- LoRA memory (Unsloth guide): 4B 10 GB, 9B 22 GB.

## Our own measurements

2026-12-11, MacBook Air M5, 16 GB, five labelled store frames (older HUD):

- Heroes 50/50, deaths 50/50, items 21/22, HUD numbers 75/75 with 4B and with 9B. Changed portraits were left blank, not misread.
- Dead portraits: saturation at most 18; alive at least 76. Item match scores: false at most 0.80, real at least 0.85.
- Time per answer: 4B read 5 s, call 4-6 s, plan 10-14 s. 9B call 7-10 s, plan 21-23 s.
- Explaining each answer field in the prompt turned useless plans ("Take Roshan" in every field) into specific ones. "4 v 5" was misread as an
  advantage; "we are DOWN 1" was not. A free-form match review invented a death; one limited to recorded moments did not.
- Graphics memory, from llama.cpp's own log with two 8k slots (Metal; CUDA adds some overhead): 9B 6.8 GB, 4B 4.3 GB. Largest question 2,500 tokens.
- Owner's PC: RTX 4070, 12 GB, 8 GB shared memory, which suggests 16 GB of system RAM. Seppia's 35B model needs about 20 GB in RAM, so it won't fit.
