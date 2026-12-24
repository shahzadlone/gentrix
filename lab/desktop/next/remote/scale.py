"""Separate from the Bay adapter's 8 MiB envelope: stream a larger host artifact."""

import hashlib
import json
import random
import sys
import tempfile
from pathlib import Path

from transfer import transfer
from wire import BLOCK, network


def main(out):
    if not __debug__:
        raise RuntimeError("assertions required")
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        path = root / "artifact"
        generator = random.Random(314)
        digest = hashlib.sha256()
        with path.open("xb") as stream:
            for _ in range(64):
                chunk = generator.randbytes(BLOCK)
                digest.update(chunk)
                stream.write(chunk)
        revision = digest.hexdigest()
        with network(path, revision) as connect:
            result = transfer(connect, revision, root, print, path.stat().st_size)
            result["sha256"] = revision
    (out / "scale.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
