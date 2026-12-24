"""Drive GPUI and its instrumented CEF child from the two historical JS probes."""

import json
import os
import select
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import trial


def emit(value):
    print(json.dumps(value), flush=True)


class Controller:
    def __init__(self, sock):
        self.sock = sock
        self.events = sock.makefile("r")
        self.worlds = {}
        self.seq = 10

    def send(self, pane, command):
        self.sock.sendall(f"{pane} {command}\n".encode())

    def wait(self, tag):
        for line in self.events:
            event = json.loads(line)
            if event[0] == tag:
                return event
            if not isinstance(event[0], str):
                raise TypeError(event)
            emit(event)
        raise EOFError("CEF control socket closed")

    def call(self, pane, method, **params):
        self.seq += 1
        self.send(pane, json.dumps({"id": self.seq, "method": method, "params": params}))
        _, ok, data = self.wait(self.seq)
        if not ok:
            raise RuntimeError((method, data))
        return data

    def evaluate(self, pane, code, isolated):
        params = {"expression": code, "returnByValue": True, "awaitPromise": True}
        if isolated:
            if pane not in self.worlds:
                frame = self.call(pane, "Page.getFrameTree")["frameTree"]["frame"]
                world = self.call(
                    pane, "Page.createIsolatedWorld", frameId=frame["id"], worldName="fixture"
                )
                self.worlds[pane] = world["executionContextId"]
            params["contextId"] = self.worlds[pane]
        result = self.call(pane, "Runtime.evaluate", **params)
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"])
        return result["result"]["value"]

    def run(self, app, workspace):
        loads = [self.wait("load") for _ in range(1 if workspace else 2)]
        version = self.call(0, "Browser.getVersion")["product"]
        if workspace:
            emit(version)
            for line in sys.stdin:
                emit(self.evaluate(0, json.loads(line), False))
            return
        emit(["version", version])
        for event in loads:
            emit(event)
        inspector = False
        while True:
            ready, _, _ = select.select([sys.stdin, self.events], [], [])
            if self.events in ready:
                emit(json.loads(self.events.readline()))
                continue
            line = sys.stdin.readline()
            if not line:
                break
            action, pane, code = json.loads(line)
            if action == "quit":
                break
            if action == "eval":
                emit(["value", pane, self.evaluate(pane, code, True)])
            elif action == "reload":
                self.worlds.pop(pane, None)
                if pane == 0:
                    trial.send(app, "reload")
                    trial.reply(app, "reload")
                else:
                    self.send(pane, "reload")
                emit(self.wait("load"))
            elif action == "lose":
                trial.send(app, "lose-renderer")
                trial.reply(app, "lose-renderer")
                emit(self.wait("lost"))
            elif action == "inspect":
                self.send(pane, "show")
                inspector = True
            else:
                raise ValueError(action)
        if inspector:
            self.send(0, "hide")


def main():
    workspace = len(sys.argv) == 2
    home = Path.home() if workspace else Path(sys.argv[1])
    url = sys.argv[-1]
    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("Local fixtures only")
    env = dict(
        os.environ,
        TRIAL_URL=url,
        TRIAL_DIR=str(home),
        TRIAL_CEF=os.environ["HISTORY_CEF"],
        GENTRIX_SCENE="workspace" if workspace else "classic",
        TRIAL_STREAM="1",
        TRIAL_RATE60="1",
    )
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(home / "fixture.sock"))
        listener.listen(1)
        listener.settimeout(8)
        app = trial.launch([env["TRIAL_GPUI"]], env, sys.stderr)
        try:
            trial.send(app, "open")
            trial.reply(app, "open")
            conn = trial.display.Display()
            trial.position_gpui(conn)
            conn.close()
            with listener.accept()[0] as sock:
                sock.settimeout(8)
                Controller(sock).run(app, workspace)
        finally:
            trial.stop(app)


if __name__ == "__main__":
    main()
