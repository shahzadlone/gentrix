"""Drive real release desks against a disposable, loopback-only TLS inbox."""

import argparse
import json
import os
import signal
import socket
import ssl
import subprocess as sp
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from select import select
from time import monotonic

from inbox import initialize, store
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "matrix"), str(HERE.parents[1])]
from boundaries.checkpoint.probe import compare
from study import CLIENTS, Host, Surface, command, process

BASE = {
    "id": 1,
    "place": "Studio / Ridge",
    "recipient": "Robin",
    "generation": 7,
    "revision": 42,
    "text": "Review the new sunrise route · café",
}


def identities(root, log):
    def openssl(*args):
        sp.run(
            ["openssl", *args], cwd=root, stdout=log, stderr=log, check=True, timeout=10
        )

    for name in ("ca", "studio", "Gents", "Pi"):
        authority = name == "ca"
        openssl(
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-noenc",
            "-keyout",
            name + ".key",
            "-subj",
            "/CN=" + name,
            "-out",
            name + (".pem" if authority else ".csr"),
            *(
                [
                    "-x509",
                    "-days",
                    "1",
                    "-addext",
                    "basicConstraints=critical,CA:TRUE",
                    "-addext",
                    "keyUsage=critical,keyCertSign",
                    "-addext",
                    "subjectKeyIdentifier=hash",
                ]
                if authority
                else []
            ),
        )
        if not authority:
            (root / "extensions").write_text(
                "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n"
                + (
                    "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:studio\n"
                    if name == "studio"
                    else "extendedKeyUsage=clientAuth\n"
                )
            )
            openssl(
                "x509",
                "-req",
                "-in",
                name + ".csr",
                "-out",
                name + ".pem",
                "-CA",
                "ca.pem",
                "-CAkey",
                "ca.key",
                "-days",
                "1",
                "-extfile",
                "extensions",
            )
    clients = {}
    for name in ("Gents", "Pi"):
        ctx = ssl.create_default_context(cafile=str(root / "ca.pem"))
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(root / (name + ".pem"), root / (name + ".key"))
        clients[name] = ctx
    return clients


def receive(proc):
    if not select([proc.stdout], [], [], 8)[0]:
        raise TimeoutError("no receiver signal")
    return proc.stdout.readline().strip()


@contextmanager
def service(root, log, mode="online"):
    with sp.Popen(
        [sys.executable, str(HERE / "inbox.py"), str(root), mode],
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=log,
        text=True,
    ) as proc:
        try:
            yield proc, int(receive(proc))
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=4)


def call(context, port, request, op="deliver"):
    start = monotonic()
    with (
        socket.create_connection(("127.0.0.1", port), timeout=8) as sock,
        context.wrap_socket(sock, server_hostname="studio") as channel,
    ):
        assert channel.version() == "TLSv1.3"
        channel.sendall((json.dumps({"request": request, "op": op}) + "\n").encode())
        try:
            with channel.makefile("rb") as reply:
                answer = reply.readline(128).decode().strip()
        except ConnectionResetError:
            answer = ""
    return answer or "unknown", round((monotonic() - start) * 1000, 2)


def panel(sender, status, items):
    image = Image.new("RGBA", (560, 448), "#0b1411")
    pen = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 16)
    title = ImageFont.truetype("DejaVuSans.ttf", 24)
    mono = ImageFont.truetype("DejaVuSansMono.ttf", 14)
    accent = "#60e5aa" if sender else "#9cc7fd"
    pen.rounded_rectangle((24, 23, 34, 44), 4, fill=accent)
    pen.text(
        (47, 24),
        "LAPTOP   /   GENTS" if sender else "STUDIO   /   ROBIN",
        accent,
        font=mono,
    )
    pen.text((24, 76), status, "#eefaf4", font=title)
    pen.text(
        (24, 119),
        "Ridge    /    review · revision 42"
        if sender
        else "Durable inbox    /    run 7",
        "#a6bdb2",
        font=font,
    )
    for i, (label, note) in enumerate(items):
        top = 166 + i * 63
        pen.line((24, top, 535, top), "#224139")
        pen.text((26, top + 19), label, "#edf9f5", font=font)
        pen.text((530, top + 21), note, accent, font=mono, anchor="ra")
    return image


class Journey:
    def __init__(self, host, root, out, clients, log, row):
        self.host, self.root, self.out, self.clients, self.log, self.row = (
            host,
            root,
            out,
            clients,
            log,
            row,
        )
        self.gents = clients["Gents"]

    def send(self, port, request, expect, actor="Gents", op="deliver"):
        answer, ms = call(self.clients[actor], port, request, op)
        self.row["events"].append([actor, request["id"], op, answer, ms])
        assert answer == expect, (expect, answer)

    def show(self, label, status):
        self.row["stage"] = label
        with closing(store(self.root)) as db:
            messages = db.execute(
                "SELECT sender,id,envelope FROM inbox ORDER BY id"
            ).fetchall()
        for actor, key, payload in messages:
            assert actor == "Gents" and json.loads(payload) == dict(BASE, id=key)
        self.row["observed"][label] = [key for _, key, _ in messages]
        items = [
            (f"{actor}    /    #{key:02}", f"{op} · {reply}")
            for actor, key, op, reply, _ in self.row["events"][-4:]
        ]
        mail = [
            (json.loads(payload)["text"], f"#{key:02}") for _, key, payload in messages
        ]
        images = [
            panel(True, status, items),
            panel(False, f"{len(mail)} queued · no model started", mail),
        ]
        fields = [
            "560",
            "Ridge   /   Peer review",
            "Isolated TLS 1.3",
            "Gents",
            "Robin",
            "Pi",
            "Inbox",
            *([""] * 22),
            "Gentrix    /    receipt inspector",
            "Private loopback study    ·    No agent commands executed",
            *([""] * 13),
        ]
        self.host.paint(fields, [i.tobytes() for i in images])
        drift, reads = compare(self.host.screen, images, [None, None], 560)
        self.row["frames"][label] = [drift, reads]
        if self.row["client"] == "qt" or any(drift):
            self.host.screen.grab(224, 60, 1120, 448).save(
                self.out / (self.row["client"] + "-" + label + ".webp"), lossless=True
            )

    def key(self, k):
        self.row["keys"].append(self.host.press(k))

    def cut(self, phase, key):
        self.key("Return")
        request = dict(BASE, id=key)
        # Keep the original envelope separate from the receiver's lifetime.
        pending = self.root / "outbox.json"
        pending.write_text(json.dumps(request))
        with service(self.root, self.log, phase) as (proc, port):
            self.send(port, request, "unknown")
            assert receive(proc) == phase and proc.wait(timeout=3) == -signal.SIGKILL
        self.show(phase, "Connection lost · not confirmed")
        self.key("r")
        with service(self.root, self.log) as (_, port):
            request = json.loads(pending.read_text())
            saved = phase == "after"
            self.send(port, request, "recorded" if saved else "absent", op="lookup")
            self.send(port, request, "recorded" if saved else "queued")
            self.send(port, dict(request, text="Changed request"), "conflict")
        self.show(
            phase + "-recovered",
            "Confirmed · already saved"
            if saved
            else "Absent · original request queued",
        )

    def run(self):
        self.show("initial", "Ask Robin for a review")
        self.cut("before", 1)
        self.cut("after", 2)
        self.key("s")
        with (
            service(self.root, self.log, "race") as (_, port),
            ThreadPoolExecutor(4) as pool,
        ):
            replies = list(
                pool.map(lambda _: call(self.gents, port, dict(BASE, id=3)), range(4))
            )
            assert sorted(a for a, _ in replies) == [
                "queued",
                "recorded",
                "recorded",
                "recorded",
            ]
            self.row["events"].extend(["Gents", 3, "race", a, ms] for a, ms in replies)
        self.show("race", "Four sends · one inbox entry")
        self.key("2")
        with service(self.root, self.log) as (_, port):
            self.send(port, dict(BASE, id=4), "not granted", actor="Pi")
            self.send(port, dict(BASE, id=4, recipient="Jules"), "not granted")
            self.send(port, dict(BASE, id=4, place="Lab / Ridge"), "not granted")
            self.send(port, BASE, "absent", actor="Pi", op="lookup")
        self.show("scope", "Keep the original recipient")
        for change, result in [
            ("generation=8", "replaced"),
            ("revision=43", "changed"),
            ("until=0", "expired"),
            ("allowed=0", "not granted"),
        ]:
            self.key("Return")
            with (
                closing(store(self.root)) as db,
                service(self.root, self.log, "pause") as (proc, port),
                ThreadPoolExecutor(1) as worker,
            ):
                with db:
                    db.execute(
                        "UPDATE route SET generation=7, revision=42, until=unixepoch()+3600, allowed=1"
                    )
                future = worker.submit(self.send, port, dict(BASE, id=4), result)
                assert receive(proc) == "eligible"
                with db:
                    db.execute("UPDATE route SET " + change)
                proc.stdin.write("continue\n")
                proc.stdin.flush()
                future.result(timeout=10)
                self.row["interleavings"].append(result)
        self.key("r")
        with service(self.root, self.log) as (_, port):
            self.send(port, BASE, "recorded", op="lookup")
            self.send(port, dict(BASE, id=4), "not granted")
        self.show("blocked", "Permission changed · not sent")
        assert list(self.row["observed"].values()) == [
            [],
            [],
            [1],
            [1, 2],
            [1, 2],
            [1, 2, 3],
            [1, 2, 3],
            [1, 2, 3],
        ]


def run(args):
    screen = Surface()
    data = {}
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.clients or CLIENTS:
            row = data[name] = {
                "client": name,
                "stage": "start",
                "events": [],
                "frames": {},
                "observed": {},
                "keys": [],
                "interleavings": [],
            }
            try:
                root = Path.home() / ("peer-" + name)
                root.mkdir()
                initialize(root)
                clients = identities(root, log)
                with process(command(name, args.release), log) as proc:
                    Journey(Host(screen, proc), root, args.out, clients, log, row).run()
                row["stage"] = "complete"
            except (
                OSError,
                RuntimeError,
                sp.SubprocessError,
                ValueError,
                AssertionError,
            ) as e:
                row["error"] = type(e).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(
                name,
                row["stage"],
                row.get("error", ""),
                sum(not any(v[0]) for v in row["frames"].values()),
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(data, separators=(",", ":")) + "\n"
            )
    return any(r["stage"] != "complete" for r in data.values())


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":775", ":776")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        or [name for _, name in socket.if_nameindex()] != ["lo"]
    ):
        raise SystemExit("use proof/review/run.sh --peer")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS):
        parser.error("unknown client")
    sys.exit(run(args))
