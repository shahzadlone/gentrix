"""Launch an interactive Gentrix desktop trial. No simulated terminals or agent turns."""

import argparse
import json
import os
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from shutil import which

HERE = Path(__file__).resolve().parent
PAGE = (HERE / "guest.html").read_bytes()
CLIENTS = ("qt", "electron", "rune")
AVAILABLE = (*CLIENTS, "gpui", "gtk")


class Guest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ("/work", "/review"):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.server.page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(self.server.page)

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != "/observe"
            or self.headers.get("Origin") != self.server.origin
            or not 0 < size <= 8192
        ):
            self.send_error(400)
            return
        data = self.rfile.read(size)
        if self.server.record:
            self.server.events.put(json.loads(data))
        self.send_response(204)
        self.end_headers()


@contextmanager
def site(record=False, page=PAGE):
    with ThreadingHTTPServer(("127.0.0.1", 0), Guest) as server:
        server.page = page
        server.origin = f"http://127.0.0.1:{server.server_port}"
        server.events = Queue()
        server.record = record
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


def wait_for(test, reason, seconds=8):
    deadline = time.monotonic() + seconds
    while not (value := test()):
        if time.monotonic() >= deadline:
            raise TimeoutError(reason)
        time.sleep(0.005)
    return value


def setup(work):
    # Keep credentials, shell startup files and agent configuration outside the user's home.
    (work / "bin").mkdir()
    codex = which("codex")
    if not codex:
        raise FileNotFoundError("Install Codex CLI for the agent pane")
    (work / "bin/codex").symlink_to(Path(codex).resolve(strict=True))
    (work / ".codex").mkdir()
    (work / ".codex/config.toml").write_text("""check_for_update_on_startup = false
model_provider = "local"
sandbox_mode = "read-only"
[model_providers.local]
name = "Local"
base_url = "http://127.0.0.1:11434/v1"
wire_api = "responses"
[analytics]
enabled = false
""")
    (work / "trails.py").write_text("""# Ridgeline   /   route planner

TRAILS = [
    ("Skyline Trail", 5.5, 1700),
    ("Panorama Point", 4.2, 1270),
]

for name, miles, climb in TRAILS:
    print(f"{name:<20} {miles} miles  +{climb} ft")
""")


def launch(argv, work, env, log):
    return subprocess.Popen(
        argv,
        cwd=work,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=log,
        text=True,
        bufsize=1,
        start_new_session=True,
        env=env,
    )


def send(proc, line):
    print(line, file=proc.stdin, flush=True)


def stop(proc):
    if proc.poll() is None:
        try:
            send(proc, "quit")
            proc.wait(timeout=6)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()
    proc.stdin.close()


class Desk:
    """Only one frontend can be attached. A reconnect requests both authoritative grids."""

    def __init__(self, work, server, log):
        self.work = work
        self.server = server
        self.log = log
        self.frames = [None, None]
        self.output = ["", ""]
        self.last_change = [0.0, 0.0]
        self.app = None
        self.lock = threading.Lock()
        self.events = Queue()
        self.session = launch([os.environ["TRIAL_OWNER"]], work, os.environ, log)
        self.reader = threading.Thread(target=self.project, daemon=True)
        self.reader.start()

    def project(self):
        for line in self.session.stdout:
            fields = line.rstrip().split()
            index = int(fields[1])
            if fields[0] == "closed":
                self.events.put(line.strip())
                continue
            prefix = " ".join(fields[:5])
            with self.lock:
                text = bytes.fromhex(fields[4]).decode()
                if text != self.output[index]:
                    self.last_change[index] = time.monotonic()
                    self.output[index] = text
                self.frames[index] = {
                    "shell": int(fields[5]),
                    "foreground": int(fields[6]),
                    "alternate": fields[7] == "true",
                    "history": int(fields[8]),
                    "grid": prefix,
                }
                if self.app:
                    try:
                        send(self.app, prefix)
                    except BrokenPipeError:
                        self.app = None

    def start(self):
        wait_for(lambda: all("gentrix $" in x for x in self.output), "shell prompt")
        self.write(0, "vim -Nu NONE -i NONE -n trails.py\r")
        self.write(1, "codex --no-daemon --no-alt-screen\r")
        wait_for(lambda: self.frames[0]["alternate"] and "Skyline Trail" in self.output[0], "Vim grid")
        wait_for(
            lambda: (
                "OpenAI Codex" in self.output[1] and self.frames[1]["foreground"] != self.frames[1]["shell"]
            ),
            "Codex grid",
            15,
        )

    def write(self, index, text):
        send(self.session, f"{index} {text.encode().hex()}")

    def attach(self, name):
        if self.app is not None:
            raise ValueError("already attached")
        env = dict(
            os.environ,
            HOME=str(self.work),
            TRIAL_DIR=str(self.work),
            TRIAL_URL=self.server.origin,
            TRIAL_STREAM="1",
            TRIAL_RATE60="1",
            RUNE_PRESENT_MODE="mailbox",
            RUNE_UNIX_BACKEND="x11",
            QT_QPA_PLATFORM="xcb",
            QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1",
            QT_IM_MODULE="compose",
            QTWEBENGINE_CHROMIUM_FLAGS="--force-renderer-accessibility",
        )
        if name == "electron":
            argv = [
                env.get("TRIAL_ELECTRON", "electron"),
                "--force-renderer-accessibility",
                str(HERE / "electron/main.cjs"),
            ]
        else:
            argv = [env["TRIAL_" + name.upper()]]
        self.events = Queue()
        self.process = launch(argv, self.work, env, self.log)
        self.relay = threading.Thread(target=self.consume, args=(self.process,), daemon=True)
        self.relay.start()
        self.expect("ready", 15)
        with self.lock:
            self.app = self.process
            send(self.session, "snapshot")

    def forward(self, proc, payload):
        # Caller holds the same lock as attach/detach and snapshot delivery.
        if self.app is proc:
            send(self.session, payload)

    def consume(self, proc):
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("key "):
                with self.lock:
                    self.forward(proc, line[4:])
            else:
                self.events.put(line)
        self.events.put("exited")

    def expect(self, expected, timeout=4):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msg = self.events.get(timeout=max(0.01, deadline - time.monotonic()))
            if msg == expected:
                return
            if msg.startswith(("closed", "exited")):
                raise RuntimeError(f"waiting for {expected}: {msg}")
        raise TimeoutError(expected)

    def detach(self):
        with self.lock:
            self.app = None
        stop(self.process)
        self.relay.join(timeout=2)
        if self.process.returncode:
            raise RuntimeError(f"desktop exit {self.process.returncode}")

    def close(self):
        try:
            if getattr(self, "process", None) and self.process.poll() is None:
                self.detach()
        finally:
            stop(self.session)
            self.reader.join(timeout=2)


@contextmanager
def workspace(server, log, desk_type=Desk):
    with tempfile.TemporaryDirectory(prefix="gentrix-") as root:
        work = Path(root)
        setup(work)
        desk = desk_type(work, server, log)
        try:
            desk.start()
            yield desk
        finally:
            desk.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=AVAILABLE)
    args = parser.parse_args()
    with site() as server, workspace(server, None) as desk:
        desk.attach(args.host)
        print(
            "Disposable real shell, not a sandbox. Ctrl+C here ends both sessions. Codex uses localhost only."
        )
        try:
            desk.process.wait()
        except KeyboardInterrupt:
            pass
