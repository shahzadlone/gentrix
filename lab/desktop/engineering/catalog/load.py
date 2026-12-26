"""Measure the common catalog, including fifteen contending callers of one owner."""

import math
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from queue import Queue
from statistics import median
from threading import Barrier
from time import perf_counter_ns, process_time_ns

from workspace import CATALOG, CLIENTS, active, digest, elapsed, fixture, mutate, open_db, populate, snapshot, transaction, view
from trial import disk


def distribution(samples):
    return {
        "n": len(samples), "p50_ms": round(median(samples), 4),
        "p95_ms": sorted(samples)[math.ceil(len(samples) * .95) - 1], "max_ms": max(samples),
    }


def memory():
    def fields(path):
        with open(path) as f:
            return {key: int(value.split()[0]) for key, _, value in (line.partition(":") for line in f)
                    if value.endswith(" kB\n")}

    smaps = fields("/proc/self/smaps_rollup")
    status = fields("/proc/self/status")
    return {"rss_kib": smaps["Rss"], "pss_kib": smaps["Pss"], "peak_rss_kib": status["VmHWM"]}


def search(db, indexed):
    keys = {4 * active(c) + 1 for c in CLIENTS}
    wanted = [row for row in fixture("Pane") if row[0] in keys]
    with db.reading():
        plan = db.plan(wanted[0][2])
    assert ("by_title" in plan) == indexed and ("SCAN" in plan) != indexed, plan
    timings = []
    for row in [*wanted, None, None, None]:
        title = row[2] if row else f"Missing / {len(timings)}"
        start = perf_counter_ns()
        with db.reading():
            result = db.rows("Pane", "title", title)
        timings.append(elapsed(start))
        assert result == ([row] if row else [])
    return {"plan": plan, **distribution(timings), "hits": len(wanted), "ms": timings}


def seed(engine, kit, root):
    path = root / "base"
    result = {"baseline": memory()}
    start = perf_counter_ns()
    with closing(open_db(engine, kit, path, new=True)) as db:
        db.create(*CATALOG)
        result["schema_ms"] = elapsed(start)
        start, cpu = perf_counter_ns(), process_time_ns()
        for name in CATALOG[:-1]:
            populate(db, name, fixture(name))
        result.update(seed_ms=elapsed(start), seed_cpu_ms=round((process_time_ns() - cpu) / 1e6, 3),
                      after_seed=memory(), live=disk(path))
        result["scan"] = search(db, False)
        start = perf_counter_ns()
        db.index_titles()
        result.update(build_ms=elapsed(start), live_indexed=disk(path))
        result["indexed"] = search(db, True)
    result["retained"] = disk(path)
    result["end"] = memory()
    return result


def startup(engine, kit, root, launched, index):
    # Include interpreter launch through active view, but break out in-process API costs.
    start = perf_counter_ns()
    with closing(open_db(engine, kit, root / "base")) as db:
        opened = elapsed(start)
        client = CLIENTS[int(index)]
        t = perf_counter_ns()
        first = view(db, client)
        result = {"client": client, "active_ms": elapsed(t), "open_ms": opened,
                  "launch_to_view_ms": elapsed(int(launched)), "at_view": memory()}
        t = perf_counter_ns()
        state = snapshot(db)
        result.update(all_ms=elapsed(t), at_all=memory())
        assert state == {name: list(fixture(name)) for name in CATALOG}
        result["sha256"] = digest(state)
        assert first == projection(state, client)
    return result


def projection(state, client):
    space = active(client)
    return {"space": state["Space"][space], "tabs": state["Tab"][2 * space:2 * space + 2],
            "panes": state["Pane"][4 * space:4 * space + 4]}


def addressing(engine, kit, root):
    times = {"filter": [], "identity": []}
    with closing(open_db(engine, kit, root / "addressing")) as db:
        # Interleave paired writes at both ends of the same table; each path
        # pays for the indexed revision check and commit. Only addressing differs.
        for i, client in enumerate(CLIENTS[::2]):
            tab = 2 * active(client)
            for revision, method in enumerate(("filter", "identity") if i % 2 else ("identity", "filter")):
                t = perf_counter_ns()
                with transaction(db):
                    key, base = db.lookup(tab)
                    assert base == revision
                    db.edit(tab, base + 1, 63 + revision, key if method == "identity" else None)
                times[method].append(elapsed(t))
                with db.reading():
                    assert db.rows("Tab", "number", tab)[0][-2:] == (63 + revision, revision + 1)
    return {k: distribution(v) for k, v in times.items()}


def private_action(i, r):
    return 1 + len(CLIENTS) * r + i, 2 * active(CLIENTS[i]), r, 31 + (r + i) % 38


def contend(engine, kit, root):
    path = root / "contended"
    # Synchronize each wave. Every submitted command has a durable receipt key.
    width = len(CLIENTS)
    inbox = Queue(maxsize=width)
    gate = Barrier(width, timeout=15)
    rounds = 6
    service = []
    waiting = []
    pinned = []

    def agent(i):
        def submit(action):
            reply = Future()
            t = perf_counter_ns()
            inbox.put((action, reply), timeout=10)
            result = reply.result(timeout=10)
            return result, elapsed(t)

        latencies = []
        for r in range(rounds):
            own = private_action(i, r)
            shared = (1000 + width * r + i, 1, r, 35 + i * 2)
            gate.wait()
            for action in (own, shared, own, (*own[:3], own[3] + 1)):
                latencies.append(submit(action))
                gate.wait()
        return latencies

    with closing(open_db(engine, kit, path)) as db:
        initial = snapshot(db)
        started = perf_counter_ns()
        with ThreadPoolExecutor(max_workers=width) as pool:
            workers = [pool.submit(agent, i) for i in range(width)]
            for _ in range(width * rounds * 4):
                action, reply = inbox.get(timeout=15)
                t = perf_counter_ns()
                with transaction(db):
                    status = mutate(db, action)
                service.append(elapsed(t))
                if status == "applied":
                    pinned.append(action)
                reply.set_result(status)
            rows = {client: worker.result() for client, worker in zip(CLIENTS, workers, strict=True)}
        wall = elapsed(started)
        state = snapshot(db)
        assert sorted(pinned) == state["Change"]
        counts = Counter()
        clients = {}
        for client, trials in rows.items():
            stats = Counter(s for s, _ in trials)
            assert stats["duplicate"] == stats["conflict"] == rounds and stats["stale"] + stats["applied"] == rounds * 2
            counts.update(stats)
            waiting.extend(ms for _, ms in trials)
            clients[client] = {"counts": stats, "active": view(db, client)}
            assert clients[client]["active"] == projection(state, client)
        assert counts == {"applied": rounds * (width + 1), "stale": rounds * (width - 1),
                          "duplicate": rounds * width, "conflict": rounds * width}
        # Reconstruct the entire expected layout from accepted operations only.
        for _, tab, base, split in pinned:
            previous = initial["Tab"][tab]
            assert previous[-1] == base
            initial["Tab"][tab] = (*previous[:-2], split, base + 1)
        initial["Change"] = sorted(pinned)
        assert state == initial
        live = disk(path)
    with closing(open_db(engine, kit, path)) as db:
        assert snapshot(db) == state
        with transaction(db):
            assert mutate(db, pinned[0]) == "duplicate"
    return {"wall_ms": wall, "calls": counts, "service": distribution(service),
            "roundtrip": distribution(waiting), "clients": clients, "live": live,
            "retained": disk(path), "end": memory(), "state_sha256": digest(state),
            "common_revisions": [list(op) for op in pinned if op[1] == 1]}
