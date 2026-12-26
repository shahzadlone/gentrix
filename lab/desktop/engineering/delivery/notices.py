"""Offline notice harvest, not a shipping bill of materials or license determination."""

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

DESKTOP = Path(__file__).resolve().parents[2]
TRIPLE = 'x86_64-unknown-linux-gnu'
PREFIXES = ('COPYING', 'COPYRIGHT', 'LICENCE', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES')


def cargo(name):
    base = DESKTOP if name in ('gpui', 'rune') else DESKTOP / 'wide'
    flags = ['--manifest-path', base / name / 'Cargo.toml', '--offline', '--locked']
    data = json.loads(subprocess.check_output([
        'cargo', 'metadata', *flags, '--filter-platform', TRIPLE, '--format-version', '1']))
    lines = subprocess.check_output([
        'cargo', 'tree', *flags, '--target', TRIPLE, '--edges', 'normal,build',
        '--prefix', 'none', '--format', '{p}'], text=True).splitlines()[1:]
    selected = {' '.join(line.split()[:2]) for line in lines}
    paths, missing, mpl, found = {}, [], [], set()
    for pkg in data['packages']:
        label = f"{pkg['name']} v{pkg['version']}"
        if label not in selected:
            continue
        if label in found:
            raise ValueError('ambiguous source for ' + label)
        found.add(label)
        directory = Path(pkg['manifest_path']).parent
        files = [p for p in directory.iterdir() if p.is_file() and p.name.upper().startswith(PREFIXES)]
        if name == 'rune' and pkg['name'] == 'rune':
            # The pinned checkout puts the MIT grant and font notices above crates/rune.
            for file in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
                paths['rune-workspace/' + file] = directory.parents[1] / file
        if not files:
            missing.append(label)
        if pkg['license'] == 'MPL-2.0':
            mpl.append(label)
        for file in files:
            paths[f'{label}/{file.name}'] = file
    if found != selected:
        raise ValueError(selected - found)
    return paths, {'packages': len(found), 'missing': sorted(missing), 'mpl_only': sorted(mpl)}


def runtimes():
    # These are specific to the Linux lab layout. Keep absent files visible as gaps.
    dist = importlib.metadata.distribution('PyGObject')
    gi = dist.locate_file(f'{dist.name}-{dist.version}.dist-info/licenses/COPYING')
    prefix = Path(os.environ['LAB_LICENSES'])
    electron = Path(os.environ['TRIAL_ELECTRON']).parent
    jdk = Path(os.environ['JAVA_HOME']) / 'legal/java.desktop'
    return {
        'gtk': [gi, Path('/usr/share/licenses/gtk4/COPYING'),
                Path('/usr/share/licenses/spdx/LGPL-2.1-or-later.txt')],
        'tk': [prefix / p for p in ('tk/license.terms', 'tcl/license.terms', 'python-pillow/LICENSE')],
        'imgui': [Path(os.environ['IMGUI_ROOT']) / 'LICENSE.txt', prefix / 'glfw/LICENSE.md'],
        'swing': sorted(jdk.iterdir()),
        'qt': sorted(Path('/usr/share/licenses/qt6-base').iterdir()),
        'electron': [electron / 'LICENSE', electron / 'LICENSES.chromium.html'],
    }


def sha(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def collect(out, name, runtime):
    if name in runtime:
        candidates = runtime[name]
        paths = {p.parent.name + '/' + p.name: p for p in candidates if p.is_file()}
        stats = {'missing': [p.parent.name + '/' + p.name for p in candidates if not p.is_file()]}
    else:
        paths, stats = cargo(name)
    manifest = {}
    size = 0
    for rel, source in sorted(paths.items()):
        dest = out / name / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        manifest[rel] = sha(source)
        if manifest[rel] != sha(dest):
            raise ValueError('copy mismatch')
        size += dest.stat().st_size
    inventory = json.dumps(manifest, sort_keys=True).encode()
    return dict(stats, files=len(paths), bytes=size, sha256=hashlib.sha256(inventory).hexdigest())


if __name__ == '__main__':
    output = Path(sys.argv[1])
    root = output.parent / 'notices'
    root.mkdir()
    os.environ['CARGO_CACHE_RUSTC_INFO'] = '0'
    os.environ['CARGO_TARGET_DIR'] = str(root / 'target')
    runtime = runtimes()
    results = json.loads(output.read_bytes())
    for name, item in results['clients'].items():
        stats = collect(root, name, runtime)
        item['notices'] = stats
        print(name, stats['files'], len(stats['missing']), flush=True)
    output.write_text(json.dumps(results, indent=2) + '\n')
