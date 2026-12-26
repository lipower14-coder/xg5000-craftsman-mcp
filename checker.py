"""과제 시험: 테스트동작·단속·연속·부가조건·비상정지를 돌려 보고 문제 사양과 비교한다.
plc = SoftPlc(가상) 또는 Xgt(XG5000 시뮬레이터). 판정은 장비의 입출력만 보고 한다 (내부 M/D 는 보지 않음)."""
import time

from machine import Plant, SoftPlc, Xgt
from sequence import CYL

O = {"P00020": "공급+", "P00021": "공급-", "P00025": "모터", "P00026": "컨"}
SOLS = {"가공": "P00022", "송출": "P00023", "배출": "P00024"}
PB1, PB2, PB3, EMG = "P0000C", "P0000D", "P0000E", "P0000F"
R, Y, G = "P00027", "P00028", "P00029"


MOVES = ("P00020", "P00021", "P00022", "P00023", "P00024", "P00025", "P00026")


class Rig:
    def __init__(self, plc, dt=0.01):
        self.plc, self.live = plc, isinstance(plc, Xgt)
        self.p, self.dt, self.t = Plant(), dt, 0.0
        self.q, self.x = {}, self.p.inputs()
        self.log, self.hist = [], []          # (시각, 이름, 값), 매 순간 상태
        self.wall = time.perf_counter()
        if self.live:                         # 입력 연결 전에는 비상정지(b접점)가 눌린 것으로 읽히므로 풀릴 때까지 기다린다
            self.run(3.0)

    def step(self):
        dt = self.dt
        if self.live:
            time.sleep(0.004)
            now = time.perf_counter()
            dt, self.wall = min(now - self.wall, 0.1), now
        x = self.p.step(dt, self.q)
        q = self.plc.scan(x) if self.live else self.plc.scan(dt, x)
        self.t += dt
        for old, new in ((self.x, x), (self.q, q)):
            for k, v in new.items():
                if old.get(k, 0) != v:
                    # 같은 스캔에 컨베이어가 멈추고 다음 공급이 시작되면 다음 사이클 몫으로 센다
                    late = 0.008 if k in ("P00020", "P00025") and v and self.q.get("P00026") and not q["P00026"] else 0
                    if self.live and k == "P00026" and not v:       # 출력이 갱신되는 도중에 읽으면 공급이 한 번 먼저 보인다
                        self.log = [(self.t + 0.008, a, b) if a in ("P00020", "P00025") and b and 0 < self.t - t < 0.06 else (t, a, b) for t, a, b in self.log]
                    self.log.append((self.t + late, k, v))
        self.x, self.q = x, q
        self.hist.append((self.t, dict(q), dict(x)))

    def run(self, sec):
        end = self.t + sec
        while self.t < end:
            self.step()

    def until(self, f, limit):
        end = self.t + limit
        while self.t < end:
            self.step()
            if f():
                return True
        return False

    def press(self, b, sec=0.3):
        self.p.btn[b] = 1
        self.run(sec)
        self.p.btn[b] = 0

    def emg(self, on):
        self.p.btn[EMG] = 0 if on else 1

    def home(self):
        return all(self.x[f"P0000{i}"] for i in (0, 2, 4, 6))

    def quiet(self, sec=1.0):
        """원위치이고 sec 초 동안 구동 출력이 없음"""
        if self.t < sec or not self.home():
            return False
        for t, q, _ in reversed(self.hist):
            if t < self.t - sec:
                return True
            if any(q[k] for k in MOVES):
                return False
        return False

    def moves(self, a, b=1e9):
        """a~b 사이 동작 시작 순서"""
        out = []
        for t, k, v in self.log:
            if not a <= t <= b:
                continue
            if k == "P00020" and v:
                out.append((t, "공급+"))
            elif k == "P00021" and v:
                out.append((t, "공급-"))
            elif k == "P00025":
                out.append((t, "모터+" if v else "모터-"))
            elif k == "P00026":
                out.append((t, "컨+" if v else "컨-"))
            else:
                for c, s in SOLS.items():
                    if k == s:
                        out.append((t, c + ("+" if v else "-")))
        return out

    def lamp(self, k, a, b):
        """a~b 구간 램프: 'on' 'off' ('blink', 켜진 평균 시간) 또는 'mixed'"""
        v = [(t, q[k]) for t, q, _ in self.hist if a <= t <= b]
        if not v:
            return "없음"
        if all(s for _, s in v):
            return "on"
        if not any(s for _, s in v):
            return "off"
        ed = [t for (t, s), (_, o) in zip(v[1:], v) if s != o]
        gaps = [q - p for p, q in zip(ed, ed[1:])]
        if gaps and max(gaps) - min(gaps) < 0.2:
            return ("blink", round(sum(gaps) / len(gaps), 1))
        return "mixed"


def flow_order(spec, twice, ejected):
    c = spec["cycle"]
    if twice:
        a, b = spec["repeat"]["from"], spec["repeat"]["to"]
        c = c[:b + 1] + c[a:]
    s = [x for x in c if not x.startswith("지연")]
    return s + (["배출+", "배출-"] if ejected else []) + ["컨-"]


def delays_ok(spec, mv, twice):
    """순서도 지연 시간: 앞 동작이 끝난 뒤 다음 동작 시작까지. mv = 실제 (시각, 동작)"""
    c = spec["cycle"]
    if twice:
        a, b = spec["repeat"]["from"], spec["repeat"]["to"]
        c = c[:b + 1] + c[a:]
    bad, i = [], 0
    for k, s in enumerate(c):
        if s.startswith("지연"):
            if i == 0 or i >= len(mv):
                continue
            near = [e for e in mv[:i] if mv[i - 1][0] - e[0] < 0.12]      # 같은 순간에 시작한 동작들
            prev = max(near, key=lambda e: e[0] + Plant.STROKE.get(e[1][:-1], 0))
            got, want = mv[i][0] - prev[0] - Plant.STROKE.get(prev[1][:-1], 0), float(s[2:])
            if abs(got - want) > 0.35:
                bad.append(f"{prev[1]} 뒤 지연 {want}초인데 {got:.1f}초")
        else:
            i += 1
    return bad


def same_order(got, want):
    """동시에 바뀌어도 되는 항목(0.12초 이내)은 순서를 따지지 않고 비교"""
    if len(got) != len(want):
        return False
    got = list(got)
    for w in want:
        t0 = got[0][0]
        k = next((i for i, (t, n) in enumerate(got) if n == w and t - t0 < 0.12), None)
        if k is None:
            return False
        got.pop(k)
    return True


class Test:
    def __init__(self, spec, make_plc):
        self.s, self.make, self.res = spec, make_plc, []
        self.rig = None

    def ok(self, name, good, why=""):
        self.res.append((name, bool(good), "" if good else str(why)))

    def new(self):
        """장비를 처음 상태로. 실물 시뮬레이터에서는 비상정지 해제·원위치까지 기다린다."""
        self.rig = Rig(self.make())
        self.rig.until(lambda: self.rig.quiet(0.6), 15)
        return self.rig

    # ── 1) 테스트동작 ──
    def test_mode(self):
        r, t = self.new(), self.s["test"]
        for again in ("", " (다시)"):
            a = r.t
            r.press(PB1)
            done = r.until(lambda: r.quiet(1.0), 30)
            mv = r.moves(a)
            exp = {}
            for c, l in t["moves"].items():
                for at, d in l:
                    exp.setdefault(at, set()).add(c + d)
            want = [exp[k] for k in sorted(exp)]
            i, bad = 0, []
            start = {}
            for k in sorted(exp):
                part = mv[i:i + len(exp[k])]
                i += len(exp[k])
                if {n for _, n in part} != exp[k] or (part and part[-1][0] - part[0][0] > 0.12):
                    bad.append(f"{k}단계 {exp[k]} ≠ {[n for _, n in part]}")
                elif part:
                    start[k] = part[0][0]
            self.ok("테스트 변위단계선도 순서" + again, done and not bad and i == len(mv), bad or [n for _, n in mv])
            if bad:
                continue
            dk, ds = t["delay"]
            before = start[dk - 1] + max(Plant.STROKE[x[:-1]] for x in exp[dk - 1])
            gap = start[dk + 1] - before
            self.ok(f"테스트 {dk}~{dk + 1} 지연 {ds}초" + again, abs(gap - ds) < 0.35, f"{gap:.2f}초")
            start[dk] = before
            start[9] = start[8] + max(Plant.STROKE[x[:-1]] for x in exp[8])
            for L, k in (("황", Y), ("녹", G)):
                p, z = t["lamps"][L]
                inside = r.lamp(k, start[p] + 0.15, start[z] - 0.15)
                out = [r.lamp(k, a, start[p] - 0.15) if p > 1 else "off", r.lamp(k, start[z] + 0.15, r.t) if z < 9 else "off"]
                self.ok(f"테스트 {L}색램프 {p}~{z}" + again, inside == "on" and all(o in ("off", "없음") for o in out), (inside, out))
        self.ok("장비 이상 없음(테스트)", not r.p.faults, r.p.faults)

    # ── 사이클 하나 검사 ──
    def cycle(self, r, a, b, kind, cont, flipped=False, force=False, name=""):
        s = self.s
        ej = (kind == s["eject"]) != flipped or force
        rep = s.get("repeat")
        twice = bool(rep) and (rep["when"] == "always" or cont)
        mv = r.moves(a, b)
        want = flow_order(s, twice, ej)
        self.ok(f"{name} 순서도 순서", same_order(mv, want), f"{[n for _, n in mv]} ≠ {want}")
        if len(mv) == len(want):
            bad = delays_ok(s, mv, twice)
            self.ok(f"{name} 지연 시간", not bad, bad)
        return ej

    def split(self, r, a):
        """a 뒤 사이클 구간들: 컨베이어 정지마다 끊음"""
        ends = [t for t, k, v in r.log if k == "P00026" and not v and t > a]
        out = []
        for e in ends:
            out.append((a, e + 0.0002))          # 다음 공급은 몇 ms 뒤에 바로 시작될 수 있다
            a = e + 0.0004
        return out

    def boxes(self, r, ej, st, name):
        self.ok(f"{name} 배출박스/저장박스", (r.p.eject_box, r.p.store_box) == (ej, st), (r.p.eject_box, r.p.store_box))
        self.ok(f"{name} 가공·장비 이상 없음", not r.p.faults, r.p.faults)

    # ── 2) 단속 ──
    def single(self):
        r = self.new()
        a = r.t
        r.press(PB2)
        r.run(1.0)
        self.ok("공작물이 없으면 시작 안 함", not r.moves(a), r.moves(a))
        ej, st = [], []
        r.p.load("금속", "비금속")
        r.run(0.3)
        for kind in ("금속", "비금속"):
            a = r.t
            r.press(PB2)
            self.ok(f"단속 {kind} 1사이클 뒤 정지", r.until(lambda: r.quiet(2.4), 40))
            (ej if self.cycle(r, a, r.t, kind, False, name=f"단속 {kind}") else st).append(kind)
            self.lamps(r, self.split(r, a), [kind], False)
        self.boxes(r, ej, st, "단속")

    def start_cont(self, r):
        for i in range(self.s.get("start_presses", 1)):
            if i:
                r.run(0.4)
                self.ok(f"PB3 {i}회로는 시작 안 함", not r.moves(r.t - 0.6), r.moves(r.t - 0.6))
            r.press(PB3)

    def expect_count(self, kinds):
        e = self.s["end"]
        if e["type"] == "empty":
            return len(kinds)
        if e["type"] == "cycles":
            return e["n"]
        n = 0
        for i, k in enumerate(kinds):
            n += k == "금속"
            if n == e["n"]:
                return i + 1
        return None

    # ── 3) 연속 ──
    def cont(self):
        for tag, kinds in (("", ["금속", "비금속", "비금속", "금속", "금속"]), (" (다시)", ["비금속", "금속", "비금속", "금속"])):
            if tag == "":
                r = self.new()
            r.p.mag.clear()
            r.p.eject_box.clear()
            r.p.store_box.clear()
            r.p.load(*kinds)
            r.run(0.3)
            a = r.t
            self.start_cont(r)
            n = self.expect_count(kinds)
            done = r.until(lambda: r.quiet(2.4), 25 * len(kinds))
            cy = self.split(r, a)
            self.ok(f"연속{tag} {n}사이클 뒤 종료", done and len(cy) == n, f"{len(cy)}사이클")
            ej, st = [], []
            for i, (p, q) in enumerate(cy[:len(kinds)]):
                e = self.cycle(r, p, q, kinds[i], True, name=f"연속{tag} {i + 1}번째")
                (ej if e else st).append(kinds[i])
            self.boxes(r, ej, st, f"연속{tag}")
            self.lamps(r, cy, kinds, True)
            off = [r.lamp(k, r.t - 1.2, r.t) for k in (R, Y, G)]
            exp = "on" if "{매거진}" in self.s["lamps"].get("녹", []) and r.p.mag else "off"
            self.ok(f"연속{tag} 끝나면 램프", off == ["off", "off", exp], off)

    # ── 부가조건 램프 (문제 문장 그대로) ──
    def lamps(self, r, cy, kinds, cont):
        n = next(k for k, v in __import__("tasks").TASKS.items() if v is self.s)
        w = "연속" if cont else "단속"
        metal = nonm = 0
        stored = 0
        for i, (a, b) in enumerate(cy[:len(kinds)]):
            k = kinds[i]
            metal, nonm = metal + (k == "금속"), nonm + (k == "비금속")
            s2 = next((t for t, d, v in r.log if a < t < b and d == "P00009" and v), None)
            if s2 is None:
                self.ok(f"{w} {i + 1}번째 물건 감지", False, "S2 가 켜지지 않음")
                continue
            c0 = next((t for t, d, v in r.log if a - 0.1 < t < b and d == "P00026" and v), None)
            if c0 is None:
                self.ok(f"{w} {i + 1}번째 컨베이어 시작", False, "사이클 구간에 컨베이어 시작이 없음")
                continue
            seg = (s2 + 1.25, b - 0.05)             # 판별 뒤 ~ 컨베이어 정지
            early = (a + 0.15, s2 - 0.05)           # 판별 전
            conv = (c0 + 0.05, b - 0.05)
            L = lambda key, z: r.lamp(key, *z)

            def want(what, got, exp):
                if isinstance(exp, tuple):          # 점멸: 구간이 짧으면 주기를 못 재므로 켜짐·꺼짐이 섞였는지만
                    good = got == exp or (isinstance(got, tuple) and abs(got[1] - exp[1]) < 0.15) or \
                        (got in ("mixed", "on", "off") and self.blinks(r, what, seg if "컨" not in what else conv, exp[1]))
                else:
                    good = got == exp
                self.ok(f"{w} {i + 1}번째({k}) {what}", good, f"{got} ≠ {exp}")
            on, off = "on", "off"
            if n in (1, 4, 10):
                want("황", L(Y, seg), on if k == "금속" else ("blink", .5))
                want("판별 전 황", L(Y, early), off)
            if n == 3:
                want("황", L(Y, seg), ("blink", .5) if k == "금속" else on)
                want("판별 전 황", L(Y, early), off)
            if n in (5, 6):
                want("녹", L(G, seg), ("blink", 1) if k == "금속" else on)
                want("판별 전 녹", L(G, early), off)
            if n == 2:
                j = i + 1 if cont else 0
                want("녹", L(G, seg), on if j >= 3 else off)
                want("황", L(Y, seg), on if j == 2 or j >= 4 else off)
            if n == 5 and cont:
                want("황(매거진 빔)", L(Y, seg), off if r_mag(r, seg) else on)
            if n == 6:
                want("황", L(Y, early), ("blink", 1) if cont and stored >= 2 else off)
                stored += k == "비금속"
            if n == 7:
                want("컨베이어 녹", L(G, conv), ("blink", .5))
                want("컨베이어 전 녹", L(G, (a + .1, c0 - .05)), off)
                want("황", L(Y, early), on if cont and stored >= 2 else off)
                stored += k == "금속"
            if n == 8:
                want("컨베이어 적", L(R, conv), on)
                want("컨베이어 전 적", L(R, (a + .1, c0 - .05)), off)
                want("황", L(Y, seg), on if cont and nonm >= 2 else off)
            if n == 9:
                want("컨베이어 황", L(Y, conv), ("blink", .5))
                want("컨베이어 전 황", L(Y, (a + .1, c0 - .05)), off)
            if n in (1, 4, 8):
                want("녹(매거진)", L(G, seg), on if r_mag(r, seg) else off)

    def blinks(self, r, what, seg, half):
        k = {"적": R, "황": Y, "녹": G}[next(c for c in what if c in "적황녹")]
        ed = [t for t, d, v in r.log if d == k and seg[0] < t < seg[1]]
        inner = [q - p for p, q in zip(ed, ed[1:])]
        return bool(ed or seg[1] - seg[0] < half) and all(abs(g - half) < 0.15 for g in inner)

    # ── 부가조건: 판별 전 PB3 ──
    def pb3(self):
        if not self.s.get("pb3"):
            return
        r = self.new()
        kinds = ["금속", "비금속", "금속", "비금속"][:3 if self.s["end"].get("n") == 3 else 4]
        if self.s["end"]["type"] == "metal":
            kinds = ["비금속", "비금속", "금속", "금속"]
        r.p.load(*kinds)
        r.run(0.3)
        a = r.t
        self.start_cont(r)
        n = self.expect_count(kinds)
        for i in range(2):                          # 1·2번째 사이클에서만 누름
            r.until(lambda: r.q["P00026"], 40)
            r.press(PB3, 0.2)
            if self.s["pb3"] == "invert" and "{반전}" in self.s["lamps"].get("녹", []):
                self.ok("PB3 누르면 녹색램프", r.q[G], "꺼짐")
            r.until(lambda: not r.q["P00026"], 40)
        r.until(lambda: r.quiet(2.4), 60)
        ej, st = [], []
        for i, k in enumerate(kinds[:n]):
            e = k == self.s["eject"]
            if i < 2:
                e = True if self.s["pb3"] == "force" else not e
            (ej if e else st).append(k)
        self.boxes(r, ej, st, "PB3 부가조건 (해당 사이클만)")

    # ── 다시 투입 (매거진이 빈 채로 연속이 이어지는 과제) ──
    def refill(self):
        if self.s["end"]["type"] == "empty":
            return
        r = self.new()
        r.p.load("비금속")
        r.run(0.3)
        self.start_cont(r)
        r.until(lambda: r.quiet(2.4), 40)
        if "{연속} & !{매거진}" in self.s["lamps"].get("황", []):
            self.ok("매거진 비면 황색 점등", r.lamp(Y, r.t - 1, r.t) == "on", r.lamp(Y, r.t - 1, r.t))
        r.p.load("금속", "금속", "금속", "금속")
        r.run(0.15)
        if "{연속} & !{매거진}" in self.s["lamps"].get("황", []):
            self.ok("재투입하면 황색 소등", not r.q[Y])
        r.until(lambda: r.quiet(2.4), 120)
        n = {"cycles": self.s["end"]["n"], "metal": 1 + self.s["end"]["n"]}[self.s["end"]["type"]]
        self.ok("다시 투입하면 이어서 정해진 수까지", len(r.p.eject_box + r.p.store_box) == n, r.p.eject_box + r.p.store_box)

    # ── 부가조건 3 비상정지 ──
    def estop(self):
        e = self.s["estop"]
        when = {"가공 하강 뒤": lambda r: r.x["P00003"] and r.q["P00025"], "송출 전진 중": lambda r: r.q["P00023"],
                "컨베이어 이송 중": lambda r: r.x["P00009"]}
        for name, f in when.items():
            active = e["zone"] == "all" or (e["zone"] == "motor") == (name == "가공 하강 뒤") and \
                (name != "송출 전진 중" or self.s["cycle"].index("컨+") < self.s["cycle"].index("송출+") and e["zone"] == "conveyor")
            r = self.new()
            kinds = ["금속", "비금속", "금속", "금속"]
            r.p.load(*kinds)
            r.run(0.3)
            a = r.t
            self.start_cont(r)
            r.until(lambda: f(r), 40)
            r.run(0.12)
            r.emg(True)
            t0 = r.t
            r.run(0.15)
            sol = {k: r.q[k] for k in ("P00020", "P00022", "P00023", "P00024")}
            if not active:
                r.run(0.6)
                r.emg(False)
                r.until(lambda: r.quiet(2.4), 150)
                n = self.expect_count(kinds)
                self.ok(f"비상정지 {name}: 정해진 구간이 아니면 무시", len(self.split(r, a)) == n and len(r.moves(a)) ==
                        sum(len(flow_order(self.s, bool(self.s.get("repeat")), k == self.s["eject"])) for k in kinds[:n]), len(r.moves(a)))
                continue
            r.run(4.0)
            now = {k: r.q[k] for k in sol}
            self.ok(f"비상정지 {name}: 모터·컨베이어 정지, 실린더 유지", now == sol and not r.lamp_any(("P00025", "P00026"), t0 + 0.2, r.t), (sol, now))
            if e.get("red"):
                half = .5 if e["red"] == "F00093" else 1.0
                self.ok(f"비상정지 {name}: 적색 {half}초 점멸", self.blinks(r, "적", (t0 + 0.2, r.t), half) and r.lamp(R, t0 + .2, r.t) not in ("on", "off"), r.lamp(R, t0 + .2, r.t))
            if e["zone"] == "all":
                self.ok(f"비상정지 {name}: 황·녹 소등", r.lamp(Y, t0 + .2, r.t) == "off" == r.lamp(G, t0 + .2, r.t))
            r.emg(False)
            t1 = r.t
            if e["mode"] == "resume":
                r.run(0.3)
                if "{컨베이어}" not in self.s["lamps"].get("적", []):
                    self.ok(f"해제 {name}: 적색 소등", not r.q[R])
                r.until(lambda: r.quiet(2.4), 150)
                n = self.expect_count(kinds)
                ej = [k for k in kinds[:n] if k == self.s["eject"]]
                st = [k for k in kinds[:n] if k != self.s["eject"]]
                self.boxes(r, ej, st, f"해제 {name}: 남은 동작을 이어서")
            else:
                if e.get("delay"):
                    r.run(e["delay"] - 0.3)
                    self.ok(f"해제 {name}: {e['delay']}초 전에는 그대로", {k: r.q[k] for k in sol} == sol)
                    r.run(0.6)
                else:
                    r.run(0.3)
                self.ok(f"해제 {name}: 초기화", r.until(lambda: r.quiet(1.0), 5) and not r.q[R] and not r.q[Y], r.q)
                r.run(2.4)
                self.ok(f"해제 {name}: 저절로 다시 시작하지 않음", r.quiet(2.4))
                r.p.work, r.p.belt = None, []        # 감독이 공작물을 치우고 다시 시작
                r.p.eject_box.clear(), r.p.store_box.clear(), r.p.faults.clear()
                r.p.mag[:] = ["금속"]
                r.run(0.3)
                r.press(PB2)
                r.until(lambda: r.quiet(2.4), 40)
                self.ok(f"해제 {name}: 다시 단속 가능", len(r.p.eject_box + r.p.store_box) == 1)

    # ── 테스트동작 중 비상정지 ──
    def estop_test(self):
        e = self.s["estop"]
        if e["zone"] != "all":
            return
        r = self.new()
        a = r.t
        r.press(PB1)
        r.until(lambda: len(r.moves(a)) >= 3, 20)
        r.run(0.1)
        r.emg(True)
        r.run(0.15)
        sol = {k: r.q[k] for k in ("P00020", "P00022", "P00023", "P00024")}
        r.run(4.0)
        self.ok("테스트 중 비상정지: 그 자리에 멈춤", sol == {k: r.q[k] for k in sol} and len(r.moves(a)) <= 4, r.moves(a))
        r.emg(False)
        total = sum(len(v) for v in self.s["test"]["moves"].values())
        self.ok("테스트 중 비상정지 해제 뒤 원위치", r.until(lambda: r.quiet(self.s["test"]["delay"][1] + 0.4), 40), r.q)
        if e["mode"] == "resume":
            self.ok("테스트 중 비상정지 해제: 이어서 끝까지", len(r.moves(a)) == total, len(r.moves(a)))
        a = r.t
        r.press(PB1)
        r.until(lambda: r.quiet(self.s["test"]["delay"][1] + 0.4), 40)
        self.ok("비상정지 뒤 테스트 다시 가능", len(r.moves(a)) == total, r.moves(a))

    def all(self, parts=("test_mode", "single", "cont", "pb3", "refill", "estop", "estop_test")):
        for p in parts:
            try:
                getattr(self, p)()
            except ConnectionError:
                raise
            except Exception as e:                # 시험 하나가 멈춰도 나머지는 계속
                self.ok(f"{p} 시험 진행", False, repr(e))
        return self.res


def r_mag(r, seg):
    return next(x["P00008"] for t, _, x in r.hist if t >= seg[0])


def _any(self, ks, a, b):
    return any(q[k] for t, q, _ in self.hist if a <= t <= b for k in ks)


Rig.lamp_any = _any


def offline(spec, programs, parts=None):
    t = Test(spec, lambda: SoftPlc(programs))
    return t.all(parts) if parts else t.all()
