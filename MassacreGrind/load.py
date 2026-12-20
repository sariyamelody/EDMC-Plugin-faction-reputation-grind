"""Massacre Grind: massacre mission stacks for Federation / Empire rank grinding."""
from __future__ import annotations

import logging
import os
import tkinter as tk
from pathlib import Path

import myNotebook as nb
from config import appname, config
from theme import theme

from grind.overlay import Overlay
from grind.places import Places
from grind.sirius import Sirius
from grind.tracker import Tracker
from grind.view import build_rows, donation_warning, target_warning

PLUGIN_DIR = os.path.basename(os.path.dirname(__file__))
logger = logging.getLogger(f"{appname}.{PLUGIN_DIR}")

REFRESH_MS = 3000
OVERLAY_TTL = 8  # outlives one refresh, so the overlay vanishes if EDMC stops
VIEW_MODES = ("Auto", "Always full", "Always compact")
POWERS = ("Auto", "Federation", "Empire")
PANEL_COLORS = {"good": "#22a83a", "room": "#b8860b", "warn": "#d03030"}

tracker = Tracker()
overlay = Overlay(logger)
sirius: Sirius | None = None
places: Places | None = None
frame: tk.Frame | None = None
timer = None
settings: dict[str, tk.Variable] = {}
last_panel = None


def pref_bool(name: str) -> bool:
    return config.get_bool(f"massgrind_{name}", default=True)


def pref_int(name: str, default: int) -> int:
    return config.get_int(f"massgrind_{name}", default=default)


def pref_str(name: str, default: str) -> str:
    return config.get_str(f"massgrind_{name}") or default


def plugin_start3(plugin_dir: str) -> str:
    global sirius
    sirius = Sirius(os.path.join(plugin_dir or os.path.dirname(__file__), "sites_cache.json"), logger)
    global places
    places = Places(os.path.join(plugin_dir or os.path.dirname(__file__), "places_cache.json"), logger)
    journal_dir = config.get_str("journaldir") or config.default_journal_dir
    try:
        files = tracker.load_history(str(Path(journal_dir).expanduser()))
        tracker.prune()
        logger.info("Replayed %d journals, %d massacre missions held", files, len(tracker.state.missions))
    except Exception:
        logger.exception("Could not replay journals")
    return "Massacre Grind"


def plugin_app(parent: tk.Frame) -> tk.Frame:
    global frame
    frame = tk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    overlay.register_group()
    tick()
    return frame


def plugin_stop() -> None:
    if frame and timer:
        frame.after_cancel(timer)
    overlay.clear()
    overlay.warn(["", ""], 0)


def journal_entry(cmdr, is_beta, system, station, entry, state) -> None:
    if entry.get("event") == "SendText" and entry.get("Message", "").strip().lower() == "!grind":
        config.set("massgrind_overlay", not pref_bool("overlay"))
        refresh()
    elif entry.get("event") == "StartUp":
        try:
            tracker.cmdr = cmdr or tracker.cmdr
            tracker.catch_up(entry.get("timestamp", ""))
        except OSError:
            logger.exception("Could not catch up with the journal")
        refresh()
    elif tracker.handle(entry, cmdr):
        refresh()


def tick() -> None:
    global timer
    refresh()
    timer = frame.after(REFRESH_MS, tick)


def refresh() -> None:
    if frame is None:
        return
    try:
        tracker.prune()
        if pref_bool("lookup"):
            state = tracker.state
            if state.missions:
                sirius.ensure(pref_str("source", "") or state.source_system())
            tracker.external = sirius.systems
            places.ensure({o.station for o in state.others.values() if o.needs_hub})
            tracker.external_places = places.found
        else:
            tracker.external = {}
        rows = build_rows(tracker, pref_str("view", "Auto"), pref_str("power", "Auto"), pref_str("source", ""))
        draw_panel(rows)
        if pref_bool("overlay"):
            overlay.draw(rows, pref_int("x", 20), pref_int("y", 120), OVERLAY_TTL)
        else:
            overlay.clear()
        # shown even with the panel hidden by !grind: forgetting a donation is the costly mistake
        warning = donation_warning(tracker.state)
        overlay.warn([target_warning(tracker.state), warning[1] if warning and warning[0] else ""], OVERLAY_TTL)
    except Exception:
        logger.exception("Refresh failed")


def toggle_panel(_event=None) -> None:
    config.set("massgrind_collapsed", not config.get_bool("massgrind_collapsed", default=False))
    refresh()


def draw_panel(rows) -> None:
    """The EDMC window copy of the tracker. Its header folds it away; the overlay is unaffected."""
    global last_panel
    collapsed = config.get_bool("massgrind_collapsed", default=False)
    if (collapsed, rows) == last_panel:
        return
    last_panel = (collapsed, rows)
    for child in frame.winfo_children():
        child.destroy()
    highlights = []
    heading = f"{'▶' if collapsed else '▼'} Massacre Grind"
    if not rows:
        heading += ": no massacre missions"
    header = tk.Label(frame, text=heading, cursor="hand2")
    header.grid(row=0, column=0, columnspan=4, sticky=tk.W)
    header.bind("<Button-1>", toggle_panel)
    for index, (style, cells) in enumerate([] if collapsed else rows, start=1):
        for column, text in enumerate(cells):
            if not text:
                continue
            label = tk.Label(frame, text=text, anchor=tk.W if column == 0 else tk.E)
            # headings run across the table; table rows stay in their columns
            span = 4 if column == 0 and not any(cells[1:]) else 1
            label.grid(row=index, column=column, columnspan=span, sticky=tk.W if column == 0 else tk.E, padx=2)
            if style in PANEL_COLORS:
                highlights.append((label, PANEL_COLORS[style]))
    theme.update(frame)
    for label, color in highlights:
        label.configure(foreground=color)


def plugin_prefs(parent, cmdr, is_beta):
    page = nb.Frame(parent)
    settings.clear()
    settings.update(
        overlay=tk.BooleanVar(value=pref_bool("overlay")),
        lookup=tk.BooleanVar(value=pref_bool("lookup")),
        view=tk.StringVar(value=pref_str("view", "Auto")),
        source=tk.StringVar(value=pref_str("source", "")),
        power=tk.StringVar(value=pref_str("power", "Auto")),
        x=tk.StringVar(value=str(pref_int("x", 20))),
        y=tk.StringVar(value=str(pref_int("y", 120))),
    )
    nb.Checkbutton(page, text="Show in-game overlay (or type !grind in game chat)",
                   variable=settings["overlay"]).grid(row=0, column=0, columnspan=2, sticky=tk.W, padx=10, pady=4)
    nb.Checkbutton(page, text="Online lookups: hunting sites (siriuscorp.cc, sends source system) and hubs (spansh.co.uk, sends settlement)",
                   variable=settings["lookup"]).grid(row=6, column=0, columnspan=2, sticky=tk.W, padx=10, pady=4)
    for row, (label, key, choices) in enumerate(
            (("View", "view", VIEW_MODES), ("Rank shown", "power", POWERS)), start=1):
        nb.Label(page, text=label).grid(row=row, column=0, sticky=tk.W, padx=10)
        nb.OptionMenu(page, settings[key], settings[key].get(), *choices).grid(row=row, column=1, sticky=tk.W)
    for row, (label, key) in enumerate((("Overlay X (0-1280)", "x"), ("Overlay Y (0-960)", "y"),
                                        ("Source system (blank = auto)", "source")), start=3):
        nb.Label(page, text=label).grid(row=row, column=0, sticky=tk.W, padx=10)
        nb.EntryMenu(page, textvariable=settings[key], width=6 if key != "source" else 24).grid(row=row, column=1, sticky=tk.W, pady=2)
    return page


def prefs_changed(cmdr, is_beta) -> None:
    global last_panel
    if not settings:
        return
    for key in ("overlay", "lookup", "view", "power"):
        config.set(f"massgrind_{key}", settings[key].get())
    config.set("massgrind_source", settings["source"].get().strip())
    for key in ("x", "y"):
        value = settings[key].get().strip()
        if value.lstrip("-").isdigit():
            config.set(f"massgrind_{key}", int(value))
    last_panel = None
    refresh()
