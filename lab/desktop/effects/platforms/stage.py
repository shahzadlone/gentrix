"""Build native matrix adapters in a new external directory. Python 3.11+.

On a Windows x64 or Apple silicon development machine, from this directory:
  python stage.py OUT [--clients qt imgui ...]
  python smoke.py OUT run.json --isolated-desktop --fonts regular.ttf bold.ttf mono.ttf

Use the locked Rust toolchain dependencies, JDK 21, CMake, a C++20 compiler,
Qt 6 Widgets + GLFW (CMAKE_PREFIX_PATH), IMGUI_ROOT at the matrix revision,
and the target runtimes in matrix/ports. Windows: use a VS developer prompt
with SDK fxc.exe. macOS: Xcode and Metal tools. No CI, deploy or signing step;
leave runtime DLLs/plugins, Python modules and Electron on their native paths.
"""

import argparse
import os
from pathlib import Path
from shutil import copy2, copytree
from subprocess import CalledProcessError, check_call
import sys

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parents[1]
MATRIX = DESKTOP / 'matrix'
sys.path.insert(0, str(MATRIX))
from package import CLIENTS


def stage(name, out):
    dest = out / name
    work = out / 'build' / name
    dest.mkdir()
    if name in ('gtk', 'tk'):
        copy2(MATRIX / f'{name}_desk.py', dest / 'desk.py')
        copy2(MATRIX / 'wire.py', dest)
    elif name == 'electron':
        copytree(MATRIX / 'electron', dest / 'electron')
    elif name == 'swing':
        check_call(['javac', '--release', '21', '-encoding', 'UTF-8', '-d', work, MATRIX / 'Desk.java'])
        check_call(['jar', '--create', '--file', dest / 'desk.jar', '--main-class', 'Desk', '-C', work, '.'])
    elif name in ('imgui', 'qt'):
        check_call(['cmake', '-S', HERE, '-B', work, '-DCMAKE_BUILD_TYPE=Release', f'-DCLIENT={name}'])
        check_call(['cmake', '--build', work, '--config', 'Release', '--parallel', '1'])
        check_call(['cmake', '--install', work, '--config', 'Release', '--prefix', out])
    else:
        root = DESKTOP if name in ('rune', 'gpui') else DESKTOP / 'wide'
        env = os.environ.copy()
        if name in ('freya', 'vizia') and (archive := env.get(f'{name.upper()}_SKIA')):
            env['SKIA_BINARIES_URL'] = archive
        check_call(['cargo', 'build', '--locked', '--release', '--jobs', '1', '--manifest-path',
                    root / name / 'Cargo.toml', '--target-dir', work, '--bin', 'desk'], env=env)
        copy2(work / 'release' / ('desk.exe' if os.name == 'nt' else 'desk'), dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('out', type=Path)
    parser.add_argument('--clients', nargs='+', choices=CLIENTS, default=CLIENTS)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir()
    failed = []
    for name in args.clients:
        try:
            stage(name, out)
        except (OSError, CalledProcessError) as error:
            print(f'{name}: {error}', file=sys.stderr)
            failed.append(name)
    if failed:
        sys.exit('Failed: ' + ', '.join(failed))
