"""Pin the keeper incarnation once. A lost response is never an input retry."""

import os
import subprocess as sp
from pathlib import Path
from time import monotonic, sleep


class Shells:
    def __init__(self, directory, executable, epoch):
        self.directory = Path(directory).resolve()
        self.prefix = [str(Path(executable).resolve()), "-d", str(self.directory)]
        self.epoch = epoch

    @classmethod
    def start(cls, directory, executable, count, project):
        directory.mkdir(mode=0o700)
        shells = cls(directory, executable, None)
        status, shells.epoch, total = shells.request(
            "start", count, Path(project).resolve()
        ).split()
        if status != "ready" or int(total) != count:
            raise ValueError("unexpected keeper admission")
        return shells

    def request(self, *args, data=b""):
        argv = [*self.prefix, *map(str, args)]
        if self.epoch is not None:
            argv.append(self.epoch)
        return sp.check_output(
            argv, input=data, timeout=10, env={"PATH": os.defpath}
        ).decode()

    def wait_for(self, index, needle):
        deadline = monotonic() + 4
        while True:
            rows = self.request("capture", index)
            if needle in rows:
                return rows
            if monotonic() > deadline:
                raise TimeoutError(f"pane {index} did not present expected text")
            sleep(0.015)
