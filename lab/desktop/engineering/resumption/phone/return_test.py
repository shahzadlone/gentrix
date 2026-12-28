"""Two isolated guests. No device or credentials from the workstation."""

from contextlib import contextmanager
from http.client import HTTPSConnection
import json, os
from pathlib import Path
import re, socket, ssl, sys, threading
from types import SimpleNamespace
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "continuity/phone"), str(HERE.parent / "receipt")]
from appliance import appliance, TARGET
from trial import APP, adb, android, capture
from notes import Bridge, Relay, ORIGIN, Reader, body, gateway, LOCAL


class Receiver(Reader):
    def do_POST(self):
        s = self.server
        packet = body(self, "https://" + s.authority)
        if not packet or self.headers.get("Host") != s.authority:
            return self.send_error(403)
        try:
            message = json.loads(packet)
            op = message["op"]
            expected = {
                "status": {"op"},
                "receipt": {"op", "id"},
                "send": {"op", "id", "note", "proof"},
            }[op]
            if set(message) != expected or any(
                not isinstance(v, str) for v in message.values()
            ):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            return self.send_error(400)
        with s.guard:
            if self.device not in s.enrolled:
                response = {"result": "removed"}
            elif not s.owner.vm:
                response = {"result": "offline"}
            else:
                if op == "send" and s.arm:
                    message["cut"] = "durable"
                    s.interrupted_id = message["id"]
                    s.arm = False
                response = s.owner.ask(device=self.device, **message)
            result = response["result"]
            event = dict(op=op, result=result, tls=self.connection.version())
            if op == "send" and hasattr(s, "interrupted_id"):
                event["same_as_interruption"] = message["id"] == s.interrupted_id
            s.events.append(event)
            if result == "interrupted":
                self.close_connection = True
                return
            if result == "offline":
                return self.send_error(503)
            self.reply("application/json", json.dumps(response).encode())


@contextmanager
def upstream(owner, events, arm):
    private = Path.cwd()
    with gateway(
        SimpleNamespace(root=private),
        LOCAL,
        private,
        ("phone", "tablet"),
        "nodelay",
        handler=Receiver,
    ) as (s, identities):
        s.owner = owner
        s.arm = arm
        s.events = events

        def post(device, packet):
            ctx = ssl.create_default_context(cafile="root.pem")
            ctx.load_cert_chain(device + ".pem", device + ".key")
            conn = HTTPSConnection(LOCAL, s.server_port, context=ctx, timeout=5)
            try:
                conn.request(
                    "POST",
                    "/note",
                    packet,
                    {
                        "Content-Type": "application/json",
                        "Origin": "https://" + s.authority,
                    },
                )
                r = conn.getresponse()
                data = r.read()
                if r.status != 200:
                    raise OSError(r.status)
                return data
            finally:
                conn.close()

        yield s, identities, post


@contextmanager
def connected(owner, events, arm):
    private = Path.cwd()
    with upstream(owner, events, arm) as (s, identities, post):
        address = "uplink"
        with Bridge(address, Relay) as bridge:
            bridge.page = (HERE / "review.html").read_bytes()
            bridge.transport = lambda packet: post("phone", packet)
            bridge.guard = threading.Lock()
            worker = threading.Thread(target=bridge.serve_forever, daemon=True)
            worker.start()
            adb("reverse", "tcp:18282", "localfilesystem:" + str(private / address))
            try:
                yield s, identities, post
            finally:
                adb("reverse", "--remove", "tcp:18282")
                bridge.shutdown()
                worker.join()
                Path(address).unlink()


def page(*labels):
    nodes = {}
    for _ in range(4):
        # Android 9 can exit successfully without producing a tree during
        # an activity or keyboard transition. Never tap stale coordinates.
        raw = android(
            "rm -f /sdcard/note.xml; uiautomator dump /sdcard/note.xml >/dev/null; "
            "if [ -s /sdcard/note.xml ]; then cat /sdcard/note.xml; fi"
        )
        if not raw:
            continue
        nodes = {}
        for n in ElementTree.fromstring(raw).iter():
            if n.get("text"):
                nodes[" ".join(n.get("text").split())] = n
            if n.get("resource-id") == "text":
                nodes["#text"] = n
        if all(k in nodes for k in labels):
            return nodes
    raise AssertionError((labels, list(nodes)))


def tap(label, *required):
    n = page(label, *required)[label]
    assert n.get("enabled") == "true"
    l, t, r, b = map(int, re.findall(r"\d+", n.get("bounds")))
    android(f"input tap {(l + r) // 2} {(t + b) // 2}")


def launch():
    android(f"am start -W -a android.intent.action.VIEW -d http://{ORIGIN}/ -p {APP}")
    return android("pidof " + APP)


def journey(owner, out):
    events = []
    pictures = {}

    def record(name, *labels):
        nodes = page(*labels)
        pictures[name] = capture(out, name)
        return nodes

    assert (
        android("getprop ro.hardware") == "android_x86_64"
        and android("getprop ro.build.version.release") == "9"
    )
    # Only a disposable browser on this private, networkless VM.
    android(
        f"am force-stop {APP}; pm clear {APP}; wm size 720x1440; wm density 300; settings put secure show_ime_with_hard_keyboard 1; settings put system screen_off_timeout 1800000"
    )
    with connected(owner, events, True) as (first, ids, post):
        assert owner.ask("offer", ids["phone"])["result"] == "offered"
        pid = launch()
        assert pid
        tap("#text", "Ready for one note")
        page("0 / 160")
        assert "mInputShown=true" in android("dumpsys input_method")
        android("input tap 576 1180; input tap 72 1068; input tap 684 958")
        record("draft", "Map", "3 / 160")
        android("input keyevent BACK")
        tap("Review note", "Map")
        record("review", "Map", "Send note")
        tap("Send note")
        page("Delivery uncertain")
        sent_id = first.interrupted_id
        ref = "REFERENCE / " + sent_id[:8]
        record("lost", "Delivery uncertain", "Check receipt", ref)
        assert not owner.vm and events[-1]["result"] == "interrupted"
        android(f"am force-stop {APP}")
        assert android(f"pidof {APP} || true") == ""
    # Remove the old bridge, gateway and connections. Do not reuse the offer.
    with connected(owner, events, False) as (server, ids, post):
        new = launch()
        assert new and new != pid
        nodes = record("return", "Check your last note", ref, "Check receipt")
        assert "Map" not in nodes and "Send note" not in nodes
        tap("Check receipt")
        record("offline", "Delivery uncertain", "Check receipt", ref)
        assert events[-1]["result"] == "offline"
        owner.start()
        assert owner.ask("status", ids["phone"])["result"] == "reader"
        assert json.loads(
            post("tablet", json.dumps(dict(op="receipt", id=sent_id)).encode())
        ) == {"result": "unknown"}
        tap("Check receipt")
        record(
            "confirmed",
            "Saved on Home",
            "Confirmed as note 1. No need to send it again.",
            "0 / 160",
        )
        android(f"am force-stop {APP}")
        launch()
        record("reader", "Read only", "0 / 160")
        with server.guard:
            server.enrolled.pop(ids["phone"])
        tap("Refresh")
        record("revoked", "Access ended")
        assert owner.ask("audit") == {
            "count": 1,
            "notes": [
                dict(
                    id=sent_id,
                    text="Map",
                    seq=1,
                    device=ids["phone"],
                    target=TARGET,
                )
            ],
        }
    assert sum(e["op"] == "send" for e in events) == 1 and all(
        e["tls"] == "TLSv1.3" for e in events
    )
    return dict(
        events=events,
        pictures=pictures,
        boots_ms=owner.boots,
        browser_replaced=True,
        notes=1,
    )


if __name__ == "__main__":
    assert __debug__ and os.getuid() and socket.if_nameindex() == [(1, "lo")]
    out = Path(sys.argv[1])
    (out / "images").mkdir(parents=True)
    with appliance(Path.cwd(), "defra") as owner:
        try:
            result = journey(owner, out)
            (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")
        except Exception:
            capture(out, "failure")
            raise
        finally:
            android(f"am force-stop {APP}")
