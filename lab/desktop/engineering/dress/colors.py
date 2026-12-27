"""Direct cell-raster control, separate from the selectable widget measurements."""

from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import subprocess as sp
import sys
from types import SimpleNamespace

from PIL import Image, ImageChops
from stage import Workspace, keeper_trial, running, require_seat, NAMES


def main(out, release, keeper, *names):
    require_seat()
    results = {}
    with (out / "private.log").open("w") as log:
        for name in names or NAMES:
            folder = out / name
            folder.mkdir()
            with (
                running(
                    folder, release.parent, keeper, name, log, client_type=Workspace
                ) as client,
                ExitStack() as stack,
            ):
                rig = SimpleNamespace(
                    stack=stack, root=client.owner.directory, epoch=client.owner.epoch
                )
                owner = keeper_trial.Stream(rig)
                client.owner.request("resize", 0, 56, 20)
                start = owner.expect(
                    "lab $", lambda s: s.cols == 56 and s.rows == 20
                ).offset
                owner.grant()
                ready = folder / "colors.sh"
                ready.write_text("""printf '\\033[2J\\033[H\\033[1;38;2;60;228;135m  RIDGELINE   /   live terminal\\033[0m\\n\\n'
printf '  feat/trail-hero    界    café    é\\n\\n'
printf '  \\033[48;2;42;24;30;38;2;246;170;166m - height: 420px;           \\033[0m\\n'
printf '  \\033[48;2;21;62;38;38;2;135;242;166m + min-height: 100svh;      \\033[0m\\n\\n'
printf '  \\033[4;38;2;60;228;135mReview changes\\033[0m\\n\\n'
printf '  \\033[48;2;60;228;135m                  \\033[0m  100%%\\n'
printf '\\033[?1049h\\033[2J\\033[H\\033[48;2;181;116;235m                    \\033[0m\\nALT-REVIEW\\n'
read -r finish
printf '\\033[?1049l\\n  Verified %s\\n' "$finish"
""")
                peer = client.transcript(1)
                owner.key("bash colors.sh\r")
                row = results[name] = {}
                for stage, key, alt, pos, rgb in [
                    ("alternate", "ALT-REVIEW", True, (35, 12), (181, 116, 235)),
                    ("restored", "Verified trail", False, (35, 211), (60, 228, 135)),
                ]:
                    if not alt:
                        owner.key("trail\r")
                    owner.expect(key, lambda s: s.alt == alt)
                    tag, offset, end, hexdata = owner.ask(f"tail {start}").split()
                    payload = bytes.fromhex(hexdata)
                    assert (
                        tag == "tail"
                        and int(offset) == start
                        and len(payload) == int(end) - start
                    )
                    assert b"\x1b[?1049h" in payload

                    def render(size):
                        png = sp.check_output(
                            [release.parent / "color", str(size)],
                            input=payload,
                            timeout=5,
                        )
                        return Image.open(BytesIO(png)).convert("RGBA")

                    ref = render(8192)
                    assert ref.tobytes() == render(1).tobytes()
                    assert ref.getpixel(pos)[:3] == rgb, (pos, ref.getpixel(pos))
                    if not alt:
                        assert ref.getpixel((25, 95))[:3] == (
                            42,
                            24,
                            30,
                        ) and ref.getpixel((25, 118))[:3] == (21, 62, 38)
                    client.picture(SimpleNamespace(pixels=[ref.tobytes()]), 0)
                    actual = client.screen.grab(212, 436, 560, 448)
                    row[stage] = dict(
                        bytes=len(payload),
                        worst=max(
                            hi
                            for _, hi in ImageChops.difference(
                                actual, ref.convert("RGB")
                            ).getextrema()
                        ),
                    )
                    actual.save(folder / (stage + ".webp"), lossless=True)
                assert client.transcript(1).tobytes() == peer.tobytes()
                print(name, "color plane matched")
    (out / "colors.json").write_text(json.dumps(results))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
