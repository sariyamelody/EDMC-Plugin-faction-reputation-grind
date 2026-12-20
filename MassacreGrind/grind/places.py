"""Which system a settlement is in, from https://spansh.co.uk

A mission names the settlement holding its Hub Access Terminal but not that settlement's system.
Each name is asked once and cached. Only the settlement name is sent.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
import urllib.request

URL = "https://spansh.co.uk/api/search?"
RETRY = 3600     # after a failure, or a name the site does not know


def parse(reply: dict, name: str) -> list[list]:
    """[system, x, y, z, body, light seconds] for every station-like result with exactly this name."""
    found = []
    for result in reply.get("results", []):
        record = result.get("record") or {}
        if result.get("type") == "station" and record.get("name") == name and record.get("system_name"):
            found.append([record["system_name"], record.get("system_x"), record.get("system_y"),
                          record.get("system_z"), record.get("body_name"), record.get("distance_to_arrival")])
    return found


def fetch(name: str) -> list[list]:
    request = urllib.request.Request(URL + urllib.parse.urlencode({"q": name}),
                                     headers={"User-Agent": "EDMC-MassacreGrind"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return parse(json.load(response), name)


class Places:
    def __init__(self, cache_path: str, logger: logging.Logger) -> None:
        self.path, self.log = cache_path, logger
        self.found: dict[str, list] = {}
        self.tried: dict[str, float] = {}
        self.busy = False
        try:
            with open(cache_path, encoding="utf-8") as handle:
                self.found = {name: rows for name, rows in json.load(handle).items()
                              if all(len(r) >= 6 for r in rows)}     # older caches lack the body
        except (OSError, ValueError):
            pass

    def ensure(self, names: set[str]) -> None:
        """Look up unknown names in the background. Cheap to call often."""
        now = time.time()
        wanted = [n for n in names if n and n not in self.found and now - self.tried.get(n, 0) >= RETRY]
        if self.busy or not wanted:
            return
        self.busy = True
        self.tried.update(dict.fromkeys(wanted, now))
        threading.Thread(target=self._load, args=(wanted,), name="massgrind-places", daemon=True).start()

    def _load(self, names: list[str]) -> None:
        try:
            for name in names:
                found = fetch(name)
                if found:
                    self.found = {**self.found, name: found}   # swapped whole: the UI thread reads it
                time.sleep(1)
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.found, handle)
        except Exception as exc:
            self.log.warning("Settlement lookup failed: %s", exc)
        finally:
            self.busy = False
