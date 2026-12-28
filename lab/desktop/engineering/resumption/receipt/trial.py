"""Cut after observable boundaries, not after a fixed sleep."""

from pathlib import Path
import json, os, sys, subprocess as sp
from appliance import appliance, TARGET


def run(root, mode):
    with appliance(root, mode) as host:
        call = host.ask
        assert call("audit")["count"] == 0
        if mode == "full":
            failure = call("send", note="Cannot fit", **host.grant())
            assert failure == {"result": "unknown", "errno": 28}, failure
            return failure
        timings = []
        for n in range(8):
            data = host.grant()
            r = call("send", note=f"Before {n}", **data)
            assert r["result"] == "saved" and r["seq"] == n + 1
            timings.append([r["commit_us"], r["fenced_us"]])
        previous = call("audit")["notes"]
        phases = (
            ["before"]
            + (["staged"] if mode == "file" else [])
            + ["visible", "durable", "ack"]
        )
        cuts = []
        for phase in phases:
            other = host.grant("tablet")
            offer = host.grant()
            text = "峰 · café\n" + phase
            ret = call("send", note=text, cut=phase, **offer)
            if phase == "ack":
                assert ret["result"] == "saved"
                host.stop()
            else:
                assert ret["result"] == "interrupted"
            host.start()
            assert (
                call("status")["result"]
                == call("status", "tablet")["result"]
                == "reader"
            )
            assert (
                call("send", "tablet", note="Old offer", **other)["result"] == "denied"
            )
            receipt = call("receipt", id=offer["id"])
            found = receipt["result"] == "saved"
            if phase != "visible":
                assert found == (phase in ("durable", "ack")), (phase, receipt)
            notes = call("audit")["notes"]
            assert notes[: len(previous)] == previous and len(notes) == len(
                previous
            ) + int(found)
            if found:
                assert receipt["seq"] == len(notes) and notes[-1] == dict(
                    id=offer["id"],
                    device="phone",
                    target=TARGET,
                    text=text,
                    seq=len(notes),
                )
            else:
                assert receipt == {"result": "unknown"}
            # The controller deliberately replays to test the recipient, never the UI.
            assert call("send", note=text, **offer) == (
                receipt if found else {"result": "denied"}
            )
            assert call("send", note="Edited", **offer)["result"] == (
                "conflict" if found else "denied"
            )
            assert call("receipt", "tablet", id=offer["id"])["result"] == "unknown"
            assert call("audit")["notes"] == notes
            cuts.append(
                dict(boundary=phase, result=receipt["result"], total=len(notes))
            )
            previous = notes
        # The steady-state controls address the same dispatcher as the VM tests.
        assert (
            call("offer", ms=0)["result"] == "offered"
            and call("status")["result"] == "reader"
        )
        a = host.grant()
        b = host.grant("tablet")
        for invalid in [
            dict(device="tablet"),
            dict(target="home/other"),
            dict(proof="unrelated"),
            dict(note=" "),
            dict(note="界" * 214),
        ]:
            args = dict(a, note="Local") | invalid
            assert call("send", **args)["result"] == "denied"
        assert call("send", note="Local", **a)["result"] == "saved"
        assert call("send", "tablet", note="Stale", **b)["result"] == "denied"
        w = host.grant()
        call("withdraw")
        assert call("send", note="Withdrawn", **w)["result"] == "denied"
        assert call("audit")["count"] == len(previous) + 1
        return dict(
            cuts=cuts,
            boot_ms=host.boots,
            writes_us=timings,
            initial=8,
            final=len(previous) + 1,
        )


if __name__ == "__main__":
    assert __debug__ and os.getuid()
    out = Path(sys.argv[1])
    out.mkdir(mode=0o700)
    data = {
        "qemu": sp.check_output(
            [os.environ["Q"] + "/bin/qemu-system-x86_64", "-version"],
            env={"LD_LIBRARY_PATH": os.environ["Q"] + "/lib"},
            text=True,
        ).splitlines()[0]
    }
    for mode in ("file", "defra", "full"):
        data[mode] = run(out, mode)
        print(mode, data[mode], flush=True)
    (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")
