# hookmel

Claude Code 훅이 고장 났을 때 어떻게 되는지 보여 주는 도구입니다.

훅은 Claude Code가 명령을 실행하거나 파일을 고치기 직전에 먼저 도는 검사 프로그램입니다. 그런데 이 검사는 훅이 제대로 돌 때만 됩니다. 스크립트 파일이 없어졌거나 훅이 죽었거나 시간이 초과됐거나 입력을 읽지 못하면 Claude Code는 기본으로 그 동작을 그대로 실행합니다. 대화 기록에 「hook failed」 알림이 뜰 때도 있지만 훅이 자기 오류를 삼키면 아무것도 뜨지 않습니다.

제가 쓰는 훅은 어떤지 직접 재 봤습니다. 검사 훅 12개에 깨진 JSON을 넣었더니 12개가 모두 통과시켰습니다. 그중 11개는 아무 말도 없었습니다. 그래서 이 도구를 만들었습니다.

`hookmel`은 설정 파일을 읽어 어느 훅이 그런 상태인지 보여 줍니다. 알고도 그대로 둘 훅은 기한과 함께 적어 둘 수 있습니다.

[English](README.md)

```text
$ hookmel audit --settings examples/settings.json --probe --lang ko

훅                           대상  파일  훅이 죽으면  malformed  empty
---------------------------  ----  ----  -----------  ---------  ------
PreToolUse/closed_guard.py   Bash  정상  그대로 실행  BLOCKS     BLOCKS
PreToolUse/silent_guard.py   Bash  정상  그대로 실행  SILENT     SILENT
PreToolUse/warn_guard.py     Bash  정상  그대로 실행  WARNS      WARNS
PreToolUse/exit1_guard.sh    Bash  정상  그대로 실행  NOTICE     NOTICE
PreToolUse/exit1_guard.sh#2  Bash  정상  막음         BLOCKS     BLOCKS
Stop/exit1_guard.sh          *     정상  그대로 실행  NOTICE     NOTICE

동작을 막을 수 있는 자리에 있는 훅: 6개. 입력을 읽지 못할 때 아무 말 없이 통과시키는 훅: 1개.
```

위 여섯 개는 제가 실제로 쓰는 훅이 아니라 [`tests/fixtures/hooks`](tests/fixtures/hooks)에 넣어 둔 견본입니다. 저장소를 받아 같은 명령을 돌리면 같은 표가 나옵니다.

## 무엇을 잡나

Claude Code에는 이 문제를 위한 설정이 있습니다. 2.1.295판부터 훅에 `"onFailure": "block"`을 넣으면 훅이 죽거나 시간이 초과되거나 스크립트가 없을 때 동작을 막습니다. 자세한 내용은 [공식 문서](https://code.claude.com/docs/en/hooks#block-the-action-when-a-hook-fails)에 있습니다.

그래도 못 막는 경우가 두 가지 남습니다. 둘 다 같은 문서에 적혀 있습니다.

1. **훅이 자기 오류를 삼키는 경우.** 코드를 `try`로 감싸 두고 입력을 읽지 못하면 종료 코드 0으로 끝내는 훅이 있습니다. Claude Code가 보기에는 성공이라 `onFailure`가 걸리지 않습니다. 위 표의 `SILENT` 줄입니다. 문제가 생길 때마다 막으면 일을 못 하니까 일부러 이렇게 짜기도 합니다.
2. **작업이 끝날 때 도는 훅.** `Stop`, `SubagentStop`, `TaskCompleted`, `TeammateIdle` 훅과 백그라운드 훅에는 `onFailure`가 듣지 않습니다.

고장 났을 때 통과시키는 쪽이 맞을 때도 많습니다. 제 훅도 아직 대부분 그렇게 돕니다. 다만 어느 훅이 그런지는 알고 쓰고 싶었습니다.

## 설치

파이썬 3.9 이상이면 됩니다. 딸려 오는 패키지는 없습니다.

```bash
uvx --from git+https://github.com/altovv/hookmel hookmel audit
```

저장소를 받아서 바로 돌려도 됩니다.

```bash
git clone https://github.com/altovv/hookmel && cd hookmel
PYTHONPATH=src python3 -m hookmel audit
```

PyPI에는 아직 올리지 않았습니다.

## 점검하기

```bash
hookmel audit            # 설정만 읽고 아무것도 실행하지 않음
hookmel audit --probe    # 훅마다 읽을 수 없는 입력을 넣어 실제로 돌려 봄
```

`--probe` 없이는 읽기만 합니다. `~/.claude/settings.json`, `.claude/settings.json`, `.claude/settings.local.json`에 등록된 훅을 모두 보여 주고 명령에 필요한 파일이 있는지 확인합니다. 죽었을 때 동작을 그대로 통과시킬 훅이 어느 것인지도 알려 줍니다.

`--probe`를 붙이면 **훅 명령을 실제로 실행합니다.** 훅마다 두 번씩 돌립니다. 한 번은 중간에 잘린 JSON을 넣고 한 번은 빈 입력을 넣습니다. 종료 코드와 출력은 Claude Code가 읽는 방식대로 읽습니다. 기본으로는 `PreToolUse`, `PermissionRequest`, `UserPromptSubmit`, `Stop`, `SubagentStop` 훅만 돌립니다. `WorktreeCreate`나 `PreCompact`처럼 돌리면 실제 작업을 할 수 있는 훅은 `--probe-event 이름`이나 `--probe-event all`로 골랐을 때만 돌립니다.

| 판정 | 동작은 어떻게 됐나 | 누가 아나 |
|---|---|---|
| `BLOCKS` | 막힘 | 사용자와 Claude |
| `ASKS` | 사용자의 답을 기다림 | 사용자 |
| `WARNS` | 실행됨 | 사용자(`systemMessage`) 또는 Claude(프롬프트에 붙는 문맥) |
| `NOTICE` | 실행됨 | 대화 기록에 「hook failed」 알림 |
| `SILENT` | 실행됨 | 아무도 모름 |
| `?` | 알 수 없음 | 기다리는 시간 안에 훅이 끝나지 않음. `--timeout`을 늘립니다 |

`PermissionRequest` 훅이 결정을 내지 않으면 평소의 권한 확인 창이 뜨므로 `ASKS`로 나옵니다.

옵션이 몇 가지 더 있습니다.

- `--probe-missing`: 스크립트 경로를 없는 곳으로 바꿔서도 돌려 봅니다. 같은 고장인데 명령을 어떻게 적었느냐에 따라 결과가 반대로 나옵니다. `PreToolUse`에서 `python3 guard.py`는 종료 코드 2로 끝나서 Claude Code가 차단으로 읽습니다. `./guard.sh`는 127로 끝나서 막지 않는 오류로 읽습니다. `Stop`처럼 작업이 끝날 때 도는 훅에서는 Claude Code가 「파일 없음」 오류 문구를 알아보고 둘 다 통과시킵니다.
- `--only 글자`, `--skip 글자`: 훅 이름이나 명령에 그 글자가 든 것만 고르거나 뺍니다.
- `--format json`, `--format md`: 스크립트에서 쓰거나 이슈에 붙일 때 씁니다.
- `--strict`: 실행할 수 없는 훅이나 `SILENT` 훅이 있으면 종료 코드 1로 끝납니다. 자동 검사에 씁니다.
- `--lang ko`: 한국어로 출력합니다. 기본값은 `LANG` 환경 변수를 따릅니다.

`--probe`를 쓰기 전에 알아 둘 것이 있습니다. 설정에 등록된 명령에 읽을 수 없는 입력을 넣어 그대로 실행합니다. `~/.claude/settings.json`에 있는 명령도 포함됩니다. 부를 때마다 메신저에 알림을 보내거나 기록을 남기거나 파일을 바꾸는 훅은 이때도 똑같이 할 수 있습니다. hookmel은 훅의 환경 변수에 `HOOKMEL_PROBE`를 넣어 줍니다. 훅이나 훅을 감싸는 스크립트가 이 값을 보고 조용히 넘어가게 만들면 됩니다. 시험이 끝나면 훅이 띄워 둔 프로세스도 함께 끕니다. 믿을 수 있는 설정에만 쓰세요.

저도 겪었습니다. 제 훅에 `--probe-missing`을 돌렸더니 차단 기록에 가짜 기록이 20줄 남았습니다. 훅을 감싸는 스크립트가 `HOOKMEL_PROBE`를 확인하지 않아서였습니다.

## 필수 훅 목록

이 기능은 항공사에서 따왔습니다. 항공사는 기종마다 최소 장비 목록을 둡니다. 어떤 장비가 고장 난 채로 며칠까지 출발해도 되는지, 그동안 승무원이 무엇을 대신 하는지 적은 문서입니다. 목록에 없는 장비가 고장 났거나 기한이 지났으면 출발하지 않습니다. 고장 난 채로 두는 장비에는 조종실에 "작동 안 함" 표지를 붙여 잊지 않게 합니다.

hookmel은 훅에도 이런 목록을 둡니다. 파일은 `~/.claude/hookmel.json` 또는 `.claude/hookmel.json`입니다.

```bash
hookmel init                 # 동작을 막을 수 있는 자리의 훅을 모두 필수로 올림
hookmel preflight            # 필수 훅이 제자리에 있는지 확인
```

`preflight`는 훅을 실행하지 않아서 금방 끝납니다. 필수 훅이 설정에서 빠졌거나 명령에 필요한 파일이 없거나 프로그램을 찾을 수 없으면 고장으로 칩니다.

```text
$ hookmel preflight --lang ko
작동 안 함, 출발 불가  PreToolUse/gone_guard.py: file not found: /Users/me/.claude/hooks/gone_guard.py
```

그래도 일을 계속하려면 언제까지 그렇게 할지, 그동안 무엇을 대신 할지 적습니다.

```bash
hookmel defer PreToolUse/gone_guard.py --until 2027-01-10 \
  --procedure "Bash 명령은 직접 승인한다" --reason "검사 스크립트를 다시 쓰는 중"
```

```text
$ hookmel preflight --lang ko
작동 안 함, 2027-01-10까지 유예  PreToolUse/gone_guard.py: file not found: ... 그동안: Bash 명령은 직접 승인한다
```

기한이 지나면 다시 「출발 불가」가 됩니다. `hookmel clear PreToolUse/gone_guard.py`로 유예를 지웁니다.

### 훅으로 걸어 두기

[`examples/preflight-hooks.json`](examples/preflight-hooks.json)은 `preflight`를 두 곳에 겁니다.

- `SessionStart`: 고장 난 필수 훅이 있으면 사용자에게 보여 주고 Claude의 문맥에도 넣습니다. 모두 제자리에 있으면 아무것도 출력하지 않습니다. `SessionStart` 훅은 세션을 막을 수 없습니다.
- `UserPromptSubmit`에 `--enforce`: 유예 없이 고장 난 필수 훅이 있으면 종료 코드 2로 끝나 프롬프트를 막습니다. 훅을 고치거나 유예를 적으면 풀립니다.

`--enforce`를 붙인 `preflight`는 대조할 것이 없을 때도 종료 코드 2로 끝납니다. 목록 파일이 없거나 비었거나 읽을 수 없는 경우입니다.

`hookmel.json`은 Claude가 고칠 수 없게 해 두세요. 그 파일을 못 고치게 하는 권한 규칙을 걸면 에이전트가 자기를 검사하는 훅을 스스로 유예하지 못합니다.

## 판정 방식

[`src/hookmel/rules.py`](src/hookmel/rules.py)는 [공식 훅 문서](https://code.claude.com/docs/en/hooks)(2026-12-19에 읽음)를 코드로 옮긴 파일입니다. 어떤 훅이 동작을 막을 수 있는지, 종료 코드마다 무슨 뜻인지, 표준출력을 언제 JSON으로 읽는지, `onFailure`가 어디에 듣는지가 들어 있습니다. [`tests/test_hookmel.py`](tests/test_hookmel.py)에 규칙마다 시험이 하나씩 있습니다. Claude Code가 규칙을 바꾸면 `rules.py`를 고치면 됩니다.

hookmel은 훅의 종료 코드와 출력을 보고 Claude Code가 어떻게 할지 예측합니다. Claude Code를 실제로 돌리지는 않습니다.

문서를 보고 옮긴 규칙이라 2026-12-19에 실제 Claude Code(2.1.346, 맥)와도 대조했습니다. `PreToolUse`, `UserPromptSubmit`, `Stop`에서 시나리오 25개를 돌렸고 예측이 모두 맞았습니다. 결과 표와 다루지 않은 범위는 [`docs/live-check.md`](docs/live-check.md)에 있습니다. 직접 대조해 보려면 [`tests/live/live_check.py`](tests/live/live_check.py)를 돌리면 됩니다. 훅이 낸 JSON의 형식은 `hookSpecificOutput`에 훅 종류 이름이 맞게 들었는지 하나만 검사합니다. 그 밖의 형식 오류는 놓치고 맞는 출력으로 읽을 수 있습니다.

## 하지 않는 것

- `command` 종류 훅만 돌려 봅니다. `http`, `mcp_tool`, `prompt`, `agent` 훅은 목록에만 올립니다.
- 플러그인이나 관리자 설정이 등록한 훅은 읽지 않습니다.
- 시간 초과를 일부러 일으키지 않습니다. 훅마다 기본 10초를 기다리고 그때까지 안 끝나면 `?`로 표시합니다. 훅에 적힌 `timeout`이 그보다 짧으면 시간 초과로 읽습니다.
- 셸이 있어야 읽을 수 있는 명령(`if`, 파이프, `&&`, 리다이렉트, `sh -c "..."`)은 파일 칸에 `?`로 나옵니다. 필요한 파일은 확인하지 않습니다. `--probe`에서는 적힌 그대로 돌립니다.
- 셸 형태 훅은 맥과 리눅스의 Claude Code처럼 `sh -c`로 돌립니다. 윈도우에서는 아직 시험해 보지 못했습니다.
- 표준출력에 JSON이 여러 줄 나오는 경우의 규칙은 넣지 않았습니다. 그런 출력은 읽기 실패로 보고합니다.
- 실제 Claude Code와 대조한 것은 `PreToolUse`, `UserPromptSubmit`, `Stop`입니다. 나머지 훅은 제가 문서만 보고 규칙을 옮겼습니다.

## 개발

```bash
python3 -m unittest discover -s tests -v
```

Anthropic과 관계없는 개인 프로젝트입니다. MIT 라이선스.
