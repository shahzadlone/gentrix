"""Raw PTY child used by the two session managers; no shell or network commands."""
import os
import re
import select
import signal
import tty
from pathlib import Path

tty.setraw(0)
home = Path.home()
received = bytearray()
away = False
lost = False


def paint(*_):
    cols, rows = os.get_terminal_size()
    line = f'\r\x1b[2KONLINE {cols}x{rows} 界 e\u0301'
    click = re.search(rb'\x1b\[<0;(\d+);(\d+)M', received)
    if click:
        line += f' CLICK-{int(click[1])}x{int(click[2])}'
    if away:
        line += ' WHILE-AWAY'
    if lost:
        line += ' AFTER-LOSS'
    os.write(1, line.encode())


signal.signal(signal.SIGWINCH, paint)
for i in range(3000):
    os.write(1, f'LOG-{i:04}\r\n'.encode())
os.write(1, b'\x1b[?1000h\x1b[?1006h')
paint()
while True:
    if select.select([0], [], [], 0.05)[0]:
        received.extend(os.read(0, 1024))
        paint()
    if not away and (home / 'signal').exists():
        away = True
        os.write(1, b'\r\n' + b'AWAY\r\n' * 100)
        paint()
        (home / 'done').touch()
    if not lost and (home / 'lost').exists():
        lost = True
        paint()
        (home / 'ack').touch()
