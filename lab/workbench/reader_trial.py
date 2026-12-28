"""A trusted local browser binding, never a published shell or HTTP listener."""

import json
from pathlib import Path
import sys
from importlib.metadata import version
from playwright.sync_api import sync_playwright, expect
from journey import workspace


def exercise(t, dest):
    host = t.start()
    files = host.act("launch", host="home", tool="files")["panes"][1]
    data = host.act("open", pane=files["id"], pin=files["pin"])["panes"][2]
    pane = data["id"]
    inspector = t.link("inspect")
    methods = []

    def bridge(method, args):
        methods.append(method)
        return inspector.ask(method, **args)

    def choose(index):
        row = host.act("select", pane=pane, row=index)["panes"][2]
        host.act("share", pane=pane, pin=row["pin"])

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True)
        page = browser.new_page(
            viewport={"width": 390, "height": 760},
            has_touch=True,
            is_mobile=True,
            offline=True,
        )
        page.set_default_timeout(3500)
        page.expose_function("inspectPane", bridge)
        page.goto(Path(__file__).with_name("reader.html").resolve().as_uri())
        status = page.get_by_role("status")
        action = page.locator("#action")
        expect(status).to_contain_text("Choose Share once")
        expect(page.locator("body")).not_to_contain_text("Skyline")
        page.get_by_role("button", name="files · " + files["id"]).tap()
        expect(page.locator("#target")).to_contain_text("ROW 1")
        choose(1)
        page.get_by_role("button", name="data · " + pane).tap()
        expect(action).to_have_text("Read row")
        # The next row is also authorized, but the tap named the old selection.
        choose(2)
        action.tap()
        expect(status).to_contain_text("expired")
        expect(page.locator("dd")).to_have_count(0)
        action.tap()
        expect(action).to_have_text("Read row")
        action.tap()
        expect(page.locator("dd")).to_have_text(
            ["Cascade Pass", "Cascades", "12.0", "Open"]
        )
        assert "Maple Pass" not in page.locator("body").inner_text()
        sizes = [[390, 760], [320, 640], [844, 390]]
        for w, h in sizes:
            page.set_viewport_size({"width": w, "height": h})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert all(
                b.bounding_box()["height"] >= 44
                for b in page.get_by_role("button").all()
            )
            if w == 390:
                page.screenshot(path=dest / "images/phone.png")
        action.tap()
        expect(status).to_contain_text("Choose Share once")
        expect(page.locator("dd")).to_have_count(0)
        host.act("park")
        action.tap()
        expect(status).to_contain_text("Tab parked")
        host.act("recover")
        t.disconnect(crash=True)
        host = t.start()
        inspector = t.link("inspect")
        action.tap()
        expect(status).to_contain_text("Choose Share once")
        expect(page.locator("#target")).to_contain_text("ROW 3")
        assert not host.state()["writer"] and methods.count("read") == 2
        report = {
            "chromium": browser.version,
            "playwright": version("playwright"),
            "sizes": sizes,
            "methods": methods,
            "restored": page.locator("#target").inner_text(),
        }
        browser.close()
        return report


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    folder = Path(sys.argv[3])
    (folder / "images").mkdir(parents=True, exist_ok=True)
    with workspace(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), 5) as t:
        result = exercise(t, folder)
    print(result)
    (folder / "reader.json").write_text(json.dumps(result, indent=2) + "\n")
