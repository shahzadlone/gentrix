"""Combine disjoint run.sh outputs with archived separate-editor observations."""

import argparse
import json
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent


def collect(paths, routes, output):
    output.mkdir(exist_ok=True)
    previous = json.loads((HERE.parents[1] / "effects/reader/results.json").read_text())
    clients = {}
    for path in paths:
        for record in json.loads((path / "results.json").read_text()):
            client = record["client"]
            if client in clients:
                raise ValueError(f"duplicate: {client}")
            steps = previous[client]["steps"]
            record["control"] = {
                "replace": steps["replace"]["edits"],
                "overwrite": steps["overwrite"]["edits"],
                "select": steps["select"]["speech"],
                "line": steps["edited_line"]["speech"],
            }
            clients[client] = record
            if client == "qt":
                for stage in ("visual", "changed"):
                    shot = path / f"{stage}.webp"
                    if shot.exists():
                        with Image.open(shot) as image:
                            if stage == "changed":
                                image = image.crop((224, 508, 1344, 830))
                            image.save(output / shot.name, lossless=True, method=5)
    if clients.keys() != previous.keys():
        raise ValueError("need the same candidates as the independent controls")
    for path in routes:
        for record in json.loads((path / "results.json").read_text()):
            client = clients[record.pop("client")]
            if "route" in client:
                attempt = client["route"]
                if attempt["stage"] != "reader" or attempt["steps"]:
                    raise ValueError("duplicate routing journey")
                client.setdefault("prelaunch", []).append(attempt)
            client["route"] = record
    if not all("route" in r for r in clients.values()):
        raise ValueError("incomplete routing journey")
    text = json.dumps(clients, ensure_ascii=False, separators=(",", ":"))
    if any(private in text for private in ("/tmp/", "/run/", "/home/", "://", "@")):
        raise ValueError("unexpected private identifier in observations")
    (output / "results.json").write_text(text + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--routes", nargs="+", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    collect(args.runs, args.routes, args.output)
