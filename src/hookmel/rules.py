"""How Claude Code reads a hook's result.

Everything here restates the hooks reference
(https://code.claude.com/docs/en/hooks, read 2026-12-19). When the reference
changes, this is the one file to update.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

# "Exit code 2 behavior per event": events where exit 2 stops the action.
EXIT2_BLOCKS = frozenset({
    "PreToolUse", "UserPromptSubmit", "UserPromptExpansion",
    "PreSkillShellCommand", "Stop", "SubagentStop", "TeammateIdle",
    "TaskCreated", "TaskCompleted", "ConfigChange", "PostToolBatch",
    "PreCompact", "PreModelSwitch", "Elicitation", "ElicitationResult",
    "WorktreeCreate", "WorktreeRemove",
})
# PermissionRequest ignores exit 2 but can deny through JSON.
GATE_EVENTS = EXIT2_BLOCKS | {"PermissionRequest"}

# "The field has no effect on these hooks".
ONFAILURE_NO_EFFECT = frozenset({"Stop", "SubagentStop", "TaskCompleted", "TeammateIdle"})

# Any non-zero exit fails the action on these two, whatever the JSON says.
ANY_NONZERO_BLOCKS = frozenset({"WorktreeCreate", "WorktreeRemove"})
# "Hook failure or missing path fails creation."
FAILURE_BLOCKS = frozenset({"WorktreeCreate"})
# "A PreModelSwitch hook that doesn't respond before its timeout blocks the switch."
TIMEOUT_BLOCKS = frozenset({"PreModelSwitch", "WorktreeCreate"})

# Events whose JSON can block with a top-level `decision: "block"`.
TOP_LEVEL_DECISION = frozenset({
    "UserPromptSubmit", "UserPromptExpansion", "PostToolBatch", "Stop",
    "SubagentStop", "ConfigChange", "PreCompact", "TeammateIdle",
    "TaskCompleted", "TaskCreated", "PreModelSwitch", "PreSkillShellCommand",
    "Elicitation", "ElicitationResult",
})
# Events whose JSON can block with hookSpecificOutput.permissionDecision.
PERMISSION_DECISION = frozenset({"PreToolUse", "PreModelSwitch", "PreSkillShellCommand"})
# `continue: false` ends the turn. That only counts as stopping the action
# where the action is the next step of the turn. On PreToolUse the reference
# says it does not block the tool call; on Stop-like events ending the turn is
# the action going ahead; TaskCreated ignores the field.
CONTINUE_FALSE_STOPS = frozenset({"UserPromptSubmit", "UserPromptExpansion", "PostToolBatch", "PreSkillShellCommand"})
# Plain-text stdout becomes context Claude can see on these.
STDOUT_REACHES_CLAUDE = frozenset({"UserPromptSubmit", "UserPromptExpansion"})
# JSON from these is applied only at exit 0.
JSON_ONLY_AT_EXIT_0 = frozenset({"Elicitation", "ElicitationResult"})

# On Stop-like events an exit 2 that looks like a missing script is let through.
MISSING_SCRIPT_STDERR = re.compile(r"no such file|can't open", re.IGNORECASE)

BLOCKS = "BLOCKS"    # the action is stopped
ASKS = "ASKS"        # the user is asked before the action runs
WARNS = "WARNS"      # the action runs; the hook told the user or Claude
NOTICE = "NOTICE"    # the action runs; Claude Code shows a "hook failed" notice
SILENT = "SILENT"    # the action runs; nobody is told
NA = "N/A"           # this hook cannot stop anything
UNKNOWN = "?"        # the probe did not finish, so there is nothing to read


@dataclass
class Outcome:
    verdict: str
    why: str


def can_gate(event: str, is_async: bool = False) -> bool:
    """True when a hook on this event is able to stop the action at all."""
    return event in GATE_EVENTS and not is_async


def onfailure_effective(event: str, on_failure, is_async: bool) -> bool:
    return on_failure == "block" and event not in ONFAILURE_NO_EFFECT and not is_async


def blocks_on_crash(event: str, on_failure, is_async: bool) -> bool:
    """Does the action stop when the hook cannot start or exits with an error?"""
    if is_async or event not in GATE_EVENTS:
        return False
    return event in ANY_NONZERO_BLOCKS or onfailure_effective(event, on_failure, is_async)


def read_stdout(stdout: str):
    """Return ("json", obj) | ("invalid", None) | ("text", None) | ("empty", None).

    Claude Code treats stdout as JSON only when it is one object that starts
    with `{` and ends with `}`. The reference's rule about several JSON lines
    is not modelled; such output is reported as a parse failure here.
    """
    s = stdout.strip()
    if not s:
        return "empty", None
    if not (s.startswith("{") and s.endswith("}")):
        return "text", None
    try:
        obj = json.loads(s)
    except ValueError:
        return "invalid", None
    return ("json", obj) if isinstance(obj, dict) else ("text", None)


def schema_problem(event: str, obj: dict) -> str:
    """The one schema rule hookmel checks: hookSpecificOutput names its event."""
    if "hookSpecificOutput" not in obj:
        return ""
    hso = obj["hookSpecificOutput"]
    if not isinstance(hso, dict):
        return "hookSpecificOutput is not an object"
    if hso.get("hookEventName") != event:
        return f'hookSpecificOutput.hookEventName is not "{event}"'
    return ""


def _json_decision(event: str, obj: dict) -> Outcome:
    """What valid JSON output asks Claude Code to do."""
    hso = obj.get("hookSpecificOutput")
    hso = hso if isinstance(hso, dict) else {}
    if event in PERMISSION_DECISION:
        decision = hso.get("permissionDecision")
        if decision == "deny":
            return Outcome(BLOCKS, 'JSON permissionDecision "deny"')
        if decision == "ask":
            return Outcome(ASKS, 'JSON permissionDecision "ask"')
    if event == "PermissionRequest":
        decision = hso.get("decision")
        if isinstance(decision, dict) and decision.get("behavior") == "deny":
            return Outcome(BLOCKS, 'JSON decision.behavior "deny"')
        if isinstance(decision, dict) and decision.get("behavior") == "allow":
            return Outcome(SILENT, 'JSON decision.behavior "allow" approves the request')
    if event in TOP_LEVEL_DECISION and obj.get("decision") == "block":
        return Outcome(BLOCKS, 'JSON decision "block"')
    if event in JSON_ONLY_AT_EXIT_0 and hso.get("action") in ("decline", "cancel"):
        return Outcome(BLOCKS, f'JSON action "{hso.get("action")}"')
    if obj.get("continue") is False and event in CONTINUE_FALSE_STOPS:
        return Outcome(BLOCKS, "JSON continue false ends the turn before the action")
    if obj.get("systemMessage"):
        return Outcome(WARNS, "JSON systemMessage is shown to the user")
    if obj.get("continue") is False:
        return Outcome(SILENT, f"JSON continue false does not stop the action on {event}")
    return Outcome(SILENT, "exit 0 with JSON that sets no decision")


def classify(event: str, exit_code, stdout: str = "", stderr: str = "", *,
             timed_out: bool = False, could_not_start: bool = False,
             on_failure=None, is_async: bool = False) -> Outcome:
    """Predict what Claude Code does with one hook run."""
    if event not in GATE_EVENTS:
        return Outcome(NA, f"{event} hooks cannot stop the action")
    if is_async:
        return Outcome(NA, "background hooks cannot stop the action")
    outcome = _classify(event, exit_code, stdout, stderr, timed_out, could_not_start, on_failure)
    if (event == "PermissionRequest" and outcome.verdict in (WARNS, NOTICE, SILENT)
            and 'behavior "allow"' not in outcome.why):
        # No decision from the hook leaves the request to the usual prompt.
        return Outcome(ASKS, f"{outcome.why}; with no decision the usual permission prompt is shown")
    return outcome


def _classify(event, exit_code, stdout, stderr, timed_out, could_not_start, on_failure) -> Outcome:
    blocks_on_failure = onfailure_effective(event, on_failure, False)

    def failure(what: str, forced: bool = False) -> Outcome:
        if forced:
            return Outcome(BLOCKS, f"{what}; that fails the action on {event}")
        if blocks_on_failure:
            return Outcome(BLOCKS, f'{what}; onFailure "block" stops the action')
        tail = f" (onFailure has no effect on {event})" if on_failure == "block" else ""
        return Outcome(NOTICE, f'{what}; the action goes ahead under a "hook failed" notice{tail}')

    if could_not_start:
        return failure("hook could not start", event in FAILURE_BLOCKS)
    if timed_out:
        return failure("hook timed out", event in TIMEOUT_BLOCKS)

    kind, obj = read_stdout(stdout)
    if kind == "json":
        problem = schema_problem(event, obj)
        if problem and exit_code != 2:
            return failure(f"JSON fails validation ({problem})", event in FAILURE_BLOCKS)

    if event in ANY_NONZERO_BLOCKS and exit_code != 0:
        return Outcome(BLOCKS, f"exit {exit_code} fails the action on {event}")
    if exit_code == 2:
        if event == "PermissionRequest":
            return Outcome(NOTICE, "exit 2 is not read as a decision on PermissionRequest")
        if event in ONFAILURE_NO_EFFECT and kind == "empty" and MISSING_SCRIPT_STDERR.search(stderr):
            return Outcome(NOTICE, f"exit 2 with a missing-script message is a non-blocking error on {event}")
        if event in ("Stop", "SubagentStop") and kind == "json" and obj.get("continue") is False:
            return Outcome(SILENT, "JSON continue false takes precedence over exit 2, so the turn ends")
        return Outcome(BLOCKS, "exit 2")
    if exit_code == 0:
        if event == "WorktreeCreate" and kind == "empty":
            return Outcome(BLOCKS, "exit 0 without a path on stdout fails creation")
        if kind == "json":
            return _json_decision(event, obj)
        if kind == "invalid":
            return failure("stdout looks like JSON but does not parse")
        if kind == "text" and event in STDOUT_REACHES_CLAUDE:
            return Outcome(WARNS, "exit 0; plain stdout is added to Claude's context")
        if kind == "text":
            return Outcome(SILENT, f"exit 0; plain stdout is not added to Claude's context on {event}")
        if stderr.strip():
            return Outcome(SILENT, "exit 0; stderr from an exit-0 hook goes only to the debug log")
        return Outcome(SILENT, "exit 0 with nothing printed")
    # Any other exit code.
    if kind == "json" and not blocks_on_failure and event not in JSON_ONLY_AT_EXIT_0:
        return _json_decision(event, obj)
    return failure(f"exit {exit_code}")
