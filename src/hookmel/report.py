"""Turn audit rows into a table people can read."""
from __future__ import annotations

import json
import unicodedata

from . import mel
from .rules import BLOCKS, NOTICE, ONFAILURE_NO_EFFECT, SILENT, UNKNOWN, blocks_on_crash, can_gate

TEXT = {
    "en": {
        "hook": "HOOK", "event": "MATCHER", "onfail": "IF IT CRASHES", "state": "FILES",
        "open": "action runs", "closed": "action blocked", "na": "-",
        "ok": "ok", "broken": "BROKEN", "unread": "not checked",
        "legend": "BLOCKS the action is stopped | ASKS you are asked | WARNS it runs, you are told | "
                  "NOTICE it runs under a \"hook failed\" notice | SILENT it runs, nobody is told | "
                  "- not probed",
        "summary": "Hooks on events that can stop an action: {gate}. Silent when they cannot read their input: {silent}.",
        "summary_static": "Hooks on events that can stop an action: {gate}. Still let it run if they crash or time out: {open}. "
                          "Add --probe to see what each does when it cannot read its input.",
        "findings": "What to look at",
        "none": "Nothing to fix.",
        "f_broken": "{id}: cannot run ({problem}).",
        "f_silent": "These exit 0 without a word when they cannot read their input, so the action runs and "
                    "nobody is told: {ids}. Make each exit 2, or print {{\"systemMessage\": \"...\"}}.",
        "f_notice": "These end with a non-blocking error when they cannot read their input, so the action runs "
                    "under a notice: {ids}.",
        "f_crash_fixable": "If one of these crashes or times out, the action still runs: {ids}. "
                           "Add \"onFailure\": \"block\" to each (Claude Code 2.1.295 or later).",
        "f_crash_noeffect": "onFailure has no effect on Stop, SubagentStop, TaskCompleted and TeammateIdle hooks, "
                            "so only the script itself can fail closed: {ids}.",
        "f_unknown": "These were still running when the probe gave up, so there is no verdict: {ids}. "
                     "Raise --timeout.",
        "mel_missing": "hookmel: no list of required hooks at {path}. Run `hookmel init`.",
        "f_missing_blocks": "If the script file goes missing, these block every matching action, and it looks "
                            "like a normal block: {ids}.",
        "f_missing_open": "If the script file goes missing, these let the action run: {ids}.",
        "f_unparsed": "{id}: command uses shell syntax hookmel does not parse, so its files were not checked.",
        "f_other": "{n} hooks of type http, mcp_tool, prompt or agent were listed but not probed.",
        "mel_ok": "hookmel: all {n} required hooks are in place.",
        "mel_nogo": "INOP, NO-GO  {id}: {problem}",
        "mel_def": "INOP, deferred until {until}  {id}: {problem}. Meanwhile: {procedure}",
        "mel_empty": "hookmel: no required hooks listed yet. Run `hookmel init`.",
        "probes_note": "--probe ran these hook commands with input they cannot read.",
    },
    "ko": {
        "hook": "훅", "event": "대상", "onfail": "훅이 죽으면", "state": "파일",
        "open": "그대로 실행", "closed": "막음", "na": "-",
        "ok": "정상", "broken": "고장", "unread": "확인 안 함",
        "legend": "BLOCKS 막는다 | ASKS 사람에게 묻는다 | WARNS 통과시키고 알린다 | "
                  "NOTICE 통과시키고 「hook failed」 알림만 뜬다 | SILENT 통과시키고 아무도 모른다 | "
                  "- 돌려 보지 않음",
        "summary": "동작을 막을 수 있는 자리에 있는 훅: {gate}개. 입력을 읽지 못할 때 아무 말 없이 통과시키는 훅: {silent}개.",
        "summary_static": "동작을 막을 수 있는 자리에 있는 훅: {gate}개. 훅이 죽거나 시간이 초과돼도 그대로 통과시키는 훅: {open}개. "
                          "--probe 를 붙이면 입력을 읽지 못할 때의 동작도 봅니다.",
        "findings": "볼 것",
        "none": "고칠 것이 없습니다.",
        "f_broken": "{id}: 실행할 수 없습니다({problem}).",
        "f_silent": "아래 훅은 입력을 읽지 못하면 종료 코드 0으로 조용히 끝나서, 동작이 실행되고 아무도 모릅니다: "
                    "{ids}. 종료 코드 2로 끝내거나 {{\"systemMessage\": \"...\"}} 를 출력하게 하세요.",
        "f_notice": "아래 훅은 입력을 읽지 못하면 막지 않는 오류로 끝나서, 알림만 뜨고 동작은 실행됩니다: {ids}.",
        "f_crash_fixable": "아래 훅은 죽거나 시간이 초과돼도 동작이 그대로 실행됩니다: {ids}. "
                           "각각 \"onFailure\": \"block\" 을 넣으면 막습니다(Claude Code 2.1.295 이상).",
        "f_crash_noeffect": "Stop·SubagentStop·TaskCompleted·TeammateIdle 훅에는 onFailure 가 "
                            "듣지 않습니다. 스크립트가 직접 막아야 합니다: {ids}.",
        "f_unknown": "아래 훅은 기다리는 시간 안에 끝나지 않아 판정하지 못했습니다: {ids}. --timeout 을 늘리세요.",
        "mel_missing": "hookmel: 필수 훅 목록이 {path} 에 없습니다. `hookmel init` 을 먼저 돌리세요.",
        "f_missing_blocks": "스크립트 파일이 없어지면 아래 훅은 해당 동작을 전부 막고, 평소의 차단과 구분되지 "
                            "않습니다: {ids}.",
        "f_missing_open": "스크립트 파일이 없어지면 아래 훅은 동작을 그대로 통과시킵니다: {ids}.",
        "f_unparsed": "{id}: hookmel 이 읽지 못하는 셸 문법이라 파일을 확인하지 못했습니다.",
        "f_other": "http·mcp_tool·prompt·agent 종류 훅 {n}개는 목록에만 올리고 돌려 보지 않았습니다.",
        "mel_ok": "hookmel: 필수 훅 {n}개가 모두 제자리에 있습니다.",
        "mel_nogo": "작동 안 함, 출발 불가  {id}: {problem}",
        "mel_def": "작동 안 함, {until}까지 유예  {id}: {problem}. 그동안: {procedure}",
        "mel_empty": "hookmel: 필수 훅 목록이 비어 있습니다. `hookmel init` 을 먼저 돌리세요.",
        "probes_note": "--probe 는 위 훅 명령을 읽을 수 없는 입력으로 실제 실행했습니다.",
    },
}


def crash_policy(row, t):
    hook = row["hook"]
    if hook.kind != "command":
        return t["unread"]
    if not can_gate(hook.event, hook.is_async):
        return t["na"]
    if blocks_on_crash(hook.event, hook.on_failure, hook.is_async):
        return t["closed"]
    return t["open"]


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def cells(rows, probes, lang="en"):
    """Header and one list of cell texts per hook."""
    t = TEXT[lang]
    lines = [[t["hook"], t["event"], t["state"], t["onfail"]] + list(probes)]
    for row in rows:
        hook = row["hook"]
        if hook.kind != "command":
            state = t["unread"]
        elif hook.unparsed:
            state = "?"
        else:
            state = t["broken"] if hook.broken else t["ok"]
        matcher = hook.matcher or "*"
        if len(matcher) > 24:
            matcher = matcher[:23] + "\u2026"
        line = [hook.hook_id, matcher, state, crash_policy(row, t)]
        for probe in probes:
            result = row["probes"].get(probe)
            line.append(result.outcome.verdict if result else "-")
        lines.append(line)
    return lines


def table(rows, probes, lang="en") -> str:
    lines = cells(rows, probes, lang)
    widths = [max(_width(line[i]) for line in lines) for i in range(len(lines[0]))]
    out = []
    for index, line in enumerate(lines):
        out.append("  ".join(_pad(cell, widths[i]) for i, cell in enumerate(line)).rstrip())
        if index == 0:
            out.append("  ".join("-" * w for w in widths))
    return "\n".join(out)


def findings(rows, lang="en"):
    t = TEXT[lang]
    out = []
    others = 0
    crash_fixable, crash_noeffect, missing_blocks, missing_open = [], [], [], []
    silent, noticed, unknown = [], [], []
    for row in rows:
        hook = row["hook"]
        if hook.kind != "command":
            others += 1
            continue
        if not can_gate(hook.event, hook.is_async):
            continue
        if hook.unparsed:
            out.append(t["f_unparsed"].format(id=hook.hook_id))
        if hook.broken:
            out.append(t["f_broken"].format(id=hook.hook_id, problem=mel.problem_with(hook)))
        if not blocks_on_crash(hook.event, hook.on_failure, hook.is_async):
            (crash_noeffect if hook.event in ONFAILURE_NO_EFFECT else crash_fixable).append(hook.hook_id)
        verdicts = set()
        for name, result in row["probes"].items():
            if name == "missing":
                (missing_blocks if result.outcome.verdict == BLOCKS else missing_open).append(hook.hook_id)
                continue
            verdicts.add(result.outcome.verdict)
        if SILENT in verdicts:
            silent.append(hook.hook_id)
        elif NOTICE in verdicts:
            noticed.append(hook.hook_id)
        if UNKNOWN in verdicts:
            unknown.append(hook.hook_id)
    for key, ids in (("f_silent", silent), ("f_notice", noticed), ("f_unknown", unknown),
                     ("f_crash_fixable", crash_fixable), ("f_crash_noeffect", crash_noeffect),
                     ("f_missing_open", missing_open), ("f_missing_blocks", missing_blocks)):
        if ids:
            out.append(t[key].format(ids=", ".join(ids)))
    if others:
        out.append(t["f_other"].format(n=others))
    return out


def render(rows, notes, probes, lang="en", fmt="text") -> str:
    t = TEXT[lang]
    gate = [r for r in rows if r["hook"].kind == "command" and can_gate(r["hook"].event, r["hook"].is_async)]
    probed = [p for p in probes if p != "missing"]
    silent = sum(1 for r in gate if any(r["probes"].get(p) and r["probes"][p].outcome.verdict == SILENT for p in probed))
    still_open = sum(1 for r in gate if not blocks_on_crash(r["hook"].event, r["hook"].on_failure, r["hook"].is_async))
    if fmt == "json":
        return json.dumps({
            "summary": {"gate_hooks": len(gate), "silent": silent if probes else None, "fail_open_on_crash": still_open},
            "notes": notes,
            "hooks": [as_dict(r) for r in rows],
        }, indent=2, ensure_ascii=False)
    summary = (t["summary"].format(gate=len(gate), silent=silent) if probes
               else t["summary_static"].format(gate=len(gate), open=still_open))
    found = findings(rows, lang)
    if fmt == "md":
        grid = cells(rows, probes, lang)
        lines = ["| " + " | ".join(grid[0]) + " |", "|" + "---|" * len(grid[0])]
        lines += ["| " + " | ".join(c.replace("|", "\\|") for c in line) + " |" for line in grid[1:]]
        body = "\n".join(lines)
        extra = "\n".join(f"- {f}" for f in found) or t["none"]
        return f"{summary}\n\n{body}\n\n{t['legend']}\n\n**{t['findings']}**\n\n{extra}\n"
    parts = [table(rows, probes, lang), "", t["legend"], "", summary, ""]
    parts += [f"! {note}" for note in notes]
    parts.append(t["findings"] + ":")
    parts += [f"  - {f}" for f in found] or [f"  {t['none']}"]
    if probes:
        parts += ["", t["probes_note"]]
    return "\n".join(parts)


def as_dict(row) -> dict:
    hook = row["hook"]
    return {
        "id": hook.hook_id, "event": hook.event, "matcher": hook.matcher, "type": hook.kind,
        "source": hook.source, "command": hook.command, "args": hook.args,
        "onFailure": hook.on_failure, "async": hook.is_async, "timeout": hook.timeout,
        "can_stop_action": can_gate(hook.event, hook.is_async),
        "blocks_on_crash": blocks_on_crash(hook.event, hook.on_failure, hook.is_async),
        "broken": hook.broken, "problem": mel.problem_with(hook), "unparsed": hook.unparsed,
        "probes": {
            name: {"verdict": r.outcome.verdict, "why": r.outcome.why, "exit_code": r.exit_code,
                   "stdout_bytes": r.stdout_bytes, "stderr_bytes": r.stderr_bytes}
            for name, r in row["probes"].items()
        },
    }


def placard(items, lang="en"):
    """One line per required hook that is out of service."""
    t = TEXT[lang]
    lines = []
    for item in items:
        if item.status == mel.NO_GO:
            lines.append(t["mel_nogo"].format(id=item.hook_id, problem=item.problem))
        elif item.status == mel.DEFERRED:
            lines.append(t["mel_def"].format(id=item.hook_id, problem=item.problem, until=item.until,
                                             procedure=item.procedure or "-"))
    return lines
