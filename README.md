# Massacre Grind (EDMC plugin)

Massacre mission stacks for Federation / Empire rank grinding, across any number of systems at once.

> **Fair warning:** this is totally vibe-coded. It has been tested only on the last four ranks of one
> Federation grind, so expect rough edges, especially for Empire and for ranks beyond those.

## What you see

The display follows where you are. Every view starts with your rank and progress and the mission slots used, then roughly how
many more `+++` reputation rewards you need for the next rank. See "Rank estimate" below.

**Source system** (where most of your held missions came from), docked or not:

- **TURN IN:** finished missions grouped by the station that takes them. `▶` marks where you are docked.
- **`✓ checked` / `not yet`:** mission stations in the system that you have, or have not, docked at in the
  last two hours. Only stations you docked at in the last 60 days are known.
- **One block per target faction**, with `KILL n MORE`, the mission count, the stacking ratio, and every non-anarchy
  faction in the source system aligned with the power you are ranking up (plus any you already hold missions from).
  Factions with nothing stacked share one `+n free:` line. The others show:
  - `stack`: kills in that giver's unfinished missions.
  - `left`: how many of those you still need (estimated from your kill events).
  - `room`: how many more kills you can accept from that giver without adding to `KILL n MORE`.
    `max` marks the giver that sets the number.
  - `[F]` Federation, `[I]` Empire, `[A]` Alliance, `[·]` Independent, `[?]` not seen yet.

`↩ recheck` lists source-system stations you docked at in the last two hours, but not since you took that
target, while some faction still has room. It is skipped for a target you also took from this system in the
day before. The game does not log what a mission board offers, so this says
where to look, not what is there.

**Target system** (where the pirates are): a kill feed with `KILL n MORE`, kills `done` and `left` per giver,
how many missions the last kill counted for, missions complete here, and an **ELSEWHERE** list: kills,
assassinations and hub terminals to scan in other systems, nearest first. Systems your journals cannot place
come after the ones they can.

**Anywhere else:** turn-ins, and kills needed per target.

**Other missions:** a system with massacre targets is listed once. Its assassinations and other missions go under
that target, whichever faction they are against (several assassinations show as a count, and by name once you are
in that system). Missions bound for other systems are counted by destination system (the kill feed shows only the
current system's). Finished ones join **TURN IN**.

## Rank estimate

The game reports rank progress only at login and promotion. In between, the plugin adds an estimate for each
completed mission from the reputation reward you took. Relative to a `+++++` reward, the others count as:
`++++` 0.85, `+++` 0.7, `++` 0.35, `+` 0.1.

These weights were fitted to the author's journals. There, one `+++++` was worth about 2.55% at rank 8,
2.16% at rank 9 and 1.5% at rank 11. They are not published game values. At a rank with less than 10% of observed
gain, the plugin uses the figure from an earlier rank, reduced by 15% for each rank since.

Anything earned past 100% appears to carry into the next rank, so a promotion starts the estimate at that
overflow instead of 0%. The stretch from a promotion to your first reading is not used to learn a figure.

Held credit donations count as `+` below 450,000 cr and `++` from that amount. The percentages on turn-ins and
the "left after" count assume every other mission pays `+++`. The journal does not
say which rewards a mission will offer until you hand it in.

## Donation warning

Docked where you hold an unpaid donation, the board says so. A large red banner appears once you undock from
that station, or start a hyperspace jump out of its system. `!grind` does not hide the banner.

## Target alert

`⚠ TARGET HERE: name` appears when an open assassination's target sends you a message, interdicts you, or you
select their ship. It clears when you kill them, enter supercruise, jump or dock, or after five minutes.

## Hunting sites

Each target system shows `◎ Comp. Nav Beacon` or `◎ Haz RES` if your journals have recorded one there,
and otherwise which other RES sites were seen. Two sources are combined: the signals your journals recorded in the
last 60 days, and [Sirius Corp's bounty list](https://siriuscorp.cc/bounty/) for systems within 25 Ly of your
source system. The list is fetched at most once a day and cached in `sites_cache.json`. Only the source system's
name is sent. It can be turned off in settings.

## Promotion mission

While you hold one, `★ PROMOTION` replaces the missions-to-next-rank estimate in every view, with its kill
count or destination, and then where to turn it in.

## Hub terminal missions

Some assassinations start at a settlement's Hub Access Terminal, which is often not in the target's system. The
plugin shows the settlement and its system (from your own visits, or [Spansh](https://spansh.co.uk), which is sent
only the settlement name), and calls it out when you are in that system. Scanning the terminal clears the note.
The journal does not record where the scan says the target is, so check the game's mission panel for that.

In a system where a terminal is your only business, the view shrinks to the settlement, its body and distance
from arrival, and one line per system for what to do next, nearest first.

## Controls

- Type `!grind` in game chat to hide or show the overlay.
- If the rank % is off, type `!rank 71` (your real figure; `!rank empire 40` for the Empire). Returning to the
  main menu and loading back in does the same.
- Click the `▼ Massacre Grind` header in the EDMC window to fold that panel away. The overlay stays.
- EDMC Settings, Massacre Grind tab: view (auto, always full, always compact), rank shown, overlay position and spacing,
  and source system (leave blank to detect it).
- You can also move it with the Modern Overlay controller (group "Massacre Grind").

## Install

Download `MassacreGrind.zip` from the latest release (or take the `MassacreGrind` folder from this repo), copy the
`MassacreGrind` folder into `%LOCALAPPDATA%\EDMarketConnector\plugins` and restart EDMC.

The older EDMC-Massacres plugin draws its own overlay. Turn that off in its settings tab, or rename its
folder to `EDMC-Massacres.disabled`, so the two don't overlap.

## Limits

- `left` is an estimate. The game only reports when a whole mission is complete. Replaying the author's
  journals, the count matched on 137 of 138 completions. Kills made by wingmates that give you no bounty
  are not counted.
- Rank progress marked `≈` includes estimated gains since your last login.
- On-foot, skimmer and Thargoid massacre missions are ignored.

## Tests

    python -B tests/replay.py    # unit checks, then accuracy and current state from your journals
    python -B tests/smoke.py     # loads the plugin with EDMC stubbed out

## License

MIT, see `LICENSE`.
