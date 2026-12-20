# hookmel

Find out what your Claude Code hooks do when they break.

A hook can only check your Bash calls while it's running. If its script is missing, crashes, times out or can't read its input, Claude Code goes ahead with the action by default. Sometimes you get a "hook failed" notice in the transcript. If the hook swallows its own error, you get nothing.

I tried this on my own setup. I fed broken JSON to 12 of my guard hooks. All 12 let the action through, and 11 of them didn't say a word. That's why I wrote `hookmel`.

It reads your settings and shows which hooks are in that state. If you decide to leave one that way, you can write it down with an end date.

[한국어 설명](README.ko.md)

```text
$ hookmel audit --settings examples/settings.json --probe

HOOK                         MATCHER  FILES  IF IT CRASHES   malformed  empty
---------------------------  -------  -----  --------------  ---------  ------
PreToolUse/closed_guard.py   Bash     ok     action runs     BLOCKS     BLOCKS
PreToolUse/silent_guard.py   Bash     ok     action runs     SILENT     SILENT
PreToolUse/warn_guard.py     Bash     ok     action runs     WARNS      WARNS
PreToolUse/exit1_guard.sh    Bash     ok     action runs     NOTICE     NOTICE
PreToolUse/exit1_guard.sh#2  Bash     ok     action blocked  BLOCKS     BLOCKS
Stop/exit1_guard.sh          *        ok     action runs     NOTICE     NOTICE

Hooks on events that can stop an action: 6. Silent when they cannot read their input: 1.

What to look at:
  - These exit 0 without a word when they cannot read their input, so the action runs
    and nobody is told: PreToolUse/silent_guard.py. Make each exit 2, or print
    {"systemMessage": "..."}.
  - These end with a non-blocking error when they cannot read their input, so the action
    runs under a notice: PreToolUse/exit1_guard.sh, Stop/exit1_guard.sh.
  - If one of these crashes or times out, the action still runs: PreToolUse/closed_guard.py,
    PreToolUse/silent_guard.py, PreToolUse/warn_guard.py, PreToolUse/exit1_guard.sh.
    Add "onFailure": "block" to each (Claude Code 2.1.295 or later).
  - onFailure has no effect on Stop, SubagentStop, TaskCompleted, TeammateIdle and
    background hooks, so only the script itself can fail closed: Stop/exit1_guard.sh.
```

The six hooks above are sample guards in [`tests/fixtures/hooks`](tests/fixtures/hooks), not my real ones. Clone the repository and run the same command, and you'll get the same table. I wrapped and trimmed the output here.

## What it catches

Claude Code has a setting for this. Since 2.1.295 you can put `"onFailure": "block"` on a hook. A crash, a timeout or a missing script then stops the action instead of letting it through. See [Block the action when a hook fails](https://code.claude.com/docs/en/hooks#block-the-action-when-a-hook-fails).

That leaves two cases it can't help with. Both are on the same page:

1. **The hook swallows its own error.** Say a guard wraps its work in `try` and exits 0 when it can't parse its input. To Claude Code that's a success, so `onFailure` never fires. This is the `SILENT` row above. People write guards this way on purpose, because blocking on every hiccup would stop all work.
2. **Hooks that run when work ends.** `onFailure` has no effect on `Stop`, `SubagentStop`, `TaskCompleted` and `TeammateIdle` hooks, or on background hooks.

Failing open is often the right choice, and most of my own hooks still do it. I just want to see which ones. Some guards tell you themselves: [destructive_command_guard](https://github.com/Dicklesworthstone/destructive_command_guard) has a section on it and a switch to turn it around.

## Install

You need Python 3.9 or later. There are no dependencies.

```bash
uvx --from git+https://github.com/altovv/hookmel hookmel audit
```

Or clone it and run it in place:

```bash
git clone https://github.com/altovv/hookmel && cd hookmel
PYTHONPATH=src python3 -m hookmel audit
```

I haven't put it on PyPI yet.

## Audit

```bash
hookmel audit            # read the settings, run nothing
hookmel audit --probe    # also run each hook with input it cannot read
```

Without `--probe`, hookmel only reads. It lists every hook in `~/.claude/settings.json`, `.claude/settings.json` and `.claude/settings.local.json`, checks that the files each command needs exist, and tells you which hooks would still let the action run if they crashed.

With `--probe`, hookmel **runs your hook commands**. Each one runs twice, once with truncated JSON on stdin and once with nothing. hookmel then reads the exit code and output the way Claude Code would. By default it runs hooks on `PreToolUse`, `PermissionRequest`, `UserPromptSubmit`, `Stop` and `SubagentStop`. Hooks on other blocking events, such as `WorktreeCreate` or `PreCompact`, may do real work when they run. Those are probed only when you ask for them with `--probe-event EVENT` or `--probe-event all`.

| Verdict | What happened to the action | Who is told |
|---|---|---|
| `BLOCKS` | stopped | you and Claude |
| `ASKS` | waits for your answer | you |
| `WARNS` | ran | you, through `systemMessage`, or Claude, through prompt context |
| `NOTICE` | ran | a "hook failed" notice in the transcript |
| `SILENT` | ran | nobody |
| `?` | unknown | the hook was still running when the probe gave up; raise `--timeout` |

A `PermissionRequest` hook that gives no decision shows as `ASKS`, because the usual permission prompt takes over.

More switches:

- `--probe-missing` also runs each hook with its script path pointing nowhere. The same missing file gives opposite results depending on how you wrote the command. On `PreToolUse`, `python3 guard.py` ends with exit code 2, which Claude Code reads as a block, while `./guard.sh` ends with 127, which it reads as a non-blocking error. On `Stop` and the other end-of-work events Claude Code recognises the missing-script message and lets both through.
- `--only TEXT` and `--skip TEXT` choose hooks by id or command text.
- `--format json` and `--format md` for scripts and for pasting into an issue.
- `--strict` exits 1 when a hook cannot run or is `SILENT`, for CI.
- `--lang ko` prints in Korean. The default follows `LANG`.

Before you use `--probe`, know what it does. It executes whatever commands your settings register, with unreadable input, including the ones in `~/.claude/settings.json`. If a hook posts to a chat channel, writes a log or changes files on every call, it may do that during a probe too. hookmel sets `HOOKMEL_PROBE` in the hook's environment so a hook or wrapper can check for it and stay quiet. When the probe ends, hookmel kills anything a hook left running. Only probe settings you trust.

This happened to me. I ran `--probe-missing` on my own hooks and ended up with 20 fake entries in my block log, because my wrapper script doesn't check `HOOKMEL_PROBE`.

## The list

I borrowed this part from airlines. They keep a minimum equipment list for each aircraft type. It says which equipment may be out of service at departure, for how many days, and what the crew does in the meantime. If something is broken and isn't on the list, or is past its date, the aircraft doesn't leave. Whatever is deferred gets an "INOP" placard in the cockpit so nobody forgets.

hookmel keeps the same kind of list for hooks, in `~/.claude/hookmel.json` or `.claude/hookmel.json`.

```bash
hookmel init                 # every command hook on a blocking event becomes required
hookmel preflight            # are the required hooks still there?
```

`preflight` is quick and runs nothing. A required hook is out of service when it is no longer registered in settings, when a file its command needs is gone, or when its program is not on `PATH`.

```text
$ hookmel preflight
INOP, NO-GO  PreToolUse/gone_guard.py: file not found: /Users/me/.claude/hooks/gone_guard.py
```

If you want to keep working anyway, write down until when and what you'll do instead:

```bash
hookmel defer PreToolUse/gone_guard.py --until 2027-01-10 \
  --procedure "approve Bash calls by hand" --reason "rewriting the guard"
```

```text
$ hookmel preflight
INOP, deferred until 2027-01-10  PreToolUse/gone_guard.py: file not found: ... Meanwhile: approve Bash calls by hand
```

After that date the hook is `NO-GO` again. `hookmel clear PreToolUse/gone_guard.py` removes the deferral.

### Run it as a hook

[`examples/preflight-hooks.json`](examples/preflight-hooks.json) registers `preflight` twice.

- On `SessionStart` it prints the placard lines for you and adds them to Claude's context. It prints nothing when every required hook is in place. A `SessionStart` hook cannot stop a session.
- On `UserPromptSubmit` with `--enforce` it exits 2 while a required hook is out with no valid deferral, which blocks the prompt until you fix the hook or defer it.

An enforced preflight also exits 2 when it has nothing to check against: no list file, an empty list, or a list it cannot read.

Keep `hookmel.json` out of Claude's reach. Add a permission rule that denies edits to that file, so an agent can't defer its own guard.

## How it decides

[`src/hookmel/rules.py`](src/hookmel/rules.py) is the [hooks reference](https://code.claude.com/docs/en/hooks), as it read on 2026-12-19, turned into code. It covers which events can stop an action, what each exit code means, when stdout counts as JSON, and where `onFailure` applies. [`tests/test_hookmel.py`](tests/test_hookmel.py) has one case per rule. If Claude Code changes a rule, `rules.py` is the file to update.

hookmel predicts what Claude Code would do from the hook's exit code and output. It doesn't run Claude Code.

The rules come from the docs, so I also compared those predictions with a real Claude Code (2.1.346, macOS) on 2026-12-19. I used 25 scenarios across `PreToolUse`, `UserPromptSubmit` and `Stop`, and all 25 matched. [`docs/live-check.md`](docs/live-check.md) has the table and what it leaves out, and [`tests/live/live_check.py`](tests/live/live_check.py) repeats the comparison on your machine. hookmel checks only one thing in the JSON a hook prints, that `hookSpecificOutput` names its event. It may read other invalid output as valid.

## Limits

- Only `command` hooks are probed. `http`, `mcp_tool`, `prompt` and `agent` hooks are listed and left alone.
- Hooks registered by plugins or by managed settings are not read.
- hookmel doesn't force timeouts. A probe waits 10 seconds by default, and a hook still running then gets `?`. If the hook's own `timeout` is shorter, that counts as a timeout.
- Commands that need a shell to read (`if`, pipes, `&&`, redirects, `sh -c "..."`) show `?` under FILES. Their files are not checked, and `--probe` runs them as written.
- Shell-form hooks are run with `sh -c`, as Claude Code does on macOS and Linux. I haven't tested Windows.
- The reference's rule about several JSON lines on stdout isn't covered. Such output is reported as a parse failure.
- The live comparison covers `PreToolUse`, `UserPromptSubmit` and `Stop`. For the other events I only had the reference to go on.

## Development

```bash
python3 -m unittest discover -s tests -v
```

This is a personal project, not affiliated with Anthropic. MIT license.
