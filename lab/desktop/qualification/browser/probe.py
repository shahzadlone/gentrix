"""Synthetic data only. Run through run.sh on its private X server."""

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from time import monotonic, sleep

import run
from PIL import Image
from Xlib import X, display

SRC = Path(__file__).resolve().parent
OUT, EXT = map(Path, sys.argv[1:3])
STOCK = run.HERE
ENV = {k: os.environ[k] for k in ("TRIAL_QT", "TRIAL_CEF")}
PAGE = (SRC / "ledger.html").read_bytes()
SAMPLES = [(i, (37 * i + 13 * j + i * j) % 179 + 5) for i in range(48) for j in range(8)]
WORKER = b"""fetch('/readings').then(r => r.json()).then(rows => {
  const bins = Array(48).fill(0);
  for (const [station, flow] of rows) bins[station] += flow;
  const high = Math.max(...bins);
  postMessage({bins, high, peak:bins.indexOf(high)+1, total:rows.length});
});"""
PAYLOADS = {
    f"{role}/{n}": f"{role} batch {n}\n".encode() + json.dumps(SAMPLES).encode()
    for role in ("work", "review")
    for n in (1, 2)
}
PAYLOADS["original"] = b"previous survey\n"
PAYLOADS["work/3"] = b"flow log\n".ljust(524288, b".")


class Ledger(run.Guest):
    def do_GET(self):
        if self.path in ("/work", "/review"):
            self.server.loads.append(self.path[1:])
            data, mime = PAGE, "text/html; charset=utf-8"
        elif self.path == "/aggregate.js":
            data, mime = WORKER, "text/javascript"
        elif self.path == "/readings":
            data, mime = json.dumps(SAMPLES).encode(), "application/json"
        elif self.path.startswith("/data/") and self.path[6:] in PAYLOADS:
            self.server.requests.append(self.path[6:])
            data, mime = PAYLOADS[self.path[6:]], "text/plain"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        if self.path.startswith("/data/"):
            self.send_header("Content-Disposition", 'attachment; filename="release.txt"')
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'",
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.path == "/data/work/3":
            try:
                for offset in range(0, len(data), 32768):
                    self.wfile.write(data[offset : offset + 32768])
                    sleep(0.09)
            except (BrokenPipeError, ConnectionResetError):
                self.server.disconnected = True
        else:
            self.wfile.write(data)


def x(*args):
    subprocess.run(["xdotool", *map(str, args)], check=True)


def capture(name, x=0, y=0, w=1344, h=900):
    shot = root.get_image(x, y, w, h, X.ZPixmap, 0xFFFFFFFF)
    Image.frombytes("RGB", (w, h), shot.data, "raw", "BGRX").save(
        OUT / f"{name}.webp", lossless=True, method=2
    )


def window(other=None):
    for win in reversed(root.query_tree().children):
        if (
            win.id != other
            and win.get_attributes().map_state == X.IsViewable
            and win.get_geometry().width >= 500
        ):
            win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            conn.sync()
            return win


def files(work):
    result = []
    for path in sorted(work.rglob("*.txt")):
        if path.name.startswith(("export-", "release")):
            data = path.read_bytes()
            result.append(
                {
                    "slot": "assigned" if path.name.startswith("export-") else "suggested",
                    "bytes": len(data),
                    "payload": next((key for key, value in PAYLOADS.items() if value == data), "different"),
                }
            )
    return result


def journey(server, desk, host, extended, result):
    tag = result["trial"]
    (desk.work / "release.txt").write_bytes(PAYLOADS["original"])
    desk.attach(host)
    main = run.wait_for(window, "studio")
    geometry = main.get_geometry()
    if geometry.x or geometry.y or geometry.border_width:
        main.configure(x=0, y=0, border_width=0)
        conn.sync()
    pending = []
    rects = {}

    def receive(kind, role="work", timeout=3):
        deadline = monotonic() + timeout
        while True:
            for index, event in enumerate(pending):
                if event["role"] == role and event["event"] == kind:
                    return pending.pop(index)
            try:
                message = server.events.get(timeout=max(0, deadline - monotonic()))
            except Empty:
                raise TimeoutError(f"{role} {kind}") from None
            rects[message["role"]] = message.pop("rects")
            result["events"].append(message)
            pending.append(message)

    def click(key, role="work"):
        a, b = rects[role][key]
        sleep(0.10)
        x("mousemove", 240 + 550 * (role == "review") + a, 66 + b, "click", 1)

    for role in ("work", "review"):
        receive("loaded", role)
    sleep(0.45)
    for role, note in [("work", "alpine"), ("review", "harbor")]:
        click("open", role)
        receive("opened", role)
        click("note", role)
        x("type", "--delay", 32, note)
        click("save", role)
        receive("saved", role)
        for key in ["back", "forward"]:
            click(key, role)
            receive("history", role)
        click("reload", role)
        receive("reload", role)
        try:
            receive("loaded", role, 2)
        except TimeoutError:
            result.setdefault("missingReload", []).append(role)
    for role in ("work", "review"):
        click("notify", role)
        receive("asked", role)
        try:
            receive("permission", role, 1.5)
        except TimeoutError:
            result.setdefault("pendingPermission", []).append(role)
    sleep(0.20)
    capture(tag, 240, 66, 1100, 480)
    result["exports"] = []
    for role in ["work", "work", "review"] + (["work"] if extended else []):
        click("export", role)
        ev = receive("export", role)
        sleep(1.8 if ev["count"] == 3 else 0.65)
        result["exports"].append(
            {
                "trigger": f"{role}/{ev['count']}",
                "files": files(desk.work),
                "requests": server.requests.copy(),
                "partials": len(list(desk.work.rglob("*.crdownload"))),
            }
        )
    result["documentRequests"] = server.loads.copy()
    if not extended:
        return
    # The sidecar has no keyboard shortcut protocol. Use a one-shot host gesture.
    click("note")
    x("type", "--delay", 35, "live")
    sleep(0.2)
    capture(tag + "-draft", 240, 66, 1100, 480)
    if host in ("rune", "gpui"):
        (desk.work / "inspect-work").touch()
        x("mousemove", 256, 79, "click", 1)
    else:
        x("key", "F8")
    inspector = run.wait_for(lambda: window(main.id), "inspector window", 4)
    inspector.configure(x=0, y=0, width=1000, height=670, stack_mode=X.Above)
    conn.sync()
    sleep(1.25)
    capture(tag + "-opened", 0, 0, 1000, 670)
    x("mousemove", 150, 14, "click", 1)
    sleep(0.4)
    x("type", "--delay", 35, 'reportNote(document.querySelector("input").value)')
    x("key", "Return")
    sleep(0.45)
    capture(tag + "-console", 0, 0, 1000, 150)
    receive("console")


if os.environ.get("DISPLAY") != ":197" or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != ":197":
    raise SystemExit("Use run.sh")
conn = display.Display()
root = conn.screen().root
results = {
    "samples": len(SAMPLES),
    "payloads": {
        k: {"bytes": len(v), "sha256": hashlib.sha256(v).hexdigest()} for k, v in PAYLOADS.items()
    },
    "trials": [],
}
for host in sys.argv[3:] or run.CLIENTS:
    for extended in (False, True):
        os.environ.update(ENV)
        run.HERE = STOCK
        if extended:
            os.environ.update(TRIAL_QT=str(EXT / "qt/gentrix-qt"), TRIAL_CEF=str(EXT / "host/cef-host"))
            run.HERE = EXT
        tag = host + ("-extension" if extended else "-stock")
        result = {"trial": tag, "events": []}
        results["trials"].append(result)
        print(tag, flush=True)
        with (
            ThreadingHTTPServer(("127.0.0.1", 0), Ledger) as server,
            (OUT / f"{tag}.log").open("wb") as log,
        ):
            server.record = True
            server.events = Queue()
            server.requests = []
            server.disconnected = False
            server.loads = []
            server.origin = f"http://127.0.0.1:{server.server_port}"
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with run.workspace(server, log) as desk:
                    try:
                        journey(server, desk, host, extended, result)
                    except TimeoutError as err:
                        result["timeout"] = str(err)
                        capture(tag + "-timeout")
                        print("timeout:", err)
                    desk.detach()
                    if extended:
                        progress = result["cancelAfterBytes"] = []
                        if host == "qt":
                            while not desk.events.empty():
                                message = desk.events.get_nowait()
                                if message.startswith("LAB_CANCEL "):
                                    progress.append(int(message.split()[1]))
                        else:
                            log.flush()
                            with Path(log.name).open("rb") as lines:
                                denials = 0
                                for line in lines:
                                    if match := re.search(rb"LAB_CANCEL (\d+)", line):
                                        progress.append(int(match[1]))
                                    denials += line.count(b"LAB_DENY")
                            if host in ("rune", "gpui"):
                                result["explicitDenials"] = denials
                        result["streamDisconnected"] = server.disconnected
            finally:
                server.shutdown()
                (OUT / "results.json").write_text(json.dumps(results, indent=2) + "\n")
