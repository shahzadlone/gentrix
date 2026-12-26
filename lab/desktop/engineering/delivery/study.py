"""Private release feed, interrupted installers and fresh GUI launches on Linux."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from zipfile import ZipFile

from PIL import ImageChops
from install import TARGET

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parents[1]
sys.path[:0] = [str(DESKTOP / 'effects/platforms'), str(DESKTOP / 'composition/ports')]
import smoke
import native
from package import CLIENTS, digests


def variant(src, dest):
    # Only our own equal-width workspace caption changes, never a dependency.
    # Some optimized builds materialize the first eight bytes separately.
    old, new = b'Ridgelin', b'Northsid'
    changed = 0
    for path in src.rglob('*'):
        if not path.is_file():
            continue
        out = dest / path.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == '.jar':
            with ZipFile(path) as source, ZipFile(out, 'x') as target:
                for member in source.infolist():
                    data = source.read(member)
                    changed += data.count(old)
                    target.writestr(member, data.replace(old, new))
        else:
            shutil.copyfile(path, out)
            with out.open('r+b') as f:
                import mmap
                with mmap.mmap(f.fileno(), 0) as image:
                    pos = image.find(old)
                    if pos >= 0:
                        if image.find(old, pos + 1) >= 0:
                            raise ValueError('ambiguous caption')
                        image[pos:pos + len(new)] = new
                        changed += 1
    if changed != 1:
        raise ValueError(f'{src.name}: expected a single workspace label, got {changed}')


def sign(feed, key, name, sequence, files, target=TARGET):
    meta = {'client': name, 'target': target, 'sequence': sequence, 'files': files}
    manifest = feed / 'manifest.json'
    manifest.write_text(json.dumps(meta, sort_keys=True))
    sp.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', key,
            '-in', manifest, '-out', feed / 'signature'], check=True)


def launch(active, name):
    # The driver uses the same four screen predicates as the native console gate.
    with TemporaryDirectory() as d:
        work = Path(d)
        argv = smoke.command(name, active, work / 'profile', None)
        with sp.Popen(argv, cwd=work, stdin=sp.PIPE, stdout=sp.DEVNULL) as proc:
            capture, close = smoke.linux(proc)
            try:
                for i, (phase, split) in enumerate(smoke.CASES):
                    proc.stdin.write(smoke.packet(i, split))
                    proc.stdin.flush()
                    deadline = monotonic() + (25 if not i else 10)
                    while True:
                        image = capture()
                        if image is not None and smoke.visible(image, i, split):
                            break
                        if proc.poll() is not None or monotonic() >= deadline:
                            raise RuntimeError((name, phase, proc.poll()))
                        sleep(.04)
                rail = image.crop((10, 137, 216, 196))
                proc.stdin.close()
                if proc.wait(timeout=8):
                    raise RuntimeError((name, proc.returncode))
                return rail
            finally:
                close()
                if proc.poll() is None:
                    proc.kill()


def experiment(work, source, name):
    print(name, flush=True)
    root, a, b = work / 'install', work / 'original', work / 'update'
    for directory in (root, a, b):
        directory.mkdir()
    key = work / 'ephemeral.pem'
    sp.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', key], check=True)
    sp.run(['openssl', 'pkey', '-in', key, '-pubout', '-out', root / 'public.pem'], check=True)
    a.joinpath('files').symlink_to(source / name)
    variant(source / name, b / 'files')
    metadata = json.loads((source / f'{name}.json').read_bytes())
    original, update = metadata['digests'], digests(b / 'files')
    if original == update or digests(source / name) != original:
        raise ValueError('unexpected matrix files')
    sign(a, key, name, 1, original)
    sign(b, key, name, 2, update)
    active = root / 'current'
    steps, rails = [], []

    def step(feed, expected, *, kill='', reject='', smoke_test=False):
        cmd = [sys.executable, HERE / 'install.py', root, name, feed, kill]
        start = monotonic()
        proc = sp.run(cmd, capture_output=True, timeout=30)
        elapsed = round(1000 * (monotonic() - start), 1)
        status = -signal.SIGKILL if kill else int(bool(reject))
        if proc.returncode != status or (reject and proc.stderr.splitlines()[-1:] != [reject.encode()]):
            raise RuntimeError((proc.returncode, proc.stderr))
        if json.loads((active / 'manifest.json').read_bytes())['sequence'] != expected:
            raise ValueError('wrong active version')
        if digests(active / name) != (update if expected == 2 else original):
            raise ValueError('wrong installed bytes')
        row = {'active': expected, 'ms': elapsed, 'outcome': kill or reject or 'installed'}
        if smoke_test:
            rail = launch(active, name)
            delta = ImageChops.difference(rails[0], rail).convert('L') if rails else None
            row['rail_sha256'] = hashlib.sha256(rail.tobytes()).hexdigest()
            row['changed_pixels'] = sum(delta.histogram()[1:]) if delta else 0
            if (expected == 2 and row['changed_pixels'] < 80) or (expected != 2 and rails and rail != rails[0]):
                raise RuntimeError((name, expected, row))
            rails.append(rail)
        steps.append(row)

    step(a, 1, smoke_test=True)
    shutil.copyfile(a / 'signature', b / 'signature')
    step(b, 1, reject='signature')
    sign(b, key, name, 2, update, target='other-platform')
    step(b, 1, reject='target')
    sign(b, key, name, 2, update)
    payload = b / 'files' / next(iter(update))
    with payload.open('r+b', buffering=0) as f:
        first = f.read(1)
        f.seek(0)
        f.write(bytes([first[0] ^ 1]))
        step(b, 1, reject='payload')
        f.seek(0)
        f.write(first)
    step(b, 1, kill='partial', smoke_test=True)
    step(b, 1, kill='prepared', smoke_test=True)
    step(b, 2, smoke_test=True)
    step(a, 2, reject='sequence')
    sign(a, key, name, 3, original)
    key.unlink()
    step(a, 3, kill='published', smoke_test=True)
    step(b, 3, reject='sequence')
    return {'steps': steps, 'original': original, 'update': update,
            'bytes': metadata['bytes'], 'direct': metadata.get('direct_libraries', [])}


def main():
    if os.environ.get('DISPLAY') != ':836' or os.environ.get('GENTRIX_PRIVATE_DISPLAY') != ':836':
        sys.exit('Use replay.sh')
    src, out = map(Path, sys.argv[1:])
    ports = [p.read_text().strip() for p in Path('/sys/class/drm').glob('card*-*/status')
             if 'Writeback' not in p.parent.name]
    result = {'inventory': native.inventory(), 'connected': ports.count('connected'),
              'drm_outputs': len(ports), 'openssl': sp.check_output(['openssl', 'version'], text=True).strip(),
              'phases': [phase for phase, _ in smoke.CASES], 'clients': {}}
    for name in CLIENTS:
        with TemporaryDirectory() as work:
            result['clients'][name] = experiment(Path(work), src, name)
        out.write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
