"""Draws the rows through EDMCModernOverlay (or any edmcoverlay-compatible module)."""
from __future__ import annotations

import logging

PREFIX = "massgrind-"
GROUP = "Massacre Grind"
WARN_PREFIX = "mgwarn-"  # its own group, so it sits apart from the panel
COLUMN_X = (0, 250, 305, 360)
LINE_HEIGHT = 18


def layout(rows, x: int, y: int):
    """Yield (message id, text, style, x, y) for every non-empty cell."""
    for index, (style, cells) in enumerate(rows):
        for column, text in enumerate(cells):
            if text:
                yield f"{PREFIX}{index}-{column}", text, style, x + COLUMN_X[column], y + index * LINE_HEIGHT


COLORS = {
    "title": "#ffffff", "good": "#5dff7a", "normal": "#ffa23a", "target": "#6fd6ff",
    "accent": "#ffffff", "dim": "#9a9a9a", "room": "#ffe45c", "warn": "#ff6060",
}


class Overlay:
    def __init__(self, logger: logging.Logger) -> None:
        self.log = logger
        self.client = None
        self.shown: set[str] = set()
        self.failed = False

    def register_group(self) -> None:
        """Give the panel its own movable, backed group in Modern Overlay."""
        try:
            from overlay_plugin.overlay_api import define_plugin_group
            define_plugin_group(
                plugin_name="MassacreGrind",
                plugin_matching_prefixes=[PREFIX, WARN_PREFIX],
                plugin_group_name=GROUP,
                plugin_group_prefixes=[PREFIX],
                plugin_group_anchor="nw",
                payload_justification="left",
                plugin_group_background_color="#B0000000",
                plugin_group_border_color="#B0000000",
                plugin_group_border_width=6,
            )
            define_plugin_group(
                plugin_name="MassacreGrind",
                plugin_group_name="Massacre Grind warning",
                plugin_group_prefixes=[WARN_PREFIX],
                plugin_group_anchor="nw",
                plugin_group_background_color="#D0400000",
                plugin_group_border_color="#D0400000",
                plugin_group_border_width=8,
            )
        except Exception as exc:  # optional: classic EDMCOverlay has no groups
            self.log.info("Overlay group not registered: %s", exc)

    def _connect(self):
        if self.client is None:
            try:
                import edmcoverlay
                self.client = edmcoverlay.Overlay()
            except Exception as exc:
                if not self.failed:
                    self.log.warning("No overlay available: %s", exc)
                    self.failed = True
        return self.client

    def draw(self, rows, x: int, y: int, ttl: int) -> None:
        client = self._connect()
        if client is None:
            return
        current = set()
        try:
            for message_id, text, style, left, top in layout(rows, x, y):
                current.add(message_id)
                client.send_message(message_id, text, COLORS[style], left, top, ttl=ttl)
            for stale in self.shown - current:
                client.send_message(stale, "", "#ffffff", 0, 0, ttl=0)
            self.shown = current
        except Exception as exc:
            self.log.debug("Overlay send failed: %s", exc)
            self.client = None

    def warn(self, texts: list[str], ttl: int) -> None:
        """Large banners near the top of the screen; an empty string removes its line."""
        client = self._connect()
        if client is None:
            return
        try:
            for line, text in enumerate(texts):
                client.send_message(f"{WARN_PREFIX}{line}", text, "#ffffff", 440, 160 + 30 * line,
                                    ttl=ttl if text else 0, size="large")
        except Exception as exc:
            self.log.debug("Overlay send failed: %s", exc)
            self.client = None

    def clear(self) -> None:
        self.draw([], 0, 0, 0)
