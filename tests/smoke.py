"""Run load.py with EDMC stubbed out, and check the group definition against the real Modern Overlay."""
import os
import shutil
import sys
import tempfile
import tkinter as tk
import types

HERE = os.path.dirname(os.path.abspath(__file__))
MODERN = os.path.expandvars(r"%LOCALAPPDATA%\EDMarketConnector\plugins\EDMCModernOverlay")
JOURNALS = os.path.expanduser(r"~\Saved Games\Frontier Developments\Elite Dangerous")

store = {"journaldir": JOURNALS}


class Config:
    default_journal_dir = JOURNALS

    def get_str(self, key):
        return store.get(key)

    def get_bool(self, key, default=False):
        return store.get(key, default)

    get_int = get_bool

    def set(self, key, value):
        store[key] = value


sent = []


class FakeOverlay:
    def send_message(self, *args, **kwargs):
        sent.append((args, kwargs))


sys.modules["config"] = types.SimpleNamespace(config=Config(), appname="EDMarketConnector")
sys.modules["theme"] = types.SimpleNamespace(theme=types.SimpleNamespace(update=lambda w: None))
nb = types.SimpleNamespace(Frame=tk.Frame, Label=tk.Label, Checkbutton=tk.Checkbutton,
                           OptionMenu=tk.OptionMenu, EntryMenu=tk.Entry)
sys.modules["myNotebook"] = nb
sys.modules["edmcoverlay"] = types.SimpleNamespace(Overlay=FakeOverlay)

# real group API, pointed at a throwaway copy of the groupings file
sys.path[:0] = [os.path.join(HERE, "..", "MassacreGrind"), MODERN]
from overlay_plugin import overlay_api  # noqa: E402

scratch = tempfile.mkdtemp()
groupings = shutil.copy(os.path.join(MODERN, "overlay_groupings.json"), scratch)
overlay_api.register_grouping_store(groupings)

import load  # noqa: E402
import grind.sirius  # noqa: E402

grind.sirius.fetch = lambda source: {"Nowhere": ["79"]}
import grind.places  # noqa: E402
grind.places.fetch = lambda name: []

root = tk.Tk()
root.withdraw()
load.plugin_start3(scratch)
frame = load.plugin_app(root)
assert "Massacre Grind warning" in open(groupings, encoding="utf-8").read(), "overlay groups were not registered"
assert frame.winfo_children() and sent, "nothing drawn"
print(f"panel widgets: {len(frame.winfo_children())}, overlay messages: {len(sent)}")

sent.clear()
load.journal_entry(load.tracker.cmdr, False, "", "", {"event": "SendText", "Message": "!grind"}, {})
assert sent and all(kw["ttl"] == 0 for args, kw in sent if args[0].startswith("massgrind-")), \
    "!grind did not clear the overlay"
load.journal_entry(load.tracker.cmdr, False, "", "", {"event": "SendText", "Message": "!grind"}, {})
full = len(frame.winfo_children())
load.toggle_panel()
assert len(frame.winfo_children()) == 1, "panel did not collapse"
sent.clear()
load.refresh()
assert sent, "collapsing the panel must not affect the overlay"
load.toggle_panel()
assert len(frame.winfo_children()) == full, "panel did not expand again"
load.plugin_prefs(root, "", False)
load.settings["view"].set("Always compact")
load.prefs_changed("", False)
load.plugin_stop()
root.destroy()
shutil.rmtree(scratch)
print("smoke test passed")
