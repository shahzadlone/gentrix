"""No companion widget: inspect the candidate's actual transcript and inputs."""

from pathlib import Path
import json
import sys
from time import sleep

from client import Surface, clipboard, running

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "semantic"))
from drive import engine, pinyin, popup, private, reader, scan, speech_output


def selected(c):
    c.keys("Control_L+a", "Control_L+c")
    return clipboard()


def inspect(c, row, bus, speech, sink):
    engine(False)
    c.editor(0)
    c.keys(*"willow")
    sleep(0.42)
    nodes, missing = scan(bus)
    entries = [n for n in nodes.values() if "willow" in (n.text or "")]
    outputs = [n for n in nodes.values() if "cedar map" in (n.text or "")]
    row.update(
        input_text=bool(entries),
        output_text=bool(outputs),
        missing=missing,
        output_name=any("cedar map" in n.name for n in nodes.values()),
        editor_focused=any(n.focused for n in entries),
        editor_editable=any(n.editable for n in entries),
    )
    print(
        "AT",
        [
            (n.name, n.role, n.text, n.focused)
            for n in nodes.values()
            if n.name or n.text
        ],
        flush=True,
    )
    row["ranges"] = [n.select("cedar map", 0, 5) for n in outputs]
    sleep(0.30)
    row["transcript_range"] = any(
        n.selection() == [n.text.index("cedar map"), n.text.index("cedar map") + 5]
        for n in outputs
    )
    c.editor(0)
    c.keys("End")
    sleep(0.35)
    speech.read()
    sink.read()
    c.keys("KP_Up", "Home", "Shift_L+End")
    sleep(0.65)
    words = list(speech_output(speech))
    spoken = sink.read()
    print("speech", words, repr(spoken), flush=True)
    row.update(orca=any("willow" in w for w in words), dispatch="willow" in spoken)
    c.keys("Control_L+a", "BackSpace")
    c.keys(*"echo", "space", *"oak")
    row["engine"] = engine(True)
    c.keys("h", "a", "o")
    sleep(0.38)
    row["popup"] = bool(popup(c.screen))
    # A separate pane updates while the left input has unfinished composition.
    c.command("append 1 Compiling another surface")
    c.keys("space")
    sleep(0.4)
    engine(False)
    value = selected(c)
    print("chosen", repr(value), flush=True)
    row["commit"] = value == "echo oak好"
    c.keys("End", "Return")
    action = c.receive("send")
    row["send"] = action == "send 0 echo oak好"
    row["result"] = row["result_at"] = False
    if row["send"]:
        c.owner.request("send", 0, data="echo oak好\r".encode())
        c.owner.wait_for(0, "\noak好\nlab $")
        c.load(0)
        assert "\noak好\nlab $" in c.text[0]
        row["result"] = True
        sleep(0.35)
        nodes, _ = scan(bus)
        row["result_at"] = any("\noak好\n" in (n.text or "") for n in nodes.values())
    # Compare the same candidate choice without and with an intervening focus switch.
    for target, key in ((0, "stay"), (1, "switch"), (1, "cancel")):
        c.editor(1)
        c.keys("Control_L+a", *"peer")
        c.editor(0)
        c.keys("Control_L+a", *"oak")
        active = engine(True)
        c.keys("n", "i")
        sleep(0.34)
        before = bool(popup(c.screen))
        if key == "cancel":
            c.keys("Escape")
            sleep(0.20)
        if target:
            c.editor(1)
        c.keys("1")
        sleep(0.35)
        engine(False)
        c.keys("End", "z")
        result = []
        for side in (0, 1):
            c.editor(side)
            result.append(selected(c))
        print(key, result, flush=True)
        row[key] = dict(
            engine=active,
            popup=before,
            source=result[0],
            peer=result[1],
            routed=result[target].endswith("z")
            and not result[1 - target].endswith("z"),
        )
    c.render(Path.cwd() / "assist.webp")


def main(build, keeper, out, name):
    assert private() and Path.cwd().name == name
    row = {}
    screen = Surface()
    with (
        reader(Path.cwd()) as (bus, speech),
        pinyin(sys.stderr),
        open("dispatches") as sink,
    ):
        assert "Screen reader on." in list(speech_output(speech))
        with running(Path.cwd(), build, keeper, name, sys.stderr, screen) as c:
            inspect(c, row, bus, speech, sink)
    (out / (name + ".json")).write_text(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), sys.argv[4])
