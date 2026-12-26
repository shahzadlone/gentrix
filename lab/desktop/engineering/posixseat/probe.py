"""Native PTY control; on macOS run the helper from its verified ZIP round trip."""

import errno
import json
import os
import plistlib
import signal
import subprocess as sp
import sys
import tempfile
import termios
from pathlib import Path


PROGRESS = b"\r\nstep 1\r\nstep 2\r\nstep 3\r\n"


def run(*command, **options):
    return sp.run(command, check=True, capture_output=True, timeout=15, **options)


def assemble(root, result):
    app = root / "SeatProbe.app"
    binary = Path("Contents/MacOS/SeatProbe")
    (app / binary).parent.mkdir(parents=True)
    info = app / "Contents/Info.plist"
    info.write_bytes(plistlib.dumps({
        "CFBundleExecutable": binary.name,
        "CFBundleName": binary.name,
        "CFBundleIdentifier": "org.gentrix.SeatProbe",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1",
    }))
    run("/usr/bin/cc", "-Wall", "-Wextra", "-Werror", Path(__file__).with_name("seat.c"),
        "-o", app / binary)
    if sys.platform == "darwin":
        result["stage"] = "helper_sign"
        run("/usr/bin/plutil", "-lint", info)
        sign = "/usr/bin/codesign"
        run(sign, "--force", "--sign", "-", "--timestamp=none", app)
        run(sign, "--verify", "--strict", app)
        if b"Signature=adhoc" not in run(sign, "--display", "--verbose=2", app).stderr.splitlines():
            raise ValueError("not ad hoc")
        result["helper_adhoc_verified"] = True
        result["stage"] = "helper_package"
        archive = root / "helper.zip"
        unpacked = root / "unpacked"
        run("/usr/bin/ditto", "-c", "-k", "--keepParent", app, archive)
        run("/usr/bin/ditto", "-x", "-k", archive, unpacked)
        app = unpacked / app.name
        run(sign, "--verify", "--strict", app)
        result["helper_zip_verified"] = True
    return app / binary


def receive(fd, count):
    data = bytearray()
    while len(data) < count:
        chunk = os.read(fd, count - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return data


def expect(fd, data):
    if receive(fd, len(data)) != data:
        raise ValueError("unexpected terminal data")


def frontend(mode, fd):
    if mode == "attach":
        expect(fd, b"80x24\r\n")
        os.write(fd, b"draft-")
        expect(fd, b"draft-")  # Canonical line is echoed but not submitted.
    elif mode == "replace":
        if sys.stdin.buffer.read() != PROGRESS:
            raise ValueError("lost detached output")
        termios.tcsetwinsize(fd, (41, 119))
        expect(fd, b"119x41\r\n")
        os.write(fd, b"complete\n")
        expect(fd, b"complete\r\naccepted\r\n")
        os.write(fd, b"exit\n")
        expect(fd, b"exit\r\nfinished\r\n")
    else:
        raise ValueError("unknown frontend")


def exercise(binary, result):
    master, slave = os.openpty()
    with os.fdopen(master, "rb", buffering=0), os.fdopen(slave, "rb", buffering=0) as tty:
        termios.tcsetwinsize(slave, (24, 80))
        attrs = termios.tcgetattr(slave)
        attrs[1] |= termios.OPOST | termios.ONLCR
        attrs[3] |= termios.ICANON | termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        with sp.Popen([binary], stdin=slave, stdout=slave, stderr=slave,
                      start_new_session=True) as child:
            tty.close()
            try:
                result["stage"] = "attach"
                run(sys.executable, __file__, "attach", str(master), pass_fds=(master,))
                result["frontends"] = 1
                # Only the owner remains. Drain the PTY before spawning a replacement.
                result["stage"] = "detached"
                child.send_signal(signal.SIGUSR1)
                replay = receive(master, len(PROGRESS))
                result["stage"] = "replace"
                run(sys.executable, __file__, "replace", str(master), pass_fds=(master,), input=replay)
                result.update(frontends=2, detached_records=3, resizes=1, draft_recovered=True)
                result["stage"] = "exit"
                result["helper_exit"] = child.wait(timeout=3)
                if result["helper_exit"] != 0:
                    raise ChildProcessError
                try:
                    if os.read(master, 1):
                        raise ValueError("trailing output")
                except OSError as exc:
                    if exc.errno != errno.EIO:  # Linux PTY hangup; Darwin returns EOF.
                        raise
                result["hangup"] = True
            finally:
                if child.poll() is None:
                    child.kill()


def expired(sig, frame):
    raise TimeoutError


def main():
    result = dict(ok=False, stage="assemble", helper_adhoc_verified=None, helper_zip_verified=None)
    signal.signal(signal.SIGALRM, expired)
    signal.alarm(45)
    try:
        with tempfile.TemporaryDirectory() as directory:
            exercise(assemble(Path(directory), result), result)
        result.pop("stage")
        result["ok"] = True
    except (OSError, sp.SubprocessError, ValueError, EOFError, termios.error) as exc:
        result["error"] = type(exc).__name__
    finally:
        signal.alarm(0)
    print(json.dumps(result, separators=(",", ":")))
    return int(not result["ok"])


if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.exit(main())
    frontend(sys.argv[1], int(sys.argv[2]))
