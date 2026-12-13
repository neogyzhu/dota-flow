"""What happened in the fight that just ended, from what was recorded. The model explains it and never guesses."""

from . import playbook
from .eyes import place_name

BEFORE = 20  # seconds before a death that belong to the same fight
SETTLED = 5  # seconds without a death until a fight counts as over
ACTIVE = set(
    "black_king_bar blink satanic glimmer_cape force_staff ghost cyclone manta sheepstick shivas_guard lotus_orb "
    "crimson_guard pipe mekansm guardian_greaves abyssal_blade hurricane_pike".split()
)  # items that change a fight when pressed


def fallen(m, now, at, window=BEFORE):
    """Who died in this fight, in order: [(time, hero)]. Deaths far from `at` belong to another fight."""
    return [
        (t, h)
        for t, h, xy in m.fallen
        if now - t < window and (h == m.me or not xy or not at or playbook.dist(xy, at) < 3000)
    ]


def finished_fight(m, now):
    """The time of the last death, if a fight of three or more deaths near us has just ended. Otherwise None."""
    if m.me not in m.seen or m.is_dead(m.me):
        return None
    dead = fallen(m, now, m.seen[m.me][:2], BEFORE + SETTLED)
    if m.me in [h for _, h in dead]:
        return None  # that one was explained while we were dead
    return dead[-1][0] if len(dead) >= 3 and now - dead[-1][0] >= SETTLED else None


def story(m, now, left=()):
    """Lines of facts about the fight. Unknown things are not mentioned. `left`: what `unused` found when we died."""
    kb, spot = m.kb, m.seen.get(m.me)
    grave = next((xy for _, h, xy in reversed(m.fallen) if h == m.me), None) if m.is_dead(m.me) else None
    at = grave or (spot[:2] if spot else None)
    dead = fallen(m, now, at, BEFORE + SETTLED)
    ours = [h for _, h in dead if h in m.team()]
    theirs = [h for _, h in dead if h in m.team(False)]
    out = [f"RESULT we lost {len(ours)}, they lost {len(theirs)}"]
    if at:
        out.append(f"PLACE near {place_name(*at)}")
    if dead:
        names = [f"{'you' if h == m.me else ('our ' if h in ours else 'their ') + kb.name(h)}" for _, h in dead]
        out.append("ORDER OF DEATHS " + ", then ".join(names))
    died = next((t for t, h in reversed(dead) if h == m.me), None)
    past = [x for x in m.trail if (died or now) - BEFORE < x["at"] <= (died or now)]
    if past:
        first = past[0]
        peak = max(past, key=lambda x: (x["close"][1], -x["close"][0]))  # the worst moment
        a, b = peak["close"]
        out.append(f"HEROES NEAR YOU at the worst moment: {a} of us, you included, against {b} visible enemies")
        if first["missing"]:
            out.append("ENEMIES NOT VISIBLE just before it: " + ", ".join(map(kb.name, first["missing"])))
        if died:
            if first["health"] is not None:
                out.append(f"YOUR HEALTH {round(died - first['at'])} s before you died was {first['health']:.0%}")
            full = [x["at"] for x in past if (x["health"] or 0) > 0.8]
            if full and died - full[-1] <= 4:
                out.append(f"YOU WENT DOWN from over 80% health in about {max(1, round(died - full[-1]))} s")
    if died and left:
        out.append("NOT USED although ready when you died: " + ", ".join(left))
    gold = m.read.get("gold")
    if died and gold and gold > 1500:
        out.append(f"UNSPENT GOLD {gold}")
    return out


def unused(m):
    """Learned active spells and big items that were off cooldown at the moment of death. Only Dota's data can tell."""
    if not m.own:
        return []
    mana = m.trail[-1]["mana"] if m.trail else None
    if mana is not None and mana < 0.15:
        return []  # ready, but there was nothing to pay for it
    spells = [
        m.kb.spell_name(k, m.own.hero) for k, level, cd, _, passive in m.own.spells if level and not cd and not passive
    ]
    return [s for s in spells if s] + [m.kb.item_name(k) for k, cd in m.own.items if k in ACTIVE and not cd]


def short(lines):
    """One line for the panel, straight from the record."""
    lines = {x.split(" ", 1)[0]: x.split(" ", 1)[1] for x in lines}
    out = [lines["RESULT"][0].upper() + lines["RESULT"][1:]]
    if "HEROES" in lines:
        a, b = [w for w in lines["HEROES"].split() if w.isdigit()]
        out.append(f"{a} of us against {b} they showed" if b != "0" else "No enemy was visible")
    if "NOT" in lines:
        out.append("Not used: " + lines["NOT"].split(": ", 1)[1])
    return ". ".join(out)
