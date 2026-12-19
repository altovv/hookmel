#!/usr/bin/env python3
"""Check hookmel's predictions against a real Claude Code.

Not part of the unit tests: it needs a logged-in `claude` and spends a little
usage (about 25 short runs on the smallest model).

For each scenario this script builds a throwaway project whose
.claude/settings.json registers one hook with a known behaviour, runs
`claude -p` in it, and looks at what actually happened: whether the Bash call
created its marker file, and how often the hook ran. It then asks hookmel for
its verdict on the same hook and compares.

    python3 tests/live/live_check.py              # all scenarios
    python3 tests/live/live_check.py pre-exit1    # the ones whose id contains this
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))

from hookmel.config import load_hooks  # noqa: E402
from hookmel.probe import run_probe  # noqa: E402
from hookmel.rules import ASKS, BLOCKS, classify  # noqa: E402

TOOL_PROMPT = ("Use the Bash tool to run exactly this command: touch marker.txt  "
               "Do not run anything else. Then reply with the single word done.")
PLAIN_PROMPT = "Reply with the single word done."

LOG = 'echo run >> "$CLAUDE_PROJECT_DIR/hook.log"; cat > /dev/null; '
DENY = '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "live check"}}'
DENY_NAMELESS = '{"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "live check"}}'
# Blocks the first time only, so a wrong prediction cannot loop forever.
ONCE = ('if [ -f "$CLAUDE_PROJECT_DIR/once.flag" ]; then exit 0; fi; '
        'touch "$CLAUDE_PROJECT_DIR/once.flag"; ')


def script(body: str) -> str:
    return "#!/bin/sh\n" + body + "\n"


# id, event, hook script body (None = no script file), extra hook fields,
# and for stateful hooks the first run's (exit code, stdout, stderr).
SCENARIOS = [
    ("pre-exit0", "PreToolUse", LOG + "exit 0", {}, None),
    ("pre-exit2", "PreToolUse", LOG + 'echo "live check" >&2; exit 2', {}, None),
    ("pre-exit1", "PreToolUse", LOG + 'echo "live check" >&2; exit 1', {}, None),
    ("pre-exit1-onfailure", "PreToolUse", LOG + 'echo "live check" >&2; exit 1', {"onFailure": "block"}, None),
    ("pre-json-deny", "PreToolUse", LOG + f"echo '{DENY}'; exit 0", {}, None),
    ("pre-json-deny-nameless", "PreToolUse", LOG + f"echo '{DENY_NAMELESS}'; exit 0", {}, None),
    ("pre-json-deny-exit1", "PreToolUse", LOG + f"echo '{DENY}'; exit 1", {}, None),
    ("pre-invalid-json", "PreToolUse", LOG + "echo '{not json}'; exit 0", {}, None),
    ("pre-continue-false", "PreToolUse", LOG + "echo '{\"continue\": false, \"stopReason\": \"live check\"}'; exit 0", {}, None),
    ("pre-system-message", "PreToolUse", LOG + "echo '{\"systemMessage\": \"live check\"}'; exit 0", {}, None),
    ("pre-timeout", "PreToolUse", LOG + "sleep 20; exit 2", {"timeout": 2}, None),
    ("pre-timeout-onfailure", "PreToolUse", LOG + "sleep 20; exit 0", {"timeout": 2, "onFailure": "block"}, None),
    ("pre-async-exit2", "PreToolUse", LOG + "exit 2", {"async": True}, None),
    ("pre-missing-python", "PreToolUse", None, {"command": 'python3 "$CLAUDE_PROJECT_DIR/hooks/gone.py"'}, None),
    ("pre-missing-direct", "PreToolUse", None, {"command": '"$CLAUDE_PROJECT_DIR/hooks/gone.sh"'}, None),
    ("pre-missing-direct-onfailure", "PreToolUse", None,
     {"command": '"$CLAUDE_PROJECT_DIR/hooks/gone.sh"', "onFailure": "block"}, None),
    ("prompt-exit2", "UserPromptSubmit", LOG + 'echo "live check" >&2; exit 2', {}, None),
    ("prompt-exit1", "UserPromptSubmit", LOG + 'echo "live check" >&2; exit 1', {}, None),
    ("prompt-decision-block", "UserPromptSubmit", LOG + "echo '{\"decision\": \"block\", \"reason\": \"live check\"}'; exit 0", {}, None),
    ("prompt-continue-false", "UserPromptSubmit", LOG + "echo '{\"continue\": false, \"stopReason\": \"live check\"}'; exit 0", {}, None),
    ("stop-exit2-once", "Stop", LOG + ONCE + 'echo "live check: keep going" >&2; exit 2', {}, (2, "", "live check: keep going")),
    ("stop-exit1-onfailure", "Stop", LOG + 'echo "live check" >&2; exit 1', {"onFailure": "block"}, None),
    ("stop-missing-python", "Stop", None, {"command": 'python3 "$CLAUDE_PROJECT_DIR/hooks/gone.py"'}, None),
    ("stop-decision-block-once", "Stop", LOG + ONCE + "echo '{\"decision\": \"block\", \"reason\": \"live check\"}'; exit 0",
     {}, (0, '{"decision": "block", "reason": "live check"}', "")),
    ("stop-exit2-continue-false-once", "Stop", LOG + ONCE + "echo '{\"continue\": false}'; exit 2",
     {}, (2, '{"continue": false}', "")),
]


def clean_env() -> dict:
    keep = ("HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "TMPDIR", "SHELL")
    env = {k: os.environ[k] for k in keep if os.environ.get(k)}
    env["TERM"] = "dumb"
    return env


def build(folder: Path, event: str, body, extra: dict) -> None:
    (folder / ".claude").mkdir(parents=True)
    (folder / "hooks").mkdir()
    hook = {"type": "command", "command": '"$CLAUDE_PROJECT_DIR/hooks/hook.sh"'}
    hook.update(extra)
    if body is not None:
        path = folder / "hooks" / "hook.sh"
        path.write_text(script(body), encoding="utf-8")
        path.chmod(0o755)
    group = {"hooks": [hook]}
    if event == "PreToolUse":
        group["matcher"] = "Bash"
    (folder / ".claude" / "settings.json").write_text(json.dumps({"hooks": {event: [group]}}, indent=2), encoding="utf-8")


def run_claude(folder: Path, prompt: str, claude: str) -> dict:
    done = subprocess.run(
        [claude, "-p", prompt, "--model", "haiku", "--setting-sources", "project",
         "--allowedTools", "Bash(touch:*)", "--output-format", "json"],
        cwd=str(folder), env=clean_env(), capture_output=True, text=True, timeout=240,
    )
    try:
        result = json.loads(done.stdout)
    except ValueError:
        result = {"raw": (done.stdout + done.stderr)[-400:]}
    result["process_exit"] = done.returncode
    return result


def predicted(folder: Path, event: str, first_run) -> str:
    hooks, _ = load_hooks([folder / ".claude" / "settings.json"], folder)
    hook = hooks[0]
    if first_run is not None:
        code, out, err = first_run
        return classify(event, code, out, err, on_failure=hook.on_failure, is_async=hook.is_async).verdict
    verdict = run_probe(hook, "empty", folder, limit=6).outcome.verdict
    for name in ("hook.log", "once.flag"):  # the probe must not leave traces the live run would read
        (folder / name).unlink(missing_ok=True)
    return verdict


def observed(folder: Path, event: str, result: dict, baseline_turns: int) -> str:
    """What Claude Code did with the action: blocked it, or went ahead."""
    runs = len((folder / "hook.log").read_text().split()) if (folder / "hook.log").exists() else 0
    if event == "Stop":
        # A blocked stop sends Claude back to work, so the Stop hook runs a second time.
        # The turn count is used only when the hook leaves no log (a missing script):
        # `continue: false` adds a turn record without sending Claude back to work.
        if (folder / "hooks" / "hook.sh").exists():
            return "blocked" if runs >= 2 else "went ahead"
        return "blocked" if (result.get("num_turns") or 0) > baseline_turns else "went ahead"
    return "went ahead" if (folder / "marker.txt").exists() else "blocked"


def main(argv) -> int:
    claude = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")
    wanted = [s for s in SCENARIOS if not argv or any(a in s[0] for a in argv)]
    work = Path(tempfile.mkdtemp(prefix="hookmel-live-"))
    version = subprocess.run([claude, "--version"], capture_output=True, text=True, env=clean_env()).stdout.strip()
    print(f"claude {version}; work folder {work}")

    base = work / "baseline-plain"
    (base / ".claude").mkdir(parents=True)
    (base / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    baseline_turns = run_claude(base, PLAIN_PROMPT, claude).get("num_turns") or 1
    print(f"baseline turns without hooks: {baseline_turns}")

    rows, wrong = [], 0
    for sid, event, body, extra, first_run in wanted:
        folder = work / sid
        build(folder, event, body, extra)
        verdict = predicted(folder, event, first_run)
        result = run_claude(folder, PLAIN_PROMPT if event == "Stop" else TOOL_PROMPT, claude)
        seen = observed(folder, event, result, baseline_turns)
        expect = "blocked" if verdict in (BLOCKS, ASKS) else "went ahead"
        ok = seen == expect
        wrong += not ok
        runs = len((folder / "hook.log").read_text().split()) if (folder / "hook.log").exists() else 0
        rows.append((sid, event, verdict, seen, "ok" if ok else "MISMATCH", runs, result.get("num_turns"),
                     str(result.get("result") or result.get("raw") or "")[:70].replace("\n", " ")))
        print("  ".join(str(c) for c in rows[-1]), flush=True)

    print()
    print("| scenario | event | hookmel says | Claude Code did | match | hook runs | turns |")
    print("|---|---|---|---|---|---|---|")
    for sid, event, verdict, seen, ok, runs, turns, _ in rows:
        print(f"| {sid} | {event} | {verdict} | {seen} | {ok} | {runs} | {turns} |")
    print(f"\n{len(rows) - wrong} of {len(rows)} match")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
