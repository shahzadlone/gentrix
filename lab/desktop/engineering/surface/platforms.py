"""Run the same viewport on a Windows ConPTY or Unix PTY, not a redirected pipe."""

import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "conpty"))
from probe import INITIAL, RESIZED, Output, posix_terminal

JOB = """
import os, sys
assert sys.stdin.isatty() and sys.stdout.isatty()
def witness(prefix):
    w, h = os.get_terminal_size()
    print(prefix + str(w) + 'x' + str(h) + ';', flush=True)
witness('SIZE:')
assert input() == 'resume'
witness('BACK:')
assert input() == 'close'
"""


def trial():
    if os.name == "nt":
        from win32 import contain_worker, terminal

        contain_worker()
    else:
        terminal = posix_terminal
    with terminal([sys.executable, "-I", "-S", "-c", JOB], *INITIAL) as (
        fd,
        writer,
        wait,
        resize,
    ):
        output = Output(fd)

        def read(label, dims):
            pattern = re.compile(b"%s:%dx%d;" % (label, *dims))
            return (
                pattern.search(output.until(pattern, wait, "PTY dimensions"))
                .group()
                .decode()
            )

        first = read(b"SIZE", INITIAL)
        os.write(writer, b"resu")
        output.until(re.compile(b"resu"), wait, "draft")
        resize(*RESIZED)
        os.write(writer, b"me\r")
        second = read(b"BACK", RESIZED)
        os.write(writer, b"close\r")
        assert wait(5000) == 0
    # Exercise the actual portable executable. Keep synthetic Unicode and wrap
    # tests separate from the ASCII PTY measurements above.
    with tempfile.TemporaryDirectory() as folder:
        exe = Path(folder) / ("view.exe" if os.name == "nt" else "view")
        sp.run(
            ["rustc", "--edition", "2024", "-O", HERE / "viewport.rs", "-o", exe],
            check=True,
        )
        lines = [first, "found 界 e\u0301", *map(str, range(14)), "found 🧭", second]
        request = "\n".join(
            [
                f"load 0 {len(lines)}",
                *lines,
                "load 1 1",
                "peer",
                "page 0 -1",
                "append 0 received",
                "find 0 found",
                "find 0 found",
                "find 0 found",
                "find 0 missing",
                "page 0 1",
                "find 1 peer",
                "find 0 界",
                "find 0 é",
                "find 0 e\u0301",
                "load 0 4096",
                *map(str, range(4096)),
                "find 0 0",
                "find 0 4095",
                "append 0 tail",
                "page 0 1",
                "",
            ]
        )
        output = (
            sp.check_output([exe], input=request.encode(), timeout=5)
            .decode()
            .splitlines()
        )
        blocks = [output[i : i + 11] for i in range(0, len(output), 11)]
        assert len(blocks) == 18 and blocks[0][-1] == second and blocks[2][1] == first
        assert blocks[2][1:] == blocks[3][1:]
        assert [b[0].split("line ")[1] for b in blocks[4:7]] == ["17", "2", "17"]
        assert blocks[7][0].endswith("No match") and blocks[7][1:] == blocks[6][1:]
        assert blocks[8][-1] == "received" and blocks[9][1] == "peer"
        assert blocks[10][2] == lines[1] and blocks[11][0].endswith("No match")
        assert blocks[12][0].endswith("line 2") and blocks[15][-1] == "4095"
        assert blocks[16][-1] == "4095" and blocks[17][-1] == "tail"
    print(
        "Live PTY: draft, resize and submit. Rust: 18 updates, two panes, Unicode, literal search, wrap, misses and bounded history."
    )


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("assertions required")
    trial()
