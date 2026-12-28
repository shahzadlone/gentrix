"""Control the operator over stdin and validate a separate authorized TLS client."""

import json
from pathlib import Path
import subprocess as sp
import sys
from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "resumption/phone"))
from windows import editor, prepare, submit


def exercise(root):
    record = root / "direct.json"
    with sp.Popen(
        [
            sys.executable,
            "-B",
            Path(__file__).with_name("handset.py"),
            root,
            root,
            record,
        ],
        text=True,
        stdin=sp.PIPE,
        stdout=sp.PIPE,
    ) as host:

        def command(op, expected):
            print(op, file=host.stdin, flush=True)
            reply = host.stdout.readline().strip()
            assert reply == expected, (op, reply)

        try:
            url = host.stdout.readline().strip().rstrip("/")
            assert (
                url.startswith("https://127.0.0.1:")
                and "grant" in host.stdout.readline()
            )
            with (
                sync_playwright() as pw,
                pw.chromium.launch(chromium_sandbox=True) as browser,
            ):
                page = editor(browser, url)
                state = page.locator("#headline")

                def refresh(status):
                    page.get_by_role("button", name="Refresh").tap()
                    expect(state).to_have_text(status)

                expect(state).to_have_text("Read only")
                command("grant", "One note")
                refresh("Ready for one note")
                prepare(page, "First")
                command("withdraw", "Read only")
                submit(page, "Not sent")
                command("count", "Notes: 0")
                expect(page.locator("#text")).to_have_value("First")
                command("grant", "One note")
                refresh("Ready for one note")
                prepare(page, "First")
                submit(page, "Saved on Home")
                command("count", "Notes: 1")
                command("cut", "Interrupt after save")
                refresh("Ready for one note")
                prepare(page, "Second")
                submit(page, "Delivery uncertain")
                command("count", "Home offline")
                page.reload()
                expect(state).to_have_text("Check your last note")
                command("boot", "Booted read-only")
                page.get_by_role("button", name="Check receipt").tap()
                expect(state).to_have_text("Saved on Home")
                expect(page.locator("#hint")).to_contain_text("note 2.")
                command("count", "Notes: 2")
                refresh("Read only")
                command("grant", "One note")
                refresh("Ready for one note")
                prepare(page, "Third")
                command("revoke", "Access ended")
                submit(page, "Access ended")
                command("count", "Notes: 2")
                command("grant", "Access ended")
                assert page.reload().status == 403
        finally:
            host.stdin.close()
        assert host.wait(timeout=8) == 0
    events = json.loads(record.read_text())
    assert all(e["tls"] == "TLSv1.3" for e in events["events"]) and events["boots"] == 2
    assert "First" not in record.read_text() and "Second" not in record.read_text()
    return events


if __name__ == "__main__":
    assert __debug__
    Path(sys.argv[1]).write_text(json.dumps(exercise(Path.cwd()), indent=2) + "\n")
