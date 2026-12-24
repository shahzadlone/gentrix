"""A local receiver keeps only complete verified blocks and publishes without replacement."""

import hashlib
import os
from time import monotonic

from wire import BLOCK, SIZE


def transfer(connect, revision, directory, progress, size=SIZE):
    partial = directory / "download.part"
    output = directory / "download"
    started = monotonic()
    trace = []

    def run(connection):
        # Reopen on every attempt; the staged length, not a UI counter, owns the cursor.
        with partial.open("ab") as stream:
            while (offset := stream.tell()) < size:
                length = min(BLOCK, size - offset)
                connection.send("export", offset=offset, length=length)
                reply, block = connection.receive()
                assert reply["status"] == "block" and reply["offset"] == offset
                assert reply["size"] == length
                event = {"offset": offset, "bytes": len(block)}
                trace.append(event)
                if len(block) != length:
                    event["status"] = "interrupted"
                    return event["status"]
                if hashlib.sha256(block).hexdigest() != reply["sha256"]:
                    event["status"] = "corrupt"
                    return event["status"]
                stream.write(block)
                event["status"] = "verified"
                progress(
                    f"Receiving   /   {offset + length:,} of {size:,} bytes verified"
                )
        with partial.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != revision:
                raise ValueError("complete object does not match pinned digest")
        partial.chmod(0o400)
        os.link(partial, output)
        partial.unlink()
        return "published"

    with connect("export", "drop", allowance=size) as conn:
        conn.send("export", offset=0, length=BLOCK + 1)
        quota = conn.expect("quota")
        conn.send("export", offset=size, length=1)
        bounds = conn.expect("range")
        assert run(conn) == "interrupted" and not output.exists()
        resume = partial.stat().st_size
        assert resume == 2 * BLOCK
    progress(f"Interrupted   /   {resume:,} bytes kept locally   /   export paused")
    with connect() as conn:
        conn.send("export", offset=resume, length=BLOCK)
        revoked = conn.expect("denied")
    # This grant covers the remaining bytes plus one rejected block, not a whole replay.
    with connect("export", "corrupt", allowance=size - resume + BLOCK) as conn:
        assert (
            run(conn) == "corrupt"
            and partial.stat().st_size == resume
            and not output.exists()
        )
        progress(
            "Integrity mismatch   /   block rejected   /   retrying the same revision"
        )
        status = run(conn)
        conn.send("export", offset=0, length=1)
        exhausted = conn.expect("quota")
    assert output.stat().st_size == size and not partial.exists()
    assert sum(t["bytes"] for t in trace if t["status"] == "verified") == size
    progress(
        f"Saved locally   /   SHA-256 verified   /   {size:,} bytes   /   read only"
    )
    return {
        "ms": round(1000 * (monotonic() - started), 1),
        "oversize": quota["status"],
        "allowance_exhausted": exhausted["status"],
        "published_bytes": size,
        "out_of_range": bounds["status"],
        "new_connection": revoked["status"],
        "resume_bytes": resume,
        "status": status,
        "received_bytes": sum(t["bytes"] for t in trace),
        "blocks": trace,
    }
