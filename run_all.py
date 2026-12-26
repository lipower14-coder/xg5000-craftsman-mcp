"""과제를 차례로 XG5000 에서 열어 검사 → 시뮬레이터 RUN → 가상 장비 시험 → 디지털 트윈 시험.
python run_all.py <프로젝트 폴더> <결과 폴더> 번호..."""
import json, sys, tempfile, time
from pathlib import Path

import checker, ladder, sequence, twin, xg5000
from machine import Xgt
from tasks import TASKS


def busy():
    """사용자가 시뮬레이터나 디지털 트윈을 쓰고 있으면 시험을 시작하지 않는다 (통신 포트가 하나뿐)."""
    return [p for p in ("SimCore.exe", "ConveyorTwin.exe") if xg5000._pids(p)]


def copy_for_test(n, src):
    """바탕화면 파일을 잡고 있지 않도록 같은 래더를 시험용 사본으로 만든다. 원본과 내용이 같은지 확인."""
    f = Path(tempfile.mkdtemp()) / f"자동시험중_닫지마세요_{n}번.xgwx"
    text, names = sequence.build(TASKS[n])
    ladder.write_xgwx(f, ladder.parse_programs(text), names)
    if ladder.read_xgwx(f) != ladder.read_xgwx(Path(src) / f"공개과제{n}번.xgwx"):
        raise RuntimeError("저장된 파일과 지금 만든 래더가 다름")
    return f


def one(n, src, out):
    t0, x, r = time.time(), xg5000.Xg5000(), {"과제": n}
    try:
        r["검사"] = x.start(copy_for_test(n, src), offscreen=True).splitlines()[-1]
        r["준비"] = round(time.time() - t0)
        link = Xgt()
        try:
            r["시험"] = checker.Test(TASKS[n], lambda: link).all()
        finally:
            link.close()
        r["트윈"] = twin.run(TASKS[n], Path(out) / f"twin{n}")
    except Exception as e:
        r["오류"] = repr(e)
    finally:
        x.close()
    r["초"] = round(time.time() - t0)
    (Path(out) / f"{n}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return r


if __name__ == "__main__":
    src, out = sys.argv[1:3]
    Path(out).mkdir(parents=True, exist_ok=True)
    for n in map(int, sys.argv[3:]):
        if busy():
            print(f"{n}번: 멈춤 - 사용 중: {busy()}", flush=True)
            break
        r = one(n, src, out)
        s = lambda k: f"{k} {sum(bool(a[1]) for a in r[k])}/{len(r[k])}" if k in r else f"{k} -"
        print(f"{n}번: {r.get('검사')} | {s('시험')} | {s('트윈')} | {r['초']}초 (준비 {r.get('준비')}) {r.get('오류', '')}", flush=True)
        for k in ("시험", "트윈"):
            for a in r.get(k, []):
                if not a[1]:
                    print("   ✗", k, a[0], "|", a[2][:400], flush=True)
