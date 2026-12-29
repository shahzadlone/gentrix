"""Desktop touch qualification against a real, disposable HTTP writer."""

from contextlib import contextmanager
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
from select import select
import socket
import subprocess
import sys
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from desk import database


PORTRAIT = {"width": 390, "height": 844}
SAMPLE = "First ferry at 06:40.\nTwo bikes aboard, bound for the café."
SECOND = "North pier clear."
STALE = "Late departure at noon."


def link(state):
    os.write(3, f"{state}\n".encode())
    assert select([4], [], [], 3)[0] and os.read(4, 32).strip().decode() == state
    (info,) = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    assert info["ifname"] == "lo" and ("UP" in info["flags"]) == (state == "up")


def event(server):
    assert select([server.stdout], [], [], 5)[0], "desk did not reach checkpoint"
    return server.stdout.readline().strip()


@contextmanager
def desk(port, stop="none"):
    script = Path(__file__).with_name("desk.py")
    with subprocess.Popen(
        [sys.executable, "-B", script, str(port), stop],
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            bound = int(event(server))
            assert bound and (not port or bound == port)
            yield server, bound
        finally:
            server.kill()
            assert server.wait(timeout=3) == -9


def rows():
    with database() as db:
        return db.execute("SELECT id,note,serial FROM log ORDER BY serial").fetchall()


def permit(enabled):
    with database() as db:
        db.execute("UPDATE writer SET enabled=?", (enabled,))
        db.commit()


def arrivals():
    path = Path("arrivals")
    return path.read_text().splitlines() if path.exists() else []


def replay(port, key, note):
    # Separate API probes, never a browser retry.
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(
            "POST",
            "/log",
            json.dumps(dict(id=key, note=note)),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        return response.status, json.load(response)
    finally:
        conn.close()


def tap(page, label):
    page.get_by_role("button", name=label, exact=True).tap()


def title(page, text):
    expect(page.locator("#title")).to_have_text(text)


def draft(page, text, locked):
    field = page.get_by_role("textbox", name="Field note")
    expect(field).to_have_value(text)
    assert field.is_editable() != locked
    expect(page.locator("#storage")).to_have_text("Saved in this browser")


def layout(page, width, height):
    page.set_viewport_size(dict(width=width, height=height))
    size = page.evaluate("""() => {
      const buttons = [...document.querySelectorAll('button')].map(b => b.getBoundingClientRect());
      return [innerWidth,innerHeight,document.documentElement.scrollWidth,
        Math.min(...buttons.flatMap(b => [b.width,b.height]))];
    }""")
    assert size[:3] == [width, height, width] and size[3] >= 44, size
    return size


def offline_open(ctx, page, origin, expected, sample, locked):
    # Discard the document, not the profile. A cached API reply must never
    # substitute for the missing connection.
    fresh = ctx.new_page()  # Closing Firefox's last tab would close its window.
    page.close()
    page = fresh
    response = page.goto(origin)
    assert response.ok and page.evaluate("!!navigator.serviceWorker.controller")
    if ctx.browser.browser_type.name == "chromium":
        assert response.from_service_worker
    title(page, expected)
    expect(page.locator("#note")).to_be_hidden()
    expect(page.locator("#note")).to_have_value("")
    assert sample not in page.locator("body").inner_text()
    tap(page, "Show note")
    draft(page, sample, locked)
    return page


def journey(ctx, out, results, engine):
    errors, posts, failures, responses = [], [], [], []
    ctx.set_default_timeout(6000)
    ctx.on("weberror", lambda err: errors.append(str(err.error)))
    ctx.on(
        "request",
        lambda req: posts.append(req.post_data_json) if req.method == "POST" else None,
    )
    ctx.on(
        "requestfailed",
        lambda req: failures.append(urlsplit(req.url).path.split("/")[1]),
    )
    ctx.on(
        "response",
        lambda res: (
            responses.append(res.status)
            if urlsplit(res.url).path.split("/")[1] in ("access", "receipt", "log")
            else None
        ),
    )

    def shot(name, caption):
        stem = "roaming-" + name
        layout(page, **PORTRAIT)
        with Image.open(BytesIO(page.screenshot(full_page=True))) as image:
            image.save(out / "images" / f"{stem}.webp", lossless=True)
        results["shots"].append([stem, engine.title() + " · " + caption])

    with desk(0, "before-commit") as (server, port):
        origin = f"http://127.0.0.1:{port}/"
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(origin)
        title(page, "Ready to send")
        expect(page.locator("#shell")).to_have_text("Offline page ready")
        page.wait_for_function("!!navigator.serviceWorker.controller")
        page.locator("#note").tap()
        page.keyboard.type("First ferry")
        link("down")
        page = offline_open(ctx, page, origin, "Keep writing", "First ferry", False)
        page.locator("#note").fill(SAMPLE)
        draft(page, SAMPLE, False)
        layouts = [layout(page, w, h) for w, h in [(320, 568), (844, 390), (390, 844)]]
        if engine == "chromium":
            shot(
                "offline",
                "Reopened from the offline page cache. Edits stay local while the link is down.",
            )
        link("up")
        tap(page, "Check connection")
        title(page, "Ready to send")
        draft(page, SAMPLE, False)
        assert not posts and not arrivals()
        tap(page, "Send note")
        assert event(server) == "before-commit"
        link("down")
    # The desk process died with an open SQLite transaction, before replying.
    title(page, "Delivery unknown")
    draft(page, SAMPLE, True)
    assert not rows()
    assert len(posts) == 1 and posts[0]["note"] == SAMPLE
    key = posts[0]["id"]
    assert arrivals() == [key]
    page = offline_open(ctx, page, origin, "Check before sending", SAMPLE, True)
    tap(page, "Check receipt")
    title(page, "Delivery unknown")
    if engine == "firefox":
        shot(
            "unknown",
            "The send broke before commit. The offline receipt check cannot settle delivery.",
        )
    link("up")
    with desk(port, "after-commit") as (server, _):
        tap(page, "Check receipt")
        title(page, "No receipt found")
        draft(page, SAMPLE, True)
        assert arrivals() == [key] and len(posts) == 1
        if engine == "chromium":
            shot(
                "absent",
                "Only a live negative lookup unlocks a deliberate retry with the same request number.",
            )
        tap(page, "Retry same request")
        assert event(server) == "after-commit"
        link("down")
    # This time the SQLite commit is durable but no HTTP response went out.
    title(page, "Delivery unknown")
    assert rows() == [(key, SAMPLE, 1)]
    assert len(posts) == 2 and posts[1] == posts[0] and arrivals() == [key, key]
    page = offline_open(ctx, page, origin, "Check before sending", SAMPLE, True)
    tap(page, "Check receipt")
    title(page, "Delivery unknown")
    if engine == "chromium":
        shot(
            "lost",
            "Commit survived the second cut. With no reply yet the client still refuses to resend.",
        )
    link("up")
    with desk(port):
        permit(False)
        tap(page, "Check receipt")
        title(page, "Access removed")
        draft(page, SAMPLE, True)
        assert len(posts) == 2 and arrivals() == [key, key]
        permit(True)
        tap(page, "Check receipt")
        title(page, "Entry recorded")
        expect(page.locator("#reference")).to_have_text("Receipt / 0001")
        draft(page, SAMPLE, True)
        assert (
            len(posts) == 2
            and arrivals() == [key, key]
            and rows() == [(key, SAMPLE, 1)]
        )
        if engine == "chromium":
            shot(
                "receipt",
                "After access returns, a read alone confirms the original entry. No third send.",
            )
        tap(page, "New note")
        title(page, "Ready to send")
        page.locator("#note").fill(SECOND)
        tap(page, "Send note")
        title(page, "Entry recorded")
        expect(page.locator("#reference")).to_have_text("Receipt / 0002")
        second = posts[2]["id"]
        assert second != key and rows() == [(key, SAMPLE, 1), (second, SECOND, 2)]
        tap(page, "New note")
        title(page, "Ready to send")
        page.locator("#note").fill(STALE)
        permit(False)  # The already-open client still believes it can send.
        tap(page, "Send note")
        title(page, "Access removed")
        draft(page, STALE, True)
        if engine == "firefox":
            shot(
                "revoked",
                "An open writer loses permission. The desk refuses the new note; its browser copy remains.",
            )
        page.reload()
        title(page, "Check before sending")
        tap(page, "Show note")
        draft(page, STALE, True)
        tap(page, "Check receipt")
        title(page, "Access removed")
        assert len(posts) == 4 and arrivals() == [key, key, second, posts[3]["id"]]
        assert responses == [200, 200, 404, 403, 200, 200, 201, 200, 403, 403], (
            responses
        )
        assert (
            failures.count("log") == 2
            and failures.count("receipt") == 2
            and failures.count("access") == 1
        ), failures
        assert not errors, errors
        permit(True)
        duplicate, receipt = replay(port, key, SAMPLE)
        assert duplicate == 200 and receipt == dict(id=key, note=SAMPLE, serial=1)
        conflict, _ = replay(port, key, SECOND)
        assert conflict == 409 and rows() == [(key, SAMPLE, 1), (second, SECOND, 2)]
        return dict(
            version=ctx.browser.version,
            layouts=layouts,
            offline_tab_reopens=3,
            failed_fetches=failures,
            http_statuses=responses,
            interrupted=dict(
                browser_posts=2,
                distinct_keys=len({x["id"] for x in posts[:2]}),
                rows_before_commit=0,
                rows_after_commit=1,
                recovered_by="GET",
            ),
            ordinary_write=201,
            revoked_lookup=403,
            stale_write=403,
            total_browser_posts=len(posts),
            separate_api_replays=[duplicate, conflict],
            final_rows=len(rows()),
        )


def main(out):
    if not __debug__ or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use roaming/run.sh with assertions enabled")
    results = dict(
        lane="Desktop Playwright touch, isolated loopback HTTP + SQLite, one test writer. Not the runtime gateway.",
        cuts="Namespace lo down then SIGKILL before COMMIT and after COMMIT before reply; same origin and database on restart.",
        physical="Not qualified: no handset, radio handoff, OS eviction, mobile keyboard or lock tested.",
        layout_columns=["width", "height", "content width", "minimum button edge"],
        shots=[],
    )
    with sync_playwright() as pw:
        for engine in (pw.chromium, pw.firefox):
            print(engine.name)
            work = Path.cwd() / engine.name
            work.mkdir()
            os.chdir(work)
            options = dict(
                viewport=PORTRAIT,
                has_touch=True,
                device_scale_factor=2,
                reduced_motion="reduce",
            )
            if engine.name == "chromium":
                options.update(is_mobile=True, chromium_sandbox=True)
            with engine.launch_persistent_context(work / "profile", **options) as ctx:
                results[engine.name] = journey(ctx, out, results, engine.name)
            os.chdir(work.parent)
    (out / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
