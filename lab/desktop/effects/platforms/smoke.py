"""Exercise extracted matrix desks, not the input cards or their Linux PTY host.

Run only on a disposable, unlocked desktop with no other windows overlapping
these clients. Use xvfb.sh on Linux. On Windows (100% DPI) and macOS:
  python smoke.py OUT run.json --isolated-desktop --fonts regular.ttf bold.ttf mono.ttf
Use stage.py first. Requires Python 3.11+, Pillow, TRIAL_ELECTRON pointing to
the native executable, java and target GUI runtimes. macOS also needs
pyobjc-framework-Quartz and Screen Recording access. Leave >=1344x900 usable
logical pixels. Focus the client manually if the OS does not grant focus (in
particular AWT). No synthetic input, network, file chooser or screenshot upload.
"""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from threading import Timer
from time import monotonic, sleep

DESKTOP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DESKTOP / 'matrix'))
from package import CLIENTS
from wire import encode

SIZE = (1344, 900)
MINT, BLUE = (65, 229, 140), (118, 183, 255)
LEFT, RIGHT = (204, 52, 135), (37, 176, 222)
# At x=784 the visible side changes when the split moves across the midpoint.
CASES = [('structured', 560), ('images', 448), ('resized', 672), ('restored', 560)]


def command(name, root, profile, fonts):
    path = root / name
    if name in ('gtk', 'tk'):
        return [sys.executable, '-B', path / 'desk.py']
    if name == 'swing':
        return ['java', '-jar', path / 'desk.jar']
    if name == 'electron':
        flags = ['--ozone-platform=x11'] if sys.platform == 'linux' else []
        return [os.getenv('TRIAL_ELECTRON', 'electron'), *flags,
                f'--user-data-dir={profile}', path / 'electron/main.cjs']
    argv = [path / ('desk.exe' if os.name == 'nt' else 'desk')]
    if name == 'imgui':
        if fonts:
            argv.extend(fonts)
        elif sys.platform == 'linux':
            argv.extend(subprocess.check_output(['fc-match', face, '-f', '%{file}'], text=True)
                        for face in ('DejaVu Sans', 'DejaVu Sans:style=Bold', 'DejaVu Sans Mono'))
        else:
            raise ValueError('ImGui needs --fonts regular.ttf bold.ttf mono.ttf')
    return argv


def windows(pid):
    import ctypes as c
    from ctypes import wintypes as w
    from PIL import ImageGrab

    user = c.WinDLL('user32')
    user.GetForegroundWindow.restype = w.HWND
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
    user.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]

    def capture():
        hwnd = user.GetForegroundWindow()
        owner, area, origin = w.DWORD(), w.RECT(), w.POINT()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value != pid or not user.GetClientRect(hwnd, c.byref(area)):
            return None
        if (area.right, area.bottom) != SIZE or not user.ClientToScreen(hwnd, c.byref(origin)):
            return None
        x, y = origin.x, origin.y
        return ImageGrab.grab((x, y, x + area.right, y + area.bottom), all_screens=True)

    return capture


def macos(pid, work):
    import Quartz as q
    from PIL import Image

    png = work / 'capture.png'

    def capture():
        for window in q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly, q.kCGNullWindowID):
            if window[q.kCGWindowOwnerPID] != pid or window[q.kCGWindowLayer] != 0:
                continue
            bounds = window[q.kCGWindowBounds]
            if (bounds['Width'], bounds['Height']) != SIZE:
                continue
            # -x suppresses audio and -o omits shadows; never capture the whole screen.
            subprocess.run(['/usr/sbin/screencapture', '-x', '-o', '-l', str(window[q.kCGWindowNumber]), png],
                           check=True, timeout=5)
            with Image.open(png) as image:
                return image.convert('RGB').resize(SIZE, Image.Resampling.BOX)
        return None

    return capture


def linux(proc):
    # Reuse the matrix focus handshake (including AWT's WM_TAKE_FOCUS proxy).
    sys.path.extend(str(DESKTOP / name) for name in ('integrated', 'next/selection'))
    from desk import Host
    from measure import Surface

    screen = Surface()
    host = Host(screen, proc)

    def capture():
        if host.window is None and not host.locate():
            return None
        return screen.grab(0, 0, *SIZE)

    return capture, screen.conn.close


def packet(index, split):
    fields = [str(1 - index % 2), str(split), 'Gentrix · workspace', CASES[index][0],
              'Builder', 'Reviewer', 'Research', 'Testing']
    for side in ('Left', 'Right'):
        fields.extend([side, *[f'{side} · row {n}' for n in range(10)]])
    fields.extend(['Terminal', *[f'{n} | matrix' for n in range(14)]])
    if index in (0, 3):
        return encode(fields)

    def pixels(color, width):
        # One opaque pixel containing CR/LF and Ctrl-Z catches Windows CRT text mode.
        return b'\r\n\x1a\xff' + bytes((*color, 255)) * (448 * width - 1)

    return encode(fields, pixels(LEFT, split), pixels(RIGHT, 1120 - split))


def visible(image, index, split):
    def near(x, y, rgb):
        pixel = image.getpixel((x, y))
        return all(abs(pixel[i] - c) <= 8 for i, c in enumerate(rgb))

    if not near(1315, 27, BLUE if index % 2 else MINT):
        return False
    if index in (0, 3):
        # Require ink against dark paper in both heading regions, not just the pulse.
        for x in (234, 794):
            low, high = image.crop((x, 70, x + 156, 119)).getextrema()[1]
            if low > 62 or high < 140:
                return False
        return True
    edge = 224 + split
    return all(near(x, y, LEFT if x < edge else RIGHT)
               for x in (234, edge - 6, 784, edge + 6, 1330) for y in (75, 282, 490))


def probe(name, args, result):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        argv = command(name, args.root, work / 'profile', args.fonts)
        with subprocess.Popen(argv, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as proc:
            # An unresponsive reader can block a multi-MiB pipe write on any OS.
            guard = Timer(65, proc.kill)
            guard.start()
            close = None
            try:
                if sys.platform == 'linux':
                    capture, close = linux(proc)
                elif sys.platform == 'darwin':
                    capture = macos(proc.pid, work)
                else:
                    capture = windows(proc.pid)
                for i, (phase, split) in enumerate(CASES):
                    proc.stdin.write(packet(i, split))
                    proc.stdin.flush()
                    deadline = monotonic() + (25 if i == 0 else 10)
                    while True:
                        if proc.poll() is not None:
                            raise RuntimeError(f'{phase}: premature exit {proc.returncode}')
                        image = capture()
                        if image is not None and visible(image, i, split):
                            result['visible'].append(phase)
                            break
                        if monotonic() >= deadline:
                            reason = 'window not acquired' if image is None else 'pixel checks did not match'
                            raise TimeoutError(f'{phase}: {reason}')
                        sleep(0.05)
                proc.stdin.close()
                result['exit'] = proc.wait(timeout=8)
                result['passed'] = result['exit'] == 0
            finally:
                guard.cancel()
                if proc.poll() is None:
                    proc.kill()
                if close:
                    close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('root', type=Path, nargs='?')
    parser.add_argument('out', type=Path, nargs='?')
    parser.add_argument('--packets', action='store_true', help='emit binary input for wire.rs; no GUI')
    parser.add_argument('--clients', nargs='+', default=CLIENTS, choices=CLIENTS)
    parser.add_argument('--fonts', nargs=3, type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument('--isolated-desktop', action='store_true')
    args = parser.parse_args()
    if args.packets:
        if sys.stdout.isatty():
            parser.error('pipe --packets to the wire reader (use cmd.exe or a byte-preserving shell)')
        for i, (_, split) in enumerate(CASES):
            sys.stdout.buffer.write(packet(i, split))
        return 0
    if not args.root or not args.out:
        parser.error('provide the staged root and a new JSON path')
    if sys.platform == 'linux':
        if not os.getenv('DISPLAY') or os.environ['DISPLAY'] != os.getenv('GENTRIX_PRIVATE_DISPLAY'):
            parser.error('use xvfb.sh on Linux')
    elif sys.platform not in ('win32', 'darwin') or not args.isolated_desktop:
        parser.error('use --isolated-desktop in a dedicated Windows or macOS session')
    args.root = args.root.resolve(strict=True)
    results = {'system': platform.system(), 'machine': platform.machine(), 'clients': {}}
    with args.out.open('x', encoding='utf-8') as out:
        for name in args.clients:
            result = results['clients'][name] = {'visible': [], 'passed': False}
            try:
                probe(name, args, result)
            except (OSError, ImportError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                result['error'] = str(exc)
            print(name, result, flush=True)
        json.dump(results, out, indent=2)
        out.write('\n')
    return int(not all(item['passed'] for item in results['clients'].values()))


if __name__ == '__main__':
    sys.exit(main())
