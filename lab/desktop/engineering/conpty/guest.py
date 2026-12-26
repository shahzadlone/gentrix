"""Provision a named, disposable WSL distro without using the user's default distro."""

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from uuid import uuid4
from probe import SH_JOB

ARCHIVE = "https://dl-cdn.alpinelinux.org/alpine/v3.22/releases/x86_64/alpine-minirootfs-3.22.2-x86_64.tar.gz"
DIGEST = "412454ed98025ad9cd910d13f3d448b184e81502baa83180e89f98d0f13674be"
CONFIG = (
    b"[automount]\nenabled=false\n[interop]\nenabled=false\nappendWindowsPath=false\n"
)


def prepare(blob, root):
    if hashlib.sha256(blob).hexdigest() != DIGEST:
        raise ValueError("Unexpected distribution")
    with (
        tarfile.open(mode="r:gz", fileobj=io.BytesIO(blob)) as src,
        tarfile.open(root, "w") as dest,
    ):
        for m in src:
            dest.addfile(m, src.extractfile(m) if m.isfile() else None)
        item = tarfile.TarInfo("./etc/wsl.conf")
        item.size = len(CONFIG)
        dest.addfile(item, io.BytesIO(CONFIG))
        # Keep shell source and quotes out of the Windows command-line parser.
        code = SH_JOB.encode()
        command = tarfile.TarInfo("./usr/local/bin/gentrix-trial")
        command.size = len(code)
        dest.addfile(command, io.BytesIO(code))


def main(version, receipt):
    if (
        sys.platform != "win32"
        or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.getenv("GITHUB_ACTIONS") != "true"
    ):
        raise ValueError("Only on an isolated hosted Windows runner")
    if version not in ("1", "2"):
        raise ValueError(version)
    name = "GentrixTrial" + uuid4().hex
    exe = Path(os.environ["SystemRoot"]) / "System32/wsl.exe"
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        root = folder / "guest.tar"
        receipt["stage"] = "download"
        with urlopen(ARCHIVE, timeout=30) as response:
            prepare(response.read(), root)
        receipt["stage"] = "import"
        registered = sp.run(
            [exe, "--import", name, folder / "alpine", root, "--version", version],
            capture_output=True,
            timeout=90,
        )
        if registered.returncode:
            from probe import unavailable

            receipt["reason"] = (
                unavailable(registered.stdout + registered.stderr) or "import_failed"
            )
            return 1
        try:
            receipt["stage"] = "pty"
            proc = sp.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-B",
                    Path(__file__).with_name("probe.py"),
                    "worker",
                    "wsl",
                ],
                env={**os.environ, "GENTRIX_TRIAL_WSL": name},
                capture_output=True,
                timeout=60,
                check=True,
            )
            receipt["exchange"] = json.loads(proc.stdout)
        finally:
            # Only unregister our own successful import. Never terminate another distro.
            receipt["removed"] = (
                sp.run(
                    [exe, "--unregister", name], capture_output=True, timeout=45
                ).returncode
                == 0
            )
        if receipt["exchange"]["status"] != "passed" or not receipt["removed"]:
            return 1
        receipt["stage"] = "pass"
        return 0


if __name__ == "__main__":
    result = {"version": sys.argv[1], "stage": "prepare"}
    try:
        sys.exit(main(sys.argv[1], result))
    finally:
        print(
            "::notice title=Gentrix guest::" + json.dumps(result, separators=(",", ":"))
        )
