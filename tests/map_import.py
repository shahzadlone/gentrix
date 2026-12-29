"""Reviewed Session Map imports through the public CLI, without providers."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess as sp
import unittest

from runtime import LocalDesk


ROOT = dict(id='a' * 32, kind='group', name='Work / Équipe', order=0)
GROUP = dict(id='b' * 32, kind='group', name='Services', parent=ROOT['id'])
BAY = dict(id='c' * 32, kind='bay', name='API', parent=GROUP['id'], order=65535,
           bay_id='payments', repo='https://code.example.invalid/team/api.git', recipe_sha256='f' * 64)
LOCAL = dict(id='d' * 32, kind='local', name='Notes $(touch launched)', parent=ROOT['id'])
BOX = dict(id='e' * 32, kind='container', name=LOCAL['name'], parent=ROOT['id'], order=1)
EMPTY = dict(revision=None, entries=[], bindings={})


class MapImport(LocalDesk):
    def setUp(self):
        super().setUp()
        self.source = self.root / 'shared map.json'

    def write_map(self, rows):
        self.source.write_text(json.dumps(dict(version=1, entries=rows)))

    def preview(self):
        return json.loads(self.cli('map', 'preview', self.source))

    def apply(self, token):
        return json.loads(self.cli('map', 'import', self.source, token))

    def library(self):
        return json.loads(self.cli('map', 'list'))

    def refuse(self):
        self.cli('map', 'preview', self.source, failure='gentrix:')

    def test_literal_tree_review_cancel_apply_replay_and_no_launch(self):
        for name in ('bay', 'podman', 'git', 'gents', 'session-map'):
            tripwire = self.root / name
            tripwire.write_text('#!/bin/sh\n: > "$HOME/provider-ran"\nexit 1\n')
            tripwire.chmod(0o700)
        self.env['PATH'] = f'{self.root}:/usr/bin:/bin'
        rows = [BAY, LOCAL, BOX, GROUP, ROOT]
        ids = [row['id'] for row in rows]
        self.write_map(rows)
        original = self.source.read_bytes()
        review = self.preview()
        token = review['review']
        self.assertRegex(token, '^[0-9a-f]{64}$')
        self.assertEqual(review, dict(entries=rows, added=ids, review=token))
        self.assertEqual(self.library(), EMPTY)  # Dismiss the review without importing.
        self.assertEqual(self.source.read_bytes(), original)
        for args in [(), ('bad',), ('0' * 64,)]:
            self.cli('map', 'import', self.source, *args, failure='gentrix:')
        self.assertEqual(self.library(), EMPTY)

        # A different JSON spelling of the same tree is still what was reviewed.
        self.source.write_text(json.dumps(dict(entries=rows, version=1), ensure_ascii=False, indent=2))
        original = self.source.read_bytes()
        applied = self.apply(token)
        revision = applied['revision']
        self.assertRegex(revision, '^[0-9a-f]{32}$')
        self.assertEqual(applied, dict(revision=revision, added=ids))
        expected = dict(revision=revision, entries=rows, bindings={})
        self.assertEqual(self.library(), expected)
        self.cli('map', 'import', self.source, token, failure='gentrix:')
        matched = self.preview()
        self.assertEqual(matched['entries'], rows)
        self.assertEqual(matched['added'], [])
        self.assertEqual(self.apply(matched['review']), dict(revision=revision, added=[]))
        self.assertEqual(self.library(), expected)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse((self.root / 'provider-ran').exists())
        self.assertFalse((self.root / 'launched').exists())
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual(json.loads(self.cli('projects')), [])

    def test_review_covers_candidate_and_destination(self):
        original = [ROOT, GROUP, BAY]
        self.write_map(original)
        token = self.preview()['review']
        for changed in [[GROUP, ROOT, BAY], [ROOT, GROUP, dict(BAY, name='Other')],
                        [ROOT, GROUP, dict(BAY, recipe_sha256='0' * 64)]]:
            self.write_map(changed)
            self.cli('map', 'import', self.source, token, failure='gentrix:')
        self.assertEqual(self.library(), EMPTY)
        self.write_map([LOCAL, ROOT])
        first = self.apply(self.preview()['review'])
        self.write_map(original)
        self.cli('map', 'import', self.source, token, failure='gentrix:')
        self.assertEqual(self.library()['entries'], [LOCAL, ROOT])
        review = self.preview()
        self.assertEqual(review['entries'], original)
        self.assertEqual(review['added'], [GROUP['id'], BAY['id']])
        second = self.apply(review['review'])
        self.assertNotEqual(second['revision'], first['revision'])
        self.assertEqual(second['added'], review['added'])
        self.assertEqual(self.library()['entries'], [LOCAL, ROOT, GROUP, BAY])
        # Preview order follows the candidate even between two existing rows.
        self.write_map([BAY, BOX, GROUP, ROOT])
        mixed = self.preview()
        self.assertEqual(mixed['entries'], [BAY, BOX, GROUP, ROOT])
        self.assertEqual(mixed['added'], [BOX['id']])

    def test_review_cannot_move_to_another_empty_library(self):
        self.write_map([ROOT])
        token = self.preview()['review']
        self.env['XDG_STATE_HOME'] = str(self.root / 'another-state')
        self.assertEqual(self.library(), EMPTY)
        self.cli('map', 'import', self.source, token, failure='gentrix:')
        self.assertEqual(self.library(), EMPTY)
        self.apply(self.preview()['review'])
        self.assertEqual(self.library()['entries'], [ROOT])

    def test_concurrent_reviews_cannot_both_publish(self):
        def submit(pair):
            source, token = pair
            return sp.run([self.bin / 'gentrix', 'map', 'import', source, token], cwd=self.root,
                          env=self.env, stdin=sp.DEVNULL, capture_output=True, text=True, timeout=10)

        choices = []
        for row in [LOCAL, BOX]:
            self.source = self.root / row['kind']
            self.write_map([ROOT, row])
            choices.append((self.source, self.preview()['review']))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, choices))
        winner, loser = sorted(results, key=lambda r: r.returncode != 0)
        self.assertEqual(winner.returncode, 0, winner.stderr)
        self.assertNotEqual(loser.returncode, 0)
        self.assertIn('gentrix:', loser.stderr)
        self.assertEqual(self.library()['entries'], [ROOT, [LOCAL, BOX][results.index(winner)]])

    def test_conflicts_and_incomplete_ancestry_refuse_whole_batch(self):
        self.write_map([ROOT, GROUP, BAY])
        self.apply(self.preview()['review'])
        prior = self.library()
        self.write_map([LOCAL])  # Existing parent is not a substitute for a self-contained candidate.
        self.refuse()
        for change in [dict(name='Renamed'), dict(parent=ROOT['id']), dict(order=1),
                       dict(bay_id='retargeted'), dict(repo='https://example.invalid/other'),
                       dict(recipe_sha256='a' * 64), dict(id='1' * 32)]:
            with self.subTest(change=change):
                self.write_map([LOCAL, ROOT, GROUP, dict(BAY, **change)])
                self.refuse()
        self.write_map([LOCAL, ROOT, GROUP, dict(BOX, id=BAY['id'])])
        self.refuse()
        self.assertEqual(self.library(), prior)

    def test_strict_objects_and_private_data_never_import(self):
        for text in ['[1, []]', '{"version":1,"entries":[],"version":1}',
                     '{"version":1,"entries":[],"bindings":{}}', '{"version":2,"entries":[]}',
                     '{"version":1}', '{"version":1,"entries":[]} {}',
                     '{"version":1,"entries":[{"name":"Other",' + json.dumps(ROOT)[1:] + ']}']:
            with self.subTest(text=text):
                self.source.write_text(text)
                self.refuse()
        for key in ['cwd', 'path', 'argv', 'hook', 'pane', 'checkout', 'recipe', 'bindings',
                    'approval', 'container_id', 'volume_id', 'session_id', 'presenter']:
            with self.subTest(key=key):
                self.write_map([ROOT, dict(LOCAL, **{key: 'private'})])
                self.refuse()
        self.assertEqual(self.library(), EMPTY)

    def test_invalid_rows_and_relations(self):
        for change in [dict(id='A' * 32), dict(id='a' * 31), dict(id='g' * 32), dict(name=' '),
                       dict(name='line\nbreak'), dict(name='\x1b[2J'), dict(kind='command'),
                       dict(kind={'group': None}), dict(order=-1), dict(order=65536), dict(order=None),
                       dict(parent=None), dict(bay_id='payments'), dict(parent=ROOT['id'])]:
            with self.subTest(change=change):
                self.write_map([dict(ROOT, **change)])
                self.refuse()
        for rows in [[[ROOT['id'], 'Name', 'group']], [ROOT, ROOT], [LOCAL],
                     [ROOT, LOCAL, dict(BOX, parent=LOCAL['id'])], [dict(ROOT, parent=GROUP['id']), GROUP],
                     [ROOT, GROUP, BAY, dict(BAY, id='1' * 32)],
                     [ROOT, dict(BOX, repo=BAY['repo'], recipe_sha256=BAY['recipe_sha256'])]]:
            with self.subTest(rows=rows):
                self.write_map(rows)
                self.refuse()
        self.assertEqual(self.library(), EMPTY)

    def test_bay_metadata_is_paired_and_credential_free(self):
        bare = dict(id=BAY['id'], name='API', kind='bay')
        target = dict(bare, bay_id='api')
        self.write_map([target])
        self.assertEqual(self.preview()['entries'], [target])
        for row in [bare, dict(bare, bay_id='../api'), dict(bare, bay_id=''),
                    dict(target, repo=BAY['repo']), dict(target, recipe_sha256='a' * 64),
                    dict(target, repo=BAY['repo'], recipe_sha256='A' * 64)]:
            self.write_map([row])
            self.refuse()
        for url in ['http://example.invalid/repo', 'https://user@example.invalid/repo',
                    'https://127.0.0.1/repo', 'https://bad host/repo', 'https:///repo',
                    BAY['repo'] + '?token=private', BAY['repo'] + '#fragment']:
            with self.subTest(url=url):
                self.write_map([ROOT, GROUP, dict(BAY, repo=url)])
                self.refuse()

    def test_depth_counts_groups_not_leaves(self):
        rows = [dict(id=f'{i:032x}', kind='group', name=str(i)) for i in range(1, 65)]
        for child, parent in zip(rows[1:], rows):
            child['parent'] = parent['id']
        rows.append(dict(LOCAL, parent=rows[-1]['id']))
        rows.reverse()
        self.write_map(rows)
        self.assertEqual(self.preview()['entries'], rows)
        rows[0]['kind'] = 'group'
        self.write_map(rows)
        self.refuse()

    def test_size_and_count_limits_apply_to_source_and_combined_tree(self):
        self.source.write_bytes(b'{"version":1,"entries":[]}' + b' ' * (4 * 1024 * 1024))
        self.refuse()
        rows = [dict(id=f'{i:032x}', kind='local', name='Desk') for i in range(1, 10_001)]
        self.write_map(rows + [ROOT])
        self.refuse()
        self.write_map(rows)
        self.apply(self.preview()['review'])
        self.write_map([ROOT])
        self.refuse()
        self.assertEqual(self.library()['entries'], rows)

    def test_combined_map_byte_limit(self):
        def batch(start):
            return [dict(id=f'{i:032x}', kind='local', name='x' * 500) for i in range(start, start + 4000)]

        first = batch(1)
        self.write_map(first)
        self.apply(self.preview()['review'])
        self.write_map(batch(4001))
        self.refuse()
        self.assertEqual(self.library()['entries'], first)


if __name__ == '__main__':
    unittest.main(verbosity=2)
