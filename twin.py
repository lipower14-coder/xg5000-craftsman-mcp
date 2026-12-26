"""디지털 트윈(ConveyorTwin, -tasktest 모드)을 XG5000 시뮬레이터에 연결해 과제를 시험한다. 창 없이 실행.
시뮬레이터가 이미 RUN 이어야 한다.  트윈 실행 파일은 환경변수 TWIN_EXE 로 바꿀 수 있다."""
import os, re, subprocess, tempfile
from pathlib import Path

import checker

EXE = Path(os.environ.get("TWIN_EXE", Path(__file__).with_name("ConveyorTwin.exe")))
MOVE = {"SOL1": {"ON": "공급+"}, "SOL2": {"ON": "공급-"}, "SOL3": {"ON": "가공+", "OFF": "가공-"}, "SOL4": {"ON": "송출+", "OFF": "송출-"},
        "SOL5": {"ON": "배출+", "OFF": "배출-"}, "M1": {"ON": "모터+", "OFF": "모터-"}, "M2": {"ON": "컨+", "OFF": "컨-"}}


def run(spec, folder=None, timeout=420):
    d = Path(folder or tempfile.mkdtemp())
    d.mkdir(parents=True, exist_ok=True)
    tag = "M2_Conveyor" if spec["estop"]["zone"] == "conveyor" else "M1_Drill"
    subprocess.run([str(EXE), "-batchmode", "-tasktest", str(d), str(spec.get("start_presses", 1)), tag, "-logFile", str(d / "unity.log")],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
    return judge(spec, (d / "log.txt").read_text(encoding="utf-8-sig"))


def judge(spec, log):
    sec, cur = {}, None
    for line in log.splitlines():
        m = re.match(r"\s*([\d.]+) (.*)", line)
        if not m:
            continue
        t, s = float(m.group(1)), m.group(2)
        if s.startswith("## "):
            cur = sec.setdefault(s[3:], [])
        elif cur is not None:
            cur.append((t, s))
    res = []
    ok = lambda n, g, w="": res.append((n, bool(g), str(w)))

    def moves(name):
        out = []
        for t, s in sec.get(name, []):
            m = re.match(r"OUT (\w+?)_\w+ (ON|OFF)", s)
            if m and MOVE.get(m.group(1), {}).get(m.group(2)):
                out.append((t, MOVE[m.group(1)][m.group(2)]))
        return out

    def box(name):
        c = [s for _, s in sec.get(name, []) if s.startswith("배출상자")]
        return tuple(int(x) for x in re.findall(r"\d+", c[-1])[:4]) if c else None      # 배출(금속, 비금속), 저장(금속, 비금속)

    if "테스트동작" not in sec:
        return [("트윈 연결", False, log[-300:])]
    exp = {}
    for c, l in spec["test"]["moves"].items():
        for at, d in l:
            exp.setdefault(at, []).append(c + d)
    ok("테스트동작 순서", checker.same_order(moves("테스트동작"), [x for k in sorted(exp) for x in exp[k]]), moves("테스트동작"))
    em = spec["eject"] == "금속"
    rep = spec.get("repeat")

    def flow(kinds, cont):
        return [x for k in kinds for x in checker.flow_order(spec, bool(rep) and (rep["when"] == "always" or cont), k == spec["eject"])]
    ok("단속 금속 순서", checker.same_order(moves("단속 금속"), flow(["금속"], False)), moves("단속 금속"))
    ok("단속 금속 상자", box("단속 금속") == ((1, 0, 0, 0) if em else (0, 0, 1, 0)), box("단속 금속"))
    ok("단속 비금속 순서", checker.same_order(moves("단속 비금속"), flow(["비금속"], False)), moves("단속 비금속"))
    ok("단속 비금속 상자", box("단속 비금속") == ((1, 0, 0, 1) if em else (0, 1, 1, 0)), box("단속 비금속"))
    kinds = ["금속", "비금속", "비금속", "금속", "비금속"]
    n = checker.Test(spec, None).expect_count(kinds)
    done = kinds[:n]
    me, no = done.count("금속"), done.count("비금속")
    ok(f"연속 {n}개 순서", checker.same_order(moves("연속"), flow(done, True)), [m for _, m in moves("연속")])
    ok(f"연속 {n}개 상자", box("연속") == ((me, 0, 0, no) if em else (0, no, me, 0)), box("연속"))
    es = sec.get("비상정지", [])
    t0 = next((t for t, s in es if s == "비상정지 누름"), None)
    t1 = next((t for t, s in es if s == "비상정지 해제"), None)
    if t0 is None or t1 is None:
        ok("비상정지", False, es[-5:])
        return res
    mid = [m for m in moves("비상정지") if t0 <= m[0] < t1]
    ok("비상정지 중 모터·컨베이어만 정지", mid and {m for _, m in mid} <= {"모터-", "컨-"}, mid)
    if spec["estop"].get("red"):
        red = [s for t, s in es if t0 < t < t1 and "PL1" in s]
        ok("비상정지 적색 점멸", len(red) >= 3, red)
    b = box("비상정지")
    ok("해제 뒤 " + ("이어서 완료" if spec["estop"]["mode"] == "resume" else "초기화(이어서 하지 않음)"),
       not any(s == "시간 초과" for _, s in es) and b and sum(b) == (1 if spec["estop"]["mode"] == "resume" else 0), (b, es[-4:]))
    return res
