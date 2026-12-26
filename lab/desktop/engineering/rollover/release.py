"""Signed local feeds for the installed workspace, not the older matrix demo."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
from time import monotonic

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parents[1]
ROOT = DESKTOP.parents[1]
WORKSPACE = Path('lab/desktop/engineering/workspace')
sys.path[:0] = [str(HERE.parent / 'delivery'), str(HERE.parent), str(ROOT / WORKSPACE)]
from delivery.study import sign
from package import digests

# Preserve the launcher's relative imports, import-time data reads and artwork.
SUPPORT = (
    'engineering/workspace/launch.py', 'engineering/workspace/session.py',
    'engineering/shells.py', 'effects/replay.py', 'integrated/run.py',
    'integrated/guest.html', 'integrated/measure.py', 'matrix/package.py',
    'matrix/desk.py', 'matrix/wire.py', 'next/selection/presenter.py',
    'wide/gents/sessions.json', 'wide/platforms.json', 'input/probe.py',
    'trial.py', 'page.html', 'motion.py',
)
CAPTIONS = {1: 'Gentrix 1.0  /  Cedar', 2: 'Gentrix 1.1  /  Tidepool'}
SCENE = WORKSPACE / 'scene.py'
INSTALL = HERE.parent / 'delivery/install.py'


def ms(start):
    return round((monotonic() - start) * 1000, 1)


def fingerprint(digests):
    return hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()


class Releases:
    def __init__(self, work, name, release, row):
        self.work, self.name, self.row = work, name, row
        self.root = work / 'install'
        self.root.mkdir()
        key = work / 'signer.pem'
        sp.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', key], check=True)
        sp.run(['openssl', 'pkey', '-in', key, '-pubout', '-out', self.root / 'public.pem'], check=True)

        common = work / 'common'
        shutil.copytree(release / name, common)
        row['adapter_sha256'] = fingerprint(digests(common))
        for source in [*(DESKTOP / p for p in SUPPORT), ROOT / 'design/marks/weave.svg',
                       *(ROOT / 'design/fonts').glob('*'), *(ROOT / 'design/harnesses').glob('*')]:
            target = common / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        scene = (ROOT / SCENE).read_text()
        original = 'Local engineering session'
        if scene.count(original) != 1:
            raise ValueError('ambiguous workspace footer')
        self.hashes = {}
        self.feeds = {}
        for seq in (1, 2, 3):
            feed = self.feeds[seq] = work / f'feed-{seq}'
            feed.mkdir()
            files = feed / 'files'
            if seq == 3:
                # The old payload is authorized afresh, not a replay of sequence 1.
                files.symlink_to(self.feeds[1] / 'files')
                self.hashes[seq] = self.hashes[1]
            else:
                shutil.copytree(common, files, copy_function=os.link)
                (files / SCENE).write_text(scene.replace(original, CAPTIONS[seq]))
                self.hashes[seq] = digests(files)
            sign(feed, key, name, seq, self.hashes[seq])
        key.unlink()
        first, second = self.hashes[1], self.hashes[2]
        assert first.keys() == second.keys()
        assert [p for p in first if first[p] != second[p]] == [str(SCENE)]
        row['publications'] = []

    def publish(self, seq, *, reject=False):
        start = monotonic()
        result = sp.run([sys.executable, '-B', INSTALL, self.root, self.name, self.feeds[seq]],
                        capture_output=True, timeout=12)
        elapsed = ms(start)
        expected = 3 if reject else seq
        if reject:
            assert result.returncode == 1 and result.stderr.strip() == b'sequence'
        else:
            result.check_returncode()
        stage = (self.root / 'current').resolve(strict=True)
        payload = stage / self.name
        manifest = json.loads((stage / 'manifest.json').read_bytes())
        assert manifest['sequence'] == expected and manifest['client'] == self.name
        assert digests(payload) == manifest['files'] == self.hashes[expected]
        self.row['publications'].append({
            'sequence': seq, 'active': expected, 'result': 'sequence' if reject else 'installed',
            'ms': elapsed, 'files': len(manifest['files']),
            'bytes': sum((payload / path).stat().st_size for path in manifest['files']),
            'sha256': fingerprint(manifest['files']),
        })
        if reject:
            return
        # Give launch.py its expected build/release/NAME path, pinned to ONE
        # installed generation even if the next installer advances current.
        build = self.work / f'build-{seq}'
        build.mkdir()
        (build / 'release').symlink_to(stage)
        return [sys.executable, '-B', payload / WORKSPACE / 'launch.py',
                '--client', self.name, '--build', build, '--reduced-motion']
