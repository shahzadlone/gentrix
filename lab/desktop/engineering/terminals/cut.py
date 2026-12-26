"""Synthetic, self-contained desktop cut. Redirect stdout to the test VT, not a console."""
import sys


def workload() -> bytes:
    log = b''.join(f'\x1b[36mCC\x1b[0m src/unit_{i:04}.c\r\n'.encode() for i in range(512))
    progress = b''.join(f'\r\x1b[2Klink {i:3}%'.encode() for i in range(101))
    return (log + progress + b'\r\n\x1b[?1049h\x1b[2J\x1b[H'
            b' 1   source.c\x1b[3;1H 2   return 0;\x1b[3;13H1\x1b[?1049l'
            b'\x1b[2J\x1b[H\x1b[1;32mGENTRIX CUT OK\x1b[0m\r\n'
            b'512 units  /  linked 100%\r\n'
            + 'wide: 界  combining: e\u0301\r\n'.encode() + b'$ ')


if __name__ == '__main__':
    if sys.stdout.isatty():
        raise SystemExit('Pipe to a test terminal parser or redirect to a file.')
    sys.stdout.buffer.write(workload())
