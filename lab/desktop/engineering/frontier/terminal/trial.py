"""Private Linux/X11 study; requires matching keeper, workbench and window."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess as sp
import sys
from time import monotonic_ns, sleep

from PIL import Image, ImageChops
from Xlib import X, XK
from Xlib.ext import xtest

import history

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "workbench"))
from journey import workspace, wait_for
from window_trial import seat


class Shell:
    def __init__(self, trial):
        self.link = trial.start(bare=True)
        self.home = trial.root / "home"
        self.control = socket.socket(socket.AF_UNIX)
        self.control.settimeout(4)
        self.control.connect(str(trial.root / "control"))
        self.reader = self.control.makefile("rb")
        joined = self.ask(f"join-v1 0 {trial.epoch}").split()
        assert joined[:2] == ["screen", trial.epoch]
        self.bash = int(joined[6])
        self.tty = os.open(f"/proc/{self.bash}/fd/0", os.O_RDONLY | os.O_NOCTTY)
        self.keeper = int(Path(f"/proc/{self.bash}/stat").read_text().split()[3])
        grant = self.ask("size " + joined[5]).split()
        assert grant[0] == "granted"
        self.size = grant[1]
        self.until(lambda p: p["text"].startswith("lab $"))
        state = self.link.act("take")
        self.writer = dict(grant=state["grant"], revision=state["revision"])

    def close(self):
        os.close(self.tty)
        self.reader.close()
        self.control.close()

    def ask(self, line):
        self.control.sendall((line + "\n").encode())
        return self.reader.readline().decode().rstrip("\n")

    def send(self, text):
        self.link.act("send", **self.writer, text=text)

    def pane(self):
        return self.link.state()["panes"][0]

    def until(self, check):
        deadline = monotonic_ns() + 3_000_000_000
        while True:
            pane = self.pane()
            if check(pane):
                return pane
            if monotonic_ns() >= deadline:
                raise TimeoutError(pane["text"][:250], pane["text"][-250:])
            sleep(0.0005)

    def resize(self, w, h):
        start = monotonic_ns()
        assert self.ask(f"resize {self.size} {w} {h}") == "resized"
        reply = monotonic_ns()
        pane = self.pane()
        end = monotonic_ns()
        assert (pane["grid"]["cols"], pane["grid"]["rows"]) == (w, h)
        assert os.get_terminal_size(self.tty) == (w, h)
        return pane, [round((t - start) / 1e6, 3) for t in (reply, end)]


@contextmanager
def window(trial, display, conn, images):
    app = sp.Popen([trial.bin / "window", trial.root / "workspace"],
                   env=dict(os.environ, DISPLAY=display, QT_QPA_PLATFORM="xcb",
                            QT_SCALE_FACTOR="1", LIBGL_ALWAYS_SOFTWARE="1",
                            DBUS_SESSION_BUS_ADDRESS="disabled:"))
    try:
        def locate():
            assert app.poll() is None
            return next((w for w in conn.screen().root.query_tree().children
                         if w.get_attributes().map_state == X.IsViewable and w.get_geometry().width > 700), None)

        win = wait_for(locate, "workbench window")
        win.configure(x=0, y=0, width=1380, height=920)
        win.set_input_focus(X.RevertToParent, X.CurrentTime)
        conn.sync()

        def capture(label):
            sleep(0.36)  # > two 150 ms UI polls. Outside latency measurements.
            w, h = win.get_geometry().width, win.get_geometry().height
            raw = win.get_image(0, 0, w, h, X.ZPixmap, 0xFFFFFFFF)
            image = Image.frombytes("RGB", (w, h), raw.data, "raw", "BGRX")
            assert image.getextrema()[1][1] > 180 and app.poll() is None
            image.save(images / (label + ".webp"), lossless=True)
            return image

        yield win, app.pid, capture
    finally:
        app.terminate()
        app.wait(timeout=4)


def sample(pid):
    root = Path(f"/proc/{pid}")
    stat = (root / "stat").read_text().split()
    status = (root / "status").read_text()
    rss = int(re.search(r"VmRSS:\s+(\d+)", status)[1])
    return int(stat[13]) + int(stat[14]), rss


def load(shell, pids, mode, capture=None):
    shell.send("source load.bash " + mode)
    shell.until(lambda p: p["text"].startswith("READY"))
    then = [sample(pid) for pid in pids]
    tokens = [f"probe-{i:02d}" for i in range(16)]
    latencies, counters = [], []
    start = monotonic_ns()
    for token in tokens:
        sleep(0.018)
        sent = monotonic_ns()
        shell.send(token)
        accepted = monotonic_ns()
        seen = shell.until(lambda p: p["text"].startswith("Bash received  " + token + "\n"))
        observed = monotonic_ns()
        latencies.append([round((t-sent)/1e6, 3) for t in (accepted, observed)])
        if mode != "quiet":
            counters.append(int(re.findall(r"(?m)^(\d{6})  Café", seen["text"])[-1]))
    if capture:
        capture("traffic")
    end = monotonic_ns()
    now = [sample(pid) for pid in pids]
    shell.send("finish")
    shell.until(lambda p: p["text"].startswith("COMPLETE") and "lab $" in p["text"])
    assert (shell.home / "input").read_text().splitlines() == tokens
    output = json.loads((shell.home / "traffic").read_text())
    assert output.pop("start") < start < end < output.pop("end")
    hz = os.sysconf("SC_CLK_TCK")
    procs = {name: dict(cpu_ms=round((b[0] - a[0]) * 1000 / hz, 2), rss_kib=[a[1], b[1]])
             for name, a, b in zip(pids.values(), then, now)}
    advanced = sum(a < b for a, b in zip(counters, counters[1:]))
    assert mode == "quiet" or advanced > 0
    return dict(mode=mode, samples_ms=latencies, advanced=advanced,
                sample_ms=round((end-start)/1e6, 2), processes=procs, **output)


def keyboard(shell, trial, conn, win, mode):
    # Use XTEST only on the authenticated private Xvfb created by seat().
    def keys(*names):
        codes = [conn.keysym_to_keycode(XK.string_to_keysym(k)) for k in names]
        assert all(codes)
        for code in codes:
            xtest.fake_input(conn, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(conn, X.KeyRelease, code)
        conn.sync()

    def painted(rgb):
        crop = win.get_image(212, 112, 100, 48, X.ZPixmap, 0xFFFFFFFF)
        return crop.data.count(bytes(reversed(rgb))) >= 100

    shell.send("source load.bash " + mode)
    shell.until(lambda p: p["text"].startswith("READY"))
    shell.link.act("release")
    wait_for(lambda: trial.inventory()[0].split()[4] == "free", "workspace writer released")
    keys("Control_L", "Shift_L", "t")
    wait_for(lambda: trial.inventory()[0].split()[4] == "held", "Qt writer")
    keys("Control_L", "l")
    observations, tokens = [], []
    colors = {"amber": (232, 164, 29), "teal": (29, 164, 232)}
    for token, delay in zip(list(colors) * 3, (17, 73, 116, 29, 59, 103)):
        sleep(delay / 1000)
        for ch in token:
            keys(ch)
        assert not painted(colors[token])
        start = monotonic_ns()
        keys("Return")
        while not painted(colors[token]):
            if monotonic_ns() - start > 1_000_000_000:
                raise TimeoutError(token, shell.pane()["text"][:150])
            sleep(0.002)
        observations.append(round((monotonic_ns() - start) / 1e6, 2))
        assert "Bash received  " + token in shell.pane()["text"].splitlines()[0]
        tokens.append(token)
    for ch in "finish":
        keys(ch)
    keys("Return")
    shell.until(lambda p: p["text"].startswith("COMPLETE") and "lab $" in p["text"])
    keys("Control_L", "Shift_L", "t")
    wait_for(lambda: trial.inventory()[0].split()[4] == "free", "Qt writer released")
    shell.writer["grant"] = shell.link.act("take")["grant"]
    assert (shell.home / "input").read_text().splitlines() == tokens
    traffic = json.loads((shell.home / "traffic").read_text())
    return dict(mode=mode, paint_ms=observations, rows=traffic["rows"], duration_ms=traffic["duration_ms"])


def replay(shell, direct):
    # The PTY translates LF into CRLF. Pause before Bash prints another prompt.
    source = list(history.records(True))
    (shell.home / "rows").write_bytes(b"\n".join(source))
    shell.resize(120, 40)
    rss = [sample(shell.keeper)[1]]
    shell.send(r"stty -echo; printf '\033[2J\033[3J\033[H'; cat rows; read -r; stty echo")
    pane = shell.until(lambda p: p["text"].endswith(source[-1].decode() + "\n"))
    rows = pane["text"].splitlines()
    assert [s.encode() for s in rows] == source[-40:]
    state = shell.ask("get").split()
    assert state[0] == "screen" and bytes.fromhex(state[-1]).decode() == pane["text"]
    backlog = int(state[15])
    rss.append(sample(shell.keeper)[1])
    assert backlog > 0 and "history" not in pane["grid"]
    tag, start, end, data = shell.ask("tail 0").split()
    assert tag == "gap" and int(end) - int(start) == len(bytes.fromhex(data)) == 65536
    assert b"\r\n".join(source).endswith(bytes.fromhex(data))
    before = pane["text"]
    changes = []
    for i, size in enumerate(history.SIZES):
        pane, times = shell.resize(*size)
        info = shell.ask("get").split()
        rss.append(sample(shell.keeper)[1])
        assert int(info[15]) > 0 and source[-1][-6:].decode() in pane["text"].replace("\n", "")
        changes.append(dict(history=int(info[15]), ms=times,
                            matches_direct=int(info[15]) == direct["primary"][i]["history"]))
    assert pane["text"] == before
    shell.send("")
    shell.until(lambda p: "lab $" in p["text"])
    return dict(history=backlog, visible=len(rows), tail_bytes=int(end)-int(start), changes=changes, rss_kib=rss)


FIXTURE = [
    "TRAIL LOG    /    northern circuit",
    "",
    "01  Cascades    Café   界   𝕏    |    snow line  1,420 m    |    walk time  3 h 20 min",
    "02  Ridge       " + "-" * 20 + "界   wide character across the narrow margin",
    "03  Forest      " + "-" * 40 + "界   second crossing    é   𝕏",
    "04  Switchback  path continues over the ridge and down to a creek; the last turn leads to the north gate.",
    "",
    "PRIMARY    /    waiting for the survey crew    /    END",
]


def check_view(shell, pane):
    # Independent fixture oracle. The only combining mark is U+0301 and
    # the only double-column scalar is 界. Physical rows are right-trimmed.
    g = pane["grid"]
    cols = g["cols"]
    hidden = int(shell.ask("get").split()[15])
    rows, wraps, clusters = [], [], []
    for line in FIXTURE:
        text, x = "", 0
        for token in re.findall(".\u0301?", line):
            width = 2 if token == "界" else 1
            if x + width > cols:
                wraps.append(len(rows) * cols + x)
                rows.append(text.rstrip())
                text, x = "", 0
            units = len(token.encode("utf-16-le")) // 2
            if width != 1 or units != 1:
                clusters.append([len(rows) * cols + x, width, units])
            text += token
            x += width
        rows.append(text.rstrip())
    skip = hidden * cols
    visible = rows[hidden:]
    assert visible and pane["text"].splitlines() == visible + [""] * (g["rows"] - len(visible))
    assert g["wraps"] == [n - skip for n in wraps if n > skip]
    assert g["clusters"] == [[p - skip, w, n] for p, w, n in clusters if p >= skip]
    return hidden


def reflow(shell, win, conn, capture, loaded):
    styled = FIXTURE.copy()
    styled[0] = "\033[1;38;2;103;231;179m" + styled[0] + "\033[0m"
    styled[-1] = "\033[1;38;2;255;193;99m" + styled[-1] + "\033[0m"
    (shell.home / "primary").write_text("\n".join(styled))
    (shell.home / "other").write_bytes(history.ALT)
    shell.send(r"stty -echo; printf '\033[2J\033[3J\033[H'; cat primary; read -r; cat other; read -r; "
               r"printf '\033[?1049l'; read -r; cat other; read -r; printf '\033[?1049l'; read -r; "
               r"printf '!'; read -r; stty echo")
    before = shell.until(lambda p: p["text"].startswith("TRAIL LOG") and "END" in p["text"])
    assert before["text"].rstrip("\n") == "\n".join(FIXTURE)
    assert check_view(shell, before) == 0
    if not loaded:
        primary = capture("wide")
        win.configure(width=920)
        conn.sync()
        sleep(0.36)
        assert win.get_geometry().width == 920 and shell.pane() == before
        assert os.get_terminal_size(shell.tty) == (120, 40)
        win.configure(width=1380)
        conn.sync()
    cycle = []
    for i, size in enumerate(history.SIZES * 3):
        pane, times = shell.resize(*size)
        g = pane["grid"]
        assert not g["alternate"] and g["clusters"] and g["styles"]
        hidden = check_view(shell, pane)
        cycle.append(dict(wraps=len(g["wraps"]), spacers=sum(x % size[0] != 0 for x in g["wraps"]),
                          history=hidden, exact=pane == before, ms=times))
        if i == 0 and not loaded:
            narrow = capture("narrow")
            assert ImageChops.difference(primary, narrow).getbbox()
        elif i == 0:
            capture("later")
    assert all(item["exact"] for item in cycle[3::4])
    shell.send("")
    other = shell.until(lambda p: p["grid"]["alternate"] and "EDGE" in p["text"])
    assert "TRAIL LOG" not in other["text"]
    shell.send("")
    assert shell.until(lambda p: not p["grid"]["alternate"]) == before
    shell.send("")
    assert shell.until(lambda p: p["grid"]["alternate"] and "EDGE" in p["text"]) == other
    alternate = []
    for size in history.SIZES:
        pane, times = shell.resize(*size)
        assert pane["grid"]["alternate"] and "TRAIL LOG" not in pane["text"]
        alternate.append(dict(edge="EDGE" in pane["text"], ms=times))
    shell.send("")
    restored = shell.until(lambda p: not p["grid"]["alternate"])
    shell.send("")
    marker = shell.until(lambda p: "!" in p["text"])
    if not loaded:
        capture("marker")
    shell.send("")
    shell.until(lambda p: "lab $" in p["text"])
    cursor = lambda p: [p["grid"][k] for k in ("x", "y")]
    return dict(primary=cycle, static_restore=True, alternate=alternate,
                restore_text=restored["text"] == before["text"], exact=restored == before,
                before=cursor(before), after=cursor(restored), original=FIXTURE[-1],
                marked=marker["text"].rstrip().splitlines()[-1])


def run(kit, out):
    scratch = Path(os.environ["TMPDIR"])
    images = out / "images"
    images.mkdir(parents=True)
    direct = history.run(scratch / "direct.so")
    with workspace(kit, scratch, 5) as t, seat(scratch) as (display, conn):
        shell = Shell(t)
        try:
            for file in ("pump.py", "load.bash"):
                shutil.copyfile(HERE / file, shell.home / file)
            with window(t, display, conn, images) as (win, gui, capture):
                pids = {shell.keeper: "keeper", t.owner.pid: "workbench", gui: "window", shell.bash: "bash"}
                fresh = reflow(shell, win, conn, capture, False)
                shell.resize(120, 26)
                load(shell, pids, "paced", capture)
                trials = [load(shell, pids, mode) for modes in
                          [("quiet", "paced", "free"), ("paced", "free", "quiet"), ("free", "quiet", "paced")]
                          for mode in modes]
                paint = [keyboard(shell, t, conn, win, mode) for mode in ("quiet", "free")]
                live = replay(shell, direct["overflow"])
                frames = reflow(shell, win, conn, capture, True)
        finally:
            shell.close()
    result = dict(direct=direct, live=live, fresh=fresh, reflow=frames, load=trials, keyboard=paint,
                  ticks_per_second=os.sysconf("SC_CLK_TCK"), python=sys.version.split()[0])
    (out / "results.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
