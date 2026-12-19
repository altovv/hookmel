"""Run a hook with input it cannot read and record what it does."""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass, replace
from pathlib import Path

from .config import Hook, expand
from .rules import UNKNOWN, Outcome, classify

# What each probe feeds the hook on stdin.
PROBES = {
    "malformed": '{"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": ',
    "empty": "",
}
# Defaults from the reference, in seconds, for events that have their own.
DEFAULT_TIMEOUT = {"UserPromptSubmit": 30.0, "PreModelSwitch": 30.0}
# Events probed unless the caller names others. Hooks on the rest (worktree,
# compaction, config change, tasks) may do real work when they run.
DEFAULT_PROBE_EVENTS = ("PreToolUse", "PermissionRequest", "UserPromptSubmit", "Stop", "SubagentStop")
MISSING = "missing"          # the script file is gone
MISSING_PATH = "/nonexistent/hookmel-probe-missing-script"
VALID_INPUT = '{"session_id": "hookmel-probe", "hook_event_name": "%s", "cwd": "%s"}'


@dataclass
class ProbeResult:
    probe: str
    outcome: Outcome
    exit_code: int | None
    stdout_bytes: int
    stderr_bytes: int
    seconds: float


def _argv(hook: Hook, project: Path, command: str):
    """How Claude Code starts the hook: exec form without a shell, else `sh -c`."""
    if hook.exec_form:
        return [expand(command, project)] + [expand(str(a), project) for a in hook.args]
    return ["sh", "-c", command]


def _without_script(hook: Hook, project: Path):
    """The same command with its script path pointing nowhere, or None."""
    if not hook.scripts or hook.unparsed or hook.uses_shell_syntax:
        return None
    target = hook.scripts[-1]

    def same(word: str) -> bool:
        path = Path(expand(str(word), project))
        return str(path if path.is_absolute() else project / path) == target

    if hook.exec_form:
        words = [hook.command] + list(hook.args)
    else:
        try:
            # Expand first: the rebuilt command is quoted, so the shell will not.
            words = [expand(w, project) for w in shlex.split(hook.command)]
        except ValueError:
            return None
    if not any(same(word) for word in words):
        return None
    words = [MISSING_PATH if same(word) else word for word in words]
    if hook.exec_form:
        return replace(hook, command=words[0], args=words[1:])
    return replace(hook, command=" ".join(shlex.quote(str(w)) for w in words))


def run_probe(hook: Hook, probe: str, project: Path, limit: float = 10.0) -> ProbeResult | None:
    """Run one probe. Returns None when the probe does not apply to this hook."""
    target = hook
    if probe == MISSING:
        target = _without_script(hook, project)
        if target is None:
            return None
        stdin = VALID_INPUT % (hook.event, str(project).replace("\\", "/").replace('"', ""))
    else:
        stdin = PROBES[probe]

    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(project)
    env["HOOKMEL_PROBE"] = probe
    # Claude Code waits for the hook's own timeout (600 s by default). hookmel
    # waits `limit` seconds; giving up earlier than the hook's timeout says
    # nothing about the hook, so that case is reported as unknown.
    real_timeout = hook.timeout if hook.timeout else DEFAULT_TIMEOUT.get(hook.event, 600.0)
    seconds = min(limit, real_timeout)
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            _argv(target, project, target.command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, cwd=str(project), env=env, start_new_session=True,
        )
    except OSError:
        outcome = classify(hook.event, None, could_not_start=True, on_failure=hook.on_failure, is_async=hook.is_async)
        return ProbeResult(probe, outcome, None, 0, 0, time.monotonic() - started)
    try:
        out, err = process.communicate(stdin.encode(), timeout=seconds)
    except subprocess.TimeoutExpired:
        _kill_group(process)
        process.communicate()
        if seconds >= real_timeout:
            outcome = classify(hook.event, None, timed_out=True, on_failure=hook.on_failure, is_async=hook.is_async)
        else:
            outcome = Outcome(UNKNOWN, f"still running after {seconds:g} s; raise --timeout to find out")
        return ProbeResult(probe, outcome, None, 0, 0, time.monotonic() - started)
    stdout = out.decode("utf-8", "replace")
    stderr = err.decode("utf-8", "replace")
    code = process.returncode
    # `sh -c` reports "command not found" as 127 and "cannot execute" as 126.
    outcome = classify(hook.event, code, stdout, stderr, on_failure=hook.on_failure, is_async=hook.is_async)
    return ProbeResult(probe, outcome, code, len(out), len(err), time.monotonic() - started)


def _kill_group(process) -> None:
    """Stop the hook and anything it started, so nothing outlives the probe."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (AttributeError, ProcessLookupError, PermissionError, OSError):
        process.kill()
