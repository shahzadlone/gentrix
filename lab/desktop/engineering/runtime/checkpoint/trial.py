"""Only stopped, disposable local catalogs. No writes to an open Defra node."""

from pathlib import Path
from shutil import copytree, rmtree
import subprocess as sp

from allocation import stop, lose_reply
from demand import inventory
from uuid import uuid4


def exercise(stage, proc, start, call, do, output):
    root = Path("alpha")  # first space opened; a failure precedes client admission
    current, staged, disk = (
        root / name for name in ("witness", "witness.next", "catalog")
    )
    a = call("alpha")
    state = do(a, "new")
    do(state, "run", tab=2, pane=1, text="retained=648")
    keep = inventory()
    stop(proc)
    copytree(disk, "old")
    old = current.read_bytes()
    proc = start("serve")
    do(a, "select", tab=1)
    stop(proc)
    copytree(disk, "latest")
    latest = current.read_bytes()
    refused = []

    def restore(source):
        # Only the namespace's isolated alpha/catalog tree can be replaced.
        rmtree(disk)
        copytree(source, disk)

    def refuse(case):
        res = sp.run([stage / "runtime", "serve"], capture_output=True, timeout=8)
        assert res.returncode != 0 and not res.stdout and res.stderr, (case, res)
        assert inventory() == keep
        refused.append(case)

    current.unlink()
    refuse("Missing published witness")
    current.write_bytes(old)
    refuse("Catalog ahead, no staged copy")
    staged.write_bytes(old)
    refuse("Catalog ahead, outdated staged copy")
    staged.unlink()
    current.write_bytes(latest)
    restore("old")
    refuse("Only catalog reverted")
    # Negative control: a consistent prior backup has no local evidence of
    # the later selection. Compare against the independent test transcript.
    current.write_bytes(old)
    proc = start("serve")
    rollback = call("alpha")
    assert rollback["active"] == 2 and inventory() == keep
    stop(proc)
    restore("latest")
    current.write_bytes(latest)
    staged.write_bytes(old)
    proc = start("serve")
    assert call("alpha")["active"] == 1
    stop(proc)
    # Terminate exactly between the new catalog save and witness publication.
    next_id = uuid4().hex
    proc = start("serve", "catalog")
    lose_reply(proc, a, "new", dict(allocation=next_id), call)
    exact = staged.read_bytes()
    staged.write_bytes(old)
    refuse("Interrupted update, wrong staged copy")
    staged.write_bytes(exact)
    proc = start("serve")
    confirmed = do(a, "inspect", "present", allocation=next_id)
    assert confirmed["detail"]["slot"] == 2 and confirmed["active"] == 3
    assert not staged.exists() and len(inventory() - keep) == 1
    do(a, "select", tab=2)
    do(a, "run", tab=2, pane=1, text="echo retained-$retained")
    output("alpha", "retained-648", 2, 0)
    assert keep < inventory()
    # A directory occupying the staging filename causes a real write error.
    # No new shell, no automatic reset. The unrelated space still works.
    staged.mkdir()
    intact = inventory()
    try:
        do(a, "new")
    except EOFError:
        pass
    else:
        raise AssertionError("uncommitted allocation acknowledged")
    assert call("alpha")["result"] == "busy" and inventory() == intact
    beta = call("beta")
    do(beta, "run", tab=1, pane=0, text="echo unaffected-$((11*5))")
    output("beta", "unaffected-55")
    stop(proc)
    staged.rmdir()
    start("serve")
    assert call("alpha")["active"] == 2 and inventory() == intact
    return dict(
        refused=refused,
        rollback=dict(expected=1, observed=rollback["active"]),
        promotion="exact staged copy",
        new_shells=len(intact - keep),
        write_error="space fenced",
        sibling="unaffected-55",
        retained=648,
    )
