"""Replay the shared-display shell sequence with no GUI, artificial output delays or input injection."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from shells import Shells
from collect import NAMES


def sequence(owner, index, name):
    owner.request("resize", index, 68, 16)
    owner.request(
        "send", index, data=f"export LABEL={name}; counter=0; echo $LABEL:$$\r".encode()
    )
    initial = owner.wait_for(index, name + ":")
    identity = next(s for s in initial.splitlines() if s.startswith(name + ":"))
    results = {
        "iterations": 180,
        "early": [],
        "changed": [],
        "changed_after_ready": [],
        "other": [],
    }
    for i in range(1, results["iterations"] + 1):
        owner.request("send", index, data=b"((counter+=1)); echo $LABEL:$$:$counter\r")
        marker = f"{identity}:{i}\n"
        prompt = marker + "lab $\n"
        first = owner.wait_for(index, marker)
        if prompt not in first:
            results["early"].append(i)
        owner.request("park", index)
        owner.request("resume", index)
        after = owner.request("capture", index)
        if first != after:
            results["changed"].append(i)
        complete = owner.wait_for(index, prompt)
        if first.rstrip("\n") not in (
            complete.rstrip("\n"),
            complete.rstrip("\n").removesuffix("\nlab $"),
        ):
            results["other"].append(i)
        owner.request("park", index)
        owner.request("resume", index)
        if owner.request("capture", index) != complete:
            results["changed_after_ready"].append(i)
    return results


def main(root, keeper):
    root.mkdir(mode=0o700)
    names = sorted(NAMES)
    owner = Shells.start(root / "owner", keeper, len(names), root)
    try:
        with ThreadPoolExecutor(max_workers=len(names)) as workers:
            tasks = {
                k: workers.submit(sequence, owner, i, k) for i, k in enumerate(names)
            }
            data = {k: v.result() for k, v in tasks.items()}
    finally:
        owner.request("stop")
    (root / "results.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
