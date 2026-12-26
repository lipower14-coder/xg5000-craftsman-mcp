"""10개 과제의 풀이 설명서(HTML 한 파일).  python notes.py <폴더> <시험 결과 폴더>"""
import html, json, re, sys
from pathlib import Path

import sequence
from tasks import TASKS

E = html.escape
EXTRA = {
    1: "연속동작에서만 가공 하강~상승(지연 포함)을 2회 반복. 비상정지 해제 2초 뒤 초기화.",
    2: "램프는 재질이 아니라 판별 순서(1·2·3·4개 이상)로 켠다. 판별 전 PB3를 누르면 그 사이클만 상자를 반대로.",
    3: "판별 전 PB3를 누르면 녹색 점등, 그 사이클만 상자를 반대로. 비상정지 해제 시 이어서 동작.",
    4: "연속은 3사이클 뒤 종료. 연속 중 PB3를 누르면 그 사이클은 재질과 관계없이 배출박스.",
    5: "연속은 3사이클 뒤 종료. 매거진이 비면 황색 점등 후 기다리고, 다시 넣으면 이어서 동작.",
    6: "연속은 4사이클 뒤 종료. 저장박스의 비금속이 2개 이상이면 황색 점멸.",
    7: "순서도가 가공모터부터 시작. 컨베이어 구동 중 녹색 점멸, 배출박스의 금속이 2개 이상이면 황색 점등.",
    8: "연속은 PB3를 2회 눌러 시작. 비상정지는 컨베이어 구동 중에만 듣고, 해제하면 이어서 동작.",
    9: "가공모터 구동~가공 상승을 2회 반복(문제에 연속 한정이라는 말이 없어 단속에도 적용). 비상정지는 가공 구간에서만 듣는다.",
    10: "연속은 금속 2개를 판별한 사이클까지 하고 종료. 판별 전 PB3를 누르면 그 사이클은 배출박스.",
}


def result(d, n):
    f = Path(d) / f"{n}.json"
    if not f.exists():
        return "시험 전", False
    r = json.loads(f.read_text(encoding="utf-8"))
    s = lambda k: f"{sum(bool(a[1]) for a in r.get(k, []))}/{len(r.get(k, []))}"
    good = all(r.get(k) and all(a[1] for a in r[k]) for k in ("시험", "트윈")) and (r.get("검사") or "").startswith("오류 0개")
    return f"XG5000 검사 {r.get('검사', '못함')} · 시뮬레이터 시험 {s('시험')} · 디지털 트윈 시험 {s('트윈')}", good


def main(out, res):
    body, nav = [], []
    for n, spec in TASKS.items():
        text, _ = sequence.build(spec)
        r, good = result(res, n)
        nav.append(f'<a href="#t{n}">{n}번</a>')
        pages = re.split(r"^\[(.+?)\]$", text, flags=re.M)[1:]
        lad = ""
        for name, code in zip(pages[::2], pages[1::2]):
            rows = "".join(f"<tr><td>{i}</td><td><code>{E(c)}</code></td><td>{E(d)}</td></tr>"
                           for i, (c, _, d) in enumerate(x.partition("  # ") for x in code.strip().splitlines()))
            lad += f"<details><summary>{name} 페이지</summary><div class=w><table>{rows}</table></div></details>"
        steps = " → ".join(spec["cycle"]) + f" → 판별 → {spec['eject']}은 배출박스, 나머지는 저장박스"
        body.append(f'<section id="t{n}"><h2>공개과제 {n}번</h2><p class="{"ok" if good else "no"}">{E(r)}</p>'
                    f"<p><b>동작 순서</b> {E(steps)}</p><p><b>이 과제의 핵심</b> {E(EXTRA[n])}</p>{lad}</section>")
    Path(out, "풀이설명.html").write_text(f"""<!DOCTYPE html><html lang=ko><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>공개과제 1~10번 풀이설명</title><style>
body{{font:16px/1.65 "Malgun Gothic",sans-serif;max-width:960px;margin:0 auto;padding:32px 20px;color:#1c2430;background:#fff}}
h1{{font-size:28px;margin:0 0 8px}}h2{{font-size:21px;margin:44px 0 6px}}nav a{{display:inline-block;margin:4px 14px 4px 0;color:#0b5c8a}}
.ok{{color:#17693a}}.no{{color:#a33208}}summary{{cursor:pointer;padding:6px 0;font-weight:bold}}.w{{overflow-x:auto}}
table{{border-collapse:collapse;font-size:14px;width:100%}}td{{border-bottom:1px solid #dfe4ea;padding:4px 8px;vertical-align:top}}
td:first-child{{color:#6b7684;text-align:right}}code{{font-family:Consolas,"Malgun Gothic",monospace}}li{{margin:4px 0}}</style>
<h1>공개과제 1~10번 풀이설명</h1><nav>{"".join(nav)}</nav>
<h2>공통 구조</h2><ul>
<li><b>테스트</b> — PB1. 변위단계선도 8단계를 M00000~M00007로 하나씩 켠다. 비상정지·초기화도 여기서 처리.</li>
<li><b>단속</b> — PB2 단속 1사이클. PB3 연속운전과 부가조건도 같은 순서를 쓰므로 이 페이지에 함께 있다(M00010~).</li>
<li><b>출력</b> — 실린더·모터·램프 출력(P0002x)은 모두 여기서 한 번씩만 쓴다. 그래서 이중 코일이 없다.</li>
<li>앞 단계가 켜지고 실린더 끝 센서가 들어와야 다음 단계가 켜진다. 비상정지 중에는 MCS로 단계 진행을 막는다.</li>
<li>금속은 물건감지 뒤 1초 동안 금속센서가 한 번이라도 켜졌는지 M00040에 기억해 판별한다.</li>
<li>배출·저장 위치는 컨베이어가 움직인 시간(D00010, 0.1초 단위)으로 잡는다: 10=판별, 24=배출, 55=저장. 비상정지 중에는 세지 않는다. 실물 장비의 벨트 속도가 다르면 24와 55만 고치면 된다.</li></ul>
<h2>래더 표기</h2><p><code>&amp;</code> 직렬, <code>|</code> 병렬, <code>!</code> b접점, <code>^</code> 상승 접점, <code>-&gt;</code> 오른쪽이 출력</p>
{"".join(body)}</html>""", encoding="utf-8")


main(*sys.argv[1:3])
