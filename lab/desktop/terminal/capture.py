"""Capture a fresh editor trace; replay never sends this stream to the host terminal."""
import base64
import errno
import json
import os
import pty
import select
import signal
import subprocess
import tempfile
import termios
import time
from pathlib import Path

ROWS, COLS = 24, 80


def record(home):
    env = {"HOME": home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TERM": "xterm-256color"}
    version = subprocess.check_output(["vim", "--version"], env=env, text=True).splitlines()[:2]
    Path(home, "sample.txt").write_text("".join(
        f"row-{i:03}  def task_{i:03}(): return {i}\n" for i in range(1, 91)))
    pid, fd = pty.fork()
    if not pid:
        os.chdir(home)
        termios.tcsetwinsize(0, (ROWS, COLS))
        os.execvpe("vim", ["vim", "-Nu", "NONE", "-i", "NONE", "-n", "-X", "--noplugin",
                            "-c", "set number laststatus=2 noruler noshowcmd nomodeline", "sample.txt"], env)

    output = bytearray()
    cuts = {}

    def read_until(name, marker):
        start = len(output)
        deadline = time.monotonic() + 5
        while True:
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                raise TimeoutError(name)
            # Once the marker has arrived, drain the rest of that redraw.
            seen = marker and output.find(marker, start) >= 0
            if not select.select([fd], [], [], min(0.1, timeout) if seen else timeout)[0]:
                if seen:
                    break
                raise TimeoutError(name)
            try:
                data = os.read(fd, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                data = b""
            if not data:
                if marker:
                    raise RuntimeError(f"Vim exited before {name}")
                break
            output.extend(data)
        cuts[name] = len(output)

    try:
        read_until("open", b"row-001")
        # Split marker literals so the command-line echo cannot complete a barrier.
        os.write(fd, b'iEDITED: \x1b:echo "edit" . "-done"\r')
        read_until("edit", b"edit-done")
        os.write(fd, b'52GztOINSERTED LINE\x1b:echo "scroll" . "-done"\r')
        read_until("scroll", b"scroll-done")
        os.write(fd, b":q!\r")
        read_until("exit", None)
    except BaseException:
        os.kill(pid, signal.SIGKILL)
        raise
    finally:
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    if status or b"\x1b[?1049h" not in output or b"\x1b[?1049l" not in output:
        raise RuntimeError("Expected a clean Vim exit and DEC 1049 switch")
    return {"version": version, "term": env["TERM"], "cols": COLS, "rows": ROWS,
            "cuts": cuts, "base64": base64.b64encode(output).decode("ascii")}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        print(json.dumps(record(home), indent=2))
