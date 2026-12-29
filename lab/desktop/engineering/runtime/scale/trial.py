"""Count actual PTYs and process resources, not layout nodes or windows alone."""

from contextlib import ExitStack, chdir, contextmanager
import os
from pathlib import Path
from select import select
import subprocess as sp
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from demand import inventory
from desktop import Window, seat, tab


def resources(pids):
    totals = dict(pss_kib=0, dirty_kib=0, fds=0, ticks=0, processes=len(pids))
    for pid in pids:
        root = Path("/proc") / str(pid)
        for line in (root / "smaps_rollup").read_text().splitlines():
            field = {"Pss": "pss_kib", "Private_Dirty": "dirty_kib"}.get(
                line.split(":")[0]
            )
            if field:
                totals[field] += int(line.split()[1])
        totals["fds"] += len(list((root / "fd").iterdir()))
        info = (root / "stat").read_text().rsplit(")", 1)[1].split()
        totals["ticks"] += int(info[11]) + int(info[12])
    return totals


def namespace_sample(pids):
    before = resources(pids)
    t = monotonic()
    sleep(0.55)  # a measured idle interval longer than the desktop refresh
    after = resources(pids)
    delta = after.pop("ticks") - before["ticks"]
    after["cpu_ms"] = round(delta * 1000 / os.sysconf("SC_CLK_TCK"), 2)
    after["interval_ms"] = round(1000 * (monotonic() - t), 2)
    return after


def owners(root, spaces):
    return {
        int((root / key / (role + ".pid")).read_text())
        for key in spaces
        for role in ("keeper", "node")
    }


def exercise(stage, root, out, proc, start, call, do, output):
    # Use a single display across process replacements. No desktop session,
    # authentication, existing user data or broker outside this namespace.
    def launch(directory):
        host = sp.Popen([stage / "runtime", "init"], cwd=directory, stdout=sp.PIPE)
        assert (
            select([host.stdout], [], [], 12)[0]
            and host.stdout.readline() == b"ready\n"
        )
        return host

    def fill(key, total):
        state = call(key)
        for _ in range(sum(len(t["panes"]) for t in state["tabs"]), total):
            state = do(state, "new")
        return {p["shell"] for t in state["tabs"] for p in t["panes"]}

    counts = []
    roots = [root]
    hosts = [proc]
    spaces = ["alpha", "beta", "gamma"]
    warm = []
    cold = []
    pid = call("alpha")["tabs"][0]["panes"][0]["shell"]
    do(call("alpha"), "run", tab=1, pane=0, text="hold=917; echo proof-$$-$hold")
    mark = f"proof-{pid}-917"
    output("alpha", mark)
    with TemporaryDirectory(dir=root) as tmp, seat(Path(tmp)) as (name, conn):
        env = dict(
            os.environ,
            DISPLAY=name,
            QT_QPA_PLATFORM="xcb",
            QT_SCALE_FACTOR="1",
            LIBGL_ALWAYS_SOFTWARE="1",
            DBUS_SESSION_BUS_ADDRESS="disabled:",
            GENTRIX_DESKTOP_OBSERVE="1",
        )

        @contextmanager
        def viewer(directory):
            app = sp.Popen(
                [stage / "window", directory / "desktop.sock"], cwd=directory, env=env
            )
            try:
                yield Window(app, conn, out / "images")
            finally:
                app.terminate()
                app.wait(5)
                conn.sync()

        def snapshot(total):
            terminals = inventory()
            assert len(terminals) == (total + 2 if total < 100 else total)
            if total < 100:
                terminals = {
                    p["shell"] for t in call("alpha")["tabs"] for p in t["panes"]
                }
            assert len(terminals) == total
            children = terminals | set().union(
                *(owners(d, spaces if total == 100 else ["alpha"]) for d in roots)
            )
            counts.append(
                dict(
                    ptys=total,
                    spaces=9 if total == 100 else 1,
                    terminals=namespace_sample(children),
                    coordinators=namespace_sample({h.pid for h in hosts}),
                )
            )

        snapshot(1)
        samples = []
        host_group = inventory() | owners(root, spaces) | {proc.pid}
        for i in range(100):
            t = monotonic()
            with viewer(root) as ui:
                state = ui.view("alpha")["state"]
                assert mark in tab(state)["panes"][0]["text"].splitlines()
                # Real window readback following the observed Qt repaint.
                assert ui.win.get_image(0, 0, 1400, 900, 2, 0xFFFFFFFF).data
                warm.append(round(1000 * (monotonic() - t), 2))
            if i + 1 in (1, 10, 50, 100):
                samples.append(dict(cycles=i + 1, **resources(host_group)))
        assert inventory() | owners(root, spaces) | {proc.pid} == host_group
        do(call("alpha"), "run", tab=1, pane=0, text="echo after-$$-$hold")
        output("alpha", f"after-{pid}-917")
        views = []
        with ExitStack() as stack:
            readers = []
            for i in range(4):
                # Separate observer metadata is unavailable on overlapping X
                # windows with the same name. Observe via independent process
                # resources, using the shared socket from each private HOME.
                home = root / f"reader-{i}"
                home.mkdir(mode=0o700)
                other = sp.Popen(
                    [stage / "window", root / "desktop.sock"],
                    env=env | dict(HOME=str(home)),
                )
                stack.callback(other.wait, 5)
                stack.callback(other.terminate)
                readers.append(other.pid)
                deadline = monotonic() + 4
                while True:
                    seen = [
                        w
                        for w in conn.screen().root.query_tree().children
                        if w.get_attributes().map_state == 2
                        and mark.encode()
                        in (
                            getattr(
                                w.get_property(
                                    conn.intern_atom("_NET_WM_NAME"), 0, 0, 1 << 20
                                ),
                                "value",
                                b"",
                            )
                            or b""
                        )
                    ]
                    if len(seen) == len(readers):
                        break
                    if monotonic() > deadline:
                        raise TimeoutError("reader never observed the shell")
                    sleep(0.01)
                if i in (0, 3):
                    views.append(dict(readers=i + 1, **namespace_sample(set(readers))))
        fill("alpha", 10)
        snapshot(10)
        # The prototype limits one space to 16 slots and one host to three
        # spaces. State that boundary instead of extrapolating a single host.
        for j, targets in enumerate(((16, 16, 16), (16, 16, 16), (2, 1, 1))):
            if j:
                folder = root / f"host{j}"
                folder.mkdir(mode=0o700)
                roots.append(folder)
                hosts.append(launch(folder))
            with chdir(roots[-1]):
                for key, n in zip(spaces, targets, strict=True):
                    assert len(fill(key, n)) == n
        snapshot(100)
        for j, folder in enumerate(roots):
            with chdir(folder):
                state = call("alpha")
                tid = state["active"]
                do(
                    state,
                    "run",
                    tab=tid,
                    pane=tab(state)["panes"][0]["id"],
                    text=f"echo check-$(({j}+900))",
                )
                output("alpha", f"check-{j + 900}", tid)
        # Fresh catalogs and processes, same OS caches. Retire each test tree
        # before starting the next. No reused user profile or user process.
        for i in range(20):
            folder = root / f"boot{i}"
            folder.mkdir(mode=0o700)
            t = monotonic()
            fresh = launch(folder)
            ready = round((monotonic() - t) * 1000, 2)
            with viewer(folder) as ui:
                ui.view("alpha")
                ui.key("Control_L+l")
                ui.run("alpha", 0, f"echo fresh-$(({i}+801))", f"fresh-{i + 801}")
                cold.append([ready, round((monotonic() - t) * 1000, 2)])
            fresh.terminate()
            fresh.wait(5)
            for child in owners(folder, spaces):
                os.kill(child, 15)
    return dict(
        warm_ms=warm,
        cold_ready_and_echo_ms=cold,
        after_close=samples,
        viewers=views,
        footprint=counts,
        clock_ticks_per_sec=os.sysconf("SC_CLK_TCK"),
    )
