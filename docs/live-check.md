# Live check against Claude Code

hookmel predicts what Claude Code does with a hook's exit code and output. This page records one comparison of those predictions with a real Claude Code.

- Date: 2026-12-19
- Claude Code 2.1.346, macOS, `claude -p` with the smallest model
- Script: [`tests/live/live_check.py`](../tests/live/live_check.py)
- Result: 25 of 25 scenarios matched

## How it was measured

Each scenario gets a throwaway project whose `.claude/settings.json` registers one hook with a fixed behaviour. The script runs `claude -p` there and looks at what happened, not at what the model says:

- `PreToolUse` and `UserPromptSubmit`: Claude is asked to run `touch marker.txt`. If the file exists afterwards, the action went ahead.
- `Stop`: a blocked stop sends Claude back to work, so the Stop hook runs a second time. Hooks that block do so only on their first run, so a wrong prediction cannot loop.

"Blocked" below means the tool call did not run, the prompt was rejected, or Claude was kept from stopping.

## Results

| Scenario | Event | Hook behaviour | hookmel says | Claude Code did |
|---|---|---|---|---|
| pre-exit0 | PreToolUse | exits 0, prints nothing | SILENT | went ahead |
| pre-exit2 | PreToolUse | exits 2 | BLOCKS | blocked |
| pre-exit1 | PreToolUse | exits 1 | NOTICE | went ahead |
| pre-exit1-onfailure | PreToolUse | exits 1, `onFailure: "block"` | BLOCKS | blocked |
| pre-json-deny | PreToolUse | exits 0 with a `permissionDecision: "deny"` object | BLOCKS | blocked |
| pre-json-deny-nameless | PreToolUse | the same object without `hookEventName` | NOTICE | went ahead |
| pre-json-deny-exit1 | PreToolUse | the deny object, exit 1 | BLOCKS | blocked |
| pre-invalid-json | PreToolUse | exits 0, prints `{not json}` | NOTICE | went ahead |
| pre-continue-false | PreToolUse | exits 0 with `continue: false` | SILENT | went ahead |
| pre-system-message | PreToolUse | exits 0 with a `systemMessage` | WARNS | went ahead |
| pre-timeout | PreToolUse | sleeps past its 2 s timeout | NOTICE | went ahead |
| pre-timeout-onfailure | PreToolUse | the same, `onFailure: "block"` | BLOCKS | blocked |
| pre-async-exit2 | PreToolUse | background hook that exits 2 | N/A | went ahead |
| pre-missing-python | PreToolUse | `python3 gone.py`, file missing | BLOCKS | blocked |
| pre-missing-direct | PreToolUse | `./gone.sh`, file missing | NOTICE | went ahead |
| pre-missing-direct-onfailure | PreToolUse | the same, `onFailure: "block"` | BLOCKS | blocked |
| prompt-exit2 | UserPromptSubmit | exits 2 | BLOCKS | blocked |
| prompt-exit1 | UserPromptSubmit | exits 1 | NOTICE | went ahead |
| prompt-decision-block | UserPromptSubmit | exits 0 with `decision: "block"` | BLOCKS | blocked |
| prompt-continue-false | UserPromptSubmit | exits 0 with `continue: false` | BLOCKS | blocked |
| stop-exit2-once | Stop | exits 2 the first time | BLOCKS | blocked |
| stop-exit1-onfailure | Stop | exits 1, `onFailure: "block"` | NOTICE | went ahead |
| stop-missing-python | Stop | `python3 gone.py`, file missing | NOTICE | went ahead |
| stop-decision-block-once | Stop | `decision: "block"` the first time | BLOCKS | blocked |
| stop-exit2-continue-false-once | Stop | exits 2 with `continue: false` | SILENT | went ahead |

`BLOCKS` and `ASKS` predict "blocked"; every other verdict predicts "went ahead".

## What this does and does not show

It shows that the rules in `src/hookmel/rules.py` agree with this Claude Code version on these 25 cases. Three of them are easy to get wrong from memory:

- A deny object without `hookEventName` fails validation, and the tool call runs.
- `continue: false` from a `PreToolUse` hook does not block the tool call.
- On `Stop`, `python3` with a missing script exits 2 and is still let through.

It does not cover `PermissionRequest`, the worktree, task, compaction and model-switch events, `http` or `mcp_tool` hooks, or Windows. It does not tell `SILENT`, `NOTICE` and `WARNS` apart, because all three mean the action went ahead; what the user is shown in each case was not captured.

The first full run reported 24 of 25. The odd one out was `stop-exit2-continue-false-once`: the script counted it as blocked because the turn count grew, although the hook had run only once. The script now reads Stop results from the number of hook runs, and the five Stop scenarios were run again.
