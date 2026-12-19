"""Read Claude Code settings files and list the hooks they register."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

SCRIPT_SUFFIXES = (".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".ps1")
INTERPRETERS = {"python", "python3", "node", "bash", "sh", "zsh", "ruby", "perl", "deno", "bun", "php", "pwsh", "uv", "npx"}
SHELL_OPERATORS = re.compile(r"(\|\||&&|[|;<>`]|\$\()")
SHELL_KEYWORDS = ("if", "for", "while", "until", "case", "[", "[[", "test", "{", "(", "cd", "exec", "eval", "source", ".")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


@dataclass
class Hook:
    source: str            # settings file this entry came from
    event: str
    matcher: str
    kind: str              # command | http | mcp_tool | prompt | agent
    command: str = ""
    args: list | None = None
    timeout: float | None = None
    is_async: bool = False
    on_failure: str | None = None
    name: str = ""
    hook_id: str = ""
    program: str = ""                                # first word, expanded
    scripts: list = field(default_factory=list)      # script paths found in the command
    missing: list = field(default_factory=list)      # of those, the ones that do not exist
    not_executable: list = field(default_factory=list)
    program_missing: bool = False
    uses_shell_syntax: bool = False
    unparsed: bool = False

    @property
    def exec_form(self) -> bool:
        return self.args is not None

    @property
    def broken(self) -> bool:
        return bool(self.missing or self.not_executable or self.program_missing)


def default_settings_files(project: Path, home: Path | None = None) -> list:
    home = home or Path.home()
    return [
        home / ".claude" / "settings.json",
        project / ".claude" / "settings.json",
        project / ".claude" / "settings.local.json",
    ]


def expand(text: str, project: Path, env: dict | None = None) -> str:
    """Expand ~, $VARS and Claude Code's ${CLAUDE_PROJECT_DIR} placeholder."""
    env = dict(os.environ if env is None else env)
    env["CLAUDE_PROJECT_DIR"] = str(project)

    def sub(match):
        key = match.group(1) or match.group(3)
        if env.get(key):
            return env[key]
        if match.group(2) is not None:
            return match.group(2)  # ${NAME:-default}
        return match.group(0)

    text = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)", sub, text)
    if text.startswith("~"):
        text = str(Path(text).expanduser())
    return text


def _looks_like_path(word: str) -> bool:
    if word.startswith("-") or "=" in word.split("/")[0]:
        return False
    return word.lower().endswith(SCRIPT_SUFFIXES) or word.startswith(("/", "./", "../", "~"))


def _inspect(hook: Hook, project: Path) -> None:
    """Fill in the static facts: which files the command needs and whether they exist."""
    if hook.exec_form:
        words = [hook.command] + [str(a) for a in hook.args]
    else:
        hook.uses_shell_syntax = bool(SHELL_OPERATORS.search(hook.command))
        try:
            words = shlex.split(hook.command)
        except ValueError:
            hook.unparsed = True
            words = hook.command.split()
    words = [expand(w, project) for w in words]
    # Leading NAME=value words set the environment; the program comes after.
    while words and ENV_ASSIGNMENT.match(words[0]):
        words.pop(0)
    if not words:
        hook.unparsed = True
        return
    hook.program = words[0]

    def resolve(word: str) -> Path:
        path = Path(word)
        return path if path.is_absolute() else project / path

    # Pipes, `&&`, redirects, `if` and `sh -c "..."` need a real shell to read.
    # hookmel does not guess: such commands are marked unparsed and not checked.
    inline = Path(words[0]).name in ("sh", "bash", "zsh", "dash") and "-c" in words[1:3]
    if hook.uses_shell_syntax or inline or words[0] in SHELL_KEYWORDS:
        hook.unparsed = True
        return

    program = words[0]
    if "$" in program:
        # A placeholder hookmel cannot resolve, such as ${CLAUDE_PLUGIN_ROOT}.
        hook.unparsed = True
        return
    if "/" in program:
        target = resolve(program)
        if not target.exists():
            hook.missing.append(str(target))
        elif target.is_file() and not os.access(target, os.X_OK):
            hook.not_executable.append(str(target))
        if program.lower().endswith(SCRIPT_SUFFIXES):
            hook.scripts.append(str(target))
    elif shutil.which(program) is None:
        hook.program_missing = True

    for word in words[1:]:
        if "$" in word and word.lower().endswith(SCRIPT_SUFFIXES):
            hook.unparsed = True  # a script path hookmel could not resolve
            continue
        if not _looks_like_path(word) or "$" in word:
            continue
        target = resolve(word)
        # Only script-looking arguments count; a data path may not exist yet.
        if word.lower().endswith(SCRIPT_SUFFIXES):
            hook.scripts.append(str(target))
            if not target.exists():
                hook.missing.append(str(target))


def _name_for(hook: Hook) -> str:
    """A short stable name: the last script in the command, else the program."""
    if hook.kind != "command":
        return hook.kind
    if hook.scripts:
        return Path(hook.scripts[-1]).name
    if hook.unparsed:
        # Not checked, but a script name still makes a better label than the command.
        found = re.findall(r"[\w.\-]+(?:%s)\b" % "|".join(re.escape(x) for x in SCRIPT_SUFFIXES), hook.command)
        if found:
            return found[-1]
    if hook.program and not hook.unparsed:
        base = Path(hook.program).name
        if base not in INTERPRETERS:
            return base
    text = " ".join(hook.command.split())
    return text[:40] + ("..." if len(text) > 40 else "")


def load_hooks(files, project: Path):
    """Return (hooks, notes). Missing files are skipped; bad JSON is reported."""
    hooks, notes, seen = [], [], {}
    for file in files:
        file = Path(file)
        if not file.exists():
            continue
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            notes.append(f"could not read {file}: {err}")
            continue
        if not isinstance(data, dict):
            notes.append(f"{file} is not a JSON object")
            continue
        if data.get("disableAllHooks") is True:
            notes.append(f"{file} sets disableAllHooks: true, so none of these hooks run")
        table = data.get("hooks")
        if not isinstance(table, dict):
            continue
        for event, groups in table.items():
            if not isinstance(groups, list):
                continue
            for group in groups:
                if not isinstance(group, dict):
                    continue
                matcher = str(group.get("matcher") or "")
                for entry in group.get("hooks") or []:
                    if not isinstance(entry, dict):
                        continue
                    args = entry.get("args")
                    hook = Hook(
                        source=str(file), event=str(event), matcher=matcher,
                        kind=str(entry.get("type") or "command"),
                        command=str(entry.get("command") or ""),
                        args=list(args) if isinstance(args, list) else None,
                        timeout=entry.get("timeout") if isinstance(entry.get("timeout"), (int, float)) else None,
                        is_async=bool(entry.get("async") or entry.get("asyncRewake")),
                        on_failure=entry.get("onFailure") if isinstance(entry.get("onFailure"), str) else None,
                    )
                    if hook.kind == "command":
                        _inspect(hook, project)
                    hook.name = _name_for(hook)
                    base = f"{hook.event}/{hook.name}"
                    seen[base] = seen.get(base, 0) + 1
                    hook.hook_id = base if seen[base] == 1 else f"{base}#{seen[base]}"
                    hooks.append(hook)
    return hooks, notes
