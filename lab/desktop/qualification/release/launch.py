"""Run the installed files, not modules imported from the workspace."""

import json
import os
import queue
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

root = Path(sys.argv[1])
route = sys.argv[2]
name = route.split("-")[0]
engine = root / "engine"
os.environ.update(
    TRIAL_OWNER=str(root / "current/owner"),
    TRIAL_QT=str(root / "app/client"),
    TRIAL_RUNE=str(root / "app/client"),
    TRIAL_GPUI=str(root / "app/client"),
    TRIAL_CEF=str(engine / "cef-host"),
    TRIAL_ELECTRON=str(engine / "electron"),
    LD_LIBRARY_PATH=f"{root}/common:{engine}",
)
if name == "gpui" and os.environ.get("GPUI_DRIVER_LIB"):
    os.environ["LD_LIBRARY_PATH"] += ":" + os.environ["GPUI_DRIVER_LIB"]
if route == "qt-private":
    os.environ.update(
        QTWEBENGINEPROCESS_PATH=str(engine / "QtWebEngineProcess"),
        QTWEBENGINE_RESOURCES_PATH=str(engine / "resources"),
        QTWEBENGINE_LOCALES_PATH=str(engine / "locales"),
        QML_IMPORT_PATH=str(engine / "qml"),
    )
sys.path.insert(0, str(root / "app/lab/desktop/integrated"))
import run


def switch(rev):
    (root / "next").symlink_to(rev)
    (root / "next").replace(root / "current")


@contextmanager
def started(rev, server):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        run.setup(work)
        desk = run.Desk(work, server, subprocess.DEVNULL)
        try:
            run.wait_for(lambda: all("gentrix $" in text for text in desk.output), "prompt")
            assert all(
                (f"pane {i + 1}: gentrix $" in text) == (rev == "B") for i, text in enumerate(desk.output)
            )
            assert Path(f"/proc/{desk.session.pid}/exe").resolve() == root / rev / "owner"
            desk.start()
            desk.write(1, "compare routes")  # Never send Enter to Codex.
            run.wait_for(lambda: "compare routes" in desk.output[1], "unsent draft")
            yield desk
        finally:
            desk.close()


def launch(desk, rev):
    desk.attach(name)
    events = [desk.server.events.get(timeout=10) for _ in range(2)]
    assert sorted(page["role"] for page in events) == ["review", "work"]
    assert all(page["event"] == "ready" and page["stored"] == page["role"] for page in events)
    assert "Skyline Trail" in desk.output[0] and "compare routes" in desk.output[1]
    if name == "qt":
        maps = Path(f"/proc/{desk.process.pid}/maps").read_text()
        assert (f"{engine}/libQt6WebEngineCore.so.6" in maps) == (route == "qt-private")
    desk.detach()
    return {
        "owner": rev,
        "ready": len(events),
        "vim": True,
        "unsent_draft": True,
        "previous_matching": sum(p["previous"] == p["role"] for p in events),
        "previous_foreign": sum(p["previous"] not in (None, p["role"]) for p in events),
    }


def journey():
    switch("A")
    with run.site(record=True) as server, started("A", server) as old:
        first = launch(old, "A")
        groups = [(f["shell"], f["foreground"]) for f in old.frames]
        switch("B")
        with started("B", server) as new:
            upgrade = launch(new, "B")
        switch("A")
        # Prove new workspaces use A again in addition to resuming the still-live original A.
        with started("A", server) as restored:
            rollback = launch(restored, "A")
        old.write(0, "A rollback\x1b")
        run.wait_for(lambda: "rollback" in old.output[0], "preserved Vim")
        resume = launch(old, "A")
        assert groups == [(f["shell"], f["foreground"]) for f in old.frames]
        return {
            "initial": first,
            "upgrade": upgrade,
            "rollback": rollback,
            "resumed": resume,
            "same_foreground": True,
        }


try:
    data = journey()
except (TimeoutError, RuntimeError, queue.Empty, AssertionError) as error:
    data = {"failure": type(error).__name__, "line": error.__traceback__.tb_next.tb_lineno}
print(json.dumps(data))
