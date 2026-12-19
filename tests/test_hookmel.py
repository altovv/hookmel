import datetime as dt
import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from hookmel import mel  # noqa: E402
from hookmel.cli import main  # noqa: E402
from hookmel.config import expand, load_hooks  # noqa: E402
from hookmel.probe import run_probe  # noqa: E402
from hookmel.rules import ASKS, BLOCKS, NA, NOTICE, SILENT, UNKNOWN, WARNS, classify, read_stdout  # noqa: E402

HOOKS = ROOT / "tests" / "fixtures" / "hooks"


def entry(command, **extra):
    return {"type": "command", "command": command, **extra}


def write_settings(folder: Path, table: dict) -> Path:
    path = folder / "settings.json"
    path.write_text(json.dumps({"hooks": table}), encoding="utf-8")
    return path


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def hso(event, **fields):
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}})


class Rules(unittest.TestCase):
    """Each case restates a line of the Claude Code hooks reference."""

    def test_exit_codes_on_pretooluse(self):
        self.assertEqual(classify("PreToolUse", 2).verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", 0).verdict, SILENT)
        self.assertEqual(classify("PreToolUse", 1).verdict, NOTICE)
        self.assertEqual(classify("PreToolUse", 127).verdict, NOTICE)

    def test_onfailure_block_turns_a_failure_into_a_block(self):
        self.assertEqual(classify("PreToolUse", 1, on_failure="block").verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", None, timed_out=True, on_failure="block").verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", None, could_not_start=True, on_failure="block").verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", None, timed_out=True).verdict, NOTICE)

    def test_onfailure_has_no_effect_on_stop_like_events(self):
        for event in ("Stop", "SubagentStop", "TaskCompleted", "TeammateIdle"):
            self.assertEqual(classify(event, 1, on_failure="block").verdict, NOTICE, event)

    def test_background_hooks_cannot_stop_anything(self):
        self.assertEqual(classify("PreToolUse", 2, is_async=True).verdict, NA)
        self.assertEqual(classify("PreToolUse", 1, on_failure="block", is_async=True).verdict, NA)

    def test_onfailure_cannot_see_a_hook_that_swallows_its_own_error(self):
        self.assertEqual(classify("PreToolUse", 0, on_failure="block").verdict, SILENT)

    def test_stderr_from_an_exit_0_hook_is_not_a_warning(self):
        self.assertEqual(classify("PreToolUse", 0, stderr="could not parse input").verdict, SILENT)

    def test_json_decisions(self):
        self.assertEqual(classify("PreToolUse", 0, hso("PreToolUse", permissionDecision="deny")).verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", 0, hso("PreToolUse", permissionDecision="ask")).verdict, ASKS)
        self.assertEqual(classify("PreToolUse", 0, hso("PreToolUse", permissionDecision="allow")).verdict, SILENT)
        self.assertEqual(classify("Stop", 0, '{"decision": "block", "reason": "tests fail"}').verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", 0, '{"decision": "block"}').verdict, SILENT)
        self.assertEqual(classify("PreToolUse", 0, '{"systemMessage": "heads up"}').verdict, WARNS)

    def test_continue_false_stops_the_action_only_on_some_events(self):
        self.assertEqual(classify("UserPromptSubmit", 0, '{"continue": false}').verdict, BLOCKS)
        self.assertEqual(classify("PostToolBatch", 0, '{"continue": false}').verdict, BLOCKS)
        # "It doesn't block a PreToolUse tool call"
        self.assertEqual(classify("PreToolUse", 0, '{"continue": false}').verdict, SILENT)
        # On Stop, ending the turn is the action going ahead.
        self.assertEqual(classify("Stop", 0, '{"continue": false}').verdict, SILENT)
        self.assertEqual(classify("TaskCreated", 0, '{"continue": false}').verdict, SILENT)
        # "the field takes precedence over exit code 2, so Claude ... ends its turn"
        self.assertEqual(classify("Stop", 2, '{"continue": false}').verdict, SILENT)
        self.assertEqual(classify("PreToolUse", 2, '{"continue": false}').verdict, BLOCKS)

    def test_hook_specific_output_must_name_its_event(self):
        nameless = json.dumps({"hookSpecificOutput": {"permissionDecision": "deny"}})
        self.assertEqual(classify("PreToolUse", 0, nameless).verdict, NOTICE)
        self.assertEqual(classify("PreToolUse", 0, hso("Stop", permissionDecision="deny")).verdict, NOTICE)
        # "JSON that fails schema validation: the hook still blocks" at exit 2.
        self.assertEqual(classify("PreToolUse", 2, nameless).verdict, BLOCKS)

    def test_other_exit_code_with_valid_json_lets_the_json_decide(self):
        deny = hso("PreToolUse", permissionDecision="deny")
        self.assertEqual(classify("PreToolUse", 1, deny).verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", 1, '{"systemMessage": "x"}').verdict, WARNS)
        self.assertEqual(classify("PreToolUse", 1, '{"systemMessage": "x"}', on_failure="block").verdict, BLOCKS)

    def test_stdout_is_json_only_between_braces(self):
        self.assertEqual(read_stdout("")[0], "empty")
        self.assertEqual(read_stdout("checked 3 files")[0], "text")
        self.assertEqual(read_stdout('["a"]')[0], "text")
        self.assertEqual(read_stdout('{"a": 1}')[0], "json")
        self.assertEqual(read_stdout("{not json}")[0], "invalid")
        self.assertEqual(classify("PreToolUse", 0, "{not json}").verdict, NOTICE)

    def test_plain_stdout_reaches_claude_only_on_prompt_events(self):
        self.assertEqual(classify("UserPromptSubmit", 0, "remember the style guide").verdict, WARNS)
        self.assertEqual(classify("PreToolUse", 0, "checked").verdict, SILENT)

    def test_events_that_cannot_stop_anything(self):
        for event in ("PostToolUse", "SessionStart", "Notification", "SessionEnd"):
            self.assertEqual(classify(event, 2).verdict, NA, event)

    def test_stop_like_events_let_a_missing_script_through(self):
        gone = "python3: can't open file '/x/guard.py': [Errno 2] No such file or directory"
        for event in ("Stop", "SubagentStop", "TaskCompleted", "TeammateIdle"):
            self.assertEqual(classify(event, 2, "", gone).verdict, NOTICE, event)
        self.assertEqual(classify("Stop", 2, "", "tests are failing").verdict, BLOCKS)
        self.assertEqual(classify("PreToolUse", 2, "", gone).verdict, BLOCKS)

    def test_permission_request_falls_back_to_the_usual_prompt(self):
        self.assertEqual(classify("PermissionRequest", 0).verdict, ASKS)
        self.assertEqual(classify("PermissionRequest", 1).verdict, ASKS)
        # Exit 2 is not a failure, so onFailure does not turn it into a denial.
        self.assertEqual(classify("PermissionRequest", 2, on_failure="block").verdict, ASKS)
        self.assertEqual(classify("PermissionRequest", 1, on_failure="block").verdict, BLOCKS)
        deny = hso("PermissionRequest", decision={"behavior": "deny"})
        allow = hso("PermissionRequest", decision={"behavior": "allow"})
        self.assertEqual(classify("PermissionRequest", 0, deny).verdict, BLOCKS)
        self.assertEqual(classify("PermissionRequest", 0, allow).verdict, SILENT)

    def test_events_with_their_own_failure_rules(self):
        self.assertEqual(classify("WorktreeCreate", 1).verdict, BLOCKS)
        self.assertEqual(classify("WorktreeCreate", None, timed_out=True).verdict, BLOCKS)
        self.assertEqual(classify("WorktreeCreate", None, could_not_start=True).verdict, BLOCKS)
        self.assertEqual(classify("WorktreeCreate", 0, "").verdict, BLOCKS)
        self.assertEqual(classify("WorktreeCreate", 0, "/tmp/worktree").verdict, SILENT)
        self.assertEqual(classify("WorktreeRemove", 1).verdict, BLOCKS)
        self.assertEqual(classify("PreModelSwitch", None, timed_out=True).verdict, BLOCKS)
        self.assertEqual(classify("PreModelSwitch", 1).verdict, NOTICE)

    def test_elicitation_json_applies_only_at_exit_0(self):
        decline = hso("Elicitation", action="decline")
        self.assertEqual(classify("Elicitation", 0, decline).verdict, BLOCKS)
        self.assertEqual(classify("Elicitation", 1, decline).verdict, NOTICE)
        self.assertEqual(classify("Elicitation", 2, decline).verdict, BLOCKS)


class Audit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def hooks(self, table):
        hooks, notes = load_hooks([write_settings(self.dir, table)], self.dir)
        return hooks, notes

    def verdicts(self, table, probe="malformed"):
        hooks, _ = self.hooks(table)
        return {h.hook_id: run_probe(h, probe, self.dir).outcome.verdict for h in hooks}

    def test_four_sample_hooks_get_four_verdicts(self):
        table = {"PreToolUse": [{"matcher": "Bash", "hooks": [
            entry(f'python3 "{HOOKS}/closed_guard.py"'),
            entry(f'python3 "{HOOKS}/silent_guard.py"'),
            entry(f'python3 "{HOOKS}/warn_guard.py"'),
            entry(f'"{HOOKS}/exit1_guard.sh"'),
        ]}]}
        expected = {
            "PreToolUse/closed_guard.py": BLOCKS,
            "PreToolUse/silent_guard.py": SILENT,
            "PreToolUse/warn_guard.py": WARNS,
            "PreToolUse/exit1_guard.sh": NOTICE,
        }
        self.assertEqual(self.verdicts(table, "malformed"), expected)
        self.assertEqual(self.verdicts(table, "empty"), expected)

    def test_onfailure_block_and_the_stop_exception(self):
        table = {
            "PreToolUse": [{"matcher": "Bash", "hooks": [entry(f'"{HOOKS}/exit1_guard.sh"', onFailure="block")]}],
            "Stop": [{"hooks": [entry(f'"{HOOKS}/exit1_guard.sh"', onFailure="block")]}],
        }
        self.assertEqual(self.verdicts(table), {
            "PreToolUse/exit1_guard.sh": BLOCKS,
            "Stop/exit1_guard.sh": NOTICE,
        })

    def test_exec_form_runs_without_a_shell(self):
        table = {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "python3", "args": [str(HOOKS / "closed_guard.py")]},
        ]}]}
        self.assertEqual(self.verdicts(table), {"PreToolUse/closed_guard.py": BLOCKS})

    def test_missing_script_is_found_without_running_anything(self):
        hooks, _ = self.hooks({"PreToolUse": [{"matcher": "Bash", "hooks": [
            entry(f'python3 "{self.dir}/gone_guard.py"'),
            entry("no-such-program-hookmel --check"),
            entry(f'python3 "{HOOKS}/closed_guard.py"'),
        ]}]})
        self.assertTrue(hooks[0].broken)
        self.assertIn("gone_guard.py", mel.problem_with(hooks[0]))
        self.assertTrue(hooks[1].program_missing)
        self.assertFalse(hooks[2].broken)

    def test_missing_probe_shows_the_two_call_forms_disagree(self):
        table = {"PreToolUse": [{"matcher": "Bash", "hooks": [
            entry(f'python3 "{HOOKS}/silent_guard.py"'),
            entry(f'"{HOOKS}/exit1_guard.sh"'),
        ]}], "Stop": [{"hooks": [entry(f'python3 "{HOOKS}/silent_guard.py"')]}]}
        got = self.verdicts(table, "missing")
        # python exits 2 when its script is gone, which Claude Code reads as a block.
        self.assertEqual(got["PreToolUse/silent_guard.py"], BLOCKS)
        # A script run directly ends with 127 from the shell: a non-blocking error.
        self.assertEqual(got["PreToolUse/exit1_guard.sh"], NOTICE)
        # On Stop the same exit 2 is recognised as a missing script and let through.
        self.assertEqual(got["Stop/silent_guard.py"], NOTICE)

    def test_missing_probe_replaces_every_copy_of_the_script_path(self):
        hooks, _ = self.hooks({"PreToolUse": [{"hooks": [
            entry(f'python3 "{HOOKS}/silent_guard.py" "{HOOKS}/silent_guard.py"')]}]})
        from hookmel.probe import MISSING_PATH, _without_script
        self.assertEqual(_without_script(hooks[0], self.dir).command.count(MISSING_PATH), 2)

    def test_a_probe_that_gives_up_early_reports_unknown_not_a_timeout(self):
        slow = {"PreToolUse": [{"hooks": [entry("sleep 5")]}]}
        hooks, _ = self.hooks(slow)
        self.assertEqual(run_probe(hooks[0], "empty", self.dir, limit=0.3).outcome.verdict, UNKNOWN)
        hooks, _ = self.hooks({"PreToolUse": [{"hooks": [entry("sleep 5", timeout=0.2)]}]})
        self.assertEqual(run_probe(hooks[0], "empty", self.dir, limit=1).outcome.verdict, NOTICE)
        hooks, _ = self.hooks({"PreToolUse": [{"hooks": [entry("sleep 5", timeout=0.2, onFailure="block")]}]})
        self.assertEqual(run_probe(hooks[0], "empty", self.dir, limit=1).outcome.verdict, BLOCKS)

    def test_nothing_the_hook_started_outlives_the_probe(self):
        late = self.dir / "late.txt"
        hooks, _ = self.hooks({"PreToolUse": [{"hooks": [entry(f'(sleep 1; touch "{late}") & sleep 5')]}]})
        run_probe(hooks[0], "empty", self.dir, limit=0.3)
        time.sleep(1.4)
        self.assertFalse(late.exists())

    def test_only_the_usual_guard_events_are_probed_by_default(self):
        settings = write_settings(self.dir, {
            "PreToolUse": [{"hooks": [entry(f'python3 "{HOOKS}/closed_guard.py"')]}],
            "WorktreeCreate": [{"hooks": [entry(f'python3 "{HOOKS}/closed_guard.py"')]}],
        })
        base = ["audit", "--settings", str(settings), "--project", str(self.dir), "--probe", "--format", "json"]
        by_id = {h["id"]: h for h in json.loads(run_cli(*base)[1])["hooks"]}
        self.assertIn("malformed", by_id["PreToolUse/closed_guard.py"]["probes"])
        self.assertEqual(by_id["WorktreeCreate/closed_guard.py"]["probes"], {})
        self.assertTrue(by_id["WorktreeCreate/closed_guard.py"]["blocks_on_crash"])
        by_id = {h["id"]: h for h in json.loads(run_cli(*base, "--probe-event", "all")[1])["hooks"]}
        self.assertIn("malformed", by_id["WorktreeCreate/closed_guard.py"]["probes"])

    def test_placeholders_expand(self):
        self.assertEqual(expand("${CLAUDE_PROJECT_DIR}/.claude/hooks/x.sh", self.dir), f"{self.dir}/.claude/hooks/x.sh")
        self.assertEqual(expand("$HOME/x", self.dir, {"HOME": "/h"}), "/h/x")
        self.assertEqual(expand("${HOME-}/x", self.dir, {"HOME": "/h"}), "/h/x")
        self.assertEqual(expand("${CLAUDE_PLUGIN_ROOT}/x", self.dir, {}), "${CLAUDE_PLUGIN_ROOT}/x")

    def test_shell_syntax_is_not_guessed_at(self):
        hooks, _ = self.hooks({"PreToolUse": [{"hooks": [
            entry('if [ -z "$X" ]; then echo hi; fi'),
            entry('"${CLAUDE_PLUGIN_ROOT}/hooks/guard.sh"'),
            entry('bash -c "python3 guard.py"'),
            entry(f'cd "{self.dir}" && ./gone.sh'),
            entry('python3 "$HOOKMEL_UNSET_DIR/guard.py"'),
        ]}]})
        self.assertTrue(all(h.unparsed for h in hooks), [h.command for h in hooks if not h.unparsed])
        self.assertFalse(any(h.broken for h in hooks))
        self.assertEqual(hooks[2].name, "guard.py")

    def test_env_prefix_and_default_values_are_read(self):
        hooks, _ = self.hooks({"PreToolUse": [{"hooks": [
            entry(f'FOO=1 "{HOOKS}/exit1_guard.sh"'),
            entry('python3 "${HOOKMEL_UNSET_DIR:-/nonexistent-hookmel}/gone.py"'),
        ]}]})
        self.assertFalse(hooks[0].broken or hooks[0].unparsed)
        self.assertEqual(hooks[0].name, "exit1_guard.sh")
        self.assertIn("/nonexistent-hookmel/gone.py", hooks[1].missing)

    def test_duplicate_names_get_distinct_ids(self):
        hooks, _ = self.hooks({"PreToolUse": [
            {"matcher": "Bash", "hooks": [entry(f'python3 "{HOOKS}/closed_guard.py"')]},
            {"matcher": "Edit", "hooks": [entry(f'python3 "{HOOKS}/closed_guard.py"')]},
        ]})
        self.assertEqual([h.hook_id for h in hooks], ["PreToolUse/closed_guard.py", "PreToolUse/closed_guard.py#2"])

    def test_cli_json_and_strict(self):
        settings = write_settings(self.dir, {"PreToolUse": [{"matcher": "Bash", "hooks": [
            entry(f'python3 "{HOOKS}/closed_guard.py"'),
            entry(f'python3 "{HOOKS}/silent_guard.py"'),
        ]}], "SessionStart": [{"hooks": [entry("echo hello")]}]})
        code, out, _ = run_cli("audit", "--settings", str(settings), "--project", str(self.dir),
                               "--probe", "--format", "json", "--strict")
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["summary"], {"gate_hooks": 2, "silent": 1, "fail_open_on_crash": 2})
        by_id = {h["id"]: h for h in data["hooks"]}
        self.assertEqual(by_id["PreToolUse/silent_guard.py"]["probes"]["malformed"]["verdict"], SILENT)
        self.assertEqual(by_id["SessionStart/echo"]["probes"], {})
        code, out, _ = run_cli("audit", "--settings", str(settings), "--project", str(self.dir),
                               "--probe", "--only", "closed_guard", "--strict", "--lang", "en")
        self.assertEqual(code, 0)
        self.assertIn("BLOCKS", out)
        self.assertNotIn("silent_guard", out)

    def test_text_and_markdown_reports_render_in_both_languages(self):
        settings = write_settings(self.dir, {"PreToolUse": [{"matcher": "Bash", "hooks": [
            entry(f'python3 "{HOOKS}/silent_guard.py"'), entry(f'"{HOOKS}/exit1_guard.sh"'),
        ]}]})
        for lang in ("en", "ko"):
            for fmt in ("text", "md"):
                code, out, _ = run_cli("audit", "--settings", str(settings), "--project", str(self.dir),
                                       "--probe", "--probe-missing", "--format", fmt, "--lang", lang)
                self.assertEqual(code, 0)
                self.assertIn("SILENT", out)
                self.assertIn("NOTICE", out)
                self.assertIn("onFailure", out)


class MinimumEquipmentList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.settings = write_settings(self.dir, {"PreToolUse": [{"matcher": "Bash", "hooks": [
            entry(f'python3 "{HOOKS}/closed_guard.py"'),
            entry(f'python3 "{self.dir}/gone_guard.py"'),
        ]}]})
        self.mel = self.dir / "hookmel.json"
        self.base = ["--settings", str(self.settings), "--project", str(self.dir), "--mel", str(self.mel)]
        self.today = dt.date(2026, 12, 19)

    def items(self, data):
        hooks, _ = load_hooks([self.settings], self.dir)
        return {i.hook_id: i for i in mel.check(data, hooks, today=self.today)}

    def test_required_hook_that_is_out_is_no_go(self):
        data = {"required": ["PreToolUse/closed_guard.py", "PreToolUse/gone_guard.py", "Stop/removed.py"], "deferred": []}
        items = self.items(data)
        self.assertEqual(items["PreToolUse/closed_guard.py"].status, mel.OK)
        self.assertEqual(items["PreToolUse/gone_guard.py"].status, mel.NO_GO)
        self.assertIn("file not found", items["PreToolUse/gone_guard.py"].problem)
        self.assertEqual(items["Stop/removed.py"].status, mel.NO_GO)
        self.assertIn("not registered", items["Stop/removed.py"].problem)

    def test_deferral_holds_until_its_date_and_then_lapses(self):
        data = {"required": ["PreToolUse/gone_guard.py"], "deferred": []}
        mel.defer(data, "PreToolUse/gone_guard.py", "2026-12-19", "approve Bash calls by hand", today=self.today)
        item = self.items(data)["PreToolUse/gone_guard.py"]
        self.assertEqual((item.status, item.until, item.procedure),
                         (mel.DEFERRED, "2026-12-19", "approve Bash calls by hand"))
        with self.assertRaises(ValueError):
            mel.defer(data, "PreToolUse/gone_guard.py", "2026-12-18", "x", today=self.today)
        data["deferred"][0]["until"] = "2026-12-18"
        lapsed = self.items(data)["PreToolUse/gone_guard.py"]
        self.assertEqual(lapsed.status, mel.NO_GO)
        self.assertIn("deferral ended 2026-12-18", lapsed.problem)

    def test_init_preflight_defer_clear_from_the_command_line(self):
        code, out, _ = run_cli("init", *self.base)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.mel.read_text())["required"],
                         ["PreToolUse/closed_guard.py", "PreToolUse/gone_guard.py"])
        code, _, err = run_cli("init", *self.base)
        self.assertEqual(code, 1)
        self.assertIn("--force", err)

        code, out, _ = run_cli("preflight", *self.base, "--lang", "en")
        self.assertEqual(code, 1)
        self.assertIn("NO-GO  PreToolUse/gone_guard.py", out)
        self.assertNotIn("closed_guard", out)

        code, _, err = run_cli("preflight", *self.base, "--hook", "UserPromptSubmit", "--enforce", "--lang", "en")
        self.assertEqual(code, 2)
        self.assertIn("gone_guard.py", err)

        far = "2999-01-01"
        code, _, _ = run_cli("defer", "PreToolUse/gone_guard.py", "--until", far, "--procedure",
                             "approve Bash calls by hand", "--project", str(self.dir), "--mel", str(self.mel))
        self.assertEqual(code, 0)
        code, out, _ = run_cli("preflight", *self.base, "--hook", "SessionStart", "--enforce", "--lang", "en")
        self.assertEqual(code, 0)
        shown = json.loads(out)
        self.assertIn(f"deferred until {far}", shown["systemMessage"])
        self.assertIn("approve Bash calls by hand", shown["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(shown["hookSpecificOutput"]["hookEventName"], "SessionStart")

        code, _, _ = run_cli("clear", "PreToolUse/gone_guard.py", "--project", str(self.dir), "--mel", str(self.mel))
        self.assertEqual(code, 0)
        code, _, _ = run_cli("preflight", *self.base)
        self.assertEqual(code, 1)

    def test_preflight_is_quiet_as_a_hook_when_everything_is_in_place(self):
        mel.save(self.mel, {"version": 1, "required": ["PreToolUse/closed_guard.py"], "deferred": []})
        code, out, err = run_cli("preflight", *self.base, "--hook", "SessionStart")
        self.assertEqual((code, out, err), (0, "", ""))

    def test_enforced_preflight_fails_closed_when_its_own_list_is_unreadable(self):
        for broken in ("{ this is not json", '{"required": "PreToolUse/closed_guard.py"}', '{"deferred": [1]}'):
            self.mel.write_text(broken, encoding="utf-8")
            code, _, err = run_cli("preflight", *self.base, "--enforce")
            self.assertEqual(code, 2, broken)
            self.assertIn("could not run", err)
            self.assertEqual(run_cli("preflight", *self.base)[0], 1, broken)

    def test_no_list_is_not_reported_as_a_clean_list(self):
        for hook_mode in ([], ["--hook", "UserPromptSubmit"]):
            code, out, err = run_cli("preflight", *self.base, *hook_mode, "--enforce", "--lang", "en")
            self.assertEqual(code, 2)
            self.assertIn("no list of required hooks", err)
        code, out, _ = run_cli("preflight", *self.base, "--hook", "SessionStart", "--lang", "en")
        self.assertEqual(code, 0)
        self.assertIn("no list of required hooks", json.loads(out)["systemMessage"])
        mel.save(self.mel, {"version": 1, "required": [], "deferred": []})
        self.assertEqual(run_cli("preflight", *self.base, "--enforce")[0], 2)

    def test_defer_rejects_bad_dates_and_unknown_hooks(self):
        mel.save(self.mel, {"version": 1, "required": ["PreToolUse/gone_guard.py"], "deferred": []})
        tail = ["--project", str(self.dir), "--mel", str(self.mel)]
        self.assertEqual(run_cli("defer", "PreToolUse/gone_guard.py", "--until", "next week",
                                 "--procedure", "x", *tail)[0], 1)
        self.assertEqual(run_cli("defer", "PreToolUse/gone_guard.py", "--until", "2000-01-01",
                                 "--procedure", "x", *tail)[0], 1)
        self.assertEqual(run_cli("defer", "Stop/unknown.py", "--until", "2999-01-01",
                                 "--procedure", "x", *tail)[0], 1)


if __name__ == "__main__":
    unittest.main()
