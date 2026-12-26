"""Bounded foreground PTY job. Raw mode makes each octet accountable."""

import os
import select
import sys
import time
import tty

BATCH = 32


def rows(index, first, count):
    return b''.join(b'job %02d  row %09d  abcdefghijklmnopqrstuvwxyz01234\r\n' % (index, i)
                    for i in range(first, first + count))


def emit(data):
    view = memoryview(data)
    while view:
        view = view[os.write(1, view):]


def run(index):
    tty.setraw(0)
    emit(b'armed\r\n')
    deadline = time.monotonic() + 90
    interval = 1 / 60 if index == 1 else .003
    while time.monotonic() < deadline:
        if not select.select([0], [], [], 90)[0]:
            break
        assert os.read(0, 1) == b'g'
        n = 0
        while time.monotonic() < deadline:
            assert os.getpid() == os.tcgetpgrp(1)
            emit(rows(index, n, BATCH))
            n += BATCH
            if select.select([0], [], [], interval)[0]:
                assert os.read(0, 1) == b'p'
                emit(b'paused %09d\r\n' % n)
                break


if __name__ == '__main__':
    run(int(sys.argv[1]))
