"""One compose client on run.sh's new seat. Observe Orca, not inferred speech.

speech: Orca SPEECH OUTPUT strings (whitespace normalized); not audio or a
measure of what finishes before interruption. focus: [role, name, text] from
AT-SPI, independently sampled. edits: newly committed EDIT: lines on stdout.
KP_Enter is Where Am I, KP_Up is flat review's current line, not necessarily
the focused object. A blank list only means no output in this action window.
"""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from time import sleep

from PIL import ImageChops
from input.probe import accessibility, service_process, tree, type_keys, virtual_display
from next.qt.reader import speech_output
from run import wait_for
from trial import position_gpui


def exercise(command, screen, bus, reader, log):
    def painted():
        # A mapped GL window may still be compiling its shaders. Wait for the
        # initial mint thumb on the actual screen, not a toolkit readiness flag.
        red, green, _ = screen.grab(90, 288, 55, 50).split()
        return ImageChops.subtract(green, red).getextrema()[1] > 75

    steps = {}
    with open("stdout", "w") as output, open("stdout") as edits, subprocess.Popen(
        [command], stdout=output, start_new_session=True
    ) as app:
        def record(step, *keys, delay=0.42):
            type_keys(screen, keys)
            sleep(delay)
            if reader.poll() is not None or app.poll() is not None:
                raise RuntimeError(f"process exited during {step}")
            nodes, missing = tree(bus)
            steps[step] = {
                "speech": list(speech_output(log)),
                "focus": [[role, name, text] for role, name, active, text in nodes if active],
                "unavailable": len(missing),
                "edits": [s[5:].rstrip("\n") for s in edits if s.startswith("EDIT:")],
            }

        try:
            # No window manager: place the top-level at (0, 0) and give it
            # keyboard focus. Keep automatic focus apart from the field click.
            position_gpui(screen.conn)
            wait_for(painted, "painted compose card")
            record("open", delay=1.25)
            screen.click(420, 219)
            record("focus", delay=0.75)
            record("where", "KP_Enter")
            # Enter can also act on the editor. Refocus before editing rather
            # than taking receipt of the reader command as proof of a grab.
            screen.click(420, 219)
            record("refocus")
            record("type", "m", "a", "p")
            record("line", "KP_Up")
            record("select", "Shift_L+Left")
            record("replace", "t")
            record("edited_line", "KP_Up")
            record("all", "Control_L+a")
            record("overwrite", "s", "u", "n")
            record("final_line", "KP_Up")
            record("final_where", "KP_Enter")
        finally:
            if app.poll() is None:
                os.killpg(app.pid, signal.SIGTERM)
    return steps


def measure(command):
    root = Path.cwd()
    if (root != Path.home() or os.getenv("INPUT_SCREEN") != ":746" or "DISPLAY" in os.environ
            or os.getenv("ALSA_CONFIG_PATH") != str(root / "alsa.conf")):
        sys.exit("use run.sh's isolated session")
    with (
        virtual_display() as screen,
        service_process(
            "speech-dispatcher", "-s", "-t", "0", "-C", root / ".config/speech-dispatcher",
            "-m", root / "modules", "-L", root / "speechlog",
            "-P", root / "speech.pid", "-S", root / "speech.sock",
        ) as dispatcher,
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
    ):
        wait_for(Path("speech.sock").is_socket, "private dispatcher")
        # Orca checks for other Orca processes. Isolate its PID view just as
        # in next/inputlab; it must never replace a user's reader.
        with service_process(
            "bwrap", "--die-with-parent", "--unshare-pid", "--ro-bind", "/", "/",
            "--dev-bind", "/dev", "/dev", "--proc", "/proc", "--bind", root, root,
            "orca", "--debug", "--debug-file", root / "reader.log",
        ) as reader:
            wait_for(Path("dispatches").exists, "Orca greeting at the private log sink")
            sleep(0.6)
            with open("reader.log", encoding="utf-8") as log:
                greeting = list(speech_output(log))
                if not greeting:
                    raise RuntimeError("no Orca SPEECH OUTPUT at startup")
                steps = exercise(command, screen, bus, reader, log)
            if dispatcher.poll() is not None:
                raise RuntimeError("private dispatcher exited")
            return {"startup": greeting, "steps": steps}


if __name__ == "__main__":
    command = Path(sys.argv[1])
    encoded = json.dumps({command.name: measure(command)}, ensure_ascii=False, indent=2)
    if any(part in encoded for part in ("/tmp/", "/run/", "/home/", "://", "@")):
        sys.exit("unexpected private identifier in observations")
    Path("sample.json").write_text(encoded + "\n")
