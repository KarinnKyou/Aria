
from __future__ import annotations

import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
HOST = "127.0.0.1"
PORT = 0
BASE = ""
TASK_SECONDS = 6.0
TTS_MS_PER_CHAR = 10

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + (f"   {detail}" if detail else ""))
    return bool(ok)



def request(method: str, path: str, body: dict | None = None, timeout: float = 10):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            payload = json.loads(raw) if "json" in ctype and raw else raw
            return resp.status, payload
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        return None, str(exc)


def get(path: str, timeout: float = 10):
    return request("GET", path, None, timeout)


def post(path: str, body: dict | None = None, timeout: float = 10):
    return request("POST", path, body if body is not None else {}, timeout)



class SSE:

    def __init__(self, last_event_id: str | None = None, timeout: float = 30) -> None:
        headers = {"Accept": "text/event-stream"}
        if last_event_id:
            headers["Last-Event-ID"] = last_event_id
        request_ = urllib.request.Request(BASE + "/events", headers=headers)
        self._resp = urllib.request.urlopen(request_, timeout=timeout)
        self.status = self._resp.status
        self.content_type = self._resp.headers.get("Content-Type", "")
        self._lock = threading.Lock()
        self._events: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        eid = event = data = None
        try:
            for raw in self._resp:
                if self._stop.is_set():
                    break
                line = raw.decode("utf-8").rstrip("\r\n")
                if os.environ.get("ARIA_M1_DEBUG_LINES"):
                    print(f"      [raw] {line!r}", file=sys.stderr)
                if line == "":
                    if event:
                        try:
                            payload = json.loads(data) if data else None
                        except json.JSONDecodeError:
                            payload = data
                        with self._lock:
                            self._events.append({"id": eid, "event": event, "data": payload})
                        if os.environ.get("ARIA_M1_DEBUG"):
                            print(f"      [sse] {eid} {event}", file=sys.stderr)
                    eid = event = data = None
                    continue
                if line.startswith(":"):
                    continue
                key, _, value = line.partition(": ")
                if key == "id":
                    eid = value
                elif key == "event":
                    event = value
                elif key == "data":
                    data = value
        except (OSError, ValueError, AttributeError):
            return

    def snapshot(self) -> list[dict]:
        with self._lock:
            return list(self._events)

    def close(self) -> None:
        self._stop.set()
        try:
            sock = self._resp.fp.raw._sock  # type: ignore[attr-defined]
            sock.shutdown(socket.SHUT_RDWR)
            sock.close()
        except (AttributeError, OSError):
            pass
        self._thread.join(timeout=2)
        try:
            self._resp.close()
        except (OSError, ValueError):
            pass


def wait_for(sse: SSE, pred, timeout: float = 15) -> dict | None:
    end = time.time() + timeout
    while time.time() < end:
        for event in sse.snapshot():
            if pred(event):
                return event
        time.sleep(0.02)
    return None


def wait_after(sse: SSE, marker: dict | None, pred, timeout: float = 15) -> dict | None:
    end = time.time() + timeout
    while time.time() < end:
        events = sse.snapshot()
        try:
            start = events.index(marker) + 1 if marker is not None else 0
        except ValueError:
            start = 0
        for event in events[start:]:
            if pred(event):
                return event
        time.sleep(0.02)
    return None


class Autoplay:

    def __init__(self, sse: SSE) -> None:
        self.sse = sse
        self.acked: set[str] = set()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            for event in self.sse.snapshot():
                if event["event"] != "speech.chunk":
                    continue
                utt = event["data"]["utterance_id"]
                if utt in self.acked:
                    continue
                self.acked.add(utt)
                post(f"/utterance/{utt}/done")
            time.sleep(0.02)

    def stop(self) -> None:
        self._stop.set()



def pick_free_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((HOST, port)) != 0


def kill_port(port: int) -> None:
    listing = subprocess.run(
        ["pwsh", "-NoProfile", "-Command",
         f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue "
         f"| Select-Object -ExpandProperty OwningProcess -Unique"],
        capture_output=True, text=True,
    )
    for token in (listing.stdout or "").split():
        if token.isdigit():
            subprocess.run(["taskkill", "/F", "/PID", token], capture_output=True)


def wait_port_free(port: int, timeout: float = 10) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if port_free(port):
            return True
        time.sleep(0.1)
    return False


class Backend:
    def __init__(self, port: int, workdir: pathlib.Path) -> None:
        self.port = port
        self.workdir = workdir
        self.log_path = workdir / "backend.log"
        self.proc: subprocess.Popen | None = None
        self._log = None

    def __enter__(self):
        env = dict(os.environ)
        env.update({
            "ARIA_DB": str(self.workdir / "aria.db"),
                "ARIA_AUDIO_DIR": str(self.workdir / "audio"),
            "ARIA_TASK_SECONDS": str(TASK_SECONDS),
            "ARIA_TTS_MS_PER_CHAR": str(TTS_MS_PER_CHAR),
            "ARIA_CHUNK_DELAY_MS": "5",
            "ARIA_LLM": os.environ.get("ARIA_LLM", "fake"),
            "ARIA_TTS": os.environ.get("ARIA_TTS", "fake"),
        })
        self._log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [str(PYTHON), "-m", "uvicorn", "src.backend.main:app",
             "--host", HOST, "--port", str(self.port)],
            cwd=str(ROOT), env=env,
            stdout=self._log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        return self

    def ready(self, timeout: float = 25) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.proc is not None and self.proc.poll() is not None:
                return False
            if get("/health", timeout=1)[0] == 200:
                return True
            time.sleep(0.1)
        return False

    def __exit__(self, *exc):
        if self.proc is not None and self.proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                           capture_output=True)
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if not wait_port_free(self.port, timeout=5):
            kill_port(self.port)
            wait_port_free(self.port, timeout=5)
        if self._log is not None:
            self._log.close()



def criterion_1_start() -> bool:
    print("\n[1] 启动后端并下发页面")
    status, page = get("/")
    ok_page = status == 200 and "M1 PROBE" in str(page)
    ok_health = get("/health")[0] == 200
    return record("启动后端并下发页面", ok_page and ok_health,
                  f"GET / -> {status}")


def criterion_2_turn() -> bool:
    print("\n[2] 一次输入走完 thinking、speaking、idle")
    sse = SSE()
    autoplay = Autoplay(sse)
    ok = True
    try:
        snap = wait_for(sse, lambda e: e["event"] == "aria.state", 5)
        started = time.time()
        status, receipt = post("/turn", {"text": "integration check"})
        received = wait_for(sse, lambda e: e["event"] == "turn.received", 5)
        done = wait_after(sse, received, lambda e: (
            e["event"] == "aria.state" and e["data"]["state"] == "idle"
        ), 15)
        elapsed_ms = 1000 * (time.time() - started)
        events = sse.snapshot()
    finally:
        autoplay.stop()
        sse.close()

    names = [e["event"] for e in events]
    states = [e["data"]["state"] for e in events if e["event"] == "aria.state"]
    delta_text = "".join(e["data"]["delta"] for e in events if e["event"] == "text.delta")
    done_text = next((e["data"]["text"] for e in events if e["event"] == "text.done"), "")

    ok &= record("连接先收到当前状态快照", snap is not None and snap["data"]["state"] == "idle")
    ok &= record("受理立即返回 turn_id", status == 200 and str(receipt.get("turn_id", "")).startswith("turn_"))
    ok &= record("状态序 thinking → speaking → idle", states == ["idle", "thinking", "speaking", "idle"], str(states))
    ok &= record("文本增量拼回 text.done 全文", bool(done_text) and delta_text == done_text,
                 repr(delta_text[:40]))
    ok &= record("事件序 received → done → chunk → speech.done → idle",
                 names.index("turn.received") < names.index("text.done")
                 < names.index("speech.chunk") < names.index("speech.done") == len(names) - 2)
    ok &= record("回传驱动收尾，最终 idle", done is not None, f"{elapsed_ms:.0f} ms")
    return bool(ok)


def criterion_3_concurrent_input() -> bool:
    print("\n[3] 生成期间可以继续接受新输入")
    sse = SSE()
    autoplay = Autoplay(sse)
    ok = True
    try:
        wait_for(sse, lambda e: e["event"] == "aria.state", 5)

        results: dict[str, int | None] = {}

        def fire(text: str) -> None:
            results[text] = post("/turn", {"text": text})[0]

        threads = [threading.Thread(target=fire, args=(f"parallel {i}",)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        ok &= record("并发两轮都返回 200", all(code == 200 for code in results.values()),
                     str(results))
        done = wait_for(sse, lambda e: e["event"] == "text.done", 10)
        ok &= record("并发后仍有轮次完成", done is not None)
        ok &= record("之后状态回到 idle",
                     wait_after(sse, done, lambda e: e["event"] == "aria.state"
                                and e["data"]["state"] == "idle", 10) is not None)
    finally:
        autoplay.stop()
        sse.close()

    post("/probe/reset")
    return bool(ok)


def criterion_5_suites() -> bool:
    print("\n[4] 集成测试全绿")
    ok = True
    for label, args in (
        ("verify.py", [sys.executable, "verify.py"]),
        ("pytest", [sys.executable, "-m", "pytest", "-q"]),
    ):
        proc = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        lines = (proc.stdout or "").strip().splitlines()
        ok &= record(f"{label} 退出码 0", proc.returncode == 0,
                     f"{proc.returncode}，{lines[-1][:50] if lines else ''}")
    return bool(ok)


def criterion_6_reconnect() -> bool:
    print("\n[5] 断线重连后状态可校准")
    ok = True
    post("/probe/reset")
    sse = SSE()
    try:
        snap = wait_for(sse, lambda e: e["event"] == "aria.state", 5)
        ok &= record("重连前收到快照", snap is not None and snap["data"]["state"] == "idle")

        post("/probe/event", {"action": "user_input", "text": "reconnect"})
        thinking = wait_for(sse, lambda e: e["event"] == "aria.state"
                            and e["data"]["state"] == "thinking", 5)
        last_id = thinking["id"] if thinking else None
        ok &= record("断线前收到 thinking 与事件 id", thinking is not None and bool(last_id))
    finally:
        sse.close()

    post("/probe/event", {"action": "text_done"})
    status, state = get("/state")
    ok &= record("断线期间状态改为 speaking", status == 200 and state["state"] == "speaking",
                 str(state))

    sse2 = SSE(last_event_id=last_id)
    try:
        replayed = wait_for(sse2, lambda e: e["event"] == "aria.state"
                            and e["data"]["state"] == "speaking", 5)
        ok &= record("带 Last-Event-ID 补上了错过的事件", replayed is not None)
        latest = [e["data"] for e in sse2.snapshot() if e["event"] == "aria.state"][-1]
        ok &= record("流内最新状态与 GET /state 一致", latest["state"] == state["state"],
                     f"流 {latest['state']}，GET {state['state']}")
    finally:
        sse2.close()

    post("/probe/reset")
    return bool(ok)



def main() -> int:
    global PORT, BASE

    PORT = pick_free_port()
    BASE = f"http://{HOST}:{PORT}"

    (ROOT / "var" / "tmp").mkdir(parents=True, exist_ok=True)
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="m1_verify_", dir=ROOT / "var" / "tmp"))
    print(f"端口 {PORT}，临时目录 {workdir}")

    with Backend(PORT, workdir) as backend:
        if not backend.ready():
            print("\n后端没有起来。日志末尾：")
            text = backend.log_path.read_text(encoding="utf-8", errors="replace")
            print("\n".join(text.splitlines()[-20:]))
            return 1
        print(f"后端就绪：{BASE}")

        for name, check in (
            ("[1] 启动", criterion_1_start),
            ("[2] 单轮", criterion_2_turn),
            ("[3] 并发输入", criterion_3_concurrent_input),
            ("[4] 回归", criterion_5_suites),
            ("[5] 重连", criterion_6_reconnect),
        ):
            started = time.time()
            check()
            print(f"  （{name} 耗时 {time.time() - started:.1f} s）")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [name for name, ok, _ in RESULTS if not ok]
    print("\n" + "=" * 60)
    print(f"通过 {passed}/{len(RESULTS)}")
    if failed:
        print("失败项：" + "；".join(failed))
        print(f"后端日志：{workdir / 'backend.log'}")
        return 1

    shutil.rmtree(workdir, ignore_errors=True)
    print("五条判据全过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
