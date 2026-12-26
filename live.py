"""과제를 실제 XG5000 시뮬레이터에서 시험.  python live.py 번호 [부분...]"""
import json, sys, tempfile, time
from pathlib import Path
import checker, ladder, sequence, xg5000
from machine import Xgt
from tasks import TASKS


def make(n, folder):
    text, names = sequence.build(TASKS[n])
    P = ladder.parse_programs(text)
    f = Path(folder) / f"공개과제{n}번.xgwx"
    ladder.write_xgwx(f, P, names)
    return f, text, names, P


def live(n, parts=None, folder=None, keep=False):
    f, *_ = make(n, folder or tempfile.mkdtemp())
    x = xg5000.Xg5000()
    link = None
    try:
        chk = x.start(f)
        link = Xgt()
        t = checker.Test(TASKS[n], lambda: link)
        res = t.all(parts) if parts else t.all()
        return chk.splitlines()[-1], res
    finally:
        if link:
            link.close()
        if not keep:
            x.close()


if __name__ == "__main__":
    n = int(sys.argv[1])
    t0 = time.time()
    c, res = live(n, sys.argv[2:] or None)
    print(f"== {n}번 XG5000: 검사 [{c}]  {sum(r[1] for r in res)}/{len(res)} 통과  ({time.time() - t0:.0f}초)")
    for r in res:
        if not r[1]:
            print("   ✗", r[0], "|", r[2][:300])
