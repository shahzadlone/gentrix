"""Real Linux controlling PTY; the child, not the emulator, emits the next write."""

import errno
from hashlib import sha256
import os
from pathlib import Path
import select
import subprocess
import termios
from time import monotonic


SIZES = [(120, 40), (37, 19), (80, 24), (23, 17)]
ENTER, LEAVE = b'\x1b[?1049h', b'\x1b[?1049l'


def child(name, record, notify):
    termios.tcsetwinsize(1, SIZES[0][::-1])
    os.write(1, record)
    if name == 'vim':
        command = ['vim', '-Nu', 'NONE', '-i', 'NONE', '-n', '-X', '-N',
                   '--cmd', 'set laststatus=2 statusline=SIZE-%{&columns}x%{&lines}-END',
                   '-c', "autocmd VimResized * call writefile([printf('%dx%d', &columns, &lines)], 'sizes', 'a')",
                   'notes']
    else:
        command = ['less', '-PREAD-%lb-END', 'notes']
    rc = subprocess.call(command)
    # Wait at the producer, so we can inspect the complete return frame before
    # the actual next PTY byte. No injected positioning, redraw or line break.
    if rc == 0 and os.read(notify, 1) == b'1':
        os.write(1, b'!')
    os._exit(rc)


def live(name, screen):
    Path('notes').write_text(''.join(f'LINE-{n:03}\n' for n in range(1, 240)))
    record = b'\n'.join([f'{n:03} Café 界 𝕏'.encode() for n in range(96)] + [
        b'run-2049:compile.assemble.package.verify.publish.complete' if name == 'vim'
        else ('stage:é界𝕏:' + 'a' * 64 + ':ready').encode()])
    read_fd, write_fd = os.pipe()
    pid, fd = os.forkpty()
    if not pid:
        os.close(write_fd)
        try:
            child(name, record, read_fd)
        finally:
            os._exit(127)
    os.close(read_fd)
    tape = bytearray()
    frames = []

    def receive():
        if not select.select([fd], [], [], max(0, deadline - monotonic()))[0]:
            raise TimeoutError((name, tape[-200:]))
        try:
            chunk = os.read(fd, 16384)
        except OSError as e:
            if e.errno != errno.EIO:
                raise
            return False
        tape.extend(chunk)
        screen.feed(chunk)
        return bool(chunk)

    try:
        with screen:
            for index, (width, height) in enumerate(SIZES):
                if index:
                    # Both operations are immediate, before reading any reply.
                    screen.resize(width, height)
                    termios.tcsetwinsize(fd, (height, width))
                expected = (f'SIZE-{width}x{height}-END' if name == 'vim' else f'READ-{height-1}-END')
                deadline = monotonic() + 5
                start = len(tape)
                while expected.encode() not in tape[start:]:
                    assert receive(), tape[-200:]
                assert termios.tcgetwinsize(fd) == (height, width)
                rows = screen.rows()
                text = screen.frame(True)
                assert b'LINE-001' in text and expected.encode() in text and not screen.state()['history']
                assert expected in rows[height - (2 if name == 'vim' else 1)], rows
                # Vim can show a startup message initially. On each WINCH,
                # both programs must paint the last newly visible file line.
                if index:
                    last = height - (2 if name == 'vim' else 1)
                    assert rows[last - 1] == f'LINE-{last:03}', rows
                frames.append(dict(size=[width, height], status=expected, first=rows[0]))
            if name == 'vim':
                assert Path('sizes').read_text().splitlines() == [f'{w}x{h}' for w, h in SIZES[1:]]
            os.write(fd, b':qa!\r' if name == 'vim' else b'q')
            deadline = monotonic() + 5
            while LEAVE not in tape:
                assert receive(), tape[-200:]
            assert tape.count(ENTER) == tape.count(LEAVE) == 1
            before = screen.frame()
            state = screen.state()
            rows_before = screen.rows()[-3:]
            os.write(write_fd, b'1')
            while receive():
                pass
            assert tape.endswith(b'!')
            after = screen.frame()
            rows_after = screen.rows()[-3:]
            screen.resize(120, 40)
            wide = screen.frame()
    finally:
        os.close(write_fd)
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    assert status == 0, (name, status)
    return dict(frames=frames, status=status, **state, text_restored=before == record,
                appended=after == record + b'!', widened=wide == record + b'!',
                record=record.split(b'\n')[-1].decode(), physical_before=rows_before,
                physical_after=rows_after, tape_bytes=len(tape), tape_sha256=sha256(tape).hexdigest(),
                initial_bytes=len(record), output_after_leave=tape.split(LEAVE)[1].hex())
