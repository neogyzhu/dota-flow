# Playbook: what each position does when

The text the model gets is `dotaflow/data/playbook.json`. Edit it there; this page says where it comes from. The limits are in `sensible()`, `focus()` and
`check()` in `dotaflow/playbook.py`.

| | Lane (to about 10:00) | Early (to 18:00) | Mid (to 32:00) | Late |
|---|---|---|---|---|
| 1 carry | Last hits, don't die, stay in lane | Wave, camp, wave. Only close fights that go well | Use the item timing | Stay with the team, buyback |
| 2 mid | Last hits, runes, careful when supports are missing, short trips to side lanes from 5:30 | Set the pace with a partner | Kills from the dark, then take | Catch whoever is alone |
| 3 offlane | Pressure their carry, kill with numbers | Pressure the map, get the initiation item | Start the fights | Protect the cores |
| 4 | Win the offlane, help mid around 4:00 and 6:00 | Be where the next play is | Vision, then smoke | Vision, save |
| 5 | Protect the carry, pull, ward | Keep the farming core alive | Vision before objectives | Save the core |

Before 0:30 is its own stage, *start*: no farming talk, only fight at level 1 with those who are there, or walk to the lane.
Laning ends at 10:00, or from 6:48 on if our own lane's first tower fell.

## Measured: 1,714 professional matches, 90 days up to 2026-12-12

| Event | Earliest 5% | Half of matches |
|---|---|---|
| First tower (any lane) | 6.8 min | 9.9 |
| Mid first tower | 7.3 | 12.6 |
| First second tower | 16.6 | 25.7 |
| Roshan | 18.4 | 24.9 |
| High ground | 24.3 | 33.9 |

- Carries have 25 last hits at 5:00, 64 at 10:00, 123 at 15:00. Supports about 7 at 10:00.
- Between 5:00 and 15:00 carries join about 76% of fights **their team has**, supports about 93%. These are teams that communicate and farm far better than
  public games, so the coach is stricter with carries than this number.
- Win chance from kills and towers is right in 70% of matches it had not seen. It only sorts matches into ahead, even and behind.

## How it reads the map

- *Lane*: where the player is seen from 0:30 to 5:00, after 5 seconds there. Three or more together before 1:30 is a fight, not a lane. Until it is
  known the coach says "your lane". Only if the player isn't found on the minimap by 1:30 does it use the lane that goes with the position.
- *Position*: what strong teams pick each hero for, corrected by the lane each hero is seen in. Ctrl+Alt+1 to 5 or `--position` overrides it.
  When position or lane turns out different for 3 seconds, the plan is thrown away at once and a new one is made.
- *Respect what the player does*: in their own lane nobody is told to leave it, avoid it or go to the base, unless health is low.
- *Clock before the creeps*: it counts down. Two readings that go down at the speed of time are taken as time before 0:00.
- *Fight*: five or more heroes of both teams together, or three with a fresh death. Distance is walking time or teleport to our nearest tower.
- *Join or not*: health above 60%, no worse than one hero short, and close enough: 7 s for a laning carry or offlaner, 10 s for a carry until 18:00, 14-16 s otherwise.
- *Danger*: who is there now, who was last seen close enough to have arrived, and three or more enemies missing on their side of the map.

The seconds and distances in this section are our choice, not measured. Change them when real matches say so.

## Sources

Read 2026-12-12: [roles](https://dota2protips.com) (over-fighting before minute 10 is the common carry mistake; the passive offlaner is the common offlane one), neznakov.com on the offlane stages,
teamsmurf.com on high-rank offlane, boostpirate.com on position 4, commonsensedota2.com (wave, camp, wave; a dangerous hero unseen for 15-20 s is coming), senseos.gg on positions.
Searches gave no usable Reddit threads. No strong player has checked the playbook yet.
