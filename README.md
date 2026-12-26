# XG5000 공개과제 풀이 MCP

자동화설비기능사 [시험 2] PLC제어작업(컨베이어 장비)을 XG5000 으로 푸는 MCP 서버.

| 단계 | 도구 |
|---|---|
| 문제 읽기 | `list_tasks` `read_problem` `io_map` `spec_guide` |
| 래더 작성 | `build_ladder` `lint_ladder` |
| 빠른 시험(XG5000 없이) | `test_offline` |
| 프로젝트 파일 | `save_project` `read_project` |
| XG5000 | `xg_start`(검사 → 시뮬레이터 쓰기 → RUN) `xg_check` `xg_status` `xg_test` `xg_read` `xg_close` |

- 프로그램은 `[테스트]` `[단속]` `[출력]` 세 페이지로 나눈다.
- XG5000 은 관리자 권한 없이, 화면을 뺏지 않는 창으로 열고 메뉴 명령을 메시지로 보낸다.
- 실물 PLC 에는 연결하지 않는다(127.0.0.1:2004 시뮬레이터 전용).
- `XG_PROBLEM_PDF` 환경변수로 문제 PDF 위치를 바꿀 수 있다.

파일: `tasks.py` 과제 사양 · `sequence.py` 사양→래더 · `ladder.py` 래더 텍스트↔.xgwx · `machine.py` 가상 장비/래더 해석/시뮬레이터 통신 ·
`checker.py` 시험 · `xg5000.py` XG5000 조작 · `twin.py` 디지털 트윈 연동 시험 · `run_all.py` 과제 전체 시험 · `server.py` MCP 서버

## 준비

Windows, XG5000(`C:\XG5000`), Python 3.12 에서 확인했다.

```powershell
python -m venv .venv
.venv\Scripts\pip install mcp==2.4.1 pymupdf
```

Claude Code 에 등록 (이 폴더에서 실행):

```powershell
claude mcp add xg5000 -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

- 문제 PDF 는 들어 있지 않다. 큐넷 공개문제를 받아 `XG_PROBLEM_PDF` 로 위치를 지정한다 (`list_tasks` `read_problem` 에만 필요).
- `twin.py` `run_all.py` 의 디지털 트윈 시험에는 `-tasktest` 를 지원하는 ConveyorTwin 실행 파일이 따로 필요하다 (`TWIN_EXE` 로 지정). MCP 도구에는 필요 없다.
