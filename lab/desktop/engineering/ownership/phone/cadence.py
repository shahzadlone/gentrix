"""Isolate the long Android click by timing both ends of four real sends."""

import json, os, socket, sys, time
from pathlib import Path
from measure import (
    APP,
    Link,
    android,
    appliance,
    capture,
    launch,
    measure,
    page,
    relay,
    tap,
    upstream,
)


def series(link):
    assert android("getprop ro.hardware") == "android_x86_64"
    android(
        f"am force-stop {APP}; pm clear {APP}; wm size 720x1440; wm density 300; settings put secure show_ime_with_hard_keyboard 1; settings put system screen_off_timeout 1800000"
    )
    values = []
    expected = []
    launch()
    page("Read only")
    for i, delay in enumerate((0, 320, 320, 0)):
        if i == 2:
            android("input keyevent KEYCODE_SLEEP")
            for _ in range(25):
                if "state=OFF" in android("dumpsys power | grep 'Display Power:'"):
                    break
            else:
                raise AssertionError("display stayed on")
            android("input keyevent KEYCODE_WAKEUP; input swipe 350 1240 350 230 240")
        link.offer()
        link.delay = delay
        tap("Refresh")
        tap("#text", "Ready for one note")
        page("0 / 160")
        assert "mInputShown=true" in android("dumpsys input_method")
        android("input tap 576 1180; input tap 72 1068; input tap 684 958")
        page("Map", "3 / 160")
        android("input keyevent BACK")
        page("Review note", "Map")
        assert "mInputShown=false" in android("dumpsys input_method")
        tap("Review note", "Map")
        tap("Send note")
        saved = page("Saved on Home")
        stats = measure(next(k for k in saved if k.startswith("Frames:")))
        expected.append("Map")
        assert link.saved() == expected
        values.append(
            dict(
                condition=("before", "before", "wake", "after")[i],
                added_ms=delay,
                reply=stats["reply"],
                review_ms=stats["review_ms"],
                target_ms=stats["target_ms"],
                frames=stats["frames"][-3:],
            )
        )
    return values


if __name__ == "__main__":
    assert __debug__ and os.getuid() and socket.if_nameindex() == [(1, "lo")]
    out = Path(sys.argv[1])
    (out / "images").mkdir(parents=True)
    events = []
    service = []
    with (
        appliance(Path.cwd(), "defra") as owner,
        upstream(owner, events, False) as (s, ids, post),
    ):

        def timed(device, packet):
            start = time.monotonic_ns()
            answer = post(device, packet)
            duration = (time.monotonic_ns() - start) / 1e6
            if json.loads(packet)["op"] == "send":
                service.append(round(duration, 1))
            return answer

        link = Link(owner, s, ids["phone"], timed)
        with relay(link, True):
            try:
                runs = series(link)
                for row, duration in zip(runs, service, strict=True):
                    row["service_ms"] = duration
                    assert row["reply"] + 3 >= row["added_ms"] + duration
                (out / "results.json").write_text(
                    json.dumps(dict(runs=runs, events=events), indent=2) + "\n"
                )
            except Exception:
                capture(out, "failure")
                raise
            finally:
                android(f"am force-stop {APP}")
