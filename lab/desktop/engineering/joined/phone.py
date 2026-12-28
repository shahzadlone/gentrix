"""Touch reader for the joined trial, inside its existing loopback-only namespace."""

from contextlib import contextmanager
import csv
import os
from pathlib import Path
import socket
import sys

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from advance.roam.trial import DEADLINE_MS, gateway, receive


class Device:
    def __init__(self, page, control, dest, source):
        self.page = page
        self.control = control
        self.dest = dest
        with source.open(newline="") as stream:
            rows = csv.reader(stream)
            self.columns = next(rows)
            self.rows = list(rows)
        self.action = page.locator("#action")
        self.status = page.get_by_role("status")
        self.data = page.get_by_role("button", name="data · p3", exact=True)
        self.cells = page.locator("dd")
        self.requests = []
        self.reads = []
        self.events = None
        self.lost = False
        page.on("request", self._request)

    def _request(self, request):
        if request.method == "POST":
            self.requests.append(request.post_data_json)

    def _check(self, *ops, pane="p3"):
        assert [r["op"] for r in self.requests] == list(ops), self.requests
        for request in self.requests:
            if pane and request["op"] != "list":
                assert request["pane"] == pane, request
        self.requests.clear()

    def refresh(self, shared: bool):
        assert not (self.lost and shared), (
            "check the consumed grant before sharing again"
        )
        # Never tap the dual-purpose action when it would consume a pending grant.
        if (
            self.data.get_attribute("aria-pressed") == "true"
            and self.action.inner_text() == "Refresh"
        ):
            self.action.tap()
        else:
            self.data.tap()
        expect(self.status).to_contain_text(
            "One read available" if shared else "Choose Share once"
        )
        expect(self.data).to_have_attribute("aria-pressed", "true")
        expect(self.action).to_have_text("Read row" if shared else "Refresh")
        expect(self.cells).to_have_count(0)
        self._check("list", "selected")
        self.lost = False

    def _tap_read(self):
        expect(self.action).to_have_text("Read row")
        self.action.tap()

    def drop(self):
        self.control.send("drop")
        assert receive(self.control) == "armed"
        self._tap_read()
        expect(self.status).to_contain_text(
            "Connection interrupted. Refresh to check. Nothing was retried."
        )
        expect(self.action).to_have_text("Refresh")
        expect(self.cells).to_have_count(0)
        self.page.wait_for_timeout(2 * DEADLINE_MS)
        self._check("read")
        self.reads.append("discarded")
        self.lost = True

    def read(self, trail: str):
        self._tap_read()
        expect(self.status).to_contain_text("one read used")
        expect(self.page.locator("dt")).to_have_text(self.columns)
        expect(self.cells).to_have_text(
            next(row for row in self.rows if row[0] == trail)
        )
        expect(self.cells.first).to_be_visible()
        expect(self.action).to_have_text("Refresh")
        self._check("read")
        self.reads.append("ok")

    def capture(self, stem):
        self.page.screenshot(path=self.dest / f"{stem}.png")

    def receipt(self):
        """Finish the gateway after the last interaction and return its event list."""
        if self.events is None:
            self.control.send("finish")
            self.events = receive(self.control)
            assert not self.lost and not self.requests
            assert [
                e["outcome"] for e in self.events if e["op"] == "read"
            ] == self.reads
            timings = self.page.evaluate(
                "performance.getEntriesByType('measure').map(e=>[e.name,e.duration])"
            )
            for event, (op, ms) in zip(self.events, timings, strict=True):
                assert event["op"] == op
                event["client_ms"] = round(ms, 2)
                if event["outcome"] == "discarded":
                    assert (
                        event["trail"]
                        and event["received"] == 0
                        and event["discarded"] > 0
                    )
                else:
                    assert event["outcome"] == "ok", event
        return self.events


@contextmanager
def phone(t, dest):
    if not __debug__ or os.getuid() == 0 or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError(
            "use an unprivileged loopback-only namespace with assertions enabled"
        )
    with gateway(t.root / "inspect") as (control, url), sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True)
        try:
            page = browser.new_page(
                viewport={"width": 390, "height": 760}, has_touch=True, is_mobile=True
            )
            page.set_default_timeout(3000)
            device = Device(page, control, dest, t.root / "home/routes.csv")
            page.goto(url)
            expect(device.action).to_be_enabled()
            # The existing reader opens the last pane, which need not be Data.
            device._check("list", "selected", pane=None)
            yield device
            device.receipt()
        finally:
            browser.close()
