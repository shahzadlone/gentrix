"""Two isolated runtime/Gents/llama.cpp stacks, with a noisy split in each."""

from concurrent.futures import ThreadPoolExecutor
import json
from math import ceil
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep
from urllib.request import urlopen


def ms(ns):
    return round(ns / 1_000_000, 3)


def latency(samples):
    times = sorted(end - start for start, end, _ in samples)
    n = len(times)
    assert n
    return dict(
        n=n,
        p50=ms(times[ceil(n * 0.5) - 1]),
        p95=ms(times[ceil(n * 0.95) - 1]),
        max=ms(times[-1]),
        ordered_ms=[ms(t) for t in times],
    )


def run(lab, link, side, call, do, pane, output):
    # Both PID namespaces use the same CLOCK_MONOTONIC (no time namespace).
    def exchange(**data):
        link.sendall(json.dumps(data).encode())
        return json.loads(link.recv(8192))

    state = do(lab.alpha, "split", tab=1)
    shells = [p["shell"] for p in state["tabs"][0]["panes"]]
    assert len(set(shells)) == len(shells) == 2
    serial = 0

    def echo(operation=""):
        nonlocal serial
        serial += 1
        command = f"printf '{side}-reply:%d\\n' $(({serial}+10000))"
        start = monotonic_ns()
        sent = do(state, "run", tab=1, pane=0, text=command)
        got = output("alpha", f"{side}-reply:{serial + 10000}")
        end = monotonic_ns()
        assert got["epoch"] == state["epoch"] and got["session"] == state["session"]
        assert [p["shell"] for p in got["tabs"][0]["panes"]] == shells
        if sent["operation"] == got["operation"] == operation:
            return start, end, pane(got, 1, 1)["offset"]

    baseline = latency(echo() for _ in range(20))
    identity = dict(
        node=lab.node.node,
        agent=lab.node.agent,
        session=state["session"],
        epoch=state["epoch"],
        workspace=Path("work").stat().st_ino,
        pid=Path("/proc/self/ns/pid").stat().st_ino,
        net=Path("/proc/self/ns/net").stat().st_ino,
    )
    peer = exchange(**identity)
    distinct = [key for key, value in identity.items() if peer[key] != value]
    assert len(distinct) == len(identity)
    foreign = call(
        "alpha", "run", epoch=peer["epoch"], tab=1, pane=0, text="echo wrong-owner"
    )
    assert foreign["result"] == "stale"

    # Bash writes 256 fixed-width rows per burst. The final Enter stops read;
    # the count and the keeper's independent PTY byte offset must agree on volume.
    stream = (
        f"chunk=$(printf '{side}:%057d\\n' {{1..256}}); n=0; "
        "until read -rt .004; do printf '%s\\n' \"$chunk\"; ((++n)); done; "
        f"printf '\\nblocks:%d\\n%s-done\\n' \"$n\" {side}"
    )
    initial = pane(state, 1, 1)["offset"]
    do(state, "run", tab=1, pane=1, text=stream)
    assert exchange(ready=True)["ready"]
    active = []
    samples = []
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(do, state, "review")
        while not pending.done():
            if lab.node.proxy.choices:
                # Observe the pinned server, not just a busy UI or a submitted
                # request. No inference probes, proxy changes or generated replies.
                before = monotonic_ns()
                with urlopen("http://127.0.0.1:8080/slots", timeout=5) as response:
                    (slot,) = json.load(response)
                after = monotonic_ns()
                if slot["is_processing"]:
                    active.append(
                        (before, after, slot["id_task"], slot["n_prompt_tokens"])
                    )
            if sample := echo("review"):
                samples.append(sample)
            sleep(0.025)
        proposal = pending.result()
    assert proposal["phase"] == "pending" and lab.node.proxy.choices == 1
    assert len({row[2] for row in active}) == 1 and active[-1][3] > active[0][3]
    binding = {key: proposal[key] for key in ("question", "fingerprint")}
    # Conservative inner bounds: after the first active response and before
    # requesting the last active observation of the same llama.cpp task.
    lo, hi = active[0][1], active[-1][0]
    other = exchange(lo=lo, hi=hi, **binding)
    start, end = max(lo, other["lo"]), min(hi, other["hi"])
    both = [s for s in samples if start <= s[0] and s[1] <= end]
    assert len(both) >= 2, (len(active), ms(end - start), len(both))
    progress = both[-1][2] - both[0][2]
    assert progress >= 16_000
    assert f"{side}:" in pane(proposal, 1, 1)["text"]
    assert all(other[key] != value for key, value in binding.items())
    crossed = []
    for question in (other["question"], binding["question"]):
        stale = do(
            state,
            "decide",
            "stale",
            choice="once",
            question=question,
            fingerprint=other["fingerprint"],
        )
        assert stale["phase"] == "pending" and stale["records"] == 0
        crossed.append(stale["result"])
    assert not lab.watch.read_events()

    choice = "once" if side == "west" else "deny"
    decision = dict(choice=choice, **binding)
    saved = do(state, "decide", "saved", **decision)
    assert saved["phase"] == ("verified" if choice == "once" else "denied")
    assert saved["choice"] == choice and saved["records"] == 2
    do(state, "run", tab=1, pane=1, text="")
    final = output("alpha", f"{side}-done", 1, 1)
    noisy = pane(final, 1, 1)
    assert noisy["shell"] == shells[1]
    (blocks,) = [
        int(line[7:])
        for line in noisy["text"].splitlines()
        if line.startswith("blocks:")
    ]
    rows = blocks * 256
    volume = noisy["offset"] - initial
    assert volume >= rows * 63 >= 1 << 20

    duplicate = do(state, "decide", "unknown", **decision)
    assert duplicate["records"] == 2
    wrong = do(state, "lookup", "unknown", question=other["question"])
    receipt = do(state, "lookup", "saved", question=binding["question"])
    assert receipt["sha"] == saved["sha"] and receipt["phase"] == saved["phase"]
    audit = do(state, "audit")
    assert audit["detail"] == "confirmed" and audit["records"] == 2
    witness = lab.watch.sample()
    if choice == "once":
        assert witness["events"] == ["create", "modify", "close-write"]
        assert witness["sha256"] == saved["sha"] and witness["bytes"] == 5
    else:
        assert not saved["sha"] and not witness["events"] and witness["bytes"] is None
    assert lab.node.session_doc()["request_count"] == 2  # seed + review
    assert lab.node.proxy.choices == 1
    return dict(
        session=state["session"],
        question=binding["question"],
        choice=choice,
        outcome=saved["phase"],
        records=saved["records"],
        audit=audit["detail"],
        witness=witness,
        foreign_epoch=foreign["result"],
        crossed_decisions=crossed,
        foreign_lookup=wrong["result"],
        duplicate=duplicate["result"],
        lookup=receipt["result"],
        tool_requests=lab.node.proxy.choices,
        active_observations=len(active),
        active_start_ms=ms(lo - min(lo, other["lo"])),
        active_ms=ms(hi - lo),
        simultaneous_ms=ms(end - start),
        distinct=distinct,
        rows=rows,
        pty_bytes=volume,
        simultaneous_pty_bytes=progress,
        command_ms=dict(
            baseline=baseline, review=latency(samples), simultaneous=latency(both)
        ),
    )


def exercise(Lab, stack, STAGE, MODEL, ROOT, OUT, call, do, pane, output):
    # Launch the same probe again so cwd-bound trial constants, loopback ports,
    # runtime sockets, catalogs and Gents homes all belong to separate instances.
    if fd := os.environ.pop("PRESSURE_FD", None):
        with socket.socket(fileno=int(fd)) as link:
            link.settimeout(90)
            return run(Lab(stack), link, "east", call, do, pane, output)

    with TemporaryDirectory(dir=STAGE, prefix="") as directory:
        child = Path(directory)
        (child / "ll").symlink_to(ROOT / "ll", target_is_directory=True)
        (child / "node").mkdir()
        (child / "work").mkdir()
        local, remote = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with local, remote:
            local.settimeout(90)
            cmd = [
                "unshare",
                "-Ucn",
                "--pid",
                "--fork",
                "--mount-proc",
                "--kill-child",
                "--keep-caps",
                "--",
                "sh",
                "-ec",
                'ip link set lo up; exec setpriv --ambient-caps=-all --inh-caps=-all "$@"',
                "isolated",
                sys.executable,
                "-Bu",
                Path(sys.argv[0]).resolve(),
                STAGE,
                MODEL,
                sys.argv[3],
                child,
                "pressure",
            ]
            env = dict(
                os.environ,
                HOME=directory,
                TMPDIR=directory,
                XDG_RUNTIME_DIR=directory,
                PRESSURE_FD=str(remote.fileno()),
            )
            with sp.Popen(cmd, cwd=child, env=env, pass_fds=(remote.fileno(),)) as proc:
                remote.close()
                try:
                    west = run(Lab(stack), local, "west", call, do, pane, output)
                    assert proc.wait(timeout=90) == 0
                finally:
                    if proc.poll() is None:
                        proc.kill()
        east = json.loads((child / "results.json").read_bytes())
        assert west["simultaneous_ms"] == east["simultaneous_ms"] > 0
        distinct = west.pop("distinct")
        assert distinct == east.pop("distinct")
        return dict(distinct=distinct, west=west, east=east)
