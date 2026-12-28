"""Mobile proof driver; neither transport nor state lives in this process.

Automated: exercise(stage, root, out) in the isolated trial with alpha waiting.
Run ../frontier/phone/certs.sh 127.0.0.1 phone tablet in the private root and
set NODE_EXTRA_CA_CERTS to its root.pem before starting Playwright.

Optional physical qualification, separate from the automated measurements:
run `python3 remote.py --handset STAGE` from a disposable runtime's private
working directory with the same certificates, phone.sock and a pending review.
Use an authorized, dedicated test handset/profile with the short-lived CA and
phone client identity only (never host.key). Forward handset loopback to host
loopback on the same printed port through an authorized tunnel. Never publish
a listener or bypass certificate warnings. Follow the prompts, then remove the
identity, trust, tunnel and private lab. The driver does not contact a phone,
configure trust, or infer a real device from a browser's reported dimensions.
"""

import argparse
from contextlib import ExitStack, closing, contextmanager
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
from select import select
import signal
import ssl
import subprocess as sp
import sys
from time import monotonic_ns
from urllib.parse import urlsplit


APPROVAL_RTT = 240
FIELDS = {"result", "phase", "parked", "word", "fingerprint", "question", "sha"}


def ms(start):
    return round((monotonic_ns() - start) / 1_000_000, 2)


@contextmanager
def gateway(stage, root, events, *, url=None, delay=0, cut=False):
    args = [stage / "gateway", "--lab-rtt-ms", str(delay)]
    if url:
        args.extend(["--port", str(urlsplit(url).port)])
    if cut:
        args.append("--lab-cut-after-verified")
    start = monotonic_ns()
    with sp.Popen(args, cwd=root, stdout=sp.PIPE) as process:
        try:
            if not select([process.stdout], [], [], 5)[0]:
                raise TimeoutError("Gateway did not bind")
            ready = json.loads(process.stdout.readline())
            if ready["delay_ms"] != delay or (url and ready["url"] != url):
                raise RuntimeError("Unexpected gateway settings")
            yield process, ready["url"], ms(start)
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
            for line in process.stdout:
                events.append(
                    json.loads(line) | {"delay_ms": delay, "pid": process.pid}
                )


def client(root, url, identity="phone"):
    ctx = ssl.create_default_context(cafile=root / "root.pem")
    if identity:
        ctx.load_cert_chain(root / f"{identity}.pem", root / f"{identity}.key")
    return HTTPSConnection(urlsplit(url).netloc, context=ctx, timeout=5)


def post(connection, url, body=b'{"op":"state"}', **headers):
    connection.request(
        "POST",
        "/api",
        body,
        {"Origin": url, "Content-Type": "application/json"} | headers,
    )
    response = connection.getresponse()
    data = response.read()
    if response.status != 200:
        assert not data
        return response.status, None
    review = json.loads(data)
    assert set(review) == FIELDS
    return response.status, review


def admission(root, url):
    controls = {}
    with closing(client(root, url, None)) as anonymous:
        try:
            anonymous.connect()
            # TLS 1.3 can deliver the alert after connect. Do not race it
            # with an HTTP write on a connection the server has rejected.
            anonymous.sock.recv(1)
        except ssl.SSLError as exc:
            assert exc.reason == "TLSV13_ALERT_CERTIFICATE_REQUIRED", exc
            controls["missing_certificate"] = exc.reason
        else:
            raise AssertionError("Missing client identity did not fail TLS")
    with closing(client(root, url, "tablet")) as tablet:
        controls["unenrolled"] = post(tablet, url)[0]
        assert controls["unenrolled"] == 403
    for name, status, options in (
        ("host", 403, {"Host": "other.invalid"}),
        ("origin", 403, {"Origin": "https://other.invalid"}),
        ("content_type", 403, {"Content-Type": "text/plain"}),
        ("oversize", 413, {"body": b" " * 1025}),
        ("terminal", 400, {"body": b'{"op":"run"}'}),
        ("space", 400, {"body": b'{"op":"state","space":"beta"}'}),
    ):
        with closing(client(root, url)) as peer:
            controls[name] = post(peer, url, **options)[0]
            assert controls[name] == status, (name, controls[name])
    return controls


def revoke(root, url, controls):
    with closing(client(root, url)) as warm:
        status, state = post(warm, url)
        assert status == 200 and state["phase"] == "verified"
        sock = warm.sock
        assert sock and sock.version() == "TLSv1.3"
        # No reconnect between the successful request and revocation.
        (root / "phone.revoked").touch(mode=0o600, exist_ok=False)
        controls["revoked_warm"] = post(warm, url)[0]
        assert controls["revoked_warm"] == 403 and warm.sock is None
    with closing(client(root, url)) as fresh:
        controls["revoked_fresh"] = post(fresh, url)[0]
        assert controls["revoked_fresh"] == 403


def layout(phone, width, height):
    phone.page.set_viewport_size({"width": width, "height": height})
    measured = phone.page.evaluate("""() => {
        const targets = [...document.querySelectorAll('button:not([hidden])')]
          .map(el => el.getBoundingClientRect()).filter(r => r.height > 0);
        return {width: innerWidth, height: innerHeight,
          content: document.documentElement.scrollWidth,
          min_target: Math.min(...targets.flatMap(r => [r.width, r.height]))};
    }""")
    assert measured["width"] == width == measured["content"]
    assert measured["height"] == height and measured["min_target"] >= 44
    return measured


def measure(phone, phase):
    samples = []
    for _ in range(3):
        start = monotonic_ns()
        phone.refresh()
        samples.append(ms(start))
        assert phone.status() == phase
    return samples


def exercise(stage, root, out):
    if not __debug__ or os.getuid() == 0 or Path.cwd() != root.resolve():
        raise RuntimeError(
            "Use the isolated, unprivileged trial with assertions enabled"
        )
    # Use the original touch driver against the original page; no route mocks,
    # local storage injections or script-generated UI interactions.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "slice"))
    try:
        from mobile import Phone
    finally:
        sys.path.pop(0)

    events, shots, layouts = [], [], []
    samples = {}

    def capture(stem, caption):
        name = f"remote-{stem}"
        phone.shot(name)
        shots.append([name, caption])

    with gateway(stage, root, events) as (_, url, _):
        controls = admission(root, url)
        with closing(client(root, url)) as peer:
            status, first = post(peer, url)
        assert status == 200 and first["phase"] == "pending"
        question = first["question"]
        digest = sha256(first["word"].encode()).hexdigest()

    with ExitStack() as browser:
        with gateway(stage, root, events, url=url, delay=APPROVAL_RTT, cut=True) as (
            failed,
            _,
            _,
        ):
            phone = browser.enter_context(
                Phone(url, out, root / "phone.pem", root / "phone.key")
            )
            assert phone.status() == "pending"
            phone.inspect()
            assert phone.status() == "reviewing"
            assert phone.page.locator("#value").text_content() == first["fingerprint"]
            assert phone.page.locator("#word").text_content() == first["word"]
            layouts.append(layout(phone, 320, 690))
            capture("compact", "320 px · The exact request on a narrow touch viewport")
            layouts.append(layout(phone, 390, 844))
            capture("allow", "390 px · One creation only, with the request fingerprint")
            start = monotonic_ns()
            phone.decide("once")
            decision_ms = ms(start)
            assert failed.wait(timeout=5) == -signal.SIGKILL
            assert phone.status() == "interrupted"
            assert phone.page.evaluate("Object.values(sessionStorage)") == [question]
            capture(
                "cut",
                "Gateway killed after verification, before sending the decision reply",
            )
            phone.lookup()
            assert phone.status() == "interrupted"
            assert phone.page.evaluate("Object.values(sessionStorage)") == [question]
        with gateway(stage, root, events, url=url, delay=APPROVAL_RTT) as (
            _,
            _,
            restart_ms,
        ):
            phone.reload()
            assert phone.status() == "interrupted"
            assert phone.page.locator("#value").text_content() == question
            start = monotonic_ns()
            phone.lookup()
            lookup_ms = ms(start)
            assert phone.status() == "verified"
            assert phone.page.locator("#value").text_content() == digest
            assert phone.page.evaluate("sessionStorage.length") == 0
            capture(
                "receipt",
                "Same origin after restart · Check receipt returns the file hash",
            )
            samples[str(APPROVAL_RTT)] = measure(phone, "verified")

    for delay in (90, 420):
        with gateway(stage, root, events, url=url, delay=delay):
            with Phone(url, out, root / "phone.pem", root / "phone.key") as phone:
                assert phone.status() == "verified"
                samples[str(delay)] = measure(phone, "verified")
                assert phone.page.locator("#value").text_content() == digest

    with gateway(stage, root, events, url=url):
        with Phone(url, out, root / "phone.pem", root / "phone.key") as phone:
            assert phone.status() == "verified"
            samples["0"] = measure(phone, "verified")
            revoke(root, url, controls)
            phone.refresh()
            assert (
                phone.status() == "unknown" and phone.page.locator("#file").is_hidden()
            )
            capture(
                "revoked", "Enrollment revoked · Refresh no longer returns file details"
            )

    decisions = [e for e in events if e["op"] == "decide"]
    receipts = [e for e in events if e["op"] == "lookup"]
    assert len(decisions) == len(receipts) == 1
    assert decisions[0]["cut"] and decisions[0]["fetch"]
    assert decisions[0]["pid"] != receipts[0]["pid"]
    assert all(
        e["phase"] == "verified" and e["question"] == question
        for e in decisions + receipts
    )
    assert all(e["tls"] == "TLSv1.3" for e in events)
    for delay, timings in samples.items():
        assert min(timings) >= int(delay), (delay, timings)
    return dict(
        shots=shots,
        layouts=layouts,
        controls=controls,
        events=events,
        question=question,
        sha=digest,
        delay_ms=APPROVAL_RTT,
        refresh_ms=samples,
        decision_ms=decision_ms,
        restart_ms=restart_ms,
        lookup_ms=lookup_ms,
        link="Loopback TLS stream relay; half the added RTT each way, including TLS handshakes. "
        "No TCP setup delay, packet loss, bandwidth limit, radio or physical device.",
        timing="Refresh and lookup: touch command to settled view. Decision: touch to unconfirmed. "
        "Restart: launch to bound listener, excluding browser reload.",
    )


def handset(stage):
    root = Path.cwd()
    if (
        not __debug__
        or os.getuid() == 0
        or root.stat().st_mode & 0o077
        or not (root / "phone.sock").is_socket()
    ):
        raise RuntimeError(
            "Use an unprivileged, private lab with a running phone socket"
        )
    events = []
    with gateway(stage, root, events, cut=True) as (proc, url, _):
        print(f"Authorized loopback tunnel only: {url}/", flush=True)
        input(
            "Inspect and allow the disposable request. After 'Decision unconfirmed', press Enter. "
        )
        if proc.wait(timeout=5) != -signal.SIGKILL:
            raise RuntimeError("Expected an interrupted decision")
    with gateway(stage, root, events, url=url):
        input(
            "Reload the same tab and check the receipt. Press Enter to revoke this device. "
        )
        revoke(root, url, {})
        input("Try Refresh after revocation. Press Enter to stop. ")
    print(json.dumps(events, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handset", type=Path, required=True, metavar="STAGE")
    handset(parser.parse_args().handset.resolve())
