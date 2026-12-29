"""Only the private, uninstalled Android-x86 seat from continuity/phone/android.sh."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess as sp
import sys

from exercise import arrivals, event, permit, rows

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "resumption/phone"))
from return_test import APP, adb, android, capture, launch, page, tap


@contextmanager
def desk(phase="none"):
    with sp.Popen(
        [sys.executable, "-B", HERE / "desk.py", "android", phase],
        stdout=sp.PIPE,
        text=True,
    ) as proc:
        try:
            assert event(proc) == "android"
            yield proc
        finally:
            proc.kill()
            assert proc.wait(5) == -9
            Path("desk.sock").unlink(missing_ok=True)


def exercise(out):
    shots = []

    def shot(name, caption):
        key = "android-" + name
        assert capture(out, key) == [720, 1440]
        shots.append([key, caption])

    android(
        f"am force-stop {APP}; pm clear {APP}; wm size 720x1440; wm density 300; settings put secure show_ime_with_hard_keyboard 1; settings put system screen_off_timeout 1800000"
    )
    with desk("after-commit") as server:
        pid = launch()
        assert pid
        tap("Field note", "Ready to send")
        page("0 / 240")
        assert "mInputShown=true" in android("dumpsys input_method")
        for i, (x, y) in enumerate(((576, 1180), (72, 1068), (684, 958)), 1):
            android(f"input tap {x} {y}")
            page("Map"[:i], f"{i} / 240")
        shot(
            "type", "Three Android LatinIME taps entered Map. The note is still local."
        )
        android("input keyevent BACK; am start -W -a android.settings.SETTINGS")
        assert "com.android.settings" in android(
            "dumpsys window windows | grep mCurrentFocus"
        )
        android("input keyevent BACK")
        assert "Map" not in page("Show note", "Note covered")
        assert not arrivals()
        shot(
            "return",
            "Returning from Android Settings. The field is covered until explicitly revealed.",
        )
        tap("Show note")
        tap("Send note", "Map")
        assert event(server) == "after-commit"
    (key,) = arrivals()
    assert rows() == [(key, "Map", 1)]
    reference = "REQUEST / " + key[:8].upper()
    page("Delivery unknown", reference, "Check receipt")
    shot(
        "lost",
        "The desk committed, then died before it could reply. No new Send button.",
    )
    android(f"am force-stop {APP}")
    assert not android(f"pidof {APP} || true")
    with desk():
        permit(False)
        replacement = launch()
        assert replacement and replacement != pid
        nodes = page("Check before sending", reference, "Show note", "Check receipt")
        assert "Map" not in nodes and "Send note" not in nodes
        tap("Check receipt")
        page("Access removed", reference)
        shot(
            "revoked",
            "New browser process, same reference. The first live lookup is refused.",
        )
        permit(True)
        tap("Check receipt")
        page("Entry recorded", "RECEIPT / 0001")
        tap("Show note")
        page("Entry recorded", "Map", "New note")
        assert arrivals() == [key] and rows() == [(key, "Map", 1)]
        shot(
            "saved",
            "Permission restored. Checking the original receipt finds one row, not another send.",
        )
    return dict(
        android=android("getprop ro.build.version.release"),
        hardware=android("getprop ro.hardware"),
        webview=android("dumpsys webviewupdate | grep 'Current WebView package'").split(
            ": ", 1
        )[1],
        ime=android("settings get secure default_input_method"),
        browser_pids=[int(pid), int(replacement)],
        arrivals=len(arrivals()),
        saved_rows=len(rows()),
        reference=reference,
        shots=shots,
    )


def main(out):
    kit = Path(os.environ["V"])
    if (
        not __debug__
        or not (kit / "monitor").is_socket()
        or not (kit / "adb.sock").is_socket()
        or not (kit / "android.iso").is_file()
    ):
        raise RuntimeError("Use the isolated Android kit only")
    if (
        android("getprop ro.hardware") != "android_x86_64"
        or android("getprop ro.build.version.release") != "9"
    ):
        raise RuntimeError("Unexpected device")
    os.umask(0o077)
    (out / "images").mkdir(parents=True)
    os.chdir(out)
    adb("reverse", "tcp:18282", "localfilesystem:" + str(out / "desk.sock"))
    try:
        data = exercise(out)
        (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")
    except Exception:
        capture(out, "failure")
        raise
    finally:
        adb("reverse", "--remove", "tcp:18282")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
