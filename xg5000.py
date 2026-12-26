"""XG5000 창을 앞으로 가져오지 않고 제어 (메뉴 명령을 창 메시지로 보냄). Windows 전용."""
import ctypes, os, subprocess, time
from ctypes import wintypes as w
from pathlib import Path

EXE = Path(os.environ.get("XG5000_EXE", r"C:\XG5000\XG5000.exe"))
SHOW = 4                                         # 4 = 활성화하지 않고 표시, 7 = 최소화
CMD = {"save": 791, "close": 799, "check": 876, "run": 826, "stop": 827, "simulator": 856, "monitor": 833}
u = ctypes.WinDLL("user32", use_last_error=True)
ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, ctypes.c_void_p, w.UINT, w.UINT, ctypes.c_void_p]


def _text(h):
    b = ctypes.create_unicode_buffer(4096)
    u.SendMessageTimeoutW(h, 0x0D, 4096, ctypes.cast(b, ctypes.c_void_p), 2, 500, None)
    return b.value


def _cls(h):
    b = ctypes.create_unicode_buffer(128)
    u.GetClassNameW(h, b, 128)
    return b.value


def windows(pid):
    """그 프로세스의 보이는 최상위 창 [(핸들, 클래스, 제목)]"""
    out = []

    def f(h, _):
        p = w.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            out.append((h, _cls(h), _text(h)))
        return True
    u.EnumWindows(ENUM(f), 0)
    return out


def children(h):
    out = []
    u.EnumChildWindows(h, ENUM(lambda c, _: out.append((c, _cls(c), _text(c), u.GetDlgCtrlID(c))) or True), 0)
    return out


def _pids(image):
    o = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"], capture_output=True, stdin=subprocess.DEVNULL).stdout.decode("cp949", "replace")
    return {int(x.split('","')[1]) for x in o.splitlines() if x.startswith('"' + image)}


def full_speed(pid):
    """창이 가려져 있어도 윈도우가 그 프로세스를 절전(느린 실행)시키지 않게 한다."""
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = w.HANDLE
    k32.SetProcessInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k32.SetPriorityClass.argtypes = [w.HANDLE, w.DWORD]
    k32.CloseHandle.argtypes = [w.HANDLE]
    h = k32.OpenProcess(0x200, False, pid)
    if not h:
        return False
    st = (w.ULONG * 3)(1, 5, 0)                 # 버전, 제어할 항목(실행 속도·타이머), 끔
    ok = k32.SetProcessInformation(h, 4, st, ctypes.sizeof(st))
    k32.SetPriorityClass(h, 0x20)               # 보통
    k32.CloseHandle(h)
    return bool(ok)


class Xg5000:
    def __init__(self):
        self.proc = None
        self.old_sim = set()

    @property
    def pid(self):
        return self.proc.pid if self.proc and self.proc.poll() is None else None

    def open(self, path, timeout=60, offscreen=False):
        """새 XG5000 을 (관리자 권한 없이, 최소화 상태로) 띄워 프로젝트를 연다. 사용자가 띄운 XG5000 은 건드리지 않는다."""
        if self.pid:
            raise RuntimeError("이미 이 MCP 가 연 XG5000 이 있음. 먼저 닫으세요")
        if _pids("SimCore.exe"):
            raise RuntimeError("XG5000 시뮬레이터가 이미 켜져 있습니다. 포트(2004)가 겹치므로 먼저 꺼 주세요")
        self.old_sim = _pids("SimCore.exe")
        si = subprocess.STARTUPINFO()
        si.dwFlags, si.wShowWindow = 1, SHOW
        self.proc = subprocess.Popen([str(EXE), str(Path(path).resolve())], stdin=subprocess.DEVNULL, cwd=EXE.parent, startupinfo=si,
                                     env={**os.environ, "__COMPAT_LAYER": "RunAsInvoker"})
        full_speed(self.proc.pid)
        end = time.time() + timeout
        stem = Path(path).stem
        while time.time() < end:
            time.sleep(0.5)
            if self.proc.poll() is not None:
                raise RuntimeError("XG5000 이 바로 종료됨")
            if self.dialogs():
                break
            if self.main() and stem in _text(self.main()):
                if offscreen:                    # 시험용 창을 사용자가 자기 창으로 알고 닫지 않게 화면 밖에 둔다 (활성화하지 않음)
                    u.SetWindowPos(self.main(), 0, 12000, 0, 0, 0, 0x0015)
                time.sleep(1.5)
                break
        return self.status()

    def main(self):
        for h, c, t in windows(self.pid or -1):
            if c != "#32770" and "XG5000" in t:
                return h

    def dialogs(self):
        return [(h, t, [x for x in children(h)]) for h, c, t in windows(self.pid or -1) if c == "#32770"]

    def status(self):
        return {"pid": self.pid, "창": _text(self.main()) if self.main() else None,
                "대화상자": [{"제목": t, "내용": [x[2] for x in ch if x[2].strip()]} for _, t, ch in self.dialogs()]}

    def sims(self):
        """이 XG5000 이 켠 시뮬레이터 (열기 전에 있던 것은 제외)"""
        return _pids("SimCore.exe") - self.old_sim

    def command(self, name):
        h = self.main()
        if not h:
            raise RuntimeError("XG5000 창이 없음")
        u.PostMessageW(h, 0x111, CMD[name], 0)

    def answer(self, *labels):
        """열린 대화상자에서 이름이 맞는 버튼을 누른다."""
        for h, t, ch in self.dialogs():
            for c, cls, txt, cid in ch:
                if cls == "Button" and txt.replace("&", "").split("(")[0].strip() in labels:
                    u.PostMessageW(c, 0xF5, 0, 0)
                    return f"{t}: {txt}"

    def check(self, timeout=20):
        """모든 프로그램을 검사(컴파일)하고 결과 글을 돌려준다."""
        self.command("check")
        end = time.time() + timeout
        while time.time() < end and not self.dialogs():
            time.sleep(0.2)
        for _, _, ch in self.dialogs():
            for c, _, _, i in ch:
                if i == 3761:                    # 모든 프로그램
                    u.PostMessageW(c, 0xF5, 0, 0)
        time.sleep(0.3)
        self.answer("확인")
        while time.time() < end:
            time.sleep(0.4)
            for c, cls, _, i in children(self.main()):
                if cls == "SysListView32" and i == 32849:
                    rows = list_rows(c, self.pid)
                    if any("오류 " in x and "경고 " in x and "개," in x for x in rows[-3:]):
                        return "\n".join(x for x in rows if x.strip())
        raise RuntimeError(f"검사 결과를 읽지 못함: {self.status()}")

    def log(self):
        for c, cls, t, i in children(self.main() or 0):
            if cls == "Edit" and i == 32849 and "LSPLC" in t:
                return t
        return ""

    def simulate(self, timeout=60, first=45):
        """시뮬레이터를 켜고 → 프로그램 쓰기 → RUN. 창이 최소화돼 있으면 접속이 실패하므로 일반 창(비활성)이어야 한다."""
        from machine import Xgt
        reply = {"쓰기": "확인", "XG5000": "확인", "에러/경고": "닫기"}
        self.command("simulator")
        end, seen, wrote, asked = time.time() + timeout, [], False, 0
        first += time.time()                     # 이때까지 '쓰기' 창이 안 뜨면 접속 실패로 본다
        fast = set()
        while time.time() < end:
            time.sleep(0.4)
            for p in ([] if fast else self.sims()):
                full_speed(p) and fast.add(p)
            for h, t, ch in self.dialogs():
                body = " ".join(x[2] for x in ch)
                if not t and not body.strip():       # 뜨는 중이거나 진행 표시용 빈 창
                    continue
                name = t.split(" - ")[0]
                if "경과 시간" in body or "중..." in t + body:      # 진행 창은 기다린다
                    break
                if "못했습니다" in body or "할 수 없습니다" in body or name not in reply:
                    raise RuntimeError(f"XG5000: {t}: {body[:300]}")
                seen.append(f"{t}: {body[:60]}")
                wrote |= "완료했습니다" in body
                self.answer("예") or self.answer(reply[name])
                time.sleep(0.6)
                break
            else:
                if "접속이 실패" in self.log()[-60:]:
                    raise ConnectionError("시뮬레이터 접속 실패")
                if not seen and time.time() > first:
                    raise ConnectionError("시뮬레이터 접속 실패 (응답 없음)")
                if not wrote:
                    continue
                try:
                    x = Xgt()
                    on = x.running()
                    x.close()
                except OSError:
                    continue
                if on:
                    return "RUN"
                if time.time() - asked > 4:
                    self.command("run")
                    asked = time.time()
        raise RuntimeError(f"시뮬레이터가 RUN 이 되지 않음: {seen} {self.log()[-200:]}")

    def start(self, path, check=True, tries=4, offscreen=False):
        """열기 → 프로그램 검사 → 시뮬레이터 RUN.  SimCore 초기화가 가끔 수십 초 걸려 접속이 실패하므로 그때는 새로 연다."""
        for i in range(tries):
            self.open(path, offscreen=offscreen)
            res = self.check() if check else ""
            try:
                self.simulate(first=18)
                return res
            except ConnectionError:
                self.close()
                if i == tries - 1:
                    raise

    def close(self):
        """이 MCP 가 띄운 XG5000 만 저장하지 않고 닫는다."""
        if not self.pid:
            return
        if "접속 되었" in self.log()[-60:]:
            self.command("simulator")            # 시뮬레이터 끝
            time.sleep(2)
        u.PostMessageW(self.main() or 0, 0x10, 0, 0)
        end = time.time() + 12
        while time.time() < end and self.pid:
            time.sleep(0.4)
            self.answer("아니요", "아니오", "No") or self.answer("닫기") or self.answer("확인", "예")
        if self.pid:
            self.proc.terminate()
        self.proc = None
        time.sleep(1)
        for p in _pids("SimCore.exe") - self.old_sim:      # 이번에 새로 뜬 시뮬레이터가 남아 있으면 정리 (남으면 다음 접속이 실패)
            subprocess.run(["taskkill", "/F", "/PID", str(p)], capture_output=True, stdin=subprocess.DEVNULL)


# ───────── 다른 프로세스의 목록 읽기 (프로그램 검사 결과) ─────────
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.OpenProcess.restype = w.HANDLE
k.VirtualAllocEx.restype = ctypes.c_void_p
k.VirtualAllocEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD, w.DWORD]
k.VirtualFreeEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD]
for _f in (k.WriteProcessMemory, k.ReadProcessMemory):
    _f.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
k.CloseHandle.argtypes = [w.HANDLE]


class _LVITEM(ctypes.Structure):                 # 32비트 프로그램(XG5000)의 LVITEMW
    _fields_ = [("mask", w.UINT), ("iItem", ctypes.c_int), ("iSubItem", ctypes.c_int), ("state", w.UINT), ("stateMask", w.UINT),
                ("pszText", ctypes.c_uint32), ("cchTextMax", ctypes.c_int), ("rest", ctypes.c_byte * 40)]


def _send(h, msg, a=0, b=0):
    r = ctypes.c_size_t()
    u.SendMessageTimeoutW(h, msg, a, ctypes.c_void_p(b), 2, 2000, ctypes.byref(r))
    return r.value


def list_rows(h, pid, cols=4):
    n = _send(h, 0x1004)
    p = k.OpenProcess(0x38, False, pid)
    mem = k.VirtualAllocEx(p, None, 4096, 0x3000, 4)
    out = []
    try:
        for i in range(min(n, 500)):
            row = []
            for c in range(cols):
                it = _LVITEM(mask=1, iItem=i, iSubItem=c, pszText=mem + 256, cchTextMax=1500)
                k.WriteProcessMemory(p, mem, ctypes.byref(it), ctypes.sizeof(it), None)
                ln = _send(h, 0x1073, i, mem)
                b = ctypes.create_string_buffer(3000)
                k.ReadProcessMemory(p, mem + 256, b, 3000, None)
                row.append(b.raw[:2 * ln].decode("utf-16le", "replace"))
            out.append(" ".join(x for x in row if x.strip()))
    finally:
        k.VirtualFreeEx(p, mem, 0, 0x8000)
        k.CloseHandle(p)
    return out
