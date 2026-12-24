"""Fresh private Bay registries. No inherited host configuration or terminal."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from time import monotonic

BAY = Path(os.environ["TRIAL_BAY"]).resolve(strict=True)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def ms(start):
    return round(1000 * (monotonic() - start), 1)


class Node:
    def __init__(self, root, **options):
        self.root = root
        root.mkdir(mode=0o700)
        self.env = {
            "binary": str(BAY),
            "HOME": str(root),
            "BAY_HOME": str(root / "b"),
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "TERM": "xterm-256color",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            **options,
        }
        for key, name in (("TMPDIR", "tmp"), ("XDG_RUNTIME_DIR", "run")):
            (root / name).mkdir(mode=0o700)
            self.env[key] = str(root / name)
        self.owner = self.cli("init")
        assert self.owner == self.cli("owner")

    def cli(self, *args, reject=None):
        result = subprocess.run(
            [BAY, *args],
            check=False,
            cwd=self.root,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if reject is not None:
            assert result.returncode == 1 and reject in result.stderr, (
                args[:2],
                result,
            )
            return result.returncode
        if result.returncode:
            raise RuntimeError((args[:2], result.returncode, result.stderr[-800:]))
        return result.stdout.strip()

    def data(self, *args):
        return json.loads(self.cli(*args))

    def status(self, name):
        return self.data("status", name, "--json")
