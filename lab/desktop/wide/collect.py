"""Reduce private runs to measured values. Do not publish logs or live profiles."""

import argparse
import json
from collections import Counter
from pathlib import Path
from shutil import copyfile

HERE = Path(__file__).resolve().parent
DISPLAYS = ("gpu", "xvfb")
APPS = [x["id"] for x in json.loads((HERE / "platforms.json").read_text())][:15]


def load(path):
    return json.loads(path.read_text())


def keep(obj, names):
    return {key: obj[key] for key in names.split()}


def get(group, app, mode, path, name="results.json"):
    return load(group / mode / app / path / name)


def collect(raw, pair, control, mode, app):
    (s,) = get(raw, app, mode, "selection")
    (i,) = get(raw, app, mode, "inspect")
    remote = get(raw, app, mode, "remote")["clients"][app]
    bay = get(raw, app, mode, "relocation")["clients"][app]
    m = get(pair, app, mode, "mixed", f"1-{app}/record.json")
    assert s["client"] == i["client"] == m["client"] == app and m["host"] == "electron"
    assert (
        len(s["trace"]) == 13
        and s["replacement"] == "matched"
        and s["revoked"] == s["ungranted"] == "denied"
        and s["modified"] == "changed"
    )
    assert (
        len(i["trace"]) == 71
        and len(i["messages"]) == 7
        and len(i["photos"]) == 4
        and len(i["reader"]) == 5
    )
    assert (
        len(m["handoff"]) == 7
        and m["parked_forms"] == m["pty_drafts"] == 2
        and len(m["load"]["keys_ms"]) == 8
    )
    assert (
        remote["discarded"] == [1]
        and remote["presented"] == [3]
        and remote["reply_order"] == [3, 1]
    )
    assert (
        remote["transfer"]["status"] == "published"
        and remote["transfer"]["resume_bytes"] == 2097152
    )
    assert (
        bay["replay"]["copied_bytes"] == 0
        and bay["repair"]["phase"] == "complete"
        and bay["restart"]["phase"] == "paused"
    )
    assert bay["start_intent"] == "enter" and len(bay["events"]) == 11
    trials = []
    for variant in (0, 1):
        group = control / f"{mode}-{variant}"
        w = load(group / app / "wide/results.json")[app]
        assert w["same_jobs_and_drafts"] and w["split"]["after_reload"] == (
            [6, 10] if variant else [0, 0]
        )
        assert w["split"]["sizes"] == [[840, 504], [720, 624], [960, 384]]
        trials.append(
            keep(
                w,
                "start_ms replace_ms warm chat_tree chat_start_ms split same_jobs_and_drafts roundtrip_ms",
            )
        )
    return {
        "selection": {
            **keep(s, "ungranted revoked modified pinned current replacement"),
            "ms": [x["ms"] for x in s["trace"]],
        },
        "inspect": {
            **keep(i, "reader photos disclosed_bytes"),
            "outcomes": Counter(x["status"] for x in i["trace"]),
            "ms": [x["ms"] for x in i["trace"]],
        },
        "remote": {
            **keep(
                remote,
                "end_ms first_row_ms through_end_bytes newest_ms reply_order presented discarded controls",
            ),
            "transfer": keep(
                remote["transfer"],
                "status resume_bytes received_bytes published_bytes new_connection ms",
            ),
        },
        "relocation": keep(
            bay,
            "events restart repair replay source_checks local_binding foreign_binding start_intent",
        ),
        "mixed": {
            **keep(
                m,
                "profiles parked_forms forms pty_drafts handoff recovery_ms mirror_access reopen_ms",
            ),
            "compose": m.get("dead_key"),
            "load": keep(
                m["load"],
                "keys_ms busy_cpu view_updates view_bytes live_ms producer_history",
            ),
            "divider": keep(m["load"]["drag"], "distinct settle_ms width"),
        },
        "component": trials,
    }


def rates(paths):
    result = {app: [] for app in APPS}
    for path in paths:
        for line in (path / "rates.jsonl").read_text().splitlines():
            row = json.loads(line)
            if "missed" in row:
                assert row["missed"] in ("Up", "Down", "Home")
            elif "timeout" in row:
                assert len(row["timeout"]) < 96
            else:
                assert len(row["keys_ms"]) == 24 and row["drain_ms"] >= row["submit_ms"]
            result[row.pop("client")].append(row)
    for app, rows in result.items():
        assert [x["turn"] for x in rows] == [0, 1], app
    return result


def sustained(root, mode, host):
    run = load(root / f"{mode}-{host}" / "results.json")["clients"][host]
    loss = load(root / f"{mode}-fault-{host}" / host / "record.json")
    assert loss["backend"] == mode and loss["client"] == host
    assert all(x["remaining"] == 0 for x in loss["cleanup"].values())
    assert len(run["epochs"]) == 3
    assert all(len(x["park_recover_ms"]) == 8 for x in run["epochs"])
    return {
        "epochs": [
            {
                "visible_ms": [k["visible_ms"] for k in epoch["active"]["keys"]],
                "pss_mib": epoch["settled"]["client"]["pss"],
                "cycles_ms": epoch["park_recover_ms"],
                "both_drafts_ms": epoch["both_drafts_ms"],
            }
            for epoch in run["epochs"]
        ],
        "exit": keep(run, "live_after_stop zombies"),
        "fault": keep(
            loss,
            "surviving_writer revoked_after_loss pty_drafts cold_pty_drafts established_forms established_journal owner_journal swap_recovered",
        ),
        "renderer": keep(
            loss["renderer"],
            "work_header work_reply replacement_ready vim_edited review_edited",
        ),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "pair", "control", "samples", "inside", "sustained"):
        ap.add_argument(name, type=Path)
    for mode in DISPLAYS:
        ap.add_argument("--" + mode, nargs="+", type=Path, required=True)
    args = ap.parse_args()
    if not __debug__:
        ap.error("assertions required")
    data = {}
    for mode in DISPLAYS:
        rows = rates(getattr(args, mode))
        data[mode] = {
            app: {
                **collect(args.raw, args.pair, args.control, mode, app),
                "optimized": rows[app],
            }
            for app in APPS
        }
    data["inside"] = {}
    for mode in DISPLAYS:
        hosts = {}
        for folder in sorted((args.inside / mode).iterdir()):
            for host, item in load(folder / "results.json").items():
                assert host in APPS and host not in hosts
                assert item["widths"] == [670, 430] and item["draft_lengths"] == [6, 7]
                item["stress"] = sustained(args.sustained, mode, host)
                hosts[host] = item
                if mode == "gpu":
                    copyfile(folder / f"{host}.webp", HERE / f"inside-{host}.webp")
        assert set(hosts) == {"qt", "gpui", "rune", "electron", "gtk"}
        data["inside"][mode] = hosts
    assert data["inside"]["gpu"].keys() == data["inside"]["xvfb"].keys()
    monitor = []
    for line in args.samples.read_text().splitlines():
        item = json.loads(line)
        if item["event"] == "sample":
            assert item["client"] in APPS
            monitor.append(
                keep(
                    item,
                    "client seconds epoch cpu_seconds pss_mib rss_sum_mib fds key_ms remap_ms",
                )
            )
        elif item["event"] == "failure":
            raise ValueError(item)
    assert len(monitor) >= 2 * len(APPS) and len(monitor) % len(APPS) == 0
    for i in range(0, len(monitor), len(APPS)):
        assert [x["client"] for x in monitor[i : i + len(APPS)]] == APPS
    data["resident"] = monitor
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    assert not any(x in content for x in ("/run/", "/home/", "/tmp/", "file:"))
    (HERE / "results.json").write_text(content + "\n")
    for app in APPS:
        copyfile(
            args.control / "gpu-1" / app / "wide" / f"{app}.webp", HERE / f"{app}.webp"
        )
    copyfile(args.pair / "gpu/slint/mixed/1-slint/load.webp", HERE / "pressure.webp")
    print(
        f"{len(APPS)} clients × {len(DISPLAYS)} displays · {len(monitor)} resident samples"
    )


if __name__ == "__main__":
    main()
