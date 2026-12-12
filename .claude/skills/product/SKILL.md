---
name: product
description: "Use when deciding what Dota Flow should do next, scoping or cutting a feature, writing a spec, or thinking about pricing, positioning, competitors, licensing, onboarding or launch."
---

# Product

## Who it is for

A ranked Dota player who wants to win more and improve. In a match they have about half a second to
glance at the window. After a match they have two minutes. Design for those two moments.

## The test for every feature

1. Which moment is it for: the glance, the dead time (respawning, walking), or after the match?
2. What does the player do differently because of it? If nothing changes, cut it.
3. Can we know it from the screen or GSI, reliably? If not, what happens when we are wrong?
4. Does it cross a hard rule in `CLAUDE.md`? Then no, whatever the upside.
5. Do Dota Plus or the other overlays already do it well? Being the fourth to show rune timers is not a reason to buy.

## Where we can win

Competitors (see `docs/RESEARCH.md`) use mostly GSI. We combine it with the screen (0006), so we also see the
whole screen: both line-ups, deaths, towers and the minimap. So our edge is **team-level judgement**:
how this line-up wins, what to take after a kill, when to refuse a fight. Second edge: private and
local, no per-use API cost. Spend effort there first.

## Order of value

1. Right about the situation (perception). Wrong facts make everything else worthless.
2. Advice a strong player would agree with.
3. Said at the right moment and not repeated.
4. More features.

## Evidence

- Good signals: matches per week with the coach left on, good/bad ratings (Ctrl+Alt+G / Ctrl+Alt+B), matches until
  someone turns it off. Win rate is too noisy for small samples; don't quote it.
- Write down the guess a feature is testing and what result would make us remove it.

## Selling it

- Open weights can be copied. The subscription sells what keeps changing: patch knowledge, improved
  coaching models, personal progress.
- Before charging: legal review of Valve's non-commercial clause, a product name without "Dota", model
  and runtime licences checked, and a clear ban-risk notice before first use.
- Never promise rank gains or account safety.

## Output

A spec is one page: player moment, behaviour, what we must see on screen, failure behaviour, how we
will know it worked, what is out of scope. Record real decisions in `docs/decisions/`.
