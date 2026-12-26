"""Read public check receipts once, using no credentials. Run after the workflow finishes."""

import argparse
import json
from pathlib import Path
from urllib.request import urlopen
from build import CLIENTS

REPO = "https://api.github.com/repos/shahzadlone/gentrix"
SYSTEMS = {"windows-2025": "Windows", "macos-15": "Darwin"}


def get(cache, url):
    if not cache.exists():
        with urlopen(url, timeout=30) as response:
            payload = json.load(response)
        cache.write_text(json.dumps(payload, indent=2) + "\n")
        return payload
    return json.loads(cache.read_text())


def collect(run, root):
    root.mkdir(exist_ok=True, parents=True)
    inventory = get(
        root / f"run-{run}.json", f"{REPO}/actions/runs/{run}/jobs?per_page=100"
    )
    jobs = inventory["jobs"]
    if (
        not jobs
        or inventory["total_count"] != len(jobs)
        or not all(job["status"] == "completed" for job in jobs)
    ):
        raise ValueError(
            "Incomplete job inventory. Supply a fresh directory after the workflow finishes."
        )
    result = dict(
        run=run, sha=jobs[0]["head_sha"], seats={system: {} for system in SYSTEMS}
    )
    for job in jobs:
        key = job["id"]
        if job["head_sha"] != result["sha"] or job["run_id"] != run:
            raise ValueError("Mixed workflow revisions")
        if job["name"] in ("WSL 1", "WSL 2"):
            notices = get(
                root / f"{key}.json",
                f"{REPO}/check-runs/{key}/annotations?per_page=100",
            )
            rows = result.setdefault("guests", {})
            row = rows[job["name"]] = dict(job=key, result=job["conclusion"])
            for item in notices:
                if item["title"] in ("Gentrix guest", "Gentrix console"):
                    row[item["title"].split()[1]] = json.loads(item["message"])
            receipt = row["guest"]
            assert receipt["version"] == job["name"][-1] and receipt["removed"]
            if job["conclusion"] == "success":
                assert receipt["stage"] == "pass"
                for evidence in (row["console"]["conpty"], receipt["exchange"]):
                    assert evidence["frontends"] == 2 and evidence["status"] == "passed"
                    assert evidence["sizes"] == [[86, 24], [107, 31]]
                    assert all(
                        evidence[k]
                        for k in (
                            "same_process",
                            "draft_recovered",
                            "fresh_reply",
                            "clean_close",
                        )
                    )
            else:
                assert receipt["stage"] != "pass"
            continue
        os, client = job["name"].split(" / ")
        rows = result["seats"][os]
        if client in rows or client not in (*CLIENTS, "pty"):
            raise ValueError(job["name"])
        notices = get(
            root / f"{key}.json", f"{REPO}/check-runs/{key}/annotations?per_page=100"
        )
        title = "Gentrix terminal" if client == "pty" else "Gentrix native"
        observations = [
            json.loads(item["message"]) for item in notices if item["title"] == title
        ]
        record = rows[client] = dict(
            job=key,
            result=job["conclusion"],
            start=job["started_at"],
            end=job["completed_at"],
        )
        for notice in notices:
            if notice["title"] == "Gentrix direct":
                repeat = record["direct_repeat"] = json.loads(notice["message"])
                assert repeat["system"] == SYSTEMS[os] and repeat["client"] == client
                if repeat["stage"] == "pass":
                    assert (
                        repeat["visible"] == 10
                        and repeat["f8"] == 1
                        and repeat["exit"] == 0
                    )
            if notice["title"] == "Gentrix crate":
                record["crate"] = notice["message"]
        if len(observations) != 1:
            if observations or job["conclusion"] == "success":
                raise ValueError(f"{key} has {len(observations)} observations")
            record["interrupted"] = [
                s["name"]
                for s in job["steps"]
                if s["conclusion"] in ("failure", "cancelled")
            ]
            continue
        receipt = record["receipt"] = observations[0]
        if client == "pty":
            if job["conclusion"] == "success":
                if os == "windows-2025":
                    assert receipt["conpty"]["status"] == "passed"
                else:
                    assert all(
                        receipt[k]
                        for k in (
                            "ok",
                            "helper_adhoc_verified",
                            "helper_zip_verified",
                            "hangup",
                            "draft_recovered",
                        )
                    )
            continue
        assert receipt["system"] == SYSTEMS[os] and receipt["client"] == client
        windows = receipt.get("windows", [receipt])
        for index, window in enumerate(windows):
            expected = 2 if index else 10
            if "visible" in window:
                assert (
                    len(window["errors"])
                    == window["visible"]
                    <= window["sent"]
                    <= expected
                )
                assert all(0 <= e <= 2 for e in window["errors"])
            if window["stage"] == "pass":
                assert (
                    window["visible"] == expected
                    and window["f8"] == 1
                    and window["exit"] == 0
                )
        if receipt["stage"] == "pass" and "windows" in receipt:
            assert len(windows) == 3 and all(w["stage"] == "pass" for w in windows)
            assert receipt["commits"] == [
                "install",
                "prepared",
                "upgrade",
                "rollback",
                "replay",
            ]
        assert (receipt["stage"] == "pass") == (job["conclusion"] == "success")
    if "guests" in result:
        assert len(jobs) == len(result["guests"]) == 2
        del result["seats"]
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=int)
    p.add_argument("cache", type=Path)
    p.add_argument("result", type=Path)
    p.add_argument(
        "--system", choices=SYSTEMS, help="Require a complete single-system workflow"
    )
    p.add_argument(
        "--control",
        action="store_true",
        help="Expect just the two transport and display controls plus a terminal",
    )
    p.add_argument(
        "--paired",
        action="store_true",
        help="Complete Windows fitted redraws plus the two unassigned macOS controls",
    )
    args = p.parse_args()
    result = collect(args.run, args.cache)
    if args.system:
        assert all(
            not rows for name, rows in result["seats"].items() if name != args.system
        )
        result["seats"] = {args.system: result["seats"][args.system]}
    for system, rows in result.get("seats", {}).items():
        if args.paired and system == "macos-15":
            expected = {"imgui", "electron"}
        elif args.control:
            expected = {"imgui", "electron", "pty"}
        else:
            expected = set(CLIENTS) | {"pty"}
        if set(rows) != expected:
            raise ValueError("Partial cohort")
        for client, row in rows.items():
            print(
                system,
                client,
                row["result"],
                row.get("receipt", row.get("interrupted")),
            )
    args.result.write_text(json.dumps(result, indent=2) + "\n")
