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
    inventory = get(root / "jobs.json", f"{REPO}/actions/runs/{run}/jobs?per_page=100")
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
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=int)
    p.add_argument("cache", type=Path)
    p.add_argument("result", type=Path)
    args = p.parse_args()
    result = collect(args.run, args.cache)
    for system, rows in result["seats"].items():
        if set(rows) != set(CLIENTS) | {"pty"}:
            raise ValueError("Partial cohort")
        for client, row in rows.items():
            print(
                system,
                client,
                row["result"],
                row.get("receipt", row.get("interrupted")),
            )
    args.result.write_text(json.dumps(result, indent=2) + "\n")
