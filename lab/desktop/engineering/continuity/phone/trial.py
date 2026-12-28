"""One real Android WebView; verify the host file independently of the UI."""

import io
import json
import os
from pathlib import Path
import re
import socket
import statistics
import subprocess as sp
import sys
from time import monotonic
from xml.etree import ElementTree
from PIL import Image

from notes import fixture, wait_for, ORIGIN

KIT = Path(os.environ["V"])
APP = "acr.browser.lightning"


def adb(*args):
    env = dict(
        os.environ,
        ADB_SERVER_SOCKET="localfilesystem:" + str(KIT / "adb.sock"),
        LD_LIBRARY_PATH=str(KIT / "usr/lib"),
    )
    return sp.check_output(
        [KIT / "usr/bin/adb", "-s", "127.0.0.1:15555", *args], env=env, timeout=16
    )


def android(cmd):
    return adb("shell", cmd).decode().strip()


def capture(out, name):
    image = Image.open(io.BytesIO(adb("exec-out", "screencap", "-p")))
    image.convert("RGB").save(out / "images" / (name + ".webp"), lossless=True)
    return list(image.size)


def timing(send, conn):
    results = []
    for rtt in (2, 90, 220, 360):
        conn.close()
        print(rtt, flush=True)
        assert input() == "applied"
        durations = []
        for _ in range(6):
            start = monotonic()
            assert json.loads(send(b'{"op":"status"}'))["result"] == "reader"
            durations.append(round(1000 * (monotonic() - start), 1))
        results.append(
            dict(
                added_ms=rtt,
                cold_ms=durations[0],
                warm_ms=durations[1:],
                median=statistics.median(durations[1:]),
            )
        )
    print(90, flush=True)
    assert input() == "applied"
    return results


def exercise(out, book, server, conn, send):
    device = android("getprop ro.build.version.release")
    assert device == "9" and android("getprop ro.hardware") == "android_x86_64"
    android(
        f"am force-stop {APP}; wm size 720x1440; wm density 300; settings put secure show_ime_with_hard_keyboard 1; settings put system screen_off_timeout 1800000"
    )
    result = dict(
        android=device,
        webview=android("dumpsys webviewupdate | grep 'Current WebView package'")
        .split(": ", 1)[1]
        .strip("()"),
        ime=android("settings get secure default_input_method"),
        timing=timing(send, conn),
    )

    def tap(x, y):
        android(f"input tap {x} {y}")

    def page(*labels):
        last = []
        for _ in range(3):
            raw = android(
                "uiautomator dump /sdcard/note.xml >/dev/null && cat /sdcard/note.xml"
            )
            nodes = {
                n.get("text"): n
                for n in ElementTree.fromstring(raw).iter()
                if n.get("text")
            }
            last = list(nodes)
            if all(name in nodes for name in labels):
                return nodes
        capture(out, "failure")
        raise AssertionError((labels, last))

    def press(name, *labels):
        node = page(name, *labels)[name]
        assert node.get("enabled") == "true"
        l, t, r, b = map(int, re.findall(r"\d+", node.get("bounds")))
        tap((l + r) // 2, (t + b) // 2)

    def record(name, *labels):
        page(*labels)
        result[name] = capture(out, name)

    def saved():
        return [
            bytes.fromhex(row.split(":")[1]).decode()
            for row in book.file.read_text().splitlines()
        ]

    def ask(op, **kwargs):
        return json.loads(send(json.dumps(dict(op=op, **kwargs)).encode()))

    # Rotate the viewport, not the physical sensor. Press individual on-screen keys.
    initial = book.inventory()
    book.approve()
    android(f"am start -W -a android.intent.action.VIEW -d http://{ORIGIN}/ -p {APP}")
    page("Home approved one note.")
    tap(172, 640)
    page("0 / 160")
    assert "mInputShown=true" in android("dumpsys input_method")
    android("input tap 576 1180; input tap 72 1068; input tap 684 958")
    record("typing", "Map", "3 / 160", "Review note")
    android("input keyevent BACK; wm size 1440x720")
    record("landscape", "Map", "3 / 160")
    assert result["landscape"] == [1440, 720]
    android("wm size 720x1440")
    press("Review note", "Map")
    record("review", "Map", "Send note")
    assert not saved()
    android("am start -W -a android.settings.SETTINGS")
    assert "com.android.settings" in android(
        "dumpsys window windows | grep mCurrentFocus"
    )
    android("input keyevent BACK")
    record("returned", "Map", "Paused. Refresh before continuing.", "Reader")
    assert page("Review note")["Review note"].get("enabled") == "false"
    assert book.inventory()[4] == "free" and not saved()
    assert book.inventory()[8:10] == initial[8:10]

    # A competing desktop wins after review. No silent takeover, no edit loss.
    book.approve()
    press("Refresh")
    press("Review note", "Home approved one note.")
    page("Send note")
    book.host.act("take")
    press("Send note")
    record("changed", "Map", "Not sent. Control changed. Draft kept.")
    assert book.host.state()["writer"] and not saved()
    book.host.act("release")
    assert book.inventory()[9] == initial[9]
    book.host.act("park")
    parked = book.inventory()
    # Explicit park revokes both roles even when unheld.
    assert int(parked[9]) == int(initial[9]) + 1
    press("Refresh")
    page("Tab parked. Recover it on Home.", "Map")
    book.host.act("recover")
    press("Refresh")
    page("Read only. Request approval on Home.", "Map")

    book.approve()
    key = book.offer[0]
    press("Refresh")
    press("Review note", "Home approved one note.")
    book.drop = True
    press("Send note")
    record("lost", "Map", "Check receipt", "Delivery unknown. Check the receipt.")
    assert saved() == ["Map"] and book.inventory()[4] == "free"
    assert book.inventory()[9] == parked[9]
    # Replace the coordinator and its local connections before checking the note.
    with server.guard:
        book.trial.disconnect(crash=True)
        book.host = book.trial.start(bare=True)
    restarted = book.inventory()
    conn.close()
    press("Check receipt")
    record("confirmed", "Saved on Home · receipt confirmed.", "0 / 160")
    assert ask("send", id=key, note="Map")["result"] == "saved" and saved() == ["Map"]
    assert ask("send", id=key, note="Different")["result"] == "denied"

    book.approve(0.15)
    stale = book.offer[0]
    wait_for(lambda: monotonic() >= book.offer[3], "approval timeout")
    assert ask("send", id=stale, note="Expired")["result"] == "denied"
    book.approve()
    interrupted = book.offer[0]
    book.host.act("take")
    book.host.act("release")
    assert ask("send", id=interrupted, note="Lost race")["result"] == "denied"
    book.approve()
    fresh = book.offer[0]
    assert ask("send", id=stale, note="Old")["result"] == "denied"
    text = 'Cascades\n中文 · é · "not a command"'
    assert ask("send", id=fresh, note=text)["result"] == "saved"
    assert saved() == ["Map", text]
    book.approve()
    press("Refresh")
    page("Home approved one note.")
    tap(172, 640)
    page("0 / 160")
    android("input tap 576 1180; input keyevent BACK")
    press("Review note", "1 / 160")
    with server.guard:
        book.removed = True
        book.release()
    press("Send note")
    record("revoked", "Access revoked. Local note cleared.", "0 / 160")
    assert saved() == ["Map", text] and book.inventory()[4] == "free"
    assert book.inventory()[9] == restarted[9]
    assert all(
        row[5] == "free" and row[3] == initial[3]
        for row in (initial, parked, restarted, book.inventory())
    )
    assert (
        book.trial.inventory()[0].split()[10] == book.pid
        and len(book.trial.inventory()) == 1
    )
    assert all(e["tls"] == "TLSv1.3" for e in book.events)
    assert [e["result"] for e in book.events if e["op"] == "send"] == [
        "denied",
        "saved",
        "saved",
        "denied",
        "denied",
        "denied",
        "denied",
        "saved",
        "removed",
    ]
    result.update(
        events=book.events,
        rows=len(saved()),
        same_bash=True,
        grid=initial[3],
        size_generations=[
            int(row[9]) for row in (initial, parked, restarted, book.inventory())
        ],
    )
    return result


def main():
    assert __debug__ and os.getuid() and socket.if_nameindex() == [(1, "lo")]
    assert not int(
        Path("/proc/self/status").read_text().split("CapEff:")[1].split()[0], 16
    )
    out = Path(sys.argv[2])
    (out / "images").mkdir(parents=True)
    with fixture(Path(sys.argv[1])) as study:
        adb("reverse", "tcp:18282", "localfilesystem:" + str(Path.cwd() / "relay"))
        try:
            data = exercise(out, *study)
            (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")
        finally:
            adb("reverse", "--remove", "tcp:18282")
            android(f"am force-stop {APP}")


if __name__ == "__main__":
    main()
