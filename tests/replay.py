"""Unit checks, then accuracy and current state from the real journals."""
import json
import os
import sys
import time
from datetime import datetime, timezone
from glob import glob

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "MassacreGrind"))
from grind.tracker import Tracker  # noqa: E402
from grind.view import build_rows  # noqa: E402

JOURNALS = os.path.expanduser(r"~\Saved Games\Frontier Developments\Elite Dangerous")


def accept(t, mid, giver, kills, name="Mission_Massacre"):
    t.allegiance.setdefault(giver, "Federation")
    t.handle({"event": "MissionAccepted", "MissionID": mid, "Faction": giver, "Name": name,
              "TargetFaction": "Pirates", "DestinationSystem": "Sys", "KillCount": kills,
              "Reward": 1_000_000, "Expiry": "2099-01-01T00:00:00Z"})


def unit():
    t = Tracker()
    t.handle({"event": "Docked", "StarSystem": "Home", "StationName": "Port"}, "cmdr")
    accept(t, 1, "A", 3)
    accept(t, 2, "A", 4)
    accept(t, 3, "B", 2)
    kill = {"event": "Bounty", "VictimFaction": "Pirates", "timestamp": "2026-01-01T00:00:00Z"}
    t.handle(kill)  # docked in the wrong system: must not count
    assert [m.progress for m in t.state.missions.values()] == [0, 0, 0]
    t.handle({"event": "FSDJump", "StarSystem": "Sys"})
    t.handle(kill)
    assert [m.progress for m in t.state.missions.values()] == [1, 0, 1]
    t.handle({"event": "MissionRedirected", "MissionID": 3, "NewDestinationSystem": "Home",
              "NewDestinationStation": "Port"})
    cells = [c for _, c in build_rows(t, "Always full", source="Home")]
    assert any(c[0].startswith("TURN IN  1") for c in cells), cells
    assert any(c[0].endswith("A") and c[1:] == ["7", "6", "max"] for c in cells), cells
    assert any(c[0] == "   +6 free: B" for c in cells), cells
    assert t.state.source_system() == "Home"
    feed = [c for _, c in build_rows(t)]  # in the target system: kills only
    assert any(c[0] == "KILL 6 MORE" for c in feed), feed
    assert any(c[1:3] == ["1/7", "6"] for c in feed) and not any("TURN IN" in c[0] for c in feed), feed
    t.handle({"event": "FSDJump", "StarSystem": "Home", "Factions": [
        {"Name": "C", "Government": "Democracy"}, {"Name": "Crooks", "Government": "$government_Anarchy;"}]})
    t.allegiance["C"] = "Federation"
    board = [c for _, c in build_rows(t)]  # back at the source, undocked
    assert any(c[0].startswith("TURN IN") for c in board), board
    assert any(c[0].startswith("   +6 free:") and "C" in c[0].split(": ")[1] for c in board), board
    assert not any("Crooks" in c[0] for c in board), board
    t.handle({"event": "MissionCompleted", "MissionID": 3})
    t.handle({"event": "Missions", "Active": [{"MissionID": 2, "Name": "Mission_Massacre_name"},
                                              {"MissionID": 9, "Name": "Mission_Massacre_name"}]})
    assert list(t.state.missions) == [2] and t.state.unknown == {9}
    t.prune(datetime(2100, 1, 1, tzinfo=timezone.utc))
    assert not t.state.missions
    print("unit checks passed")


def rank():
    t = Tracker()
    t.allegiance["Fed"] = "Federation"

    def done(n):
        t.handle({"event": "MissionCompleted", "MissionID": 0, "Faction": "Fed",
                  "FactionEffects": [{"Faction": "Fed", "Reputation": "+" * n}]})

    t.handle({"event": "Rank", "Federation": 9}, "cmdr")
    t.handle({"event": "Progress", "Federation": 10})
    for _ in range(10):
        done(5)
    t.handle({"event": "Progress", "Federation": 30})
    assert t.state.percent_per_mission("Federation") == (2.0, True)
    done(5)
    assert t.state.estimated_progress("Federation") == 32
    t.handle({"event": "Promotion", "Federation": 10})
    each, measured = t.state.percent_per_mission("Federation")
    # 32% of 100 used, nothing over: the new rank starts empty and pays less
    assert round(each, 2) == 1.7 and not measured and t.state.estimated_progress("Federation") == 0
    accept(t, 1, "Fed", 3)
    cells = [c[0] for _, c in build_rows(t, "Always full")]
    assert "To Post Captain: ≈85 more 3★ missions" in cells, cells
    for _ in range(10):
        done(5)
    t.handle({"event": "SendText", "Message": "!rank 25%"})
    assert t.state.estimated_progress("Federation") == 25
    assert not t.state.percent_per_mission("Federation")[1]   # first stretch after promotion teaches nothing
    for _ in range(10):
        done(5)
    t.handle({"event": "SendText", "Message": "!rank 40"})
    assert t.state.percent_per_mission("Federation") == (1.5, True)
    for _ in range(50):
        done(5)   # 40 + 75 = 115, so 15 over
    t.handle({"event": "Progress", "Federation": 100})
    t.handle({"event": "Promotion", "Federation": 11})
    assert t.state.estimated_progress("Federation") == round(15 * 0.85)
    print("rank checks passed")


def held():
    t = Tracker()
    t.handle({"event": "Rank", "Federation": 9}, "cmdr")
    t.state.samples.append(("Federation", 9, 20, 10.0))
    accept(t, 1, "Fed", 3)
    t.handle({"event": "MissionAccepted", "MissionID": 2, "Faction": "Fed", "Name": "Mission_Assassinate"})
    cells = [c[0] for _, c in build_rows(t, "Always full")]
    assert "   70 left after the 2 you hold, if all pay 3★" in cells, cells
    gift = {"event": "MissionAccepted", "Faction": "Fed", "Name": "Mission_AltruismCredits"}
    t.handle({**gift, "MissionID": 3, "Donation": "300000"})
    t.handle({**gift, "MissionID": 4, "Donation": "450000"})
    assert [t.state.others[i].stars for i in (3, 4)] == [1, 2]
    cells = [c[0] for _, c in build_rows(t, "Always full")]
    assert "   69 left after the 4 you hold, if non-donations pay 3★" in cells, cells
    print("held-mission count passed")


def donations():
    from grind.view import donation_warning
    t = Tracker()

    def event(name, **more):
        t.handle({"event": name, **more}, "cmdr")
        return donation_warning(t.state)

    event("Docked", StarSystem="Home", StationName="Port")
    event("MissionAccepted", MissionID=1, Faction="A", Name="Mission_AltruismCredits")
    assert donation_warning(t.state) == (False, "⚠ 1 DONATION to hand in here before you leave")
    assert event("Undocked", StationName="Port") == (True, "⚠ GO BACK: 1 DONATION UNPAID at Port")
    assert event("Docked", StarSystem="Home", StationName="Other") is None
    assert event("Undocked", StationName="Other") is None
    assert event("StartJump", JumpType="Hyperspace") == (True, "⚠ GO BACK: 1 DONATION UNPAID at Port")
    assert event("FSDJump", StarSystem="Away") is None
    event("Docked", StarSystem="Home", StationName="Port")
    assert event("MissionCompleted", MissionID=1, Faction="A") is None
    print("donation warning passed")


def sightings():
    from grind.view import target_warning
    t = Tracker()

    def event(name, **more):
        changed = t.handle({"event": name, "timestamp": "2026-01-01T00:00:00Z", **more}, "cmdr")
        return changed, target_warning(t.state)

    event("MissionAccepted", MissionID=1, Faction="A", Name="Mission_Assassinate", Target="Jo Bloggs")
    decorated = "$npc_name_decorate:#name=Jo Bloggs;"
    here = "⚠ TARGET HERE: Jo Bloggs"
    assert event("ReceiveText", Channel="npc", From="Someone Else") == (False, "")
    assert event("ReceiveText", Channel="npc", From=decorated) == (True, here)
    assert event("ShipTargeted", PilotName=decorated) == (False, here)
    assert event("SupercruiseEntry")[1] == ""
    assert event("Interdicted", Interdictor="Jo Bloggs")[1] == here
    assert event("Bounty", PilotName=decorated)[1] == ""
    event("ShipTargeted", PilotName=decorated)
    t.prune(datetime(2026, 1, 1, 0, 6, tzinfo=timezone.utc))
    assert target_warning(t.state) == ""
    print("target alert passed")


def sites():
    t = Tracker()

    def signal(code):
        return t.handle({"event": "FSSSignalDiscovered", "SystemAddress": 7,
                         "SignalName": f"$MULTIPLAYER_SCENARIO{code}_TITLE;"}, "cmdr")

    assert t.sites("Sys") is None
    assert signal(79) and not signal(79) and not signal(42)
    signal(80)
    t.handle({"event": "FSDJump", "StarSystem": "Sys", "SystemAddress": 7})
    assert t.sites("Sys") == ["Comp. Nav Beacon", "Haz RES"]
    print("hunting sites passed")


def lookup():
    from grind.sirius import parse
    row = ('<tr><td><span class="bv">Barnard&#39;s Star</span></td><td>6.0</td><td></td>'
           '<td><strong>\u2714</strong></td><td>\u2714</td><td></td><td>\u2714</td><td>x</td></tr>')
    found = parse("<table>" + row)
    assert found == {"Barnard's Star": ["79", "78", "77"]}, found
    t = Tracker()
    t.external = found
    assert t.sites("Barnard's Star") == ["Haz RES", "High RES", "Low RES"] and t.sites("Elsewhere") is None
    print("site lookup parsing passed")


def promotion():
    t = Tracker()
    t.handle({"event": "Rank", "Federation": 10}, "cmdr")
    accept(t, 1, "Fed", 10, name="Mission_Massacre_RankFed")
    assert t.state.estimated_progress("Federation") == 100
    for mode in ("Always full", "Always compact"):
        cells = [c[0] for _, c in build_rows(t, mode)]
        assert "★ PROMOTION  0/10 Pirates kills" in cells and not any("should be" in c for c in cells), cells
    t.handle({"event": "MissionRedirected", "MissionID": 1, "NewDestinationSystem": "Home",
              "NewDestinationStation": "Port"})
    assert "★ PROMOTION  READY: turn in at Port, Home" in [c[0] for _, c in build_rows(t)]
    print("promotion mission passed")


def elsewhere():
    """In a system with only an assassination, other systems' missions must be labelled as such."""
    t = Tracker()
    t.handle({"event": "Rank", "Federation": 10}, "cmdr")
    accept(t, 1, "Fed", 10, name="Mission_Massacre_RankFed")   # targets are in "Sys"
    t.handle({"event": "MissionAccepted", "MissionID": 2, "Faction": "Fed", "Name": "Mission_Assassinate",
              "Target": "Bob", "TargetFaction": "Other", "DestinationSystem": "Wolf"})
    t.handle({"event": "FSDJump", "StarSystem": "Wolf"})
    cells = [c[0] for _, c in build_rows(t)]
    assert cells[1] == "HERE: WOLF" and "   no massacre kills wanted here" in cells, cells
    assert not any("PROMOTION" in c for c in cells), cells
    assert cells.index("ELSEWHERE") < cells.index("   Pirates @ Sys: 10 kills"), cells
    t.positions = {"Wolf": [0, 0, 0], "Sys": [50, 0, 0], "Near": [5, 0, 0]}
    for i in (3, 4):
        t.handle({"event": "MissionAccepted", "MissionID": i, "Faction": "Fed", "Name": "Mission_Assassinate",
                  "Target": "Al", "TargetFaction": "Gang", "DestinationSystem": "Near"})
    cells = [c[0] for _, c in build_rows(t)]
    start = cells.index("ELSEWHERE")
    assert cells[start + 1:start + 3] == ["   Near: 2× assassination", "   Pirates @ Sys: 10 kills"], cells
    t.handle({"event": "MissionAccepted", "MissionID": 5, "Faction": "Fed", "Name": "Mission_Assassinate",
              "Target": "Cy", "TargetFaction": "Third", "DestinationSystem": "Sys"})
    cells = [c[0] for _, c in build_rows(t)]
    assert "   Pirates @ Sys: 10 kills · 1× assassination" in cells, cells
    cells = [c[0] for _, c in build_rows(t, "Always compact")]
    assert "   + assassinate Cy · Sys" in cells and not any("vs Third" in c for c in cells), cells
    print("other-system labelling passed")


def hubs():
    """The terminal is found by settlement, which can be in another system than the target."""
    from grind.places import parse
    reply = {"results": [{"type": "station", "record": {"name": "Pride", "system_name": n, "system_x": x,
                                                         "system_y": 0, "system_z": 0,
                                                         "body_name": n + " 2 a", "distance_to_arrival": 1234.4}}
                         for n, x in (("Far", 300), ("Near", 5))]}
    t = Tracker()
    t.external_places = {"Pride": parse(reply, "Pride")}
    t.handle({"event": "Docked", "StarSystem": "Home", "StationName": "Port"}, "cmdr")
    t.handle({"event": "MissionAccepted", "MissionID": 1, "Faction": "A", "Name": "Mission_Assassinate_Planetary",
              "Target": "Raul", "Target_Localised": "Hub Access Terminal", "TargetFaction": "Gang",
              "DestinationSystem": "Wolf", "DestinationSettlement": "Pride"})
    first = "      first: HUB TERMINAL at Pride, Near"
    cells = [c[0] for _, c in build_rows(t)]
    assert cells[cells.index("   Wolf: 1 × assassinate vs Gang") + 1] == first, cells
    t.handle({"event": "FSDJump", "StarSystem": "Near"})
    cells = [c[0] for _, c in build_rows(t)]
    at = cells.index("◆ SCAN HUB TERMINAL: Pride")
    assert cells[at + 1:at + 3] == ["      body 2 a · 1,234 ls", "      for Raul, then Wolf"], cells
    assert not any("OTHER MISSIONS" in c or "HUB TERMINAL at" in c for c in cells), cells
    scan = {"event": "DatalinkScan", "Message": "$DataLink_ScannedInfo_Security;"}
    assert not t.handle(scan), "a scan away from the settlement must not count"
    t.handle({"event": "ApproachSettlement", "Name": "Pride"})
    assert t.handle(scan)
    cells = [c[0] for _, c in build_rows(t)]
    assert not any("HUB" in c for c in cells) and "✓ scanned Pride" in cells, cells
    assert "   Wolf: kill Raul" in cells, cells
    t.handle({"event": "FSDJump", "StarSystem": "Wolf"})
    cells = [c[0] for _, c in build_rows(t)]
    assert "   + assassinate Raul · hub scanned" in cells, cells
    print("hub terminal passed")


def gap():
    """A jump that lands while EDMC is starting reaches the plugin neither by replay nor by feed."""
    import tempfile
    jump = '{ "timestamp":"2026-01-01T00:00:%02dZ", "event":"FSDJump", "StarSystem":"%s" }\r\n'
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "Journal.1.log")
        with open(path, "w", newline="") as handle:
            handle.write(jump % (1, "Before") + '{ "timestamp":"2026-01-01T00:00:02Z", ')
        t = Tracker()
        t.load_history(folder)
        assert t.state.system == "Before"
        with open(path, "a", newline="") as handle:     # the half line completes, then more arrives
            handle.write('"event":"FSDJump", "StarSystem":"During" }\r\n' + jump % (9, "Live"))
        t.catch_up("2026-01-01T00:00:05Z")
        assert t.state.system == "During", t.state.system
    print("startup gap passed")


def others():
    t = Tracker()
    t.handle({"event": "Docked", "StarSystem": "Home", "StationName": "Port"}, "cmdr")
    accept(t, 1, "A", 3)
    for mid, name, system, faction in ((2, "Mission_Assassinate", "Sys", "Pirates"),
                                       (3, "Mission_Assassinate", "Far", "Pirates"),
                                       (4, "Mission_Courier", "Far", "")):
        t.handle({"event": "MissionAccepted", "MissionID": mid, "Faction": "A", "Name": name,
                  "TargetFaction": faction, "Target": "Bob", "DestinationSystem": system,
                  "DestinationStation": "Dock"})
    cells = [c[0] for _, c in build_rows(t)]
    assert cells.count("   + assassinate Bob · Dock") == 1, cells
    assert "   Far: 1 × assassinate vs Pirates" in cells and "   Far: 1 × courier" in cells, cells
    assert not any("Sys: 1" in c for c in cells), cells
    t.handle({"event": "FSDJump", "StarSystem": "Sys"})
    feed = [c[0] for _, c in build_rows(t)]
    assert "   + assassinate Bob · Dock" in feed and "OTHER MISSIONS" not in feed, feed
    t.handle({"event": "MissionAccepted", "MissionID": 5, "Faction": "A", "Name": "Mission_Assassinate",
              "TargetFaction": "Pirates", "Target": "Ann", "DestinationSystem": "Sys", "DestinationStation": "Dock"})
    feed = [c[0] for _, c in build_rows(t)]
    assert "   + assassinate Bob · Dock" in feed and "   + assassinate Ann · Dock" in feed, feed
    board = [c[0] for _, c in build_rows(t, "Always full", source="Home")]
    assert "   + 2× assassination missions" in board and not any("Ann" in c for c in board), board
    for m in t.state.missions.values():
        m.done = True
    feed = [c[0] for _, c in build_rows(t)]  # massacres done, assassinations still open
    assert not any("ALL KILLS" in c for c in feed) and "   + assassinate Bob · Dock" in feed, feed
    for m in t.state.missions.values():
        m.done = False
    t.handle({"event": "FSDJump", "StarSystem": "Far"})  # assassinations only, no massacre
    feed = [c[0] for _, c in build_rows(t)]
    assert "   + assassinate Bob · Dock" in feed and not any("ALL KILLS" in c for c in feed), feed
    t.handle({"event": "MissionRedirected", "MissionID": 2, "NewDestinationSystem": "Home",
              "NewDestinationStation": "Port"})
    t.handle({"event": "FSDJump", "StarSystem": "Home"})
    cells = [c[0] for _, c in build_rows(t)]
    assert any(c.startswith("TURN IN  1") for c in cells), cells
    t.handle({"event": "MissionCompleted", "MissionID": 2, "Faction": "A"})
    assert 2 not in t.state.others
    print("other-mission checks passed")


def rechecks():
    t = Tracker()

    def dock(station, minute):
        t.handle({"event": "Docked", "StarSystem": "Home", "StationName": station,
                  "StationServices": ["missions"], "timestamp": f"2026-01-01T10:{minute:02}:00Z"}, "cmdr")

    t.allegiance["B"] = "Federation"
    dock("First", 0)
    dock("Second", 10)
    accept(t, 1, "A", 3)
    accept(t, 2, "B", 1)
    cells = [c[0] for _, c in build_rows(t)]
    assert "   ↩ recheck First" in cells, cells
    dock("First", 20)
    assert not any("recheck" in c[0] for _, c in build_rows(t))
    def again(day, hour):
        """Turn everything in, then take the same target again at Second."""
        for mission_id in list(t.state.missions):
            t.handle({"event": "MissionCompleted", "MissionID": mission_id})
        for name, minute in (("First", 0), ("Second", 10)):
            t.handle({"event": "Docked", "StarSystem": "Home", "StationName": name,
                      "StationServices": ["missions"], "timestamp": f"2026-01-{day:02}T{hour}:{minute:02}:00Z"})
        accept(t, 10 + day, "A", 3)
        accept(t, 40 + day, "B", 1)
        return any("recheck" in c[0] for _, c in build_rows(t))

    assert not again(1, 15), "taken five hours ago: no recheck"
    assert again(5, 10), "not seen for days: recheck"
    cells = [c[0] for _, c in build_rows(t)]
    assert "✓ checked: Second, First" in cells and not any(c.startswith("not yet") for c in cells), cells
    t.handle({"event": "Docked", "StarSystem": "Home", "StationName": "Second", "StationServices": ["missions"],
              "timestamp": "2026-01-05T13:00:00Z"})
    cells = [c[0] for _, c in build_rows(t)]
    assert "✓ checked: Second" in cells and "not yet: First" in cells, cells
    print("recheck reminder passed")


def headings():
    from grind.view import heading
    assert heading("Luhman 16 Partnership", "Luhman 16") == "Luhman 16 Partnership"
    assert heading("Pirates", "Sys") == "Pirates @ Sys"
    print("heading checks passed")


def fits():
    """Measure the real board in the overlay's font: no cell may run into the next, rows must not touch."""
    import ctypes
    import tkinter as tk
    from tkinter import font as tkfont
    from grind.overlay import layout

    ttf = os.path.expandvars(r"%LOCALAPPDATA%\EDMarketConnector\plugins\EDMCModernOverlay"
                             r"\overlay_client\fonts\SourceSans3-Regular.ttf")
    assert ctypes.windll.gdi32.AddFontResourceExW(ttf, 0x10, 0), "font not loaded"
    root = tk.Tk()
    root.withdraw()
    face = tkfont.Font(root, family="Source Sans 3", size=-16)
    assert face.actual("family") == "Source Sans 3", face.actual()
    t = Tracker()
    t.load_history(JOURNALS)
    t.prune()
    t.state.system = t.state.source_system()
    lines: dict[int, list] = {}
    for _, text, _, x, y in layout(build_rows(t, "Always full"), 0, 0):
        lines.setdefault(y, []).append((x, x + face.measure(text), text))
    tops = sorted(lines)
    assert all(b - a >= face.metrics("ascent") for a, b in zip(tops, tops[1:])), "rows overlap"
    for cells in lines.values():
        cells.sort()
        for (_, end, text), (start, _, following) in zip(cells, cells[1:]):
            assert end + 4 <= start, f"{text!r} ({end}px) runs into {following!r} at {start}px"
    widest = max(end for cells in lines.values() for _, end, _ in cells)
    print(f"layout check passed: {len(lines)} rows, {widest}px wide, {tops[-1] + 19}px tall")
    root.destroy()


def accuracy():
    """When the game says a mission is complete, how far off was our kill count?"""
    t = Tracker()
    errors = []
    for path in sorted(glob(os.path.join(JOURNALS, "Journal.2*.log")), key=os.path.basename):
        for line in open(path, encoding="utf-8", errors="replace"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("event") == "MissionRedirected":
                m = t.state.missions.get(e["MissionID"])
                if m and not m.done:
                    errors.append((m.kills - m.progress, m.kills, e["timestamp"][:10], m.target))
            t.handle(e)
    exact = sum(d == 0 for d, *_ in errors)
    near = sum(abs(d) <= 1 for d, *_ in errors)
    print(f"completions checked: {len(errors)}, exact: {exact}, within 1: {near}")
    for miss in [x for x in errors if x[0]][-15:]:
        print("  short by %d of %d  %s %s" % miss)


def current():
    t = Tracker()
    start = time.perf_counter()
    files = t.load_history(JOURNALS)
    t.prune()
    print(f"\nreplayed {files} journals in {time.perf_counter() - start:.2f}s; docked at "
          f"'{t.state.station}', {t.state.system}")
    s = t.state
    for label, system in (("SOURCE", s.source_system()),
                          ("TARGET", next((m.system for m in s.missions.values() if not m.done), None)),
                          ("ELSEWHERE", "Nowhere")):
        if system:
            s.system, s.station = system, ""
            print(f"\n--- {label}: {system}")
            rows = build_rows(t)
            print(f"({len(rows)} lines)")
            for style, cells in rows:
                print(f"{cells[0]:<60}{cells[1]:>8}{cells[2]:>8}{cells[3]:>6}")


if __name__ == "__main__":
    unit()
    rank()
    donations()
    sightings()
    sites()
    lookup()
    promotion()
    elsewhere()
    hubs()
    gap()
    others()
    held()
    rechecks()
    headings()
    fits()
    accuracy()
    current()
