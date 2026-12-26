"""Single writer, trusted private filesystem. No network or signing key in this path."""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
from tempfile import mkdtemp

TARGET = f'{platform.system()}-{platform.machine()}'


def reject(reason):
    sys.exit(reason)


def checkpoint(point, stop):
    if point == stop:
        os.kill(os.getpid(), signal.SIGKILL)


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def install(root, name, feed, stop=None):
    # Only the one atomic link carries both the active files and the replay floor.
    active = root / 'current'
    pending = root / 'pending'
    pending.unlink(missing_ok=True)
    for stale in root.glob('stage-*'):
        if not active.exists() or not stale.samefile(active):
            shutil.rmtree(stale)
    stage = Path(mkdtemp(prefix='stage-', dir=root))
    for filename in ('manifest.json', 'signature'):
        with (stage / filename).open('xb') as dst:
            dst.write((feed / filename).read_bytes())
            dst.flush()
            os.fsync(dst.fileno())
    manifest = stage / 'manifest.json'
    result = subprocess.run([
        'openssl', 'pkeyutl', '-verify', '-rawin', '-pubin', '-inkey', root / 'public.pem',
        '-in', manifest, '-sigfile', stage / 'signature',
    ], stdout=subprocess.DEVNULL)
    if result.returncode:
        reject('signature')
    meta = json.loads(manifest.read_bytes())
    if (meta['client'], meta['target']) != (name, TARGET):
        reject('target')
    if active.exists() and meta['sequence'] <= json.loads((active / 'manifest.json').read_bytes())['sequence']:
        reject('sequence')
    for filename, digest in meta['files'].items():
        rel = Path(filename)
        if rel.is_absolute() or '..' in rel.parts:
            reject('path')
        out = stage / name / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        sha = hashlib.sha256()
        with (feed / 'files' / rel).open('rb') as src, out.open('xb') as dst:
            while block := src.read(1 << 20):
                sha.update(block)
                if stop == 'partial':
                    dst.write(block[:len(block) // 2])
                    dst.flush()
                    checkpoint('partial', stop)
                dst.write(block)
            if sha.hexdigest() != digest:
                reject('payload')
            os.fchmod(dst.fileno(), 0o500 if filename == 'desk' else 0o400)
            os.fsync(dst.fileno())
    for directory, _, _ in os.walk(stage, topdown=False):
        sync_dir(directory)
    pending.symlink_to(stage.name)
    sync_dir(root)
    checkpoint('prepared', stop)
    pending.replace(active)
    checkpoint('published', stop)
    sync_dir(root)


if __name__ == '__main__':
    install(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), *sys.argv[4:])
