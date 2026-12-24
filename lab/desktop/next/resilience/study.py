"""Crash disposable integrated desks. Use only through integrated/measure.sh."""

import argparse
import json
import os
import selectors
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from queue import Empty
from time import monotonic, sleep

from journal import Journal, install
from processes import crash, drain, identify, renderers, subreaper

HERE = Path(__file__).resolve().parent
D = HERE.parents[1]
sys.path[:0] = [str(D / "next"), str(D / "integrated")]
from mixed.study import (
    CLIENTS,
    MixedDesk,
    Surface,
    attach,
    check,
    elapsed,
    page,
    select,
    top,
    type_keys,
    wait_for,
)
from presenter import Viewer, command, presenter
from run import PAGE, setup, site

GUEST = PAGE.replace(
    b"size();report('ready');",
    (HERE / "guest.js").read_bytes() + b"\nsize();report('ready');",
).replace(b"event,role,id,previous", b"event,role,id,token,previous")
NOTE = "north ridge"
LATER = NOTE + " at dusk"
OTHER = "west wind"
PROMPT = "compare ridge"


def put(screen, desk, text, suffix):
    screen.click(410, 700)
    screen.keys(text)
    wait_for(
        lambda: desk.output[0].splitlines()[0].endswith(suffix), "unsaved Vim edit"
    )


def edit(screen, desk, text):
    screen.click(410, 700)
    type_keys(screen, ["Shift_L+a"])
    wait_for(lambda: "INSERT" in desk.output[0], "Vim insert mode")
    put(screen, desk, text, text)


def note_action(screen, desk, x, event, value, role="work"):
    screen.click(x, 97)
    observed = page(desk.server, event, role)
    assert observed["draft"] == value, event


def consent(screen, desk, docs):
    journal = desk.server.journal
    journal.targets = {v["id"] for v in docs.values()}
    screen.click(390, 434)
    screen.keys(NOTE)
    screen.click(930, 434)
    screen.keys(OTHER)
    check(desk, screen, docs, {"work": NOTE, "review": OTHER}, 550)
    assert not journal.path.exists()
    note_action(screen, desk, 465, "kept", NOTE)
    assert json.loads(journal.path.read_bytes())["draft"] == NOTE
    assert journal.path.stat().st_mode & 0o777 == 0o600
    screen.click(390, 434)
    type_keys(screen, ["End"])
    screen.keys(" at dusk")
    journal.interrupt = True
    note_action(screen, desk, 465, "interrupted", LATER)
    check(desk, screen, docs, {"work": LATER, "review": OTHER}, 550)
    assert (
        json.loads(journal.path.with_suffix(".pending").read_bytes())["draft"] == LATER
    )
    assert json.loads(journal.path.read_bytes())["draft"] == NOTE


def restore(screen, desk, old, fresh, path):
    server = desk.server
    server.journal = Journal(server.journal.path, server.origin)
    journal = server.journal
    saved = journal.path.read_text()
    assert json.loads(saved)["source"] == old["work"]["id"]
    assert OTHER not in saved and LATER not in saved and PROMPT not in saved
    assert not journal.path.with_suffix(".pending").exists()
    # An old document's approval cannot authorize the replacement page.
    journal.targets = {old["work"]["id"]}
    note_action(screen, desk, 585, "target", "")
    journal.targets = {v["id"] for v in fresh.values()}
    note_action(screen, desk, 1135, "identity", "", "review")
    same_profile = fresh["work"]["token"] == old["work"]["token"]
    if not same_profile:
        note_action(screen, desk, 585, "identity", "")
        sleep(0.12)
        screen.capture(path / "identity.webp")
        return "profile changed"
    note_action(screen, desk, 700, "revision-9", "")
    note_action(screen, desk, 585, "stale", "")
    note_action(screen, desk, 700, "revision-8", "")
    screen.click(390, 434)
    screen.keys("x")
    note_action(screen, desk, 585, "busy", "x")
    screen.click(390, 434)
    type_keys(screen, ["End", "BackSpace"])
    note_action(screen, desk, 585, "restored", NOTE)
    sleep(0.15)
    screen.capture(path / "restored.webp")
    check(desk, screen, fresh, {"work": NOTE, "review": ""}, 550)
    return "committed only"


@contextmanager
def focus(screen, desk, client):
    with (
        subprocess.Popen(
            command(client),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=desk.log,
            text=True,
            start_new_session=True,
        ) as proc,
        selectors.DefaultSelector() as poll,
    ):
        view = Viewer(screen, proc, poll, 0)
        try:
            fields = [
                "0",
                "Gentrix   /   Focus",
                "Linked sessions   /   Request input in Vim",
                "Read only",
                "Vim    /    trails.py    " + desk.output[0].splitlines()[0],
                "Codex  /    unsent draft",
                *([""] * 10),
                "Enter  Request input       V  Type into Vim",
            ]
            view.send("\t".join(fields) + "\n")
            wait_for(view.setup, "Focus visible")
            view.wait(0)
            assert view.key("Return") == "enter"
            grant = desk.claim(0, proc, dirty=False)
            assert grant
            fields[3] = "Vim   /   Input here · source locked"
            view.send("\t".join(fields) + "\n")
            yield view, grant
        finally:
            crash(proc)


def crash_desktop(desk, *live):
    proc = desk.app
    crash(proc)
    with desk.lock:
        desk.app = None
    stats = drain(desk.session, *live)
    desk.relay.join(timeout=2)
    assert not desk.relay.is_alive()
    proc.stdin.close()
    return stats


def interrupt(screen, desk, client, result):
    main = top(screen)
    original = desk.output.copy()
    with focus(screen, desk, client) as (side, grant):
        select(screen, main)
        screen.click(410, 700)
        screen.keys("x")
        assert desk.rejected.wait(2) and desk.output == original
        side.focus()
        assert desk.mirror_key(grant, side.key("v"))
        wait_for(lambda: "ridgev" in desk.output[0], "Focus typed")
        delayed = side.key("v")
    # Neither an explicit release nor delivery of the queued command occurred.
    select(screen, main)
    put(screen, desk, "a", "ridgeva")
    result["cleanup"]["focus"] = drain(desk.session, desk.app)
    with focus(screen, desk, client) as (side, replacement):
        assert not desk.mirror_key(grant, delayed)
        assert desk.mirror_key(replacement, side.key("v"))
        wait_for(lambda: "ridgevav" in desk.output[0], "replacement Focus wrote")
        result["cleanup"]["desktop"] = crash_desktop(desk, side.proc)
        side.focus()
        # In MixedDesk the grant follows the view, not the originating desktop.
        result["surviving_writer"] = desk.mirror_key(replacement, side.key("v"))
        if result["surviving_writer"]:
            wait_for(lambda: "ridgevavv" in desk.output[0], "surviving writer")
        pending = side.key("v")
    assert not desk.mirror_key(replacement, pending)
    result["cleanup"]["second_focus"] = drain(desk.session)
    wait_for(lambda: screen.seam() is None, "desktop remained visible")
    suffix = "ridgevavv" if result["surviving_writer"] else "ridgevav"
    desk.write(0, " away")
    wait_for(lambda: (suffix + " away") in desk.output[0], "owner still editing")
    assert desk.output[1] == original[1]
    result["focus"] = [
        "source fenced",
        "typed",
        "killed with command pending",
        "source resumed",
        "late key refused under new grant",
        "desktop killed",
        "late key refused after holder death",
    ]
    return suffix + " away"


def profiles(old, fresh):
    assert all(fresh[k]["id"] != old[k]["id"] for k in old)
    return [
        k
        for k in old
        if fresh[k]["previous"] == k and fresh[k]["token"] == old[k]["token"]
    ]


def established(screen, desk, client, initial, path, result):
    # A clean prior shutdown is a control for deferred profile writes, not a
    # recovery plan. Kill this new instance too, with both notes still dirty.
    desk.detach()
    wait_for(lambda: screen.seam() is None, "warmup desktop remained visible")
    _, docs = attach(desk, screen, client)
    result["clean_profiles"] = profiles(initial, docs)
    check(desk, screen, docs, {"work": "", "review": ""}, 550)
    desk.server.journal.path.unlink()
    consent(screen, desk, docs)
    original = desk.output.copy()
    with focus(screen, desk, client) as (side, grant):
        pending = side.key("v")
        result["cleanup"]["established"] = crash_desktop(desk, side.proc)
        # Paired control: on observing desktop loss the supervisor explicitly
        # withdraws the grant before dispatching any queued view commands.
        desk.release(grant)
        assert not desk.mirror_key(grant, pending)
        side.focus()
        assert not desk.mirror_key(grant, side.key("v"))
        assert desk.output == original
        result["revoked_after_loss"] = True
    result["cleanup"]["revoked_focus"] = drain(desk.session)
    wait_for(lambda: screen.seam() is None, "established desktop remained visible")
    _, fresh = attach(desk, screen, client)
    result["established_profiles"] = profiles(docs, fresh)
    check(desk, screen, fresh, {"work": "", "review": ""}, 550)
    result["established_forms"] = sum(bool(v["draft"]) for v in fresh.values())
    result["established_journal"] = restore(screen, desk, docs, fresh, path)
    return fresh


def renderer_loss(screen, desk, fresh, path):
    screen.click(930, 434)
    screen.keys(OTHER)
    screen.click(1250, 497)
    assert page(desk.server, "check", "review")["draft"] == OTHER
    with renderers(desk.app) as candidates:
        review, r = identify(desk.app, candidates, screen, desk.server, "review")
        work, w = identify(desk.app, candidates, screen, desk.server, "work")
        assert review != work
        field = screen.grab(265, 419, 500, 45)
        with selectors.DefaultSelector() as poll:
            poll.register(candidates[work], selectors.EVENT_READ)
            signal.pidfd_send_signal(candidates[work], signal.SIGKILL)
            assert poll.select(2)
    sleep(0.65)
    header = screen.seam() is not None
    field_unchanged = screen.grab(265, 419, 500, 45) == field
    screen.capture(path / "renderer.webp")
    ready, reply = probe_work(screen, desk, fresh)
    screen.click(930, 434)
    type_keys(screen, ["End"])
    screen.keys("s")
    screen.click(1250, 497)
    survivor = page(desk.server, "check", "review")
    assert survivor["draft"] == OTHER + "s" and survivor["id"] == fresh["review"]["id"]
    put(screen, desk, " wind", "live wind")
    return {
        "work_cpu_ms": w,
        "review_cpu_ms": r,
        "work_header": header,
        "same_field_pixels": field_unchanged,
        "replacement_ready": ready,
        "work_reply": reply,
        "review_edited": True,
        "vim_edited": True,
    }


def probe_work(screen, desk, docs):
    screen.click(700, 497)
    ready = reply = False
    end = monotonic() + 0.65
    while monotonic() < end:
        try:
            event = desk.server.events.get(timeout=max(0, end - monotonic()))
        except Empty:
            break
        if event["role"] == "work":
            ready |= event["event"] == "ready" and event["id"] != docs["work"]["id"]
            reply |= event["event"] == "check"
    return ready, reply


def owner_ids(desk):
    return [(f["shell"], f["foreground"]) for f in desk.frames]


def desk_crashes(screen, desk, client, path, result):
    original = owner_ids(desk)
    assert all(a != b and b > 0 for a, b in original)
    result["first_ms"], docs = attach(desk, screen, client)
    assert all(not v["previous"] for v in docs.values())
    screen.click(445, 578)
    desk.expect("event terminal 1")
    screen.click(410, 700)
    screen.keys(PROMPT)
    wait_for(lambda: PROMPT in desk.output[1], "unsent prompt")
    screen.click(320, 578)
    desk.expect("event terminal 0")
    edit(screen, desk, " ridge")
    consent(screen, desk, docs)
    screen.capture(path / "interrupted.webp")
    suffix = interrupt(screen, desk, client, result)
    start = monotonic()
    result["reopen_ms"], fresh = attach(desk, screen, client)
    result["profiles"] = profiles(docs, fresh)
    result["forms"] = [
        k for k in docs if fresh[k]["draft"] == {"work": LATER, "review": OTHER}[k]
    ]
    check(desk, screen, fresh, {"work": "", "review": ""}, 550)
    assert original == owner_ids(desk) and PROMPT in desk.output[1]
    put(screen, desk, " live", suffix + " live")
    result["verified_ms"] = elapsed(start)
    result["pty_drafts"] = 2
    result["journal"] = restore(screen, desk, docs, fresh, path)
    fresh = established(screen, desk, client, fresh, path, result)
    result["renderer"] = renderer_loss(screen, desk, fresh, path)
    assert original == owner_ids(desk) and PROMPT in desk.output[1]
    assert "ridgev" not in (desk.work / "trails.py").read_text()


def kill_owner(desk):
    desk.detach()
    assert not desk.relay.is_alive()
    # Preserve the old identifiers only in memory; never signal a PID from a grid.
    original = owner_ids(desk)
    crash(desk.session)
    desk.reader.join(timeout=2)
    assert not desk.reader.is_alive()
    stats = drain()
    assert all(not Path(f"/proc/{pid}").exists() for pair in original for pid in pair)
    return stats


@contextmanager
def owner(work, server, log):
    desk = MixedDesk(work, server, log)
    try:
        desk.start()
        yield desk
    finally:
        desk.close()


def approve_recovery(screen, desk, client, path, result):
    window = top(screen)
    swap = (desk.work / ".trails.py.swp").stat()
    assert swap.st_size > 0
    field = result["renderer"]
    copy = result["established_journal"] == "committed only"
    fields = [
        "0",
        "Gentrix   /   Recovery                                      Local rehearsal",
        "The previous terminal owner stopped. New sessions are open; no keystrokes replayed.",
        "Recovery opens the Vim buffer for review. It will not overwrite trails.py.",
        "Vim      /   Recover trails.py from its swap file",
        f"             {swap.st_size:,} bytes · saved by Vim before the interruption",
        "",
        "Earlier session",
        "Vim      /   No swap file · the unsaved edit did not return",
        "Codex    /   Unsent prompt absent · nothing submitted",
        "",
        "Browser restart",
        "Work     /   "
        + (
            "Last approved copy recovered"
            if copy
            else "Profile changed · restore blocked"
        ),
        "Review   /   No copy requested",
        "Renderer /   "
        + ("Work responded" if field["work_reply"] else "Work stopped responding"),
        "",
        "Enter   Recover in Vim",
    ]
    with presenter(screen, client, "\t".join(fields) + "\n", x=192) as view:
        sleep(0.12)
        screen.grab(192, 0, 960, 644).save(
            path / "approval.webp", lossless=True, method=3
        )
        assert view.key("Return") == "enter"
    select(screen, window)


def owner_crashes(screen, work, server, log, client, path, result):
    disk = (work / "trails.py").read_bytes()
    with owner(work, server, log) as first:
        desk_crashes(screen, first, client, path, result)
        before = owner_ids(first)
        result["cleanup"]["owner"] = kill_owner(first)
    assert not (work / ".trails.py.swp").exists()
    with owner(work, server, log) as second:
        assert owner_ids(second) != before
        assert "ridgev" not in second.output[0] and PROMPT not in second.output[1]
        _, docs = attach(second, screen, client)
        check(second, screen, docs, {"work": "", "review": ""}, 550)
        result["cold_pty_drafts"] = 0
        # Even a renderer that kept its last pixels must open a new document.
        server.journal = Journal(server.journal.path, server.origin)
        server.journal.targets = {v["id"] for v in docs.values()}
        identity = json.loads(server.journal.path.read_bytes())["identity"]
        result["owner_journal"] = docs["work"]["token"] == identity[1]
        if result["owner_journal"]:
            note_action(screen, second, 585, "restored", NOTE)
            check(second, screen, docs, {"work": NOTE, "review": ""}, 550)
        else:
            note_action(screen, second, 585, "identity", "")
        # Enable Vim's own recovery, without recording arbitrary terminal input.
        second.write(0, ":set directory=. updatecount=1 swapfile\r")
        edit(screen, second, " high pass")
        second.write(0, "\x1b:preserve\r")
        wait_for(lambda: "preserved" in second.output[0], "Vim preserve")
        assert (work / ".trails.py.swp").is_file()
        result["cleanup"]["protected_owner"] = kill_owner(second)
    assert (work / "trails.py").read_bytes() == disk
    with owner(work, server, log) as third:
        assert "high pass" not in third.output[0] and PROMPT not in third.output[1]
        attach(third, screen, client)
        approve_recovery(screen, third, client, path, result)
        third.write(0, ":recover! trails.py\r")
        wait_for(
            lambda: "Press ENTER" in third.output[0] or "high pass" in third.output[0],
            "Vim recovery",
        )
        if "Press ENTER" in third.output[0]:
            third.write(0, "\r")
        wait_for(
            lambda: third.output[0].splitlines()[0].endswith(" high pass"),
            "restored line",
        )
        edit(screen, third, " open")
        assert third.output[0].splitlines()[0].endswith(" high pass open")
        sleep(0.12)
        screen.capture(path / "vim.webp")
        result["swap_recovered"] = True
        third.detach()
    assert (work / "trails.py").read_bytes() == disk


def repair_renderer(screen, work, server, log, client, path, result):
    # Independently repeat the renderer fault, without losing the PTY owner.
    with owner(work, server, log) as desk:
        original = owner_ids(desk)
        _, docs = attach(desk, screen, client)
        server.journal.targets = {v["id"] for v in docs.values()}
        edit(screen, desk, " live")
        screen.click(390, 434)
        screen.keys(NOTE)
        check(desk, screen, docs, {"work": NOTE, "review": ""}, 550)
        field = screen.grab(265, 419, 500, 45)
        result["renderer"] = renderer_loss(screen, desk, docs, path)
        for hidden in (1, 0):
            screen.click(1250, 30)
            desk.expect(f"event park {hidden}")
            sleep(0.25)
        result["after_park_pixels"] = screen.grab(265, 419, 500, 45) == field
        result["after_park_ready"], result["after_park_reply"] = probe_work(
            screen, desk, docs
        )
        # Explicitly save the still-live sibling before closing the desktop.
        note_action(screen, desk, 1015, "kept", OTHER + "s", "review")
        desk.detach()
        wait_for(lambda: screen.seam() is None, "renderer host remained visible")
        _, fresh = attach(desk, screen, client)
        result["profiles"] = profiles(docs, fresh)
        check(desk, screen, fresh, {"work": "", "review": ""}, 550)
        server.journal = Journal(server.journal.path, server.origin)
        server.journal.targets = {v["id"] for v in fresh.values()}
        note_action(screen, desk, 1135, "restored", OTHER + "s", "review")
        screen.click(390, 434)
        screen.keys("restart")
        check(desk, screen, fresh, {"work": "restart", "review": OTHER + "s"}, 550)
        put(screen, desk, " safe", "live wind safe")
        assert original == owner_ids(desk)
        result["review_restored"] = True
        result["work_edited"] = True
        result["same_owner"] = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--repair", action="store_true")
    parser.add_argument("--clients", nargs="+", choices=CLIENTS, default=CLIENTS)
    args = parser.parse_args()
    backend = os.environ["GENTRIX_BACKEND"]
    private = {"gpu": ":202", "xvfb": ":201"}[backend]
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != private
        or os.environ["DISPLAY"] != private
    ):
        parser.error("use integrated/measure.sh --resilience")
    subreaper()
    screen = Surface()
    clients = args.clients if backend == "gpu" else reversed(args.clients)
    for client in clients:
        path = args.out / client
        path.mkdir()
        print("Starting", client, backend, flush=True)
        result = {"client": client, "backend": backend, "cleanup": {}}
        with (
            tempfile.TemporaryDirectory(prefix="fault-") as tmp,
            site(True, GUEST) as server,
            (path / "client.log").open("w") as log,
        ):
            root = Path(tmp)
            work = root / "workspace"
            work.mkdir()
            setup(work)
            install(server, root)
            try:
                study = repair_renderer if args.repair else owner_crashes
                study(screen, work, server, log, client, path, result)
            finally:
                result["cleanup"]["end"] = drain()
        (path / "record.json").write_text(json.dumps(result, indent=2) + "\n")
        print(client, result["renderer"], result["cleanup"], flush=True)
    screen.conn.close()


if __name__ == "__main__":
    main()
