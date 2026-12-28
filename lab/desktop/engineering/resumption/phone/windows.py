"""Chromium peers on loopback, no Android bridge. Same page and Rust guest."""

import json
from pathlib import Path
import socket, sys
from types import SimpleNamespace
from playwright.sync_api import expect, sync_playwright
from return_test import LOCAL, HERE, Receiver, gateway, appliance


def editor(browser, url):
    context = browser.new_context(
        viewport={"width": 390, "height": 760},
        has_touch=True,
        is_mobile=True,
        client_certificates=[
            dict(
                origin=url,
                certPath=Path("phone.pem").resolve(),
                keyPath=Path("phone.key").resolve(),
            )
        ],
    )
    page = context.new_page()
    page.set_default_timeout(5000)
    assert page.goto(url).status == 200
    return page


def prepare(page, text):
    expect(page.locator("#headline")).to_have_text("Ready for one note")
    page.locator("textarea").fill(text)
    page.get_by_role("button", name="Review note").tap()
    expect(page.locator("#main")).to_have_text("Send note")


def submit(page, status):
    page.get_by_role("button", name="Send note").tap()
    expect(page.locator("#headline")).to_have_text(status)


def exercise():
    root = Path.cwd()
    with (
        appliance(root, "defra") as host,
        gateway(
            SimpleNamespace(root=root),
            LOCAL,
            root,
            ("phone",),
            "nodelay",
            handler=Receiver,
        ) as (s, ids),
        sync_playwright() as pw,
    ):
        s.owner = host
        s.arm = False
        s.page = (HERE / "review.html").read_bytes()
        url = "https://" + s.authority
        assert host.ask("offer", ids["phone"])["result"] == "offered"
        browser = pw.chromium.launch(
            chromium_sandbox=True, args=["--disable-local-storage"]
        )
        window = editor(browser, url)
        expect(window.locator("#headline")).to_have_text("Storage unavailable")
        expect(window.locator("#main")).to_be_disabled()
        assert not s.events and host.ask("audit")["count"] == 0
        browser.close()
        browser = pw.chromium.launch(chromium_sandbox=True)
        a = editor(browser, url)
        b = editor(browser, url)
        prepare(a, "North")
        prepare(b, "South")
        submit(a, "Saved on Home")
        submit(b, "Not sent")
        expect(b.locator("textarea")).to_have_value("South")
        assert [e["result"] for e in s.events if e["op"] == "send"] == [
            "saved",
            "denied",
        ]
        # A shared browser profile can see an unresolved reference in both tabs.
        with s.guard:
            assert host.ask("offer", ids["phone"])["result"] == "offered"
            s.arm = True
        a.reload()
        prepare(a, "East")
        other = a.context.new_page()
        other.goto(url)
        prepare(other, "West")
        posts = []
        a.on(
            "request",
            lambda r: (
                posts.append(r.post_data_json["op"]) if r.method == "POST" else None
            ),
        )
        submit(a, "Delivery uncertain")
        assert posts == ["send"]
        arrivals = [e for e in s.events if "same_as_interruption" in e]
        assert arrivals and all(e["same_as_interruption"] for e in arrivals)
        expect(other.locator("#headline")).to_have_text("Check your last note")
        saved = a.context.storage_state()["origins"][0]["localStorage"]
        assert len(saved) == 1 and saved[0]["value"] == s.interrupted_id
        host.start()
        other.get_by_role("button", name="Check receipt").tap()
        expect(other.locator("#headline")).to_have_text("Saved on Home")
        expect(other.locator("textarea")).to_have_value("West")
        expect(a.locator("#headline")).to_have_text("Check your last note")
        a.get_by_role("button", name="Check receipt").tap()
        expect(a.locator("#headline")).to_have_text("Saved on Home")
        expect(a.locator("textarea")).to_have_value("")
        assert posts == ["send", "receipt"]
        assert not a.context.storage_state()["origins"]
        assert [n["text"] for n in host.ask("audit")["notes"]] == ["North", "East"]
        result = dict(
            chromium=browser.version,
            events=s.events,
            storage_blocked_posts=0,
            interrupted_client_posts=posts,
            interrupted_arrivals=len(arrivals),
            notes=2,
            stale_draft_preserved=True,
            sibling_draft_preserved=True,
        )
        browser.close()
        return result


if __name__ == "__main__":
    assert __debug__ and socket.if_nameindex() == [(1, "lo")]
    Path(sys.argv[1]).write_text(json.dumps(exercise(), indent=2) + "\n")
