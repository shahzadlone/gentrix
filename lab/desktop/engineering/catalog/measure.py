"""Run under run.sh. Emit public digests, synthetic state and measurements only."""

import json
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from time import perf_counter_ns

import history
import load
import peers
import recovery
import trial
from workspace import CLIENTS, NAMES, PER_CLIENT, digest

RUN = {
    "seed": load.seed,
    "start": load.startup,
    "addressing": load.addressing,
    "contend": load.contend,
    "recover": recovery.recover,
    "upgrade": recovery.upgrade,
    "restore": recovery.restore,
    "history": history.exercise,
    "peers": peers.exercise,
}


def manifest(kit, filesystem):
    assert [name for _, name in socket.if_nameindex()] == ["lo"]
    files = {name: trial.digest(kit / name) for name in (
        "libdefra_ffi.so", "defra.h", "old/libdefra_ffi.so", "old/defra.h", "sqlite3"
    )}
    assert files["sqlite3"] == "0730506bb157309fa882e6023fe99d002430c87c2a9c3de30c4447aa43b90dfb"
    with closing(sqlite3.connect(":memory:")) as db:
        source = db.execute("SELECT sqlite_source_id()").fetchone()[0]
    return {"linux": platform.release(), "arch": platform.machine(), "libc": list(platform.libc_ver()),
            "filesystem": filesystem, "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "sqlite_source": source, "defra": "0.20.0 lean", "defra_prior": "0.19.0",
            "sqlite_prior": subprocess.check_output([kit / "sqlite3", "-version"], text=True).split()[0],
            "sha256": files, "network": "private loopback only"}


def native_roundtrip(engine, kit, root, evidence, prior=None):
    cmd = [sys.executable, Path(__file__).with_name("native_restore.py"), engine, kit, root]
    if prior is not None:
        cmd.append(prior)
    native = json.loads(subprocess.check_output(cmd, timeout=420))
    assert native["native"]["sha256"] == evidence["contend"]["state_sha256"]
    evidence["restore"].update(native)


def collect_views(results):
    restored = {key: results[key]["restore"].pop("views") for key in ("sqlite", "defra")}
    assert restored["sqlite"] == restored["defra"]
    for engine, views in restored.items():
        assert digest(views) == results[engine]["restore"]["native"]["original_views_sha256"]
        for name in CLIENTS:
            room = results["clients"][name]["active"]
            assert list(views[name]["space"].values()) == room["space"]
            assert list(views[name]["tab"].values()) == room["tabs"][0]
            assert [list(p.values()) for p in views[name]["panes"]] == room["panes"][:2]
    results["restored_views"] = restored
    return results


def repeat_restore(root, kit, fs, existing):
    results = json.loads(existing.read_bytes())
    assert manifest(kit, fs) == results["manifest"]
    for engine in ("sqlite", "defra"):
        path = root / engine
        path.mkdir()
        native_roundtrip(engine, kit, path, results[engine], existing)
    return collect_views(results)


def measure(engine, kit, root):
    root.mkdir()

    def run(scenario, *args):
        if shutil.disk_usage(root).free < 2 << 30:
            raise RuntimeError("Reserve at least 2 GiB on local scratch")
        if scenario != "start":
            print(engine, scenario, *args, file=sys.stderr, flush=True)
        cmd = [sys.executable, __file__, root, kit, engine, scenario, *args]
        return json.loads(subprocess.check_output(cmd, timeout=90 if scenario == "peers" else 40))

    def clone(name):
        return shutil.copytree(root / "base", root / name)

    result = {"build": run("seed"), "start": [run("start", str(perf_counter_ns()), str(i))
                                            for i in range(len(CLIENTS))]}
    assert len({item["sha256"] for item in result["start"]}) == 1
    path = clone("addressing")
    result["addressing"] = run("addressing")
    shutil.rmtree(path)
    clone("contended")
    for scenario in ("contend", "recover", "upgrade", "restore"):
        result[scenario] = run(scenario)
    assert len({result[name]["state_sha256"] for name in ("contend", "upgrade", "restore")}) == 1
    native_roundtrip(engine, kit, root, result)
    for name in ("upgrade", "restored", "native", "contended"):
        shutil.rmtree(root / name)
    result["history"] = {}
    for mode in ("inline", "segments"):
        path = clone(mode)
        result["history"][mode] = run("history", mode)
        shutil.rmtree(path)
    result["peers"] = run("peers")
    shutil.rmtree(root)
    return result


def run(root, kit, fs):
    assert len(CLIENTS) == 15
    machines = ("sqlite", "defra")
    results = {"manifest": manifest(kit, fs), "per_client": PER_CLIENT}
    for engine in machines:
        results[engine] = measure(engine, kit, root / engine)
    assert len({results[e]["start"][0]["sha256"] for e in machines}) == 1
    assert len({item["final_sha256"] for e in machines for item in results[e]["recover"]}) == 1
    assert len({results[e]["peers"]["sha256"] for e in machines}) == 1
    for field in ("sha256", "kept_sha256"):
        assert len({entry[field] for e in machines for entry in results[e]["history"].values()}) == 1
    clients = {}
    for i, name in enumerate(CLIENTS):
        rows = {e: results[e]["contend"]["clients"].pop(name) for e in machines}
        active = rows["sqlite"]["active"]
        assert active == rows["defra"]["active"]
        peers_by_engine = {e: results[e]["peers"]["clients"].pop(name) for e in machines}
        common = peers_by_engine["sqlite"]
        assert common.pop("native_scalar") is None
        scalar = peers_by_engine["defra"].pop("native_scalar")
        assert common == peers_by_engine["defra"]
        assert all(results[e]["start"][i]["client"] == name for e in machines)
        clients[name] = {"name": NAMES[name], "active": active, "sha256": digest(active),
                         "mutations": {e: rows[e]["counts"] for e in machines},
                         "sync": common, "defra_scalar": scalar}
    for e in machines:
        for scenario in ("contend", "peers"):
            assert not results[e][scenario].pop("clients")
    results["clients"] = clients
    return collect_views(results)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions")
    root, kit = map(Path, sys.argv[1:3])
    if len(sys.argv) == 4:
        print(json.dumps(run(root, kit, sys.argv[3]), indent=2))
    elif len(sys.argv) == 5:
        print(json.dumps(repeat_restore(root, kit, sys.argv[3], Path(sys.argv[4])), indent=2))
    else:
        engine, scenario = sys.argv[3:5]
        print(json.dumps(RUN[scenario](engine, kit, root, *sys.argv[5:])))
