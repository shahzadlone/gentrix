"""A bounded foreground PTY job. The counter measures printed rows, not paint requests."""

import os
import time

pid = os.getpid()
start = time.monotonic()
seq = 0
while time.monotonic() - start < 240:
    if os.tcgetpgrp(1) != os.getpgrp() or os.getpgrp() != pid:
        raise RuntimeError('no longer foreground')
    rows = b''.join(b'job %08d row %09d  abcdefghijklmnopqrstuvwxyz\n' % (pid, i)
                    for i in range(seq + 1, seq + 65))
    view = memoryview(rows)
    while view:
        view = view[os.write(1, view):]
    seq += 64
    time.sleep(0.01)
