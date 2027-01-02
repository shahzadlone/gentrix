"""Exact presenter bindings on real PTYs, including a retired occupant."""
import json
import os
from pathlib import Path
import subprocess as sp
import unittest

import layout
import runtime


GROUP, FIRST, SECOND, BAY = [c * 32 for c in 'abcd']


def library(root):
    path = root / 'Team notes.json'
    path.write_text(json.dumps(dict(version=1, entries=[
        dict(id=FIRST, parent=GROUP, name='Notes', kind='local'),
        dict(id=GROUP, name='Work / API', kind='group'),
        dict(id=BAY, name='Checkout', kind='bay', bay_id='api'),
        dict(id=SECOND, parent=GROUP, name='Notes', kind='local', order=1),
    ])))
    return path


def imported(desk):
    path = library(desk.root)
    review = json.loads(desk.cli('map', 'preview', path))['review']
    return json.loads(desk.cli('map', 'import', path, review))['revision']


def window(desk, *args):
    env = dict(desk.env, QT_QPA_PLATFORM='offscreen')
    if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
        env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
    sp.run([desk.bin / 'gentrix-qt-test', '--map', *args], cwd=desk.root, env=env, check=True, timeout=35)


class Bookmarks(runtime.LocalDesk):
    def place(self, pane):
        a = json.loads(self.cli('address', pane))
        return ['terminal', a['task'], json.dumps(a['target'])]

    def bind(self, row, revision, pane):
        args = [row, revision, *self.place(pane)]
        token = json.loads(self.cli('map', 'review', *args))['review']
        return json.loads(self.cli('map', 'bind', *args, token))['revision']

    def test_same_folder_same_purpose_never_guesses_or_takes_control(self):
        revision = imported(self)
        args = ['open', '--purpose', 'Notes', '--', '/bin/sh', '-i']
        one, two = self.cli(*args), self.cli(*args)
        fd, _ = self.attach(one)
        runtime.until(fd, b'gx-ready>')
        os.write(fd, b'echo unsubmitted')
        runtime.until(fd, b'unsubmitted')
        before = [self.status(p)['grants'] for p in (one, two)]
        here, there = self.place(one), self.place(two)
        self.cli('map', 'resolve', FIRST, revision, failure='No presenter')
        for entry in [GROUP, BAY]:
            self.cli('map', 'review', entry, revision, *here, failure='local entry')
        review = json.loads(self.cli('map', 'review', FIRST, revision, *here))
        self.assertIsNone(review['previous'])
        private = [FIRST, revision, *here[:2], '--stdin']
        self.assertEqual(json.loads(self.cli('map', 'review', *private, data=here[2].encode())), review)
        self.cli('map', 'bind', *private, review['review'], data=there[2].encode(), failure='unavailable')
        for raw in (b'', b'{}', b'null', b'"not a target"', here[2].encode() + b'{}'):
            refused = self.cli('map', 'review', *private, data=raw, failure='Gentrix')
            self.assertIn('Invalid map', json.loads(refused)['refused'])
        self.cli('map', 'bind', SECOND, revision, *here, review['review'], failure='changed')
        self.cli('map', 'bind', FIRST, revision, *there, review['review'], failure='changed')
        self.cli('map', 'review', FIRST, revision, *here[:2], there[2], failure='unavailable')
        rev = self.bind(FIRST, revision, one)
        self.cli('map', 'bind', FIRST, revision, *here, review['review'], failure='changed')
        rev = self.bind(SECOND, rev, two)
        for row, pane in [(SECOND, two), (FIRST, one)]:
            location = json.loads(self.cli('map', 'resolve', row, rev))['location']
            self.assertEqual(location['target'], self.status(pane)['target'])
            self.assertNotIn('purpose', location)
            inst = location['target']['instance']
            self.cli('map', 'resolve', row, rev, '--instance', inst['boot'], 'e' * 32, failure='Stale')
        self.assertEqual([self.status(p)['grants'] for p in (one, two)], before)
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertFalse((self.root / 'receipt').exists())
        os.write(fd, b'-intact > receipt\nexit\n')
        self.cli('wait', one, '3')
        self.assertEqual((self.root / 'receipt').read_text(), 'unsubmitted-intact\n')
        self.cli('map', 'resolve', FIRST, rev, failure='unavailable')
        runtime.stop(self.node)
        runtime.stop(self.keeper)
        self.cli('map', 'resolve', SECOND, rev, failure='cannot connect')
        self.assertEqual(json.loads(self.cli('map', 'inspect', FIRST, rev))['binding'], review['binding'])
        self.cli('map', 'forget', FIRST, rev)
        self.cli('map', 'forget', SECOND, rev, failure='changed')
        self.assertEqual(json.loads(self.cli('map', 'list'))['bindings'], {SECOND: 'terminal'})
        self.cli('list', failure='cannot connect')

    def test_moved_parked_closed_replaced_and_rebound(self):
        pane = self.cli('open', '--', '/bin/sh', '-i')
        here = self.place(pane)
        revision = imported(self)
        review = json.loads(self.cli('map', 'review', FIRST, revision, *here))
        other = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        self.cli('map', 'bind', FIRST, revision, *here, review['review'], failure='changed')
        rev = self.bind(FIRST, revision, pane)
        location = json.loads(self.cli('address', pane))
        tab = location['tab']
        hold = json.loads(self.cli('park', tab, '2', 'unlimited'))['changed']['hold']
        self.cli('map', 'resolve', FIRST, rev, failure='unavailable')
        self.cli('recover', tab, '3', hold['operation'])
        self.assertEqual(json.loads(self.cli('map', 'resolve', FIRST, rev))['location']['tabRevision'], '4')
        space = self.cli('space-new', 'Other')
        move = json.loads(self.cli('move-review', tab, '4', space))
        self.cli('move', tab, '4', location['space'], space, move['layout'])
        self.cli('map', 'resolve', FIRST, rev, failure='Workspace changed')
        rev = self.bind(FIRST, rev, pane)
        self.cli('send', pane, data=b'exit\n')
        self.cli('wait', pane, '3')
        active, = json.loads(self.cli('tabs'))['layout']['tabs']
        terminal, process, _ = layout.Layout.review(self, active, pane, command='close-pane')
        os.write(terminal, f'close {pane}\n'.encode())
        self.assertEqual(json.loads(process.communicate(timeout=4)[0])['changed']['closed'], pane)
        self.cli('map', 'resolve', FIRST, rev, failure='unavailable')
        self.assertEqual(json.loads(self.cli('map', 'inspect', FIRST, rev))['binding']['terminal']['target']['pane'], pane)
        rev = self.bind(FIRST, rev, other)
        self.assertEqual(json.loads(self.cli('map', 'resolve', FIRST, rev))['location']['target']['pane'], other)
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')

    def test_replaced_project_is_not_the_original_checkout(self):
        rev = imported(self)
        root = self.root / 'work'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        pane = self.cli('project-open', project, json.loads(self.cli('tabs'))['layout']['space'])
        rev = self.bind(FIRST, rev, pane)
        root.rename(self.root / 'moved')
        root.mkdir()
        self.cli('map', 'resolve', FIRST, rev, failure='Project directory')
        self.cli('map', 'review', FIRST, rev, *self.place(pane), failure='Project directory')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def test_refresh_keeps_reading_anchor_and_only_the_exact_selected_draft(self):
        for file, entry in [('insert', dict(id='e' * 32, name='A duplicate', kind='local', order=1)),
                            ('replacement', dict(id=f'{5000:032x}', name='Different duplicate', kind='local'))]:
            (self.root / (file + '.json')).write_text(json.dumps(dict(version=1, entries=[entry])))
        self.exercise_library((9999,))
        extra = self.root / 'extra.json'
        extra.write_text(json.dumps(dict(version=1, entries=[dict(id='f' * 32, name='Duplicate', kind='local')])))
        self.cli('map', 'preview', extra, failure='10,000')
        self.assertEqual(len(json.loads(self.cli('map', 'list'))['entries']), 10000)

    def test_search_large_maps_by_identity_across_rendering_boundaries(self):
        self.exercise_library((199, 200, 201, 10000))

    def exercise_library(self, sizes):
        path = self.root / 'duplicate names.json'
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        pane = self.cli('open', '--', '/bin/cat')
        previous = 0
        for visit, count in enumerate(sizes, start=1):
            with self.subTest(count=count):
                path.write_text(json.dumps(dict(version=1, entries=[
                    dict(id=f'{i:032x}', kind='local', name='Duplicate', order=i)
                    for i in range(count, previous, -1)])))
                token = json.loads(self.cli('map', 'preview', path))['review']
                self.cli('map', 'import', path, token)
                sp.run([self.bin / 'gentrix-qt-test', '--map-size', pane, str(count)],
                       cwd=self.root, env=env, check=True, timeout=25)
                self.assertEqual(self.cli('capture', pane), 'echo original' * visit)
                self.assertEqual(json.loads(self.cli('map', 'list'))['bindings'], {})
                previous = count

    def test_desktop_review_cancel_import_bind_and_focus(self):
        path = library(self.root)
        left = self.cli('open', '--', '/bin/sh', '-i')
        right = self.cli('split', left, 'right', '1', '--', '/bin/sh', '-i')
        # A different writer changes the visible ranks, then reuses the
        # original entry with another terminal. Never inherit its actions.
        book = self.root / 'state/gentrix-desktop/session-map'
        self.bind(FIRST, imported(self), right)
        book.rename(self.root / 'rebound')
        (self.root / 'notes.json').write_text(json.dumps(dict(version=1, entries=[
            dict(id=f'{i:032x}', name='Notes', kind='local', order=i) for i in range(2, 9997)])))
        (self.root / 'earlier.json').write_text(json.dumps(dict(version=1, entries=[
            dict(id='e' * 32, name='Notes', kind='local', order=1)])))
        window(self, left, right, path)
        data = json.loads(self.cli('map', 'list'))
        self.assertEqual(data['bindings'], {FIRST: 'terminal'})
        self.assertEqual(len(json.loads(self.cli('list'))), 2)
        self.assertEqual((self.root / 'receipt').read_text(), 'original-intact\n')
        self.assertEqual(self.status(left)['grants']['writer']['generation'], '1')
        self.assertEqual(self.status(right)['grants']['writer']['generation'], '1')


if __name__ == '__main__':
    unittest.main(verbosity=2)
