"""Validate pass coverage and publish only bounded metrics, never private logs."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "matrix"))
from package import CLIENTS


def collect(root):
    rows = []
    for client in CLIENTS:
        for repeat in (1, 2, 3, 4):
            if repeat > 2 and not (root / f"{client}-{repeat}").exists():
                continue
            row = json.loads((root / f"{client}-{repeat}/row.json").read_text())
            if (row["client"], row["repeat"]) != (client, repeat):
                raise ValueError(f"unexpected row for {client} pass {repeat}")
            if row.get("failure") == "TimeoutError":
                log = (root / f"{client}-{repeat}/private.log").read_text()
                if "TimeoutError: guest interior differs from component pixels" in log:
                    row["failure"] = "GuestPixelTimeout"
            rows.append(row)
    complete = [r for r in rows if r["stage"] == "complete"]
    summary = {
        "passes": len(rows), "complete": len(complete),
        "diagnostic_passes": sum(r["repeat"] > 2 for r in rows),
        "diagnostic_pixel_timeouts": sum(len(r.get("mismatches", [])) for r in rows),
        "active_ms": round(sum(r[p]["duration_ms"] for r in complete for p in ("structured", "embedded")), 1),
        "drained_rows": sum(sum(r["drained"]) for r in complete),
        "park_rebinds": sum(len(r["interruptions"]) for r in complete),
        **{field: sum(r[field] for r in complete) for field in ("keys", "frames", "pixel_checks")},
    }
    data = {
        "backend": "Xvfb 1344x900x24, software rendering, release clients, up to four concurrent private seats",
        "protocol": {
            "phase_seconds_min": {"structured": 7, "embedded": 23},
            "load": "4 Vim + 4 Codex (unsent drafts), 2 independent streaming PTYs per seat",
            "embedded": "Two isolated Gents renderers; one additional Pi Roam bridge fixture during mount probe only",
            "interruptions": "F8 park and recover, then SIGKILL the indicated Electron page renderer; verify replacement, surviving sibling, drafts and pixels.",
            "timings": "Nearest-rank per pass, ms. Resize: closed-loop request through X11 header pulse, not vsync. Keys include 20 ms XTEST hold. Guest text uses the matrix insertText bridge.",
            "memory": "Sampled tree MiB, host and Electron guest controller separate; RSS double counts shared pages, PSS null if incomplete. Excludes PTYs, driver and X server.",
            "pixel_checks": "Both guest interiors vs returned pixels at checkpoints, max_mean_error is worst mean absolute RGB error on 0–255 scale after settling.",
            "failure": "GuestPixelTimeout: a guest interior did not settle below mean error 2 in 5 s. Failed rows retain only completed phase and checkpoint metrics.",
            "diagnostics": "Repeats 3–4 keep going after a post-resize pixel timeout, recording the next comparison and guest alpha counts. Timeout waits excluded from active time.",
            "summary": "Totals over completed workloads including diagnostic runs (repeat >2). Check mismatches separately. Active_ms sums the two phases, not elapsed wall time across seats.",
        },
        "summary": summary, "runs": rows,
    }
    (root / "results.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(summary))
    if len(complete) != len(rows):
        raise SystemExit("Incomplete passes; see failure, stage and private logs")


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
