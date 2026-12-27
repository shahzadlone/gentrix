"""Collect only controlled fixture receipts; never copy private logs or PTY files."""

from pathlib import Path
import json
import shutil
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
NAMES = ("qt", "egui", "gpui")


def read(path):
    return json.loads(path.read_text())


def collect(jobs, *directories):
    assert __debug__ and len(directories) == 9
    hosted = [
        {key: job[key] for key in ("name", "head_sha", "html_url", "conclusion")}
        for job in read(jobs)["jobs"]
    ]
    assert {j["name"] for j in hosted} == {
        "terminal (macos-15)",
        "terminal (windows-2025)",
    }
    data = {"hosted": hosted, "speech": [], "gpu": [], "software": []}
    for i in range(3):
        gpu, software, assist = directories[i * 3 : i * 3 + 3]
        for route, path in [("gpu", gpu), ("software", software)]:
            log = read(path / "results.json")
            gl = (path / "gl.txt").read_text().splitlines()
            log["renderer"] = next(
                x.split(": ", 1)[1] for x in gl if "OpenGL renderer string:" in x
            )
            assert ("llvmpipe" in log["renderer"]) == (route == "software")
            assert set(log["rows"]) == set(NAMES)
            for name, row in log["rows"].items():
                assert (
                    row["phase"] == "complete"
                    and len(row["web_ms"]) == 2
                    and len(row["agent_ms"]) == 6
                )
                assert ("mobile" in row) == (route == "gpu")
                bursts = row["bursts"]
                assert len(bursts) == 6 and {
                    (b["rate"], b["side"]) for b in bursts
                } == {(rate, s) for rate in [60, 120, 240] for s in [0, 1]}
                for b in bursts:
                    assert (
                        len(b["sent"]) == 48
                        and b["seen"][-1][0] == 47
                        and b["changed"] > 0
                    )
                    assert all(
                        0 <= idx < 48 and when >= b["sent"][idx]
                        for idx, when in b["seen"]
                    )
            data[route].append(log)
        records = {n: read(assist / "records" / (n + ".json")) for n in NAMES}
        for measures in records.values():
            for case in ("stay", "switch", "cancel"):
                assert set(measures[case]) == {
                    "source",
                    "peer",
                    "popup",
                    "routed",
                    "engine",
                }
        data["speech"].append(records)
    for route in ("gpu", "software"):
        for position in range(3):
            assert {list(run["rows"])[position] for run in data[route]} == set(NAMES)
    pics = HERE / "images"
    pics.mkdir(exist_ok=True)
    for name, shot in [(n, "workspace") for n in NAMES] + [
        ("qt", "profiles"),
        ("gpui", "motion"),
        ("egui", "phone"),
    ]:
        src = directories[0] / name / (shot + ".webp")
        with Image.open(src) as image:
            assert image.size == ((390, 520) if shot == "phone" else (1344, 900))
        shutil.copyfile(src, pics / (name + "-" + shot + ".webp"))
    (HERE / "results.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
