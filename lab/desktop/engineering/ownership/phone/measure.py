"""Client sees only a loopback relay. Rust owns the private note disk and decisions."""

from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json, os, re, socket, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1] / "resumption/phone"
sys.path.insert(0, str(BASE))
from return_test import (
    APP,
    ORIGIN,
    Relay,
    Bridge,
    adb,
    android,
    appliance,
    capture,
    launch,
    page,
    tap,
    upstream,
)


class Link:
    def __init__(self, host, server, device, post):
        self.host = host
        self.server = server
        self.device = device
        self.post = post
        self.delay = 0
        self.written = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.up = True

    def send(self, packet):
        if not self.up:
            raise OSError("route unavailable")
        answer = self.post("phone", packet)
        if json.loads(packet)["op"] == "send":
            self.written.set()
            if not self.release.wait(18):
                raise TimeoutError()
            if self.delay:
                time.sleep(self.delay / 1000)
        return answer

    def offer(self):
        with self.server.guard:
            assert self.host.ask("offer", self.device)["result"] == "offered"

    def saved(self):
        with self.server.guard:
            return [n["text"] for n in self.host.ask("audit")["notes"]]


def client_page():
    script = "\n".join((HERE / n).read_text() for n in ("probe.js", "journey.js"))
    return (
        (BASE / "review.html")
        .read_text()
        .replace("</html>", f"<script>{script}</script></html>")
        .encode()
    )


@contextmanager
def relay(link, guest):
    address = Path.cwd() / "mobile"
    with (
        Bridge(str(address), Relay)
        if guest
        else ThreadingHTTPServer(("127.0.0.1", 18282), Relay)
    ) as http:
        http.authority = ORIGIN
        http.page = client_page()
        http.guard = threading.Lock()
        http.transport = link.send
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        if guest:
            adb("reverse", "tcp:18282", "localfilesystem:" + str(address))
        try:
            yield
        finally:
            link.release.set()
            if guest:
                adb("reverse", "--remove", "tcp:18282")
            http.shutdown()
            worker.join()


def measure(line):
    match = re.fullmatch(
        r"Frames: ([0-9, ]+) ms · Reply: (\d+) ms · Review: (\d+) ms · Target: (\d+) ms",
        line,
    )
    assert match, line
    return dict(
        frames=list(map(int, match[1].split(","))),
        reply=int(match[2]),
        review_ms=int(match[3]),
        target_ms=int(match[4]),
    )


def handset(link, out):
    assert (
        android("getprop ro.hardware") == "android_x86_64"
        and android("getprop ro.build.version.release") == "9"
    )
    pictures = {}

    def shot(name, *labels):
        tree = page(*labels)
        pictures[name] = capture(out, name)
        return tree

    def keyboard():
        tap("#text", "Ready for one note")
        page("0 / 160")
        assert "mInputShown=true" in android("dumpsys input_method")
        android("input tap 576 1180; input tap 72 1068; input tap 684 958")
        page("Map", "3 / 160")
        android("input keyevent BACK")

    def review():
        tap("Review note", "Map")
        page("Send note")

    def settings():
        android("am start -W -a android.settings.SETTINGS")
        assert "com.android.settings" in android(
            "dumpsys window windows | grep mCurrentFocus"
        )

    android(
        f"am force-stop {APP}; pm clear {APP}; wm size 720x1440; wm density 300; settings put secure show_ime_with_hard_keyboard 1; settings put system screen_off_timeout 1800000"
    )
    link.offer()
    pid = launch()
    keyboard()
    review()
    shot("ready", "Send note", "Map")
    settings()
    android("input keyevent BACK")
    hidden = shot("private", "Draft hidden", "Show draft")
    assert "Map" not in hidden and "Send note" not in hidden and not link.saved()
    tap("Show draft")
    page("Map")
    android("input keyevent BACK")
    # Real Android display sleep, not a simulated DOM visibility event. No secure lock configured.
    android("input keyevent KEYCODE_SLEEP")
    power = android("dumpsys power | grep mWakefulness=")
    assert "Asleep" in power or "Dozing" in power, power
    for _ in range(25):
        state = android("dumpsys power | grep 'Display Power:'")
        if "state=OFF" in state:
            break
    assert "state=OFF" in state, state
    android("input keyevent KEYCODE_WAKEUP; input swipe 350 1240 350 230 240")
    # Measure rather than presume that the browser received a lifecycle event.
    wake = shot("wake", "Paused")
    covered = "Draft hidden" in wake
    assert "Send note" not in wake and ("Map" not in wake) == covered
    if covered:
        tap("Show draft")
        page("Map")
        if "mInputShown=true" in android("dumpsys input_method"):
            android("input keyevent BACK")
    back = shot("paused", "Refresh", "Paused", "Map")
    assert back["Review note"].get("enabled") == "false"
    assert not link.saved() and [e["op"] for e in link.server.events] == ["status"]
    tap("Refresh")
    review()
    link.delay = 320
    tap("Send note")
    saved = shot("saved", "Saved on Home", "0 / 160")
    reading = measure(next(k for k in saved if k.startswith("Frames:")))
    assert reading["reply"] >= link.delay and link.saved() == ["Map"]
    # Hold the next successful response after commit; background the app before releasing it.
    link.offer()
    tap("Refresh")
    keyboard()
    tap("#text", "Map")
    android(
        "input keyevent KEYCODE_MOVE_END; input keyevent KEYCODE_S; input keyevent BACK"
    )
    tap("Review note", "Maps")
    link.delay = 0
    link.written.clear()
    link.release.clear()
    tap("Send note")
    assert link.written.wait(4)
    settings()
    link.up = False
    link.release.set()
    assert link.saved() == ["Map", "Maps"]
    android("input keyevent BACK")
    pending = shot("pending", "Check receipt", "Check your last note")
    ref = next(k for k in pending if k.startswith("REFERENCE"))
    assert "Maps" not in pending and "Show draft" not in pending
    tap("Check receipt")
    shot("gap", "Delivery uncertain", ref)
    android(f"am force-stop {APP}")
    assert not android(f"pidof {APP} || true")
    link.up = True
    assert launch() != pid
    tap("Check receipt", ref)
    shot("back", "Saved on Home", "Confirmed as note 2. No need to send it again.")
    assert link.saved() == ["Map", "Maps"]
    assert [e["op"] for e in link.server.events].count("send") == 2
    return dict(
        android=android("getprop ro.build.version.release"),
        webview=android(
            "dumpsys webviewupdate | grep 'Current WebView package'"
        ).strip(),
        ime=android("settings get secure default_input_method"),
        display=power,
        display_state=state,
        covered_on_wake=covered,
        added_ms=320,
        sample=reading,
        pictures=pictures,
        notes=2,
    )


def browser_options(launcher):
    if launcher.name == "chromium":
        return dict(chromium_sandbox=True)
    if launcher.name != "webkit" or not os.getenv("WK_DEPS"):
        return {}
    # The Ubuntu WPE build can use libraries staged privately on non-Ubuntu hosts.
    root = Path(launcher.executable_path).parent / "minibrowser-wpe"
    return dict(
        executable_path=root / "bin/MiniBrowser",
        env=dict(
            os.environ,
            WEBKIT_EXEC_PATH=str(root / "bin"),
            WEBKIT_INJECTED_BUNDLE_PATH=str(root / "lib"),
            WEBKIT_INSPECTOR_RESOURCES_PATH=str(root / "share"),
            WEBKIT_FORCE_COMPLEX_TEXT="1",
            LD_LIBRARY_PATH=f"{root}/lib:{root}/sys/lib:{os.environ['WK_DEPS']}",
        ),
    )


def desktop(link):
    from playwright.sync_api import sync_playwright, expect

    results = {}
    notes = []
    with sync_playwright() as pw:
        for launcher in (pw.chromium, pw.webkit, pw.firefox):
            with launcher.launch(**browser_options(launcher)) as browser:
                print(launcher.name, browser.version, flush=True)
                ctx = browser.new_context(
                    has_touch=True,
                    viewport={"width": 360, "height": 740},
                    reduced_motion="reduce",
                )
                window = ctx.new_page()
                window.set_default_timeout(4800)
                head = window.locator("#headline")
                box = window.get_by_label("Field note")

                def press(label):
                    window.get_by_role("button", name=label, exact=True).tap()

                trials = []
                for index, delay in enumerate((0, 220, 600, 600, 220, 0)):
                    link.offer()
                    link.delay = delay
                    assert window.goto("http://" + ORIGIN + "/").status == 200
                    expect(head).to_have_text("Ready for one note")
                    count = len(link.server.events)
                    word = f"{launcher.name} {index} • e\u0301 界 🏞️"
                    box.tap()
                    window.keyboard.insert_text(word)
                    expect(
                        window.get_by_text(re.compile(r"^Frames: \d+ ms$"))
                    ).to_be_visible()
                    expect(box).to_have_value(word)
                    press("Review note")
                    assert len(link.server.events) == count
                    if index == 0:
                        for w, h in ((320, 568), (740, 360), (390, 844)):
                            window.set_viewport_size(dict(width=w, height=h))
                            assert window.evaluate(
                                "document.documentElement.scrollWidth<=innerWidth"
                            )
                            expect(box).to_have_value(word)
                        window.set_viewport_size(dict(width=360, height=740))
                    press("Send note")
                    expect(head).to_have_text("Saved on Home")
                    record = measure(
                        window.get_by_text(re.compile("^Frames:")).inner_text()
                    )
                    assert record["reply"] >= delay - 1 and len(record["frames"]) == 1
                    notes.append(word)
                    assert link.saved() == notes
                    trials.append(dict(added_ms=delay, **record))
                # Withdrawing a reviewed grant cannot authorize a write or discard a draft.
                results[launcher.name] = dict(version=browser.version, trials=trials)
                link.offer()
                link.delay = 0
                window.reload()
                expect(head).to_have_text("Ready for one note")
                box.fill("review later")
                press("Review note")
                link.host.ask("withdraw", link.device)
                press("Send note")
                expect(head).to_have_text("Not sent")
                expect(box).to_have_value("review later")
                assert link.saved() == notes
                # Lose only the active page after a separate submission. Storage must outlive it.
                link.offer()
                press("Refresh")
                expect(head).to_have_text("Ready for one note")
                word = launcher.name + " after return"
                box.fill(word)
                press("Review note")
                link.written.clear()
                link.release.clear()
                press("Send note")
                assert link.written.wait(5)
                window.close()
                link.release.set()
                window = ctx.new_page()
                window.set_default_timeout(4800)
                window.goto("http://" + ORIGIN + "/")
                expect(window.locator("#headline")).to_have_text("Check your last note")
                press("Check receipt")
                expect(window.locator("#headline")).to_have_text("Saved on Home")
                notes.append(word)
                assert link.saved() == notes
                ctx.close()
    return dict(browsers=results, notes=len(notes))


if __name__ == "__main__":
    assert __debug__ and os.getuid() and socket.if_nameindex() == [(1, "lo")]
    guest = sys.argv[1] == "android"
    out = Path(sys.argv[2])
    out.mkdir()
    if guest:
        (out / "images").mkdir()
    events = []
    with (
        appliance(Path.cwd(), "defra") as owner,
        upstream(owner, events, False) as (s, ids, post),
    ):
        link = Link(owner, s, ids["phone"], post)
        with relay(link, guest):
            try:
                results = handset(link, out) if guest else desktop(link)
                results["events"] = events
                (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
            except Exception:
                if guest:
                    capture(out, "failure")
                raise
            finally:
                if guest:
                    android(f"am force-stop {APP}")
