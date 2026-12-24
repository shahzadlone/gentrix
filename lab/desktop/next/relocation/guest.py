"""Native owner-bound move, separate from the five Process Draft clone trials."""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from time import monotonic

from nodes import BAY, Node, ms, sha

MIB = 1 << 20
IMAGE = Path(os.environ["BAY_IMAGE"]).resolve(strict=True)
MSB = Path(os.environ["BAY_MSB"]).resolve(strict=True)


def admit(root):
    # Follow Bay's guarded VM harness. Never run in the desktop's own cgroup.
    path = Path("/proc/self/cgroup").read_text().strip().removeprefix("0::/")
    cg = Path("/sys/fs/cgroup") / path
    assert path.endswith(".scope")
    maximum = int((cg / "memory.max").read_text())
    assert maximum <= 6144 * MIB and int((cg / "memory.swap.max").read_text()) == 0
    assert int((cg / "pids.max").read_text()) <= 512
    assert maximum - int((cg / "memory.current").read_text()) > 900 * MIB
    assert shutil.disk_usage(root).free >= 4096 * MIB
    memory = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
    )
    assert int(memory["MemAvailable"].split()[0]) >= 5120 * 1024
    pressure = Path("/proc/pressure/memory").read_text().splitlines()[1].split()[1]
    if float(pressure.split("=")[1]) >= 1:
        raise RuntimeError("VM admission blocked by full memory pressure: " + pressure)


def stopped(node, name):
    status = node.status(name)
    project = status["project"]
    assert status["runtime"] == project["phase"] == "stopped"
    assert project["owner"] == node.owner and project["network"] == "off"
    return project


def cold(node, name, command, *, export=None):
    admit(node.root)
    start = monotonic()
    try:
        answer = node.cli("exec", name, "--", "sh", "-ec", command)
        duration = ms(start)
        if export:
            assert node.status(name)["runtime"] == "running"
            assert node.cli("exec", name, "--", "cat", "log") == "draft"
            node.cli(*export, reject="stop the VM before export")
            assert not export[-1].exists()
    finally:
        node.cli("stop", name)
    stopped(node, name)
    return answer.splitlines(), duration


def handoff(root, src, dst):
    result = {"bay": sha(BAY), "image": sha(IMAGE), "msb": sha(MSB)}
    image = src.cli("image", "add", "--sha256", result["image"], IMAGE)
    assert image == result["image"] and src.owner != dst.owner
    key = root / "key"
    backup = root / "backup.bay"
    src.cli("keygen", key)
    admit(root)
    name = "survey"
    clone = "reserve"
    src.cli("enroll", "--image", image, "--network", "off", "--memory", "384", name)
    export = ["export", name, "--key", key, "--out", backup]
    _, result["source_exec_ms"] = cold(
        src,
        name,
        'echo staged > log; git add log; echo draft > log; echo ridge > site; echo cabin > "$HOME/note"',
        export=export,
    )
    before = stopped(src, name)
    check = 'git show :log; cat log site "$HOME/note"'
    expected = ["staged", "draft", "ridge", "cabin"]
    src.cli(*export)
    pin = sha(backup)
    assert dst.data("verify", "--key", key, "--sha256", pin, backup)["kind"] == "backup"
    result["backup_bytes"] = backup.stat().st_size
    admit(root)
    t = monotonic()
    dst.cli("import", "--vm", "--as", clone, "--key", key, backup)
    result["clone_import_ms"] = ms(t)
    fork = stopped(dst, clone)
    assert (
        fork["vm"] != before["vm"]
        and not fork.get("binding")
        and fork["image"] == image
    )
    answer, result["clone_exec_ms"] = cold(dst, clone, check + "; echo fork > site")
    assert answer == expected
    answer, result["clone_restart_ms"] = cold(dst, clone, "cat site")
    assert answer == ["fork"]
    answer, result["source_restart_ms"] = cold(src, name, check)
    assert answer == expected
    print("Cold VM clone and independent restarts verified", flush=True)

    moved = root / "handoff.bay"
    t = monotonic()
    src.cli("move", name, "--to", dst.owner, "--key", key, "--out", moved)
    result["retire_ms"] = ms(t)
    result["move_bytes"] = moved.stat().st_size
    # Loss after retirement but before receipt. Neither verification nor a local
    # archive copy alone is permission to resurrect the source.
    torn = dst.root / "partial.bay"
    with moved.open("rb") as data, torn.open("xb") as partial:
        partial.write(data.read(MIB))
    assert torn.stat().st_size < result["move_bytes"]
    ticket = ["import", "--vm", "--handoff", "--key", key]
    result["partial_bytes"] = torn.stat().st_size
    result["truncated_rc"] = dst.cli(
        *ticket, torn, reject="failed to fill whole buffer"
    )
    other = Node(root / "other", BAY_MSB=str(MSB))
    result["wrong_owner_rc"] = other.cli(*ticket, moved, reject="owner-bound moves")
    result["fork_move_rc"] = dst.cli(
        "import",
        "--vm",
        "--as",
        "unauthorized",
        "--key",
        key,
        moved,
        reject="owner-bound moves",
    )
    assert not (other.root / "b/projects/survey.json").exists()
    fenced = "fenced or incomplete registration"
    result["retired_start_rc"] = src.cli("start", name, reject=fenced)
    refused = root / "other.bay"
    result["retarget_rc"] = src.cli(
        "move", name, "--to", other.owner, "--key", key, "--out", refused, reject=fenced
    )
    assert not refused.exists() and not (dst.root / "b/projects/survey.json").exists()
    retained = root / "reissue.bay"
    src.cli("move", name, "--to", dst.owner, "--key", key, "--out", retained)
    assert dst.data("verify", "--key", key, retained)["projects"] == [name]
    assert sha(backup) == pin
    assert src.data("verify", "--key", key, "--sha256", pin, backup)["kind"] == "backup"
    admit(root)
    t = monotonic()
    dst.cli(*ticket, moved)
    result["import_ms"] = ms(t)
    after = stopped(dst, name)
    assert (
        after["vm"] != before["vm"]
        and after["image"] == image
        and not after.get("binding")
    )
    assert after["generation"] == before["generation"] + 1
    result["generation"] = [before["generation"], after["generation"]]
    answer, result["handoff_exec_ms"] = cold(
        dst, name, check + "; echo successor > site"
    )
    assert answer == expected
    result["replay_rc"] = dst.cli(*ticket, moved, reject="archive already imported")
    answer, result["handoff_restart_ms"] = cold(dst, name, "cat site")
    assert answer == ["successor"]
    result["verified"] = [
        "running VM exec",
        "running export refused",
        "index",
        "dirty project",
        "untracked file",
        "private home",
        "clone-only edit",
        "unmodified source",
        "same-owner reissue",
        "successor-only edit",
    ]
    return result


def clean_alias(node):
    registry = node.root / "b"
    tag = hashlib.sha256(f"{os.geteuid()}:{registry}".encode()).hexdigest()[:16]
    alias = Path("/tmp") / ("b" + tag)
    if alias.exists():
        assert not alias.is_symlink() and alias.stat().st_uid == os.geteuid()
        assert (alias / "m").readlink() == registry / "runtime"
        (alias / "m").unlink()
        alias.rmdir()


def main(out):
    if not __debug__:
        raise RuntimeError("requires Python assertions")
    os.umask(0o077)
    admit(Path("/tmp"))
    root = Path(tempfile.mkdtemp(dir="/tmp", prefix="relocate-"))
    src, dst = (Node(root / label, BAY_MSB=str(MSB)) for label in ("a", "b"))
    try:
        result = handoff(root, src, dst)
    finally:
        for node in (src, dst):
            for registration in (node.root / "b/projects").glob("*.json"):
                entry = json.loads(registration.read_text())
                if entry["phase"] == "retired":
                    assert node.status(registration.stem)["runtime"] == "stopped"
                else:
                    if node.status(registration.stem)["runtime"] != "stopped":
                        node.cli("stop", registration.stem)
                    stopped(node, registration.stem)
            clean_alias(node)
        shutil.rmtree(root)
    out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
