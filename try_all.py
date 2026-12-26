"""과제 1~10 을 가상 PLC 로 한꺼번에(병렬) 시험.  python try_all.py [번호...]"""
import sys
from concurrent.futures import ProcessPoolExecutor
import ladder, sequence, checker
from tasks import TASKS


def one(n):
    text, _ = sequence.build(TASKS[n])
    P = ladder.parse_programs(text)
    res = checker.offline(TASKS[n], P)
    out = [f"== {n}번: 렁 {sum(len(p.rungs) for p in P)}  {sum(r[1] for r in res)}/{len(res)} 통과 {ladder.lint(P) or ''}"]
    return "\n".join(out + [f"   ✗ {r[0]} | {r[2][:260]}" for r in res if not r[1]])


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as ex:
        for o in ex.map(one, [int(a) for a in sys.argv[1:]] or TASKS):
            print(o, flush=True)
