"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, mel, report
from .config import default_settings_files, load_hooks
from .probe import DEFAULT_PROBE_EVENTS, MISSING, PROBES, run_probe
from .rules import SILENT, can_gate


def _lang(value):
    if value:
        return value
    env = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    return "ko" if env.lower().startswith("ko") else "en"


def _common(parser):
    parser.add_argument("--project", default=".", help="project directory (default: current directory)")
    parser.add_argument("--settings", action="append", metavar="FILE",
                        help="settings file to read instead of the usual three; repeat for more")
    parser.add_argument("--lang", choices=["en", "ko"], help="output language (default: from LANG)")


def _load(args):
    project = Path(args.project).resolve()
    files = [Path(f) for f in args.settings] if args.settings else default_settings_files(project)
    hooks, notes = load_hooks(files, project)
    return project, hooks, notes


def _selected(hooks, only, skip):
    def text(hook):
        return f"{hook.hook_id} {hook.command} {' '.join(map(str, hook.args or []))}"
    out = []
    for hook in hooks:
        blob = text(hook)
        if only and not any(o in blob for o in only):
            continue
        if skip and any(s in blob for s in skip):
            continue
        out.append(hook)
    return out


def cmd_audit(args) -> int:
    project, hooks, notes = _load(args)
    hooks = _selected(hooks, args.only, args.skip)
    probes = []
    if args.probe:
        probes = list(PROBES)
        if args.probe_missing:
            probes.append(MISSING)
    events = args.probe_event or list(DEFAULT_PROBE_EVENTS)
    rows = []
    for hook in hooks:
        results = {}
        chosen = "all" in events or hook.event in events
        if probes and chosen and hook.kind == "command" and can_gate(hook.event, hook.is_async):
            for probe in probes:
                result = run_probe(hook, probe, project, args.timeout)
                if result is not None:
                    results[probe] = result
        rows.append({"hook": hook, "probes": results})
    print(report.render(rows, notes, probes, _lang(args.lang), args.format))
    if args.strict:
        for row in rows:
            hook = row["hook"]
            if hook.kind != "command" or not can_gate(hook.event, hook.is_async):
                continue
            if hook.broken or any(r.outcome.verdict == SILENT for n, r in row["probes"].items() if n != MISSING):
                return 1
    return 0


def _mel_path(args, project):
    return Path(args.mel) if args.mel else mel.find_file(project)


def cmd_init(args) -> int:
    project, hooks, _ = _load(args)
    path = Path(args.mel) if args.mel else (
        project / ".claude" / mel.FILE_NAME if args.scope == "project" else Path.home() / ".claude" / mel.FILE_NAME)
    data = mel.load(path) if path.exists() else {"version": 1, "required": [], "deferred": []}
    if data["required"] and not args.force:
        print(f"{path} already lists {len(data['required'])} required hooks. Use --force to rebuild it.", file=sys.stderr)
        return 1
    chosen = [h for h in _selected(hooks, args.only, args.skip)
              if h.kind == "command" and can_gate(h.event, h.is_async)]
    data["required"] = [h.hook_id for h in chosen]
    mel.save(path, data)
    print(f"{path}: {len(chosen)} required hooks")
    for hook in chosen:
        print(f"  {hook.hook_id}")
    return 0


def cmd_preflight(args) -> int:
    lang = _lang(args.lang)
    t = report.TEXT[lang]
    try:
        project, hooks, notes = _load(args)
        path = _mel_path(args, project)
        data = mel.load(path)
        disabled = any("disableAllHooks" in note for note in notes)
        items = mel.check(data, hooks, hooks_disabled=disabled)
    except Exception as err:  # A preflight that dies quietly would be the bug it exists to catch.
        print(f"hookmel preflight could not run: {err}", file=sys.stderr)
        return 2 if args.enforce else 1
    if not items:
        # No list is not the same as a clean list. Say so, and when enforcing, stop.
        message = t["mel_missing"].format(path=path)
        if args.enforce:
            print(message, file=sys.stderr)
            return 2
        print(json.dumps({"systemMessage": message}, ensure_ascii=False) if args.hook else message)
        return 0
    lines = report.placard(items, lang)
    no_go = [item for item in items if item.status == mel.NO_GO]
    if args.hook:
        # Printed as a hook: tell the user and give Claude the same lines.
        if lines:
            message = "hookmel\n" + "\n".join(lines)
            out = {"systemMessage": message}
            if args.hook in ("SessionStart", "UserPromptSubmit"):
                out["hookSpecificOutput"] = {"hookEventName": args.hook, "additionalContext": message}
            if no_go and args.enforce:
                print(message, file=sys.stderr)
                return 2
            print(json.dumps(out, ensure_ascii=False))
        return 0
    if not lines:
        print(t["mel_ok"].format(n=len(items)))
    else:
        print("\n".join(lines))
    return 2 if (no_go and args.enforce) else (1 if no_go else 0)


def cmd_defer(args) -> int:
    project = Path(args.project).resolve()
    path = _mel_path(args, project)
    data = mel.load(path)
    if args.hook_id not in data["required"]:
        print(f"{args.hook_id} is not in the required list of {path}.", file=sys.stderr)
        return 1
    try:
        mel.defer(data, args.hook_id, args.until, args.procedure, args.reason or "")
    except ValueError as err:
        print(f"--until must be a date like 2027-01-31 that has not passed ({err}).", file=sys.stderr)
        return 1
    mel.save(path, data)
    print(f"{args.hook_id}: deferred until {args.until}")
    return 0


def cmd_clear(args) -> int:
    project = Path(args.project).resolve()
    path = _mel_path(args, project)
    data = mel.load(path)
    if not mel.clear(data, args.hook_id):
        print(f"{args.hook_id} has no deferral in {path}.", file=sys.stderr)
        return 1
    mel.save(path, data)
    print(f"{args.hook_id}: deferral removed")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hookmel", description="Find out what your Claude Code hooks do when they break.")
    parser.add_argument("--version", action="version", version=f"hookmel {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="list hooks and what happens when each one fails")
    _common(audit)
    audit.add_argument("--probe", action="store_true",
                       help="run each hook command with input it cannot read (malformed JSON, empty stdin)")
    audit.add_argument("--probe-missing", action="store_true",
                       help="with --probe, also run each hook with its script path pointing nowhere")
    audit.add_argument("--probe-event", action="append", metavar="EVENT",
                       help="probe hooks on this event; repeat, or use 'all' (default: %s)"
                       % ", ".join(DEFAULT_PROBE_EVENTS))
    audit.add_argument("--only", action="append", metavar="TEXT", help="keep hooks whose id or command contains TEXT")
    audit.add_argument("--skip", action="append", metavar="TEXT", help="drop hooks whose id or command contains TEXT")
    audit.add_argument("--timeout", type=float, default=10.0, help="seconds to wait for each probe (default 10)")
    audit.add_argument("--format", choices=["text", "json", "md"], default="text")
    audit.add_argument("--strict", action="store_true",
                       help="exit 1 if a hook is broken or lets an action through silently")
    audit.set_defaults(func=cmd_audit)

    init = sub.add_parser("init", help="write the list of required hooks")
    _common(init)
    init.add_argument("--mel", metavar="FILE", help="where to write the list")
    init.add_argument("--scope", choices=["user", "project"], default="user",
                      help="write ~/.claude/hookmel.json (user) or .claude/hookmel.json (project)")
    init.add_argument("--only", action="append", metavar="TEXT")
    init.add_argument("--skip", action="append", metavar="TEXT")
    init.add_argument("--force", action="store_true", help="rebuild the required list, keeping deferrals")
    init.set_defaults(func=cmd_init)

    pre = sub.add_parser("preflight", help="check the required hooks before work starts")
    _common(pre)
    pre.add_argument("--mel", metavar="FILE")
    pre.add_argument("--hook", metavar="EVENT",
                     help="print hook JSON for this event (SessionStart or UserPromptSubmit) instead of text")
    pre.add_argument("--enforce", action="store_true",
                     help="exit 2 when a required hook is out with no valid deferral")
    pre.set_defaults(func=cmd_preflight)

    defer = sub.add_parser("defer", help="record that a required hook is knowingly out of service")
    defer.add_argument("hook_id")
    defer.add_argument("--until", required=True, metavar="YYYY-MM-DD")
    defer.add_argument("--procedure", required=True, help="what a person does instead until it is fixed")
    defer.add_argument("--reason")
    defer.add_argument("--project", default=".")
    defer.add_argument("--mel", metavar="FILE")
    defer.set_defaults(func=cmd_defer)

    clear = sub.add_parser("clear", help="remove a deferral")
    clear.add_argument("hook_id")
    clear.add_argument("--project", default=".")
    clear.add_argument("--mel", metavar="FILE")
    clear.set_defaults(func=cmd_clear)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
