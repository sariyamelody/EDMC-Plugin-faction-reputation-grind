"""CNB / RES flags for systems near your source system, from https://siriuscorp.cc/bounty/

One request covers every system within RADIUS of the source, and is cached for a day.
Only the source system's name is sent.
"""
from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request

URL = "https://siriuscorp.cc/bounty/?"
RADIUS = 25               # light years; massacre targets are well inside this
KEEP = 24 * 3600
RETRY = 3600              # after a failure
COLUMNS = ("80", "79", "78", "14", "77")  # CNB, Haz, High, Med, Low: the game's scenario codes


def parse(page: str) -> dict[str, list[str]]:
    """system name -> scenario codes, from the results table."""
    systems = {}
    for chunk in page.split("<tr>"):
        name = re.search(r'class="bv">([^<]+)<', chunk)
        cells = re.findall(r"<td[^>]*>(.*?)</td>", chunk, re.S)
        if name and len(cells) >= 2 + len(COLUMNS):
            flags = cells[2:2 + len(COLUMNS)]
            systems[html.unescape(name[1])] = [c for c, cell in zip(COLUMNS, flags) if "✔" in cell]
    return systems


def fetch(source: str) -> dict[str, list[str]]:
    query = urllib.parse.urlencode({"system": source, "radius": RADIUS})
    request = urllib.request.Request(URL + query, headers={"User-Agent": "EDMC-MassacreGrind"})
    with urllib.request.urlopen(request, timeout=20) as response:
        systems = parse(response.read().decode("utf-8", errors="replace"))
    if not systems:
        raise ValueError("no systems in the reply; the page layout may have changed")
    return systems


class Sirius:
    def __init__(self, cache_path: str, logger: logging.Logger) -> None:
        self.path, self.log = cache_path, logger
        self.systems: dict[str, list[str]] = {}
        self.fetched: dict[str, float] = {}     # source -> when
        self.tried: dict[str, float] = {}
        self.busy = False
        try:
            with open(cache_path, encoding="utf-8") as handle:
                saved = json.load(handle)
            self.systems, self.fetched = saved["systems"], saved["fetched"]
        except (OSError, ValueError, KeyError):
            pass

    def ensure(self, source: str) -> None:
        """Refresh in the background if this source's data is missing or stale. Cheap to call often."""
        now = time.time()
        if (self.busy or not source or now - self.fetched.get(source, 0) < KEEP
                or now - self.tried.get(source, 0) < RETRY):
            return
        self.busy, self.tried[source] = True, now
        threading.Thread(target=self._load, args=(source,), name="massgrind-sirius", daemon=True).start()

    def _load(self, source: str) -> None:
        try:
            found = fetch(source)
            self.systems = {**self.systems, **found}     # swapped whole: the UI thread reads it
            self.fetched[source] = time.time()
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump({"systems": self.systems, "fetched": self.fetched}, handle)
            self.log.info("Sirius Corp: %d systems near %s", len(found), source)
        except Exception as exc:
            self.log.warning("Sirius Corp lookup failed: %s", exc)
        finally:
            self.busy = False
