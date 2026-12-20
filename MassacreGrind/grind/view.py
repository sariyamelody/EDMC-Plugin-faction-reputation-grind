"""Turns tracker state into rows of cells, shared by the EDMC panel and the overlay.

Which view you get depends on where you are:
  source   the system you pick missions up in: turn-ins and every faction's stack
  target   a system with pirates to kill: kill counts for that system
  summary  anywhere else
"""
from __future__ import annotations

import math
import textwrap
from collections import Counter
from datetime import timedelta

from .tracker import CmdrState, Tracker, ASSUMED_STARS, REP_WEIGHT

COLUMNS = 4  # label, stack, left, room
RANKS = {
    "Federation": ["None", "Recruit", "Cadet", "Midshipman", "Petty Officer", "Chief Petty Officer",
                   "Warrant Officer", "Ensign", "Lieutenant", "Lt. Commander", "Post Commander",
                   "Post Captain", "Rear Admiral", "Vice Admiral", "Admiral"],
    "Empire": ["None", "Outsider", "Serf", "Master", "Squire", "Knight", "Lord", "Baron",
               "Viscount", "Count", "Earl", "Marquis", "Duke", "Prince", "King"],
}
KINDS = {"altruism": "donation", "altruismcredits": "donation", "hackmegaship": "megaship hack",
         "onfoot": "on-foot", "passengervip": "passenger", "passengerbulk": "passenger"}
TAGS = {"Federation": "F", "Empire": "I", "Alliance": "A", "Independent": "·"}


def clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1] + "…"


def row(*cells: str, style: str = "normal") -> tuple[str, list[str]]:
    return style, list(cells) + [""] * (COLUMNS - len(cells))


def pick_power(tracker: Tracker, s: CmdrState, preference: str) -> str:
    if preference in RANKS:
        return preference
    count = {p: sum(tracker.allegiance.get(m.giver) == p for m in s.missions.values()) for p in RANKS}
    return "Empire" if count["Empire"] > count["Federation"] else "Federation"


def names(faction: str, system: str) -> bool:
    """Does the faction's name already say which system it is in?"""
    return system.lower() in faction.lower()


def heading(target: str, system: str) -> str:
    return target if names(target, system) else f"{target} @ {system}"


def view_for(s: CmdrState, mode: str, source: str) -> str:
    if mode == "Always full":
        return "source"
    if mode == "Always compact":
        return "summary"
    if s.system == source:
        return "source"
    if (any(m.system == s.system for m in s.missions.values())
            or any(o.system == s.system and o.kind == "assassinate" and not o.done for o in s.others.values())):
        return "target"
    return "summary"


def donation_warning(s: CmdrState) -> tuple[bool, str] | None:
    """(urgent, text) if donations are unpaid where you are docked, or where you are leaving."""
    held: dict[str, int] = {}
    for o in s.others.values():
        if o.kind.startswith("altruism") and not o.done and o.turnin_system == s.system:
            held[o.turnin_station] = held.get(o.turnin_station, 0) + 1
    if s.jumping:                         # leaving the system: any station here counts
        stations, urgent = sorted(held), True
    elif s.departed:
        stations, urgent = [s.departed], True
    else:
        stations, urgent = [s.station], False
    stations = [name for name in stations if name in held]
    if not stations:
        return None
    count = sum(held[name] for name in stations)
    what = f"{count} DONATION{'S' if count > 1 else ''}"
    where = ", ".join(stations)
    if urgent:
        return True, f"⚠ GO BACK: {what} UNPAID at {where}"
    return False, f"⚠ {what} to hand in here before you leave"


def target_warning(s: CmdrState) -> str:
    return f"⚠ TARGET HERE: {', '.join(sorted(s.sighted))}" if s.sighted else ""


def site_row(tracker: Tracker, system: str) -> tuple:
    """Whether there is a Compromised Nav Beacon or Haz RES to hunt in."""
    seen = tracker.sites(system)
    if seen is None:
        return row("   sites unknown", style="dim")
    best = [name for name in seen if name in ("Comp. Nav Beacon", "Haz RES")]
    if best:
        return row(f"   ◎ {' + '.join(best)}", style="good")
    others = f" (has {', '.join(seen)})" if seen else ""
    return row(f"   no Comp. Nav Beacon or Haz RES known{others}", style="dim")


def promotion_rows(s: CmdrState, only: str = "") -> list:
    """The promotion mission you are holding, called out wherever you are."""
    rows = []
    for m in [*s.missions.values(), *s.others.values()]:
        if not m.promotes or (only and m.system != only):
            continue
        if m.done:
            text = f"READY: turn in at {m.turnin_station or '?'}, {m.turnin_system}"
        elif hasattr(m, "kills"):
            text = f"{m.progress}/{m.kills} {m.target} kills"
        else:
            text = f"{m.title} · {m.station or m.system}"
        rows.append(row(clip(f"★ PROMOTION  {text}", 70), style="good"))
    return rows


def aligned(tracker: Tracker, missions, power: str) -> int:
    return sum(tracker.allegiance.get(m.giver) == power for m in missions)


def units(tracker: Tracker, missions, power: str) -> float:
    """What these should be worth to the rank, in 5-plus missions."""
    return sum(REP_WEIGHT[getattr(m, "stars", ASSUMED_STARS)] for m in missions if tracker.allegiance.get(m.giver) == power)


def rank_rows(tracker: Tracker, s: CmdrState, power: str, detail: bool) -> list:
    """How far to the next rank, counted in ASSUMED_STARS reputation rewards."""
    rank = s.ranks.get(power)
    if rank is None or rank + 1 >= len(RANKS[power]):
        return []
    goal = RANKS[power][rank + 1]
    each, measured = s.percent_per_mission(power)
    if not each:
        return [row(f"To {goal}: no rank data yet", style="dim")]
    need = 100 - s.estimated_progress(power)
    typical = REP_WEIGHT[ASSUMED_STARS]
    if need <= 0:
        return [row(f"{goal.upper()} promotion mission should be available", style="good")]
    rows = [row(f"To {goal}: ≈{math.ceil(need / (each * typical))} more {ASSUMED_STARS}★ missions", style="accent")]
    if detail:
        note = "" if measured else ", rough until you log in with more data"
        rows.append(row(f"   ≈{each * typical:.1f}% each{note}", style="dim"))
        holding = [*s.missions.values(), *s.others.values()]
        held = aligned(tracker, holding, power)
        if held:
            after = max(0, math.ceil((need / each - units(tracker, holding, power)) / typical))
            donations = any(getattr(m, "donation", 0) and tracker.allegiance.get(m.giver) == power for m in holding)
            rest = "non-donations" if donations else "all"
            text = (f"{after} left after the {held} you hold" if after
                    else f"the {held} you hold are enough")
            rows.append(row(f"   {text}, if {rest} pay {ASSUMED_STARS}★", style="dim" if after else "good"))
    return rows


def turn_in_rows(tracker: Tracker, s: CmdrState, power: str) -> list:
    """Finished missions, grouped by where to hand them over."""
    done = [m for m in [*s.missions.values(), *s.others.values()] if m.done]
    if not done:
        return []
    each = s.percent_per_mission(power)[0]

    def worth(missions) -> str:
        return f"≈+{each * units(tracker, missions, power):.0f}%" if each else ""

    total = f"  ·  {worth(done)} if {ASSUMED_STARS}★" if each else ""
    rows = [row(f"TURN IN  {len(done)}{total}", style="good")]
    places: dict[tuple[str, str], list] = {}
    for m in done:
        places.setdefault((m.turnin_system, m.turnin_station), []).append(m)
    here = (s.system, s.station)
    for place, group in sorted(places.items(), key=lambda kv: (kv[0] != here, -len(kv[1]))):
        system, station = place
        mark = "▶ " if place == here else "   "
        rows.append(row(clip(f"{mark}{station or '?'}, {system}", 34), f"×{len(group)}",
                        worth(group),
                        style="good" if place == here else "normal"))
    return rows


def open_targets(s: CmdrState) -> list:
    """Unfinished missions per (target faction, system), the current system first."""
    targets: dict[tuple[str, str], list] = {}
    for m in s.missions.values():
        if not m.done:
            targets.setdefault((m.target, m.system), []).append(m)
    return sorted(targets.items(), key=lambda kv: (kv[0][1] != s.system, kv[0][1], kv[0][0]))


def stacks_for(group: list, givers: set[str]) -> dict[str, tuple[int, int]]:
    """giver -> (kills stacked, kills still needed)"""
    stacks = {}
    for giver in givers | {m.giver for m in group}:
        mine = [m for m in group if m.giver == giver]
        stacks[giver] = (sum(m.kills for m in mine), sum(m.left for m in mine))
    return stacks


def by_need(stacks: dict) -> list:
    return sorted(stacks.items(), key=lambda kv: (-kv[1][1], kv[0]))


def is_hit(o, target: str) -> bool:
    return not o.done and o.kind == "assassinate" and o.target == target


def hub_row(tracker: Tracker, o, source: str) -> object:
    """Where to scan first: the terminal is often not in the target's system."""
    system = tracker.settlement_system(o.station, source)
    return row(clip(f"      first: HUB TERMINAL at {o.station}, {system or 'system unknown'}", 70), style="accent")


def named_hits(tracker: Tracker, hits: list, source: str) -> list:
    rows = []
    for o in hits:
        where = o.system if o.needs_hub else "hub scanned" if o.hub else o.station or o.system
        rows.append(row(clip(f"   + assassinate {o.victim or '?'} · {where}", 70), style="room"))
        if o.needs_hub:
            rows.append(hub_row(tracker, o, source))
    return rows


def scan_here_rows(tracker: Tracker, s: CmdrState, source: str) -> list:
    """Call out a terminal waiting to be scanned in the system you are in."""
    rows = []
    for o in s.others.values():
        if o.needs_hub and tracker.settlement_system(o.station, source) == s.system:
            rows.append(row(clip(f"◆ SCAN HUB TERMINAL: {o.station}", 70), style="warn"))
            body = tracker.settlement_body(o.station, s.system)
            if body:
                rows.append(row(f"      {body}", style="accent"))
            rows.append(row(clip(f"      for {o.victim or '?'}, then {o.system}", 70), style="dim"))
    return rows


def hubs_here(tracker: Tracker, s: CmdrState, source: str) -> list:
    return [o for o in s.others.values()
            if o.hub and not o.done and tracker.settlement_system(o.station, source) == s.system]


def hub_only(tracker: Tracker, s: CmdrState, source: str) -> bool:
    """Is a hub terminal the only business in this system?"""
    return (s.system != source and bool(hubs_here(tracker, s, source))
            and not any(m.system == s.system and not m.done for m in s.missions.values())
            and not any(o.system == s.system and o.kind == "assassinate" and not o.done and not o.needs_hub
                        for o in s.others.values()))


def next_stops(tracker: Tracker, s: CmdrState, source: str) -> list:
    """One line per other system with something to do there, nearest first."""
    stops: dict[str, list[str]] = {}
    for (_, system), group in open_targets(s):
        most = max(left for _, left in stacks_for(group, set()).values())
        star = "★ " if any(m.promotes for m in group) else ""
        stops.setdefault(system, []).append(f"{star}{most} kills")
    for o in s.others.values():
        if o.done:
            continue
        if o.needs_hub:
            system = tracker.settlement_system(o.station, source)
            if system:
                stops.setdefault(system, []).append(f"scan {o.station} (→ {o.system})")
        elif o.kind == "assassinate":
            stops.setdefault(o.system, []).append(f"kill {o.victim or '?'}")
    turn_ins: dict[str, int] = {}
    for m in [*s.missions.values(), *s.others.values()]:
        if m.done:
            turn_ins[m.turnin_system] = turn_ins.get(m.turnin_system, 0) + 1
    for system, count in turn_ins.items():
        stops.setdefault(system, []).append(f"turn in {count}")
    stops.pop(s.system, None)
    order = sorted(stops, key=lambda system: (tracker.distance(s.system, system), system))
    return [row(clip(f"   {system}: {' · '.join(stops[system])}", 70)) for system in order]


def hub_view_rows(tracker: Tracker, s: CmdrState, source: str) -> list:
    rows = []
    for o in hubs_here(tracker, s, source):
        if o.scanned:
            rows.append(row(clip(f"✓ scanned {o.station}", 70), style="good"))
            rows.append(row(clip(f"      {o.victim or '?'} is in {o.system}: see mission panel", 70), style="dim"))
    stops = next_stops(tracker, s, source)
    return rows + ([row("NEXT", style="dim")] + stops if stops else [])


def hit_rows(tracker: Tracker, s: CmdrState, source: str, target: str, system: str,
             names_wanted: bool = False) -> list:
    """Everything else to do in a massacre's system, so that the system is listed only once.

    Assassinations against the faction go under it. Other missions bound for the system go under
    its first faction.
    """
    massacred = [t for (t, where), _ in open_targets(s) if where == system]
    first = target == massacred[0]
    there = [o for o in s.others.values() if not o.done and o.system == system]
    hits = [o for o in there if is_hit(o, target)
            or (first and o.kind == "assassinate" and o.target not in massacred)]
    if len(hits) > 1 and not names_wanted:
        hubs = sum(o.needs_hub for o in hits)
        note = f" ({hubs} via hub terminal)" if hubs else ""
        rows = [row(f"   + {len(hits)}× assassination missions{note}", style="room")]
    else:
        rows = named_hits(tracker, hits, source)
    if first:
        rest = [o for o in there if o.kind != "assassinate"]
        kinds = Counter(KINDS.get(o.kind, o.kind) for o in rest)
        rows += [row(f"   + {count}× {kind}", style="room") for kind, count in sorted(kinds.items())]
        rows += [hub_row(tracker, o, source) for o in rest if o.needs_hub]
    return rows


def other_rows(tracker: Tracker, s: CmdrState, source: str, shown: set, only: str = "") -> list:
    """Unfinished missions in systems with no massacre section, by destination system."""
    covered = {system for (_, system), _ in open_targets(s)}
    systems: dict[str, list] = {}
    for o in s.others.values():
        listed = o.kind == "assassinate" and (o.target, o.system) in shown
        if not o.done and not listed and o.system not in covered and (not only or o.system == only):
            systems.setdefault(o.system, []).append(o)
    if not systems:
        return []
    rows = [row("OTHER MISSIONS", style="dim")]
    for system, group in sorted(systems.items(), key=lambda kv: (kv[0] != s.system, kv[0])):
        kinds: dict[tuple[str, str], int] = {}
        for o in group:
            faction = o.target if o.kind == "assassinate" else ""
            label = f"{o.kind} vs {faction}" if faction else KINDS.get(o.kind, o.kind)
            kinds[(label, faction)] = kinds.get((label, faction), 0) + 1
        for (label, faction), count in sorted(kinds.items()):
            where = "" if faction and names(faction, system) else f"{system}: "
            rows.append(row(clip(f"   {where}{count} × {label}", 80)))
        for o in {o.station: o for o in group if o.needs_hub}.values():
            rows.append(hub_row(tracker, o, source))
    return rows


RECENT = timedelta(hours=2)
FAMILIAR = timedelta(days=1)   # a target taken this recently is not news to any station


def revisit(s: CmdrState, source: str, group: list) -> list[str]:
    """Recently visited source stations you have not docked at since taking this target."""
    taken = [m.accepted for m in group if m.accepted]
    if not taken or not s.clock:
        return []
    first, used = min(taken), {m.origin_station for m in group}
    history = s.taken.get((group[0].target, group[0].system), [])
    if any(origin == source and timedelta(0) < first - when <= FAMILIAR for when, origin in history):
        return []  # a familiar target: this is just its first worthwhile offer of the round
    found = [(seen, station) for (system, station), seen in s.visits.items()
             if system == source and station != s.station and station not in used
             and seen < first and s.clock - seen <= RECENT]
    return [station for _, station in sorted(found, reverse=True)]


def short(faction: str, source: str) -> str:
    """"Sol Workers' Party" -> "Workers'" when listing factions in Sol."""
    return faction.removeprefix(f"{source} ").removesuffix(" Party")


def station_rows(s: CmdrState, source: str) -> list:
    """Source-system mission stations: docked at in the last couple of hours, and the rest."""
    if not s.clock:
        return []
    visits = sorted(((seen, name) for (system, name), seen in s.visits.items() if system == source), reverse=True)
    checked = [name for seen, name in visits if s.clock - seen <= RECENT]
    unchecked = sorted(name for seen, name in visits if s.clock - seen > RECENT)
    rows = []
    for label, names_, style in (("✓ checked", checked, "good"), ("not yet", unchecked, "normal")):
        if names_:
            # non-breaking spaces keep a station name on one line
            listed = ", ".join(n.replace(" ", "\u00a0") for n in names_)
            for line in textwrap.wrap(f"{label}: {listed}", 62, subsequent_indent="   ", break_on_hyphens=False):
                rows.append(row(line.replace("\u00a0", " "), style=style))
    return rows


def source_rows(tracker: Tracker, s: CmdrState, source: str, power: str) -> list:
    rows = turn_in_rows(tracker, s, power) + station_rows(s, source)
    targets = open_targets(s)
    local = set(tracker.system_factions.get(source, []))

    for key, group in targets:
        target, system = key
        # every faction in the source system, plus anyone who has given this target before
        givers = local | s.givers.get(key, set()) | {m.giver for m in s.missions.values()
                                                     if (m.target, m.system) == key}
        # only factions that count for this rank, unless you already hold their missions
        holding = {m.giver for m in group}
        givers = {g for g in givers if tracker.allegiance.get(g) == power or g in holding}
        stacks = stacks_for(group, givers - {target})
        most = max(left for _, left in stacks.values())
        total = sum(left for _, left in stacks.values())

        rows.append(row(clip(heading(target, system), 70), style="target"))
        rows.append(row(f"   KILL {most} MORE   {len(group)} mission{'s' if len(group) > 1 else ''}"
                        f"   ×{total / most:.1f}", style="accent"))
        rows.append(site_row(tracker, system))
        rows += hit_rows(tracker, s, source, target, system)
        back = revisit(s, source, group)
        if back and any(left < most for _, left in stacks.values()):
            rows.append(row(clip(f"   ↩ recheck {', '.join(back)}", 70), style="warn"))
        rows.append(row("   from", "stack", "left", "room", style="dim"))
        idle = []
        for giver, (stack, left) in by_need(stacks):
            if not stack:
                idle.append(short(giver, source))
                continue
            room = most - left
            tag = TAGS.get(tracker.allegiance.get(giver, ""), "?")
            rows.append(row(clip(f"   [{tag}] {giver}", 32), str(stack), str(left),
                            f"+{room}" if room else "max",
                            style="room" if room else "normal"))
        if idle:
            rows.append(row(clip(f"   +{most} free: {', '.join(idle)}", 75), style="room"))

    if not s.missions and not s.others:
        rows.append(row("Nothing accepted yet", style="dim"))
    return rows + other_rows(tracker, s, source, {key for key, _ in targets})


def elsewhere_rows(tracker: Tracker, s: CmdrState, source: str, targets: list) -> list:
    """Massacres, assassinations and hubs to scan in other systems, nearest first."""
    hits: Counter = Counter()   # system -> assassinations you can go straight to
    scans = {}                  # settlement -> mission
    for o in s.others.values():
        if o.done or o.system == s.system:
            continue
        if o.needs_hub:
            scans[o.station] = o
        elif o.kind == "assassinate":
            hits[o.system] += 1

    def missions_text(count: int) -> str:
        return f"{count}× assassination"

    found = []   # (system to fly to, text)
    for (target, system), group in targets:
        if system != s.system:
            most = max(left for _, left in stacks_for(group, set()).values())
            also = hits.pop(system, 0)
            note = f" · {missions_text(also)}" if also else ""
            found.append((system, f"{heading(target, system)}: {most} kills{note}"))
    found += [(system, f"{system}: {missions_text(count)}") for system, count in hits.items()]
    for station, o in scans.items():
        system = tracker.settlement_system(station, source)
        if system != s.system:   # one here has its own callout
            found.append((system, f"{system or 'system unknown'}: scan {station} (→ {o.system})"))
    found.sort(key=lambda f: (tracker.distance(s.system, f[0]), f[0] == "", f[0]))
    rows = [row(clip(f"   {text}", 70), style="dim") for _, text in found]
    return [row("ELSEWHERE", style="dim")] + rows if rows else []


def target_rows(tracker: Tracker, s: CmdrState, source: str) -> list:
    targets = open_targets(s)
    here = [(key, group) for key, group in targets if key[1] == s.system]
    rows = [row(f"HERE: {s.system.upper()}", style="title"), site_row(tracker, s.system)]
    if not here and not any(m.system == s.system for m in s.missions.values()):
        rows.append(row("   no massacre kills wanted here", style="dim"))

    for key, group in here:
        stacks = stacks_for(group, set())
        most = max(left for _, left in stacks.values())
        rows.append(row(f"KILL {most} MORE", style="accent"))
        rows.append(row(clip(f"   {key[0]}", 70), style="target"))
        rows.append(row("   for", "done", "left", style="dim"))
        for giver, (_, left) in by_need(stacks):
            mine = [m for m in group if m.giver == giver]
            done = sum(m.progress for m in mine)
            rows.append(row(clip(f"   {giver}", 32), f"{done}/{sum(m.kills for m in mine)}", str(left)))
        rows += hit_rows(tracker, s, source, *key, names_wanted=True)
        if s.last_kill and s.last_kill[:2] == key:
            count = s.last_kill[2]
            rows.append(row(f"   last kill counted for {count} mission{'s' if count > 1 else ''}", style="dim"))

    mine = [m for m in s.missions.values() if m.system == s.system]
    hunting = any(o.system == s.system and o.kind == "assassinate" and not o.done for o in s.others.values())
    if mine and not here and not hunting:
        back = f", head back to {source}" if not targets and source else ""
        rows.append(row(f"ALL KILLS DONE IN {s.system.upper()}{back}", style="good"))

    if mine:
        ready = sum(m.done for m in mine)
        rows.append(row(f"Missions complete here: {ready}/{len(mine)}", style="good" if ready else "dim"))

    # assassinations here that no massacre block above has already named
    listed = {key for key, _ in here}
    loose = [o for o in s.others.values() if o.kind == "assassinate" and not o.done
             and o.system == s.system and (o.target, o.system) not in listed]
    rows += named_hits(tracker, loose, source)
    listed |= {(o.target, o.system) for o in loose}

    rows += elsewhere_rows(tracker, s, source, targets)
    return rows + other_rows(tracker, s, source, listed, only=s.system)


def summary_rows(tracker: Tracker, s: CmdrState, power: str, source: str) -> list:
    rows = turn_in_rows(tracker, s, power)
    for (target, system), group in open_targets(s):
        most = max(left for _, left in stacks_for(group, set()).values())
        rows.append(row(clip(heading(target, system), 70), style="target"))
        rows.append(row(f"   KILL {most} MORE", style="accent"))
        rows.append(site_row(tracker, system))
        rows += hit_rows(tracker, s, source, target, system)
    return rows + other_rows(tracker, s, source, {key for key, _ in open_targets(s)})


def build_rows(tracker: Tracker, mode: str = "Auto", power: str = "Auto",
               source: str = "") -> list[tuple[str, list[str]]]:
    s = tracker.state
    source = source or s.source_system()
    view = view_for(s, mode, source)
    if mode == "Auto" and hub_only(tracker, s, source):
        view = "hub"
    if not s.missions and not s.others and not s.unknown and not (view == "source" and source):
        return []

    power = pick_power(tracker, s, power)
    rank = s.ranks.get(power)
    title = "MASSACRE GRIND"
    if rank is not None and rank < len(RANKS[power]):
        approx = "≈" if s.pending.get(power) else ""
        title = f"{RANKS[power][rank].upper()} {approx}{s.estimated_progress(power):.0f}%"
    rows = [row(title, f"{len(s.open_ids)}/20 missions", style="title")]

    if promotion_rows(s):
        rows += promotion_rows(s, only=s.system if view in ("target", "hub") else "")
    else:
        rows += rank_rows(tracker, s, power, view == "source")

    warning = donation_warning(s)
    if warning:
        rows.insert(1, row(warning[1], style="warn"))
    if s.sighted:
        rows.insert(1, row(target_warning(s), style="warn"))

    rows += scan_here_rows(tracker, s, source)
    if view == "source":
        rows += source_rows(tracker, s, source, power)
    elif view == "hub":
        rows += hub_view_rows(tracker, s, source)
    elif view == "target":
        rows += target_rows(tracker, s, source)
    else:
        rows += summary_rows(tracker, s, power, source)

    if s.unknown:
        rows.append(row(f"{len(s.unknown)} older massacre(s) not in recent journals", style="warn"))
    return rows
