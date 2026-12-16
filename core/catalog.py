"""The list of effects the panel offers, built from apps.json (one entry per effect)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Entry:
    app_id: str
    app_name: str
    label: str
    args: tuple
    icon: str

    @property
    def mode(self) -> str | None:
        """The app's own mode name (the value after --mode), None for single-mode apps."""
        return self.args[args_index(self.args)+1] if "--mode" in self.args else None

    @property
    def title(self) -> str:
        return f"{self.app_name} > {self.label}" if self.mode else self.label


def args_index(args: tuple) -> int:
    return args.index("--mode")


def build_entries(config: dict) -> list[Entry]:
    """One entry per effect: the shortcut that names a mode, or the only shortcut of a single-mode app."""
    entries = []
    for app_id, app in config["apps"].items():
        shortcuts = app["shortcuts"]
        for sc in [s for s in shortcuts if s["args"]] or shortcuts:
            name = sc["name"]
            if " - " in name:
                label = name.split(" - ", 1)[1]
            elif "(" in name:       # "CrowVanishCam (Itachi Genjutsu)" -> "Itachi Genjutsu"
                label = name[name.index("(")+1:name.rindex(")")]
            else:
                label = name
            entries.append(Entry(app_id, app["name"].split(" (")[0], label, tuple(sc["args"]), sc["icon"]))
    return entries


def digit_for(entries: list[Entry], entry: Entry) -> str | None:
    """The key that picks ``entry`` inside its running app (1-9 in the app's own mode order)."""
    same = [e for e in entries if e.app_id == entry.app_id]
    if len(same) < 2 or entry not in same or same.index(entry) > 8:
        return None
    return str(same.index(entry)+1)


def entry_for_mode(entries: list[Entry], app_id: str, mode: str | None) -> Entry | None:
    for entry in entries:
        if entry.app_id == app_id and (entry.mode == mode or (entry.mode is None and mode in (None, entry.app_id))):
            return entry
    return None
