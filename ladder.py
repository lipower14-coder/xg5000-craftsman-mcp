"""래더 텍스트 ↔ 내부 모델 ↔ XG5000 프로젝트(.xgwx).

래더 텍스트 한 줄 = 렁 하나
    (^P0000D | M00060) & P00008 & !M00000 -> SET M00010
    M00011 -> TON T0010 10
    [>= D00001 3] & M0002F -> RST M00060
접점: X = a접점, !X = b접점, ^X = 양변환(상승) 접점, [>= A B] = 비교
병렬 묶음 ( | ) 은 렁의 맨 앞에 하나만 쓸 수 있다. '#' 뒤는 설명.
출력: OUT / SET / RST 디바이스, TON, MOV, INCP, BRST, MCS, MCSCLR, END
"""
import base64, bz2, gzip, io, re, struct, uuid, zipfile, zlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

TEMPLATE = Path(__file__).with_name("template.xgwx")
CONTACT = {"": 6, "!": 7, "^": 8}
COIL = {"OUT": 0x0E, "SET": 0x10, "RST": 0x11}
FUNC = {"TON": (0x391, 2), "MOV": (0x94, 2), "BRST": (0x165, 2), "MCS": (0x66, 1), "MCSCLR": (0x67, 1),
        "INCP": (0x1D2, 1), "END": (0, 0)}
CMP = {">=": 0x4EC, "=": 0x4E6}
BIT = re.compile(r"^(?:[PMKLF]\d{4}[0-9A-F]|T\d{4})$")
WORD = re.compile(r"^(?:D\d{5}|\d+)$")


class LadderError(ValueError):
    pass


@dataclass
class Rung:
    group: list          # 병렬 가지들. 가지 = 접점 목록
    series: list         # 뒤에 직렬로 붙는 접점들
    op: str
    args: list
    comment: str = ""
    text: str = ""


@dataclass
class Program:
    name: str
    rungs: list = field(default_factory=list)


def _contact(s):
    s = s.strip()
    m = re.match(r"^\[\s*(>=|=)\s+(\S+)\s+(\S+)\s*\]$", s)
    if m:
        for a in m.groups()[1:]:
            if not WORD.match(a):
                raise LadderError(f"비교 값이 잘못됨: {a}")
        return ("cmp",) + m.groups()
    m = re.match(r"^([!^]?)(\w+)$", s)
    if not m or not BIT.match(m.group(2)):
        raise LadderError(f"접점을 읽을 수 없음: {s!r} (P/M/F 는 5자리, 예: P0000C, M00010)")
    return (m.group(1), m.group(2))


def _series(s):
    return [_contact(c) for c in s.split("&") if c.strip()]


def parse_rung(line):
    text, _, comment = line.partition("#")
    if "->" not in text:
        raise LadderError(f"'->' 가 없음: {line!r}")
    left, right = text.split("->", 1)
    left, p = left.strip(), right.split()
    if not p:
        raise LadderError(f"출력이 없음: {line!r}")
    group, series = [], left
    if left.startswith("("):
        end = left.index(")")
        group = [_series(b) for b in left[1:end].split("|")]
        if any(not b for b in group):
            raise LadderError(f"빈 병렬 가지: {line!r}")
        series = left[end + 1:]
    if "(" in series or "|" in series:
        raise LadderError(f"병렬 묶음은 렁 맨 앞에 하나만 가능: {line!r}")
    series = _series(series)
    op, args = p[0], p[1:]
    if op in COIL:
        if len(args) != 1 or not BIT.match(args[0]) or args[0][0] in "TF":
            raise LadderError(f"코일 디바이스가 잘못됨: {line!r}")
    elif op in FUNC:
        if len(args) != FUNC[op][1]:
            raise LadderError(f"{op} 피연산자 수가 맞지 않음: {line!r}")
    else:
        raise LadderError(f"지원하지 않는 명령: {op}")
    if not group and not series and op not in ("END", "MCSCLR"):
        raise LadderError(f"접점이 없음: {line!r}")
    if len(group) == 1:
        series, group = group[0] + series, []
    if _cells(series) + max([_cells(b) for b in group] or [0]) > 27:
        raise LadderError(f"가로로 너무 긴 렁: {line!r}")
    return Rung(group, series, op, args, comment.strip(), text.strip())


def parse_programs(text):
    """'[프로그램이름]' 줄로 나눈 전체 텍스트 → Program 목록"""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^\[([^\s\]>=]+)\]$", s)
        if m:
            out.append(Program(m.group(1)))
            continue
        if not out:
            raise LadderError("첫 줄은 [프로그램이름] 이어야 함")
        try:
            out[-1].rungs.append(parse_rung(s))
        except (LadderError, ValueError) as e:
            raise LadderError(f"{n}번째 줄: {e}") from None
    if not out:
        raise LadderError("프로그램이 없음")
    if not out[-1].rungs or out[-1].rungs[-1].op != "END":
        out[-1].rungs.append(parse_rung("-> END"))
    return out


def lint(programs):
    """이중 코일, 중복 타이머, 쓰이지 않는 조건 등 실수하기 쉬운 것을 찾는다."""
    msg, outs, timers, driven, used = [], {}, {}, set(), set()
    for p in programs:
        ops = [r.op for r in p.rungs]
        if ops.count("MCS") != ops.count("MCSCLR"):
            msg.append(f"{p.name}: MCS 와 MCSCLR 은 같은 프로그램 안에서 짝이 맞아야 함")
        for i, r in enumerate(p.rungs):
            where = f"{p.name} {i}번 렁"
            for c in [c for b in r.group for c in b] + r.series:
                if c[0] != "cmp":
                    used.add((c[1], where))
            if r.op == "OUT":
                if r.args[0] in outs:
                    msg.append(f"이중 코일 {r.args[0]}: {outs[r.args[0]]} / {where}")
                outs[r.args[0]] = where
            if r.op in COIL:
                driven.add(r.args[0])
                if r.args[0][:5] == "P0000":
                    msg.append(f"입력 {r.args[0]} 에 출력함: {where}")
            if r.op == "TON":
                if r.args[0] in timers:
                    msg.append(f"타이머 중복 {r.args[0]}: {timers[r.args[0]]} / {where}")
                timers[r.args[0]] = where
                driven.add(r.args[0])
    for d, where in sorted(used):
        if d[0] in "MT" and d not in driven:
            msg.append(f"켜는 곳이 없는 {d}: {where}")
    return msg


# ───────── 이진 형식 ─────────
def _s(t):
    return b"\xff\xfe\xff" + bytes([len(t)]) + t.encode("utf-16le")


def _pos(x, row):
    return struct.pack("<I", row << 10 | x)


def _cells(cs):
    return sum(3 if c[0] == "cmp" else 1 for c in cs)


def _func(x, row, name, args, code, attr):
    toks = [name] + list(args)
    at = struct.pack("<I", attr)
    b = b"\x00\x22\0\0\0" + _pos(x, row) + b"\x01\0" + at + struct.pack("<I", code) + _s(",".join(toks))
    b += struct.pack("<H", len(toks))
    for i, t in enumerate(toks):
        b += _pos(x + 3 * i, row) + (b"\x01\0" if i == 0 else b"\0\0") + at + _s(t)
    n = 1
    for i in range(1, len(toks)):
        kind = 0x24 if i == len(toks) - 1 else 0x23
        b += bytes([i]) + struct.pack("<I", kind) + _pos(x, row)
        n += 1
    return b, n


def _contacts(cs, x, row):
    b, n = b"", 0
    for c in cs:
        if c[0] == "cmp":
            fb, fn = _func(x, row, c[1], c[2:], CMP[c[1]], 0)
            b, n, x = b + fb, n + fn, x + 9
        else:
            b += b"\xff" + struct.pack("<I", CONTACT[c[0]]) + _pos(x, row) + b"\x01\0\0\0\0\0" + _s(c[1])
            n, x = n + 1, x + 3
    return b, n, x


def _wire(x, end, row):
    return b"\xff\x02\0\0\0" + _pos(x, row) + b"\0" * 6 + _pos(end, row)


def _encode(prog):
    row, body = 0, b""
    for idx, r in enumerate(prog.rungs):
        branches = r.group or [[]]
        width = max(_cells(b) for b in branches)
        lines = len(branches)
        body += struct.pack("<IIH", idx, 0, lines)
        for k, br in enumerate(branches):
            y = row + k
            b, n, x = _contacts(br, 1, y)
            xl = 1 + 3 * (width - 1)
            last = 1
            if lines > 1:
                if x <= xl:                      # 짧은 가지는 가로선으로 채움
                    b, n = b + _wire(x, xl, y), n + 1
                if k > 0:
                    b, n = b + b"\x01\0\0\0\0" + _pos(xl + 2, y - 1), n + 1
                    last = xl + 1
                if k < lines - 1:
                    b += b"\0" * 5 + b"\x02\0" + _pos(xl + 2, y) + b"\0" * 6 + _pos(xl + 1, y + 1) + b"\0" * 6
                    n, last = n + 1, xl + 2
                x = xl + 3
            start = 0x5E
            if k == 0:
                sb, sn, x = _contacts(r.series, x, y)
                b, n = b + sb, n + sn
                last = max(x - 3, 1)
                start = 0x5E if r.op in COIL else 0x5E - 3 * len(r.args)
                b, n = b + _wire(x, start - 3, y), n + 1
                if r.op in COIL:
                    b += b"\xff" + struct.pack("<I", COIL[r.op]) + _pos(0x5E, y) + b"\x01\0\x20\0\0\0" + _s(r.args[0])
                    n += 1
                else:
                    fb, fn = _func(start, y, r.op, r.args, FUNC[r.op][0], 0x20)
                    b, n = b + fb, n + fn
            body += struct.pack("<I", y) + b"\xff\x43" + b"\0" * 11 + b"\x27\0\0\0" + _pos(start, y) + _pos(0x5E, y) \
                + _pos(last, y) + struct.pack("<H", n) + b
        row += lines
    return struct.pack("<IHH", 0, row, len(prog.rungs)) + body


def _b64(raw):
    return base64.b64encode(bz2.compress(raw)).decode()


def _symbols(names):
    b = b""
    for dev, name in names.items():
        idx = int(dev[1:5]) * 16 + int(dev[5], 16)
        b += _s("SV5.0") + _s(name) + _s(dev[0]) + struct.pack("<I", idx) + _s("BIT") + _s("") + _s("") \
            + b"\0\0\0\0" + _s("[0:0]")
    return b


def write_xgwx(path, programs, symbols=None, title=None):
    """Program 목록을 XG5000 프로젝트로 저장. symbols = {디바이스: 변수이름}"""
    raw = TEMPLATE.read_bytes()
    d = zlib.decompressobj(31)
    xml = (d.decompress(raw[138:]) + d.flush()).decode("utf-8")
    tail = d.unused_data
    n = struct.unpack("<I", tail[4:8])[0]
    dt = 'dt:dt="bin.base64" xmlns:dt="urn:schemas-microsoft-com:datatypes"'
    ps = ""
    for p in programs:
        g = str(uuid.uuid4())
        ps += (f'<Program Task="스캔 프로그램" Version="256" LocalVariable="0" Kind="0" InstanceName="" Comment="" '
               f'ObjectId="{g}" FindProgram="1" FindVar="1" Encrytption="">{escape(p.name)}<Body UniqueDocId="{g}">'
               f'<LDRoutine BinaryEncoded="1"><ProgramData Version="LD VER 1.1" ProjectType="1" ENOControlOption="0" '
               f'Compressed="1" {dt}>{_b64(_encode(p))}</ProgramData><OnlineUploadData Compressed="1" {dt}>'
               f'QlpoORdyRThQkAAAAAA=</OnlineUploadData></LDRoutine></Body><RungTable BinaryEncoded="1">'
               f'<RungTableData dt:dt="bin.base64" Compressed="1" xmlns:dt="urn:schemas-microsoft-com:datatypes">'
               f'</RungTableData></RungTable></Program>')
    xml = re.sub(r"<Programs>.*?</Programs>", lambda _: f"<Programs>{ps}</Programs>", xml, flags=re.S)
    names = symbols or {}
    if len(set(names.values())) != len(names):
        raise LadderError("변수 이름이 겹침")
    xml = re.sub(r'<Symbols Count="\d+"([^>]*)>[^<]*</Symbols>',
                 lambda m: f'<Symbols Count="{len(names)}"{m.group(1)}>{_b64(_symbols(names))}</Symbols>', xml)
    title = title or Path(path).stem
    xml = re.sub(r"(<Project [^>]*>)[^<]*", lambda m: m.group(1) + escape(title), xml, count=1)
    gz = gzip.compress(xml.encode("utf-8"), mtime=0)
    empty = b"XG\x05\x06" + b"\0" * 18          # 컴파일 캐시는 비워 두면 XG5000 이 다시 만든다
    head = raw[:64] + struct.pack("<I", sum(gz) + len(gz)) + raw[68:134]     # 체크섬 = 바이트 합 + 길이
    out = head + struct.pack("<I", len(gz)) + gz + tail[:4] + struct.pack("<I", len(empty)) + empty + tail[8 + n:]
    Path(path).write_bytes(out)
    return path


# ───────── 읽기 (생성·저장된 파일 확인용) ─────────
def read_xgwx(path):
    """프로젝트의 프로그램을 {이름: [줄마다 (종류, 위치, 글자)]} 로 되돌린다."""
    raw = Path(path).read_bytes()
    xml = zlib.decompressobj(31).decompress(raw[138:]).decode("utf-8")
    out = {}
    for m in re.finditer(r"<Program Task=[^>]*>([^<]*)<Body.*?<ProgramData[^>]*>([^<]*)<", xml, re.S):
        b = bz2.decompress(base64.b64decode(m.group(2)))
        items = []
        for q in re.finditer(rb"\xff([\x06\x07\x08\x0e\x10\x11])\0\0\0(....)\x01\0....\xff\xfe\xff(.)", b, re.S):
            pos = struct.unpack("<I", q.group(2))[0]
            k = q.group(3)[0]
            items.append((q.group(1)[0], pos >> 10, pos & 1023, b[q.end():q.end() + 2 * k].decode("utf-16le")))
        for q in re.finditer(rb"\x00\x22\0\0\0(....)\x01\0.{8}\xff\xfe\xff(.)", b, re.S):
            pos = struct.unpack("<I", q.group(1))[0]
            k = q.group(2)[0]
            items.append((0x22, pos >> 10, pos & 1023, b[q.end():q.end() + 2 * k].decode("utf-16le")))
        out[m.group(1)] = sorted(items, key=lambda i: (i[1], i[2]))
    return out
