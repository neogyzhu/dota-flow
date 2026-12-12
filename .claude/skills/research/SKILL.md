---
name: research
description: "Use when a question needs facts from outside the repo: Valve's rules, Dota patches, competitors, open models, licences, inference engines, GPU prices, papers on game AI. Also when checking whether an existing claim is still true."
---

# Research

1. Look in `docs/RESEARCH.md` first. If an entry answers the question and is recent enough, use it.
2. Go to the primary source. In order: Valve posts and data feeds, licence files, model cards, papers,
   release pages; then reporting; then forums. SEO blogs are leads, never evidence.
3. Read the page itself. Search summaries get dates, numbers and conclusions wrong.
4. Write down the source link, the date it was published, and the date you checked it.
5. Keep apart: what the source says, what we infer, and what nobody knows.
6. Add the result to `docs/RESEARCH.md`. Correct old entries instead of adding contradicting ones.

## Useful sources that work without a browser

- Valve news: `https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid=570&feeds=steam_community_announcements&maxlength=0&count=100`
  (add `&enddate=<unix>` for older posts). The dota2.com news pages need JavaScript.
- Patch notes: `https://www.dota2.com/datafeed/patchnoteslist?language=english` and
  `.../patchnotes?version=7.42&language=english`. Hero abilities: `.../herodata?language=english&hero_id=1`.
- Heroes, items, abilities: `github.com/odota/dotaconstants` (`build/*.json`). Item popularity: OpenDota API.
- Model files and licences: `https://huggingface.co/api/models/<repo>?blobs=true`.
- Test frames: store screenshots from `https://store.steampowered.com/api/appdetails?appids=570`
  (note: they show an older HUD).

## Questions that go stale fast

Valve's stance on overlays, the current patch, competitor pricing, GPU prices, the best small vision
model, Seppia's supported models and licence. Re-check if older than a month.

## Never

- Ask for evidence that the product is "safe". Look for evidence that it is not.
- Put the owner's name, email or project in a request to an outside service.
- Republish other players' screenshots or names. Use them locally for testing only.
