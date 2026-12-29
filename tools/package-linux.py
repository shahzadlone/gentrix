"""Assemble local-use developer packages from the locked Linux builds, without fetching."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess as sp
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'target'


def output(*args):
    return sp.check_output(args, text=True, cwd=ROOT).strip()


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inventory(component, profile):
    metadata = json.loads(output('cargo', 'metadata', '--format-version=1', '--locked', '--offline',
                                 '--filter-platform=x86_64-unknown-linux-gnu'))
    packages = {p['id']: p for p in metadata['packages']}
    deps = {n['id']: n['dependencies'] for n in metadata['resolve']['nodes']}
    roots = ['gentrix-keeper', 'gentrix-node', 'gentrix-cli'] if component == 'host' else ['gentrix-desktop']
    work = [key for key, p in packages.items() if p['name'] in roots]
    seen = set()
    while work:
        key = work.pop()
        if key not in seen:
            seen.add(key)
            work.extend(deps[key])
    crates = [dict(name=p['name'], version=p['version'], license=p['license'])
              for key in sorted(seen) if (p := packages[key])['source']]
    info = dict(profile=profile, rust=output('rustc', '-V'), crates=crates,
                lock=digest(ROOT / 'Cargo.lock'), component=component, redistribution='not qualified')
    if component == 'desktop':
        info.update(qt=output('pkg-config', '--modversion', 'Qt6Widgets'),
                    embedded_font={'commit-mono.woff2': digest(ROOT / 'design/fonts/commit-mono.woff2')},
                    pcre2=output('pkg-config', '--modversion', 'libpcre2-16'),
                    linkage='system Qt6 Widgets and Concurrent, PCRE2-16, C++20; no runtime bundled')
    else:
        info.update(defra='0.20.0 lean, upstream declares Apache-2.0 OR MIT',
                    vt='1.1.0 MIT, Zig 0.17.1, ReleaseFast, simd=false, cpu=baseline',
                    inputs={p.name: digest(p) for p in sorted((ROOT / 'tools/vt').glob('*.patch'))})
    return info


def package(component, profile):
    dist = TARGET / 'packages'
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as tmp:
        root = Path(tmp) / 'stage'
        files = {}

        def add(src, dest):
            path = root / dest
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, path)
            path.chmod(0o755 if dest.startswith('bin/') else 0o644)
            files[dest] = digest(path)

        binaries = ['gentrix-qt'] if component == 'desktop' else ['gentrix', 'gentrix-keeper', 'gentrix-node']
        for binary in binaries:
            src = TARGET / profile / binary
            dynamic = output('readelf', '-d', str(src))
            if component == 'host' and 'libQt' in dynamic:
                raise RuntimeError('host must not require Qt')
            if binary == 'gentrix-keeper' and '$ORIGIN/../native/ghostty/lib' not in dynamic:
                raise RuntimeError('build the keeper without a custom GHOSTTY_PREFIX')
            add(src, 'bin/' + binary)
        if component == 'host':
            for native in ('defra/libdefra_ffi.so', 'ghostty/lib/libghostty-vt.so.1'):
                add(TARGET / 'native' / native, 'native/' + native)
            if files['native/defra/libdefra_ffi.so'] != '64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934':
                raise RuntimeError('unexpected DefraDB lean library')
            for name in ('LICENSE', 'libghostty-vt-third-party.json'):
                add(TARGET / 'native/ghostty/share/licenses/libghostty-vt' / name, 'licenses/ghostty/' + name)
        else:
            add(ROOT / 'design/fonts/commit-mono-LICENSE.txt', 'licenses/commit-mono/LICENSE')
        info = inventory(component, profile)
        info['sha256'] = files
        (root / f'{component}.json').write_text(json.dumps(info, sort_keys=True, indent=2) + '\n')
        archive = Path(tmp) / f'gentrix-{component}-linux-x86_64.tar'
        with tarfile.open(archive, 'w', format=tarfile.USTAR_FORMAT) as tar:
            for path in sorted(root.rglob('*')):
                if path.is_file():
                    entry = tar.gettarinfo(str(path), str(path.relative_to(root)))
                    entry.mtime = entry.uid = entry.gid = 0
                    entry.uname = entry.gname = ''
                    entry.mode = 0o755 if entry.name.startswith('bin/') else 0o644
                    with path.open('rb') as data:
                        tar.addfile(entry, data)
        result = archive.replace(dist / archive.name)
        print(digest(result), result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('component', choices=('host', 'desktop'))
    parser.add_argument('--profile', choices=('debug', 'release'), default='debug')
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ('Linux', 'x86_64'):
        parser.error('expected x86-64 Linux')
    package(args.component, args.profile)
