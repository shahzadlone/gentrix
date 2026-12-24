"""Use the original four-workspace flood and real PTYs, without idle-shell scaling."""

import json
import os
import sys
from pathlib import Path

from bridge import PROBE, check, early_click, sweep
from measure import Surface, accessibility, attach, idle, service_process
from qualification.load.study import stress
from run import site, workspace


def probe(screen, log, target):
    with site(True, PROBE) as server, workspace(server, log) as desk:
        opening, docs = attach(desk, screen, target)
        activity = idle(screen, desk.app.pid)
        notes = {"work": "ridge", "review": "valley"}
        for role, x in (("work", 390), ("review", 930)):
            screen.click(x, 434)
            screen.keys(notes[role])
        check(desk, screen, docs, notes, 550)
        trials = []
        for _ in range(4):
            click = early_click(desk, screen)
            check(desk, screen, docs, notes, 670)
            drag = sweep(screen, 670, [550], None)
            check(desk, screen, docs, notes, 550)
            trials.append(
                {
                    "click": click,
                    "return_ms": drag["settle_ms"],
                    "distinct": len({s[1] for s in drag["samples"] if s[1] is not None and s[1] < 670}),
                    "max_gap": max(s[4] for s in drag["samples"]),
                }
            )
        return {"opening_ms": opening, "animation": activity, "moves": trials}


def main(dest, mode, *clients):
    expected = ":201" if mode == "probe" else ":200"
    assert os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"] == expected
    stock = os.environ["TRIAL_QT"]
    seconds = 8
    results = []
    screen = Surface()
    with (
        (dest / "private.log").open("w") as log,
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility(),
    ):
        for build in clients:
            assert build in {"stock", "stock-raster", "variant", "variant-raster", "gpui"}
            target = "gpui" if build == "gpui" else "qt"
            os.environ["TRIAL_QT"] = os.environ["QT_VARIANT"] if build.startswith("variant") else stock
            if build.endswith("-raster"):
                os.environ["QT_QUICK_BACKEND"] = "software"
            else:
                os.environ.pop("QT_QUICK_BACKEND", None)
            print(mode, build, flush=True)
            try:
                row = (
                    probe(screen, log, target) if mode == "probe" else stress(screen, log, target, seconds)
                )
            except Exception:
                screen.capture(dest / "failure.webp")
                raise
            row.update(build=build)
            results.append(row)
            (dest / "results.json").write_text(
                json.dumps({"seconds": seconds, "runs": results}, indent=2) + "\n"
            )
    screen.conn.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), *sys.argv[2:])
