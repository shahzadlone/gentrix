"""An opt-in, one-note, private journal. Only the disposable site participates."""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from threading import Lock


def commit(path, interrupt):
    pending = path.with_suffix(".pending")
    with pending.open("xb") as stream:
        stream.write(sys.stdin.buffer.read())
        stream.flush()
        os.fsync(stream.fileno())
    if interrupt:
        signal.raise_signal(signal.SIGKILL)
    pending.replace(path)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class Journal:
    def __init__(self, path, origin):
        self.path = path
        self.origin = origin
        self.lock = Lock()
        self.interrupt = False
        self.targets = set()
        # Staged bytes are never an acknowledged copy.
        path.with_suffix(".pending").unlink(missing_ok=True)

    def handle(self, request):
        if request["id"] not in self.targets:
            return {"status": "target"}
        identity = [self.origin, request["token"], request["role"], request["field"]]
        if request["action"] == "keep":
            record = {
                "identity": identity,
                "source": request["id"],
                "revision": request["revision"],
                "draft": request["draft"],
            }
            writer = subprocess.run(
                [
                    sys.executable,
                    __file__,
                    self.path,
                    "interrupt" if self.interrupt else "commit",
                ],
                input=json.dumps(record).encode(),
                check=not self.interrupt,
            )
            if self.interrupt:
                assert writer.returncode == -signal.SIGKILL
                return {"status": "interrupted"}
            return {"status": "kept"}
        if request["action"] != "restore" or not self.path.exists():
            return {"status": "missing"}
        saved = json.loads(self.path.read_bytes())
        if saved["identity"] != identity:
            return {"status": "identity"}
        if saved["revision"] != request["revision"]:
            return {"status": "stale"}
        if not request["empty"]:
            return {"status": "busy"}
        return {"status": "restored", "draft": saved["draft"]}


def install(server, root):
    from run import Guest

    class CooperativeGuest(Guest):
        def do_POST(self):
            if self.path != "/draft":
                return super().do_POST()
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get("Origin") != self.server.origin or not 0 < size <= 8192:
                self.send_error(400)
                return
            request = json.loads(self.rfile.read(size))
            journal = self.server.journal
            with journal.lock:
                response = json.dumps(journal.handle(request)).encode()
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    server.RequestHandlerClass = CooperativeGuest
    server.journal = Journal(root / "note.json", server.origin)


if __name__ == "__main__":
    commit(Path(sys.argv[1]), sys.argv[2] == "interrupt")
