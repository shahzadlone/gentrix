"""Drive the unmodified local file with Playwright. No test hooks or page-state writes."""

from base64 import b64encode
from io import BytesIO
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright


PAGE = Path(__file__).with_name("handset.html")
PORTRAIT = {"width": 390, "height": 844}
SAMPLE = "Ferry 42 at dawn"
ACCENT = " cafe\u0301"


def shot(page, out, name):
    with Image.open(BytesIO(page.screenshot())) as image:
        image.save(out / "images" / f"{name}.webp", lossless=True)


def button(page, label):
    return page.get_by_role("button", name=label, exact=True)


def open_file(page):
    page.goto(PAGE.as_uri())
    expect(page.locator("#source")).to_have_text("Automation · not hardware")
    expect(page.locator("#exercise")).to_be_visible()


def resize(page, width, height):
    page.set_viewport_size(dict(width=width, height=height))
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => resolve()))"
    )
    layout = page.evaluate("""() => {
      const targets = [...document.querySelectorAll('button, summary, select, .options label')]
        .map(el => el.getBoundingClientRect()).filter(r => r.height > 0);
      const box = document.querySelector('#draft').getBoundingClientRect();
      return {width: innerWidth, height: innerHeight, content: document.documentElement.scrollWidth,
        minTarget: Math.min(...targets.flatMap(r => [r.width,r.height])),
        draftInView: box.y >= 0 && box.bottom <= innerHeight};
    }""")
    assert (layout["width"], layout["height"]) == (width, height), layout
    assert layout["content"] <= width and layout["minTarget"] >= 44, layout
    return layout


def covered(page, sample):
    expect(button(page, "Show draft")).to_be_visible()
    expect(page.locator("#draft")).to_be_hidden()
    assert page.locator("#draft").input_value() == ""
    assert sample not in page.locator("body").inner_text()


def reveal(page, sample):
    button(page, "Show draft").tap()
    expect(page.locator("#draft")).to_have_value(sample)


def receipt(page, sample):
    button(page, "Prepare receipt").tap()
    text = page.locator("#receipt").input_value()
    assert sample not in text and "Ferry" not in text
    record = json.loads(text)
    assert set(record) == {
        "exercise",
        "source",
        "storage",
        "selfReportedDevice",
        "events",
        "observations",
    }
    assert record["source"] == "automation" and record["selfReportedDevice"] == "none"
    assert all(type(n) is int and n >= 0 for n in record["events"].values())
    assert all(
        answer in ("Skip", "Pass", "Issue")
        for answer in record["observations"].values()
    )
    return record


def leave_and_return(page, observer, out, sample):
    # Neither Playwright's always-focused tabs nor a manual cover prove
    # visibility loss. Navigate the real document out of the history slot.
    page.goto("about:blank")
    # In Firefox the new document can finish loading before the old one's
    # pagehide save is visible. Wait for that real write, not a fixed delay.
    observer.wait_for_function("""() =>
        JSON.parse(localStorage.getItem('gentrix.field.1.automation'))?.events.pageHides > 0""")
    page.go_back(wait_until="load")
    covered(page, sample)
    shot(page, out, "covered")
    reveal(page, sample)


def journey(context, out, engine):
    observer = context.pages[0] if context.pages else context.new_page()
    open_file(observer)
    page = context.new_page()
    open_file(page)
    draft = page.locator("#draft")
    expect(draft).to_have_value("")
    draft.tap()
    page.keyboard.type(SAMPLE)
    page.keyboard.insert_text(ACCENT)
    sample = SAMPLE + ACCENT
    expect(draft).to_have_value(sample)
    if engine == "chromium":
        # Real browser composition dispatch through the protocol, not a handset IME.
        cdp = context.new_cdp_session(page)
        cdp.send(
            "Input.imeSetComposition",
            {"text": " cote", "selectionStart": 5, "selectionEnd": 5},
        )
        expect(draft).to_have_value(sample + " cote")
        cdp.send("Input.insertText", {"text": " côté quai"})
        sample += " côté quai"
        expect(draft).to_have_value(sample)
        expect(page.locator("#ends")).to_have_text("1")
        shot(page, out, "editing")
    expect(page.locator("#mode")).to_contain_text("Saved locally")
    layouts = [resize(page, 390, 480)]
    if engine == "chromium":
        expect(page.locator("#view")).to_contain_text("1 editing shrinks")
        assert layouts[0]["draftInView"], layouts
    layouts.append(resize(page, 844, 390))
    expect(draft).to_have_value(sample)
    if engine == "chromium":
        shot(page, out, "turned")
    layouts.extend([resize(page, 320, 568), resize(page, **PORTRAIT)])
    expect(draft).to_have_value(sample)
    # A manual cover is not credited to page visibility. Preserve a real selection.
    page.keyboard.press("Shift+ArrowLeft")
    selected = draft.evaluate("el => [el.selectionStart, el.selectionEnd]")
    assert selected[1] > selected[0], selected
    hides = page.locator("#hiddenCount").inner_text()
    button(page, "Cover now").tap()
    covered(page, sample)
    reveal(page, sample)
    assert page.locator("#hiddenCount").inner_text() == hides
    assert draft.evaluate("el => [el.selectionStart, el.selectionEnd]") == selected
    leave_and_return(page, observer, out, sample)
    observer.close()
    record = receipt(page, sample)
    events = record["events"]
    assert record["storage"] == "local" and set(record["observations"].values()) == {
        "Skip"
    }
    assert events["inputs"] >= len(SAMPLE) and events["touches"] and events["keys"]
    assert events["pageHides"] and events["covers"] == 1, events
    assert events["reads"] or events["cachedReturns"]
    if engine == "chromium":
        assert events["starts"] == events["ends"] == 1 and events["updates"]
        shot(page, out, "receipt")
        button(page, "Copy receipt").tap()
        expect(page.locator("#notice")).not_to_be_empty()
        if "selected" in page.locator("#notice").inner_text():
            assert page.locator("#receipt").evaluate(
                "el => el.selectionStart === 0 && el.selectionEnd === el.value.length"
            )
        else:
            expect(page.locator("#notice")).to_have_text("Copied without the draft.")
    return dict(layouts=layouts, after_back=record), sample


def recovery(context, out, sample, previous):
    page = context.pages[0]
    open_file(page)
    covered(page, sample)
    shot(page, out, "reopened")
    reveal(page, sample)
    after = receipt(page, sample)
    assert after["events"]["reads"] > previous["events"]["reads"]
    assert after["events"]["inputs"] == previous["events"]["inputs"]
    button(page, "Clear run").tap()
    button(page, "Cancel").tap()
    expect(page.locator("#draft")).to_have_value(sample)
    # A second tab opens the same record. Clearing it must not let the
    # now-obsolete first tab resurrect the draft on close.
    other = context.new_page()
    open_file(other)
    covered(other, sample)
    button(other, "Clear run").tap()
    button(other, "Erase run").tap()
    expect(other.locator("#notice")).to_have_text("Run cleared from this browser.")
    page.close()
    other.reload()
    expect(other.locator("#draft")).to_be_visible()
    expect(other.locator("#draft")).to_have_value("")
    expect(other.locator("#inputs")).to_have_text("0")
    expect(other.locator("#reads")).to_have_text("0")
    return after


def denied(context, out):
    # The identical HTML in a real opaque origin cannot access localStorage.
    page = context.new_page()
    page.goto("data:text/html;base64," + b64encode(PAGE.read_bytes()).decode("ascii"))
    expect(page.locator("#mode")).to_contain_text("Memory only")
    page.locator("#draft").tap()
    page.keyboard.type(SAMPLE)
    button(page, "Cover now").tap()
    covered(page, SAMPLE)
    reveal(page, SAMPLE)
    shot(page, out, "denied")
    record = receipt(page, SAMPLE)
    assert record["storage"] == "denied" and record["events"]["reads"] == 0
    page.reload()
    expect(page.locator("#draft")).to_have_value("")
    expect(page.locator("#inputs")).to_have_text("0")
    return record


def main(out):
    if not __debug__:
        raise RuntimeError("Assertions required")
    results = dict(
        lane="Linux desktop automation · no physical device",
        physical="pending: handset keyboard, app switch, lock, actual rotation, offline reopen and accessibility",
        geometry="viewport changes, not sensor rotation or a software keyboard",
        return_path="navigate away and back; a browser history return, not an OS app switch",
        chromium_composition="CDP IME preedit and commit, not an installed handset keyboard",
        chromium_recovery="fresh browser process, same disposable profile and local file",
        chromium_clear="cancel, erase from a second tab, close stale tab, reload empty",
        chromium_denial="same file bytes on opaque data: origin; memory-only cover and return, reload empty",
    )
    errors, requests = [], []

    def observe(ctx):
        ctx.set_default_timeout(6000)
        ctx.on("weberror", lambda error: errors.append(str(error.error)))
        ctx.on("request", lambda req: requests.append(urlsplit(req.url).scheme))

    with sync_playwright() as pw:
        for engine in (pw.chromium, pw.firefox):
            print(engine.name, flush=True)
            options = dict(viewport=PORTRAIT, has_touch=True, reduced_motion="reduce")
            if engine.name == "chromium":
                options.update(is_mobile=True, chromium_sandbox=True)
            profile = Path.cwd() / engine.name
            with engine.launch_persistent_context(profile, **options) as ctx:
                observe(ctx)
                stats, sample = journey(ctx, out, engine.name)
                results[engine.name] = dict(version=ctx.browser.version, **stats)
            if engine.name == "chromium":
                with engine.launch_persistent_context(profile, **options) as ctx:
                    observe(ctx)
                    results["chromium"]["after_relaunch"] = recovery(
                        ctx, out, sample, stats["after_back"]
                    )
                    results["chromium"]["denied"] = denied(ctx, out)
    assert not errors, errors
    assert not set(requests) - {"file", "about", "data"}, requests
    results["network_requests"] = 0
    results["images"] = sorted(path.name for path in (out / "images").glob("*.webp"))
    (out / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
