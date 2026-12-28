"""A keeper child. The only writer of the fixture, Vim output and final edit."""
import os
import struct
import subprocess
import tty


def send(data):
    view = memoryview(data)
    while view:
        view = view[os.write(1, view):]


if __name__ == '__main__':
    assert os.isatty(0) and os.tcgetpgrp(0) == os.getpgrp()
    tty.setraw(0)
    with open('chunks', 'rb') as chunks:
        send(b'\x1bcREADY')
        while True:
            key = os.read(0, 1)
            if key == b'.':
                n, = struct.unpack('!I', chunks.read(4))
                send(chunks.read(n))
            elif key == b'V':
                subprocess.run(['vim', '-Nu', 'NONE', '-i', 'NONE', '-n', '-X', '-N',
                    '--cmd', 'set laststatus=2 statusline=SIZE-%{&columns}x%{&lines}-END',
                    '-c', "autocmd VimResized * call writefile([printf('%dx%d', &columns, &lines)], 'sizes', 'a')",
                    'notes'], check=True)
                send(b'\x1b]2;EXITED\x07')
            elif key == b'q':
                assert chunks.read(1) == b''
                break
            else:
                raise RuntimeError(key)
