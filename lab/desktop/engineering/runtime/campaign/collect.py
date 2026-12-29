"""Export only the measurements and explicitly selected images, never trial directories."""

import json
from pathlib import Path
import re
import shutil
import sys

from run import WAVES


def collect(out, target):
    manifest = json.loads((out / "manifest.json").read_bytes())
    names = [n for wave in WAVES for n in wave]
    if manifest["results"] != dict.fromkeys(names, "passed"):
        raise SystemExit("Incomplete run: leave the published evidence unchanged")
    directories = {
        n: out / n if n in ("android", "bay", "field", "roaming") else out / n / n
        for n in names
    }
    directories["agentboot"] = out / "both/agentboot"
    data = {"manifest": manifest}
    files = {}
    for name, folder in directories.items():
        entry = json.loads((folder / "results.json").read_bytes())
        if name == "journey":
            entry = {
                k: entry[k] for k in ("remote", "model_requests", "audit", "witness")
            }
        elif name == "guests":
            entry = {
                k: entry[k]
                for k in (
                    "same_epoch",
                    "park_hidden",
                    "explicit_restarts",
                    "recovered_drafts",
                    "webengine",
                    "gui_sha256",
                )
            }
        elif name == "agentboot":
            entry = {
                key: {
                    k: entry[key][k]
                    for k in ("journal", "backend", "boot_id", "agent_audit_ms")
                }
                for key in ("recovery", "reboot")
            }
        elif name == "field":
            entry = {
                k: entry[k]
                for k in (
                    "chromium",
                    "firefox",
                    "chromium_recovery",
                    "network_requests",
                    "physical",
                )
            }
        elif name in ("fixed", "roaming"):
            entry.pop("shots")
        data[name] = entry
        if name == "journey":
            entry = entry["remote"]
        for stem, _ in entry.get("shots", []):
            if not re.fullmatch("[a-z0-9-]+", stem) or stem in files:
                raise ValueError(f"unexpected capture: {stem}")
            image = folder / "images" / f"{stem}.webp"
            if not image.is_file() or image.is_symlink():
                raise ValueError(image)
            files[stem] = image
    target.mkdir(exist_ok=True)
    for image in files.values():
        shutil.copyfile(image, target / image.name)
    (target / "results.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{len(directories)} results and {len(files)} images")


if __name__ == "__main__":
    collect(Path(sys.argv[1]), Path(sys.argv[2]))
