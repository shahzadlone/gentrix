"""Probe unmodified release hosts, the matrix broker, Gents guests and Vim."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import sleep

import dbus
from PIL import ImageChops

LAB = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(LAB / "matrix"), str(LAB / "integrated"), str(LAB)]
from input.probe import AT, REGISTRY, Atspi, type_keys
from next.qt.reader import speech_output
from study import (
    CLIENTS,
    Guests,
    Host,
    Surface,
    Workspace,
    accessibility,
    command,
    process,
    service_process,
    wait_for,
    workspace,
)


def review(bus, drafts):
    """Read interfaces, not just names. Publish only fixture matches and roles."""
    seen = set()
    hits = set()
    result = {
        "missing": 0,
        "focus": [],
        "editable": [],
        "selections": [],
        "text": 0,
        "errors": 0,
    }
    terms = {
        "prompt": "Compare the two routes",
        "vim": "TRAILS",
        "visual": "VISUAL",
        "edited": "fog   /   route planner",
        "park": "Workspace parked",
    }
    terms.update({k: v for k, v in zip(("left", "right"), drafts) if v})

    def walk(address):
        if address in seen:
            return
        seen.add(address)
        obj = bus.get_object(*address, introspect=False)
        node = dbus.Interface(obj, AT + "Accessible")
        flags = node.GetState(timeout=1)[0]
        role = Atspi.Role(int(node.GetRole(timeout=1))).value_nick
        interfaces = node.GetInterfaces(timeout=1)
        name = str(
            obj.Get(
                AT + "Accessible",
                "Name",
                dbus_interface=dbus.PROPERTIES_IFACE,
                timeout=1,
            )
        )
        text = ""
        focused = bool(flags & 1 << int(Atspi.StateType.FOCUSED))
        if AT + "Text" in interfaces:
            result["text"] += 1
            api = dbus.Interface(obj, AT + "Text")
            try:
                text = str(api.GetText(0, -1, timeout=1))
                count = api.GetNSelections(timeout=1)
                if count:
                    start, end = api.GetSelection(0, timeout=1)
                    result["selections"].append([role, int(start), int(end)])
            except dbus.DBusException:
                result["errors"] += 1
        local = sorted(k for k, v in terms.items() if v in name or v in text)
        hits.update(local)
        if focused:
            result["focus"].append([role, local])
        if (
            flags & 1 << int(Atspi.StateType.EDITABLE)
            or AT + "EditableText" in interfaces
        ):
            result["editable"].append(
                [role, local, focused, AT + "EditableText" in interfaces]
            )
        for child in node.GetChildren(timeout=1):
            try:
                walk(tuple(child))
            except dbus.DBusException:
                result["missing"] += 1

    walk(REGISTRY)
    return {**result, "hits": sorted(hits), "nodes": len(seen) - 1}


class Probe(Host):
    """Feed actual client replies, including lossy ones, to Workspace.press."""

    def __init__(self, screen, proc, row):
        super().__init__(screen, proc)
        self.row = row

    def press(self, key):
        if key not in (
            "Shift_L+Left",
            "Control_L+a",
            "Tab",
            "BackSpace",
            "KP_Up",
            "KP_Enter",
        ):
            return super().press(key)
        assert self.owns_focus()
        type_keys(self.screen, [key])
        reply = (
            self.proc.stdout.readline().decode().strip()
            if select([self.proc.stdout], [], [], 0.22)[0]
            else ""
        )
        self.row["keys"].append([key, reply])
        return reply


class TextFocus(Probe):
    """An editing context may not infer navigation from a bare command token."""

    command_mode = False

    def press(self, key):
        response = super().press(key)
        if self.command_mode or (len(response) == 1 and response.isalpha()):
            return response
        self.row.setdefault("withheld", []).append(response)
        return ""


def run_case(args, row, bus, speech, screen, jobs, log):
    job = jobs[0]
    with process(command(args.client, args.packages), log) as client:
        host = (TextFocus if args.journey == "guard" else Probe)(screen, client, row)
        desk = Workspace(host, jobs, None)
        desk.draw()
        sleep(0.55)
        speech.read()

        def step(name, *keys, line=False, where=False):
            row["stage"] = name
            snap = row["steps"][name] = {}
            for key in keys:
                try:
                    desk.press(key)
                except ValueError as exc:
                    # A delivered key with no matrix command is a measured gap.
                    if key not in (
                        "Shift_L+Left",
                        "Control_L+a",
                        "Tab",
                        "BackSpace",
                    ) or exc.args != (row["keys"][-1][1],):
                        raise
                    snap["unhandled"] = key
            sleep(0.13)
            snap.update(
                drafts=desk.drafts.copy(),
                active=desk.active,
                split=desk.split,
                x_focus=host.owns_focus(),
                at=review(bus, desk.drafts),
                speech=list(speech_output(speech)),
            )
            for cmd, label in [("KP_Up", "line"), ("KP_Enter", "where")]:
                if line if label == "line" else where:
                    host.press(cmd)
                    sleep(0.16)
                    snap[label] = list(speech_output(speech))
            return snap

        def capture(stage):
            if args.client == "qt":
                screen.capture(args.output / f"{stage}.webp")

        if args.journey in ("route", "guard"):
            # Compare ordinary dispatch and a separate text/command mode.
            step("open", *"map")
            row["stage"] = "review"
            try:
                desk.press("KP_Up")
            except ValueError as exc:
                if exc.args != ("",):
                    raise
            step("review")
            step("letter", "r")
            row["agent"] = desk.agent
            row["prompts"] = desk.prompts
            if desk.drafts == ["mapr", ""] and not any(desk.prompts):
                row["recipient"] = "draft"
            elif desk.drafts == ["map", ""] and desk.prompts[desk.agent] == "r":
                row["recipient"] = f"Codex {desk.agent + 1}"
            else:
                raise AssertionError("unaccounted letter")
            if args.journey == "guard":
                assert row["recipient"] == "draft" and desk.split == 560
                # The same key must not navigate in text mode, then must
                # reach the normal workspace dispatcher in command mode.
                assert host.press("4") == "" and row["withheld"][-1] == "4"
                host.command_mode = True
                step("switch", "4")
                host.command_mode = False
                step("intentional", "y")
                assert desk.active == 3 and desk.prompts == ["y", "", "", ""]
                assert desk.drafts == ["mapr", ""] and desk.split == 560
            return

        start = screen.grab(224, 425, 560, 80)
        step("structured", *"map", line=True, where=True)
        row["painted"] = bool(
            ImageChops.difference(start, screen.grab(224, 425, 560, 80)).getbbox()
        )
        step("select", "Shift_L+Left")
        step("replace", "t", line=True)
        step("all", "Control_L+a")
        step("overwrite", *"sun")
        step("delete", "BackSpace")
        step("tab", "Tab")
        step("right", "2", *"bay", line=True)
        capture("structured")
        row["stage"] = "attach"
        host.press("Return")
        with process(
            [
                os.environ["TRIAL_ELECTRON"],
                "--ozone-platform=x11",
                str(LAB / "matrix/guests.cjs"),
            ],
            log,
        ) as renderer:
            guest = desk.guests = Guests(renderer)
            guest.update([0, 1], desk.split, desk.drafts)
            desk.draw()

            def match(name):
                # Keep going on an image mismatch; the guest may still own a valid edit.
                row["rgb"][name] = guest.compare(screen, desk.split)

            step("embedded", "s", line=True, where=True)
            match("embedded")
            step("guest_select", "Shift_L+Left")
            step("guest_replace", "x", line=True)
            match("guest_replace")
            step("visual", "3", "w", "v", "e", line=True)
            row["visual"] = "VISUAL" in job.output[0]
            before = job.output.copy()
            drafts = desk.drafts.copy()
            step("resize", "Right")
            match("resize")
            capture("visual")
            step("park", "F8", "z", line=True)
            row["park_guard"] = (
                desk.parked
                and before == job.output
                and drafts == desk.drafts
                and min(guest.compare(screen, desk.split)) > 2
            )
            step("return", "F8", line=True, where=True)
            row["retained"] = (
                before == job.output and drafts == desk.drafts and desk.active == 2
            )
            match("return")
            step("change", "c", *"fog", line=True)
            row["replaced"] = (
                job.output[0].startswith("# fog   /   route planner")
                and "INSERT" in job.output[0]
                and job.output[1] == before[1]
                and drafts == desk.drafts
            )
            capture("changed")
            step("finish", "1", "y", line=True)
            row["routed"] = desk.drafts == [drafts[0] + "y", drafts[1]]
            match("finish")


@contextmanager
def reader(root):
    with (
        service_process(
            "speech-dispatcher",
            "-s",
            "-t",
            "0",
            "-C",
            root / ".config/speech-dispatcher",
            "-m",
            root / "modules",
            "-L",
            root / "speechlog",
            "-P",
            root / "speech.pid",
            "-S",
            root / "speech.sock",
        ) as dispatcher,
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
    ):
        wait_for(Path("speech.sock").is_socket, "private dispatcher")
        with service_process(
            "bwrap",
            "--die-with-parent",
            "--unshare-pid",
            "--ro-bind",
            "/",
            "/",
            "--dev-bind",
            "/dev",
            "/dev",
            "--proc",
            "/proc",
            "--bind",
            root,
            root,
            "orca",
            "--debug",
            "--debug-file",
            root / "reader.log",
        ) as orca:
            wait_for(Path("dispatches").exists, "reader startup")
            with open("reader.log", encoding="utf-8") as speech:
                yield bus, speech
            assert orca.poll() is None and dispatcher.poll() is None


def main(args):
    root = Path.cwd()
    if (
        not __debug__
        or root != Path.home()
        or os.getenv("DISPLAY") not in (":764", ":765")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        or os.getenv("ALSA_CONFIG_PATH") != str(root / "alsa.conf")
    ):
        sys.exit("use run.sh's private seat")
    row = {"client": args.client, "stage": "reader", "steps": {}, "keys": [], "rgb": {}}
    screen = Surface()
    try:
        with (
            reader(root) as (bus, speech),
            open("private.log", "w") as log,
            workspace(None, log) as job,
        ):
            row["startup"] = list(speech_output(speech))
            assert row["startup"]
            row["stage"] = "window"
            with ExitStack() as stack:
                jobs = [job] + [
                    stack.enter_context(workspace(None, log)) for _ in range(3)
                ]
                run_case(args, row, bus, speech, screen, jobs, log)
        row["stage"] = "pass"
    except (
        AssertionError,
        RuntimeError,
        OSError,
        ValueError,
        SubprocessError,
        dbus.DBusException,
    ) as exc:
        row["failure"] = type(exc).__name__
        traceback.print_exc()
    finally:
        screen.conn.close()
    encoded = json.dumps(row, ensure_ascii=False)
    if any(part in encoded for part in ("/tmp/", "/run/", "/home/", "://", "@")):
        sys.exit("unexpected private identifier in observations")
    (args.output / "records" / f"{args.client}.json").write_text(encoded + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("client", choices=CLIENTS)
    parser.add_argument("journey", choices=("editor", "route", "guard"))
    main(parser.parse_args())
