"""Machine-local directory adoption and explicit shell launch through real services."""
from concurrent.futures import ThreadPoolExecutor
import base64
import ctypes
from datetime import datetime, timezone
import fcntl
import gzip
import hashlib
import io
import json
import os
import stat
import subprocess as sp
import tarfile
import unittest
import warnings
import zipfile

from config import EXAMPLE
from jpeg_fixture import gray_photo, photo
from runtime import BIN, LocalDesk, OP, stop, until


def _zip_bytes(*entries, compression=zipfile.ZIP_STORED):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name, content in entries:
            info = zipfile.ZipInfo(name) if isinstance(name, str) else name
            archive.writestr(info, content, compress_type=compression)
    return output.getvalue()


def _tar_bytes(*entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w', format=tarfile.USTAR_FORMAT, encoding='utf-8') as archive:
        for name, content in entries:
            info = tarfile.TarInfo(name) if isinstance(name, str) else name
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return output.getvalue()


class Projects(LocalDesk):
    def invoke(self, *args):
        return sp.run([BIN / 'gentrix', *args], cwd=self.root, env=self.env,
                      stdin=sp.DEVNULL, capture_output=True, text=True, timeout=10)

    def review(self, path):
        return json.loads(self.cli('project-review', path))

    def add(self, path):
        return self.cli('project-add', path, self.review(path)['review'])

    def projects(self):
        return json.loads(self.cli('projects'))

    def layout(self):
        return json.loads(self.cli('tabs'))['layout']

    def restart(self, cold=False):
        stop(self.node)
        if cold:
            stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')

    def git(self, root, *args, data=b''):
        return sp.check_output(['/usr/bin/git', *args], cwd=root, input=data, timeout=5,
                               env=dict(self.env, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')).decode().strip()

    def create_request(self, project, draft, plan=None, failure=None):
        owner = self.layout()['instance'] if plan is None else plan['instance']
        command = ['files-create', project, plan['operation'], plan['review']] if plan else ['files-create-review', project]
        data = draft if isinstance(draft, bytes) else json.dumps(draft).encode()
        return json.loads(self.cli(*command, '--instance', owner['boot'], owner['keeper'], data=data, failure=failure))

    def test_file_create_review_binds_private_contents_and_replays_only_the_receipt(self):
        root = self.root / 'saved'
        root.mkdir()
        project = self.add(root)
        before = self.layout()
        draft = dict(folder=None, name='-private-$x;🞄.txt', text='secret line\r\n\u00a0' + 'é' * 32760)
        path = root / draft['name']
        plan = self.create_request(project, draft)
        self.assertFalse(path.exists())
        self.assertEqual(int(plan['bytes']), len(draft['text'].encode()))
        self.assertEqual(base64.b64decode(plan['path']), os.fsencode(path.name))
        self.assertNotIn('secret', json.dumps(plan))
        self.cli('inspect', plan['operation'], failure='Missing')
        for edit in [dict(text='newer text'), dict(name='elsewhere')]:
            self.create_request(project, dict(draft, **edit), plan, 'Stale')
        self.create_request(project, draft, dict(plan, operation=OP), 'Stale')
        self.assertEqual(list(root.iterdir()), [])
        self.restart()
        result = self.create_request(project, draft, plan)
        self.assertEqual(result['operation'], plan['operation'])
        self.assertEqual(result['selection']['path'], plan['path'])
        self.assertEqual(path.read_bytes(), draft['text'].encode())
        self.assertEqual(path.stat().st_mode & 0o7777, 0o600)
        self.assertEqual(path.stat().st_nlink, 1)
        self.assertEqual(json.loads(self.cli('files-read', project, data=json.dumps(result['selection']).encode()))['content'], draft['text'])
        receipt = json.loads(self.cli('inspect', plan['operation']))['file_created']
        self.assertEqual(receipt['version'], result['selection']['version'])
        self.assertEqual(receipt['project'], project)
        self.assertNotIn('private', json.dumps(receipt))
        self.assertNotIn('secret', json.dumps(receipt))
        self.assertEqual(self.layout(), before)
        path.unlink()
        self.restart()
        self.assertEqual(self.create_request(project, draft, plan), result)
        self.assertFalse(path.exists())
        self.create_request(project, dict(draft, text='different'), plan, 'Conflict')
        self.restart(cold=True)
        self.create_request(project, draft, plan, 'Stale')
        self.assertEqual(json.loads(self.cli('inspect', plan['operation']))['file_created'], receipt)
        self.assertFalse(path.exists())

    def test_file_create_inspection_only_accepts_the_bound_draft_and_never_dispatches(self):
        root = self.root / 'receipts'
        root.mkdir()
        project = self.add(root)
        draft = dict(folder=None, name='later removed', text='original text')
        plan = self.create_request(project, draft)
        owner = plan['instance']
        operation = plan['operation']
        def inspect(value, failure=None, token=plan['review']):
            return json.loads(self.cli('files-create-inspect', project, operation, token, '--instance',
                                       owner['boot'], owner['keeper'], data=json.dumps(value).encode(), failure=failure))
        inspect(draft, 'Missing')
        self.cli('inspect', operation, failure='Missing')
        self.assertEqual(list(root.iterdir()), [])
        created = self.create_request(project, draft, plan)
        path = root / draft['name']
        path.unlink()
        self.restart()
        inspect(dict(draft, text='altered text'), 'Conflict')
        inspect(dict(draft, name='another'), 'Conflict')
        inspect(draft, 'Conflict', 'f' * 64)
        self.assertEqual(inspect(draft), created)
        self.assertEqual(list(root.iterdir()), [])
        path.write_bytes(b'another version')
        self.assertEqual(inspect(draft), created)
        self.cli('files-check', project, data=json.dumps(created['selection']).encode(), failure='Stale')
        self.assertEqual(path.read_bytes(), b'another version')
        self.restart(cold=True)
        inspect(draft, 'Stale')

    def test_file_create_parent_identity_revision_permissions_and_links(self):
        root = self.root / 'project'
        folder = root / 'notes'
        folder.mkdir(parents=True)
        project = self.add(root)
        key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        draft = dict(folder=key, name='.review', text='draft')
        plan = self.create_request(project, draft)
        target = folder / draft['name']
        target.write_text('another writer')
        self.create_request(project, draft, plan, 'Conflict')
        self.assertEqual(target.read_text(), 'another writer')
        target.unlink()
        # Make the directory metadata change explicit even on coarse clocks.
        os.utime(folder, (1, 1))
        self.create_request(project, draft, plan, 'Stale')
        self.assertFalse(target.exists())
        for mode in (0o555, 0o770, 0o707):
            folder.chmod(mode)
            self.create_request(project, draft, failure='Denied')
        folder.chmod(0o700)
        outside = self.root / 'outside'
        outside.mkdir()
        plan = self.create_request(project, draft)
        old = folder.rename(root / 'old')
        folder.symlink_to(outside)
        self.create_request(project, draft, plan, 'Stale')
        self.assertEqual(list(outside.iterdir()), [])
        folder.unlink()
        folder.mkdir()
        self.create_request(project, draft, plan, 'Stale')
        self.assertFalse(target.exists())
        self.assertEqual(list(old.iterdir()), [])
        folder.rmdir()
        old.rename(folder)
        plan = self.create_request(project, draft)
        result = self.create_request(project, draft, plan)
        self.assertEqual(base64.b64decode(result['selection']['path']), b'notes/.review')
        self.assertEqual(target.read_bytes(), b'draft')
        other = dict(draft, name='after')
        plan = self.create_request(project, other)
        root.rename(self.root / 'earlier')
        folder.mkdir(parents=True)
        self.create_request(project, other, plan, 'Stale')
        self.assertEqual(list(folder.iterdir()), [])
        self.assertFalse((self.root / 'earlier/notes/after').exists())

    def test_file_create_rejects_unsafe_names_unavailable_slots_and_invalid_drafts(self):
        root = self.root / 'plain'
        root.mkdir()
        project = self.add(root)
        draft = dict(folder=None, name='plain', text='')
        for name in ['', '.', '..', '.git', '.GiT', 'dir/child', '/absolute', 'NUL\0suffix', 'a\n', '\u202ename', 'à' * 128]:
            self.create_request(project, dict(draft, name=name), failure='Invalid')
        for data in [dict(draft, extra=True), dict(draft, text='\0'), dict(name='missing', text=''),
                     b'{"name":"x","name":"y","folder":null,"text":""}', b'{"text":"\xff","name":"x","folder":null}']:
            self.create_request(project, data, failure='Invalid')
        for path in [b'.git', b'..', b'link/../actual', b'/absolute', b'a//b', b'a\0b']:
            folder = dict(path=base64.b64encode(path).decode(), version='fake')
            self.create_request(project, dict(draft, folder=folder), failure='Invalid')
        self.create_request(project, dict(draft, text='x' * 65537), failure='Exhausted')
        self.create_request(project, b' ' * (416 * 1024 + 1), failure='Exhausted')
        self.assertEqual(list(root.iterdir()), [])
        (root / 'dir').mkdir()
        (root / 'broken').symlink_to('absent')
        (root / 'link').symlink_to(self.root)
        os.mkfifo(root / 'pipe')
        for name in ['dir', 'link', 'broken', 'pipe']:
            self.create_request(project, dict(draft, name=name), failure='Conflict')
        self.assertFalse((root / 'absent').exists())
        for name, text in [('empty', ''), ('é' * 127 + 'x', '\x01' * 65536)]:
            value = dict(draft, name=name, text=text)
            self.create_request(project, value, self.create_request(project, value))
            self.assertEqual((root / name).read_bytes(), text.encode())
        plan = self.create_request(project, draft)
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.create_request(project, draft, plan, 'StorageBlocked')
        self.assertFalse((root / 'plain').exists())

    def test_file_create_concurrent_reviewed_writers_cannot_replace_each_other(self):
        root = self.root / 'contended'
        root.mkdir()
        project = self.add(root)
        drafts = [dict(name='one file', folder=None, text=str(i) * 65536) for i in range(5)]
        plans = [self.create_request(project, draft) for draft in drafts]
        def submit(i):
            plan = plans[i]
            owner = plan['instance']
            outcome = sp.run([self.bin / 'gentrix', 'files-create', project, plan['operation'], plan['review'],
                              '--instance', owner['boot'], owner['keeper']], input=json.dumps(drafts[i]).encode(),
                             cwd=self.root, env=self.env, capture_output=True, timeout=10)
            return json.loads(outcome.stdout)
        with ThreadPoolExecutor(max_workers=len(plans)) as pool:
            outcomes = list(pool.map(submit, range(len(plans))))
        winners = [i for i, result in enumerate(outcomes) if 'selection' in result]
        self.assertEqual(len(winners), 1, outcomes)
        winner = winners[0]
        for i, result in enumerate(outcomes):
            if i != winner:
                self.assertIn(result['refused'], ['stale', 'conflict'])
        self.assertEqual([p.name for p in root.iterdir()], ['one file'])
        self.assertEqual((root / 'one file').read_text(), drafts[winner]['text'])
        self.assertEqual(submit(winner), outcomes[winner])

    def test_files_plain_project_escaped_paths_and_physical_revision_guards(self):
        root = self.root / 'plain'
        folder = root / 'nested'
        folder.mkdir(parents=True)
        project = self.add(root)
        (root / 'empty').touch()
        (root / '.secret').write_text('not listed by default')
        (root / 'binary').write_bytes(b'bad\0')
        (root / 'octets').write_bytes(bytes(range(256)) * 256)
        (root / 'large').write_bytes(b'x' * 65537)
        (root / 'full').write_bytes(b'x' * 65536)
        (root / 'outside').symlink_to(self.root)
        (root / 'loop').symlink_to(root / 'loop')
        (folder / '.git').mkdir()
        (folder / '.git/config').write_text('never listed')
        (self.root / 'secret').write_text('outside text')
        (root / 'hard').hardlink_to(self.root / 'secret')
        os.mkfifo(root / 'pipe')
        (folder / 'normal').write_text('selected file bytes')
        odd = b'\xfe\tfile\n'
        with open(os.fsencode(folder) + b'/' + odd, 'wb') as out:
            out.write(b'raw bytes\r\n\x1b')
        owner = self.layout()['instance']
        def invoke(query, failure=None, command='files'):
            return json.loads(self.cli(command, project, '--instance', owner['boot'], owner['keeper'],
                                       data=json.dumps(query).encode(), failure=failure))
        def read(key, failure=None):
            return invoke(key, failure, 'files-read')
        def octets(key, failure=None):
            return json.loads(self.cli('files-read', project, '--bytes', '--instance', owner['boot'], owner['keeper'],
                                       data=json.dumps(key).encode(), failure=failure))
        def entries(page):
            return {base64.b64decode(e['name']['bytes']):e for e in page['entries']}
        page = invoke({})
        self.assertEqual(page['root'], str(root))
        self.assertEqual(page['entries'][0]['name']['display'], 'nested')
        self.assertEqual(page['hiddenCount'], 1)
        self.assertNotIn('secret', json.dumps(page))
        self.assertNotIn('normal', json.dumps(page))
        rows = entries(page)
        self.assertIn(b'.secret', entries(invoke(dict(hidden=True))))
        for key, kind in [(b'outside', 'symlink'), (b'loop', 'symlink'), (b'hard', 'hardlink'), (b'pipe', 'special')]:
            self.assertEqual(rows[key]['kind'], kind)
            self.assertIsNone(rows[key]['key'])
            self.assertEqual(read(dict(path=rows[key]['name']['bytes'], version='x'), 'Stale'), {'refused':'stale'})
            self.assertEqual(octets(dict(path=rows[key]['name']['bytes'], version='x'), 'Stale'), {'refused':'stale'})
        for name in (b'empty', b'full', b'binary', b'octets'):
            original = (root / name.decode()).read_bytes()
            key = rows[name]['key']
            self.assertEqual(octets(key), dict(project=project, selection=key, size=str(len(original)),
                                               bytes=base64.b64encode(original).decode()))
        self.assertEqual(octets(rows[b'large']['key'], 'Exhausted'), {'refused': 'exhausted'})
        self.assertIsNone(read(rows[b'octets']['key'])['content'])
        self.assertEqual(read(rows[b'empty']['key'])['content'], '')
        self.assertEqual(read(rows[b'full']['key'])['content'], 'x' * 65536)
        for name, kind in [(b'large', 'too_large'), (b'binary', 'binary')]:
            result = read(rows[name]['key'])
            self.assertEqual(result['kind'], kind)
            self.assertIsNone(result['content'])
        key = rows[b'nested']['key']
        children = entries(invoke(dict(folder=key, hidden=True)))
        self.assertEqual(set(children), {b'normal', odd})
        self.assertEqual(children[odd]['name']['display'], r'\xfe\tfile\n')
        self.assertEqual(read(children[odd]['key'])['content'], 'raw bytes\r\n\x1b')
        self.assertEqual(entries(invoke(dict(folder=key, around=children[odd]['name']['bytes'])))[odd], children[odd])
        self.assertEqual(invoke(dict(around=base64.b64encode(b'.secret').decode()), 'Missing'), {'refused':'missing'})
        for path in [b'/tmp', b'../secret', b'nested/.git/config', b'nested//normal', b'nested/./normal', b'a\0b']:
            altered = dict(key, path=base64.b64encode(path).decode())
            self.assertEqual(read(altered, 'Invalid'), {'refused':'invalid'})
            invoke(dict(folder=altered), 'Invalid')
            self.assertEqual(octets(altered, 'Invalid'), {'refused':'invalid'})
        saved = children[b'normal']['key']
        self.assertEqual(read(saved)['content'], 'selected file bytes')
        (folder / 'normal').write_text('private new content')
        self.assertEqual(read(saved, 'Stale'), {'refused':'stale'})
        self.assertEqual(octets(saved, 'Stale'), {'refused':'stale'})
        folder.rename(root / 'moved')
        folder.mkdir()
        (folder / 'normal').write_text('wrong folder')
        self.assertEqual(invoke(dict(folder=key), 'Stale'), {'refused':'stale'})
        self.assertEqual(read(children[odd]['key'], 'Stale'), {'refused':'stale'})
        root.rename(self.root / 'old')
        root.mkdir()
        self.assertEqual(invoke({}, 'Stale'), {'refused':'stale'})
        self.assertEqual(read(rows[b'full']['key'], 'Stale'), {'refused':'stale'})
        self.assertEqual(octets(rows[b'full']['key'], 'Stale'), {'refused':'stale'})

    def watch_reads(self, source):
        libc = ctypes.CDLL(None)
        watch = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        self.assertGreaterEqual(watch, 0)
        self.addCleanup(os.close, watch)
        self.assertGreaterEqual(libc.inotify_add_watch(watch, os.fsencode(source), 0x21), 0)  # IN_OPEN | IN_ACCESS
        return watch

    def archive_key(self, project, source, content):
        source.write_bytes(content)
        return json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']

    def archive_read(self, project, key, *route, member=False, owner=None, failure=None):
        mode = '--archive-member' if member else '--archive'
        guard = ['--instance', owner['boot'], owner['keeper']] if owner else []
        reply = json.loads(self.cli('files-read', project, mode, *map(str, route), *guard,
                                    data=json.dumps(key).encode(), failure=failure))
        if failure:
            self.assertEqual(reply, {'refused': failure.lower()})
            return
        self.assertEqual(reply.pop('project'), project)
        self.assertEqual(reply.pop('selection'), key)
        self.assertEqual(reply.pop('route'), list(route))
        if member:
            content = base64.b64decode(reply.pop('bytes'), validate=True)
            self.assertEqual(reply, dict(size=str(len(content))))
            return content
        return reply

    def test_files_archive_zip_selects_duplicate_ordinals_and_checks_crc_only_on_read(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', message='Duplicate name:', category=UserWarning)
            original = _zip_bytes(('same', b'first'), ('broken', b'private'), ('same', b'\xff\0last'))
        # Damage just the stored bytes, leaving both copies of the CRC intact.
        key = self.archive_key(project, root / 'bundle', original.replace(b'private', b'changed', 1))
        def row(name, size):
            return dict(name=dict(display=name, bytes=base64.b64encode(name.encode()).decode()),
                        kind='file', size=str(size))
        self.assertEqual(self.archive_read(project, key),
                         dict(kind='zip', entries=[row('same', 5), row('broken', 7), row('same', 6)]))
        self.assertEqual(self.archive_read(project, key, 3, member=True), b'\xff\0last')
        self.archive_read(project, key, 2, member=True, failure='Unsupported')
        self.assertEqual(self.archive_read(project, key, 1, member=True), b'first')
        self.archive_read(project, key, 4, member=True, failure='Missing')

    def test_files_archive_keeps_raw_names_and_never_follows_or_extracts_entries(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        source = root / 'bundle'
        odd = b'\xfe\tfile\n'
        unsafe = ['../escape', str(self.root / 'absolute'), r'folder\escape', 'C:/escape', 'folder/../escape']
        paths = [(name, b'blocked') for name in unsafe]
        def zip_info(name, mode):
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            return info
        def tar_info(name, kind, target=''):
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = target
            return info
        zipped = _zip_bytes(('~\tfile\n', b'safe'), *paths, (zip_info('folder/', stat.S_IFDIR), b''),
                            (zip_info('link', stat.S_IFLNK), b'safe'), (zip_info('pipe', stat.S_IFIFO), b''))
        zipped = zipped.replace(b'~\tfile\n', odd)
        tar = _tar_bytes((odd.decode('utf-8', 'surrogateescape'), b'safe'), *paths,
                         (tar_info('folder/', tarfile.DIRTYPE), b''), (tar_info('link', tarfile.SYMTYPE, '../escape'), b''),
                         (tar_info('pipe', tarfile.FIFOTYPE), b''), (tar_info('hard', tarfile.LNKTYPE, 'link'), b''))
        before = set(self.root.iterdir())
        for kind, content in [('zip', zipped), ('tar', tar)]:
            with self.subTest(kind=kind):
                key = self.archive_key(project, source, content)
                result = self.archive_read(project, key)
                self.assertEqual(result['kind'], kind)
                entries = result['entries']
                kinds = ['file'] + ['unsafe'] * len(paths) + ['directory', 'link', 'special']
                if kind == 'tar':
                    kinds.append('link')
                self.assertEqual([e['kind'] for e in entries], kinds)
                self.assertEqual(entries[0]['name'], dict(bytes=base64.b64encode(odd).decode(), display=r'\xfe\tfile\n'))
                self.assertEqual([base64.b64decode(e['name']['bytes']) for e in entries[1:1 + len(paths)]],
                                 [name.encode() for name in unsafe])
                self.assertEqual(self.archive_read(project, key, 1, member=True), b'safe')
                for index in range(2, len(entries) + 1):
                    self.archive_read(project, key, index, member=True, failure='Denied')
                self.archive_read(project, key, 2, failure='Denied')
                self.assertEqual(list(root.iterdir()), [source])
                self.assertEqual(set(self.root.iterdir()), before)
                self.assertEqual(source.read_bytes(), content)

    def test_files_archive_nested_routes_stop_after_two_containers(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        inner = _zip_bytes(('note', b'wrong'), ('deeper', _zip_bytes(('leaf', b'no'))), ('data', b'\x00yes'),
                           compression=zipfile.ZIP_DEFLATED)
        middle = gzip.compress(_tar_bytes(('note', b'other'), ('inner', inner)), mtime=0)
        outer = _zip_bytes(('middle', middle), compression=zipfile.ZIP_DEFLATED)
        key = self.archive_key(project, root / 'bundle', outer)
        listing = self.archive_read(project, key, 1)
        self.assertEqual(listing['kind'], 'tar.gz')
        self.assertEqual([e['name']['display'] for e in listing['entries']], ['note', 'inner'])
        self.assertEqual(self.archive_read(project, key, 1, 1, member=True), b'other')
        self.assertEqual(self.archive_read(project, key, 1, 2)['kind'], 'zip')
        self.assertEqual(self.archive_read(project, key, 1, 2, 3, member=True), b'\x00yes')
        self.archive_read(project, key, 1, 3, failure='Missing')
        self.archive_read(project, key, 1, 2, 2, failure='Exhausted')
        self.archive_read(project, key, 1, 2, 2, 1, member=True, failure='Exhausted')
        self.assertEqual(list(root.iterdir()), [root / 'bundle'])

    def test_files_archive_bounds_source_directory_and_uncompressed_members(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        source = root / 'bundle'
        def select(content):
            return self.archive_key(project, source, content)
        entries = [(str(index), b'') for index in range(512)]
        self.assertEqual(len(self.archive_read(project, select(_zip_bytes(*entries)))['entries']), 512)
        self.archive_read(project, select(_zip_bytes(*entries, ('last', b''))), failure='Exhausted')
        self.archive_read(project, select(_tar_bytes(*entries, ('last', b''))), failure='Exhausted')
        name = 'é' * 512
        self.archive_read(project, select(_zip_bytes((name + 'x', b''))), failure='Exhausted')
        full = bytes(range(256)) * 256
        key = select(_zip_bytes((name, full), ('over', full + b'x'), compression=zipfile.ZIP_DEFLATED))
        self.assertEqual([e['size'] for e in self.archive_read(project, key)['entries']], ['65536', '65537'])
        self.assertEqual(self.archive_read(project, key, 1, member=True), full)
        self.archive_read(project, key, 2, member=True, failure='Exhausted')
        padding = (2 << 20) - len(_zip_bytes(('pad', b'')))
        for extra in (0, 1):
            inner = _zip_bytes(('pad', b'x' * (padding + extra)))
            key = select(_zip_bytes(('inner', inner), compression=zipfile.ZIP_DEFLATED))
            if extra:
                self.archive_read(project, key, 1, failure='Exhausted')
            else:
                self.assertEqual(self.archive_read(project, key, 1)['entries'][0]['size'], str(padding))
        with source.open('wb') as out:
            out.write(_tar_bytes())
            out.truncate((8 << 20) + 1)
        key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        watch = self.watch_reads(source)
        self.archive_read(project, key, failure='Exhausted')
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)

    def test_files_archive_distinguishes_empty_from_malformed_and_encrypted(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        source = root / 'bundle'
        for kind, content in [('zip', _zip_bytes()), ('tar', _tar_bytes()), ('tar.gz', gzip.compress(_tar_bytes(), mtime=0))]:
            key = self.archive_key(project, source, content)
            self.assertEqual(self.archive_read(project, key), dict(kind=kind, entries=[]))
            self.archive_read(project, key, 1, member=True, failure='Missing')
        zipped = _zip_bytes(('item', b'private'))
        encrypted = bytearray(zipped)
        encrypted[6] |= 1
        encrypted[encrypted.index(b'PK\x01\x02') + 8] |= 1
        tar = _tar_bytes(('item', b'private'))
        for label, bad in [('text', b'private'), ('empty', b''), ('encrypted', encrypted),
                           ('ZIP footer', zipped[:-1]), ('ZIP local header', b'XX' + zipped[2:]),
                           ('ZIP NUL name', zipped.replace(b'item', b'i\0em')),
                           ('tar checksum', b'x' + tar[1:]), ('tar payload', tar[:514]),
                           ('gzip trailer', gzip.compress(tar, mtime=0)[:-1]),
                           ('not tar', gzip.compress(b'private', mtime=0))]:
            with self.subTest(label=label):
                key = self.archive_key(project, source, bad)
                self.archive_read(project, key, failure='Unsupported')

    def test_files_archive_holds_extended_names_and_rejects_partial_streams(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        source = root / 'bundle'
        name = 'extended/' + ('a' * 140) + '\nfile'
        for fmt in (tarfile.GNU_FORMAT, tarfile.PAX_FORMAT):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode='w', format=fmt) as tar:
                info = tarfile.TarInfo(name)
                info.size = 2
                tar.addfile(info, io.BytesIO(b'ok'))
            key = self.archive_key(project, source, buf.getvalue())
            entry, = self.archive_read(project, key)['entries']
            self.assertEqual(base64.b64decode(entry['name']['bytes']), name.encode())
            self.assertEqual(self.archive_read(project, key, 1, member=True), b'ok')
        class Streaming(io.BytesIO):
            def seek(self, *args):
                raise io.UnsupportedOperation('pipe')
        buf = Streaming()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as stream:
            stream.writestr('streamed', b'one')
            stream.writestr('empty', b'')
        key = self.archive_key(project, source, buf.getvalue())
        self.assertEqual(self.archive_read(project, key, 1, member=True), b'one')
        self.assertEqual(self.archive_read(project, key, 2, member=True), b'')
        damaged = buf.getvalue().replace(b'PK\x07\x08', b'fake', 1)
        self.archive_read(project, self.archive_key(project, source, damaged), failure='Unsupported')
        packed = gzip.compress(_tar_bytes(), mtime=0)
        self.archive_read(project, self.archive_key(project, source, packed * 2), failure='Unsupported')
        over = gzip.compress(bytes((8 << 20) + 1), mtime=0)
        self.archive_read(project, self.archive_key(project, source, over), failure='Exhausted')
        long_names = [(str(i).zfill(4) + 'a' * 1020, b'') for i in range(129)]
        self.archive_read(project, self.archive_key(project, source, _zip_bytes(*long_names)), failure='Exhausted')

    def test_files_archive_pins_instance_and_rejects_replaced_source(self):
        root = self.root / 'archives'
        root.mkdir()
        project = self.add(root)
        source = root / 'bundle'
        key = self.archive_key(project, source, _zip_bytes(('item', b'first')))
        owner = self.layout()['instance']
        self.assertEqual(self.archive_read(project, key, owner=owner)['kind'], 'zip')
        self.restart(cold=True)
        self.archive_read(project, key, owner=owner, failure='Stale')
        self.archive_read(project, key, 1, member=True, owner=owner, failure='Stale')
        owner = self.layout()['instance']
        self.assertEqual(self.archive_read(project, key, 1, member=True, owner=owner), b'first')
        saved = source.stat()
        other = root / 'replacement'
        other.write_bytes(_zip_bytes(('item', b'other')))
        os.utime(other, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        other.replace(source)
        self.archive_read(project, key, owner=owner, failure='Stale')
        self.archive_read(project, key, 1, member=True, owner=owner, failure='Stale')

    def test_files_photo_orients_only_pixels_and_preserves_original_bytes(self):
        root = self.root / 'photos'
        root.mkdir()
        project = self.add(root)
        source = root / 'picture'
        colors = dict(R=(255, 0, 0), G=(0, 255, 0), B=(0, 0, 255), Y=(255, 255, 0))
        # Top left, top right, bottom left, bottom right in display order.
        corners = ['RGBY', 'GRYB', 'YBGR', 'BYRG', 'RBGY', 'BRYG', 'YGBR', 'GYRB']
        for tag in [None, *range(1, 9)]:
            with self.subTest(orientation=tag):
                original = photo(tag, endian='>' if tag in (3, 5, 8) else '<')
                source.write_bytes(original)
                key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
                data = json.dumps(key).encode()
                reply = self.cli('files-read', project, '--photo', data=data)
                self.assertNotIn('private-photo-description', reply)
                result = json.loads(reply)
                rgb = base64.b64decode(result.pop('rgb'), validate=True)
                orientation = tag or 1
                w, h = (96, 64) if orientation <= 4 else (64, 96)
                expected = dict(project=project, selection=key, size=str(len(original)))
                self.assertEqual(result, dict(expected, source_width=96, source_height=64,
                                              orientation=orientation, width=w, height=h))
                self.assertEqual(len(rgb), w * h * 3)
                for pixel, color in zip((0, w - 1, w * (h - 1), w * h - 1), corners[orientation - 1]):
                    actual = rgb[3 * pixel:3 * pixel + 3]
                    for value, target in zip(actual, colors[color]):
                        self.assertAlmostEqual(value, target, delta=4)
                if tag == 6:
                    raw = json.loads(self.cli('files-read', project, '--bytes', data=data))
                    self.assertEqual(base64.b64decode(raw.pop('bytes'), validate=True), original)
                    self.assertEqual(raw, expected)

    def test_files_photo_rejects_invalid_input_and_conflicting_modes(self):
        root = self.root / 'photos'
        root.mkdir()
        project = self.add(root)
        source = root / 'picture.jpg'
        for label, content in [('text', b'private-photo-description'), ('PNG', b'\x89PNG\r\n\x1a\n'),
                               ('missing EOI', photo()[:-2]), ('short scan', photo()[:-32] + b'\xff\xd9'),
                               ('appended picture', photo() + photo()), ('duplicate EXIF', photo(image=photo())),
                               ('multi-picture', b'\xff\xd8\xff\xe2\x00\x06MPF\0' + photo()[2:]),
                               ('duplicate orientation', photo().replace(b'\x0e\x01\x02\x00', b'\x12\x01\x03\x00', 1)),
                               ('broken TIFF', photo().replace(b'II*\x00', b'II?\x00', 1)),
                               ('orientation zero', photo(0)), ('orientation nine', photo(9, endian='>'))]:
            with self.subTest(label=label):
                source.write_bytes(content)
                key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
                reply = self.cli('files-read', project, '--photo', data=json.dumps(key).encode(), failure='Unsupported')
                self.assertEqual(json.loads(reply), {'refused': 'unsupported'})
        source.write_bytes(photo())
        key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        owner = self.layout()['instance']
        for flags in [('--photo', '--bytes'), ('--bytes', '--photo'), ('--photo', '--table-source'),
                      ('--table-source', '--photo'), ('--photo', '--photo'), ('--photo=1',),
                      ('--instance', owner['boot'], owner['keeper'], '--photo')]:
            self.assertEqual(self.cli('files-read', project, *flags, data=json.dumps(key).encode(), failure='Gentrix'), '')

    def test_files_photo_scales_grayscale_and_bounds_source_before_preview(self):
        root = self.root / 'photos'
        root.mkdir()
        project = self.add(root)
        source = root / 'picture.jpg'
        def read(failure=None):
            key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
            return json.loads(self.cli('files-read', project, '--photo', data=json.dumps(key).encode(), failure=failure))
        for width, height, preview in [(1600, 16, (16, 1600)), (1601, 16, (8, 801)),
                                       (16, 3201, (801, 4)), (8192, 16, (2, 1024))]:
            with self.subTest(width=width, height=height):
                source.write_bytes(photo(image=gray_photo(width, height)))
                result = read()
                self.assertEqual((result['source_width'], result['source_height']), (width, height))
                self.assertEqual((result['width'], result['height']), preview)
                rgb = base64.b64decode(result['rgb'], validate=True)
                self.assertEqual(rgb, b'\x80' * (3 * preview[0] * preview[1]))
        for width, height in [(8193, 8), (8, 8193), (4001, 4000)]:
            with self.subTest(width=width, height=height):
                source.write_bytes(gray_photo(width, height))
                self.assertEqual(read('Exhausted'), {'refused': 'exhausted'})
        with source.open('wb') as out:
            out.write(photo())
            out.truncate((8 << 20) + 1)
        watch = self.watch_reads(source)
        self.assertEqual(read('Exhausted'), {'refused': 'exhausted'})
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)

    def test_files_photo_pins_instance_and_rejects_replacement(self):
        root = self.root / 'photos'
        root.mkdir()
        project = self.add(root)
        source = root / 'picture.jpg'
        source.write_bytes(photo())
        key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        owner = self.layout()['instance']
        def read(failure=None):
            return json.loads(self.cli('files-read', project, '--photo', '--instance', owner['boot'], owner['keeper'],
                                       data=json.dumps(key).encode(), failure=failure))
        self.assertEqual(read()['selection'], key)
        self.restart(cold=True)
        self.assertEqual(read('Stale'), {'refused': 'stale'})
        owner = self.layout()['instance']
        self.assertEqual(read()['orientation'], 6)
        saved = source.stat()
        replacement = root / 'replacement'
        replacement.write_bytes(photo(3))
        os.utime(replacement, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        replacement.replace(source)
        self.assertEqual(read('Stale'), {'refused': 'stale'})

    def test_files_table_source_has_an_explicit_complete_eight_mib_limit(self):
        root = self.root / 'table'
        root.mkdir()
        project = self.add(root)
        source = root / 'data.csv'
        original = b'\xc3\xa9,=42\r\n' * (1 << 20)
        source.write_bytes(original)
        def selection():
            return json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        key = selection()
        data = json.dumps(key).encode()
        plain = json.loads(self.cli('files-read', project, data=data))
        self.assertEqual(plain['kind'], 'too_large')
        self.assertIsNone(plain['content'])
        self.assertEqual(json.loads(self.cli('files-read', project, '--bytes', data=data, failure='Exhausted')),
                         {'refused': 'exhausted'})
        result = json.loads(self.cli('files-read', project, '--table-source', data=data))
        self.assertEqual(base64.b64decode(result.pop('bytes'), validate=True), original)
        self.assertEqual(result, dict(project=project, selection=key, size=str(8 << 20)))
        with source.open('ab') as out:
            out.write(b'x')
        data = json.dumps(selection()).encode()
        watch = self.watch_reads(source)
        self.assertEqual(json.loads(self.cli('files-read', project, '--table-source', data=data, failure='Exhausted')),
                         {'refused': 'exhausted'})
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)

    def test_files_table_source_rejects_binary_and_conflicting_modes(self):
        root = self.root / 'table'
        root.mkdir()
        project = self.add(root)
        source = root / 'data.tsv'
        for tail in [b'\0', b'\xe2\x82']:
            source.write_bytes(b'a\tb\n' * 16384 + tail)
            key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
            data = json.dumps(key).encode()
            self.assertEqual(json.loads(self.cli('files-read', project, '--table-source', data=data, failure='Unsupported')),
                             {'refused': 'unsupported'})
        source.write_bytes(b'a\tb\n')
        key = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        owner = self.layout()['instance']
        for flags in [('--bytes', '--table-source'), ('--table-source', '--bytes'),
                      ('--table-source', '--table-source'), ('--table-source=1',),
                      ('--instance', owner['boot'], owner['keeper'], '--table-source')]:
            self.assertEqual(self.cli('files-read', project, *flags, data=json.dumps(key).encode(), failure='Gentrix'), '')

    def test_files_table_source_pins_instance_and_rejects_nested_links_and_swaps(self):
        root = self.root / 'table'
        folder = root / 'nested'
        folder.mkdir(parents=True)
        project = self.add(root)
        source = folder / 'data.csv'
        source.write_bytes(b'a,"unterminated')
        parent = json.loads(self.cli('files', project, data=b'{}'))['entries'][0]['key']
        page = json.loads(self.cli('files', project, data=json.dumps(dict(folder=parent)).encode()))
        key = page['entries'][0]['key']
        owner = self.layout()['instance']
        def read(failure=None):
            return json.loads(self.cli('files-read', project, '--table-source', '--instance', owner['boot'], owner['keeper'],
                                       data=json.dumps(key).encode(), failure=failure))
        expected = json.loads(self.cli('files-read', project, '--bytes', data=json.dumps(key).encode()))
        self.assertEqual(read(), expected)
        self.restart(cold=True)
        self.assertEqual(read('Stale'), {'refused': 'stale'})
        owner = self.layout()['instance']
        self.assertEqual(read(), expected)
        # Even a relative link within the project would reach the identical file.
        moved = root / 'moved'
        folder.rename(moved)
        folder.symlink_to(moved.name)
        self.assertEqual(read('Stale'), {'refused': 'stale'})
        folder.unlink()
        moved.rename(folder)
        saved = source.stat()
        other = root / 'replacement'
        other.write_bytes(b'b,"unterminated')
        os.utime(other, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        other.replace(source)
        self.assertEqual(read('Stale'), {'refused': 'stale'})

    def test_snapshot_comparison_distinguishes_same_file_and_replacement_without_opening_either_implicitly(self):
        root = self.root / 'not git'
        root.mkdir()
        project = self.add(root)
        source = root / 'kept'
        source.write_bytes(b'private\x1b\r\nleft side\nlast')
        owner = self.layout()['instance']
        def query(command, data, *args, failure=None):
            return json.loads(self.cli(command, project, *args, '--instance', owner['boot'], owner['keeper'],
                                       data=json.dumps(data).encode(), failure=failure))
        key = query('files', {})['entries'][0]['key']
        prior = query('files-read', key)
        def review():
            observed = query('files-current', key)
            self.assertEqual(observed['selection'], key)
            self.assertNotIn('private', json.dumps(observed))
            return dict(kept=key, original=prior['identity'], digest=prior['digest'],
                        current=observed['current'], identity=observed['identity'])
        def diff(pair, *flags, failure=None, text=prior['content']):
            return query('files-diff', dict(selection=pair, content=text), *flags, failure=failure)
        base = review()
        self.assertEqual(base['current'], key)
        self.assertEqual(diff(base)['kind'], 'same_text')
        source.write_bytes(b'private\x1b\r\nleft   side\nlast')
        changed = review()
        self.assertEqual(changed['identity'], prior['identity'])
        self.assertNotEqual(changed['current'], key)
        self.assertEqual(diff(changed, '--ignore-space-change')['kind'], 'same_ignoring_spacing')
        self.assertIn('+left   side\n', diff(changed)['patch'])
        other = self.root / 'other'
        other.write_bytes(b'new file\n')
        other.replace(source)
        libc = ctypes.CDLL(None)
        watch = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        self.assertGreaterEqual(watch, 0)
        self.addCleanup(os.close, watch)
        self.assertGreaterEqual(libc.inotify_add_watch(watch, os.fsencode(source), 0x21), 0)
        replacement = review()
        self.assertNotEqual(replacement['identity'], prior['identity'])
        diff(changed, failure='Stale')
        diff(replacement, failure='Stale', text='rendered or altered')
        diff(dict(replacement, identity=changed['identity']), failure='Stale')
        diff(dict(replacement, kept=dict(key, path='b3RoZXI=')), failure='Invalid')
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)
        actual = diff(replacement)
        self.assertTrue(os.read(watch, 4096))
        self.assertEqual(actual['selection'], replacement)
        self.assertEqual((actual['before'], actual['after']), (key['version'], replacement['current']['version']))
        self.assertIn('-private\x1b\r\n', actual['patch'])
        self.assertIn('+new file\n', actual['patch'])
        self.assertIn('No newline at end of file', actual['patch'])
        source.unlink()
        query('files-current', key, failure='Missing')
        diff(replacement, failure='Stale')
        source.symlink_to(self.root / 'absent')
        query('files-current', key, failure='Denied')
        diff(replacement, failure='Stale')
        source.unlink()
        source.write_text('private')
        os.link(source, self.root / 'alias')
        query('files-current', key, failure='Denied')

    def test_snapshot_comparison_respects_text_and_hunk_limits_without_partial_output(self):
        root = self.root / 'limits'
        root.mkdir()
        project = self.add(root)
        source = root / 'kept'
        source.write_bytes(b'\x01' * 65536)
        def query(command, data, failure=None):
            return json.loads(self.cli(command, project, data=json.dumps(data).encode(), failure=failure))
        key = query('files', {})['entries'][0]['key']
        prior = query('files-read', key)
        def pair():
            observed = query('files-current', key)
            return dict(selection=dict(kept=key, original=prior['identity'], digest=prior['digest'],
                                       current=observed['current'], identity=observed['identity']), content=prior['content'])
        self.assertEqual(query('files-diff', pair())['kind'], 'same_text')
        query('files-diff', dict(pair(), content='x' * 65537), 'Exhausted')
        for data, reason in [(b'\0', 'binary'), (b'\xff', 'binary'), (b'xx' * 32769, 'too_large')]:
            source.write_bytes(data)
            result = query('files-diff', pair())
            self.assertEqual((result['kind'], result['patch']), (reason, None))
        source.write_bytes(b'a\n' * 8193)
        self.assertEqual(query('files-diff', pair(), 'Exhausted'), {'refused':'exhausted'})
        saved = pair()
        root.rename(self.root / 'moved')
        root.mkdir()
        source.write_text('new project')
        query('files-current', key, 'Stale')
        query('files-diff', saved, 'Stale')

    def test_files_check_pins_original_metadata_without_opening_contents(self):
        root = self.root / 'metadata'
        root.mkdir()
        project = self.add(root)
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        source = root / 'note'
        source.write_bytes(b'private')
        def selection():
            return json.loads(self.cli('files', project, *guard, data=b'{}'))['entries'][0]['key']
        def check(key, failure=None):
            return json.loads(self.cli('files-check', project, *guard, data=json.dumps(key).encode(), failure=failure))
        key = selection()
        watch = self.watch_reads(source)
        self.assertEqual(check(key), dict(project=project, selection=key, matched=True))
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)
        self.assertEqual(json.loads(self.cli('files-read', project, *guard, data=json.dumps(key).encode()))['content'], 'private')
        self.assertTrue(os.read(watch, 4096))
        self.assertEqual(check(dict(key, path='Li4vc2VjcmV0'), 'Invalid'), {'refused':'invalid'})
        # Same length and mtime do not make a replacement the original.
        saved = source.stat()
        other = self.root / 'other'
        other.write_bytes(b'changed')
        os.utime(other, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        other.replace(source)
        self.assertEqual(check(key, 'Stale'), {'refused':'stale'})
        fresh = selection()
        source.rename(other)
        self.assertEqual(check(fresh, 'Stale'), {'refused':'stale'})
        source.symlink_to(other)
        self.assertEqual(check(fresh, 'Stale'), {'refused':'stale'})
        source.unlink()
        source.hardlink_to(other)
        self.assertEqual(check(fresh, 'Stale'), {'refused':'stale'})
        other.unlink()
        current = selection()
        self.restart(cold=True)
        self.assertEqual(check(current, 'Stale'), {'refused':'stale'})
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        self.assertTrue(check(current)['matched'])
        root.rename(self.root / 'moved')
        root.mkdir()
        (root / 'note').write_bytes(b'changed')
        self.assertEqual(check(current, 'Stale'), {'refused':'stale'})

    def test_file_lookup_binds_raw_matching_paths_without_following_links_or_reading_contents(self):
        root = self.root / 'lookup'
        sub = root / 'Résumé'
        sub.mkdir(parents=True)
        project = self.add(root)
        other = self.root / 'elsewhere'
        other.mkdir()
        unrelated = self.add(other)
        owner = self.layout()['instance']
        def lookup(term, hidden=False, failure=None):
            return json.loads(self.cli('files-find', project, '--instance', owner['boot'], owner['keeper'],
                                       data=json.dumps(dict(query=term, hidden=hidden)).encode(), failure=failure))
        def read(key, failure=None, target=project):
            return json.loads(self.cli('files-read', target, data=json.dumps(key).encode(), failure=failure))
        (sub / 'match.bin').write_bytes(b'not in metadata\0')
        (sub / 'match.txt').write_text('private text')
        (other / 'match.txt').write_text('another project')
        (root / 'also').symlink_to(other)
        (root / 'match-link').symlink_to(sub / 'match.txt')
        (root / 'match-hard').hardlink_to(other / 'match.txt')
        os.mkfifo(root / 'match-fifo')
        for name in ['.git', '.other']:
            (sub / name).mkdir()
            (sub / name / 'match.txt').touch()
        raw = b'bad\x80\nMATCH'
        with open(os.fsencode(sub) + b'/' + raw, 'wb') as output:
            output.write(b'raw name')
        page = lookup('MaTcH')
        self.assertEqual((page['project'], page['root'], page['hidden'], page['limited'], page['skipped']),
                         (project, str(root), False, False, 0))
        self.assertNotIn('private text', json.dumps(page))
        self.assertNotIn('metadata', json.dumps(page))
        hits = {base64.b64decode(row['key']['path']): row for row in page['matches']}
        prefix = os.fsencode(sub.name) + b'/'
        self.assertEqual(set(hits), {prefix + b'match.bin', prefix + b'match.txt', prefix + raw})
        self.assertEqual(hits[prefix + b'match.bin']['size'], str(len(b'not in metadata\0')))
        self.assertEqual(hits[prefix + raw]['size'], '8')
        self.assertEqual(read(hits[prefix + raw]['key'])['content'], 'raw name')
        self.assertEqual(lookup(r'\x80\n')['matches'], [hits[prefix + raw]])
        self.assertEqual(lookup('RÉSUMÉ/Match.t')['matches'], [hits[prefix + b'match.txt']])
        self.assertEqual(lookup('private text')['matches'], [])
        self.assertEqual([v['display'] for v in lookup('match.txt', True)['matches']],
                         ['Résumé/match.txt', 'Résumé/.other/match.txt'])
        for term in ['', '  ', 'a\nb', 'a' * 257]:
            self.assertEqual(lookup(term, failure='Invalid'), {'refused': 'invalid'})
        key = hits[prefix + b'match.txt']['key']
        self.assertEqual(read(key)['content'], 'private text')
        self.assertEqual(read(key, 'Stale', unrelated), {'refused': 'stale'})
        (sub / 'match.txt').write_text('new version')
        self.assertEqual(read(key, 'Stale'), {'refused': 'stale'})
        root.rename(self.root / 'old')
        root.mkdir()
        self.assertEqual(lookup('match', failure='Stale'), {'refused': 'stale'})

    def test_file_lookup_reports_partial_folders_and_results(self):
        root = self.root / 'limited'
        root.mkdir()
        project = self.add(root)
        def lookup(term):
            return json.loads(self.cli('files-find', project, data=json.dumps(dict(query=term)).encode()))
        for i in reversed(range(33)):
            (root / f'hit-{i:02}').touch()
        result = lookup('hit-')
        self.assertTrue(result['limited'])
        self.assertEqual([h['display'] for h in result['matches']], [f'hit-{i:02}' for i in range(32)])
        (root / 'hit-32').unlink()
        self.assertFalse(lookup('hit-')['limited'])
        deep = root.joinpath(*['a'] * 15)
        deep.mkdir(parents=True)
        (deep / 'reachable').touch()
        (deep / 'deeper').mkdir()
        (deep / 'deeper' / 'unseen').touch()
        self.assertEqual(lookup('reachable')['matches'][0]['display'], 'a/' * 15 + 'reachable')
        page = lookup('unseen')
        self.assertEqual((page['matches'], page['skipped'], page['limited']), ([], 1, False))
        for i in range(512):
            (root / f'sub-{i:03}').mkdir()
        self.assertTrue(lookup('unseen')['limited'])

    def test_files_folder_first_pagination_refuses_stale_and_mixed_cursors(self):
        root = self.root / 'pages'
        root.mkdir()
        project = self.add(root)
        def page(failure=None, **query):
            return json.loads(self.cli('files', project, data=json.dumps(query).encode(), failure=failure))
        self.assertEqual(page()['total'], 0)
        (root / 'z-folder').mkdir()
        for n in range(130):
            (root / f'file-{n:03}').touch()
        first = page()
        self.assertEqual(first['total'], 131)
        cursor = dict(offset=128, revision=first['revision'])
        encoded = lambda raw: base64.b64encode(raw).decode()
        self.assertEqual(page(around=encoded(b'file-129'))['offset'], 128)
        self.assertEqual(page(around=encoded(b'z-folder'))['offset'], 0)
        self.assertEqual(page('Missing', around=encoded(b'not-here')), {'refused':'missing'})
        page('Invalid', around=encoded(b'file-129'), **cursor)
        for name in [b'.git', b'..', b'folder/file', b'bad\0name']:
            page('Invalid', around=encoded(name))
        second = page(**cursor)
        names = [r['name']['display'] for p in (first, second) for r in p['entries']]
        self.assertEqual(names, ['z-folder'] + [f'file-{n:03}' for n in range(130)])
        page('Invalid', offset=128)
        page('Invalid', offset=3, revision=first['revision'])
        page('Stale', **cursor, hidden=True)
        (root / 'a-before').touch()
        self.assertEqual(page('Stale', **cursor), {'refused':'stale'})
        self.assertEqual(page()['entries'][1]['name']['display'], 'a-before')
        for n in range(8193 - 132):
            (root / f'overflow-{n}').touch()
        self.assertEqual(page('Exhausted'), {'refused':'exhausted'})

    def test_saved_project_branches_include_empty_projects_and_never_substitute_a_new_root(self):
        original = self.layout()
        args = ['projects', '--branches', '--instance', original['instance']['boot'], original['instance']['keeper']]
        self.assertEqual(json.loads(self.cli(*args)), {'instance': original['instance'], 'projects': []})
        roots = [self.root / label / 'work' for label in ('one', 'two', 'plain', 'missing', 'changed')]
        for root in roots:
            root.mkdir(parents=True)
        main, link, plain, missing, changed = roots
        self.git(main, 'init', '-q', '-b', 'topic/slash')
        self.git(main, 'fast-import', '--quiet', data=b'commit refs/heads/topic/slash\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        self.git(main, 'worktree', 'add', '--quiet', '--detach', link)
        saved = [self.add(root) for root in roots]
        missing.rmdir()
        changed.rename(self.root / 'moved')
        changed.mkdir()
        self.git(changed, 'init', '-q', '-b', 'private-wrong-root')
        trace = self.root / 'git-trace'
        self.env['GIT_TRACE'] = str(trace)
        self.assertNotIn('topic/slash', self.cli('projects'))
        self.assertEqual(json.loads(self.cli('search-branches'))['eligible'], 0)
        result = json.loads(self.cli(*args))
        self.assertEqual(result['instance'], original['instance'])
        by_id = {r['project']: (r['root'], r['state'], r['branch']) for r in result['projects']}
        self.assertEqual([by_id[i] for i in saved], [(str(main),'named','topic/slash'), (str(link),'detached',None),
            (str(plain),'plain',None), (str(missing),'unavailable',None), (str(changed),'unavailable',None)])
        self.assertFalse(trace.exists())
        self.assertEqual(self.layout(), original)
        self.cli(*args[:-1], 'f' * 32, failure='Stale')

    def test_project_branch_filter_preserves_live_focus_and_cancels_superseded_checks(self):
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Studio')
        projects = []
        for n, branch in enumerate(('feature/api', 'fix/api', 'archive/idle')):
            folder = self.root / f'twin-{n}' / 'work'
            folder.mkdir(parents=True)
            self.git(folder, 'init', '-q', '-b', branch)
            projects.append(self.add(folder))
        peers = [self.cli('project-open', p, group) for p in projects[:2]]
        before = self.layout()
        extra = self.root / 'added'
        extra.mkdir()
        proof = self.review(extra)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-branches', origin, *projects, peers[1], extra, proof['review']],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        for pane in peers:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_branch_search_uses_one_local_head_per_bound_root_and_exact_current_placement(self):
        main, link, plain = (self.root / name for name in ('main', 'other', 'plain'))
        main.mkdir()
        plain.mkdir()
        self.git(main, 'init', '-q', '-b', 'topic/slash')
        self.git(main, 'fast-import', '--quiet', data=b'commit refs/heads/topic/slash\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        self.git(main, 'worktree', 'add', '--quiet', '--detach', link)
        home, group = self.layout()['space'], self.cli('space-new', 'Group')
        project, linked = self.add(main), self.add(link)
        first = self.cli('project-open', project, home)
        split = self.cli('split', first, 'right', '1', '--purpose', 'private-label', '--', '/bin/cat')
        twin = self.cli('project-open', project, group)
        other = self.cli('project-open', linked, group)
        self.cli('project-open', self.add(plain), home)
        self.cli('open', '--cwd', str(main), '--', '/bin/cat')
        address = json.loads(self.cli('address', twin))
        self.cli('park', address['tab'], address['tabRevision'], 'unlimited')
        before = self.layout()
        guard = ['--instance', before['instance']['boot'], before['instance']['keeper']]
        scan = lambda *args: json.loads(self.cli('search-branches', *args, *guard))
        self.assertNotIn('topic/slash', self.cli('search'))
        trace = self.root / 'git-trace'
        self.env['GIT_TRACE'] = str(trace)
        report = scan('--layout', before['revision'])
        self.assertFalse(trace.exists())
        self.assertEqual((report['eligible'], report['plain'], report['detached'], report['named'],
                          report['unavailable'], report['limited']), (3, 1, 1, 1, 0, False))
        self.assertNotIn('private-label', json.dumps(report))
        row, = report['results']
        self.assertEqual((row['branch'], row['project'], row['root']), ('topic/slash', project, str(main)))
        self.assertEqual({m['target']['pane'] for m in row['tasks']}, {first, split, twin})
        self.assertEqual([m['task'] for m in row['tasks'] if m['parked']], [address['task']])
        members = {m['target']['pane']: m for m in row['tasks']}
        tab = members[first]['tab']
        exact = scan('--space', home, '--tab', tab, '--layout', before['revision'])
        self.assertEqual((exact['tab'], exact['eligible'], exact['plain'], exact['detached']), (tab, 1, 0, 0))
        self.assertEqual(exact['results'], [dict(row, tasks=[members[first], members[split]])])
        self.assertEqual(scan('--tab', address['tab'])['results'], [dict(row, tasks=[members[twin]])])
        self.assertIsNone(report['state'])
        opened = scan('--state', 'open')
        self.assertEqual((opened['state'], opened['eligible']), ('open', 3))
        self.assertEqual(opened['results'], exact['results'])
        parked = scan('--space', group, '--state', 'parked')
        self.assertEqual((parked['state'], parked['eligible']), ('parked', 1))
        self.assertEqual(parked['results'], [dict(row, tasks=[members[twin]])])
        self.assertEqual(scan('--state', 'ended')['eligible'], 0)
        self.assertFalse(trace.exists())
        self.cli('search-branches', '--space', group, '--tab', tab, *guard, failure='Stale')
        self.cli('search-branches', '--tab', 'f' * 32, *guard, failure='Missing')
        del self.env['GIT_TRACE']
        self.git(link, 'switch', '-q', '-c', 'new/work')
        scoped = scan('--branch', 'W/WOR', '--space', group)
        self.assertEqual((scoped['eligible'], scoped['named'], scoped['detached']), (2, 2, 0))
        row, = scoped['results']
        self.assertEqual((row['project'], row['branch']), (linked, 'new/work'))
        self.assertEqual([m['target']['pane'] for m in row['tasks']], [other])
        self.assertEqual(scan('--branch', 'unrelated')['results'], [])
        self.assertEqual(self.layout(), before)
        self.cli('search-branches', '--space', 'f' * 32, failure='Missing')
        self.cli('search-branches', '--instance', guard[1], 'f' * 32, failure='Stale')
        address = json.loads(self.cli('address', first))
        self.cli('move', address['tab'], address['tabRevision'], home, group, before['revision'])
        self.cli('search-branches', '--layout', before['revision'], *guard, failure='Stale')
        self.cli('search-branches', '--tab', tab, '--layout', before['revision'], *guard, failure='Stale')
        self.assertFalse(scan('--space', home)['results'])
        row, = scan('--branch', 'slash', '--space', group)['results']
        self.assertEqual({m['target']['pane'] for m in row['tasks']}, {first, split, twin})
        self.assertTrue(all(m['space'] == group for m in row['tasks']))

    def test_branch_state_excludes_unselected_head_reads_and_fences_tab_transitions(self):
        from layout import Layout
        folder = self.root / 'private-root'
        folder.mkdir()
        self.git(folder, 'init', '-q', '-b', 'private/branch')
        pane = self.cli('project-open', self.add(folder), self.layout()['space'])
        self.cli('send', pane, data=b'exit\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        address = json.loads(self.cli('address', pane))
        tab = address['tab']
        self.cli('park', tab, '1', 'unlimited')
        held, = self.layout()['tabs']
        libc = ctypes.CDLL(None)
        watch = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        self.assertGreaterEqual(watch, 0)
        self.addCleanup(os.close, watch)
        self.assertGreaterEqual(libc.inotify_add_watch(watch, os.fsencode(folder / '.git/HEAD'), 0x21), 0)

        def excluded(state):
            report = json.loads(self.cli('search-branches', '--state', state))
            self.assertEqual((report['eligible'], report['results']), (0, []))
            failed = self.cli('search-branches', '--tab', tab, '--state', state, failure='Stale')
            self.assertEqual(json.loads(failed), {'refused': 'stale'})
            with self.assertRaises(BlockingIOError):
                os.read(watch, 4096)

        def included(state):
            report = json.loads(self.cli('search-branches', '--branch', 'PRIVATE', '--tab', tab, '--state', state))
            self.assertTrue(os.read(watch, 4096))
            self.assertEqual((report['eligible'], report['named'], report['state']), (1, 1, state))
            row, = report['results']
            member, = row['tasks']
            self.assertEqual((row['branch'], member['target'], member['ended']),
                             ('private/branch', address['target'], state == 'ended'))

        for flags in [('--state', 'removed'), ('--state', 'parked', '--state', 'open'),
                      ('--recent', '2'), ('--output',), ('--command',)]:
            self.assertEqual(self.cli('search-branches', *flags, failure='Gentrix'), '')
        excluded('open')
        excluded('ended')
        included('parked')
        fd, proc, _ = Layout.review(self, held, held['hold']['operation'])
        os.write(fd, f'end {tab}\n'.encode())
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        excluded('parked')
        excluded('open')
        included('ended')

    def test_branch_search_omits_unsafe_unreadable_or_changed_roots(self):
        base = self.root / 'base'
        base.mkdir()
        self.git(base, 'init', '-q', '-b', 'topic/unborn')
        self.cli('project-open', self.add(base), self.layout()['space'])
        scan = lambda: json.loads(self.cli('search-branches'))
        self.assertEqual(scan()['results'][0]['branch'], 'topic/unborn')
        head = base / '.git/HEAD'
        original = head.read_bytes()
        prefix = b'ref: refs/heads/'
        head.write_bytes(prefix + b'a' * (4096 - len(prefix)))
        self.assertEqual(len(scan()['results'][0]['branch']), 4096 - len(prefix))
        def omitted():
            report = scan()
            self.assertEqual((report['unavailable'], report['plain'], report['results']), (1, 0, []))
        for raw in (b'a' * (4097 - len(prefix)), b'\xff', b'.hidden', b'x.lock/y', b'bad..ref', b'foo//bar',
                    'bad\u202eabc'.encode(), b'one\nsecond', b'foo@{bar'):
            head.write_bytes(prefix + raw + (b'' if len(raw) > 4000 else b'\n'))
            omitted()
        head.write_bytes(b'ref: refs/tags/no\n')
        omitted()
        head.unlink()
        omitted()
        os.mkfifo(head)
        omitted()
        head.unlink()
        outside = self.root / 'HEAD'
        outside.write_bytes(original)
        head.symlink_to(outside)
        omitted()
        head.unlink()
        os.link(outside, head)
        omitted()
        head.unlink()
        head.write_bytes(original)
        moved = base.rename(self.root / 'moved')
        omitted()
        base.mkdir()
        self.git(base, 'init', '-q', '-b', 'impostor')
        omitted()
        base.rename(self.root / 'replaced')
        moved.rename(base)
        self.assertEqual(scan()['results'][0]['branch'], 'topic/unborn')
        directory = (base / '.git').rename(base / 'metadata')
        (base / '.git').symlink_to(directory)
        omitted()

    def test_space_preview_branch_reads_only_its_worktree_without_a_visit_or_writer(self):
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Studio')
        main, link = self.root / 'main', self.root / 'linked'
        main.mkdir()
        self.git(main, 'init', '-q', '-b', 'private/sibling')
        self.git(main, 'fast-import', '--quiet', data=b'commit refs/heads/private/sibling\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        self.git(main, 'worktree', 'add', '-q', '-b', 'topic/ui', link)
        head = self.git(link, 'rev-parse', '--absolute-git-dir') + '/HEAD'
        peers = [self.cli('project-open', self.add(folder), group) for folder in (link, main)]
        tab = json.loads(self.cli('address', peers[0]))['tab']
        before = self.layout()
        trace = self.root / 'git-trace'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GIT_TRACE=str(trace))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--space-branch', origin, group, tab, head],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertFalse(trace.exists())
        after = self.layout()
        self.assertEqual(after['tabs'], before['tabs'])
        self.assertEqual(after['tasks'], before['tasks'])
        self.assertEqual([s['name'] for s in after['spaces']], ['Studio', 'Elsewhere'])
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        for pane in peers:
            self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_branch_search_dialog_rechecks_twins_and_returns_to_the_original_draft(self):
        origin = self.cli('open', '--', '/bin/cat')
        group = self.cli('space-new', 'Group')
        panes = []
        for name in ('one', 'two'):
            folder = self.root / name / 'work'
            folder.mkdir(parents=True)
            self.git(folder, 'init', '-q', '-b', 'topic/twin')
            panes.append(self.cli('project-open', self.add(folder), group))
        held = self.root / 'parked'
        held.mkdir()
        self.git(held, 'init', '-q', '-b', 'private/parked')
        parked = self.cli('project-open', self.add(held), group)
        self.cli('park', json.loads(self.cli('address', parked))['tab'], '1', 'unlimited')
        before = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--branch-search', origin, *panes],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        for pane in panes:
            self.assertIsNone(self.status(pane)['grants']['writer']['owner'])

    def test_checkout_shares_only_common_identity_and_does_not_touch_local_changes(self):
        main = self.root / 'one/work'
        link = self.root / 'two/work'
        main.mkdir(parents=True)
        link.parent.mkdir()
        self.git(main, 'init', '-q', '-b', 'topic/slash')
        project = self.add(main)
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        read = lambda pid: json.loads(self.cli('checkout', pid, *guard))
        empty = read(project)
        self.assertEqual(empty['project']['id'], project)
        self.assertEqual(empty['checkout']['branch'], 'refs/heads/topic/slash')
        self.assertIsNone(empty['checkout']['commit'])
        self.git(main, 'fast-import', '--quiet', data=b'commit refs/heads/topic/slash\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        commit = self.git(main, 'rev-parse', 'HEAD')
        self.git(main, 'pack-refs', '--all')
        self.git(main, 'worktree', 'add', '--quiet', '--detach', link)
        second = self.add(link)
        local = main / 'notes'
        local.write_text('staged')
        self.git(main, 'add', 'notes')
        local.write_text('different unstaged bytes')
        (main / '.gitattributes').write_text('notes filter=trip\n')
        marker = self.root / 'ran-program'
        for setting in ('core.fsmonitor', 'filter.trip.clean', 'core.pager'):
            self.git(main, 'config', setting, f'touch {marker}')
        hook = main / '.git/hooks/post-checkout'
        hook.write_text(f'#!/bin/sh\ntouch {marker}\n')
        hook.chmod(0o700)
        index = main / '.git/index'
        before = index.read_bytes(), index.stat().st_mtime_ns
        self.env.update(GIT_DIR=str(link / '.git'), GIT_WORK_TREE=str(link), GIT_TRACE=str(marker))
        source, target = read(project), read(second)
        primary, other = source['checkout'], target['checkout']
        staged = json.loads(self.cli('staged', project, source['pin'], *guard))
        self.assertEqual(staged['index'], 'sha256:' + hashlib.sha256(before[0]).hexdigest())
        self.assertEqual(staged['base'], commit)
        change, = staged['changes']
        self.assertEqual((change['path']['display'], change['status']), ('notes', 'added'))
        self.assertEqual(json.loads(self.cli('staged', second, target['pin']))['changes'], [])
        self.cli('staged', second, source['pin'], failure='Stale')
        self.assertEqual(primary['branch'], 'refs/heads/topic/slash')
        self.assertEqual(primary['objectFormat'], 'sha1')
        self.assertIsNone(other['branch'])
        self.assertEqual((primary['commit'], other['commit']), (commit, commit))
        self.assertEqual(primary['worktree'], primary['common'])
        self.assertEqual(primary['common'], other['common'])
        self.assertNotEqual(primary['worktree']['identity'], other['worktree']['identity'])
        self.assertEqual(primary['common']['path'], str(main / '.git'))
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)
        self.assertEqual(local.read_text(), 'different unstaged bytes')
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads(self.cli('list')), [])
        self.cli('checkout', project, '--instance', owner['boot'], 'f' * 32, failure='Stale')
        self.cli('checkout', 'f' * 32, failure='Missing')
        # The same gitfile copied to a different folder must not claim its base.
        copy = self.root / 'third'
        copy.mkdir()
        (copy / '.git').write_bytes((link / '.git').read_bytes())
        self.cli('checkout', self.add(copy), failure='Stale')
        link.rename(self.root / 'moved')
        link.mkdir()
        self.cli('checkout', second, failure='Stale')

    def registrations(self):
        main = self.root / 'main/work'
        main.mkdir(parents=True)
        self.git(main, 'init', '-q', '-b', 'trunk')
        self.git(main, 'fast-import', '--quiet', data=b'commit refs/heads/trunk\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        linked = self.root / 'two trees/work'
        gone = self.root / 'gone'
        offline = self.root / 'offline'
        for name, path in [('topic', linked), ('gone', gone), ('offline', offline)]:
            self.git(main, 'worktree', 'add', '--quiet', '-b', name, path)
        for path in [linked, offline]:
            self.git(main, 'worktree', 'lock', '--reason', 'private\nreason', path)
        gone.rename(self.root / 'not registered')
        offline.rename(self.root / 'not mounted')
        return self.add(main), main, linked

    def test_worktrees_require_the_source_checkout_shown_even_when_the_linked_branch_did_not_change(self):
        project, main, link = self.registrations()
        source = json.loads(self.cli('checkout', project))
        read = ('worktrees', project, '--checkout', source['pin'])
        listing = json.loads(self.cli(*read))
        self.assertEqual(listing, json.loads(self.cli('worktrees', project)))
        row = next(r for r in listing['worktrees'] if r['path'] == str(link))
        self.git(main, 'switch', '-q', '-c', 'different-source')
        self.assertEqual(json.loads(self.cli(*read, failure='Stale')), dict(refused='stale'))
        self.cli('worktree-review', project, row['pin'], failure='Stale')
        current = json.loads(self.cli('checkout', project))
        self.assertEqual(current['checkout']['commit'], source['checkout']['commit'])
        self.git(main, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-qm', 'next')
        self.cli('worktrees', project, '--checkout', current['pin'], failure='Stale')
        fresh = json.loads(self.cli('checkout', project))
        updated = json.loads(self.cli('worktrees', project, '--checkout', fresh['pin']))
        after = next(r for r in updated['worktrees'] if r['path'] == str(link))
        self.assertEqual((after['branch'], after['commit']), (row['branch'], row['commit']))
        self.assertEqual(json.loads(self.cli('worktree-review', project, after['pin'])), self.review(link))
        self.assertEqual(len(self.projects()), 1)

    def test_registration_review_rejects_changed_head_directory_and_membership(self):
        project, main, link = self.registrations()
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        def listing(pid):
            result = json.loads(self.cli('worktrees', pid, *guard))
            self.assertNotIn('private', str(result))
            self.assertEqual(result['project'], pid)
            return {r['path']: r for r in result['worktrees']}
        rows = listing(project)
        self.assertEqual(len(rows), 4)
        source = rows[str(main)]
        self.assertTrue(source['current'] and source['main'])
        self.assertEqual(source['existing'], project)
        self.assertIsNone(source['pin'])
        gone, offline = [rows[str(self.root / name)] for name in ['gone', 'offline']]
        self.assertTrue(gone['prunable'] and not gone['locked'])
        self.assertTrue(offline['locked'] and not offline['prunable'])
        for missing in (gone, offline):
            self.assertEqual(missing['state'], 'missing')
            self.assertIsNone(missing['pin'])
        linked = rows[str(link)]
        self.assertTrue(linked['locked'] and not linked['main'])
        self.assertEqual(linked['branch'], 'refs/heads/topic')
        pin = linked['pin']
        self.assertEqual(json.loads(self.cli('worktree-review', project, pin, *guard)), self.review(link))
        self.assertEqual(len(self.projects()), 1)
        self.git(link, 'switch', '-q', '-c', 'elsewhere')
        self.cli('worktree-review', project, pin, *guard, failure='Stale')
        current = listing(project)[str(link)]['pin']
        self.assertNotEqual(current, pin)
        self.git(link, 'worktree', 'unlock', link)
        self.cli('worktree-review', project, current, *guard, failure='Stale')
        current = listing(project)[str(link)]['pin']
        replacement = self.root / 'old-root'
        link.rename(replacement)
        link.mkdir()
        (link / '.git').write_bytes((replacement / '.git').read_bytes())
        self.cli('worktree-review', project, current, *guard, failure='Stale')
        next_pin = listing(project)[str(link)]['pin']
        self.assertNotEqual(next_pin, current)
        review = json.loads(self.cli('worktree-review', project, next_pin, *guard))
        saved = self.cli('project-add', link, review['review'])
        self.cli('worktree-review', project, next_pin, *guard, failure='Stale')
        self.assertEqual(listing(project)[str(link)]['existing'], saved)
        reverse = listing(saved)
        self.assertEqual(reverse[str(main)]['existing'], project)
        self.assertTrue(reverse[str(link)]['current'])
        self.assertEqual(json.loads(self.cli('list')), [])

    def conflict(self, root):
        hashes = [self.git(root, 'hash-object', '-w', '--stdin', data=b) for b in (b'base secret', b'our secret', b'their secret')]
        entries = ''.join(f'100644 {oid} {stage}\tconflict\n' for stage, oid in enumerate(hashes, 1))
        entries += f'100644 {hashes[1]} 2\tpartial\n'
        self.git(root, 'update-index', '--index-info', data=entries.encode())
        return hashes

    def test_staged_raw_paths_conflicts_renames_index_locks_and_missing_base(self):
        root = self.root / 'repo'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'base')
        self.git(root, 'fast-import', '--quiet', data=b'commit refs/heads/base\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n'
                 b'M 100644 inline original\ndata 6\nsecret\n\ndone\n')
        self.git(root, 'reset', '-q', '--hard', 'HEAD')
        project = self.add(root)
        pin = json.loads(self.cli('checkout', project))['pin']
        read = ('staged', project, pin)
        self.git(root, 'mv', 'original', 'renamed\tpath')
        (root / 'later').write_text('do not read yet')
        self.git(root, 'add', '-N', 'later')
        (root / 'untracked').write_text('private')
        special = b'line\n\xff\\name'
        with open(os.fsencode(root) + b'/' + special, 'wb') as file:
            file.write(b'no preview')
        self.git(root, 'add', '--', special)
        commit = self.git(root, 'rev-parse', 'HEAD')
        self.git(root, 'update-index', '--add', '--cacheinfo', f'160000,{commit},module')
        hashes = self.conflict(root)
        idx = root / '.git/index'
        before = idx.read_bytes(), idx.stat().st_mtime_ns
        raw = self.cli(*read)
        self.assertNotIn('secret', raw)
        self.assertNotIn('no preview', raw)
        self.assertEqual((idx.read_bytes(), idx.stat().st_mtime_ns), before)
        rows = {base64.b64decode(row['path']['bytes']): row for row in json.loads(raw)['changes']}
        self.assertEqual(set(rows), {b'renamed\tpath', b'conflict', b'partial', special, b'module'})
        self.assertEqual(rows[special]['path']['display'], r'line\n\xff\\name')
        renamed = rows[b'renamed\tpath']
        self.assertEqual((renamed['status'], renamed['from']['display']), ('renamed', 'original'))
        self.assertEqual(renamed['base'], renamed['staged'])
        for side in ('base', 'staged'):
            selection = dict(index=json.loads(raw)['index'], path=renamed['path']['bytes'], side=side, oid=renamed[side]['oid'])
            blob = json.loads(self.cli('staged-read', project, pin, data=json.dumps(selection).encode()))
            self.assertEqual(blob['content'], 'secret')
        self.assertEqual(rows[b'module']['staged'], dict(mode='160000', oid=commit))
        self.assertEqual([stage['oid'] for stage in rows[b'conflict']['stages']], hashes)
        self.assertEqual(rows[b'partial']['stages'], [None, dict(mode='100644', oid=hashes[1]), None])
        lock = root / '.git/index.lock'
        lock.touch()
        self.cli(*read, failure='Busy')
        lock.unlink()
        idx.rename(root / 'not-an-index')
        self.cli(*read, failure='Missing')
        idx.symlink_to(root / 'not-an-index')
        self.cli(*read, failure='Denied')
        idx.unlink()
        (root / 'not-an-index').rename(idx)
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/different')
        self.cli(*read, failure='Stale')

    def test_staged_private_read_requires_matching_row_side_and_whole_index(self):
        root = self.root / 'repo'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'base', '--object-format=sha256')
        self.git(root, 'fast-import', '--quiet', data=b'commit refs/heads/base\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n'
                 b'M 100644 inline original\ndata 6\nsecret\n\ndone\n')
        self.git(root, 'reset', '-q', '--hard', 'HEAD')
        project = self.add(root)
        pin = json.loads(self.cli('checkout', project))['pin']
        values = {'original': b'selected\n', 'empty': b'', 'binary': b'abc\0def', 'encoded': b'\xff',
                  'large': b'x' * 65537, 'limit': b'y' * 65536, ':(glob)*': b'literal'}
        for path, content in values.items():
            (root / path).write_bytes(content)
        (root / 'link').symlink_to('original')
        self.git(root, 'add', '--all')
        (root / 'original').write_text('working file private')
        self.conflict(root)
        self.git(root, 'update-index', '--add', '--cacheinfo', f"160000,{self.git(root, 'rev-parse', 'HEAD')},module")
        page = json.loads(self.cli('staged', project, pin))
        rows = {r['path']['display']: r for r in page['changes']}
        command = ('staged-read', project, pin)
        def selected(path, side='staged'):
            row = rows[path]
            obj = row['stages'][int(side[-1])-1] if side.startswith('stage') and side != 'staged' else row[side]
            return dict(path=row['path']['bytes'], side=side, oid=obj['oid'], index=page['index'])
        def inspect(selection, failure=None):
            return json.loads(self.cli(*command, data=json.dumps(selection).encode(), failure=failure))
        for path, content in values.items():
            selection = selected(path)
            observed = inspect(selection)
            self.assertEqual(observed['selection'], selection)
            self.assertEqual(int(observed['size']), len(content))
            if path in ('large', 'binary', 'encoded'):
                self.assertEqual(observed['kind'], 'too_large' if path == 'large' else 'binary')
                self.assertIsNone(observed['content'])
            else:
                self.assertEqual(observed['content'], content.decode())
        self.assertEqual(inspect(selected('link'))['content'], 'original')
        self.assertEqual(inspect(selected('original', 'base'))['content'], 'secret')
        for stage, expected in enumerate(['base secret', 'our secret', 'their secret'], 1):
            self.assertEqual(inspect(selected('conflict', f'stage{stage}'))['content'], expected)
        inspect(dict(selected('partial', 'stage2'), side='stage1'), 'Missing')
        inspect(selected('module'), 'Unsupported')
        choice = selected('original')
        for mismatch in (dict(oid=selected('limit')['oid']), dict(path=selected('empty')['path']),
                         dict(index='elsewhere'), dict(side='base')):
            self.assertEqual(inspect(dict(choice, **mismatch), 'Stale'), {'refused': 'stale'})
        inspect(dict(choice, secret='not accepted'), 'Invalid')
        self.cli(*command, data=b' ' * 8193, failure='Exhausted')
        # The chosen blob remains in the index; a competing stage on another
        # path still invalidates the whole comparison.
        (root / 'empty').write_text('changed by another writer')
        self.git(root, 'add', 'empty')
        self.assertEqual(inspect(choice, 'Stale'), {'refused': 'stale'})

    def test_staged_diff_exact_hunks_missing_sides_and_private_limits(self):
        root = self.root / 'repo'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'base')
        original = b''.join(f'line {i}\n'.encode() for i in range(20))
        self.git(root, 'fast-import', '--quiet', data=b'commit refs/heads/base\n'
            b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n'
            + f'M 100644 inline file\ndata {len(original)}\n'.encode() + original +
            b'\nM 100644 inline deleted\ndata 6\nremove\nM 100644 inline mode\ndata 4\nmode\n\ndone\n')
        self.git(root, 'reset', '-q', '--hard', 'HEAD')
        project = self.add(root)
        pin = json.loads(self.cli('checkout', project))['pin']
        (root / 'file').write_bytes(original.replace(b'line 2\n', b'@@ -fake\n').replace(b'line 19\n', b'end'))
        (root / 'mode').chmod(0o755)
        (root / 'deleted').unlink()
        (root / 'added').write_bytes(b'first\nlast')
        (root / 'empty').touch()
        (root / 'binary').write_bytes(b'abc\0def')
        (root / 'large').write_bytes(b'x' * 65537)
        (root / 'many').write_bytes(b'\n' * 8192)
        self.git(root, 'add', '--all')
        self.conflict(root)
        marker = self.root / 'external'
        self.git(root, 'config', 'diff.external', f'touch {marker}')
        self.git(root, 'config', 'diff.inspect.textconv', f'touch {marker}')
        (root / '.gitattributes').write_text('* diff=inspect\n')
        (root / 'file').write_text('unstaged private')
        page = json.loads(self.cli('staged', project, pin))
        paths = {r['path']['display']: r['path']['bytes'] for r in page['changes']}
        def diff(path, pair='base_staged', failure=None):
            key = dict(index=page['index'], path=paths[path], comparison=pair)
            return json.loads(self.cli('staged-diff', project, pin, data=json.dumps(key).encode(), failure=failure))
        patch = diff('file')['patch']
        self.assertEqual(sum(line.startswith('@@ -') for line in patch.splitlines()), 2)
        self.assertIn('-line 2\n+@@ -fake\n', patch)
        self.assertIn('-line 19\n+end\n\\ No newline at end of file\n', patch)
        self.assertNotIn('private', patch)
        self.assertNotIn('secret', patch)
        self.assertFalse(marker.exists())
        self.assertEqual(diff('added')['patch'], '@@ -0,0 +1,2 @@\n+first\n+last\n\\ No newline at end of file\n')
        self.assertEqual(diff('deleted')['patch'], '@@ -1 +0,0 @@\n-remove\n\\ No newline at end of file\n')
        for path, kind in [('binary', 'binary'), ('mode', 'same_object'), ('large', 'too_large'), ('empty', 'empty_file')]:
            result = diff(path)
            self.assertEqual(result['kind'], kind)
            self.assertIsNone(result['patch'])
        self.assertEqual(diff('mode')['after']['mode'], '100755')
        for pair, left, right in [('base_ours', 'base', 'our'), ('base_theirs', 'base', 'their'), ('ours_theirs', 'our', 'their')]:
            patch = diff('conflict', pair)['patch']
            self.assertIn(f'-{left} secret\n', patch)
            self.assertIn(f'+{right} secret\n', patch)
        self.assertIn('-our secret\n', diff('partial', 'ours_theirs')['patch'])
        diff('partial', 'base_theirs', 'Missing')
        diff('conflict', 'base_staged', 'Invalid')
        diff('file', 'ours_theirs', 'Invalid')
        diff('many', failure='Exhausted')
        self.git(root, 'add', 'file')
        self.assertEqual(diff('added', failure='Stale'), {'refused': 'stale'})

    def test_private_spacing_comparison_uses_whole_pairs_and_rechecks_versions(self):
        root = self.root / 'spacing'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'main')
        project = self.add(root)
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        def fill(width, word, tail):
            (root / 'only').write_text('keep' + width + 'this' + tail + '\n')
            (root / 'mixed').write_text('keep' + width + 'this\n' + 'context\n' * 10 + word + '\n')
            (root / 'tokens').write_text(word + '\n')
        fill(' ', 'token', '')
        (root / 'removed').write_text(' \t\n')
        self.git(root, 'add', '--all')
        self.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'start')
        pin = json.loads(self.cli('checkout', project))['pin']
        fill('   ', 'to ken', '  ')
        (root / 'removed').unlink()
        self.git(root, 'add', '--all')
        fill('\t', 'token', '')
        (root / 'new').write_text(' \t\n')
        staged = json.loads(self.cli('staged', project, pin))
        working = json.loads(self.cli('working', project, pin))
        for section, page, entries in [('working', working, 'working'), ('staged', staged, 'changes')]:
            paths = {row['path']['display']: row for row in page[entries]}
            def diff(path, ignore=True, failure=None):
                row = paths[path]
                key = dict(path=row['path']['bytes'])
                if section == 'working':
                    key['version'] = row['version']
                else:
                    key.update(index=page['index'], comparison='base_staged')
                flags = ['--ignore-space-change'] if ignore else []
                response = json.loads(self.cli(section + '-diff', project, pin, *flags, *guard,
                                               data=json.dumps(key).encode(), failure=failure))
                if not failure:
                    self.assertEqual(response['selection'], key)
                    self.assertEqual(response['spacing'], 'ignore_changes' if ignore else 'exact')
                return response
            self.assertEqual(diff('only', False)['kind'], 'hunks')
            equal = diff('only')
            self.assertEqual((equal['kind'], equal['patch']), ('same_ignoring_spacing', None))
            self.assertEqual(diff('tokens')['kind'], 'hunks')
            self.assertIn('keep', diff('mixed', False)['patch'])
            filtered = diff('mixed')['patch']
            self.assertNotIn('keep', filtered)
            self.assertIn('to ken', filtered)
            self.assertIn('token', filtered)
            if section == 'working':
                self.assertIn('+ \t\n', diff('new')['patch'])
                (root / 'only').write_text('changed on disk')
            else:
                self.assertIn('- \t\n', diff('removed')['patch'])
                self.git(root, 'add', 'new')
            self.assertEqual(diff('only', failure='Stale'), {'refused': 'stale'})

    def test_working_status_is_separate_from_index_and_blocks_filter_processes(self):
        root = self.root / 'repo'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'base')
        project = self.add(root)
        pin = json.loads(self.cli('checkout', project))['pin']
        command = ('working', project, pin)
        self.assertEqual(json.loads(self.cli(*command))['working'], [])
        (root / '.gitignore').write_text('ignored\n')
        for name in ['ignored', 'both', 'staged', 'removed', 'type']:
            (root / name).write_text('first version')
        self.git(root, 'add', '--all')
        (root / 'both').write_text('more private changes')
        (root / 'removed').unlink()
        (root / 'type').unlink()
        (root / 'type').symlink_to('/not-opened')
        (root / 'intent').write_text('plan')
        self.git(root, 'add', '-N', 'intent')
        odd = b'  name with\tspaces\n\xfe'
        with open(os.fsencode(root) + b'/' + odd, 'wb') as file:
            file.write(b'private untracked')
        self.conflict(root)
        marker = self.root / 'helper-ran'
        helper = self.root / 'helper'
        helper.write_text(f'#!/bin/sh\ntouch {marker}\ncat\n')
        helper.chmod(0o700)
        self.git(root, 'config', 'core.fsmonitor', str(helper))
        index = root / '.git/index'
        before = index.read_bytes(), index.stat().st_mtime_ns
        raw = self.cli(*command)
        self.assertNotIn('private', raw)
        status = json.loads(raw)
        self.assertEqual(status['index'], 'sha256:' + hashlib.sha256(before[0]).hexdigest())
        observed = {base64.b64decode(row['path']['bytes']): row for row in status['working']}
        self.assertEqual({k: r['status'] for k, r in observed.items()}, {b'both':'modified', b'removed':'deleted',
            b'type':'type_changed', b'intent':'added', b'conflict':'unmerged', b'partial':'unmerged', odd:'untracked'})
        self.assertEqual(observed[b'both']['xy'], 'AM')
        self.assertEqual(observed[b'type']['workingMode'], '120000')
        self.assertEqual(observed[b'partial']['xy'], 'AU')
        self.assertEqual(observed[odd]['path']['display'], r'  name with\tspaces\n\xfe')
        self.assertFalse(marker.exists())
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)
        (root / '.git/index.lock').touch()
        self.cli(*command, failure='Busy')
        (root / '.git/index.lock').unlink()
        self.cli('working', project, '0' * 64, failure='Stale')
        # Same byte count and a new timestamp force Git to compare the file
        # through its configured conversion rather than just checking size.
        (root / 'staged').write_text('other version')
        os.utime(root / 'staged', (1000000000, 1000000000))
        (root / '.gitattributes').write_text('staged filter=check\n')
        self.git(root, 'config', 'filter.check.clean', str(helper))
        for required in ['false', 'true']:
            self.git(root, 'config', 'filter.check.required', required)
            result = self.invoke(*command)
            self.assertFalse(marker.exists())
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertEqual(json.loads(result.stdout), {'refused': 'denied'})
            self.assertNotIn(str(helper), result.stderr)
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)

    def test_private_working_read_binds_to_file_index_and_original_byte_path(self):
        root = self.root / 'new'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'new')
        project = self.add(root)
        pin = json.loads(self.cli('checkout', project))['pin']
        odd = b'\xfe name\n'
        with open(os.fsencode(root) + b'/' + odd, 'wb') as file:
            file.write(b'private raw\r\n\x1b[0m')
        sub = root / 'folder'
        sub.mkdir()
        selected = sub / 'file'
        selected.write_text('original')
        (root / 'other').write_text('unrelated')
        (root / 'binary').write_bytes(b'bad\0')
        (root / 'invalid').write_bytes(b'bad\xff')
        (root / 'empty').touch()
        (root / 'full').write_bytes(b'x' * 65536)
        (root / 'big').write_bytes(b'x' * 65537)
        secret = self.root / 'secret'
        secret.write_text('outside')
        (root / 'symlink').symlink_to(secret)
        (root / 'hardlink').hardlink_to(secret)
        os.mkfifo(root / 'fifo')
        def snapshot():
            result = self.cli('working', project, pin)
            self.assertNotIn('private raw', result)
            return {base64.b64decode(r['path']['bytes']): dict(path=r['path']['bytes'], version=r['version'])
                    for r in json.loads(result)['working']}
        def read(key, failure=None):
            return json.loads(self.cli('working-read', project, pin, data=json.dumps(key).encode(), failure=failure))
        rows = snapshot()
        for path in [b'symlink', b'hardlink']:
            self.assertIsNone(rows[path]['version'])
        for path in [b'symlink', b'hardlink', b'fifo', b'../secret', b'.git/config', b'other']:
            forged = dict(rows[odd], path=base64.b64encode(path).decode())
            self.assertEqual(read(forged, 'Stale'), {'refused': 'stale'})
        self.assertEqual(read(rows[odd])['content'], 'private raw\r\n\x1b[0m')
        self.assertEqual(read(rows[b'empty'])['content'], '')
        self.assertEqual(read(rows[b'full'])['content'], 'x' * 65536)
        for path, kind in [(b'binary','binary'), (b'invalid','binary'), (b'big','too_large')]:
            result = read(rows[path])
            self.assertEqual(result['kind'], kind)
            self.assertIsNone(result['content'])
        saved = rows[b'folder/file']
        self.assertEqual(read(saved)['content'], 'original')
        modified = selected.stat().st_mtime_ns
        replacement = self.root / 'replacement'
        replacement.write_text('switched')
        os.utime(replacement, ns=(modified, modified))
        replacement.replace(selected)
        self.assertEqual(read(saved, 'Stale'), {'refused': 'stale'})
        saved = snapshot()[b'folder/file']
        self.assertEqual(read(saved)['content'], 'switched')
        selected.write_text('modified in place')
        self.assertEqual(read(saved, 'Stale'), {'refused': 'stale'})
        saved = snapshot()[b'folder/file']
        sub.rename(self.root / 'moved')
        sub.symlink_to(self.root / 'moved')
        self.assertEqual(read(saved, 'Stale'), {'refused': 'stale'})
        self.git(root, 'add', 'other')
        self.assertEqual(read(rows[odd], 'Stale'), {'refused': 'stale'})
        self.assertEqual(read(snapshot()[odd])['content'], 'private raw\r\n\x1b[0m')
        self.assertEqual(secret.read_text(), 'outside')

    def test_working_diff_uses_exact_index_raw_bytes_and_verified_absence(self):
        root = self.root / 'diff'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'new', '--object-format=sha256')
        project = self.add(root)
        pin = json.loads(self.cli('checkout', project))['pin']
        name = ' -wild*\tname\n'
        (root / name).write_bytes(b'index\ncontext\nold')
        (root / 'remove').write_text('deleted')
        (root / 'mode').write_text('no textual change')
        (root / 'binary').write_bytes(b'index\0binary')
        (root / 'huge').write_bytes(b'x' * 65537)
        self.git(root, 'add', '--all')
        (root / name).write_bytes(b'raw\r\ncontext\n@@ -not a header\x1b')
        (root / 'remove').unlink()
        (root / 'mode').chmod(0o755)
        (root / 'binary').write_text('text')
        (root / 'huge').write_text('short')
        (root / 'new file').write_text('addition')
        (root / 'empty').touch()
        (root / 'lines').write_bytes(b'\n' * 8192)
        (root / 'intent').write_text('pending')
        self.git(root, 'add', '-N', 'intent')
        self.conflict(root)
        (root / 'conflict').write_text('unresolved')
        def stored():
            return {p.relative_to(root) for p in (root / '.git/objects').rglob('*')}, (root / '.git/index').read_bytes()
        before = stored()
        page = json.loads(self.cli('working', project, pin))
        rows = {base64.b64decode(r['path']['bytes']).decode(): r for r in page['working']}
        def compare(path, failure=None):
            row = rows[path]
            key = dict(path=row['path']['bytes'], version=row['version'] or row['deletion'])
            data = json.loads(self.cli('working-diff', project, pin, data=json.dumps(key).encode(), failure=failure))
            if not failure:
                self.assertEqual(data['selection'], key)
                self.assertEqual(data['before'], row['indexObject'])
                self.assertEqual(data['after'], row['version'])
            return data
        result = compare(name)
        self.assertEqual(result['before']['oid'], self.git(root, 'hash-object', '--stdin', data=b'index\ncontext\nold'))
        file_rows = json.loads(self.cli('files', project, data=b'{}'))['entries']
        selected = next(row for row in file_rows if row['name']['bytes'] == rows[name]['path']['bytes'])
        self.assertEqual(selected['key']['version'], rows[name]['fileVersion'])
        self.assertIsNone(rows['remove']['fileVersion'])
        self.assertEqual(result['patch'], '@@ -1,3 +1,3 @@\n-index\n+raw\r\n context\n-old\n\\ No newline at end of file\n+@@ -not a header\x1b\n\\ No newline at end of file\n')
        self.assertEqual(compare('mode')['kind'], 'same_text')
        self.assertEqual(compare('binary')['kind'], 'binary')
        self.assertEqual(compare('huge')['kind'], 'too_large')
        self.assertEqual(compare('empty')['kind'], 'empty_file')
        self.assertEqual(compare('lines', 'Exhausted'), {'refused':'exhausted'})
        self.assertEqual(compare('conflict', 'Unsupported'), {'refused':'unsupported'})
        for path, line in [('new file', '+addition'), ('intent', '+pending'), ('remove', '-deleted')]:
            self.assertIn('\n' + line + '\n', compare(path)['patch'])
        self.assertEqual(stored(), before)
        (root / 'remove').write_text('back again')
        self.assertEqual(compare('remove', 'Stale'), {'refused': 'stale'})
        (root / name).write_text('changed since listing')
        self.assertEqual(compare(name, 'Stale'), {'refused': 'stale'})
        self.git(root, 'add', 'new file')
        self.assertEqual(compare('mode', 'Stale'), {'refused': 'stale'})

    def test_working_status_limits_never_imply_empty_or_partial_results(self):
        root = self.root / 'new'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'new')
        project = self.add(root)
        read = ('working', project, json.loads(self.cli('checkout', project))['pin'])
        for n in range(256):
            (root / str(n)).touch()
        status = json.loads(self.cli(*read))
        self.assertEqual({r['path']['display'] for r in status['working']}, {str(n) for n in range(256)})
        (root / 'one more').touch()
        self.assertEqual(json.loads(self.cli(*read, failure='Exhausted')), {'refused': 'exhausted'})

    def test_staged_unborn_sha256_limits_and_no_partial_index(self):
        root = self.root / 'new'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'new', '--object-format=sha256')
        project = self.add(root)
        read = ('staged', project, json.loads(self.cli('checkout', project))['pin'])
        empty = json.loads(self.cli(*read))
        self.assertIsNone(empty['base'])
        self.assertIsNone(empty['index'])
        self.assertEqual(empty['changes'], [])
        oid = self.git(root, 'hash-object', '-w', '--stdin', data=b'staged file')
        entries = ''.join(f'100644 {oid}\tpath-{n}\n' for n in range(256))
        self.git(root, 'update-index', '--index-info', data=entries.encode())
        changes = json.loads(self.cli(*read))['changes']
        self.assertEqual(len(changes), 256)
        self.assertTrue(all(r['staged']['oid'] == oid and r['base'] is None for r in changes))
        self.git(root, 'update-index', '--index-info', data=f'100644 {oid}\toverflow\n'.encode())
        self.assertEqual(json.loads(self.cli(*read, failure='Exhausted')), {'refused': 'exhausted'})
        with (root / '.git/index').open('wb') as file:
            file.truncate((64 << 20) + 1)
        self.cli(*read, failure='Exhausted')

    def test_foreground_tool_observation_rejects_a_same_name_successor_and_a_changed_desk(self):
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Toolbox')
        def gate(name):
            os.mkfifo(self.root / name)
            stream = open(self.root / name, 'r+b', buffering=0)
            self.addCleanup(stream.close)
            return stream
        first, second = gate('first'), gate('second')
        gate('background')
        target = self.cli('open', '--space', space, '--purpose', 'Compiler', '--', '/bin/sh', '-i', '-c', r'''
/usr/bin/python3 -c 'print("background-ready", flush=True); input()' <background &
printf '\033]0;private-caption\007'
/bin/cat <first
/bin/cat <second
read keep
''', 'private-argument')
        first.write(b'first-ready\n')
        self.cli('wait-output', target, '3', '--screen', 'first-ready')
        self.cli('wait-output', target, '3', '--screen', 'background-ready')
        original = json.loads(self.cli('jobs', target))
        background, = [p for p in original['processes'] if (p['executable'] or '').startswith('python')]
        self.assertNotEqual(background['group'], original['status']['foreground'])
        grants = self.status(target)['grants']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        ui = sp.Popen([self.bin / 'gentrix-qt-test', '--project-tools', origin, target],
                      cwd=self.root, env=env, stdout=sp.PIPE)
        self.addCleanup(stop, ui)
        until(ui.stdout.fileno(), b'check-successor')
        first.close()
        second.write(b'second-ready\n')
        self.cli('wait-output', target, '3', '--screen', 'second-ready')
        successor = json.loads(self.cli('jobs', target))
        self.assertNotEqual(original['status']['foreground'], successor['status']['foreground'])
        (self.root / 'second-ready').touch()
        result = ui.communicate(timeout=20)[0]
        self.assertEqual(ui.returncode, 0, result.decode())
        self.assertEqual(self.status(target)['grants'], grants)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')

    def test_project_visits_restore_two_lists_filter_and_exact_pane_without_reopening_a_branch(self):
        origin = self.cli('open', '--', '/bin/cat')
        studio = self.cli('space-new', 'Studio')
        for i in range(15):
            root = self.root / f'Tree {i:02}' / 'work'
            root.mkdir(parents=True)
            project = self.add(root)
        self.git(root, 'init', '-q', '-b', 'feature/one')
        peers = [self.cli('project-open', project, studio) for _ in range(17)]
        grants = {p: self.status(p)['grants'] for p in peers}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-visits', origin, project, peers[-1], peers[0], root / '.git/HEAD'],
               cwd=self.root, env=env, timeout=30, check=True)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual({p: self.status(p)['grants'] for p in peers}, grants)
        self.assertEqual(len(json.loads(self.cli('list'))), len(peers) + 2)

    def test_project_refresh_preserves_independent_reading_places_and_revokes_moved_selection(self):
        origin = self.cli('open', '--', '/bin/cat')
        source = self.cli('space-new', 'Source')
        destination = self.cli('space-new', 'Destination')
        projects = []
        for i in range(14):
            folder = self.root / f'Tree {i:02}' / 'work'
            folder.mkdir(parents=True)
            projects.append(self.add(folder))
        project = projects[-1]
        others = [self.cli('project-open', project, source) for _ in range(16)]
        selected = json.loads(self.cli('address', others[-1]))
        before = {row['target']['pane']: row['grants'] for row in json.loads(self.cli('list'))}
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--refresh-projects', origin, project, others[0], others[-1],
                selected['tab'], source, destination], cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(json.loads(self.cli('address', others[-1]))['space'], destination)
        after = {row['target']['pane']: row['grants'] for row in json.loads(self.cli('list'))}
        self.assertEqual({p: after[p] for p in others}, {p: before[p] for p in others})
        incoming, = after.keys() - before.keys()
        self.assertEqual(after[incoming]['writer']['generation'], '0')
        self.assertEqual(after[origin]['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', origin), 'draft-kept')

    def test_worktree_keyboard_review_and_save_do_not_start_a_shell(self):
        project, main, link = self.registrations()
        self.conflict(link)
        (link / 'untracked note').write_text('private untracked bytes')
        (link / 'test_runner.py').touch()
        (link / 'zzz.generated.js').write_text('generated output')
        self.git(link, 'add', '--', 'zzz.generated.js')
        (link / 'zzz.generated.js').write_text('generated   output')
        first = b'first\n' + b'stable\n' * 12 + b'last\n'
        additions = b'wide ' + b'x' * 260 + b'\n' + b'extra\n' * 34
        second = b'changed\n' + additions + b'stable\n' * 12 + b'@@ -not-a-hunk\x1b'
        (link / 'working edits').write_bytes(first)
        self.git(link, 'add', 'working edits')
        (link / 'working edits').write_bytes(second)
        versions = [self.git(link, 'hash-object', '-w', '--stdin', data=data) for data in [first, second]]
        self.git(link, 'update-index', '--index-info', data=''.join(
            f'100644 {oid} {i}\tversions\n' for i, oid in enumerate(versions, 2)).encode())
        pane = self.cli('open', '--', '/bin/cat')
        before = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--worktrees', pane, project, link],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual({p['root'] for p in self.projects()}, {str(main), str(link)})
        self.assertEqual(before, self.layout())
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertIn('private draft', self.cli('capture', pane))
        self.assertIn('private', self.git(main, 'worktree', 'list', '--porcelain'))

    def test_checkout_never_follows_parent_metadata_links_or_broken_base(self):
        repo = self.root / 'parent'
        child = repo / 'child'
        child.mkdir(parents=True)
        self.git(repo, 'init', '-q', '-b', 'main', '--object-format=sha256')
        root_id, child_id = self.add(repo), self.add(child)
        self.assertIsNone(json.loads(self.cli('checkout', child_id))['checkout'])
        self.assertEqual(json.loads(self.cli('checkout', root_id))['checkout']['objectFormat'], 'sha256')
        (child / '.git').symlink_to(repo / '.git')
        self.cli('checkout', child_id, failure='Denied')
        (child / '.git').unlink()
        os.mkfifo(child / '.git')
        self.cli('checkout', child_id, failure='Denied')
        (repo / '.git/refs/heads/main').write_text('a' * 64 + '\n')
        self.cli('checkout', root_id, failure='Invalid')
        (repo / '.git').chmod(0o777)
        self.cli('checkout', root_id, failure='Denied')

    def init_plan(self, project, branch='main', failure=None):
        owner = self.layout()['instance']
        raw = self.cli('project-init', 'review', project, branch, '--instance', owner['boot'], owner['keeper'],
                       failure=failure)
        if not failure:
            return json.loads(raw)

    def init_action(self, plan, verb='apply', failure=None):
        request = plan['request']
        owner = request['instance']
        raw = self.cli('project-init', verb, plan['review'], '--instance', owner['boot'], owner['keeper'],
                       data=json.dumps(request).encode(), failure=failure)
        if not failure:
            return json.loads(raw)

    def test_project_init_publishes_only_the_literal_unborn_branch_once(self):
        root = self.root / 'private work'
        root.mkdir()
        draft = root / 'draft'
        draft.write_bytes(b'local\0bytes\n')
        (root / '.gitattributes').write_text('draft filter=local\n')
        (root / 'link').symlink_to('../outside')
        project = self.add(root)
        before = self.layout()
        plain = json.loads(self.cli('checkout', project))
        self.assertIsNone(plain['checkout'])
        marker = self.root / 'executed'
        branch = f'topic/$HOME;$(touch${{IFS}}{marker})'
        template = self.root / 'template'
        (template / 'hooks').mkdir(parents=True)
        (template / 'copied').write_text('private template')
        hook = template / 'hooks/post-checkout'
        hook.write_text(f'#!/bin/sh\ntouch {marker}\n')
        hook.chmod(0o700)
        (self.root / '.gitconfig').write_text(
            f'[init]\n templateDir = {template}\n defaultBranch = wrong\n'
            f'[core]\n hooksPath = {hook.parent}\n[filter "local"]\n clean = touch {marker}\n')
        redirect = self.root / 'other.git'
        self.env.update(GIT_DIR=str(redirect), GIT_WORK_TREE=str(self.root), GIT_TEMPLATE_DIR=str(template),
                        GIT_TRACE=str(marker))
        plan = self.init_plan(project, branch)
        request = plan['request']
        op = request['operation']
        self.assertRegex(op, '^[0-9a-f]{32}$')
        self.assertRegex(request['previous'], '^[0-9a-f]{32}$')
        self.assertEqual(request['instance'], before['instance'])
        self.assertEqual(request['project'], plain['project'])
        self.assertEqual(request['stage'], str(root / ('.gentrix-init-' + op)))
        self.assertEqual(request['branch'], branch)
        expected = dict(operation=op, root=str(root), branch=branch, state='published')
        self.assertEqual(self.init_action(plan, 'inspect'), dict(expected, state='missing'))
        files = {'draft', '.gitattributes', 'link'}
        self.assertEqual(set(os.listdir(root)), files)
        with ThreadPoolExecutor(3) as pool:
            replies = list(pool.map(self.init_action, [plan] * 3))
        self.assertIn(expected, replies)
        self.assertLessEqual({reply['state'] for reply in replies}, {'published', 'unknown'})
        self.assertEqual(self.init_action(plan, 'inspect'), expected)
        self.restart()
        self.assertEqual(self.init_action(plan), expected)
        self.assertEqual(set(os.listdir(root)), files | {'.git'})
        self.assertEqual(draft.read_bytes(), b'local\0bytes\n')
        self.assertEqual(os.readlink(root / 'link'), '../outside')
        self.assertFalse(marker.exists() or redirect.exists())
        self.assertFalse((root / '.git/copied').exists() or (root / '.git/hooks/post-checkout').exists())
        for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_TEMPLATE_DIR', 'GIT_TRACE'):
            del self.env[key]
        self.assertEqual(self.git(root, 'symbolic-ref', 'HEAD'), 'refs/heads/' + branch)
        self.assertEqual(self.git(root, 'for-each-ref'), '')
        self.assertEqual(self.git(root, 'ls-files'), '')
        self.assertEqual(self.git(root, 'remote'), '')
        checkout = json.loads(self.cli('checkout', project))['checkout']
        self.assertEqual(checkout['branch'], 'refs/heads/' + branch)
        self.assertIsNone(checkout['commit'])
        self.assertEqual([p['id'] for p in self.projects()], [project])
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.init_plan(project, failure='Conflict')
        # Neither a missing .git nor another unborn repository on that exact
        # branch grants permission to initialize the project again.
        (root / '.git').rename(self.root / 'kept')
        self.assertEqual(self.init_action(plan)['state'], 'changed')
        self.assertEqual(set(os.listdir(root)), files)
        self.git(root, 'init', '-q', '-b', branch)
        self.assertEqual(self.init_action(plan, 'inspect')['state'], 'changed')
        self.assertEqual(self.init_action(plan)['state'], 'changed')

    def test_project_init_validates_short_branch_bytes_and_binds_the_review(self):
        root = self.root / 'plain'
        root.mkdir()
        project = self.add(root)
        longest = 'topic/' + 'é' * 124 + 'x'
        for branch in ('', 'HEAD', '@', 'refs/heads/main', 'refs/topic', '-flag', 'bad name', 'x\n', 'a\u202eb',
                       'a..b', 'a@{b', 'x//y', '.hidden', 'topic/.hidden', 'topic.lock/x', 'x/', 'x.', '/main',
                       'a~b', 'a^b', 'a:b', 'a?b', 'a*b', 'a[b', 'a\\b', longest + 'x'):
            with self.subTest(branch=branch):
                self.init_plan(project, branch, 'Invalid')
        plan = self.init_plan(project, longest)
        request = plan['request']
        for change in (dict(branch='other'), dict(operation=OP), dict(previous=OP), dict(stage=str(root / 'other')),
                       dict(project=dict(request['project'], root=str(self.root)))):
            self.init_action(dict(plan, request=dict(request, **change)), failure='Stale')
        self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(json.loads(self.cli('project-init', 'receipts'))['receipts'], [])
        self.assertEqual(self.init_action(plan)['state'], 'published')
        self.assertEqual(self.git(root, 'symbolic-ref', 'HEAD'), 'refs/heads/' + longest)

    def test_project_init_rechecks_permissions_markers_and_nested_saved_roots(self):
        for base in (self.root / 'state', self.root / 'gentrix'):
            protected = base / 'private'
            protected.mkdir()
            self.init_plan(self.add(protected), failure='Denied')
            self.assertEqual(list(protected.iterdir()), [])
        root = self.root / 'parent/work'
        root.mkdir(parents=True)
        project = self.add(root)
        plan = self.init_plan(project)
        root.chmod(0o770)
        self.init_plan(project, failure='Denied')
        self.init_action(plan, failure='Denied')
        root.chmod(0o700)
        for marker in (root / '.git', root.parent / '.git', self.root / '.git'):
            marker.symlink_to('absent')
            self.init_plan(project, failure='Conflict')
            self.init_action(plan, failure='Conflict')
            self.assertEqual(os.readlink(marker), 'absent')
            marker.unlink()
            marker.write_text('not a repository')
            self.init_action(plan, failure='Conflict')
            self.assertEqual(marker.read_text(), 'not a repository')
            marker.unlink()
        nested = root / 'also saved'
        nested.mkdir()
        child = self.add(nested)
        self.init_action(plan, failure='Conflict')
        for saved in (project, child):
            self.init_plan(saved, failure='Conflict')
        self.assertEqual(list(root.iterdir()), [nested])
        self.assertEqual(list(nested.iterdir()), [])

    def test_project_init_never_replaces_a_stage_or_initializes_a_substituted_root(self):
        root = self.root / 'work'
        root.mkdir()
        project = self.add(root)
        plan = self.init_plan(project)
        stage = root / ('.gentrix-init-' + plan['request']['operation'])
        stage.mkdir()
        (stage / 'draft').write_text('unrelated')
        self.init_action(plan, failure='Conflict')
        self.assertEqual(list(root.iterdir()), [stage])
        self.assertEqual((stage / 'draft').read_text(), 'unrelated')
        fresh = self.init_plan(project)
        original = root.rename(self.root / 'original')
        root.mkdir()
        self.init_action(fresh, failure='Stale')
        self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(list(original.iterdir()), [original / stage.name])

    def test_project_init_replay_checks_unborn_head_but_offline_verify_checks_both_directories(self):
        root = self.root / 'private repository'
        root.mkdir()
        project = self.add(root)
        plan = self.init_plan(project, 'private/branch')
        result = self.init_action(plan)
        op = result['operation']
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/other')
        self.assertEqual(self.init_action(plan, 'inspect')['state'], 'changed')
        self.assertEqual(self.init_action(plan)['state'], 'changed')
        self.assertEqual(self.git(root, 'symbolic-ref', 'HEAD'), 'refs/heads/other')
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/private/branch')
        self.git(root, 'fast-import', '--quiet', data=b'commit refs/heads/private/branch\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        commit = self.git(root, 'rev-parse', 'HEAD')
        self.assertEqual(self.init_action(plan, 'inspect')['state'], 'changed')
        self.assertEqual(self.init_action(plan)['state'], 'changed')
        self.assertEqual(self.git(root, 'rev-parse', 'HEAD'), commit)
        (root / 'draft').write_text('later work')
        record = self.root / 'state/gentrix-desktop/project-inits'
        raw = record.read_bytes()
        self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        self.restart(cold=True)
        stop(self.node)
        stop(self.keeper)
        history = self.cli('project-init', 'receipts')
        for private in (str(root), root.name, result['branch']):
            self.assertNotIn(private.encode(), raw)
            self.assertNotIn(private, history)
        row, = json.loads(history)['receipts']
        self.assertEqual((row['operation'], row['state']), (op, 'published'))
        verify = ('project-init', 'verify', op, root)
        self.assertEqual(json.loads(self.cli(*verify)), dict(operation=op, root=str(root), receipt='published'))
        self.cli('project-init', 'verify', OP, root, failure='Missing')
        self.cli('project-init', 'verify', op, self.root, failure='Stale')
        kept = (root / '.git').rename(self.root / 'kept')
        self.git(root, 'init', '-q', '-b', 'private/branch')
        self.cli(*verify, failure='Stale')
        original = root.rename(self.root / 'original')
        root.mkdir()
        kept.rename(root / '.git')
        self.cli(*verify, failure='Stale')
        self.assertEqual((original / 'draft').read_text(), 'later work')
        self.assertEqual(record.read_bytes(), raw)

    def test_project_init_unknown_is_never_upgraded_or_retried(self):
        root = self.root / 'uncertain'
        root.mkdir()
        plan = self.init_plan(self.add(root))
        result = self.init_action(plan)
        # Simulate interruption after publication but before the final journal update.
        record = self.root / 'state/gentrix-desktop/project-inits'
        book = json.loads(record.read_bytes()[32:])
        book['v1'][0]['state'] = 'unknown'
        body = json.dumps(book).encode()
        raw = hashlib.sha256(body).digest() + body
        record.write_bytes(raw)
        self.assertEqual(self.init_action(plan, 'inspect')['state'], 'unknown')
        self.assertEqual(self.init_action(plan)['state'], 'unknown')
        kept = (root / '.git').rename(self.root / 'kept')
        self.assertEqual(self.init_action(plan)['state'], 'unknown')
        self.assertEqual(list(root.iterdir()), [])
        kept.rename(root / '.git')
        self.restart(cold=True)
        stop(self.node)
        stop(self.keeper)
        row, = json.loads(self.cli('project-init', 'receipts'))['receipts']
        self.assertEqual(row['state'], 'unknown')
        verify = ('project-init', 'verify', result['operation'], root)
        self.assertEqual(json.loads(self.cli(*verify))['receipt'], 'unknown')
        self.assertEqual(record.read_bytes(), raw)
        record.write_bytes(raw[:-1])
        self.cli(*verify, failure='StorageBlocked')
        self.assertEqual(record.read_bytes(), raw[:-1])

    def test_project_init_promoted_scratch_keeps_the_task_and_draft(self):
        source = self.scratch_source(self.root)
        root = self.root / os.path.basename(source[2])
        pane = self.scratch_task(self.layout()['space'], source)
        address = json.loads(self.cli('address', pane))
        offer = self.promotion_review(address)
        project = self.cli('project-add', root, offer['projectReview']['review'], '--operation', offer['operation'])
        self.promote(self.promotion_review(address))
        self.cli('send', pane, data=b'echo retained-draft')
        self.cli('wait-output', pane, '3', '--screen', 'retained-draft')
        before = self.layout()
        target = json.loads(self.cli('address', pane))
        self.assertFalse((root / '.git').exists())
        self.assertEqual(self.init_action(self.init_plan(project))['state'], 'published')
        self.assertEqual(self.git(root, 'symbolic-ref', 'HEAD'), 'refs/heads/main')
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('address', pane)), target)
        self.assertIn('retained-draft', self.cli('capture', pane))
        self.assertEqual([p['id'] for p in self.projects()], [project])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def clone_fixture(self, fmt='sha1'):
        source = self.root / ('source ' + fmt)
        source.mkdir()
        self.git(source, 'init', '-q', '--object-format=' + fmt, '-b', 'topic/local')
        self.git(source, 'fast-import', '--quiet', data=b'''commit refs/heads/topic/local
committer A <a@example.invalid> 1000000000 +0000
data 4
base
M 100644 inline note
data 10
committed

commit refs/heads/topic/local
committer A <a@example.invalid> 1000000001 +0000
data 4
next
M 100644 inline .gitattributes
data 15
* filter=local

commit refs/heads/other
committer A <a@example.invalid> 1000000002 +0000
data 4
side
M 100644 inline unrelated
data 11
not copied

done
''')
        self.git(source, 'reset', '--hard', '-q')
        return source, self.add(source)

    def test_new_project_folder_never_confuses_creation_with_adoption_or_a_scratch_launch(self):
        initial = self.layout()
        owner = initial['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        base = self.root / 'private work'
        base.mkdir()
        name = 'Équipe $(touch unexpected); $HOME'
        root = base / name
        plan = json.loads(self.cli('project-folder', 'review', base, name, *guard))
        request = plan['request']
        self.assertEqual(request['root'], str(root))
        op = request['operation']
        def send(verb='apply', failure=None, value=request):
            raw = self.cli('project-folder', verb, plan['review'], *guard, data=json.dumps(value).encode(), failure=failure)
            if not failure:
                return json.loads(raw)
        send(failure='Stale', value=dict(request, root=str(base / 'changed')))
        self.scratch_action(plan, failure='Stale')
        self.assertEqual(send('inspect')['state'], 'missing')
        self.assertFalse(root.exists())
        with ThreadPoolExecutor(3) as pool:
            replies = [f.result() for f in [pool.submit(send) for _ in range(3)]]
        self.assertIn(dict(operation=op, root=str(root), state='published'), replies)
        self.assertTrue(all(row['state'] in ('published', 'unknown') for row in replies))
        self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
        self.assertEqual(list(base.iterdir()), [root])
        self.assertEqual(list(root.iterdir()), [])
        self.assertFalse((self.root / 'unexpected').exists())
        self.assertEqual(self.projects(), [])
        self.assertEqual(self.layout(), initial)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.cli('scratch', 'verify', op, root, failure='Missing')
        self.assertFalse(json.loads(self.cli('scratch', 'receipts'))['receipts'])
        self.assertNotIn(str(base), self.cli('project-folder', 'receipts'))
        record = self.root / 'state/gentrix-desktop/project-folders'
        self.assertNotIn(os.fsencode(name), record.read_bytes())
        self.assertIn('project-folders', self.cli('footprint', '--device'))
        self.restart()
        self.assertEqual(send('inspect'), send())
        adoption = ('project-folder', 'adoption', op, root, *guard)
        offer = json.loads(self.cli(*adoption))
        self.assertEqual(offer, dict(operation=op, projectReview=self.review(root)))
        note = root / 'private file'
        note.write_text('keep')
        original = root.rename(base / 'kept')
        root.mkdir()
        self.cli(*adoption, failure='Stale')
        self.cli('project-add', root, offer['projectReview']['review'], failure='Stale')
        self.assertEqual(send()['state'], 'changed')
        self.assertEqual(list(root.iterdir()), [])
        root.rmdir()
        original.rename(root)
        project = self.cli('project-add', root, offer['projectReview']['review'])
        self.assertEqual(json.loads(self.cli(*adoption))['projectReview']['existing'], project)
        self.assertEqual(note.read_text(), 'keep')
        self.assertEqual(self.layout(), initial)
        stop(self.node)
        stop(self.keeper)
        self.assertEqual(json.loads(self.cli('project-folder', 'verify', op, root))['receipt'], 'published')
        self.assertEqual(json.loads(self.cli('project-folder', 'receipts'))['receipts'][0]['operation'], op)

    def test_new_project_folder_restart_rechecks_publication_without_repeating_or_upgrading_unknown(self):
        saved = self.root / 'first'
        saved.mkdir()
        self.add(saved)
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        current, uncertain = self.root / 'known', self.root / 'not sure'
        for dest in (current, uncertain):
            plan = json.loads(self.cli('project-folder', 'review', self.root, dest.name, *guard))
            self.cli('project-folder', 'apply', plan['review'], *guard, data=json.dumps(plan['request']).encode())
            (dest / 'note').write_text('private work')
        log = self.root / 'state/gentrix-desktop/project-folders'
        data = json.loads(log.read_bytes()[32:])
        data['v1'][1]['state'] = 'unknown'
        body = json.dumps(data).encode()
        log.write_bytes(hashlib.sha256(body).digest() + body)
        self.restart(cold=True)
        unknown, published = json.loads(self.cli('project-folder', 'receipts'))['receipts']
        self.assertEqual(unknown['state'], 'unknown')
        origin = self.cli('open', '--', '/bin/cat')
        before = self.layout()
        guard = ['--instance', before['instance']['boot'], before['instance']['keeper']]
        self.cli('project-folder', 'adoption', unknown['operation'], uncertain, *guard, failure='Unknown')
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--folder-receipts', origin, published['operation'], current, uncertain],
               env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual({p['root'] for p in self.projects()}, {str(current), str(saved)})
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        for dest in (current, uncertain):
            self.assertEqual((dest / 'note').read_text(), 'private work')
        self.assertEqual(log.read_bytes()[32:], body)

    def test_new_project_folder_rejects_collisions_and_revalidates_the_owned_parent(self):
        owner = self.layout()['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        base = self.root / 'parent'
        base.mkdir()
        def review(name, failure=None, parent=base):
            raw = self.cli('project-folder', 'review', parent, name, *guard, failure=failure)
            if not failure:
                return json.loads(raw)
        for name in ('', ' ', '.', '..', '.git', '.GiT', '../elsewhere', '/root', 'a/b', 'bad\nname', 'a\u202eb', 'é' * 128):
            review(name, 'Invalid')
        review('é' * 127 + 'a')
        review('inside', 'Denied', self.root / 'state')
        alias = self.root / 'alias'
        alias.symlink_to(base)
        review('work', 'Denied', alias)
        def publish(plan, reason):
            self.cli('project-folder', 'apply', plan['review'], *guard, data=json.dumps(plan['request']).encode(), failure=reason)
        first = review('work')
        root = base / 'work'
        root.symlink_to(self.root / 'absent')
        publish(first, 'Conflict')
        self.assertTrue(root.is_symlink())
        root.unlink()
        root.write_text('mine')
        publish(first, 'Conflict')
        self.assertEqual(root.read_text(), 'mine')
        root.unlink()
        base.chmod(0o777)
        publish(first, 'Denied')
        base.chmod(0o700)
        base.rename(self.root / 'previous')
        base.mkdir()
        publish(first, 'Stale')
        plan = review('work')
        (base / '.git').mkdir()
        publish(plan, 'Conflict')
        (base / '.git').rmdir()
        self.add(base)
        publish(plan, 'Conflict')
        self.assertFalse(root.exists())
        self.assertEqual(json.loads(self.cli('project-folder', 'receipts'))['receipts'], [])

    def test_initialize_a_plain_project_in_inspect_folder(self):
        path = self.root / 'saved plain folder'
        path.mkdir()
        project = self.add(path)
        (path / 'draft').write_text('private edits')
        pane = self.cli('open', '--', '/bin/cat')
        before = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--initialize-project', pane, path], env=env, cwd=self.root, timeout=32, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', pane), 'original-draft')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '1')
        saved, = self.projects()
        self.assertEqual(saved['id'], project)
        self.assertEqual((path / 'draft').read_text(), 'private edits')
        self.assertEqual(self.git(path, 'ls-files'), '')
        checkout = json.loads(self.cli('checkout', project))['checkout']
        self.assertIsNone(checkout['commit'])
        self.assertEqual(checkout['branch'], 'refs/heads/topic/new')
        result, = json.loads(self.cli('project-init', 'receipts'))['receipts']
        self.assertEqual(result['state'], 'published')

    def test_new_project_folder_cancel_replacement_and_lost_reply_precede_separate_adoption(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-folder', pane], env=env, cwd=self.root, timeout=30, check=True)
        project, = self.projects()
        self.assertEqual(project['root'], str(self.root / 'saved folder'))
        for name in ['saved folder', 'left alone', 'moved', 'replaced']:
            self.assertEqual(list((self.root / name).iterdir()), [])
        self.assertFalse((self.root / 'cancelled').exists())
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', pane), 'original-draft')
        self.assertEqual(len(json.loads(self.cli('project-folder', 'receipts'))['receipts']), 3)

    def scratch_plan(self, parent, failure=None):
        owner = self.layout()['instance']
        raw = self.cli('scratch', 'review', parent, '--instance', owner['boot'], owner['keeper'], failure=failure)
        if not failure:
            return json.loads(raw)

    def scratch_action(self, offer, verb='apply', failure=None):
        request = offer['request']
        owner = request['instance']
        raw = self.cli('scratch', verb, offer['review'], '--instance', owner['boot'], owner['keeper'],
                       data=json.dumps(request).encode(), failure=failure)
        if not failure:
            return json.loads(raw)

    def test_scratch_concurrent_creation_and_replay_never_adopt_overwrite_or_recreate(self):
        parent = self.root / 'my trials'
        parent.mkdir()
        before = self.layout()
        plan = self.scratch_plan(parent)
        request = plan['request']
        date = datetime.fromtimestamp(int(request['created']), timezone.utc).date()
        path = parent / f"Scratch-{date}-{request['operation']}"
        self.assertEqual(request['root'], str(path))
        self.assertEqual(self.scratch_action(plan, 'inspect')['state'], 'missing')
        self.assertFalse(path.exists())
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(self.scratch_action, [plan] * 4))
        states = {result['state'] for result in replies}
        self.assertIn('published', states)
        self.assertLessEqual(states, {'published', 'unknown'})
        self.assertEqual(list(parent.iterdir()), [path])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
        self.assertEqual(list(path.iterdir()), [])
        (path / 'notes').write_text('keep my edits')
        self.restart()
        self.assertEqual(self.scratch_action(plan), self.scratch_action(plan, 'inspect'))
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.projects(), [])
        self.assertEqual(json.loads(self.cli('list')), [])
        saved = parent / 'kept'
        path.rename(saved)
        self.assertEqual(self.scratch_action(plan)['state'], 'changed')
        self.assertFalse(path.exists())
        path.mkdir()
        self.assertEqual(self.scratch_action(plan)['state'], 'changed')
        self.assertEqual(list(path.iterdir()), [])
        self.assertEqual((saved / 'notes').read_text(), 'keep my edits')
        self.cli('scratch', 'verify', request['operation'], path, failure='Stale')

    def test_scratch_rechecks_ownership_destination_and_saved_roots_before_creation(self):
        parent = self.root / 'work'
        parent.mkdir()
        for protected in (self.root / 'state', self.root / 'gentrix'):
            self.scratch_plan(protected, 'Denied')
        link = self.root / 'shortcut'
        link.symlink_to(parent)
        self.scratch_plan(link, 'Denied')
        plan = self.scratch_plan(parent)
        parent.chmod(0o770)
        self.scratch_action(plan, failure='Denied')
        parent.chmod(0o700)
        path = parent / os.path.basename(plan['request']['root'])
        path.symlink_to(self.root / 'absent')
        self.scratch_action(plan, failure='Conflict')
        self.assertTrue(path.is_symlink())
        path.unlink()
        (self.root / '.git').write_text('untrusted marker')
        self.scratch_action(plan, failure='Conflict')
        (self.root / '.git').unlink()
        wrong = dict(plan, request=dict(plan['request'], root=str(parent / 'other')))
        self.scratch_action(wrong, failure='Stale')
        parent.rename(self.root / 'old')
        parent.mkdir()
        self.scratch_action(plan, failure='Stale')
        fresh = self.scratch_plan(parent)
        self.add(parent)
        self.scratch_action(fresh, failure='Conflict')
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(list((self.root / 'old').iterdir()), [])
        self.assertEqual(json.loads(self.cli('scratch', 'receipts'))['receipts'], [])

    def test_scratch_offline_unknown_witness_never_authorizes_a_shell_or_discloses_paths(self):
        space = self.cli('space-new', 'Work')
        plan = self.scratch_plan(self.root)
        result = self.scratch_action(plan)
        op, root = result['operation'], result['root']
        record = self.root / 'state/gentrix-desktop/scratch-folders'
        raw = record.read_bytes()
        self.assertNotIn(str(self.root).encode(), raw)
        self.assertNotIn(b'Scratch-', raw)
        self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        rows = json.loads(self.cli('footprint', '--device'))['desktop']['records']
        self.assertEqual(next(row['state'] for row in rows if row['name'] == record.name), 'measured')
        # Restore the durable point after identity capture but before final confirmation.
        book = json.loads(raw[32:])
        book['v1'][0]['state'] = 'unknown'
        body = json.dumps(book).encode()
        record.write_bytes(hashlib.sha256(body).digest() + body)
        self.assertEqual(self.scratch_action(plan)['state'], 'unknown')
        self.cli('directory-review', space, '--scratch', op, root, failure='Unknown')
        self.assertEqual(json.loads(self.cli('list')), [])
        stop(self.node)
        stop(self.keeper)
        self.assertNotIn(str(self.root), self.cli('scratch', 'receipts'))
        self.cli('scratch', 'verify', op, self.root, failure='Stale')
        self.assertEqual(json.loads(self.cli('scratch', 'verify', op, root))['receipt'], 'unknown')
        self.assertEqual(record.read_bytes()[32:], body)
        record.write_bytes(raw[:-1])
        self.cli('scratch', 'verify', op, root, failure='StorageBlocked')
        self.assertEqual(record.read_bytes(), raw[:-1])

    def test_scratch_directory_handoff_rechecks_the_identity_at_both_reviews(self):
        space = self.cli('space-new', 'Work')
        result = self.scratch_action(self.scratch_plan(self.root))
        root = self.root / os.path.basename(result['root'])
        source = ['--scratch', result['operation'], root]
        review = json.loads(self.cli('directory-review', space, *source))
        owner = review['instance']
        args = ['allocate', owner['boot'], owner['keeper'], space, review['layout'], *source, '--review', review['review']]
        moved = self.root / 'moved'
        root.rename(moved)
        root.mkdir()
        self.cli('directory-review', space, *source, failure='Scratch folder unavailable')
        self.cli(*args, failure='Scratch folder unavailable')
        self.assertEqual(json.loads(self.cli('list')), [])
        root.rmdir()
        moved.rename(root)
        pane = json.loads(self.cli(*args))['target']['pane']
        self.assertEqual(os.readlink(f"/proc/{self.status(pane)['pid']}/cwd"), str(root))
        self.assertEqual(self.projects(), [])

    def promotion_review(self, address, failure=None):
        owner = address['target']['instance']
        raw = self.cli('scratch', 'promote-review', 'task:' + address['task'], '--target', json.dumps(address['target']),
                       '--instance', owner['boot'], owner['keeper'], failure=failure)
        if not failure:
            return json.loads(raw)

    def promote(self, plan, failure=None):
        owner = plan['target']['instance']
        raw = self.cli('scratch', 'promote', plan['review'], '--instance', owner['boot'], owner['keeper'],
                       data=json.dumps(plan['request']).encode(), failure=failure)
        if not failure:
            return json.loads(raw)

    def test_promote_scratch_exact_tab_survives_lost_reply_and_restart_without_touching_jobs(self):
        from events import Events
        space = self.layout()['space']
        source = self.scratch_source(self.root)
        _, origin, root = source
        pane = self.scratch_task(space, source)
        address = json.loads(self.cli('address', pane))
        sibling = self.scratch_task(space, source)
        plain = self.cli('open', '--cwd', root, '--', '/bin/cat')
        self.promotion_review(json.loads(self.cli('address', plain)), failure='Missing')
        self.cli('send', pane, data=b'echo retained-draft')
        self.cli('wait-output', pane, '3', '--screen', 'retained-draft')
        note = self.root / os.path.basename(root) / 'not versioned'
        note.write_text('work stays here')
        before = self.layout()
        first = self.promotion_review(address)
        self.assertEqual((first['root'], first['origin']), (root, origin))
        self.assertIsNone(first['request'])
        self.assertIsNone(first['review'])
        project = self.cli('project-add', root, first['projectReview']['review'], '--operation', first['operation'])
        self.assertEqual(before, self.layout())
        self.assertEqual(len(json.loads(self.cli('search-folders', '--scratch'))['results']), 2)
        plan = self.promotion_review(address)
        op = plan['operation']
        self.assertEqual(plan['request']['project'], project)
        self.assertNotEqual(first['operation'], op)
        self.cli('inspect', op, failure='Missing')
        self.promote(dict(plan, request=dict(plan['request'], tab='4' * 32)), failure='Stale')
        guard = ['--instance', *[address['target']['instance'][k] for k in ('boot', 'keeper')]]
        rpc = Events.connect(self, ['events.subscribe', 'run.inspect', 'tab.inspect', 'task.resolve', 'project.inspect'])
        cursor = rpc(observe=dict(tab=address['tab']))['observation']['cursor']
        stream = json.loads(self.cli('events', '--tab', address['tab']))['resume']
        state = {p: self.status(p) for p in [pane, sibling, plain]}
        with ThreadPoolExecutor(2) as pool:
            replies = [pool.submit(self.promote, plan) for _ in range(2)]
            replies = [reply.result() for reply in replies]
        expected = dict(promoted_scratch=dict(request=plan['request'], revision='2'))
        self.assertEqual(replies, [expected, expected])
        self.assertNotIn(root, json.dumps(expected))
        self.assertEqual(json.loads(self.cli('inspect', op)), expected)
        self.assertEqual(json.loads(self.cli('receipt', op, *guard))['outcome'], expected)
        self.assertEqual(rpc(events=dict(after=cursor, millis=0)), {'refused': 'unsupported'})
        self.assertEqual(rpc(inspect=dict(operation=op)), {'refused': 'unsupported'})
        page = json.loads(self.cli('events', '--after', stream, '--explain'))
        promoted = [e for e in page['events'] if 'promoted' in e['activity']]
        self.assertEqual([e['activity']['promoted'] for e in promoted], [dict(operation=op, revision='2')])
        self.assertIn('Scratch tab bound to project', [e['title'] for e in page['explanations']])
        self.assertNotIn(root, json.dumps(page))
        self.assertEqual(json.loads(self.cli('address', pane)), dict(address, project=project, tabRevision='2'))
        self.assertIn('echo retained-draft', self.cli('capture', pane))
        for p, status in state.items():
            now = self.status(p)
            for k in ('target', 'pid', 'grants'):
                self.assertEqual(now[k], status[k])
        self.assertEqual(note.read_text(), 'work stays here')
        self.assertFalse((note.parent / '.git').exists())
        only, = json.loads(self.cli('search-folders', '--scratch'))['results']
        self.assertEqual(only['target']['pane'], sibling)
        self.promotion_review(address, failure='Stale')
        self.restart()
        self.assertEqual(self.promote(plan), expected)
        self.assertEqual(json.loads(self.cli('address', pane))['project'], project)
        self.cli('split', pane, 'right', '2', '--cwd', self.root, failure='inherits')
        new = self.cli('split', pane, 'right', '2', '--', '/bin/cat')
        child = json.loads(self.cli('address', new))
        self.assertEqual(child['project'], project)
        self.assertEqual(os.readlink(f"/proc/{self.status(new)['pid']}/cwd"), root)
        self.restart(cold=True)
        saved = json.loads(self.cli('saved'))['checkpoint']['layout']
        self.assertEqual({b['task'] for b in saved['tasks'] if b.get('project') == project},
                         {address['task'], child['task']})

    def test_promote_scratch_requires_every_pinned_sibling_and_current_cut(self):
        space = self.layout()['space']
        source = self.scratch_source(self.root)
        pane = self.scratch_task(space, source)
        address = json.loads(self.cli('address', pane))
        project = self.add(source[-1])
        plan = self.promotion_review(address)
        peer = self.cli('split', pane, 'below', '1', '--cwd', self.root, '--', '/bin/cat')
        self.promote(plan, failure='Stale')
        self.promotion_review(address, failure='Conflict')
        for p in (pane, peer):
            self.assertNotIn('project', json.loads(self.cli('address', p)))
        fresh = self.scratch_task(space, source)
        exact = json.loads(self.cli('address', fresh))
        split = (fresh, 'right', '1', '--cwd', source[-1])
        offer = json.loads(self.cli('directory-review', space, *split))
        owner = offer['instance']
        new = json.loads(self.cli('allocate', owner['boot'], owner['keeper'], space, offer['layout'], *split,
                                  '--review', offer['review']))['target']['pane']
        tab = self.promotion_review(exact)
        self.assertEqual([m['target']['pane'] for m in tab['members']], [fresh, new])
        self.promote(tab)
        for p in (fresh, new):
            current = json.loads(self.cli('address', p))
            self.assertEqual((current['project'], current['tabRevision']), (project, '3'))
        self.assertNotIn('project', json.loads(self.cli('address', pane)))

    def test_promote_scratch_fences_replaced_folders_held_tabs_and_competing_bindings(self):
        from events import Events
        space = self.layout()['space']
        source = self.scratch_source(self.root)
        pane = self.scratch_task(space, source)
        address = json.loads(self.cli('address', pane))
        project = self.add(source[-1])
        plan = self.promotion_review(address)
        action = dict(request=plan['request'], check=False)
        methods = ['project.promote', 'project.inspect', 'run.scratch']
        for missing in methods:
            with self.assertRaises(EOFError):
                Events.connect(self, [m for m in methods if m != missing])(promote_scratch=action)
        self.assertEqual(Events.connect(self, methods)(promote_scratch=action), {'refused': 'denied'})
        self.cli('inspect', plan['operation'], failure='Missing')
        path = self.root / os.path.basename(source[-1])
        kept = path.rename(self.root / 'kept')
        path.mkdir()
        self.promote(plan, failure='Stale')
        self.promotion_review(address, failure='Stale')
        self.assertNotIn('project', json.loads(self.cli('address', pane)))
        path.rmdir()
        kept.rename(path)
        attempt = self.promotion_review(address)
        self.cli('park', address['tab'], '1', 'unlimited')
        self.promote(attempt, failure='Stale')
        self.promotion_review(address, failure='Stale')
        self.assertNotIn('project', json.loads(self.cli('address', pane)))
        other = self.scratch_task(space, source)
        exact = json.loads(self.cli('address', other))
        choices = [self.promotion_review(exact) for _ in range(2)]
        self.promote(choices[1])
        self.promote(choices[0], failure='Stale')
        self.assertEqual(json.loads(self.cli('address', other))['project'], project)

    def clone_plan(self, project, dest, failure=None):
        owner = self.layout()['instance']
        raw = self.cli('project-clone', 'review', project, dest, '--instance', owner['boot'], owner['keeper'], failure=failure)
        if not failure:
            return json.loads(raw)

    def clone_action(self, plan, verb='apply', failure=None):
        request = plan['request']
        owner = request['instance']
        value = self.cli('project-clone', verb, plan['review'], '--instance', owner['boot'], owner['keeper'],
                         data=json.dumps(request).encode(), failure=failure)
        if not failure:
            return json.loads(value)

    def test_clone_publishes_only_committed_branch_history_without_local_config_or_setup(self):
        src, project = self.clone_fixture()
        self.git(src, 'tag', 'unrelated-tag', 'other')
        unrelated = self.git(src, 'rev-parse', 'other').strip()
        self.git(src, 'remote', 'add', 'origin', 'https://invalid.example/private.git')
        (src / 'note').write_text('private staged change')
        self.git(src, 'add', 'note')
        (src / 'note').write_text('private local change')
        (src / '.env').write_text('secret')
        marker = self.root / 'executed'
        hook = src / '.git/hooks/post-checkout'
        hook.write_text('#!/bin/sh\ntouch ' + str(marker) + '\n')
        hook.chmod(0o700)
        self.git(src, 'config', 'filter.local.smudge', 'touch ' + str(marker))
        self.git(src, 'config', 'core.hooksPath', str(hook.parent))
        self.git(src, 'config', 'core.fsmonitor', str(hook))
        (self.root / '.gitconfig').write_text(f'[core]\n hooksPath = {hook.parent}\n[filter "local"]\n smudge = touch {marker}\n')
        self.env.update(GIT_DIR=str(src / '.git'), GIT_TEMPLATE_DIR=str(src / '.git'), GIT_TRACE=str(marker))
        original = self.layout()
        dest = self.root / 'separate copy'
        before = (src / '.git/index').read_bytes()
        plan = self.clone_plan(project, dest)
        request = plan['request']
        self.assertFalse(dest.exists() or os.path.exists(request['stage']))
        self.assertEqual((request['project'], request['source'], request['root'], request['branch']),
                         (project, str(src), str(dest), 'refs/heads/topic/local'))
        self.assertEqual(self.clone_action(plan, 'inspect')['state'], 'missing')
        result = self.clone_action(plan)
        self.assertEqual(result['state'], 'published')
        self.assertEqual(self.clone_action(plan, 'inspect'), result)
        self.assertFalse(marker.exists())
        self.assertEqual(before, (src / '.git/index').read_bytes())
        self.assertEqual((src / 'note').read_text(), 'private local change')
        self.assertEqual((dest / 'note').read_text(), 'committed\n')
        self.assertEqual(dest.stat().st_mode & 0o777, 0o700)
        self.assertFalse((dest / '.env').exists() or (dest / '.git/hooks/post-checkout').exists())
        self.assertFalse((dest / '.git/objects/info/alternates').exists() or os.path.exists(request['stage']))
        self.assertNotIn('private.git', (dest / '.git/config').read_text())
        # The independent verifier must inspect the destination, not the
        # hostile GIT_DIR supplied to the copy operation.
        for key in ('GIT_DIR', 'GIT_TRACE', 'GIT_TEMPLATE_DIR'):
            del self.env[key]
        self.assertEqual(self.git(dest, 'rev-parse', 'HEAD').strip(), request['commit'])
        self.assertEqual(self.git(dest, 'rev-list', '--count', 'HEAD').strip(), '2')
        self.assertEqual(self.git(dest, 'for-each-ref', '--format=%(refname)').splitlines(), ['refs/heads/topic/local'])
        self.assertNotIn(unrelated, self.git(dest, 'cat-file', '--batch-all-objects', '--batch-check'))
        self.assertEqual(self.git(dest, 'status', '--porcelain'), '')
        self.assertEqual(self.git(dest, 'remote'), '')
        self.assertEqual(self.projects()[0]['id'], project)
        self.assertEqual(len(self.projects()), 1)
        review = result['projectReview']
        self.assertEqual(review, self.review(dest))
        self.cli('project-add', review['source'], review['review'])
        self.assertIsNone(self.clone_action(plan, 'inspect')['projectReview'])
        self.assertEqual(self.layout(), original)
        self.assertEqual(json.loads(self.cli('list')), [])
        journal = (self.root / 'state/gentrix-desktop/project-clones').read_bytes()
        for private in [str(src), str(dest), request['branch'], request['commit']]:
            self.assertNotIn(private.encode(), journal)

    def test_clone_receipt_can_verify_the_exact_destination_offline_without_recording_paths(self):
        self.assertEqual(json.loads(self.cli('project-clone', 'receipts')), {'present': False, 'receipts': []})
        src, project = self.clone_fixture()
        dest = self.root / 'unique private copy'
        plan = self.clone_plan(project, dest)
        request = plan['request']
        self.clone_action(plan)
        other = self.root / 'second'
        duplicate = self.clone_plan(project, other)
        self.clone_action(duplicate)
        log = self.root / 'state/gentrix-desktop/project-clones'
        raw = log.read_bytes()
        for private in [str(dest), str(src), str(other), request['commit'], request['branch']]:
            self.assertNotIn(private.encode(), raw)
        stop(self.node)
        stop(self.keeper)
        history = json.loads(self.cli('project-clone', 'receipts'))
        self.assertEqual([r['operation'] for r in history['receipts']], [duplicate['request']['operation'], request['operation']])
        row = history['receipts'][-1]
        self.assertEqual((row['state'], row['checkable']), ('published', True))
        self.assertGreater(int(row['startedUnixMs']), 0)
        args = ('project-clone', 'verify', request['operation'])
        self.cli(*args, other, failure='Stale')
        self.cli('project-clone', 'verify', OP, dest, failure='Missing')
        self.assertEqual(json.loads(self.cli(*args, dest)), dict(operation=request['operation'], root=str(dest),
            branch=request['branch'], commit=request['commit'], receipt='published', projectReview=None))
        (dest / 'note').write_text('keep local edits')
        self.git(dest, 'switch', '-q', '-c', 'same-commit')
        self.cli(*args, dest, failure='Stale')
        self.git(dest, 'switch', '-q', 'topic/local')
        self.assertEqual(json.loads(self.cli(*args, dest))['receipt'], 'published')
        # A different repository at the same path and same commit isn't the copy.
        (dest / '.git').rename(self.root / 'kept-meta')
        (other / '.git').rename(dest / '.git')
        self.cli(*args, dest, failure='Stale')
        dest.rename(self.root / 'moved')
        self.cli(*args, dest, failure='Missing')
        self.cli(*args, self.root / 'moved', failure='Stale')
        self.assertEqual(log.read_bytes(), raw)
        log.write_bytes(raw[:-1])
        self.cli('project-clone', 'receipts', failure='StorageBlocked')
        self.cli(*args, dest, failure='StorageBlocked')
        self.assertEqual(log.read_bytes(), raw[:-1])

    def test_clone_restart_preserves_unknown_publication_and_legacy_receipts_without_inventing_success(self):
        src, project = self.clone_fixture()
        dest = self.root / 'verified'
        first = self.clone_plan(project, dest)
        self.clone_action(first)
        older = self.clone_plan(project, self.root / 'legacy')
        self.clone_action(older)
        log = self.root / 'state/gentrix-desktop/project-clones'
        data = json.loads(log.read_bytes()[32:])
        # Restore the last durable record from just before rename: the folder
        # is present, the copy was verified, the publisher never confirmed it.
        data['v1'][0]['state'] = 'unknown'
        for key in ['witness', 'started']:
            del data['v1'][1][key]
        body = json.dumps(data).encode()
        log.write_bytes(hashlib.sha256(body).digest() + body)
        self.assertEqual(self.clone_action(first)['state'], 'unknown')
        self.assertEqual(self.clone_action(older, 'inspect')['state'], 'published')
        self.restart(cold=True)
        legacy, current = json.loads(self.cli('project-clone', 'receipts'))['receipts']
        self.assertEqual((legacy['checkable'], legacy['startedUnixMs']), (False, None))
        self.cli('project-clone', 'verify', legacy['operation'], self.root / 'legacy', failure='Unsupported')
        self.assertEqual((current['checkable'], current['state']), (True, 'unknown'))
        src.rename(self.root / 'source-moved')
        origin = self.cli('open', '--', '/bin/cat')
        before = self.layout()
        guard = ['--instance', before['instance']['boot'], before['instance']['keeper']]
        verify = ('project-clone', 'verify', current['operation'], dest, *guard)
        read = json.loads(self.cli(*verify))
        self.assertEqual(read['receipt'], 'unknown')
        self.assertEqual(read['projectReview'], self.review(dest))
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--copy-receipts', origin, current['operation'], dest],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        check = json.loads(self.cli(*verify))
        self.assertEqual(check['receipt'], 'unknown')
        self.assertEqual(check['projectReview']['existing'], self.review(dest)['existing'])
        self.assertIsNotNone(check['projectReview']['existing'])
        self.assertEqual(log.read_bytes()[32:], body)

    def test_clone_background_and_lost_reply_preserve_input_and_require_separate_save(self):
        source, project = self.clone_fixture()
        extra = self.root / 'twin' / source.name
        extra.mkdir(parents=True)
        other = self.add(extra)
        origin = self.cli('open', '--', '/bin/cat')
        dest = self.root / 'clone-local'
        layout = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--clone-project', origin, project, other, dest, source],
               env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual(self.layout(), layout)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        self.assertEqual((dest / 'note').read_text(), 'committed\n')
        self.assertEqual({p['root'] for p in self.projects()}, {str(source), str(extra), str(dest)})
        self.assertFalse(any(self.root.glob('.gentrix-clone-*')))

    def test_clone_rechecks_parent_source_branch_and_destination_before_writing(self):
        src, project = self.clone_fixture()
        base = self.root / 'parent'
        base.mkdir()
        dest = base / 'copy'
        for path in ['relative', base / '.hidden', base / 'bad\nname', str(base) + '/../copy', str(dest) + '/']:
            self.clone_plan(project, path, 'Invalid')
        self.clone_plan(project, src / 'nested', 'Conflict')
        self.clone_plan(project, base, 'Conflict')
        link = self.root / 'linked'
        link.symlink_to(base)
        self.clone_plan(project, link / 'copy', 'Denied')
        plan = self.clone_plan(project, dest)
        dest.symlink_to('absent')
        self.clone_action(plan, failure='Conflict')
        self.assertEqual(os.readlink(dest), 'absent')
        dest.unlink()
        changed = json.loads(json.dumps(plan))
        changed['request']['root'] += '-different'
        self.clone_action(changed, failure='Stale')
        base.rename(self.root / 'previous')
        base.mkdir()
        self.clone_action(plan, failure='Stale')
        plan = self.clone_plan(project, dest)
        self.git(src, 'switch', '-q', '-c', 'same-commit')
        self.clone_action(plan, failure='Stale')
        plan = self.clone_plan(project, dest)
        self.git(src, 'reset', '--hard', 'HEAD^')
        self.clone_action(plan, failure='Stale')
        self.git(src, 'switch', '--detach', '-q')
        self.clone_plan(project, dest, 'Unsupported')
        plain = self.root / 'plain'
        plain.mkdir()
        empty = self.add(plain)
        self.clone_plan(empty, dest, 'Unsupported')
        self.git(plain, 'init', '-q', '-b', 'unborn')
        self.clone_plan(empty, dest, 'Unsupported')
        self.assertEqual(list(base.iterdir()), [])
        self.restart(cold=True)
        self.clone_action(plan, failure='Stale')

    def test_clone_keeps_partial_stages_private_and_never_adopts_failed_or_interrupted_history(self):
        src, project = self.clone_fixture()
        (src / '.gitattributes').write_text('* ident\n')
        self.git(src, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-am', 'ident')
        dest = self.root / 'cannot-expand'
        plan = self.clone_plan(project, dest)
        self.clone_action(plan, failure='Unsupported')
        self.assertFalse(dest.exists())
        self.assertEqual(os.stat(plan['request']['stage']).st_mode & 0o777, 0o700)
        self.assertEqual(self.clone_action(plan, 'inspect')['state'], 'failed')
        self.git(src, 'reset', '--hard', 'HEAD^')
        # A shallow source cannot supply the whole committed ancestry.
        (src / '.git/shallow').write_text(self.git(src, 'rev-parse', 'HEAD') + '\n')
        plan = self.clone_plan(project, dest)
        self.clone_action(plan, failure='Denied')
        self.assertFalse(dest.exists())
        self.assertEqual(self.clone_action(plan, 'inspect')['state'], 'failed')
        self.assertEqual([p['id'] for p in self.projects()], [project])

    def test_clone_receipt_replay_and_lost_ack_never_overwrite_or_recreate(self):
        src, project = self.clone_fixture('sha256')
        linked = self.root / 'linked'
        self.git(src, 'worktree', 'add', '-q', '-b', 'linked-branch', linked)
        ident = self.add(linked)
        dest = self.root / 'result'
        plan = self.clone_plan(ident, dest)
        request = plan['request']
        self.assertEqual(len(request['commit']), 64)
        self.assertEqual(request['branch'], 'refs/heads/linked-branch')
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: self.clone_action(plan)['state'], range(2)))
        self.assertIn('published', outcomes)
        self.assertTrue(set(outcomes) <= {'unknown', 'published'})
        self.assertEqual(self.git(dest, 'rev-parse', '--show-object-format').strip(), 'sha256')
        self.assertEqual(self.git(dest, 'branch', '--show-current').strip(), 'linked-branch')
        (dest / 'my work').write_text('keep')
        self.restart()
        receipt = self.clone_action(plan, 'inspect')
        self.assertEqual(receipt['state'], 'published')
        self.assertEqual(self.clone_action(plan), receipt)
        self.assertEqual((dest / 'my work').read_text(), 'keep')
        dest.rename(self.root / 'kept')
        self.assertEqual(self.clone_action(plan)['state'], 'changed')
        self.assertFalse(dest.exists())
        dest.mkdir()
        self.assertIsNone(self.clone_action(plan, 'inspect')['projectReview'])
        self.assertEqual(list(dest.iterdir()), [])
        other = self.root / 'other'
        blocked = self.clone_plan(project, other)
        stage = blocked['request']['stage']
        os.mkdir(stage)
        with open(stage + '/owned', 'w') as f:
            f.write('do not delete')
        self.clone_action(blocked, failure='Conflict')
        self.assertEqual(os.listdir(stage), ['owned'])
        os.rename(stage, stage + '.moved')
        self.assertEqual(self.clone_action(blocked)['state'], 'failed')
        self.assertFalse(other.exists() or os.path.exists(stage))

    def test_workspace_preview_discloses_locations_not_settings_and_never_runs_setup(self):
        original = self.layout()
        base, other = self.root / 'teams', self.root / 'outside'
        local = base / 'one'
        local.mkdir(parents=True)
        other.mkdir()
        (base / 'alias').symlink_to(local)
        (self.root / 'link').symlink_to(base)
        workspace = base / 'team.code-workspace'
        workspace.write_text('\ufeff' + r'''// two real folders, two aliases
        {"folders": [
          {"path": "one", "name": "Dev // \"test\" /* α */", "extra": "private-marker",},
          {"path":"alias"}, {"path":"../outside"},
          {"path": "''' + str(other) + '''"},
          {"path":"gone"}, {"uri":"ssh://private-marker", "path":"one"},
          {"path":"$HOME"}, {"path":"C:/Users"}, {"path":"~"},
          {"path":"a/${workspaceFolder}"}, {"path":"bad\\u202e"}, 42, // malformed
        ], /* setup is ignored */ "settings": {"token":"private-marker"},
        "tasks":{"command":"touch setup-ran"},"launch":{}, "extensions": [],
        "private-marker":"never-return-this", /* ok */ }''')
        args = ('project-import', 'link/team.code-workspace')
        raw = self.cli(*args)
        for secret in ['private-marker', 'never-return-this', 'touch setup-ran']:
            self.assertNotIn(secret, raw)
        data = json.loads(raw)
        self.assertEqual((data['base'], data['source']), (str(base), str(self.root / args[1])))
        self.assertEqual((data['ignored'], data['other']), (['settings', 'tasks', 'launch', 'extensions'], 1))
        rows = data['folders']
        self.assertEqual([r['state'] for r in rows], ['new', 'duplicate', 'new', 'duplicate', 'missing'] + ['unsupported'] * 7)
        self.assertEqual((rows[0]['alias'], rows[0]['root'], rows[0]['ignored']), ('Dev // "test" /* α */', str(local), 1))
        self.assertEqual([r['external'] for r in rows[:4]], [False, False, True, True])
        self.assertEqual([r['duplicate'] for r in rows[:4]], [None, 1, None, 3])
        self.assertTrue(all(r['pin'] is None for r in rows[5:]))
        self.assertEqual(self.projects(), [])
        review = json.loads(self.cli(*args, '--review', '3', rows[2]['pin']))
        self.assertEqual(review, self.review(base / '../outside'))
        saved = self.cli('project-add', review['source'], review['review'])
        self.cli(*args, '--review', '3', rows[2]['pin'], failure='Stale')
        self.assertEqual([(r['state'], r['existing']) for r in json.loads(self.cli(*args))['folders'][2:4]],
                         [('saved', saved)] * 2)
        other.rename(self.root / 'old')
        other.mkdir()
        self.assertEqual(json.loads(self.cli(*args))['folders'][2]['state'], 'conflict')
        self.assertFalse((self.root / 'setup-ran').exists())
        self.assertEqual(self.layout(), original)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_skipped_workspace_rows_hide_names_and_paths_and_cannot_offer_local_review(self):
        doc = self.root / 'private.code-workspace'
        mixed = dict(uri='ssh://private-marker', path='.', name='private-marker')
        folders = [mixed, dict(reversed(mixed.items())), {'path': 'https://private-marker/git'},
                   {'path': '//private-marker/share'}, {'path': 'C:\\private-marker'},
                   {'path': '${private-marker}'}, {'path': '~private-marker'},
                   {'path': 'private-marker\u202e'}, {'path': ''}, {'path': None},
                   {'name': 'private-marker'}, 'private-marker', {'path': '.'}, {'path': 'gone'}]
        doc.write_text(json.dumps({'folders': folders}))
        raw = self.cli('project-import', doc)
        self.assertNotIn('private-marker', raw)
        rows = json.loads(raw)['folders']
        self.assertEqual([r['reason'] for r in rows[:-2]], ['uri'] * 2 + ['non_local'] * 3 +
                         ['expansion'] * 2 + ['invalid_path'] * 3 + ['no_path', 'not_folder'])
        self.assertEqual(dict(rows[0], row=2), rows[1])
        for row in rows[:-2]:
            self.assertEqual(row['state'], 'unsupported')
            for field in ('alias', 'path', 'root', 'existing', 'duplicate', 'pin'):
                self.assertIsNone(row[field])
        new, missing = rows[-2:]
        self.assertEqual((new['state'], missing['state']), ('new', 'missing'))
        self.assertNotIn('reason', new)
        self.cli('project-import', doc, '--review', '2', new['pin'], failure='Stale')
        self.cli('project-import', doc, '--review', '1', missing['pin'], '--locate', self.root, failure='Stale')
        for value in ('//host/share', '/${workspaceFolder}', '/bad\\path'):
            self.cli('project-import', doc, '--review', '14', missing['pin'], '--locate', value, failure='Unsupported')
        self.assertEqual(self.projects(), [])

    def test_workspace_review_binds_row_file_keeper_missing_state_and_physical_folder(self):
        doc = self.root / 'pair.code-workspace'
        one, two, absent = [self.root / d for d in ['a', 'b', 'gone']]
        one.mkdir()
        two.mkdir()
        doc.write_text('{"folders":[{"path":"a"},{"path":"b"},{"path":"gone"}]}')
        args = ('project-import', doc)
        def pins():
            return [r['pin'] for r in json.loads(self.cli(*args))['folders']]
        def verify(n, pin, *extra, failure='Stale'):
            return self.cli(*args, '--review', str(n), pin, *extra, failure=failure)
        p, q, missing = pins()
        verify(1, q)
        verify(4, p)
        verify(1, p, '--locate', two, failure='Invalid')
        verify(3, missing)
        verify(3, missing, '--locate', 'a', failure='Invalid')
        fixed = json.loads(verify(3, missing, '--locate', one, failure=None))
        self.assertEqual(fixed, self.review(one))
        absent.mkdir()
        verify(3, missing, '--locate', one)
        absent.rmdir()
        doc.rename(self.root / 'original')
        doc.write_bytes((self.root / 'original').read_bytes())
        verify(1, p)
        p, q, missing = pins()
        doc.write_text(doc.read_text() + '// settings changed')
        verify(2, q)
        p, q, missing = pins()
        one.rename(self.root / 'moved')
        one.mkdir()
        verify(1, p)
        self.cli('project-add', one, fixed['review'], failure='Stale')
        self.add(two)
        verify(3, missing, '--locate', two, failure='Conflict')
        p = pins()[0]
        self.restart(cold=True)
        verify(1, p)
        self.assertEqual([r['root'] for r in self.projects()], [str(two)])

    def test_workspace_parser_fails_closed_without_partial_results(self):
        doc = self.root / 'broken.code-workspace'
        for text in ['{"folders": [ , ]}', '{"folders":[{"path":"."},,]}', '{"folders":[] /*',
                     '{"folders": [], "settings":{,}}', '{"folders":[{"path":"x","p\\u0061th":"y"}]}',
                     '{"folders":[],"folders":[]}', '{"folders":[],"settings":{"a":1/*comment*/2}}',
                     '{"folders":"."}', '[]', '{"folders":[],"a":"private-marker}']:
            doc.write_text(text)
            self.cli('project-import', doc, failure='Invalid')
        doc.write_bytes(b'{"folders":[]} // \xff')
        self.cli('project-import', doc, failure='Invalid')
        doc.write_text('{"folders":[{"path":"."}],"remoteAuthority":"remote"}')
        self.cli('project-import', doc, failure='Unsupported')
        doc.write_text(json.dumps({'folders': [{'path': '.'}] * 129}))
        self.cli('project-import', doc, failure='Exhausted')
        doc.write_text(json.dumps({'folders': [{'path': '.'}] * 128}).ljust(256 << 10))
        rows = json.loads(self.cli('project-import', doc))['folders']
        self.assertEqual((len(rows), rows[-1]['duplicate']), (128, 1))
        doc.write_text(doc.read_text() + ' ')
        self.cli('project-import', doc, failure='Exhausted')
        doc.unlink()
        os.mkfifo(doc)
        self.cli('project-import', doc, failure='Denied')
        doc.unlink()
        target = self.root / 'raw.json'
        target.write_text('{"folders":[]}')
        self.cli('project-import', target, failure='Invalid')
        doc.symlink_to(target)
        self.assertNotEqual(self.invoke('project-import', doc).returncode, 0)
        self.assertEqual(self.projects(), [])

    def test_workspace_native_preview_relocate_cancel_and_save_keep_terminal_input(self):
        root = self.root / 'team'
        (root / 'saved').mkdir(parents=True)
        (root / 'local').mkdir()
        replacement = self.root / 'renamed'
        replacement.mkdir()
        self.add(root / 'saved')
        doc = root / 'team.code-workspace'
        doc.write_text(json.dumps({'folders': [{'path':'saved', 'name':'New'}, {'path':'local','name':'API'},
            {'path':'./local'}, {'path':'missing'}, {'name':'not-for-preview','path':'local','uri':'private-remote'},
            {'path':'../renamed'}],
            'settings': {'password':'not-for-preview'}, 'tasks': {'command':'touch setup-ran'}}))
        before = doc.read_bytes()
        origin = self.cli('open', '--', '/bin/cat')
        layout = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--workspace-import', origin, doc, replacement],
               env=env, cwd=self.root, timeout=30, check=True)
        self.assertEqual({p['root'] for p in self.projects()}, {str(root / 'saved'), str(replacement)})
        self.assertEqual(doc.read_bytes(), before)
        self.assertFalse((self.root / 'setup-ran').exists())
        self.assertEqual(self.layout(), layout)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def test_discovery_reads_only_direct_markers_and_pins_the_review_not_the_name(self):
        base = self.root / 'collections'
        base.mkdir()
        original = self.layout()
        alias = self.root / 'alias'
        alias.symlink_to(base)
        main, linked = base / 'main', base / 'linked α'
        (main / '.git').mkdir(parents=True)
        linked.mkdir()
        (linked / '.git').write_text('gitdir: private-marker-text')
        setup = linked / 'setup.sh'
        setup.write_text('#!/bin/sh\ntouch setup-ran\n')
        setup.chmod(0o700)
        (base / 'nested/deeper/.git').mkdir(parents=True)
        (base / '.hidden/.git').mkdir(parents=True)
        (base / 'unsupported\nname/.git').mkdir(parents=True)
        os.makedirs(os.fsencode(base) + b'/raw-\xff/.git')
        (base / 'symlink').symlink_to(main)
        (base / 'indirect').mkdir()
        (base / 'indirect/.git').symlink_to(main / '.git')
        (base / 'pipe').mkdir()
        os.mkfifo(base / 'pipe/.git')
        saved = self.add(main)
        def scan():
            data = self.cli('project-discover', 'alias')
            self.assertNotIn('private-marker-text', data)
            return json.loads(data)
        first = scan()
        self.assertEqual((first['source'], first['root']), (str(alias), str(base)))
        self.assertEqual((first['scanned'], first['skipped']), (9, 6))
        row, known = first['candidates']
        self.assertEqual((known['name'], known['marker'], known['state'], known['existing'], known['pin']),
                         ('main', 'directory', 'saved', saved, None))
        self.assertEqual((row['name'], row['marker'], row['state']), (linked.name, 'file', 'new'))
        args = ('project-discover', alias, '--review', linked.name, row['pin'])
        review = json.loads(self.cli(*args))
        self.assertEqual(review, self.review(linked))
        for name in [main.name, '../collections/' + linked.name, 'symlink', '.hidden', 'nested/deeper']:
            self.cli('project-discover', alias, '--review', name, row['pin'], failure='Stale')
        alias.unlink()
        other = self.root / 'other'
        (other / linked.name / '.git').mkdir(parents=True)
        alias.symlink_to(other)
        self.cli(*args, failure='Stale')
        alias.unlink()
        alias.symlink_to(base)
        (linked / '.git').write_text('gitdir: changed')
        self.cli(*args, failure='Stale')
        new = scan()['candidates'][0]
        fresh = (*args[:-1], new['pin'])
        self.assertEqual(json.loads(self.cli(*fresh)), review)
        moved = linked.rename(self.root / 'moved')
        linked.symlink_to(moved)
        self.cli(*fresh, failure='Stale')
        linked.unlink()
        linked.mkdir()
        (linked / '.git').write_text('gitdir: changed')
        self.cli(*fresh, failure='Stale')
        self.cli('project-add', linked, review['review'], failure='Stale')
        main.rename(base / 'renamed')
        (main / '.git').mkdir(parents=True)
        for conflict in scan()['candidates'][1:]:
            self.assertEqual((conflict['state'], conflict['existing'], conflict['pin']), ('conflict', saved, None))
        self.assertFalse((moved / 'setup-ran').exists() or (self.root / 'setup-ran').exists())
        self.assertEqual([p['id'] for p in self.projects()], [saved])
        self.assertEqual(self.layout(), original)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_discovery_limits_never_return_a_partial_list_or_an_adoption_token(self):
        base = self.root / 'many'
        base.mkdir()
        self.assertEqual(json.loads(self.cli('project-discover', base))['candidates'], [])
        for i in range(64):
            (base / str(i) / '.git').mkdir(parents=True)
        rows = json.loads(self.cli('project-discover', base))['candidates']
        self.assertEqual({r['name'] for r in rows}, {str(i) for i in range(64)})
        self.cli('project-add', base / rows[0]['name'], rows[0]['pin'], failure='Stale')
        (base / 'overflow/.git').mkdir(parents=True)
        self.assertEqual(json.loads(self.cli('project-discover', base, failure='Exhausted')), {'refused':'exhausted'})
        (base / 'overflow/.git').rmdir()
        for i in range(65, 8192):
            (base / str(i)).touch()
        self.assertEqual(json.loads(self.cli('project-discover', base))['scanned'], 8192)
        (base / 'one more').touch()
        self.assertEqual(json.loads(self.cli('project-discover', base, failure='Exhausted')), {'refused':'exhausted'})
        self.assertEqual(self.projects(), [])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1', 'requires private user/mount namespaces')
    def test_discovery_does_not_cross_a_child_or_marker_bind_mount(self):
        if not self.private_mount_child(__file__):
            return
        base = self.root / 'base'
        target = self.root / 'separate'
        (target / '.git').mkdir(parents=True)
        child, marker = base / 'child', base / 'other/.git'
        child.mkdir(parents=True)
        marker.mkdir(parents=True)
        for mount in (child, marker):
            sp.run(['mount', '--bind', target, mount], check=True)
            self.addCleanup(sp.run, ['umount', mount], check=True)
        result = json.loads(self.cli('project-discover', base))
        self.assertEqual((result['candidates'], result['skipped']), ([], 2))

    def test_discover_review_cancel_and_save_leave_the_active_terminal_alone(self):
        folder = self.root / 'checkouts'
        for child in ('a', 'b', 'c', *(f'extra-{i}' for i in range(36))):
            (folder / child / '.git').mkdir(parents=True)
        self.add(folder / 'a')
        origin = self.cli('open', '--', '/bin/cat')
        before = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--discover-projects', origin, folder],
               env=env, cwd=self.root, timeout=25, check=True)
        self.assertEqual({p['root'] for p in self.projects()}, {str(folder / name) for name in ('a', 'b')})
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def repair_review(self, project, root, failure=None):
        owner = self.layout()['instance']
        result = self.cli('project-repair', 'review', project, root, '--instance', owner['boot'], owner['keeper'], failure=failure)
        if not failure:
            return json.loads(result)

    def repair_apply(self, plan, failure=None):
        request = plan['request']
        owner = request['instance']
        result = self.cli('project-repair', 'apply', plan['review'], '--instance', owner['boot'], owner['keeper'],
                          data=json.dumps(request).encode(), failure=failure)
        if not failure:
            return json.loads(result)

    def test_repair_preserves_running_shell_but_not_old_launch_draft_or_route_approval(self):
        root = self.root / 'before'
        root.mkdir()
        project = self.add(root)
        source = EXAMPLE.read_bytes().replace(b'"studio"', b'"local"')
        profile = json.loads(self.cli('config', 'plan', '-', data=source))
        self.cli('config', 'apply', '-', profile['plan'], data=source)
        match = json.loads(self.cli('route', 'review', 'atlas', project))
        self.cli('route', 'bind', 'atlas', project, match['review'])
        pane = self.cli('project-open', project, self.layout()['space'], '--operation', OP)
        before = self.layout()
        job = self.status(pane)
        draft = dict(folder=None, name='private', text='old approval')
        write = self.create_request(project, draft)
        self.assertEqual(write['root'], str(root))
        moved = root.rename(self.root / 'after $ move')
        root.mkdir()
        (root / 'unrelated').write_text('untouched')
        plan = self.repair_review(project, moved)
        request = plan['request']
        self.assertEqual((request['project']['id'], request['project']['root'], request['root']),
                         (project, str(root), str(moved)))
        self.assertEqual(self.projects()[0]['state'], 'changed')
        self.cli('inspect', request['operation'], failure='Missing')
        for change in [dict(root=str(root)), dict(operation=OP), dict(previous=OP)]:
            self.repair_apply(dict(plan, request=dict(request, **change)), 'Stale')
        self.assertEqual(self.repair_apply(plan), request)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.status(pane)['grants'], job['grants'])
        self.assertEqual(self.status(pane)['pid'], job['pid'])
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], job['target'])
        self.assertEqual(json.loads(self.cli('address', pane))['project'], project)
        self.assertEqual(json.loads(self.cli('route'))['routes'][0]['state'], 'review required')
        self.create_request(project, draft, write, 'Stale')
        self.assertEqual(self.create_request(project, draft)['root'], str(moved))
        self.assertEqual(list(moved.iterdir()), [])
        self.assertEqual((root / 'unrelated').read_text(), 'untouched')
        owner = before['instance']
        start = ('allocate', owner['boot'], owner['keeper'], before['space'], before['revision'], '--project', project)
        self.cli(*start, root, failure='Stale')
        self.assertFalse(json.loads(self.cli('reminders'))['reminders'])
        self.assertEqual(self.layout(), before)
        second = json.loads(self.cli(*start, moved))['target']['pane']
        self.assertEqual(os.readlink(f"/proc/{self.status(second)['pid']}/cwd"), str(moved))
        self.restart()
        self.assertEqual(self.status(pane)['pid'], job['pid'])
        self.assertEqual(self.projects(), [dict(id=project, root=str(moved), name=moved.name, state='available')])
        self.restart(cold=True)
        self.assertEqual(json.loads(self.cli('inspect', request['operation']))['project_relocated'], request)
        self.repair_apply(plan, 'Stale')
        self.assertEqual(self.projects()[0]['root'], str(moved))
        self.assertFalse(json.loads(self.cli('list')))

    def test_repair_scope_rechecks_only_this_project_and_replays_after_another_layout_edit(self):
        from layout import Layout
        root = self.root / 'before'
        root.mkdir()
        project = self.add(root)
        home = self.layout()['space']
        away = self.cli('space-new', 'Other space')
        pane = self.cli('project-open', project, home)
        split = self.cli('split', pane, 'right', '1', '--purpose', 'private-label', '--', '/bin/cat')
        held = self.cli('project-open', project, away)
        done = self.cli('project-open', project, home)
        removed = self.cli('split', done, 'below', '1', '--', '/bin/true')
        self.cli('wait', removed, '3')
        tab = self.layout()['tabs'][2]
        master, proc, _ = Layout.review(self, tab, removed, command='close-pane')
        os.write(master, f'close {removed}\n'.encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        self.cli('send', done, data=b'exit 0\n')
        self.cli('wait', done, '3')
        self.cli('park', tab['id'], '3', 'unlimited')
        tab = self.layout()['tabs'][2]
        master, proc, _ = Layout.review(self, tab, tab['hold']['operation'])
        os.write(master, f"end {tab['id']}\n".encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        twin = self.cli('open', '--cwd', root, '--', '/bin/cat')
        moved = root.rename(self.root / 'after')
        old = self.repair_review(project, moved)
        self.assertNotIn(twin, str(old))
        self.assertNotIn('private-label', str(old))
        held_tab = json.loads(self.cli('address', held))['tab']
        self.cli('park', held_tab, '1', 'unlimited')
        self.repair_apply(old, 'Stale')
        self.cli('inspect', old['request']['operation'], failure='Missing')
        plan = self.repair_review(project, moved)
        impact = plan['impact']
        self.assertIsNone(impact['interrupted'])
        self.assertEqual(impact['project'], project)
        self.assertEqual([(r['target']['pane'], r['space'], r['state']) for r in impact['tasks']],
                         [(pane, home, 'open'), (split, home, 'open'), (held, away, 'parked'),
                          (done, home, 'ended'), (removed, home, 'removed')])
        for item in impact['tasks']:
            current = json.loads(self.cli('address', 'task:' + item['task']))
            self.assertEqual((item['target'], item['tab']), (current['target'], current['tab']))
        self.cli('open', '--', '/bin/cat')
        self.assertEqual(self.repair_apply(plan), plan['request'])
        self.cli('split', pane, 'below', '2', '--', '/bin/cat')
        self.assertEqual(self.repair_apply(plan), plan['request'])
        self.assertNotIn('impact', self.cli('inspect', plan['request']['operation']))
        self.assertEqual(self.projects()[0]['root'], str(moved))

    def test_repair_preview_distinguishes_interrupted_work_from_current_bindings(self):
        root = self.root / 'old'
        root.mkdir()
        project = self.add(root)
        pane = self.cli('project-open', project, self.layout()['space'])
        location = json.loads(self.cli('address', pane))
        saved = json.loads(self.cli('saved'))['checkpoint']
        moved = root.rename(self.root / 'new')
        self.restart(cold=True)
        prior = self.repair_review(project, moved)
        self.assertEqual(prior['impact']['interrupted'], dict(serial=saved['serial'], fallback=False))
        self.assertEqual(prior['impact']['instance'], location['target']['instance'])
        self.assertNotEqual(prior['request']['instance'], prior['impact']['instance'])
        task, = prior['impact']['tasks']
        self.assertEqual((task['target'], task['task']), (location['target'], location['task']))
        self.assertEqual(json.loads(self.cli('list')), [])
        self.cli('open', '--', '/bin/cat')
        self.repair_apply(prior, 'Stale')
        fresh = self.repair_review(project, moved)
        self.assertIsNone(fresh['impact']['interrupted'])
        self.assertEqual(fresh['impact']['tasks'], [])
        self.repair_apply(fresh)
        self.assertEqual(len(json.loads(self.cli('list'))), 1)

    def test_repair_refuses_alias_replacement_conflicting_name_and_old_review_after_rename_back(self):
        root, alias, occupied = (self.root / n for n in ('original', 'link', 'taken'))
        root.mkdir()
        occupied.mkdir()
        project = self.add(root)
        self.add(occupied)
        self.repair_review(project, occupied, 'Conflict')
        self.repair_review(project, self.root, 'Conflict')
        occupied.rename(self.root / 'other')
        root.rename(occupied)
        self.repair_review(project, occupied, 'Conflict')
        moved = occupied.rename(self.root / 'renamed')
        alias.symlink_to(moved)
        self.repair_review(project, alias, 'Stale')
        self.repair_review(project, self.root, 'Stale')
        stale = self.repair_review(project, moved)
        temporary = moved.rename(self.root / 'temporary')
        moved.mkdir()
        self.repair_apply(stale, 'Stale')
        moved.rmdir()
        moved.symlink_to(temporary)
        self.repair_apply(stale, 'Stale')
        moved.unlink()
        temporary.rename(moved)
        plans = [self.repair_review(project, moved) for _ in range(2)]
        def race(plan):
            owner = plan['request']['instance']
            return sp.run([BIN / 'gentrix', 'project-repair', 'apply', plan['review'], '--instance', owner['boot'], owner['keeper']],
                          cwd=self.root, env=self.env, input=json.dumps(plan['request']), capture_output=True, text=True, timeout=10)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(race, plans))
        self.assertEqual(sum(r.returncode == 0 for r in results), 1)
        self.assertIn('Stale', next(r.stderr for r in results if r.returncode))
        winner = plans[next(i for i, r in enumerate(results) if not r.returncode)]
        moved.rename(root)
        self.assertEqual(self.repair_apply(winner), winner['request'])
        back = self.repair_review(project, root)
        self.assertEqual(back['request']['previous'], winner['request']['operation'])
        self.repair_apply(back)
        self.restart()
        root.rename(moved)
        self.repair_apply(stale, 'Stale')
        self.assertEqual(self.repair_apply(winner), winner['request'])
        self.assertEqual(self.projects()[0]['root'], str(root))
        self.cli('inspect', stale['request']['operation'], failure='Missing')
        self.restart(cold=True)
        self.assertEqual(self.projects()[0]['state'], 'missing')
        self.assertEqual(self.repair_review(project, moved)['request']['previous'], back['request']['operation'])
        self.assertFalse(json.loads(self.cli('list')))

    def test_project_save_and_repair_read_original_receipts_after_lost_replies(self):
        self.project_reply_loss('published')

    def test_repair_dialog_revokes_old_choices_and_lost_replies_without_launching(self):
        self.project_reply_loss('unknown')

    def project_reply_loss(self, receipt):
        extra = self.root / 'private extra root'
        extra.mkdir()
        root = self.root / 'old checkout'
        root.mkdir()
        project = self.add(root)
        origin = self.cli('open', '--', '/bin/cat')
        held = self.cli('project-open', project, self.layout()['space'])
        address = json.loads(self.cli('address', held))
        self.cli('park', address['tab'], '1', 'unlimited')
        moved = root.rename(self.root / 'moved checkout')
        before = self.layout()
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--repair-project', origin, root, moved, project, receipt, address['task'], held],
               env=env, cwd=self.root, timeout=30, check=True)
        projects = {row['root']: row for row in self.projects()}
        self.assertEqual(set(projects), {str(root), str(extra)})
        self.assertEqual(projects[str(root)], dict(id=project, root=str(root), name=root.name, state='available'))
        self.assertNotEqual(projects[str(extra)]['id'], project)
        self.assertEqual(list(extra.iterdir()), [])
        self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')

    def checkout_family(self):
        base = self.root / 'studio'
        main, link = base / 'main', base / 'linked'
        main.mkdir(parents=True)
        self.git(main, 'init', '-q', '-b', 'private-branch')
        self.git(main, 'fast-import', '--quiet', data=b'commit refs/heads/private-branch\n'
                 b'committer Test <test@example.invalid> 1000000000 +0000\ndata 4\nbase\n\ndone\n')
        self.git(main, 'worktree', 'add', '--quiet', '--detach', link)
        for path in (main / 'pkg', link / 'pkg', base / 'plain'):
            path.mkdir()
            (path / 'local').write_text('unsaved work')
        return base, [self.add(path) for path in (main, link, main / 'pkg', link / 'pkg', base / 'plain')]

    def checkout_choices(self, action=None, token=None, settings=None, failure=None):
        if not action:
            return json.loads(self.cli('projects', '--checkouts', failure=failure))
        instance = self.layout()['instance']
        data = settings if isinstance(settings, bytes) else json.dumps(settings).encode()
        return json.loads(self.cli('project-checkouts', action, token, '--instance', instance['boot'],
                                   instance['keeper'], data=data, failure=failure))

    def test_grouped_checkouts_keep_distinct_physical_ids_and_propose_only_saved_roots(self):
        base, ids = self.checkout_family()
        other = base / 'another' / 'main'
        self.git(base, 'clone', '--quiet', '--local', base / 'main', other)
        foreign = self.add(other)
        initial = self.checkout_choices()
        self.assertNotIn('private-branch', json.dumps(initial))
        self.assertNotIn('witness', initial['projects'][0])
        self.assertEqual(len({r['group'] for r in initial['projects']}), 6)
        self.assertEqual([r['defaultProject'] for r in initial['projects']], ids + [foreign])
        self.assertEqual([r['repository'] for r in initial['projects'][:4]], [initial['projects'][0]['repository']] * 4)
        self.assertNotEqual(initial['projects'][0]['repository'], initial['projects'][-1]['repository'])
        def preview(mode, exceptions):
            return self.checkout_choices('preview', initial['pin'], dict(mode=mode, exceptions=exceptions))['projects']
        main, link, pkg, other_pkg, plain, clone = preview('relative', {})
        self.assertEqual(main['group'], link['group'])
        self.assertEqual(pkg['group'], other_pkg['group'])
        self.assertEqual(len({r['group'] for r in (main, pkg, plain, clone)}), 4)
        self.assertEqual((pkg['checkout'], pkg['relative'], pkg['common']),
                         (str(base / 'main'), 'pkg', str(base / 'main/.git')))
        self.assertEqual(other_pkg['checkout'], str(base / 'linked'))
        self.assertEqual(other_pkg['start'], other_pkg['root'])
        self.assertEqual(link['start'], main['root'])
        self.assertEqual((plain['state'], plain['repository']), ('plain', None))
        rows = preview('repository', {ids[0]: 'separate'})
        self.assertEqual([r['defaultProject'] for r in rows], [ids[0], ids[1], ids[1], ids[1], ids[4], foreign])
        self.assertEqual(rows[2]['start'], link['root'])
        orphan = preview('repository', {i:'separate' for i in ids[:2]})
        self.assertEqual(orphan[2]['group'], orphan[3]['group'])
        self.assertEqual([r['start'] for r in orphan], [r['root'] for r in orphan])
        joined = preview('relative', {ids[3]: 'repository'})
        self.assertEqual(joined[0]['group'], joined[3]['group'])
        self.assertNotEqual(joined[2]['group'], joined[3]['group'])
        self.assertEqual(self.checkout_choices(), initial)
        self.assertFalse(json.loads(self.cli('list')))

    def test_checkout_grouping_stops_at_broken_markers_and_never_merges_replacements(self):
        base, ids = self.checkout_family()
        root = base / 'main/pkg'
        marker = root / '.git'
        def rows():
            return self.checkout_choices()['projects']
        def check(state):
            row = rows()[2]
            self.assertEqual((row['project'], row['state']), (ids[2], state))
            for field in ('repository', 'common', 'checkout', 'relative'):
                self.assertIsNone(row[field])
        for create in (lambda: marker.symlink_to(base / 'main/.git'), lambda: os.mkfifo(marker),
                       lambda: marker.write_bytes((base / 'linked/.git').read_bytes())):
            create()
            check('unavailable')
            marker.unlink()
        self.git(root, 'init', '-q')
        nested = rows()
        self.assertNotEqual(nested[2]['repository'], nested[0]['repository'])
        self.assertEqual((nested[2]['checkout'], nested[2]['relative']), (str(root), ''))
        self.add(root / '.git/refs')
        self.assertEqual(rows()[-1]['state'], 'unavailable')
        root.rename(base / 'saved')
        check('missing')
        root.mkdir()
        self.git(root, 'init', '-q')
        check('changed')
        self.assertEqual((base / 'saved/local').read_text(), 'unsaved work')

    def test_checkout_choice_binds_whole_catalog_private_revision_and_git_evidence(self):
        base, ids = self.checkout_family()
        opt = dict(mode='relative', exceptions={ids[1]:'relative', ids[3]:'repository'})
        read = self.checkout_choices
        original = read()
        pin = original['pin']
        for bad in (dict(mode='auto', exceptions={}), dict(opt, reset=True), dict(mode='relative'),
                    dict(opt, exceptions={ids[0]:'unknown'}),
                    ('{"mode":"relative","exceptions":{"%s":"separate","%s":"repository"}}' % (ids[0], ids[0])).encode()):
            read('preview', pin, bad, 'Invalid')
        read('preview', pin, dict(opt, exceptions={'f'*32:'repository'}), 'Stale')
        read('save', pin, opt, 'Stale')
        preview = read('preview', pin, opt)
        read('save', preview['review'], dict(opt, mode='repository'), 'Stale')
        self.git(base / 'main', 'symbolic-ref', 'HEAD', 'refs/heads/new-topic')
        read('save', preview['review'], opt, 'Stale')
        read('preview', pin, opt, 'Stale')
        preview = read('preview', read()['pin'], opt)
        folder = base / 'late'
        folder.mkdir()
        self.add(folder)
        read('save', preview['review'], opt, 'Stale')
        preview = read('preview', read()['pin'], opt)
        self.cli('project-group', 'none', data=json.dumps(dict(changes=[dict(project=ids[1], root=str(base / 'linked'),
                                                                         group='Studio/Team')])).encode())
        read('save', preview['review'], opt, 'Stale')
        self.assertEqual(read()['settings'], original['settings'])
        preview = read('preview', read()['pin'], opt)
        receipt = read('save', preview['review'], opt)
        self.assertTrue(receipt['changed'])
        self.assertEqual(receipt['settings'], opt)
        read('save', preview['review'], opt, 'Stale')
        preview = read('preview', read()['pin'], opt)
        self.assertEqual(read('save', preview['review'], opt), dict(receipt, changed=False))
        self.restart(cold=True)
        self.assertEqual(read()['settings'], opt)
        self.assertEqual(read()['revision'], receipt['revision'])
        book = json.loads(self.cli('projects', '--personal'))['organization']
        self.assertEqual(book['v1'][ids[1]]['group'], 'Studio/Team')
        proposal = dict(mode='repository', exceptions=opt['exceptions'])
        trial = read('preview', read()['pin'], proposal)
        self.assertEqual(trial['projects'][1]['mode'], 'relative')
        lock = os.open(self.root / 'state/gentrix-desktop', os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            read('save', trial['review'], proposal, 'Busy')
        finally:
            os.close(lock)
        self.assertEqual(read()['settings'], opt)
        default = original['settings']
        read('save', read('preview', read()['pin'], default)['review'], default)
        book = json.loads(self.cli('projects', '--personal'))['organization']
        self.assertNotIn('checkouts', book)
        self.assertEqual(book['v1'][ids[1]]['group'], 'Studio/Team')

    def test_checkout_groups_filter_originals_and_save_independently_of_running_work(self):
        origin = self.cli('open', '--', '/bin/cat')
        other = self.cli('space-new', 'Other')
        base, ids = self.checkout_family()
        peers = [self.cli('project-open', project, other) for project in ids]
        before = self.layout()
        grants = [self.status(p)['grants'] for p in peers]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--checkout-groups', origin, base],
               cwd=self.root, env=env, timeout=40, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual([self.status(p)['grants'] for p in peers], grants)
        self.assertEqual(self.cli('capture', origin), 'original-draft')
        self.assertEqual(self.checkout_choices()['settings'], dict(mode='repository', exceptions={ids[3]:'separate'}))
        for path in ('main/pkg', 'linked/pkg', 'plain'):
            self.assertEqual((base / path / 'local').read_text(), 'unsaved work')

    def test_group_membership_undo_never_replaces_unrelated_personal_details(self):
        roots = []
        for i in range(2):
            folder = self.root / str(i)
            folder.mkdir()
            roots.append(dict(project=self.add(folder), root=str(folder)))
        def read():
            return json.loads(self.cli('projects', '--personal'))['organization']
        def change(rev, rows, failure=None):
            return json.loads(self.cli('project-group', rev, data=json.dumps(dict(changes=rows)).encode(), failure=failure))
        left, right = roots
        saved = dict(alias='Personal', group='Studio/Review', pinned=True, tags=['local'], goal='Pending',
                     mark=dict(icon='hexagon', color='teal'))
        rev = json.loads(self.cli('project-organize', left['project'], 'none',
                         data=json.dumps(dict(root=left['root'], details=saved)).encode()))['revision']
        moved = [dict(left, group='Archive/Studio/Review'), dict(right, group='Archive/Studio')]
        for bad in ('/x', 'x/', 'x//y', 'x/..', './x', ' x', 'a/b ', 'a\u202eb', 'é' * 17, 'a/b/c/d/e/f/g'):
            change(rev, [moved[0], dict(right, group=bad)], 'Invalid')
        change(rev, [moved[0], dict(moved[1], visibility='archived')], 'Invalid')
        change(rev, [moved[0], dict(moved[1], root=left['root'])], 'Stale')
        change(rev, [moved[0], moved[0]], 'Invalid')
        self.assertEqual(read(), dict(revision=rev, v1={left['project']: saved}))
        receipt = change(rev, moved)
        change(rev, [dict(left, group='')], 'Stale')
        self.assertEqual(read()['v1'][left['project']], dict(saved, group=moved[0]['group']))
        self.assertEqual(read()['v1'][right['project']]['group'], moved[1]['group'])
        change(receipt['revision'], receipt['undo']['changes'])
        self.assertEqual(read()['v1'], {left['project']: saved})
        accepted = '/'.join(['é' * 16] * 6)
        change(read()['revision'], [dict(right, group=accepted)])
        self.assertEqual(read()['v1'][right['project']]['group'], accepted)
        self.assertNotIn(accepted, self.cli('projects'))

    def test_nested_project_picker_keeps_leaf_ids_through_subtree_move_ungroup_and_undo(self):
        origin = self.cli('open', '--', '/bin/cat')
        other = self.cli('space-new', 'Other')
        members = []
        for i, group in enumerate(['Studio', 'Studio/Review', 'Away/Review']):
            folder = self.root / str(i) / 'same'
            folder.mkdir(parents=True)
            project = self.add(folder)
            members.append(dict(root=str(folder), project=project, group=group))
        receipt = json.loads(self.cli('project-group', 'none', data=json.dumps(dict(changes=members)).encode()))
        hidden = dict(members[1], visibility='hidden')
        del hidden['group']
        self.cli('project-visibility', receipt['revision'], data=json.dumps(dict(changes=[hidden])).encode())
        peers = [self.cli('project-open', m['project'], other) for m in members]
        before = self.layout()
        grants = [self.status(p)['grants'] for p in peers]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-groups', origin, *[m['project'] for m in members]],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual([self.status(p)['grants'] for p in peers], grants)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        book = json.loads(self.cli('projects', '--personal'))['organization']
        self.assertEqual(book['visibility'], {members[1]['project']: 'hidden'})
        self.assertEqual([book['v1'][m['project']]['group'] for m in members], ['Team/Saved', 'Team/Saved/Review', 'Away/Review'])

    def test_board_requires_reviewed_roots_disjoint_cards_and_current_private_revision(self):
        roots = []
        for i in range(2):
            folder = self.root / str(i) / 'same'
            folder.mkdir(parents=True)
            roots.append(dict(project=self.add(folder), root=str(folder)))
        a, b = (r['project'] for r in roots)
        def read():
            return json.loads(self.cli('projects', '--personal'))['organization']
        def apply(rev, columns, failure=None, roots=roots):
            return json.loads(self.cli('project-board', rev, data=json.dumps(dict(roots=roots, columns=columns)).encode(), failure=failure))
        proposal = [dict(name='Review', projects=[b]), dict(name='Delivered', projects=[])]
        for bad in ('', '  cut', 'a\nb', 'a\u202eb', 'é' * 25, 'Unassigned', 'REVIEW'):
            apply('none', [proposal[0], dict(name=bad, projects=[a])], 'Invalid')
        for cards in ([b], [a, a]):
            apply('none', [proposal[0], dict(name='Ready', projects=cards)], 'Invalid')
        apply('none', [dict(name=str(i), projects=[]) for i in range(13)], 'Invalid')
        apply('none', [dict(name='Review', projects=['1' * 32])], 'Stale')
        apply('none', proposal, 'Stale', roots[:1])
        apply('none', proposal, 'Invalid', [roots[0]] * 2)
        apply('none', proposal, 'Stale', [roots[0], dict(roots[1], root=roots[0]['root'])])
        saved = apply('none', proposal)
        self.assertEqual(saved['undo'], dict(roots=roots, columns=[]))
        self.assertEqual(apply(saved['revision'], proposal), dict(revision=saved['revision'], undo=None))
        self.assertNotIn('Delivered', self.cli('projects'))
        self.restart(cold=True)
        self.assertEqual(read()['columns'], proposal)
        changed = apply(saved['revision'], [dict(name='é' * 24, projects=[b, a]), *[dict(name=str(i), projects=[]) for i in range(11)]])
        apply(saved['revision'], [], 'Stale')
        self.assertEqual(read()['columns'][0]['projects'], [b, a])
        self.assertEqual(changed['undo']['columns'], proposal)
        restored = apply(changed['revision'], changed['undo']['columns'])
        self.assertEqual(read()['columns'], proposal)
        extra = self.root / 'extra'
        extra.mkdir()
        self.add(extra)
        apply(restored['revision'], [], 'Stale')
        self.assertEqual(read()['columns'], proposal)

    def test_work_board_moves_saved_roots_outside_filter_without_touching_live_terminals(self):
        origin = self.cli('open', '--', '/bin/cat')
        other = self.cli('space-new', 'Other')
        roots = []
        for i in range(3):
            folder = self.root / str(i) / 'same'
            folder.mkdir(parents=True)
            roots.append(dict(project=self.add(folder), root=str(folder)))
        a, b, c = (r['project'] for r in roots)
        hidden = dict(changes=[dict(roots[1], visibility='hidden')])
        saved = json.loads(self.cli('project-visibility', 'none', data=json.dumps(hidden).encode()))
        delivery = dict(roots=roots, columns=[dict(name='Review', projects=[b])])
        self.cli('project-board', saved['revision'], data=json.dumps(delivery).encode())
        live = self.cli('project-open', a, other)
        before, grants = self.layout(), self.status(live)['grants']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-board', origin, a, b, c],
               cwd=self.root, env=env, timeout=25, check=True)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.status(live)['grants'], grants)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        book = json.loads(self.cli('projects', '--personal'))['organization']
        self.assertEqual(book['columns'], delivery['columns'])
        self.assertEqual(book['visibility'], {b: 'hidden'})
        self.assertEqual(book['v1'][c]['alias'], 'Other window')

    def test_personal_order_rejects_incomplete_stale_or_cross_pin_reviews_and_appends_new_roots(self):
        def add(n):
            folder = self.root / str(n) / 'work'
            folder.mkdir(parents=True)
            return dict(project=self.add(folder), root=str(folder))
        def read():
            return json.loads(self.cli('projects', '--personal'))
        def apply(rev, roots, reset=False, failure=None):
            data = json.dumps(dict(roots=roots, reset=reset)).encode()
            return json.loads(self.cli('project-order', rev, data=data, failure=failure))
        def order():
            return [p['id'] for p in read()['projects']]
        roots = [add(i) for i in range(4)]
        canonical = self.projects()
        first, second, third, last = [next(row for row in roots if row['project'] == p['id']) for p in canonical]
        fields = dict(alias='Pinned', pinned=True, goal='', tags=[])
        rev = json.loads(self.cli('project-organize', last['project'], 'none',
                         data=json.dumps(dict(root=last['root'], details=fields)).encode()))['revision']
        expected = [last, first, second, third]
        self.assertEqual(read()['catalogOrder'], [r['project'] for r in expected])
        apply(rev, [last, third, first], failure='Stale')
        apply(rev, [last, third, first, third], failure='Invalid')
        apply(rev, [first, last, third, second], failure='Invalid')
        apply(rev, [last, third, first, second], reset=True, failure='Stale')
        self.assertEqual(read()['organization']['revision'], rev)
        planned = [last, third, first, second]
        changed = apply(rev, planned)
        self.assertEqual(changed['undo'], dict(roots=expected, reset=True))
        self.assertEqual(self.projects(), canonical)
        self.restart(cold=True)
        self.assertEqual(order(), [row['project'] for row in planned])
        apply(rev, expected, failure='Stale')
        new = add(4)
        self.assertEqual(order(), [row['project'] for row in planned + [new]])
        apply(changed['revision'], **changed['undo'], failure='Stale')
        root = (self.root / second['root']).rename(self.root / 'repaired')
        self.repair_apply(self.repair_review(second['project'], root))
        apply(changed['revision'], planned + [new], failure='Stale')
        self.assertEqual(order(), [row['project'] for row in planned + [new]])
        saved = read()
        current = {row['id']: dict(project=row['id'], root=row['root']) for row in saved['projects']}
        default = [current[id] for id in saved['catalogOrder']]
        reset = apply(changed['revision'], default, reset=True)
        self.assertEqual(order(), saved['catalogOrder'])
        self.assertNotIn('order', read()['organization'])
        apply(reset['revision'], **reset['undo'])
        self.assertEqual(order(), [row['project'] for row in planned + [new]])
        self.assertEqual(self.cli('list'), '[]')

    def test_private_order_drag_keyboard_reset_and_undo_preserve_selected_launch_and_draft(self):
        origin = self.cli('open', '--', '/bin/cat')
        for i in range(4):
            folder = self.root / str(i) / 'work'
            folder.mkdir(parents=True)
            self.add(folder)
        saved = self.projects()
        last = saved[-1]
        details = dict(alias='Keep', pinned=True, goal='', tags=[])
        self.cli('project-organize', last['id'], 'none', data=json.dumps(dict(root=last['root'], details=details)).encode())
        target = self.cli('project-open', saved[0]['id'], self.cli('space-new', 'Other'))
        before = self.layout()
        grants = self.status(target)['grants']
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-order', origin, saved[0]['id'], saved[2]['id']],
               cwd=self.root, env=env, check=True, timeout=25)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.status(target)['grants'], grants)
        self.assertEqual(self.projects(), saved)
        self.assertEqual([p['id'] for p in json.loads(self.cli('projects', '--personal'))['projects']],
                         [last['id'], saved[1]['id'], saved[2]['id'], saved[0]['id']])
        self.assertEqual(self.cli('capture', origin), 'draft-kept')

    def test_project_visibility_is_atomic_and_undo_never_overwrites_an_edit_or_repair(self):
        projects = []
        for i in range(3):
            root = self.root / str(i) / 'duplicate'
            root.mkdir(parents=True)
            projects.append(dict(project=self.add(root), root=str(root)))
        first, second, third = projects
        layout = self.layout()
        guard = ['--instance', layout['instance']['boot'], layout['instance']['keeper']]
        def submit(revision, changes, failure=None):
            return json.loads(self.cli('project-visibility', revision, *guard,
                                       data=json.dumps(dict(changes=changes)).encode(), failure=failure))
        def read():
            return json.loads(self.cli('projects', '--personal', *guard))['organization']
        initial = [dict(first, visibility='hidden'), dict(second, visibility='archived')]
        for bad in [[], initial * 33, initial + [initial[0]], [dict(first, visibility='stop')]]:
            submit('none', bad, 'Invalid')
        submit('none', [initial[0], dict(initial[1], root=first['root'])], 'Stale')
        self.assertEqual(read(), dict(revision=None, v1={}))
        prior = submit('none', initial)
        all_archived = [dict(row, visibility='archived') for row in projects]
        changed = submit(prior['revision'], all_archived)
        self.assertEqual(changed['undo']['changes'], [initial[0], dict(third, visibility='shown')])
        self.assertEqual(submit(changed['revision'], all_archived), dict(revision=changed['revision'], undo=dict(changes=[])))
        submit(prior['revision'], prior['undo']['changes'], 'Stale')
        self.restart()
        self.assertEqual(read()['visibility'], {p['project']: 'archived' for p in projects})
        inverse = submit(changed['revision'], changed['undo']['changes'])
        self.assertEqual(read()['visibility'], {p['project']: p['visibility'] for p in initial})
        details = dict(alias='A', pinned=True, goal='Test', tags=[])
        self.cli('project-organize', second['project'], inverse['revision'], *guard,
                 data=json.dumps(dict(root=second['root'], details=details)).encode())
        submit(inverse['revision'], inverse['undo']['changes'], 'Stale')
        applied = submit(read()['revision'], all_archived)
        before = read()
        self.assertEqual(before['v1'], {second['project']: details})
        moved = (self.root / third['root']).rename(self.root / 'other')
        self.repair_apply(self.repair_review(third['project'], moved))
        submit(applied['revision'], applied['undo']['changes'], 'Stale')
        self.assertEqual(read(), before)
        self.assertEqual(self.layout(), layout)
        self.assertEqual(list(moved.iterdir()), [])

    def test_archive_and_undo_keep_the_current_project_and_every_terminal_reachable(self):
        groups = []
        for i in range(3):
            root = self.root / str(i) / 'same'
            root.mkdir(parents=True)
            groups.append(self.add(root))
        space = self.layout()['space']
        other = self.cli('space-new', 'Elsewhere')
        origin = self.cli('project-open', groups[0], space)
        peers = [self.cli('project-open', p, other) for p in groups[1:]]
        layout = self.layout()
        grants = [self.status(p)['grants'] for p in peers]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--project-visibility', origin, *groups, peers[0]],
               cwd=self.root, env=env, check=True, timeout=25)
        self.assertEqual(self.layout(), layout)
        self.assertNotIn('visibility', json.loads(self.cli('projects', '--personal'))['organization'])
        self.assertEqual([self.status(p)['grants'] for p in peers], grants)
        self.assertIn('echo draft-kept', self.cli('capture', origin))
        self.assertEqual(len(json.loads(self.cli('list'))), 3)

    def test_private_project_details_follow_identity_not_root_and_never_change_approvals(self):
        for parent in ('one', 'two'):
            (self.root / parent / 'work').mkdir(parents=True)
            self.add(self.root / parent / 'work')
        before = self.projects()
        first, last = before
        layout = self.layout()
        guard = ['--instance', layout['instance']['boot'], layout['instance']['keeper']]
        def read():
            return json.loads(self.cli('projects', '--personal', *guard))
        def save(rev, data, root=last, failure=None):
            body = dict(root=root['root'], details=data)
            return json.loads(self.cli('project-organize', last['id'], rev or 'none', *guard,
                                       data=json.dumps(body).encode(), failure=failure))
        clean = dict(alias='', pinned=False, goal='', tags=[])
        details = dict(alias='nightly review', pinned=True, goal='private objective', tags=['en progrès', 'v3'],
                       mark=dict(icon='triangle', color='blue'))
        self.assertIsNone(read()['organization']['revision'])
        save(None, details, first, 'Stale')
        for edit in [dict(goal='bad\nline'), dict(alias='invisible\u202e'), dict(tags=['x', 'x']),
                     dict(tags=['a,b']), dict(tags=['x'] * 9), dict(alias='é' * 41), dict(tags=[' ']),
                     dict(goal='X' * 257), dict(tags=['z' * 33]), dict(root=first['root']),
                     dict(mark=dict(icon='file:///private', color='slate')), dict(mark=dict(icon='square')),
                     dict(mark=dict(icon='circle', color='#112233')), dict(mark=dict(icon='circle', color='rose', path='x'))]:
            save(None, dict(details, **edit), failure='Invalid')
        revision = save(None, details)['revision']
        self.assertFalse(save(revision, details)['changed'])
        self.assertEqual(read()['projects'], [last, first])
        self.assertEqual(read()['organization'], dict(revision=revision, v1={last['id']: details}))
        self.assertEqual(self.projects(), before)
        self.assertEqual(self.layout(), layout)
        self.assertEqual(self.cli('list'), '[]')
        for command in [('projects', '--branches'), ('search',), ('footprint', '--device'), ('config', 'show')]:
            self.assertNotIn('private objective', self.cli(*command))
        self.restart()
        self.assertEqual(read()['organization']['v1'][last['id']], details)
        moved = (self.root / last['root']).rename(self.root / 'new path')
        self.repair_apply(self.repair_review(last['id'], moved))
        save(revision, clean, failure='Stale')
        current = read()['projects'][0]
        self.assertEqual((current['id'], current['root']), (last['id'], str(moved)))
        self.assertEqual(read()['organization']['v1'][last['id']], details)
        cleared = save(revision, clean, current)
        self.assertNotEqual(revision, cleared['revision'])
        self.assertEqual(read()['organization'], dict(revision=cleared['revision'], v1={}))
        save(None, details, current, 'Stale')
        self.assertEqual(list(moved.iterdir()), [])

    def test_busy_damaged_and_competing_project_edits_do_not_displace_the_catalog(self):
        project = self.add(self.root)
        before = self.projects()
        def write(alias):
            data = dict(root=str(self.root), details=dict(alias=alias, goal='', tags=[], pinned=False))
            return sp.run([BIN / 'gentrix', 'project-organize', project, 'none'], cwd=self.root,
                          env=self.env, input=json.dumps(data).encode(), capture_output=True, timeout=4)
        def read():
            result = json.loads(self.cli('projects', '--personal'))
            self.assertEqual(result['projects'], before)
            return result['organization']
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(write, ['alpha', 'bravo']))
        winner, = [i for i, reply in enumerate(replies) if not reply.returncode]
        self.assertIn(json.loads(replies[1 - winner].stdout)['refused'], ('stale', 'busy'))
        self.assertEqual(read()['v1'][project]['alias'], ['alpha', 'bravo'][winner])
        record = self.root / 'state/gentrix-desktop/project-organization'
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        saved = record.read_bytes()
        lock = os.open(record.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIsNone(read())
            self.assertEqual(json.loads(write('new').stdout)['refused'], 'busy')
        finally:
            os.close(lock)
        self.assertEqual(record.read_bytes(), saved)
        record.write_bytes(saved[:-1])
        self.assertIsNone(read())
        self.assertEqual(json.loads(write('new').stdout)['refused'], 'storage_blocked')
        self.assertEqual(record.read_bytes(), saved[:-1])
        self.assertEqual(self.projects(), before)
        self.assertEqual(self.cli('list'), '[]')

    def test_organize_filters_originals_without_redirecting_launch_or_losing_a_conflicting_draft(self):
        origin = self.cli('open', '--', '/bin/cat')
        space = self.cli('space-new', 'Other')
        for parent in ('one', 'two'):
            folder = self.root / parent / 'work'
            folder.mkdir(parents=True)
            self.add(folder)
        first, last = self.projects()
        target = self.cli('project-open', last['id'], space)
        other = self.cli('project-open', first['id'], space)
        before = self.layout()
        grants = [self.status(p)['grants'] for p in (target, other)]
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        sp.run([self.bin / 'gentrix-qt-test', '--organize-project', origin, last['id'], target, first['id']],
               cwd=self.root, env=env, check=True, timeout=25)
        self.assertEqual(self.layout(), before)
        self.assertEqual([self.status(p)['grants'] for p in (target, other)], grants)
        self.assertEqual(self.cli('capture', origin), 'draft-kept')
        self.assertEqual(self.projects(), [first, last])
        self.assertEqual(json.loads(self.cli('projects', '--personal'))['organization']['v1'], {
            last['id']: dict(alias='Red team', pinned=True, goal='Ship parser', tags=['compiler', 'review'],
                             group='Build/Parser', mark=dict(icon='diamond', color='amber')),
            first['id']: dict(alias='Red team', pinned=False, goal='', tags=[])})

    def test_review_adopt_alias_duplicate_names_and_durable_catalog(self):
        initial = self.layout()
        first = self.root / 'one/work'
        second = self.root / 'two/work'
        for root in first, second:
            root.mkdir(parents=True)
        alias = self.root / 'link to work'
        alias.symlink_to(first)
        review = self.review(alias.name)
        token = review['review']
        self.assertRegex(token, '^[0-9a-f]{64}$')
        self.assertEqual(review, dict(source=str(alias), root=str(first), name='work',
                                      review=token, existing=None))
        self.assertEqual(self.review('/')['name'], '/')
        self.assertEqual(self.projects(), [])
        add = ('project-add', alias.name, token, '--operation', OP)
        result = self.invoke(*add)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, f'operation {OP}\n')
        project = result.stdout.strip()
        self.assertRegex(project, '^[0-9a-f]{32}$')
        self.assertEqual(self.cli(*add), project)
        for duplicate in first, alias:
            current = self.review(duplicate)
            self.assertEqual(current['existing'], project)
            self.cli('project-add', duplicate, current['review'], failure='Conflict')
        self.cli('project-add', second, self.review(second)['review'], '--operation', OP,
                 failure='Conflict')
        other = self.add(second)
        self.assertNotEqual(other, project)
        expected = [dict(id=i, root=str(root), name='work', state='available')
                    for i, root in [(project, first), (other, second)]]
        self.assertCountEqual(self.projects(), expected)
        self.assertEqual(self.layout(), initial)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.restart()
        self.assertEqual(self.cli(*add), project)
        self.assertCountEqual(self.projects(), expected)
        self.restart(cold=True)
        self.assertCountEqual(self.projects(), expected)
        self.assertEqual(self.review(first)['existing'], project)
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_only_explicit_host_shell_runs_at_literal_root_and_moves_with_task(self):
        root = self.root / 'Équipe $(touch injected); $HOME'
        root.mkdir()
        marker = self.root / 'setup-ran'
        for name in ('setup.sh', '.envrc', '.git/hooks/post-checkout'):
            script = root / name
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(f'#!/bin/sh\ntouch {marker}\n')
            script.chmod(0o700)
        source = self.cli('space-new', 'Source')
        dest = self.cli('space-new', 'Destination')
        before = self.layout()
        project = self.add(root.name)
        self.assertEqual(self.layout(), before)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertFalse(marker.exists())
        self.cli('project-open', 'f' * 32, source, failure='Missing')
        self.cli('project-open', project, 'f' * 32, failure='Stale')
        for override in [('--cwd', '/'), ('--', '/usr/bin/touch', marker)]:
            refused = self.invoke('project-open', project, source, *override)
            self.assertNotEqual(refused.returncode, 0)
            self.assertFalse(refused.stdout)
        self.assertEqual(self.layout(), before)
        launch = ('project-open', project, source, '--operation', OP)
        opened = self.invoke(*launch)
        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertEqual(opened.stderr, f'operation {OP}\n')
        pane = opened.stdout.strip()
        self.assertRegex(pane, '^[0-9a-f]{32}$')
        location = json.loads(self.cli('address', pane))
        self.assertEqual((location['project'], location['space']), (project, source))
        task = 'task:' + location['task']
        self.assertEqual(json.loads(self.cli('address', task)), location)
        pid = self.status(pane)['pid']
        self.restart()
        self.assertEqual(self.cli(*launch), pane)
        self.cli('project-open', project, dest, '--operation', OP, failure='Conflict')
        move = json.loads(self.cli('move-review', location['tab'], location['tabRevision'], dest))
        self.assertEqual(move['project'], dict(id=project, root=str(root)))
        self.cli('move', location['tab'], location['tabRevision'], source, dest,
                 self.layout()['revision'])
        after = json.loads(self.cli('address', task))
        self.assertEqual(after, dict(location, space=dest, tabRevision='2'))
        self.assertEqual(self.status(pane)['pid'], pid)
        split = ('split', pane, 'right', after['tabRevision'])
        self.cli(*split, '--cwd', '/', failure='inherits')
        other = self.cli(*split, '--', '/bin/sh', '-i')
        child = json.loads(self.cli('address', other))
        self.assertEqual((child['project'], child['space'], child['tab']),
                         (project, dest, location['tab']))
        self.assertNotEqual(child['task'], location['task'])
        self.cli('send', other, data=b'pwd -P > split-directory; exit 19\n')
        self.assertEqual(json.loads(self.cli('wait', other, '3'))['exit'], 19)
        self.assertEqual((root / 'split-directory').read_text(), f'{root}\n')
        self.cli('send', pane, data=b'pwd -P > actual-directory; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 17)
        self.assertEqual((root / 'actual-directory').read_text(), f'{root}\n')
        self.assertFalse(marker.exists())
        self.assertFalse((self.root / 'injected').exists())
        self.assertFalse((root / 'injected').exists())

    def test_pinned_project_previews_and_add_never_replace_a_service(self):
        path = self.root / 'candidate'
        path.mkdir()
        layout = self.layout()
        instance = layout['instance']
        review = self.review(path)['review']
        actions = [('projects',), ('project-review', path), ('project-add', path, review),
                   ('project-discover', path), ('project-discover', path, '--review', 'child', review)]
        for args in actions:
            self.cli(*args, '--instance', instance['boot'], '2' * 32, failure='Stale')
            self.cli(*args, '--instance', '2' * 32, instance['keeper'], failure='Stale')
        self.assertEqual(self.projects(), [])
        stop(self.node)
        for args in actions:
            self.cli(*args, '--instance', instance['boot'], instance['keeper'], failure='cannot connect')
        self.node = self.service('gentrix-node')
        self.assertEqual(self.projects(), [])
        self.assertEqual(self.layout(), layout)

    def test_interrupted_receipt_does_not_launch_reconcile_or_substitute_a_directory(self):
        from events import Events
        root = self.root / 'project with spaces'
        root.mkdir()
        (root / 'private-file').write_text('private-body')
        project = self.add(root)
        pane = self.cli('project-open', project, self.layout()['space'], '--operation', OP)
        self.cli('send', pane, data=b'touch not-replayed')
        sibling = self.cli('split', pane, 'right', '1', '--purpose', 'private-purpose', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        other = json.loads(self.cli('address', sibling))
        checkpoint = json.loads(self.cli('saved'))['checkpoint']
        serial = checkpoint['serial']
        task, target = address['task'], address['target']
        route = ('recovery-evidence', 'task:' + task, serial, '--target', json.dumps(target))
        def guard():
            owner = self.layout()['instance']
            return '--instance', owner['boot'], owner['keeper']
        previous = guard()
        self.cli(*route, *previous, failure='Stale')
        self.restart(cold=True)
        owner = guard()
        self.cli(*route, *previous, failure='Stale')
        self.cli(*route, failure='Gentrix · local runtime')
        self.cli(*route[:2], '0', *route[3:], *owner, failure='Stale')
        self.cli(route[0], 'task:' + other['task'], *route[2:], *owner, failure='Stale')
        self.cli(*route[:-1], json.dumps(dict(target, occupant='2')), *owner, failure='Stale')
        pin = dict(task=task, target=target, serial=serial)
        reader = Events.connect(self, ['layout.saved'])
        with self.assertRaises(EOFError):
            reader(interrupted=pin)
        journal = self.cli('journal')
        before = self.cli('saved')
        pending = self.cli('pending')
        data = json.loads(self.cli(*route, *owner))
        self.assertEqual(data['instance'], self.layout()['instance'])
        expected = dict(key=pin, project=project, launchOperation=OP, placement='open',
                        fallback=False, savedUnixMs=checkpoint['savedUnixMs'])
        self.assertEqual(data['evidence'], dict(expected, references=dict(gents='missing', folder='missing')))
        self.assertEqual(data['requests'], {})
        self.assertEqual((data['root'], data['rootState']), (str(root), 'available'))
        observer = Events.connect(self, ['layout.interrupted'])
        self.assertEqual(observer(interrupted=pin), {'interrupted': expected})
        raw = Events.connect(self, ['layout.interrupted', 'layout.references'])
        self.assertEqual(raw(interrupted=pin), {'interrupted': expected})
        for secret in ('private-', 'touch', 'grants', 'review', sibling, 'program'):
            self.assertNotIn(secret, str(data))
        self.cli('inspect', OP, failure='Stale')
        moved = root.rename(self.root / 'moved')
        self.assertEqual(json.loads(self.cli(*route, *owner))['rootState'], 'missing')
        root.mkdir()
        self.assertEqual(json.loads(self.cli(*route, *owner))['rootState'], 'changed')
        self.assertFalse((moved / 'not-replayed').exists())
        self.assertEqual((self.cli('journal'), self.cli('saved'), self.cli('pending')), (journal, before, pending))
        self.assertEqual(json.loads(self.cli('list')), [])
        self.cli('space-new', 'New live desk')
        self.cli(*route, *owner, failure='Stale')
        self.assertEqual(observer(interrupted=pin), {'refused': 'stale'})
        earlier = (*route[:3], '--earlier', *route[3:], *owner)
        self.assertEqual(json.loads(self.cli(*earlier))['rootState'], 'changed')
        root.rmdir()
        moved.rename(root)
        report = json.loads(self.cli(*earlier))
        self.assertEqual(report, data)
        explicit = json.loads(self.cli(*earlier[:4], '--file', project, *earlier[4:],
                                       data=json.dumps(dict(path='private-file', root=data['root'])).encode()))
        self.assertEqual(explicit['file']['sha256'], hashlib.sha256(b'private-body').hexdigest())
        self.assertEqual(explicit['evidence'], data['evidence'])
        self.cli('recovery-review', *route[1:], *owner, failure='Stale')
        self.assertFalse((root / 'not-replayed').exists())
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli(*route, *owner, failure='StorageBlocked')

    def test_explicit_file_evidence_is_local_bounded_and_confined_to_the_saved_project(self):
        folder = self.root / 'adopted'
        sub = folder / 'sub'
        sub.mkdir(parents=True)
        project = self.add(folder)
        file = sub / 'private-λ.bin'
        body = b'private bytes\0\x80\r\n' * 3001
        file.write_bytes(body)
        os.utime(file, ns=(123000000000, 1200123456789))
        reference = hashlib.sha256(body).hexdigest()
        (sub / 'empty').touch()
        (sub / 'alias').symlink_to(file)
        (folder / 'outside').symlink_to(self.root)
        (self.root / 'secret').write_text('unrelated')
        (sub / 'hard').hardlink_to(self.root / 'secret')
        os.mkfifo(sub / 'fifo')
        size = 16 << 20
        large = sub / 'large'
        with large.open('wb') as out:
            out.truncate(size)
        space = self.layout()['space']
        def address(*cmd):
            return json.loads(self.cli('address', self.cli(*cmd)))
        source = address('project-open', project, space)
        unbound = address('open', '--', '/bin/cat')
        system = self.add('/')
        system_job = address('project-open', system, space)
        saved = json.loads(self.cli('saved'))['checkpoint']
        self.restart(cold=True)
        owner = self.layout()['instance']
        before = [self.cli(c) for c in ('saved', 'list', 'journal', 'pending')]
        def observe(path, digest=None, error=None, location=source, root=project, raw=None):
            value = dict(path=path)
            if digest is not None:
                value['sha256'] = digest
            response = self.cli('recovery-evidence', 'task:' + location['task'], saved['serial'], '--file', root,
                                '--target', json.dumps(location['target']), '--instance', owner['boot'], owner['keeper'],
                                data=json.dumps(value).encode() if raw is None else raw, failure=error)
            for secret in ('private', str(folder), 'unrelated', 'secret'):
                self.assertNotIn(secret, response)
            record = json.loads(response)
            if error:
                self.assertEqual(record, {'refused': error.lower()})
            else:
                self.assertEqual(record['evidence']['key']['target'], location['target'])
                return record['file']
        path = 'sub/' + file.name
        expected = dict(bytes=str(len(body)), modifiedUnixMs='1200123', sha256=reference, matches=True)
        self.assertEqual(observe(path, reference.upper()), expected)
        pinned = dict(path=path, root=str(folder), sha256=reference)
        self.assertEqual(observe(path, raw=json.dumps(pinned).encode()), expected)
        for invalid in (None, '', 'adopted', False):
            observe(path, error='Invalid', raw=json.dumps(dict(pinned, root=invalid)).encode())
        for stale in (str(self.root), str(folder) + '/', str(folder) + '/.'):
            observe(path, error='Stale', raw=json.dumps(dict(pinned, root=stale)).encode())
        observe(path, error='Stale', raw=json.dumps(dict(pinned, root=str(self.root), path='missing')).encode())
        self.assertEqual(file.stat().st_atime_ns, 123000000000)
        restored = self.root / 'separate private copy'
        restored.mkdir()
        copy = restored / file.name
        copy.write_bytes(body)
        os.utime(copy, ns=(111000000000, 7890123456789))
        pair = dict(path=path, root=str(folder), copy=str(copy))
        def compare(error=None, **changes):
            return observe(path, error=error, raw=json.dumps(dict(pair, **changes)).encode())
        other = dict(bytes=str(len(body)), modifiedUnixMs='7890123', sha256=reference)
        self.assertEqual(compare(), dict(expected, copy=other))
        self.assertEqual(compare(sha256=reference.upper()),
                         dict(expected, copy=other, referenceMatches=dict(selected=True, copy=True)))
        wrong = 'f' * 64
        agreed = compare(sha256=wrong)
        self.assertEqual(agreed, dict(expected, copy=other, referenceMatches=dict(selected=False, copy=False)))
        self.assertNotIn(wrong, str(agreed))
        self.assertEqual((file.stat().st_atime_ns, copy.stat().st_atime_ns), (123000000000, 111000000000))
        copy.write_bytes(body[::-1])
        os.utime(copy, ns=(111000000000, 1200123456789))
        other.update(modifiedUnixMs='1200123', sha256=hashlib.sha256(body[::-1]).hexdigest())
        self.assertEqual(compare(), dict(expected, matches=False, copy=other))
        for ref, selected, copied in [(reference, True, False), (other['sha256'].upper(), False, True), (wrong, False, False)]:
            self.assertEqual(compare(sha256=ref), dict(expected, matches=False, copy=other,
                                                      referenceMatches=dict(selected=selected, copy=copied)))
        for invalid in (None, False, '', 'f' * 63, 'f' * 65, 'z' * 64):
            compare('Invalid', sha256=invalid)
        compare('Stale', root=str(restored), sha256=reference)
        compare('Conflict', copy=str(file), sha256=reference)
        compare('Missing', copy=str(restored / 'absent'), sha256=reference)
        observe(path, error='Invalid', raw=json.dumps(dict(path=path, copy=str(copy))).encode())
        for bad in (None, '', 'other', '/', '/a//b', '/a/./b', '/a/../b', '/a/\u200e', '/a/\n'):
            compare('Invalid', copy=bad)
        compare('Conflict', copy=str(file))
        compare('Missing', copy=str(restored / 'absent'))
        compare('Stale', root=str(restored))
        (self.root / 'redirect').symlink_to(restored)
        for entry in (sub / 'alias', sub / 'hard', sub / 'fifo', sub, self.root / 'redirect' / copy.name):
            compare('Denied', copy=str(entry))
        self.assertEqual(observe(path), dict(expected, matches=None))
        self.assertEqual(observe(path, '0' * 64), dict(expected, matches=False))
        file.write_bytes(bytes(reversed(body)))
        os.utime(file, ns=(123000000000, 1200123456789))
        self.assertEqual(observe(path, reference), dict(expected, sha256=hashlib.sha256(body[::-1]).hexdigest(), matches=False))
        self.assertTrue(observe('sub/empty', hashlib.sha256(b'').hexdigest())['matches'])
        self.assertTrue(observe('sub/large', hashlib.sha256(bytes(size)).hexdigest())['matches'])
        with large.open('ab') as out:
            out.write(b'x')
        observe('sub/large', error='Exhausted')
        compare('Exhausted', copy=str(large))
        observe('sub/absent', error='Missing')
        for entry in ('sub/alias', 'sub/hard', 'outside/secret', 'sub/fifo', 'sub'):
            observe(entry, error='Denied')
        observe('proc/version', error='Denied', location=system_job, root=system)
        for entry in ('', str(file), '../secret', 'sub/../secret', 'sub//name', './sub/empty', 'name\n',
                      'v\u202e', 'v\u061c', 'v\u200e', 'v\u200f', 'a' * 4096):
            observe(entry, error='Invalid')
        for bad in ('', 'f' * 63, 'f' * 65, 'z' * 64):
            observe(path, bad, 'Invalid')
        for raw in (b'{}', b'["sub/empty"]', b'{"path":"sub/empty","path":"sub/large"}', b'{"path":"sub/empty","send":true}'):
            observe(path, error='Invalid', raw=raw)
        observe(path, error='Exhausted', raw=b'x' * 32769)
        observe(path, error='Stale', root=system)
        observe(path, error='Stale', location=unbound)
        folder.rename(self.root / 'moved')
        sub.mkdir(parents=True)
        file.write_bytes(body)
        observe(path, reference, 'Stale')
        self.assertEqual([self.cli(c) for c in ('saved', 'list', 'journal', 'pending')], before)

    def test_independent_shell_requires_the_checkpoint_project_profile_and_same_live_desk(self):
        root = self.root / 'project with spaces'
        root.mkdir()
        project = self.add(root)
        pane = self.cli('project-open', project, self.layout()['space'])
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        self.cli('send', pane, data=b'echo private-draft > never')
        location = json.loads(self.cli('address', pane))
        source = ('task:' + location['task'], json.loads(self.cli('saved'))['checkpoint']['serial'])
        target = ('--target', json.dumps(location['target']))
        def guard():
            owner = self.layout()['instance']
            return '--instance', owner['boot'], owner['keeper']
        self.cli('recovery-review', *source, *target, *guard(), failure='Stale')
        self.restart(cold=True)
        base = self.cli('saved')
        old = guard()
        check = ('recovery-review', *source, *target, *old)
        self.cli('recovery-review', source[0], '0', *target, *old, failure='Stale')
        self.cli('recovery-review', *source, '--target', json.dumps(dict(location['target'], occupant='2')), *old, failure='Stale')
        def launch(plan):
            return ('recovery-shell', *source, plan['operation'], plan['review'], *target, *old)
        plan = json.loads(self.cli(*check))
        self.assertEqual((plan['project'], plan['rootState'], plan['cwd']), (project, 'available', str(root)))
        self.assertEqual((plan['args'], plan['program'], plan['environment']), ([], '/bin/sh', 'Host'))
        self.assertNotIn('private-draft', str(plan))
        self.cli('inspect', plan['operation'], failure='Missing')
        command = launch(plan)
        self.env['SHELL'] = '/bin/false'
        self.cli(*command, failure='Stale')
        self.env['SHELL'] = '/bin/sh'
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(exist_ok=True, parents=True)
        for source_text in ['schema = [', 'schema=1\n[workspace]\nenvironment="Bay"\n',
                            'schema=1\n[workspace]\nstartup="Browser"\n']:
            profile.write_text(source_text)
            blocked = json.loads(self.cli(*check))
            self.assertNotIn('review', blocked)
            self.cli(*command, failure=blocked['blocked'])
        profile.unlink()
        original = root.rename(self.root / 'original')
        self.assertEqual(json.loads(self.cli(*check))['rootState'], 'missing')
        root.mkdir()
        self.assertEqual(json.loads(self.cli(*check))['rootState'], 'changed')
        self.cli(*command, failure='No Home substitution')
        root.rmdir()
        original.rename(root)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(self.cli('saved'), base)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        self.restart(cold=True)
        self.cli(*command, failure='Stale')
        old = guard()
        plan = json.loads(self.cli('recovery-review', *source, *target, *old))
        command = launch(plan)
        self.cli(*launch(dict(plan, review='f' * 64)), failure='Stale')
        with ThreadPoolExecutor(2) as pool:
            both = list(pool.map(lambda _: self.invoke(*command), range(2)))
        result, = [json.loads(p.stdout) for p in both if p.returncode == 0]
        self.assertEqual(result['operation'], plan['operation'])
        self.cli(*command, failure='Stale')
        self.assertEqual(json.loads(self.cli('inspect', result['operation']))['opened'], result['target'])
        new = result['target']['pane']
        self.assertNotEqual(new, pane)
        self.assertNotEqual(result['target']['attempt'], location['target']['attempt'])
        self.assertEqual(json.loads(self.cli('address', new))['project'], project)
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.cli('send', new, data=b'pwd -P > proof\nexit\n')
        self.cli('wait', new, '3')
        self.assertEqual((root / 'proof').read_text().strip(), str(root))
        self.assertFalse((root / 'never').exists())

    def test_independent_project_finish_rechecks_the_original_root_and_checkpoint(self):
        from storage import interrupt_before_dispatch
        root = self.root / 'private root'
        root.mkdir()
        project = self.add(root)
        pane = self.cli('project-open', project, self.layout()['space'])
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        address = json.loads(self.cli('address', pane))
        serial = json.loads(self.cli('saved'))['checkpoint']['serial']
        self.restart(cold=True)
        owner = self.layout()['instance']
        source = ('task:' + address['task'], serial)
        scope = ('--target', json.dumps(address['target']), '--instance', owner['boot'], owner['keeper'])
        plan = json.loads(self.cli('recovery-review', *source, *scope))
        op = plan['operation']
        ticket = interrupt_before_dispatch(self, 'recovery-shell', *source, op, plan['review'], *scope)
        self.assertEqual((ticket['project'], ticket['recoveryTask']), (project, address['task']))
        self.assertNotIn('needsDirectory', ticket)
        self.assertNotIn(bytes(root), (self.root / 'state/gentrix-desktop/reminders').read_bytes())
        review = json.loads(self.cli('finish-review', op))
        self.assertEqual((review['cwd'], review['recoveryTask']), (str(root), address['task']))
        finish = ('finish', op, review['review'])
        self.cli(*finish, '--cwd', root, failure='Stale')
        moved = root.rename(self.root / 'moved')
        self.cli('finish-review', op, failure='No Home substitution')
        root.mkdir()
        self.cli(*finish, failure='No Home substitution')
        self.assertEqual(list(root.iterdir()), [])
        root.rmdir()
        moved.rename(root)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('finish-review', op)), review)
        self.cli('space-new', 'Other client')
        self.cli('finish-review', op, failure='Stale')
        self.cli(*finish, failure='Stale')
        self.cli('inspect', op, failure='Missing')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_recovery_folder_is_the_leader_directory_not_home_recent_or_another_checkout(self):
        from events import Events
        root = self.root / 'mounted folder'
        root.mkdir()
        self.git(root, 'init', '-q', '-b', 'original')
        pane = self.cli('open', '--', '/bin/sh', '-i')
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        addr = json.loads(self.cli('address', pane))
        key = ['task:' + addr['task'], '--target', json.dumps(addr['target'])]
        def guard():
            owner = self.layout()['instance']
            return ['--instance', owner['boot'], owner['keeper']]
        def folder(verb, *args, failure=None):
            body = self.cli('recovery-folder', verb, *key, *guard(), *args, failure=failure)
            if not failure:
                return json.loads(body)
        def save(plan, failure=None):
            body = self.cli('recovery-folder', 'save', plan['review'], *guard(),
                            data=json.dumps(plan['request']).encode(), failure=failure)
            if not failure:
                self.assertEqual(json.loads(body), plan['request'])
        folder('show', failure='Missing')
        prior = folder('review')
        self.assertIsNone(prior['request']['entry']['checkout'])
        self.cli('send', pane, data=b"cd 'mounted folder' && echo 'changed-'$$\n")
        self.cli('wait-output', pane, '3', '--screen', 'changed-' + str(self.status(pane)['pid']))
        save(prior, 'Stale')
        folder('show', failure='Missing')
        first, other = folder('review'), folder('review')
        selected = first['request']
        self.assertEqual(selected['entry']['path'], str(root))
        self.assertIsNotNone(selected['entry']['checkout'])
        self.assertNotIn('changed-', str(first))
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/replacement')
        save(first, 'Stale')
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/original')
        save(dict(first, review='0' * 64), 'Stale')
        save(first)
        save(other, 'Conflict')
        self.assertEqual(folder('show'), selected)
        self.assertEqual(folder('check')['state'], 'available')
        proof = root / 'local-only.txt'
        proof.write_bytes(b'private file content')
        backup = self.root / 'other copy'
        backup.write_bytes(proof.read_bytes())
        digest = hashlib.sha256(proof.read_bytes()).hexdigest()
        request = dict(root=str(root), path=proof.name)
        def read_file(failure=None, operation=selected['operation'], source=key, **options):
            output = self.cli('recovery-folder', 'file', *source, '--operation', operation, *guard(),
                              data=json.dumps(request | options).encode(), failure=failure)
            for hidden in (str(root), proof.name, 'private file content', str(backup)):
                self.assertNotIn(hidden, output)
            result = json.loads(output)
            if failure:
                self.assertEqual(result, dict(refused=failure.lower()))
                return
            self.assertEqual(result['instance'], self.layout()['instance'])
            self.assertEqual(result['evidence'], dict(operation=operation, key=dict(task=addr['task'], target=addr['target'])))
            self.assertEqual(result['file']['sha256'], digest)
            return result['file']
        self.assertIsNone(read_file()['matches'])
        self.assertTrue(read_file(sha256=digest)['matches'])
        read_file('Stale', operation=other['request']['operation'])
        read_file('Missing', source=['task:' + 'd' * 32, *key[1:]])
        replaced = dict(addr['target'], run='c' * 32)
        self.assertEqual(self.cli('recovery-folder', 'file', key[0], '--target', json.dumps(replaced),
                                  '--operation', selected['operation'], *guard(), data=json.dumps(request).encode(),
                                  failure='Stale'), '')
        self.cli('recovery-folder', 'file', *key, '--operation', selected['operation'], *guard(),
                 data=json.dumps(dict(path=proof.name)).encode(), failure='Stale')
        read_file('Stale', root=str(self.root), path='missing')
        read_file('Conflict', copy=str(proof))
        read_file('Invalid', path='../other copy')
        self.assertEqual(read_file(copy=str(backup), sha256=digest)['referenceMatches'], dict(selected=True, copy=True))
        (root / 'link').symlink_to(backup)
        read_file('Denied', path='link')
        self.assertNotIn(str(root), self.cli('saved'))
        self.assertEqual(json.loads(self.cli('inspect', selected['operation'])), {'saved_folder': selected})
        legacy = Events.connect(self, ['run.inspect'])
        self.assertEqual(legacy(inspect=dict(operation=selected['operation'])), {'refused':'unsupported'})
        serial = json.loads(self.cli('saved'))['checkpoint']['serial']
        before = self.cli('journal')
        self.restart()
        save(first)
        self.restart(cold=True)
        source = [key[0], serial]
        check = ['recovery-review', *source, *key[1:], *guard()]
        plan = json.loads(self.cli(*check))
        self.assertEqual((plan['cwd'], plan['folderState']), (str(root), 'available'))
        command = ['recovery-shell', *source, plan['operation'], plan['review'], *key[1:], *guard()]
        self.assertTrue(read_file(copy=str(backup))['matches'])
        backup.write_bytes(b'different content')
        self.assertFalse(read_file(copy=str(backup))['matches'])
        self.assertEqual(read_file(copy=str(backup), sha256=hashlib.sha256(backup.read_bytes()).hexdigest())['referenceMatches'],
                         dict(selected=False, copy=True))
        def blocked(state):
            read_file('Stale', copy=str(backup), sha256=digest)
            self.assertEqual(folder('show'), selected)
            self.assertEqual(folder('check'), dict(request=selected, state=state))
            proposal = json.loads(self.cli(*check))
            self.assertEqual(proposal['folderState'], state)
            self.assertNotIn('review', proposal)
            self.cli(*command, failure='No Home substitution')
            self.assertEqual(json.loads(self.cli('list')), [])
            self.assertEqual(self.cli('journal'), before)
        original = root.rename(self.root / 'original')
        blocked('missing')
        self.assertFalse(root.exists())
        root.mkdir()
        blocked('directory_changed')
        self.assertEqual(list(root.iterdir()), [])
        root.rmdir()
        if os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1':
            root.mkdir()
            sp.run(['mount', '-t', 'tmpfs', '-o', 'size=1m', 'tmpfs', root], check=True)
            try:
                self.assertNotEqual(os.stat(root).st_dev, os.stat(original).st_dev)
                blocked('filesystem_changed')
                self.assertEqual(list(root.iterdir()), [])
            finally:
                sp.run(['umount', root], check=True)
            root.rmdir()
        else:
            root.symlink_to('/dev/shm')
            blocked('filesystem_changed' if os.stat('/dev/shm').st_dev != os.stat(original).st_dev else 'directory_changed')
            root.unlink()
        original.rename(root)
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/wrong')
        blocked('checkout_changed')
        self.git(root, 'symbolic-ref', 'HEAD', 'refs/heads/original')
        self.assertEqual(folder('check')['state'], 'available')
        self.assertTrue(read_file(sha256=digest)['matches'])
        self.assertEqual(self.cli('journal'), before)
        new = json.loads(self.cli(*command))['target']['pane']
        self.assertNotEqual(new, pane)
        self.cli('send', new, data=b'pwd -P > proof; exit\n')
        self.cli('wait', new, '3')
        self.assertEqual((root / 'proof').read_text().strip(), str(root))
        self.assertFalse((self.root / 'proof').exists())
        self.assertEqual(folder('show'), selected)

    def test_private_allocation_never_substitutes_a_changed_root(self):
        path = self.root / 'private root'
        path.mkdir()
        project = self.add(path)
        layout = self.layout()
        instance = layout['instance']
        scope = ('allocate', instance['boot'], instance['keeper'], layout['space'])
        request = (*scope, layout['revision'], '--project', project)
        self.cli(*scope, '999', '--project', project, failure='Stale')
        self.cli(*scope, layout['revision'], '--project', '2' * 32, failure='Missing')
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        original = path.rename(self.root / 'original')
        path.mkdir()
        failure = self.invoke(*request)
        self.assertNotEqual(failure.returncode, 0)
        self.assertRegex(failure.stderr, r'gentrix: (LaunchFailed|Stale)')
        self.assertEqual(self.layout(), layout)
        self.assertFalse(json.loads(self.cli('list')))
        reminder, = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual(reminder['project'], project)
        self.assertNotIn(str(path), str(reminder))
        path.rmdir()
        original.rename(path)
        result = json.loads(self.cli(*request))
        pane = result['target']['pane']
        self.assertEqual(json.loads(self.cli('address', pane))['project'], project)
        split = json.loads(self.cli(*scope, self.layout()['revision'], pane, 'left', '1'))
        other = split['target']['pane']
        self.assertEqual(json.loads(self.cli('address', other))['project'], project)
        failed, opened, child = json.loads(self.cli('reminders'))['reminders']
        self.assertEqual(failed, reminder)
        self.assertEqual(opened['operation'], result['operation'])
        self.assertEqual(child['operation'], split['operation'])
        self.assertEqual(child['placement']['anchor'], result['target'])
        self.assertEqual(child['project'], project)
        for target in (pane, other):
            self.cli('send', target, data=f'pwd -P > {target}\nexit\n'.encode())
            self.cli('wait', target, '3')
            self.assertEqual((path / target).read_text().strip(), str(path))

    def test_project_display_is_explicit_and_does_not_change_the_root(self):
        root = self.root / 'source'
        root.mkdir()
        project = self.add(root.name)
        space = self.cli('space-new', 'Display')
        launch = ('project-open', project, space, '--operation', OP, '--grid', '111x39', '--cell-pixels', '8x17')
        pane = self.cli(*launch)
        self.assertEqual(self.status(pane)['size'], dict(cols=111, rows=39))
        self.assertEqual(self.cli(*launch), pane)
        self.cli(*launch[:-2], failure='Conflict')
        self.cli('send', pane, data=b'stty size > size; exit\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual((root / 'size').read_text(), '39 111\n')

    def test_reject_invalid_and_stale_reviews_before_adding(self):
        root = self.root / 'candidate'
        self.cli('project-review', root, failure='Missing')
        root.touch()
        self.cli('project-review', root, failure='Invalid')
        root.unlink()
        root.mkdir()
        control = self.root / 'unsafe\nname'
        control.mkdir()
        self.cli('project-review', control, failure='Invalid')
        review = self.review(root)['review']
        for token in ('unreviewed', '0' * 64):
            self.cli('project-add', root, token, failure='Stale')
        original = root.rename(self.root / 'original')
        self.cli('project-add', root, review, failure='Stale')
        root.mkdir()
        self.cli('project-add', root, review, failure='Stale')
        alias = self.root / 'choice'
        alias.symlink_to(original)
        token = self.review(alias)['review']
        self.cli('project-add', original, token, failure='Stale')
        alias.unlink()
        alias.symlink_to(root)
        self.cli('project-add', alias, token, failure='Stale')
        self.assertEqual(self.projects(), [])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_open_never_redirects_but_replay_still_returns_prior_receipt(self):
        root = self.root / 'project'
        root.mkdir()
        project = self.add(root)
        space = self.layout()['space']
        launch = ('project-open', project, space)
        replay = (*launch, '--operation', OP)
        pane = self.cli(*replay)
        pid = self.status(pane)['pid']
        layout = self.layout()
        original = root.rename(self.root / 'displaced')
        root.symlink_to(root)
        self.assertEqual(self.projects()[0]['state'], 'unavailable')
        root.unlink()
        for state in ('missing', 'changed'):
            if state == 'changed':
                root.mkdir()
            self.assertEqual(self.projects(), [dict(id=project, root=str(root),
                                                     name=root.name, state=state)])
            refused = self.invoke(*launch)
            self.assertNotEqual(refused.returncode, 0)
            self.assertRegex(refused.stderr, r'gentrix: (LaunchFailed|Stale)')
            self.assertFalse(refused.stdout)
            self.assertEqual(self.cli(*replay), pane)
            self.assertEqual(self.status(pane)['pid'], pid)
            self.assertEqual(self.layout(), layout)
            self.assertEqual([s['target']['pane'] for s in json.loads(self.cli('list'))], [pane])
        root.rmdir()
        original.rename(root)
        self.assertEqual(self.projects()[0]['state'], 'available')
        self.assertNotEqual(self.cli(*launch), pane)

    def test_search_ranks_identity_before_labels_and_distinguishes_empty_spaces(self):
        spare = self.cli('space-new', 'Build cache')
        vacant = self.cli('space-new', 'Build')
        group = self.cli('space-new', 'Build tools')
        def launch(label, *opts):
            return self.cli('open', *opts, '--purpose', label, '--', '/bin/cat')
        inside = launch('Rebuild')
        prefix = launch('Building')
        exact = launch('Build')
        tied = launch('BUILD')
        member = launch('Monitor', '--space', group)
        ref = 'task:' + json.loads(self.cli('address', exact))['task']
        disguised = launch(ref)
        def search(text):
            return json.loads(self.cli('search', text))
        def ordered(text):
            return [r['target']['pane'] for r in search(text)['results']]
        owner = self.layout()['instance']
        self.assertEqual(json.loads(self.cli('search', 'build', '--instance', owner['boot'], owner['keeper'])), search('build'))
        self.cli('search', '--instance', owner['boot'], 'f' * 32, failure='Stale')
        self.assertEqual(ordered(' build '), [exact, tied, prefix, member, inside])
        self.assertEqual(ordered(' ' + ref.upper() + ' '), [exact])
        self.assertEqual(ordered(ref[:10]), [r['target']['pane'] for r in search('')['results']
                                            if r['task'].startswith(ref[5:10])])
        absent = 'task:' + 'a' * 32
        launch(absent)
        self.cli('space-new', absent)
        self.assertFalse(ordered(absent))
        self.assertFalse(search(absent)['emptySpaces'])
        self.assertFalse(ordered(ref + '0'))
        self.assertIn(disguised, ordered('task:'))
        self.assertFalse(search('task:')['emptySpaces'])
        self.assertEqual(ordered('name:' + ref), [disguised])
        self.assertEqual(ordered('label:' + ref), [disguised])
        self.assertEqual(ordered('LABEL:Build'), [exact])
        self.assertEqual(ordered(' label:BUILD'), [tied])
        self.assertEqual(search('label:Build')['results'][0]['purposeMatches'], 1)
        self.assertFalse(search('label:Build')['emptySpaces'])
        for text in ('label:', 'label:build', 'label:Build ', 'label: Build', 'label:Terminal', 'label:Build tools'):
            self.assertFalse(ordered(text))
            self.assertFalse(search(text)['emptySpaces'])
        decoy = launch('label:Build')
        self.assertEqual(ordered('label:Build'), [exact])
        self.assertEqual(ordered('name:label:Build'), [decoy])
        self.assertEqual(search('build')['emptySpaces'], [
            dict(space=vacant, spaceName='Build'), dict(space=spare, spaceName='Build cache')])
        self.assertEqual(search(vacant)['emptySpaces'], [dict(space=vacant, spaceName='Build')])
        self.assertFalse(search(vacant)['results'])
        tab = json.loads(self.cli('address', member))['tab']
        self.cli('park', tab, '1', 'unlimited')
        held = search(group)
        self.assertFalse(held['emptySpaces'])
        self.assertTrue(held['results'][0]['parked'])
        self.assertFalse(search('absent')['emptySpaces'])

    def test_search_words_rank_after_whole_phrases_and_stay_on_one_destination(self):
        group = self.cli('space-new', 'Northern staging')
        vacant = self.cli('space-new', 'Eastern release bench')
        def launch(label, *opts):
            return self.cli('open', '--purpose', label, *opts, '--', '/bin/cat')
        scattered = launch('Release candidate', '--space', group)
        other = launch('Staging local release')
        substring = launch('Test release staging now')
        prefix = launch('Release staging two')
        exact = launch('Release staging')
        def results(query):
            return json.loads(self.cli('search', query))
        def ordered(query):
            return [r['target']['pane'] for r in results(query)['results']]
        self.assertEqual(ordered('RELEASE staging'), [exact, prefix, substring, scattered, other])
        self.assertEqual(ordered('name:sTaG\t  didATE'), [scattered])
        self.assertEqual(ordered('cand release nor'), [scattered])
        self.assertEqual(ordered('label:Release staging'), [exact])
        self.assertEqual(results('BENCH  EAST')['emptySpaces'], [dict(space=vacant, spaceName='Eastern release bench')])
        for bad in ('stagdidate', 'releasestaging', 'candidate local-test', 'label:candidate release',
                    'task:release staging', scattered[:18] + ' release', ' '.join(['release'] * 33)):
            self.assertEqual(ordered(bad), [], bad)
        self.assertEqual(ordered(' '.join(['release'] * 31 + ['candidate'])), [scattered])

    def test_complete_ids_never_select_purposes_paths_or_empty_space_names(self):
        missing = 'abcdef01' * 4
        root = self.root / ('work-' + missing)
        root.mkdir()
        project = self.add(root)
        space = self.cli('space-new', 'Group')
        left = self.cli('project-open', project, space)
        right = self.cli('split', left, 'right', '1', '--purpose', missing, '--', '/bin/cat')
        address = json.loads(self.cli('address', right))
        fake = self.cli('open', '--purpose', right, '--', '/bin/cat')
        empty = self.cli('space-new', missing.upper())
        named = self.cli('space-new', right)
        zero = self.cli('open', '--purpose', '0' * 32, '--', '/bin/cat')

        def matches(text):
            data = json.loads(self.cli('search', text))
            return ([r['target']['pane'] for r in data['results']], [s['space'] for s in data['emptySpaces']])

        for key in (missing, '0' * 32):
            self.assertEqual(matches(key), ([], []))
        for key in (right, address['task'], address['target']['run']):
            self.assertEqual(matches(' ' + key.upper() + ' '), ([right], []))
        for key in (project, address['tab'], space):
            self.assertEqual(matches(key), ([left, right], []))
        self.assertEqual(matches(empty), ([], [empty]))
        self.assertEqual(matches('NAME:' + missing), ([right, left], [empty]))
        self.assertEqual(matches('name:' + right), ([fake], [named]))
        self.assertEqual(matches('name:' + '0' * 32), ([zero], []))
        self.assertEqual(matches('abcdef01abcdef01abcdef01abcdef0'), ([right, left], [empty]))
        for field, key, expected in [('tab', address['tab'], [left, right]), ('space', space, [left, right]),
                                     ('project', project, [left, right]), ('pane', right, [right]),
                                     ('task', address['task'], [right]), ('run', address['target']['run'], [right])]:
            self.assertEqual(matches(' ' + field.upper() + ': ' + key.upper() + ' '), (expected, []))
            self.assertEqual(matches(field + ':' + key + '0'), ([], []))
            report = self.cli('address', '--explain', field + ':' + key.upper())
            self.assertNotIn(str(root), report)
            self.assertEqual([c['target']['pane'] for c in json.loads(report)['candidates']], expected)
        self.assertEqual(json.loads(self.cli('address', '--explain', 'space:' + empty))['status'], 'missing')
        self.assertEqual(matches('space:' + empty), ([], [empty]))
        self.assertEqual(matches('project:'), ([left, right], []))
        self.assertEqual(matches('tab:' + right), ([], []))
        decoy = self.cli('open', '--purpose', 'pane:' + right, '--', '/bin/cat')
        self.assertEqual(matches('pane:' + right), ([right], []))
        self.assertEqual(matches('name:pane:' + right), ([decoy], []))
        self.cli('park', address['tab'], '2', 'unlimited')
        self.assertEqual(matches('tab:' + address['tab']), ([left, right], []))

    def test_project_union_limits_private_samples_and_keeps_exact_tab_guards(self):
        home = self.layout()['space']
        roots = [self.root / name for name in ('included', 'excluded')]
        for root in roots:
            root.mkdir()
            self.git(root, 'init', '-q', '-b', root.name)
        project, other = map(self.add, roots)
        first = self.cli('project-open', project, home)
        split = self.cli('split', first, 'right', '1', '--', '/bin/sh', '-i')
        excluded = self.cli('project-open', other, home)
        # A matching working directory is not a project binding.
        plain = self.cli('open', '--cwd', roots[1], '--', '/bin/sh', '-i')
        self.cli('project-open', project, self.cli('space-new', 'Away'))
        selected = [first, split, plain]
        for pane in selected:
            self.cli('send', pane, data=br"printf '\033]133;A\007$ \033]133;B\007scopehit\n\033]133;C\007scopehit\n"
                     br"\033]133;D;0\007scan-%s\n' done" + b'\n')
            self.cli('wait-output', pane, '3', '--screen', 'scan-done')
        self.cli('send', excluded, data=b'echo scopehit\n')
        self.cli('wait-output', excluded, '3', '--screen', 'scopehit')
        layout = self.layout()
        owner = layout['instance']
        pin = ('--layout', layout['revision'], '--instance', owner['boot'], owner['keeper'])
        tab = json.loads(self.cli('address', first))['tab']
        outside = json.loads(self.cli('address', excluded))['tab']
        absent = 'f' * 32
        union = ['unbound', absent, project]

        def scan(command, *args, projects=union, failure=None):
            scope = ('--projects', ','.join(projects)) if projects else ()
            raw = self.cli(*command, '--space', home, *scope, '--state', 'open', *args, *pin,
                           data=b'scopehit', failure=failure)
            report = json.loads(raw)
            if failure:
                self.assertEqual(report, {'refused': failure.lower()})
            elif projects:
                self.assertEqual(report['projects'], projects)
            else:
                self.assertNotIn('projects', report)
            return report

        samples = [('search-output',), ('search-output', '--recent', '4'), ('search-output', '--command'),
                   ('search-output', '--output'), ('processes',), ('search-folders',)]
        linked = ('gents', 'search-linked')
        branches = ('search-branches',)
        scratch = ('search-folders', '--scratch')
        for command in [*samples, linked, scratch, branches]:
            with self.subTest(command=command):
                empty = scan(command, projects=[absent])
                self.assertEqual((empty['eligible'], empty['results']), (0, []))
                scan(command, '--tab', outside, failure='Stale')
                scan(command, '--tab', absent, failure='Missing')
                scan(command, projects=[])
        for command in samples:
            with self.subTest(command=command):
                report = scan(command)
                self.assertEqual((report['eligible'], report['scanned'], report['limited']), (3, 3, False))
                self.assertEqual([hit['target']['pane'] for hit in report['results']], selected)
                if command == ('processes',):
                    self.assertEqual(report['observed'], 3)
                if command == ('search-folders',):
                    self.assertEqual(report['results'][-1]['starting'], str(roots[1]))
        exact = scan(('processes',), '--tab', tab)
        self.assertEqual((exact['eligible'], exact['scanned']), (2, 2))
        self.assertEqual([hit['target']['pane'] for hit in exact['results']], [first, split])
        prompts = scan(linked)
        self.assertEqual((prompts['eligible'], prompts['unlinked'], prompts['documents']), (3, 3, 0))

        watch = self.watch_reads(roots[1] / '.git/HEAD')
        report = scan(branches)
        self.assertEqual((report['eligible'], report['named']), (1, 1))
        row, = report['results']
        self.assertEqual((row['project'], [m['target']['pane'] for m in row['tasks']]), (project, [first, split]))
        scan(branches, '--tab', outside, failure='Stale')
        self.assertEqual(scan(branches, projects=[absent])['eligible'], 0)
        with self.assertRaises(BlockingIOError):
            os.read(watch, 4096)
        both = scan(branches, projects=[other, project])
        self.assertTrue(os.read(watch, 4096))
        self.assertEqual([hit['project'] for hit in both['results']], [project, other])
        self.cli('space-new', 'Changed')
        scan(('search-output',), projects=[absent], failure='Stale')

    def test_project_union_scopes_scratch_and_both_sides_of_blocked_search(self):
        home = self.layout()['space']
        away = self.cli('space-new', 'Away')
        def add_project(name):
            root = self.root / name
            root.mkdir()
            return self.add(root)
        project, other = add_project('first'), add_project('other')
        local = self.cli('project-open', project, home)
        self.cli('project-open', other, home)
        remote = self.cli('project-open', project, away)
        excluded = self.cli('project-open', other, away)
        scratch = self.scratch_task(away, self.scratch_source(self.root))
        self.cli('open', '--space', away, '--', '/bin/cat')
        for pane in (remote, excluded, scratch):
            self.cli('send', pane, data=br"printf '\033]7501;state=blocked:id=private-app\007scan-%s\n' done" + b'\n')
            self.cli('wait-output', pane, '3', '--screen', 'scan-done')
        union = ['unbound', project]
        def scan(*command, projects=union):
            report = json.loads(self.cli(*command, '--projects', ','.join(projects)))
            self.assertEqual(report['projects'], projects)
            self.assertNotIn('project', report)
            self.assertEqual(report['eligible'], report['scanned'])
            return report['eligible'], [r['target']['pane'] for r in report['results']]

        folders = ('search-folders', '--scratch')
        self.assertEqual(scan(*folders, projects=[project]), (0, []))
        self.assertEqual(scan(*folders), (2, [scratch]))
        self.assertEqual(scan('search-blocked', home), (3, [local, remote, scratch]))
        self.assertEqual(scan('search-blocked', '--open'), (4, [remote, scratch]))
        self.assertEqual(scan('search-blocked', '--open', '--space', away, projects=['unbound']), (2, [scratch]))
        for selector in (home, '--open'):
            self.assertEqual(scan('search-blocked', selector, projects=['f' * 32]), (0, []))
            self.assertNotIn('projects', json.loads(self.cli('search-blocked', selector)))
        legacy = json.loads(self.cli('search-blocked', '--open', '--project', project))
        self.assertNotIn('projects', legacy)
        self.assertEqual((legacy['project'], legacy['eligible']), (project, 2))

    def test_project_union_rejects_malformed_lists_conflicts_and_more_than_256_entries(self):
        pane = self.cli('open', '--', '/bin/cat')
        ids = [f'{i:032x}' for i in range(1, 256)] + ['unbound']
        full = ','.join(ids)
        report = json.loads(self.cli('processes', '--projects', full))
        self.assertEqual(report['projects'], ids)
        self.assertEqual([r['target']['pane'] for r in report['results']], [pane])
        for value in ('', ',unbound', 'unbound,', ids[0] + ',,unbound', 'unbound,unbound',
                      f'{ids[0]},unbound,{ids[0]}', 'Unbound', ' unbound', 'unbound ', 'A' * 32,
                      'a' * 31, 'a' * 33, 'g' * 32, 'project:' + ids[0], full + ',' + 'f' * 32):
            with self.subTest(value=value):
                result = self.invoke('processes', '--projects', value)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
        self.assertEqual(self.cli('processes', '--projects', failure='Gentrix'), '')
        duplicate = ('--projects', ids[0], '--projects', 'unbound')
        self.assertEqual(self.cli('search-output', *duplicate, data=b'x', failure='Gentrix'), '')
        for flags in (('--project', ids[0], '--projects', 'unbound'), ('--projects', 'unbound', '--project', ids[0])):
            self.assertEqual(self.cli('search-blocked', '--open', *flags, failure='Gentrix'), '')

    def test_output_scan_uses_layout_order_and_pins_space_state_and_occupants(self):
        group = self.cli('space-new', 'Group')
        def launch(*args):
            pane = self.cli('open', *args, '--', '/bin/sh', '-c', 'echo blue-skies; exec cat')
            self.cli('wait-output', pane, '3', '--screen', 'blue-skies')
            return pane
        home, held, open_ = launch(), launch('--space', group), launch('--space', group)
        def scan(*args):
            return json.loads(self.cli('search-output', *args, data=b'blue-skies'))
        self.cli('park', json.loads(self.cli('address', held))['tab'], '1', 'unlimited')
        before = [self.status(p)['grants'] for p in (home, held, open_)]
        layout = self.layout()
        instance = layout['instance']
        pin = ('--layout', layout['revision'], '--instance', instance['boot'], instance['keeper'])
        all_ = scan(*pin)
        self.assertEqual(all_['instance'], instance)
        self.assertEqual(all_['revision'], layout['revision'])
        self.assertEqual([r['target']['pane'] for r in all_['results']], [home, held, open_])
        held_hit = all_['results'][1]
        tab = held_hit['tab']
        only = scan('--tab', tab, '--space', group, '--state', 'parked', *pin)
        self.assertEqual((only['tab'], only['scanned'], only['eligible'], only['results']), (tab, 1, 1, [held_hit]))
        for extra in (['--space', layout['space']], ['--state', 'open']):
            self.cli('search-output', '--tab', tab, *extra, *pin, data=b'blue-skies', failure='Stale')
        self.cli('search-output', '--tab', 'f' * 32, *pin, data=b'blue-skies', failure='Missing')
        self.cli('search-output', '--tab', tab, '--tab', tab, *pin, data=b'blue-skies', failure='Gentrix')
        self.assertFalse(all_['limited'])
        self.assertEqual(all_['unavailable'], 0)
        for state, expected in [('parked', held), ('open', open_)]:
            scoped = scan('--state', state, '--space', group, *pin)
            self.assertEqual((scoped['scanned'], scoped['eligible']), (1, 1))
            hit, = scoped['results']
            self.assertEqual((hit['target'], hit['state']), (self.status(expected)['target'], state))
        self.assertEqual(scan('--space', layout['space'], '--state', 'parked')['eligible'], 0)
        self.assertEqual(before, [self.status(p)['grants'] for p in (home, held, open_)])
        self.assertEqual(self.layout(), layout)
        self.cli('space-new', 'Later')
        self.cli('search-output', *pin, data=b'blue-skies', failure='Stale')
        self.cli('search-output', '--instance', instance['boot'], 'f' * 32, data=b'blue-skies', failure='Stale')

    def test_search_is_passive_and_evidence_is_bound_to_the_original_task(self):
        root = self.root / 'Project folder'
        root.mkdir()
        project = self.add(root)
        space = self.cli('space-new', 'Group')
        left = self.cli('project-open', project, space)
        right = self.cli('split', left, 'right', '1', '--purpose', 'Builder', '--', '/bin/cat')
        other = self.cli('open', '--purpose', 'Builder', '--', '/bin/cat')
        self.cli('send', right, data=b'only-in-terminal\n')
        before = self.status(right)
        layout = self.layout()
        by_name = json.loads(self.cli('search', 'builder'))
        self.assertEqual(by_name['layout'], layout)
        self.assertEqual([r['target']['pane'] for r in by_name['results']], [right, other])
        self.assertNotIn('only-in-terminal', str(by_name))
        self.assertNotIn('Builder', self.cli('saved'))
        dest = by_name['results'][0]
        self.assertEqual((dest['root'], dest['spaceName']), (str(root), 'Group'))
        for key in [project, 'project FOLDER', space, 'Group']:
            hits = json.loads(self.cli('search', key))['results']
            self.assertEqual([r['target']['pane'] for r in hits], [left, right])
        ref = 'task:' + dest['task']
        for key in [right, ref, dest['target']['run']]:
            self.assertEqual(json.loads(self.cli('search', key))['results'], [dest])
        self.assertEqual(json.loads(self.cli('search', 'absent'))['results'], [])
        self.assertEqual(self.status(right)['grants'], before['grants'])
        self.cli('park', dest['tab'], '2', 'unlimited')
        self.assertTrue(json.loads(self.cli('search', ref))['results'][0]['parked'])
        sealed = self.status(right)['grants']
        labels = json.loads(self.cli('search', 'label:Builder'))['results']
        self.assertEqual([(r['target']['pane'], r['purposeMatches'], r['parked']) for r in labels],
                         [(right, 2, True), (other, 2, False)])
        self.assertFalse(json.loads(self.cli('search', 'label:Terminal'))['results'])
        wrong = ('--target', json.dumps(self.status(other)['target']))
        self.cli('evidence', ref, *wrong, failure='Stale terminal target')
        self.cli('history', ref, before['frame'], '0', '1', *wrong, failure='Stale terminal target')
        cut = json.loads(self.cli('evidence', ref))
        self.assertEqual(cut['target'], before['target'])
        self.assertIn('only-in-terminal', cut['text'])
        self.assertEqual(self.status(right)['grants'], sealed)
        self.restart(cold=True)
        self.assertEqual(json.loads(self.cli('search'))['results'], [])
        self.cli('evidence', ref, failure='Missing')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_competing_aliases_add_one_project(self):
        root = self.root / 'repository'
        root.mkdir()
        alias = self.root / 'alias'
        alias.symlink_to(root)
        requests = [(path, self.review(path)['review']) for path in (root, alias)]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda args: self.invoke('project-add', *args), requests))
        winner, = [p for p in results if not p.returncode]
        loser, = [p for p in results if p.returncode]
        self.assertIn('gentrix: Conflict', loser.stderr)
        for result in results:
            self.assertRegex(result.stderr, r'^operation [0-9a-f]{32}\n')
        self.assertEqual(self.projects(), [dict(id=winner.stdout.strip(), root=str(root),
                                                name=root.name, state='available')])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_concurrent_distinct_additions_survive_restart(self):
        roots = [self.root / name for name in ('red', 'green', 'blue')]
        for root in roots:
            root.mkdir()
        with ThreadPoolExecutor(len(roots)) as pool:
            ids = list(pool.map(self.add, roots))
        self.assertEqual(len(set(ids)), len(roots))
        self.restart(cold=True)
        self.assertCountEqual(self.projects(), [
            dict(id=i, name=root.name, root=str(root), state='available')
            for i, root in zip(ids, roots)
        ])

    def test_offline_setup_comparison_never_imports_a_binding_or_requires_a_valid_profile(self):
        source = EXAMPLE.read_bytes().replace(b'"studio"', b'"local"')
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_bytes(source)
        project = self.add(self.root)
        a = json.loads(self.cli('route', 'report'))
        proof = json.loads(self.cli('route', 'review', 'atlas', project))['review']
        self.cli('route', 'bind', 'atlas', project, proof)
        b = json.loads(self.cli('route', 'report'))
        self.assertEqual(a['fingerprint'], b['fingerprint'])
        self.assertEqual([r['state'] for r in b['workspaces']], ['available', 'unsupported place'])
        for private in project, str(self.root), 'checkout', 'gents', 'keeper', 'revision', 'label':
            self.assertNotIn(private, json.dumps(b))
        baseline = self.cli('route', 'saved')
        profile.write_text('schema=1\n')
        details = json.loads(self.cli('route', 'details'))
        self.assertEqual(details['removed'], {'atlas':project})
        self.assertEqual(details['report']['workspaces'], [])
        self.assertNotIn('atlas', self.cli('route', 'report'))
        stop(self.node)
        stop(self.keeper)
        profile.write_text('schema = [')
        path = self.root / 'a.json'
        path.write_text(json.dumps(a))
        def compare(other, failure=None):
            return self.cli('config', 'compare-setups', path, '-', data=json.dumps(other).encode(), failure=failure)
        result = json.loads(compare(b))
        self.assertTrue(result['sameIntent'])
        self.assertEqual((result['left'], result['right'], result['conflicts']), (a, b, []))
        def checks(result):
            return {row.get('route', row['field']): row['review'] for row in result['checks']}
        review = checks(result)
        self.assertEqual(set(review), {'layoutLaunch', 'atlas', 'beacon'})
        self.assertTrue(review['atlas'].startswith('A:') and 'local project' in review['atlas'])
        self.assertTrue(review['layoutLaunch'].startswith('Both:'))
        self.assertIn('Do not substitute', review['beacon'])
        # A pasted fingerprint cannot override conflicting portable projections.
        for other, conflict in [(dict(b, hostShellDefault=False), 'hostShellDefault'),
                                (dict(b, workspaces=b['workspaces'][::-1]), 'routeOrder'),
                                (dict(b, workspaces=[]), 'routeOrder')]:
            conflict_report = json.loads(compare(other))
            self.assertFalse(conflict_report['sameIntent'])
            self.assertEqual(conflict_report['conflicts'], [conflict])
            self.assertIn('Reports conflict', checks(conflict_report)['atlas'])
        other = dict(b, fingerprint='c'*64, workspaces=[b['workspaces'][0], dict(id='Atlas', state='available')])
        changed = json.loads(compare(other))
        self.assertFalse(changed['sameIntent'])
        self.assertEqual(changed['conflicts'], [])
        self.assertIn('definitions first', checks(changed)['atlas'])
        self.assertIn('A: Route not listed', checks(changed)['Atlas'])
        self.assertIn('B: Route not listed', checks(changed)['beacon'])
        for state, hint in [('changed', 'checkout identity'), ('unavailable', 'storage access'),
                            ('missing', 'original volume'), ('missing project', 'catalog'), ('review required', 'layout')]:
            device = dict(b, layoutLaunch=True, workspaces=[dict(id='atlas', state=state), b['workspaces'][1]])
            notes = checks(json.loads(compare(device)))
            self.assertIn('B: Check' if state != 'changed' else 'B: Verify', notes['atlas'])
            self.assertIn(hint, notes['atlas'])
            self.assertTrue(notes['layoutLaunch'].startswith('A:'))
        for wrong in (dict(b, schema=2), dict(b, workspaces=b['workspaces'] * 2), dict(b, observedUnixMs=0),
                      dict(b, fingerprint='z'*64), dict(b, project=project), dict(b, workspaces=[dict(id='../dir', state='missing')]),
                      dict(b, workspaces=[dict(id='ok', state='fake')])):
            self.assertFalse(compare(wrong, failure='Invalid or unsupported'))
        self.cli('config', 'compare-setups', path, '-', data=b'x'*262145, failure='256 KiB')
        self.assertEqual(self.cli('route', 'saved'), baseline)
        self.assertEqual(profile.read_text(), 'schema = [')

    def test_setup_review_preserves_route_order_at_the_report_limit_and_does_not_invent_checks(self):
        stop(self.node)
        stop(self.keeper)
        routes = [dict(id=f'route-{i}', state='available') for i in range(512)]
        first = dict(schema=1, observedUnixMs=1, fingerprint='a'*64, hostShellDefault=True,
                     layoutLaunch=True, workspaces=routes)
        def compare(right, failure=None):
            return self.cli('config', 'compare-setups', data=json.dumps([json.dumps(first), json.dumps(right)]).encode(), failure=failure)
        self.assertEqual(json.loads(compare(dict(first, observedUnixMs=2)))['checks'], [])
        second = dict(first, fingerprint='b'*64, workspaces=[dict(id=f'other-{i}', state='unbound') for i in range(512)])
        plan = json.loads(compare(second))
        self.assertEqual([row['route'] for row in plan['checks']], [r['id'] for r in routes + second['workspaces']])
        second['workspaces'].append(dict(id='extra', state='available'))
        self.assertFalse(compare(second, failure='Invalid or unsupported'))
        self.cli('list', failure='cannot connect')

    def test_route_workspace_match_is_private_scoped_and_never_substitutes_a_machine(self):
        root = self.root / 'one/same'
        other = self.root / 'two/same'
        for path in root, other:
            path.mkdir(parents=True)
        left, right = self.add(root), self.add(other)
        source = EXAMPLE.read_bytes().replace(b'"studio"', b'"local"')
        plan = json.loads(self.cli('config', 'plan', '-', data=source))
        self.cli('config', 'apply', '-', plan['plan'], data=source)
        profile = self.root / '.config/gentrix/gentrix.toml'
        export = self.cli('config', 'export', '--exact')
        def routes():
            return json.loads(self.cli('route'))
        def state():
            return routes()['routes'][0]['state']
        def bind(project):
            review = json.loads(self.cli('route', 'review', 'atlas', project))
            self.assertEqual(review['fingerprint'], plan['fingerprint'])
            self.assertEqual(review['root'], str(root if project == left else other))
            return ('route', 'bind', 'atlas', project, review['review'])
        self.assertEqual([r['state'] for r in routes()['routes']], ['unbound', 'unsupported place'])
        self.cli('route', 'review', 'beacon', left, failure='no machine substitution')
        self.cli('route', 'review', 'Atlas', left, failure='Missing route ID')
        self.cli('route', 'review', 'atlas', '2' * 32, failure='Missing project ID')
        first, second = bind(left), bind(right)
        self.assertIsNone(routes()['revision'])
        self.cli(*first[:-2], right, first[-1], failure='Stale')
        self.restart(cold=True)
        self.cli(*first, failure='Stale')
        first = bind(left)
        winner = json.loads(self.cli(*first))
        self.assertEqual(winner['project'], left)
        self.assertEqual(routes()['routes'][0]['project'], left)
        self.assertEqual(state(), 'available')
        self.assertEqual(routes()['fingerprint'], plan['fingerprint'])
        self.assertEqual(self.cli('config', 'export', '--exact'), export)
        self.assertEqual(profile.read_bytes(), source)
        self.assertNotIn(left, self.cli('config', 'show'))
        record = self.root / 'state/gentrix-desktop/route-bindings'
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(bytes(root), record.read_bytes())
        second = bind(right)
        for old, new, expected in [(b'"Atlas"', b'"Other"', 'available'),
                                   (b'size = 14', b'size = 15', 'available'),
                                   (b'"atlas-checkout"', b'"new"', 'review required'),
                                   (b'"gents"', b'"shell"', 'review required'),
                                   (b'"Host"', b'"Bay"', 'review required'),
                                   (b'62, 38', b'61, 39', 'review required'),
                                   (b'"local"', b'"laptop"', 'unsupported place')]:
            proposed = source.replace(old, new)
            preview = json.loads(self.cli('config', 'plan', '-', data=proposed))
            by_id = {r['id']: r for r in preview['routeChanges']}
            if old == b'size = 14':
                self.assertFalse(by_id)
            else:
                self.assertEqual(by_id['atlas']['matchScope'], 'unchanged' if expected == 'available' else 'changed')
                self.assertEqual('beacon' in by_id, old == b'"Host"')
                if old == b'62, 38':
                    self.assertEqual(by_id['atlas']['fields'], ['layoutDefinition'])
            self.assertNotIn(left, json.dumps(preview))
            self.assertEqual(state(), 'available')
            profile.write_bytes(proposed)
            self.assertEqual(state(), expected, old)
            self.assertNotEqual(self.invoke(*second).returncode, 0)
            profile.write_bytes(source)
        moved = root.rename(self.root / 'moved')
        self.assertEqual(state(), 'missing')
        root.mkdir()
        self.assertEqual(state(), 'changed')
        self.cli('route', 'review', 'atlas', left, failure='unavailable or changed')
        root.rmdir()
        moved.rename(root)
        self.assertEqual(state(), 'available')
        contenders = (bind(left), second)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda cmd: self.invoke(*cmd), contenders))
        saved, = [json.loads(r.stdout) for r in results if r.returncode == 0]
        self.cli('route', 'forget', 'atlas', winner['revision'], failure='changed')
        self.assertEqual(json.loads(self.cli('list')), [])
        stop(self.node)
        stop(self.keeper)
        profile.write_bytes(b'schema = [')
        self.assertEqual(json.loads(self.cli('route', 'saved'))['bindings'], {'atlas':saved['project']})
        self.cli('route', 'forget', 'atlas', saved['revision'])
        self.assertEqual(json.loads(self.cli('route', 'saved'))['bindings'], {})
        self.assertEqual(profile.read_bytes(), b'schema = [')
        profile.write_bytes(source)
        self.restart(cold=True)
        self.assertEqual(state(), 'unbound')
        record.write_bytes(b'broken')
        self.cli('route', failure='damaged')
        self.cli('route', 'forget', 'atlas', saved['revision'], failure='damaged')
        self.assertEqual(record.read_bytes(), b'broken')
        self.assertEqual(self.cli('config', 'export', '--exact'), export)

    def test_catalog_remains_editable_without_offering_host_shells_until_profile_repair(self):
        pane = self.cli('open', '--', '/bin/cat')
        root = self.root / 'work'
        root.mkdir()
        project = self.add(root)
        layout = self.layout()
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = os.path.abspath(capture)
        for policy in ('schema=1\n[workspace]\nenvironment="Bay"\n', 'schema=99\n'):
            profile.write_text(policy)
            sp.run([self.bin / 'gentrix-qt-test', '--project-access', pane, project], cwd=self.root,
                   env=env, check=True, timeout=25)
            self.assertEqual(self.layout(), layout)
            self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
            self.assertEqual([item['id'] for item in self.projects()], [project])
        self.assertEqual(self.cli('capture', pane), 'keptkept')

    def test_host_profile_and_blocked_storage_refuse_without_launch(self):
        root = self.root / 'project'
        root.mkdir()
        space = self.layout()['space']
        profile = b'schema=1\n[workspace]\nenvironment="Bay"\n'
        plan = json.loads(self.cli('config', 'plan', '-', data=profile))
        self.cli('config', 'apply', '-', plan['plan'], data=profile)
        project = self.add(root)
        launch = ('project-open', project, space)
        self.cli(*launch, failure='not supported')
        path = self.root / '.config/gentrix/gentrix.toml'
        path.write_text('schema = [')
        self.cli(*launch, failure='Profile rejected')
        path.write_text('schema = 1\n')
        other = self.root / 'another'
        other.mkdir()
        token = self.review(other)['review']
        catalog = self.root / 'state/gentrix/catalog'
        stop(self.node)
        catalog.chmod(0o750)
        self.restart()
        self.cli('projects', failure='StorageBlocked')
        self.cli('project-add', other, token, failure='StorageBlocked')
        self.cli(*launch, failure='StorageBlocked')
        self.assertEqual(json.loads(self.cli('list')), [])
        catalog.chmod(0o700)
        self.restart()
        self.assertEqual([p['id'] for p in self.projects()], [project])


if __name__ == '__main__':
    unittest.main(verbosity=2)
