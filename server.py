"""XG5000 공개과제 풀이 MCP 서버 (자동화설비기능사 [시험 2] 컨베이어 장비).

문제 읽기 → 사양 작성 → 래더 생성/수정 → 가상 시험 → .xgwx 저장 → XG5000 검사 → XG5000 시뮬레이터 시험
실물 PLC 에는 연결하지 않는다 (127.0.0.1 시뮬레이터 전용).
"""
import functools, json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pymupdf
from mcp.server.mcpserver import Image, MCPServer

import checker, ladder, sequence, xg5000
from machine import Xgt
from tasks import TASKS

PDF = Path(os.environ.get("XG_PROBLEM_PDF", Path.home() / "Downloads" / "자동화설비기능사(공개문제)_시험2_PLC제어작업.pdf"))
mcp = MCPServer("xg5000", instructions=__doc__ + """
순서: read_problem 으로 문제를 보고 → spec_guide 형식으로 사양(spec)을 만들거나 task 번호의 저장된 사양을 쓰고 → build_ladder
→ (필요하면 래더 텍스트를 직접 고침) → test_offline → save_project → xg_start(검사+시뮬레이터 RUN) → xg_test → xg_close.
래더는 [테스트] [단속] [출력] 세 페이지로 나눈다. 연속·부가조건은 [단속] 페이지에 함께 있다.""")
xg = xg5000.Xg5000()


def tool(f):
    """오류를 글로 돌려주어 모델이 고칠 수 있게 한다."""
    @functools.wraps(f)
    def g(*a, **k):
        try:
            return f(*a, **k)
        except Exception as e:
            return f"오류: {type(e).__name__}: {e}"
    return mcp.tool(structured_output=False)(g)


def _spec(task, spec):
    if spec:
        s = json.loads(spec) if isinstance(spec, str) else spec
        s["test"]["lamps"] = s["test"].get("lamps", {})
        return s
    if task not in TASKS:
        raise ValueError(f"저장된 사양은 {min(TASKS)}~{max(TASKS)}번. 다른 문제는 spec 을 주세요")
    return TASKS[task]


def _report(res):
    bad = [f"✗ {n} | {w[:300]}" for n, g, w in res if not g]
    return "\n".join([f"{len(res) - len(bad)}/{len(res)} 통과"] + bad + ([] if bad else ["· " + n for n, _, _ in res]))


@tool
def list_tasks() -> str:
    """문제 PDF 의 과제 쪽 번호와, 사양이 저장된 과제 번호"""
    d = pymupdf.open(PDF)
    return f"{PDF.name}: {len(d)}쪽\n사양 저장됨: {', '.join(map(str, TASKS))}번\n" + "\n".join(
        f"{i + 1}쪽: " + " ".join(p.get_text().split())[:80] for i, p in enumerate(d))


@tool
def read_problem(page: int, dpi: int = 110) -> list:
    """문제 PDF 한 쪽을 글과 그림으로 읽는다 (변위단계선도·공정순서도는 그림을 봐야 한다)"""
    p = pymupdf.open(PDF)[page - 1]
    return [p.get_text(), Image(data=p.get_pixmap(dpi=min(dpi, 200)).tobytes("png"), format="png")]


@tool
def io_map() -> str:
    """장비 입출력 주소와 내부 메모리 이름"""
    return "\n".join(f"{k} {v}" for k, v in sequence.IO_NAMES.items())


@tool
def spec_guide() -> str:
    """사양(spec) 작성법, 래더 텍스트 문법, 예시(1번 과제)"""
    return sequence.__doc__ + "\n" + ladder.__doc__ + "\n예시 spec (1번):\n" + json.dumps(TASKS[1], ensure_ascii=False)


@tool
def build_ladder(task: int = 0, spec: str = "") -> str:
    """사양으로 래더 텍스트([테스트][단속][출력])를 만든다. task=저장된 과제 번호 또는 spec=JSON"""
    return sequence.build(_spec(task, spec))[0]


@tool
def lint_ladder(text: str) -> str:
    """래더 텍스트의 문법, 이중 코일, 타이머 중복, MCS 짝 등을 검사"""
    return "\n".join(ladder.lint(ladder.parse_programs(text))) or "이상 없음"


@tool
def test_offline(task: int = 0, spec: str = "", text: str = "") -> str:
    """가상 장비와 래더 해석기로 빠르게 시험. text 를 주면 그 래더를, 없으면 사양에서 만든 래더를 시험"""
    s = _spec(task, spec)
    return _report(checker.offline(s, ladder.parse_programs(text or sequence.build(s)[0])))


@tool
def save_project(path: str, task: int = 0, spec: str = "", text: str = "", overwrite: bool = False) -> str:
    """XG5000 프로젝트(.xgwx)로 저장. 있는 파일은 overwrite=true 일 때만 바꾼다"""
    p = Path(path)
    if p.suffix.lower() != ".xgwx":
        raise ValueError("확장자는 .xgwx")
    if p.exists() and not overwrite:
        raise FileExistsError(f"{p} 이(가) 이미 있음")
    auto, names = sequence.build(_spec(task, spec)) if task or spec else ("", dict(sequence.IO_NAMES))
    P = ladder.parse_programs(text or auto)
    warn = ladder.lint(P)
    ladder.write_xgwx(p, P, names)
    return f"저장: {p}\n" + "\n".join(f"[{q.name}] 렁 {len(q.rungs)}개" for q in P) + ("\n주의: " + "; ".join(warn) if warn else "")


@tool
def read_project(path: str) -> str:
    """.xgwx 의 프로그램별 접점·코일 위치를 읽는다"""
    kind = {6: "a접점", 7: "b접점", 8: "상승", 14: "OUT", 16: "SET", 17: "RST", 34: "명령"}
    return "\n".join(f"[{n}]\n" + "\n".join(f"  {y:3d}행 {x:2d}열 {kind[k]} {t}" for k, y, x, t in v)
                     for n, v in ladder.read_xgwx(path).items())


@tool
def xg_start(path: str) -> str:
    """XG5000 을 (화면을 뺏지 않고) 열어 프로그램 검사 → 시뮬레이터에 쓰기 → RUN. 1분쯤 걸릴 수 있다"""
    return xg.start(path) + "\n시뮬레이터 RUN"


@tool
def xg_check(path: str = "") -> str:
    """XG5000 프로그램 검사만 한다 (path 를 주면 열고 검사)"""
    if path:
        xg.open(path)
    return xg.check()


@tool
def xg_status() -> str:
    """XG5000 창·대화상자·접속 기록"""
    return json.dumps(xg.status(), ensure_ascii=False) + "\n" + xg.log()[-500:]


@tool
def xg_test(task: int = 0, spec: str = "", parts: list[str] | None = None) -> str:
    """RUN 중인 XG5000 시뮬레이터에 가상 장비를 연결해 실시간으로 시험한다.
    parts: test_mode, single, cont, pb3, refill, estop (전부 하면 몇 분 걸리므로 나눠 부르기를 권함)"""
    link = Xgt()
    try:
        t = checker.Test(_spec(task, spec), lambda: link)
        return _report(t.all(parts) if parts else t.all())
    finally:
        link.close()


@tool
def xg_read(words: list[str]) -> str:
    """시뮬레이터 워드 읽기. 예: ["%PW0", "%PW2", "%MW1", "%DW1"]"""
    link = Xgt()
    try:
        return "\n".join(f"{n} = {v} (0x{v:04X})" for n, v in zip(words, link.read(words)))
    finally:
        link.close()


@tool
def xg_close() -> str:
    """이 서버가 연 XG5000 과 시뮬레이터를 저장하지 않고 닫는다"""
    xg.close()
    return "닫음"


if __name__ == "__main__":
    mcp.run()
