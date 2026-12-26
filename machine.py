"""가상 컨베이어 장비 + 가상 XGB PLC + XGT 통신. 모두 비트 사전 {"P00000": 0/1} 로 주고받는다."""
import socket, struct

IN = [f"P0000{i:X}" for i in range(16)]
OUT = [f"P0002{i:X}" for i in range(16)]


class Plant:
    """유니티 시뮬레이터에서 측정한 동작 시간을 쓰는 장비 모형."""
    STROKE = {"공급": 0.42, "가공": 0.58, "송출": 0.68, "배출": 0.52}
    S2, S3, EJECT, STORE = (1.20, 2.10), (1.38, 1.95), (3.44, 4.16), 5.40

    def __init__(self):
        self.pos = dict.fromkeys(self.STROKE, 0.0)
        self.feed_dir = 0
        self.mag, self.work, self.belt = [], None, []
        self.eject_box, self.store_box, self.faults = [], [], []
        self.drilled = False
        self.btn = {"P0000C": 0, "P0000D": 0, "P0000E": 0, "P0000F": 1}
        self.blip = 0.0

    def load(self, *kinds):
        self.mag += kinds

    def step(self, dt, q):
        g = lambda a: q.get(a, 0)
        if g("P00020") and g("P00021"):
            self.faults.append("SOL1·SOL2 동시 ON")
        if g("P00020") and not g("P00021"):
            self.feed_dir = 1
        elif g("P00021"):
            self.feed_dir = -1
        cmd = {"공급": self.feed_dir, "가공": 1 if g("P00022") else -1, "송출": 1 if g("P00023") else -1, "배출": 1 if g("P00024") else -1}
        for c, d in cmd.items():
            old = self.pos[c]
            new = self.pos[c] = min(1.0, max(0.0, old + d * dt / self.STROKE[c]))
            if c == "공급" and old < 0.7 <= new and self.mag:
                if self.work:
                    self.faults.append("가공 위치에 공작물이 있는데 또 공급")
                self.work, self.drilled, self.blip = self.mag.pop(0), False, 0.05
            if c == "송출" and old < 0.95 <= new and self.work:
                self.belt.append([self.work, 0.0])
                self.work = None
            if c == "배출" and old < 0.6 <= new:
                for w in [w for w in self.belt if self.EJECT[0] <= w[1] <= self.EJECT[1]]:
                    self.belt.remove(w)
                    self.eject_box.append(w[0])
        if self.work and self.pos["가공"] > 0.95 and g("P00025"):
            self.drilled = True
        self.blip = max(0.0, self.blip - dt)
        if g("P00026"):
            for w in list(self.belt):
                w[1] += dt
                if w[1] >= self.STORE:
                    self.belt.remove(w)
                    self.store_box.append(w[0])
        return self.inputs()

    def inputs(self):
        x = {}
        for i, c in enumerate(self.STROKE):
            x[f"P0000{2 * i}"] = int(self.pos[c] <= 0.02)
            x[f"P0000{2 * i + 1}"] = int(self.pos[c] >= 0.98)
        on = lambda r, k=None: int(any(r[0] <= w[1] <= r[1] and (k is None or w[0] == k) for w in self.belt))
        x["P00008"] = int(bool(self.mag) and self.blip == 0)
        x["P00009"] = on(self.S2)
        x["P0000A"] = on(self.S3, "금속")
        x["P0000B"] = 0
        x.update(self.btn)
        return x


class SoftPlc:
    """생성한 래더를 그대로 스캔하는 가상 PLC (빠른 시험용)."""
    CLOCK = {"F00091": 0.1, "F00093": 1.0, "F00094": 2.0}

    def __init__(self, programs):
        self.rungs = [r for p in programs for r in p.rungs]
        self.b, self.d, self.acc, self.last, self.t = {}, {}, {}, {}, 0.0

    def _w(self, s):
        return self.d.get(s, 0) if s[0] == "D" else int(s)

    def _c(self, c, key):
        if c[0] == "cmp":
            a, z = self._w(c[2]), self._w(c[3])
            return a >= z if c[1] == ">=" else a == z
        v = bool(self.b.get(c[1], 0))
        if c[0] == "^":
            old, self.last[key] = self.last.get(key, True), v
            return v and not old
        return v != (c[0] == "!")

    def _brst(self, dev, n):
        a = int(dev[1:5]) * 16 + int(dev[5], 16)
        for i in range(a, a + n):
            self.b[f"M{i // 16:04d}{i % 16:X}"] = 0

    def scan(self, dt, x):
        self.t += dt
        self.b.update(x)
        for f, p in self.CLOCK.items():
            self.b[f] = int(self.t % p < p / 2)
        mcs = True
        for i, r in enumerate(self.rungs):
            ev = lambda cs, k: all([self._c(c, (i, k, j)) for j, c in enumerate(cs)])
            on = (any([ev(b, k) for k, b in enumerate(r.group)]) if r.group else True) & ev(r.series, -1)
            if r.op == "MCS":
                mcs = on
                continue
            if r.op == "MCSCLR":
                mcs = True
                continue
            on = bool(on and mcs)
            a = r.args
            if r.op == "OUT":
                self.b[a[0]] = int(on)
            elif r.op == "TON":
                self.acc[i] = self.acc.get(i, 0) + dt if on else 0
                self.b[a[0]] = int(on and self.acc[i] >= int(a[1]) / 10)
            elif r.op == "INCP":
                if on and not self.last.get(i):
                    self.d[a[0]] = self.d.get(a[0], 0) + 1
                self.last[i] = on
            elif on:
                if r.op in ("SET", "RST"):
                    self.b[a[0]] = int(r.op == "SET")
                elif r.op == "MOV":
                    self.d[a[1]] = self._w(a[0])
                elif r.op == "BRST":
                    self._brst(a[0], int(a[1]))
        return {k: self.b.get(k, 0) for k in OUT}


class Xgt:
    """XG5000 시뮬레이터(127.0.0.1:2004) 워드 읽기·쓰기."""

    def __init__(self, host="127.0.0.1", port=2004):
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("실물 PLC 에는 연결하지 않습니다 (시뮬레이터 전용)")
        self.s = socket.create_connection((host, port), timeout=2)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.inv = 0

    def _recv(self, n):
        b = b""
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c:
                raise ConnectionError("시뮬레이터 연결이 끊김")
            b += c
        return b

    def _go(self, body, size):
        self.inv = self.inv + 1 & 0xFFFF
        self.s.sendall(b"LSIS-XGT\0\0\0\0\xa0\x33" + struct.pack("<HHH", self.inv, len(body), 0) + body)
        self._recv(20)
        r = self._recv(8)
        if r[6] | r[7] << 8:
            raise IOError(f"XGT 오류 0x{r[6] | r[7] << 8:04X}")
        return r + self._recv(size - 8)

    def read(self, names):
        out = []
        for k in range(0, len(names), 12):
            part = names[k:k + 12]
            body = struct.pack("<HHHH", 0x54, 2, 0, len(part)) + b"".join(struct.pack("<H", len(n)) + n.encode() for n in part)
            r = self._go(body, 10 + 4 * len(part))
            out += [struct.unpack_from("<H", r, 12 + 4 * i)[0] for i in range(len(part))]
        return out

    def write(self, name, v):
        self._go(struct.pack("<HHHHH", 0x58, 2, 0, 1, len(name)) + name.encode() + struct.pack("<HH", 2, v), 10)

    def running(self):
        return bool(self.read(["%FW0"])[0] & 1)

    def scan(self, x):
        self.write("%PW0", sum(v << i for i, v in enumerate(x.get(k, 0) for k in IN)))
        w = self.read(["%PW2"])[0]
        return {k: w >> i & 1 for i, k in enumerate(OUT)}

    def close(self):
        self.s.close()
