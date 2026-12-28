"""Client with a private network stack; stdin/stdout is only the lab operator channel."""

import http.client
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import socket
import ssl
import sys
from time import monotonic

from playwright.sync_api import expect, sync_playwright


def control(command):
    print(command, flush=True)
    assert input() == ("done" if command == "finish" else "ok")


def transport(port):
    tls = ssl.create_default_context(cafile="root.pem")
    url = f"https://192.0.2.1:{port}"

    def connect():
        return http.client.HTTPSConnection("192.0.2.1", port, context=tls, timeout=3)

    # A normal unauthenticated reader cannot load even the HTML.
    conn = connect()
    try:
        conn.request("GET", "/")
        conn.getresponse()
        raise AssertionError("mutual authentication missing")
    except ssl.SSLError as e:
        assert e.reason == "TLSV13_ALERT_CERTIFICATE_REQUIRED", e
        reason = e.reason
    finally:
        conn.close()
    tls.load_cert_chain("phone.pem", "phone.key")
    headers = {"Content-Type": "application/json", "Origin": url}
    modes = ["default", "nodelay", "batched"]
    samples = {mode: {"fresh": [], "reuse": []} for mode in modes}
    order = []
    for i in range(6):
        # Rotate the order so no option always runs first.
        for mode in modes[i % 3 :] + modes[: i % 3]:
            control("mode " + mode)
            order.append(mode)
            conn = connect()
            try:
                for series in samples[mode].values():
                    start = monotonic()
                    conn.request("POST", "/inspect", b'{"op":"list"}', headers)
                    response = conn.getresponse()
                    assert (
                        response.status == 200
                        and len(json.loads(response.read())["panes"]) == 2
                    )
                    series.append(round((monotonic() - start) * 1000, 2))
            finally:
                conn.close()
    control("mode batched")
    return dict(
        samples=samples,
        order=order,
        benchmark_posts=2 * len(order),
        no_certificate=reason,
    )


class Touch:
    def __init__(self, browser, url, name, w, h):
        context = browser.new_context(
            viewport={"width": w, "height": h},
            has_touch=True,
            is_mobile=True,
            client_certificates=[
                dict(
                    origin=url,
                    certPath=Path(name + ".pem").resolve(),
                    keyPath=Path(name + ".key").resolve(),
                )
            ],
        )
        page = self.page = context.new_page()
        page.set_default_timeout(4200)
        self.status = page.get_by_role("status")
        self.action = page.locator("#action")
        self.cells = page.locator("dd")
        self.ops = []
        page.on(
            "request",
            lambda r: (
                self.ops.append(r.post_data_json["op"]) if r.method == "POST" else None
            ),
        )
        response = page.goto(url, timeout=7000)
        assert response.status == 200, (response.status, page.title())
        self.check("Choose Share once")

    def check(self, text, row=None):
        expect(self.status).to_contain_text(text)
        expect(self.cells).to_have_text(row or [])
        assert self.page.evaluate(
            "document.documentElement.scrollWidth<=innerWidth && window.isSecureContext"
        )

    def tap(self, label, expected, row=None):
        expect(self.action).to_have_text(label)
        self.action.tap()
        self.check(expected, row)

    def offer(self):
        self.tap("Refresh", "One read available")

    def capture(self, dest, name):
        self.page.screenshot(path=dest / (name + ".png"), full_page=True)


def run(port, dest):
    data = transport(port)
    url = f"https://192.0.2.1:{port}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True)
        try:
            a = Touch(browser, url, "phone", 390, 760)
            b = Touch(browser, url, "tablet", 768, 720)
            control("share phone 1")
            a.offer()
            b.tap("Refresh", "Choose Share once")
            a.capture(dest, "offered")
            control("share phone 2")
            a.tap("Read row", "Selection expired")
            a.offer()
            # Leave the same approval open on another client for this identity.
            old = a.page.context.new_page()
            old.goto(url)
            expect(old.locator("#action")).to_have_text("Read row")
            control("drop")
            a.action.tap()
            expect(a.status).to_have_text(
                re.compile("Connection interrupted|Read already used")
            )
            expect(a.cells).to_have_count(0)
            data["lost_status"] = a.status.inner_text()
            a.page.wait_for_timeout(1400)
            assert a.ops.count("read") == 2, a.ops
            a.capture(dest, "lost")
            a.tap("Refresh", "Choose Share once")
            control("share phone 2")
            old.locator("#action").tap()
            expect(old.get_by_role("status")).to_contain_text("Read already used")
            expect(old.locator("dd")).to_have_count(0)
            assert old.evaluate(
                "performance.getEntriesByType('measure').map(e=>e.name)"
            ) == ["list", "selected", "read"]
            old.close()
            a.offer()
            a.tap(
                "Read row",
                "one read used",
                ["Cascade Pass", "Cascades", "12.0", "Open"],
            )
            a.capture(dest, "delivered")
            control("share phone 3")
            a.offer()
            control("revoke phone")
            a.tap("Read row", "Device access ended")
            a.capture(dest, "revoked")
            b.tap("Refresh", "Choose Share once")
            control("share tablet 3")
            b.offer()
            b.tap(
                "Read row", "one read used", ["Tolmie Peak", "Rainier", "9.0", "Open"]
            )
            b.capture(dest, "second")
            control("share tablet 1")
            control("restart")
            b.tap("Refresh", "Choose Share once")
            control("park")
            b.tap("Refresh", "Tab parked")
            control("recover")
            b.tap("Refresh", "Choose Share once")
            data["browser_posts"] = len(a.ops) + len(b.ops) + 3
            data["browser"] = browser.version
            for name, client in [("phone", a), ("tablet", b)]:
                times = client.page.evaluate(
                    "performance.getEntriesByType('measure').map(e=>[e.name,Math.round(e.duration*10)/10])"
                )
                assert [op for op, _ in times] == client.ops
                data[name] = times
        finally:
            browser.close()
    data.update(
        network=os.stat("/proc/self/ns/net").st_ino,
        linux=platform.release(),
        playwright=version("playwright"),
        delay_ms=25,
    )
    (dest / "measurements.json").write_text(json.dumps(data))
    control("finish")


if __name__ == "__main__":
    assert (
        __debug__
        and os.getuid()
        and {n for _, n in socket.if_nameindex()} == {"lo", "device0"}
    )
    assert (
        int(Path("/proc/self/status").read_text().split("CapEff:")[1].split()[0], 16)
        == 0
    )
    dest = Path(sys.argv[1])
    dest.mkdir(parents=True)
    run(int(input()), dest)
