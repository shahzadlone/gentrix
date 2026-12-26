"""Independent private Orca, speech sink, accessibility bus and optional Fcitx for one launch."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from time import sleep

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [
    str(LAB / "matrix"),
    str(LAB / "integrated"),
    str(LAB),
    str(LAB / "proof/editor"),
]
from adaptation.access.observer import Signals, scan, tally
from boundaries.editing.measure_editing import reader
from effects.study import pinyin, windows
from next.qt.reader import speech_output
from study import CLIENTS, Surface


class Observation:
    def __init__(self, bus, speech, screen, row):
        self.bus = bus
        self.speech = speech
        self.screen = screen
        self.row = row
        self.listener = Signals()

    def before(self, stage):
        print(stage, flush=True)
        self.listener.drain()
        self.speech.read()

    def after(self, stage, delay=0.27):
        sleep(delay)
        events = self.listener.drain()
        words = list(speech_output(self.speech))
        print(words, flush=True)
        nodes, missing = scan(self.bus)
        # Keep raw words in the private diagnostic stream only. collect.py selects fixtures.
        sample = self.row[stage] = {
            "utterances": len(words),
            "events": tally(events),
            "roles": sorted(n.role for n in nodes.values() if n.focused),
            "missing": missing,
            "popup": [
                [g.x, g.y, g.width, g.height]
                for w, g in windows(self.screen)
                if w.get_attributes().override_redirect
                and 135 < g.width < 830
                and 12 < g.height < 340
            ],
        }
        return sample, nodes, events


def main(release, controls, out, arm, name):
    root = Path.cwd()
    if (
        not __debug__
        or root != Path.home()
        or root.name != name
        or name not in CLIENTS
        or os.getenv("DISPLAY") not in (":821", ":822", ":823", ":824")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        or os.getenv("ALSA_CONFIG_PATH") != str(root / "alsa.conf")
    ):
        sys.exit("use run.sh on a fresh private seat")
    row = {"name": name, "arm": arm}
    with ExitStack() as stack:
        log = stack.enter_context(open("client.log", "w"))
        screen = Surface()
        stack.callback(screen.conn.close)
        bus, speech = stack.enter_context(reader(root))
        if arm not in ("layout", "direct"):
            (plugin,) = Path(os.environ["ACCESS_PREFIX"]).glob(
                "lib/gtk-3.0/*/immodules/im-fcitx5.so"
            )
            with open("gtk.cache", "wb") as stream:
                subprocess.run(
                    ["gtk-query-immodules-3.0", plugin], stdout=stream, check=True
                )
            os.environ["GTK_IM_MODULE_FILE"] = str(root / "gtk.cache")
            stack.enter_context(pinyin(log))
        obs = Observation(bus, speech, screen, row)
        stack.callback(obs.listener.bus.close)
        greeting = list(speech_output(speech))
        assert "Screen reader on." in greeting, greeting
        if arm in ("desk", "gate"):
            from journey import workspace_trial

            workspace_trial(obs, Path(release), log)
        else:
            from controls import standalone

            standalone(obs, Path(controls), log)
        row["dispatches"] = Path("dispatches").stat().st_size
        assert row["dispatches"] > 0
    encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
    assert not any(t in encoded for t in ("/run/", "/home/", "/tmp/", "://", "@"))
    (Path(out) / f"{name}.json").write_text(encoded + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
