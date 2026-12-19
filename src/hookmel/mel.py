"""The minimum equipment list: which hooks must work, and which are knowingly out.

Airlines keep a list of equipment an aircraft may fly without, for how long,
and what the crew does instead. An item that is out and not on the list, or
past its repair date, means the aircraft does not leave. hookmel keeps the same
list for hooks in a small JSON file.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from .config import Hook

OK = "OK"
DEFERRED = "DEFERRED"   # out of service, with a deferral that has not run out
NO_GO = "NO-GO"         # out of service with no valid deferral

FILE_NAME = "hookmel.json"


@dataclass
class Item:
    hook_id: str
    status: str
    problem: str = ""
    until: str = ""
    procedure: str = ""
    reason: str = ""


def find_file(project: Path, home: Path | None = None) -> Path:
    """The project's list if it has one, else the user's."""
    home = home or Path.home()
    local = project / ".claude" / FILE_NAME
    return local if local.exists() else home / ".claude" / FILE_NAME


def load(path: Path) -> dict:
    """Read the list. A file that is there but wrong raises ValueError."""
    if not path.exists():
        return {"version": 1, "required": [], "deferred": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    data.setdefault("version", 1)
    data.setdefault("required", [])
    data.setdefault("deferred", [])
    if not isinstance(data["required"], list) or not all(isinstance(x, str) for x in data["required"]):
        raise ValueError(f'{path}: "required" must be a list of hook ids')
    if not isinstance(data["deferred"], list) or not all(isinstance(x, dict) for x in data["deferred"]):
        raise ValueError(f'{path}: "deferred" must be a list of objects')
    return data


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def problem_with(hook: Hook) -> str:
    """Why this hook cannot run, or "" when nothing looks wrong."""
    if hook.missing:
        return "file not found: " + ", ".join(hook.missing)
    if hook.program_missing:
        return f"program not on PATH: {hook.program}"
    if hook.not_executable:
        return "not executable: " + ", ".join(hook.not_executable)
    return ""


def check(data: dict, hooks: list, today: dt.date | None = None, hooks_disabled: bool = False) -> list:
    """Compare the list with what the settings register right now."""
    today = today or dt.date.today()
    by_id = {hook.hook_id: hook for hook in hooks}
    deferrals = {}
    for entry in data.get("deferred", []):
        if isinstance(entry, dict) and entry.get("hook"):
            deferrals[str(entry["hook"])] = entry

    items = []
    for hook_id in data.get("required", []):
        hook_id = str(hook_id)
        hook = by_id.get(hook_id)
        if hooks_disabled:
            problem = "disableAllHooks is on"
        elif hook is None:
            problem = "not registered in settings"
        else:
            problem = problem_with(hook)
        if not problem:
            items.append(Item(hook_id, OK))
            continue
        entry = deferrals.get(hook_id)
        if entry:
            until = str(entry.get("until") or "")
            try:
                valid = dt.date.fromisoformat(until) >= today
            except ValueError:
                valid = False
            if valid:
                items.append(Item(hook_id, DEFERRED, problem, until,
                                  str(entry.get("procedure") or ""), str(entry.get("reason") or "")))
                continue
            problem += f"; deferral ended {until}" if until else "; deferral has no end date"
        items.append(Item(hook_id, NO_GO, problem))
    return items


def defer(data: dict, hook_id: str, until: str, procedure: str, reason: str = "",
          today: dt.date | None = None) -> None:
    """Record a deferral. Raises ValueError on a bad or already-past date."""
    if dt.date.fromisoformat(until) < (today or dt.date.today()):
        raise ValueError(f"{until} is already past")
    data["deferred"] = [e for e in data.get("deferred", []) if not (isinstance(e, dict) and e.get("hook") == hook_id)]
    data["deferred"].append({"hook": hook_id, "until": until, "procedure": procedure, "reason": reason})


def clear(data: dict, hook_id: str) -> bool:
    before = len(data.get("deferred", []))
    data["deferred"] = [e for e in data.get("deferred", []) if not (isinstance(e, dict) and e.get("hook") == hook_id)]
    return len(data["deferred"]) != before
