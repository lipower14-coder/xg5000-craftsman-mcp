"""과제 사양(dict) → 래더 텍스트.  자동화설비기능사 컨베이어 장비 전용.

test  : {"moves": {"공급": [[1,"+"],[8,"-"]], ...}, "delay": [구간, 초], "lamps": {"황": [시작,끝], "녹": [시작,끝]}}
cycle : ["공급+", "지연1", "모터+", "가공+", ... "송출-", "컨+"]   (순서도 순서 그대로, 재질 판별 전까지)
repeat: {"from": i, "to": j, "when": "always"|"cont"}   cycle 의 i~j 단계를 2회 반복 (0부터)
eject : "금속" | "비금속"       배출박스로 보내는 재질
end   : {"type": "empty"} | {"type": "cycles", "n": 3} | {"type": "metal", "n": 2}
start_presses : 연속 시작에 필요한 PB3 횟수 (기본 1)
pb3   : null | "invert" | "force"   판별 전 PB3 처리,  pb3_when: "any" | "cont"
estop : {"mode": "init"|"resume", "delay": 2, "zone": "all"|"conveyor"|"motor", "red": "F00093"|"F00094"|null}
lamps : {"녹": [가지...], "황": [...], "적": [...]}   연속·단속 중 램프. 가지는 접점식. 아래 이름을 쓸 수 있다.
        {금속} {비금속} {연속} {매거진} {컨베이어} {순번>=n} {비금속>=n} {금속>=n} (판별 개수) {저장금속>=n} (배출박스) {저장비금속>=n} (저장박스) {반전} {0.5초} {1초}
"""
import re

CYL = {"공급": ("P00001", "P00000"), "가공": ("P00003", "P00002"), "송출": ("P00005", "P00004"), "배출": ("P00007", "P00006")}
SOL = {"가공": "P00022", "송출": "P00023", "배출": "P00024"}
LAMP = {"적": "P00027", "황": "P00028", "녹": "P00029"}
METAL, FLIP, EJECT, SEEN, LOOPED, LOOP = "M00040", "M00041", "M00042", "M00043", "M00044", "M00045"
ESTOP, INIT, CONT, HOME, CONV, ZONE = "M00050", "M00051", "M00060", "M00090", "M00046", "M00047"

IO_NAMES = {          # 변수 이름은 실제 입출력(P)에만 붙인다. M·T·D 에는 붙이지 않음 (사용자 요청)
    "P00000": "공급후진", "P00001": "공급전진", "P00002": "가공상승", "P00003": "가공하강", "P00004": "송출후진",
    "P00005": "송출전진", "P00006": "배출후진", "P00007": "배출전진", "P00008": "매거진", "P00009": "물건감지",
    "P0000A": "금속감지", "P0000C": "PB1", "P0000D": "PB2", "P0000E": "PB3", "P0000F": "비상정지",
    "P00020": "공급전진솔", "P00021": "공급후진솔", "P00022": "가공솔", "P00023": "송출솔", "P00024": "배출솔",
    "P00025": "가공모터", "P00026": "컨베이어", "P00027": "적색램프", "P00028": "황색램프", "P00029": "녹색램프",
}


def m(word_bit):
    return f"M{word_bit // 16:04d}{word_bit % 16:X}"


def _done(step):
    """그 동작이 끝났음을 알리는 접점 (없으면 바로 다음)"""
    k = re.match(r"(공급|가공|송출|배출)([+-])$", step)
    return CYL[k.group(1)][0 if k.group(2) == "+" else 1] if k else None


def build(spec):
    """→ (래더 텍스트, {디바이스: 변수이름})"""
    T, C, O = [], [], []
    es = spec["estop"]
    # ── 테스트 ──
    t = spec["test"]
    dk, ds = t["delay"]
    moves = {}
    for c, lst in t["moves"].items():
        for at, d in lst:
            moves.setdefault(at, []).append(c + d)
    for k in range(1, 9):
        if k not in moves and k != dk:
            raise ValueError(f"테스트 {k}~{k + 1} 구간에 동작도 지연도 없음")
    noinit = f" & !{INIT}" if es["mode"] == "init" else ""
    test_t = "T0000"
    T.append(f"^P0000C & {HOME} & !M00000 & !M00010 & !{CONT}{noinit} -> SET M00000  # PB1: 테스트 시작")
    T.append(f"{m(dk - 1)} -> TON {test_t} {int(ds * 10)}  # {dk}~{dk + 1} 구간 {ds}초")
    for k in range(1, 9):
        cond = [m(k - 1)] + [_done(x) for x in moves.get(k, [])] + ([test_t] if k == dk else [])
        act = ", ".join(moves.get(k + 1, [])) or (f"{ds}초 지연" if k + 1 == dk else "")
        T.append(f"{' & '.join(cond)} -> " + (f"SET {m(k)}  # {k + 1}단계: {act}" if k < 8 else "BRST M00000 8  # 끝"))
    # ── 단계 배정 ──
    cyc = spec["cycle"]
    st = [m(16 + i) for i in range(len(cyc))]
    B, EJ1, EJ2, END = (m(16 + len(cyc) + i) for i in range(5 - 1))
    n_stage = len(cyc) + 4
    if n_stage > 32:
        raise ValueError("사이클 단계가 너무 많음")
    run = st[0]
    conv = st[cyc.index("컨+")]
    base = [CONT, METAL, FLIP, SEEN, LOOPED]
    # ── 비상정지 ──
    zone = {"all": None, "conveyor": conv, "motor": ZONE}[es["zone"]]
    S = [f"P00000 & P00002 & P00004 & P00006 -> OUT {HOME}  # 원위치"]
    if es["zone"] == "motor":
        S.append(f"{st[cyc.index('모터+')]} & !{st[cyc.index('모터-')]} -> OUT {ZONE}  # 가공모터 구동·하강 구간")
    S.append(f"!P0000F{' & ' + zone if zone else ''} -> SET {ESTOP}  # 비상정지")
    if es["mode"] == "init":
        S.append(f"!P0000F -> RST {CONT}")
        if es.get("delay"):
            S.append(f"{ESTOP} & P0000F -> TON T0001 {es['delay'] * 10}  # 해제 {es['delay']}초 뒤 초기화")
            S.append(f"{ESTOP} & P0000F & T0001 -> SET {INIT}")
        else:
            S.append(f"{ESTOP} & P0000F -> SET {INIT}  # 해제하면 초기화")
        S += [f"{INIT} -> RST {ESTOP}", f"{INIT} -> BRST M00000 8", f"{INIT} -> BRST {run} {n_stage}",
              f"{INIT} -> BRST {METAL} 5", f"{INIT} & {HOME} -> RST {INIT}  # 원위치면 초기화 끝"]
    else:
        S.append(f"P0000F -> RST {ESTOP}  # 해제하면 이어서 동작")
    mcs = f"!{ESTOP} -> MCS 0  # 비상정지 중에는 단계 진행을 멈춤"      # 프로그램마다 MCSCLR 로 닫아야 함
    idle = f"!M00000 & !{run}{noinit}"
    # ── 단속 (연속·부가조건 포함) ──
    if spec.get("pb3"):
        w = f" & {CONT}" if spec.get("pb3_when") == "cont" else ""
        C.append(f"^P0000E & {run}{w} & !{B} -> SET {FLIP}  # 판별 전 PB3")
    if spec.get("start_presses", 1) > 1:
        C += [f"^P0000E & P00008 & {HOME} & {idle} & !{CONT} -> INCP D00003",
              f"[>= D00003 {spec['start_presses']}] & {idle} -> SET {CONT}  # PB3 {spec['start_presses']}회: 연속 시작",
              f"({CONT} | {run} | M00000) -> MOV 0 D00003"]
    else:
        C.append(f"^P0000E & P00008 & {HOME} & {idle} -> SET {CONT}  # PB3: 연속 시작")
    C.append(f"(^P0000D | {CONT}) & P00008 & {HOME} & {idle} -> SET {st[0]}  # PB2 또는 연속: {cyc[0]}")
    C.append(f"!{CONT} -> MOV 0 D00001")
    C.append(f"!{CONT} -> MOV 0 D00002")
    C.append(f"!{CONT} -> MOV 0 D00004")
    C.append(f"!{CONT} -> MOV 0 D00005")
    C.append(f"!{CONT} -> MOV 0 D00006")
    rep, tno = spec.get("repeat"), 10
    dev = {}
    for i, s in enumerate(cyc):
        if s.startswith("지연"):
            dev[i] = f"T{tno:04d}"
            C.append(f"{st[i]} -> TON {dev[i]} {int(float(s[2:]) * 10)}  # {s[2:]}초 지연")
            tno += 1
        cond = [st[i]] + [x for x in [_done(s) or dev.get(i)] if x]
        extra = ""
        if rep and i == rep["to"]:
            w = f" & {CONT}" if rep["when"] == "cont" else ""
            a = rep["from"]
            C += [f"{' & '.join(cond)}{w} & !{LOOPED} -> OUT {LOOP}  # 1회째 끝: 한 번 더",
                  f"{LOOP} -> SET {LOOPED}", f"{LOOP} -> BRST {st[a]} {i - a + 1}"]
        if i + 1 < len(cyc):
            C.append(f"{' & '.join(cond)} -> SET {st[i + 1]}  # {cyc[i + 1]}")
        else:
            C.append(f"{' & '.join(cond)} & {SEEN} & [>= D00010 10] -> SET {B}  # 물건감지 1초 뒤 재질 판별")
    C.append(f"{conv} & P00009 -> SET {SEEN}  # 물건감지 기억")
    C.append(f"{conv} & !{B} & P0000A -> SET {METAL}  # 금속 기억")
    C.append(f"!{SEEN} -> MOV 0 D00010")
    C.append(f"{SEEN} & ^F00091 -> INCP D00010  # 물건감지 후 이송 시간(0.1초)")
    mt, nm = ("", "!") if spec["eject"] == "금속" else ("!", "")
    if spec.get("pb3") == "invert":
        C.append(f"({mt}{METAL} & !{FLIP} | {nm}{METAL} & {FLIP}) -> OUT {EJECT}  # {spec['eject']} → 배출박스 (PB3 면 반대)")
    elif spec.get("pb3") == "force":
        C.append(f"({mt}{METAL} | {FLIP}) -> OUT {EJECT}  # {spec['eject']} 또는 PB3 → 배출박스")
    else:
        C.append(f"{mt}{METAL} -> OUT {EJECT}  # {spec['eject']} → 배출박스")
    C += [f"{B} & {CONT} -> INCP D00001  # 판별 개수",
          f"{B} & {CONT} & {METAL} -> INCP D00002  # 금속 개수",
          f"{B} & {CONT} & !{METAL} -> INCP D00004  # 비금속 개수",
          f"{B} & {EJECT} & [>= D00010 24] -> SET {EJ1}  # 배출 위치: 배출 전진",
          f"{EJ1} & P00007 -> SET {EJ2}  # 배출 후진", f"{EJ2} & {CONT} & {METAL} -> INCP D00005  # 배출박스에 저장된 금속", f"{EJ2} & P00006 -> SET {END}  # 배출 끝",
          f"{B} & !{EJECT} & [>= D00010 55] -> SET {END}  # 저장박스 저장 끝"]
    C.append(f"{END} & !{EJECT} & {CONT} & !{METAL} -> INCP D00006  # 저장박스에 저장된 비금속")
    e = spec["end"]
    if e["type"] == "empty":
        C.append(f"{END} & !P00008 -> RST {CONT}  # 매거진이 비면 연속 끝")
    else:
        C.append(f"{END} & [>= {'D00001' if e['type'] == 'cycles' else 'D00002'} {e['n']}] -> RST {CONT}  # "
                 + (f"{e['n']}사이클이면" if e["type"] == "cycles" else f"금속 {e['n']}개면") + " 연속 끝")
    C += [f"{END} -> BRST {METAL} 5", f"{END} -> BRST {run} {n_stage}  # 사이클 끝", "-> MCSCLR 0"]

    # ── 출력 ──
    def spans(c):
        o = []
        on = None
        for at, d in t["moves"].get(c, []):
            if d == "+":
                on = m(at - 1)
            else:
                o.append(f"{on} & !{m(at - 1)}")
        on = None
        for i, s in enumerate(cyc):
            if s == c + "+":
                on = st[i]
            elif s == c + "-":
                o.append(f"{on} & !{st[i]}")
        if c == "배출":
            o.append(f"{EJ1} & !{EJ2}")
        return o

    def rung(br, tail, out, note):
        br = [b for b in br if b]
        return f"({' | '.join(br)}){tail} -> OUT {out}  # {note}" if len(br) > 1 else f"{br[0]}{tail} -> OUT {out}  # {note}"
    O.append(rung(spans("공급"), "", "P00020", "공급 전진"))
    back = []
    for at, d in t["moves"]["공급"]:
        if d == "-":
            back.append(f"{m(at - 1)}" + (f" & !{m(at)}" if at < 8 else ""))
    i = cyc.index("공급-")
    back += [f"{st[i]} & !{st[i + 1]}"] + ([f"{INIT} & !P00000"] if es["mode"] == "init" else [])
    O.append(rung(back, "", "P00021", "공급 후진"))
    for c, lab in (("가공", "가공 하강"), ("송출", "송출 전진"), ("배출", "배출 전진")):
        O.append(rung(spans(c), "", SOL[c], lab))
    O.append(f"{st[cyc.index('모터+')]} & !{st[cyc.index('모터-')]} & !{ESTOP} -> OUT P00025  # 가공모터")
    O.append(f"{conv} & !{END} -> OUT {CONV}")
    O.append(f"{CONV} & !{ESTOP} -> OUT P00026  # 컨베이어")
    word = {"금속": f"{B} & {METAL}", "비금속": f"{B} & !{METAL}", "연속": CONT, "매거진": "P00008",
            "컨베이어": f"{CONV} & !{ESTOP}", "반전": FLIP, "0.5초": "F00093", "1초": "F00094", "비상": ESTOP}
    cnt = {"순번": "D00001", "금속": "D00002", "비금속": "D00004", "저장금속": "D00005", "저장비금속": "D00006"}

    def fill(b):
        b = re.sub(r"\{(순번|금속|비금속|저장금속|저장비금속)(>=|=)(\d+)\}", lambda k: f"[{k[2]} {cnt[k[1]]} {k[3]}]", b)
        return re.sub(r"\{([^}]+)\}", lambda k: word[k[1]], b)
    lamps = {k: [fill(b) for b in v] for k, v in spec.get("lamps", {}).items()}
    for L_, out in LAMP.items():
        br = []
        if L_ in t["lamps"]:
            a, z = t["lamps"][L_]
            br.append(m(a - 1) + (f" & !{m(z - 1)}" if z < 9 else ""))
        br += lamps.get(L_, [])
        tail = "" if L_ == "적" else f" & !{ESTOP}"
        if L_ == "적" and es.get("red"):
            br.append(f"{ESTOP} & {es['red']}")
        if br:
            O.append(rung(br, tail, out, {"적": "적색", "황": "황색", "녹": "녹색"}[L_] + " 램프"))
    for d in ("D00001", "D00002", "D00004", "D00005", "D00006"):      # 이 과제에서 비교하지 않는 개수는 뺀다
        if not any(re.search(rf"\[\S+ {d} ", x) for x in C + O):
            C = [x for x in C if not re.search(rf"(INCP|MOV 0) {d}\b", x)]
    text = "\n".join(["[테스트]"] + S + [mcs] + T + ["-> MCSCLR 0", "", "[단속]", mcs] + C + ["", "[출력]"] + O + ["-> END"])
    return text, dict(IO_NAMES)
