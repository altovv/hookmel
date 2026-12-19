# hookmel 인수인계

Claude Code 훅이 고장 났을 때 막는지 통과시키는지를 보여 주는 명령줄 도구. 항공의 최소 장비 목록(MEL)을 훅에 옮겼다.

## 첫 판(0.1.0) 완결 조건

1. `python3 -m unittest discover -s tests` 가 실패 0건으로 끝난다.
2. 견본 훅 네 개(막음, 조용히 통과, 경고하고 통과, 종료 코드 1)에 `hookmel audit --probe` 를 돌리면 판정이 각각 BLOCKS, SILENT, WARNS, NOTICE 로 나온다.
3. 같은 종료 코드 1 훅이 `onFailure: "block"` 이면 BLOCKS, `Stop` 훅이면 그 설정이 있어도 NOTICE 로 나온다(공식 문서의 예외와 같다).
4. 스크립트 파일이 없는 훅을 `--probe` 없이도 찾아낸다.
5. 작성자의 실제 설정에서 감싸는 스크립트를 거치는 훅만 골라 돌리면, 2026-12-19 에 손으로 잰 12개의 결과(깨진 입력에 12개 모두 통과)와 어긋나지 않는다.
6. `hookmel preflight` 는 필수 훅이 설정에서 빠졌거나 파일이 없으면 그 훅 이름을 알리고, 유예 기한이 남은 것은 기한과 대체 절차를 한 줄로 보여 준다. 기한이 지난 유예는 다시 고장으로 친다.
7. 표준 라이브러리만 쓴다(`pip install` 로 딸려 오는 패키지 0개).
8. 저장소에 작성자가 실제로 쓰는 훅 코드가 한 줄도 없다(견본 훅은 새로 쓴다).

## 규격 근거

Claude Code 공식 훅 문서(https://code.claude.com/docs/en/hooks, 2026-12-19 에 읽음).

- 종료 코드 0 은 성공, 2 는 차단, 그 밖은 막지 않는 오류다.
- `onFailure: "block"` 은 2.1.295 판부터 있다. `Stop`·`SubagentStop`·`TaskCompleted`·`TeammateIdle` 훅과 백그라운드 훅에는 듣지 않는다.
- 종료 코드 0 인 훅의 표준오류는 Claude 에게 보이지 않는다.
- 표준출력은 `{` 로 시작해 `}` 로 끝날 때만 JSON 으로 읽는다.

## 정한 것

- 이름 `hookmel`: 2026-12-19 기준 PyPI·npm 에 같은 이름 없음, 깃허브에 같은 이름 저장소 없음, hookmel.com·hookmel.dev 미등록. 네이버·상표는 확인하지 못했다.
- 언어는 파이썬 3.9 이상, 표준 라이브러리만.

## 상태

- 2026-12-19 공개로 바꿨다. https://github.com/altovv/hookmel
- `uvx --from git+https://github.com/altovv/hookmel hookmel --version` 이 깃허브 주소로 도는 것을 확인했다.

## 알리기

- awesome-claude-code(별 6만) 등록 조건: 첫 커밋 뒤 14일이 지나고 그 뒤에도 커밋이 있거나, 별 100개 이상. 사람이 웹 양식으로 직접 내야 하고 `gh` 로는 안 된다. 날짜 조건은 2027-01-02 부터 채워진다.
- 긱뉴스와 해커뉴스는 AI 에이전트가 글을 쓰거나 등록하는 것을 금지한다(긱뉴스 이용법 「AI 에이전트 이용 정책」, 해커뉴스 지침 "don't put generated text in HN posts ... don't automate posting", 2026-12-19 확인). 글은 사람이 직접 쓰고 직접 올린다.
- 글로 알릴 때 쓸 수 있는 사실: 실제 Claude Code 와 25개 시나리오 대조(`docs/live-check.md`), 훅이 자기 오류를 삼키면 `onFailure` 가 걸리지 않는다는 점.

## 남은 결정

- 어디에 어떤 글로 알릴지.
- 공개 훅 저장소에 이슈로 알릴지.

## 2026-12-19 확인 결과

| 조건 | 결과 |
|---|---|
| 1 시험 | 39건 통과(파이썬 3.15, 3.9) |
| 2 견본 훅 네 개 판정 | BLOCKS, SILENT, WARNS, NOTICE 로 나옴 |
| 3 onFailure 와 Stop 예외 | 시험 `test_onfailure_block_and_the_stop_exception` 통과 |
| 4 없는 스크립트 찾기 | 시험 `test_missing_script_is_found_without_running_anything` 통과 |
| 5 실제 설정 | 손으로 잰 12개와 어긋나지 않음. 시험 때문에 차단 기록이 늘지 않음 |
| 6 시작 점검 | 시험 `test_init_preflight_defer_clear_from_the_command_line` 통과 |
| 7 딸린 패키지 | `pyproject.toml` 의 dependencies 가 빈 목록. `uvx --from . hookmel --version` 실행 확인 |
| 8 실제 훅 코드 없음 | 견본 훅 네 개만 있음 |

확인하지 못한 것: 윈도우, PermissionRequest 와 worktree·task 계열 훅의 실제 동작.

실제 Claude Code 와 대조: 2026-12-19, 2.1.346, 시나리오 25개가 모두 예측과 같았다(`docs/live-check.md`). 첫 실행은 24개였고, 어긋난 1개는 종료 시점 훅을 턴 수로 잰 스크립트 쪽 잘못이라 훅 실행 횟수로 재도록 고친 뒤 다시 돌렸다. 다시 돌리려면 `python3 tests/live/live_check.py`(로그인된 `claude` 필요, 짧은 실행 26번).

## 2026-12-19 독립 검수에서 고친 것

- `continue: false` 를 훅 종류별로 나눔(PreToolUse 는 도구 호출을 막지 않음).
- Stop 계열은 종료 코드 2 라도 「파일 없음」 오류 문구면 통과(문서의 예외).
- 백그라운드 훅은 막지 못함으로 판정.
- PermissionRequest 는 결정이 없으면 평소의 권한 창이 뜨므로 ASKS.
- PreModelSwitch 시간 초과와 WorktreeCreate 실패는 차단.
- Elicitation 의 JSON 은 종료 코드 0 일 때만 적용.
- `hookSpecificOutput.hookEventName` 이 틀리면 형식 오류로 처리.
- 명령 해석: 앞에 붙은 `이름=값`, `${이름:-기본값}`, 셸 문법이 든 명령은 확인 안 함(`?`).
- 시험 실행: 시간이 지나면 훅이 띄운 프로세스 묶음까지 종료, 기다리다 만 경우는 `?`.
- 시작 점검: 목록이 없거나 비었거나 형식이 틀리면 `--enforce` 에서 종료 코드 2.
- 지난 날짜로는 유예를 적을 수 없음.
- 기본으로 돌려 보는 훅 종류를 다섯 가지로 줄임.

## 자동 시험

깃허브 액션은 우분투·맥에서 파이썬 3.11 과 최신판으로 돈다. 3.9 는 깃허브 우분투 실행 환경에 없어 뺐고, 맥의 시스템 파이썬 3.9.6 으로 손으로 확인했다.
