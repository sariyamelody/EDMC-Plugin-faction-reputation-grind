"""Massacre mission state, built purely from journal events (no EDMC imports)."""
from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from glob import glob

LOCATION_EVENTS = {"Location", "FSDJump", "CarrierJump"}
RELEVANT_EVENTS = LOCATION_EVENTS | {
    "Commander", "LoadGame", "SupercruiseEntry", "SupercruiseExit", "Docked", "Undocked",
    "MissionAccepted", "MissionRedirected", "MissionCompleted", "MissionAbandoned",
    "MissionFailed", "Missions", "Bounty", "SendText", "StartJump",
    "ReceiveText", "ShipTargeted", "Interdicted", "Died", "FSSSignalDiscovered", "FactionKillBond", "ApproachSettlement", "DatalinkScan", "Rank", "Progress", "Promotion",
}
POWERS = ("Federation", "Empire")
# signal names for the places pirates gather, best first
SITES = {"80": "Comp. Nav Beacon", "79": "Haz RES", "78": "High RES", "14": "RES", "77": "Low RES"}
SIGHTING_LASTS = timedelta(minutes=5)  # the journal does not say when a target leaves
# Rank gain by reputation reward, relative to a 5-plus one. Fitted to real journals (ranks 8 and 9).
REP_WEIGHT = {1: 0.10, 2: 0.35, 3: 0.70, 4: 0.85, 5: 1.0}
ASSUMED_STARS = 3         # rep pluses expected from a mission not yet handed in
DOUBLE_DONATION = 450_000   # credit donations pay ++ from this amount, + below it
NEXT_RANK_FACTOR = 0.85  # each rank is longer than the last, until it has its own reading
MIN_SAMPLE_GAIN = 10     # percent observed before a rank's own figure is trusted


def parse_time(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_massacre(name: str) -> bool:
    return (name.startswith("Mission_Massacre")
            and "Skimmer" not in name and "Thargoid" not in name)


def pilot_name(entry: dict, key: str) -> str:
    """The plain pilot name in an event field such as "$npc_name_decorate:#name=Jaxz Raxon;"."""
    raw = entry.get(key) or ""
    if "#name=" in raw:
        return raw.split("#name=", 1)[1].rstrip(";").casefold()
    return (entry.get(f"{key}_Localised") or raw).casefold()


def promotion_power(name: str) -> str:
    """Which navy a mission promotes you in: "Mission_Courier_RankFed" -> "Federation"."""
    return "Federation" if "_RankFed" in name else "Empire" if "_RankEmp" in name else ""


@dataclass
class Mission:
    id: int
    giver: str
    target: str
    system: str            # where the targets are
    kills: int
    reward: int
    wing: bool
    conflict: bool         # counts combat bonds instead of bounties
    expiry: datetime | None
    turnin_system: str     # where it was accepted, until the game redirects it
    turnin_station: str
    origin: str = ""       # system it was accepted in
    origin_station: str = ""
    accepted: datetime | None = None
    progress: int = 0      # estimated from kill events
    done: bool = False     # the game said the kills are complete
    promotes: str = ""     # power, if this is a promotion mission
    title: str = ""

    @property
    def left(self) -> int:
        return 0 if self.done else self.kills - self.progress


@dataclass
class Other:
    """Any non-massacre mission: enough to remind you it is there."""
    id: int
    kind: str              # "assassinate", "courier", ...
    giver: str
    target: str            # target faction, if any
    victim: str            # named target, if any
    system: str
    station: str
    expiry: datetime | None
    turnin_system: str
    turnin_station: str
    done: bool = False
    promotes: str = ""
    title: str = ""
    hub: bool = False      # found through a settlement's Hub Access Terminal, on the ground
    scanned: bool = False  # that terminal has been scanned
    donation: int = 0      # credits asked for, if it is a credit donation

    @property
    def stars(self) -> int:
        """Reputation pluses to expect. Only donations are known before hand-in; assume ASSUMED_STARS otherwise."""
        if not self.donation:
            return ASSUMED_STARS
        return 2 if self.donation >= DOUBLE_DONATION else 1

    @property
    def needs_hub(self) -> bool:
        return self.hub and not self.scanned and not self.done


@dataclass
class CmdrState:
    others: dict[int, Other] = field(default_factory=dict)
    visits: dict[tuple, datetime] = field(default_factory=dict)   # (system, station) -> last docked
    taken: dict[tuple, list] = field(default_factory=dict)   # (target, system) -> [(accepted, origin)]
    sighted: dict[str, datetime] = field(default_factory=dict)   # assassination target -> last seen
    departed: str = ""     # station just undocked from, until you dock again or jump out
    jumping: bool = False  # a hyperspace jump is counting down
    clock: datetime | None = None                                # time of the latest event
    missions: dict[int, Mission] = field(default_factory=dict)   # in accept order
    open_ids: set[int] = field(default_factory=set)              # every mission type, for the 20 cap
    unknown: set[int] = field(default_factory=set)               # massacres accepted before our history
    givers: dict[tuple[str, str], set[str]] = field(default_factory=dict)  # (target, system) -> givers seen
    system: str = ""
    station: str = ""      # empty unless docked
    settlement: str = ""   # last one approached in this system
    ranks: dict[str, int] = field(default_factory=dict)
    progress: dict[str, int] = field(default_factory=dict)
    origins: Counter = field(default_factory=Counter)            # system -> massacres accepted there
    last_kill: tuple[str, str, int] | None = None                # target, system, missions advanced

    snapshot: dict[str, tuple] = field(default_factory=dict)     # power -> (rank, % the game reported)
    pending: dict[str, list] = field(default_factory=dict)       # power -> rep pluses earned since then
    samples: list[tuple] = field(default_factory=list)           # (power, rank, % gained, weighted missions)
    overflow: dict[str, float] = field(default_factory=dict)     # power -> estimated % earned past a full bar

    def unclipped_progress(self, power: str) -> float:
        per_mission = self.percent_per_mission(power)[0]
        return self.progress.get(power, 0) + per_mission * self.pending_units(power)

    def pending_units(self, power: str) -> float:
        return sum(REP_WEIGHT.get(n, 0) for n in self.pending.get(power, []))

    def percent_per_mission(self, power: str) -> tuple[float, bool]:
        """(rank % from one 5-plus mission, measured at this rank?). (0, False) if unknown."""
        rank = self.ranks.get(power, 0)
        for r in range(rank, max(rank - 4, -1), -1):
            found = [(g, u) for p, sr, g, u in self.samples if p == power and sr == r]
            gain = sum(g for g, _ in found)
            if gain >= MIN_SAMPLE_GAIN:
                return gain / sum(u for _, u in found) * NEXT_RANK_FACTOR ** (rank - r), r == rank
        return 0.0, False

    def estimated_progress(self, power: str) -> float:
        return min(100.0, self.unclipped_progress(power))

    def source_system(self) -> str:
        """Where most held missions came from, or most of the history if none are held."""
        held = Counter(m.origin for m in self.missions.values() if m.origin)
        best = (held or self.origins).most_common(1)
        return best[0][0] if best else ""


class Tracker:
    def __init__(self) -> None:
        self.cmdrs: dict[str, CmdrState] = {}
        self.allegiance: dict[str, str] = {}   # faction -> allegiance
        self.system_factions: dict[str, list[str]] = {}   # system -> factions that can give missions
        self.cmdr = ""
        self.read_to = ("", 0)    # newest journal replayed, and how far into it
        self.addresses: dict[str, int] = {}     # system name -> address
        self.signals: dict[int, set[str]] = {}  # address -> SITES codes seen there
        self.external: dict[str, list[str]] = {}  # system -> SITES codes, from a public list
        self.positions: dict[str, list] = {}    # system -> galaxy coordinates
        self.settlements: dict[str, set[str]] = {}   # settlement name -> systems it was approached in
        self.external_places: dict[str, list] = {}   # settlement name -> [system, x, y, z] rows

    @property
    def state(self) -> CmdrState:
        return self.cmdrs.setdefault(self.cmdr, CmdrState())

    def handle(self, entry: dict, cmdr: str | None = None) -> bool:
        """Apply one journal event. Returns True if anything displayable may have changed."""
        event = entry.get("event")
        if cmdr:
            self.cmdr = cmdr
        if event not in RELEVANT_EVENTS:
            return False
        if event in ("Commander", "LoadGame"):
            self.cmdr = entry.get("Name") or entry.get("Commander") or self.cmdr
            return True
        s = self.state
        s.clock = parse_time(entry.get("timestamp")) or s.clock
        return getattr(self, "_on_" + event.lower())(entry, s) is not False

    # -- location ----------------------------------------------------------

    def _arrive(self, entry: dict, s: CmdrState) -> None:
        s.system = entry.get("StarSystem", s.system)
        if entry.get("SystemAddress"):
            self.addresses[s.system] = entry["SystemAddress"]
        if entry.get("StarPos"):
            self.positions[s.system] = entry["StarPos"]
        factions = entry.get("Factions") or []
        if factions:
            self.system_factions[s.system] = [
                f["Name"] for f in factions
                if f.get("Name") and "Anarchy" not in f.get("Government", "")]
        for faction in factions:
            if faction.get("Name") and faction.get("Allegiance"):
                self.allegiance[faction["Name"]] = faction["Allegiance"]

    def _on_location(self, entry, s):
        self._arrive(entry, s)
        s.station = entry.get("StationName", "") if entry.get("Docked") else ""
        s.departed, s.jumping = "", False
        self._visit(entry, s)

    def _on_fsdjump(self, entry, s):
        self._arrive(entry, s)
        s.station = s.settlement = ""
        s.departed, s.jumping = "", False
        s.sighted.clear()

    def _on_startjump(self, entry, s):
        s.jumping = entry.get("JumpType") == "Hyperspace"

    def _on_carrierjump(self, entry, s):
        self._on_location(entry, s)

    def _on_supercruiseentry(self, entry, s):
        s.station = ""
        s.sighted.clear()

    def _on_supercruiseexit(self, entry, s):
        s.jumping = False
        s.system = entry.get("StarSystem", s.system)

    def _on_docked(self, entry, s):
        s.system = entry.get("StarSystem", s.system)
        s.station = entry.get("StationName", "")
        s.departed, s.jumping = "", False
        s.sighted.clear()
        self._visit(entry, s)

    def _visit(self, entry, s):
        """Remember stations with a mission board (carriers have none worth a return)."""
        if (s.station and s.clock and entry.get("StationType") != "FleetCarrier"
                and "missions" in entry.get("StationServices", [])):
            s.visits[(s.system, s.station)] = s.clock

    def _on_undocked(self, entry, s):
        s.departed = entry.get("StationName") or s.station
        s.station = ""

    def _on_fsssignaldiscovered(self, entry, s):
        # logged by address, sometimes before the FSDJump that names the system
        name = entry.get("SignalName", "")
        if not name.startswith("$MULTIPLAYER_SCENARIO"):
            return False
        code = name.removeprefix("$MULTIPLAYER_SCENARIO").split("_")[0]
        seen = self.signals.setdefault(entry.get("SystemAddress"), set())
        if code not in SITES or code in seen:
            return False
        seen.add(code)

    def sites(self, system: str) -> list[str] | None:
        """Hunting sites known in a system, or None if neither source knows the system."""
        if system not in self.addresses and system not in self.external:
            return None
        seen = self.signals.get(self.addresses.get(system), set()) | set(self.external.get(system, []))
        return [label for code, label in SITES.items() if code in seen]

    # -- settlements -------------------------------------------------------

    def _on_approachsettlement(self, entry, s):
        s.settlement = entry.get("Name", "")
        address = entry.get("SystemAddress")
        system = next((n for n, a in self.addresses.items() if a == address), s.system)
        if s.settlement and system:
            self.settlements.setdefault(s.settlement, set()).add(system)

    def _on_datalinkscan(self, entry, s):
        """A Hub Access Terminal scan. The journal names no mission, so match on the settlement."""
        # the terminal reports whichever network it gave up: "Op-Net", "Security grid", ...
        if not entry.get("Message", "").startswith("$DataLink_ScannedInfo_"):
            return False
        found = [o for o in s.others.values() if o.needs_hub and o.station == s.settlement]
        for o in found:
            o.scanned = True
        return bool(found)

    def settlement_system(self, name: str, near: str) -> str:
        """The system a settlement is in, "" if unknown. Names repeat, so take the closest to `near`."""
        origin = self.positions.get(near) or (0.0, 0.0, 0.0)    # Sol

        def distance(system: str, position: list | None) -> float:
            position = position or self.positions.get(system)
            if not position or None in position:
                return float("inf")
            return sum((a - b) ** 2 for a, b in zip(position, origin))

        found = {row[0]: distance(row[0], row[1:4]) for row in self.external_places.get(name, [])}
        for system in self.settlements.get(name, ()):
            # a visit with no coordinates must not hide the ones the lookup gave
            found[system] = min(found.get(system, float("inf")), distance(system, None))
        return min(found, key=found.get) if found else ""

    def settlement_body(self, name: str, system: str) -> str:
        """"body 1 a · 263 ls", or "" if the lookup has not said."""
        for row in self.external_places.get(name, []):
            if row[0] == system and len(row) >= 6 and row[4]:
                arrival = f" · {row[5]:,.0f} ls" if row[5] is not None else ""
                return f"body {row[4].removeprefix(system).strip() or row[4]}{arrival}"
        return ""

    def distance(self, a: str, b: str) -> float:
        """Squared light years between two systems, infinite if either is unplaced."""
        def position(system: str):
            known = self.positions.get(system)
            if known:
                return known
            return next((r[1:4] for rows in self.external_places.values() for r in rows
                         if r[0] == system and None not in r[1:4]), None)
        here, there = position(a), position(b)
        return sum((x - y) ** 2 for x, y in zip(here, there)) if here and there else float("inf")

    # -- missions ----------------------------------------------------------

    def _on_missionaccepted(self, entry, s):
        mission_id = entry["MissionID"]
        s.open_ids.add(mission_id)
        name = entry.get("Name", "")
        promotes, title = promotion_power(name), entry.get("LocalisedName", "")
        if promotes:  # only offered once the bar is full
            self._reading(s, promotes, 100)
        if not is_massacre(name) or not entry.get("TargetFaction") or not entry.get("KillCount"):
            parts = name.split("_")
            s.others[mission_id] = Other(
                id=mission_id,
                kind=(parts[1] if len(parts) > 1 else "mission").lower(),
                giver=entry.get("Faction", "?"),
                target=entry.get("TargetFaction", ""),
                victim=(entry.get("Target_Localised", "") if entry.get("Target", "").startswith("$")
                        else entry.get("Target", "")),
                system=entry.get("DestinationSystem") or s.system,
                station=entry.get("DestinationStation") or entry.get("DestinationSettlement", ""),
                expiry=parse_time(entry.get("Expiry")),
                turnin_system=s.system,
                turnin_station=s.station,
                promotes=promotes,
                title=title,
                hub=entry.get("Target_Localised") == "Hub Access Terminal",
                donation=int(float(entry.get("Donation") or 0)),
            )
            return
        mission = Mission(
            id=mission_id,
            giver=entry.get("Faction", "?"),
            target=entry["TargetFaction"],
            system=entry.get("DestinationSystem", "?"),
            kills=int(entry["KillCount"]),
            reward=int(entry.get("Reward", 0)),
            wing=bool(entry.get("Wing")),
            conflict="Conflict" in name,
            expiry=parse_time(entry.get("Expiry")),
            turnin_system=s.system,
            turnin_station=s.station,
            origin=s.system,
            origin_station=s.station,
            accepted=s.clock,
            promotes=promotes,
            title=title,
        )
        if s.system:
            s.origins[s.system] += 1
        s.missions[mission_id] = mission
        s.givers.setdefault((mission.target, mission.system), set()).add(mission.giver)
        if mission.accepted:
            s.taken.setdefault((mission.target, mission.system), []).append((mission.accepted, mission.origin))

    def _on_missionredirected(self, entry, s):
        mission = s.missions.get(entry["MissionID"]) or s.others.get(entry["MissionID"])
        if mission:
            mission.done = True
            s.sighted.pop(getattr(mission, "victim", ""), None)
            if isinstance(mission, Mission):
                mission.progress = mission.kills
            mission.turnin_system = entry.get("NewDestinationSystem", mission.turnin_system)
            mission.turnin_station = entry.get("NewDestinationStation", mission.turnin_station)

    def _remove(self, mission_id: int, s: CmdrState) -> None:
        s.missions.pop(mission_id, None)
        s.others.pop(mission_id, None)
        s.open_ids.discard(mission_id)
        s.unknown.discard(mission_id)

    def _on_missioncompleted(self, entry, s):
        giver = entry.get("Faction")
        power = self.allegiance.get(giver)
        if power in POWERS:  # any mission type counts towards rank
            for effect in entry.get("FactionEffects") or []:
                if effect.get("Faction") == giver and effect.get("Reputation"):
                    s.pending.setdefault(power, []).append(len(effect["Reputation"]))
        self._remove(entry["MissionID"], s)

    def _on_missionabandoned(self, entry, s):
        self._remove(entry["MissionID"], s)

    _on_missionfailed = _on_missionabandoned

    def _on_missions(self, entry, s):
        """Sent at login: the authoritative list of what is still held."""
        held = entry.get("Active", []) + entry.get("Complete", [])
        ids = {m["MissionID"] for m in held}
        for mission_id in list(s.missions) + list(s.others):
            if mission_id not in ids:
                self._remove(mission_id, s)
        s.open_ids = ids
        s.unknown = {m["MissionID"] for m in held
                     if is_massacre(m.get("Name", "")) and m["MissionID"] not in s.missions}

    # -- assassination targets ---------------------------------------------

    def _sight(self, entry: dict, s: CmdrState, name: str) -> bool:
        """Note a target's presence. True only when that changes what is shown."""
        for o in s.others.values():
            if o.kind == "assassinate" and not o.done and name and o.victim.casefold() == name:
                new = o.victim not in s.sighted
                s.sighted[o.victim] = s.clock or datetime.now(timezone.utc)
                return new
        return False

    def _on_receivetext(self, entry, s):
        return entry.get("Channel") == "npc" and self._sight(entry, s, pilot_name(entry, "From"))

    def _on_shiptargeted(self, entry, s):
        return self._sight(entry, s, pilot_name(entry, "PilotName"))

    def _on_interdicted(self, entry, s):
        return self._sight(entry, s, pilot_name(entry, "Interdictor"))

    def _on_died(self, entry, s):
        s.sighted.clear()

    # -- kills -------------------------------------------------------------

    def _count_kill(self, entry: dict, s: CmdrState, conflict: bool) -> None:
        """One kill advances the oldest unfinished matching mission of *each* giver."""
        victim = entry.get("VictimFaction")
        now = parse_time(entry.get("timestamp"))
        credited = set()
        for m in s.missions.values():
            if (m.done or m.conflict != conflict or m.target != victim or m.system != s.system
                    or m.giver in credited or m.progress >= m.kills
                    or (m.expiry and now and m.expiry < now)):
                continue
            credited.add(m.giver)
            m.progress += 1
        if credited:
            s.last_kill = (victim, s.system, len(credited))

    def _on_bounty(self, entry, s):
        dead = pilot_name(entry, "PilotName")
        for name in [n for n in s.sighted if n.casefold() == dead]:
            del s.sighted[name]
        self._count_kill(entry, s, conflict=False)

    def _on_factionkillbond(self, entry, s):
        self._count_kill(entry, s, conflict=True)

    # -- rank --------------------------------------------------------------

    def _on_rank(self, entry, s):
        s.ranks = {p: entry[p] for p in POWERS if p in entry}

    def _on_progress(self, entry, s):
        for power in POWERS:
            if power in entry:
                self._reading(s, power, entry[power])

    def _on_sendtext(self, entry, s):
        """"!rank 71" (or "!rank empire 40") typed in game chat: a reading without relogging."""
        words = entry.get("Message", "").lower().split()
        if len(words) < 2 or words[0] != "!rank":
            return
        value = words[-1].rstrip("%")
        if value.isdigit() and int(value) <= 100:
            self._reading(s, "Empire" if words[1].startswith(("emp", "imp")) else "Federation", int(value))

    def _reading(self, s: CmdrState, power: str, now: int) -> None:
        """A true rank percentage: reset the estimate to it, and learn from the gap."""
        rank = s.ranks.get(power)
        before, units = s.snapshot.get(power), s.pending_units(power)
        # a sample needs the same rank both ends, and no clipping at 100%
        if before and before[0] == rank and units and before[1] <= now < 100:
            s.samples.append((power, rank, now - before[1], units))
        # a full bar hides what was earned past it, which the next rank starts with
        over = s.overflow.get(power, 0) + max(0.0, s.unclipped_progress(power) - 100)
        s.overflow[power] = over if now >= 100 else 0
        s.progress[power] = now
        s.snapshot[power] = (rank, now)
        s.pending[power] = []

    def _on_promotion(self, entry, s):
        for power in POWERS:
            if power in entry:
                over = s.overflow.pop(power, 0) + max(0.0, s.unclipped_progress(power) - 100)
                s.ranks[power] = entry[power]
                s.progress[power] = min(99, round(over * NEXT_RANK_FACTOR))
                s.snapshot.pop(power, None)   # the carry-over is a guess: learn nothing from this stretch
                s.pending[power] = []

    # -- housekeeping ------------------------------------------------------

    def prune(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        for s in self.cmdrs.values():
            s.sighted = {n: t for n, t in s.sighted.items() if now - t < SIGHTING_LASTS}
            for m in [m for m in [*s.missions.values(), *s.others.values()] if m.expiry and m.expiry < now]:
                self._remove(m.id, s)

    def load_history(self, journal_dir: str, days: int = 60) -> int:
        """Replay recent journals, oldest first. Returns the number of files read."""
        cutoff = (datetime.now() - timedelta(days=days)).timestamp()
        paths = [p for p in glob(os.path.join(journal_dir, "Journal*.log"))
                 if os.path.getmtime(p) >= cutoff]
        paths.sort(key=os.path.getmtime)
        for path in paths:
            self.read_to = (path, self._replay(path, 0))
        return len(paths)

    def catch_up(self, before: str) -> None:
        """Apply what the game wrote after the replay but before the live feed began.

        EDMC does not pass those lines to plugins. `before` is the timestamp of its StartUp event:
        from then on the live feed has them.
        """
        last, offset = self.read_to
        if not last or not before:
            return
        newer = [p for p in glob(os.path.join(os.path.dirname(last), "Journal*.log"))
                 if p != last and os.path.getmtime(p) > os.path.getmtime(last)]
        for path in [last, *sorted(newer, key=os.path.getmtime)]:
            self.read_to = (path, self._replay(path, offset if path == last else 0, before))

    def _replay(self, path: str, offset: int, before: str = "") -> int:
        """Apply the complete lines from `offset` on. Returns where it stopped."""
        needles = tuple(f'"event":"{name}"'.encode() for name in RELEVANT_EVENTS)
        with open(path, "rb") as handle:
            handle.seek(offset)
            for raw in handle:
                if not raw.endswith(b"\n"):
                    break  # still being written
                if any(needle in raw for needle in needles):
                    try:
                        entry = json.loads(raw.decode("utf-8", errors="replace"))
                        if before and entry.get("timestamp", "") >= before:
                            break
                        self.handle(entry)
                    except (ValueError, KeyError, TypeError):
                        pass  # one bad line must not lose the rest
                offset += len(raw)
        return offset
