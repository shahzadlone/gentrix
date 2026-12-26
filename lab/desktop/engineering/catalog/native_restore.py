"""Time the actual native archive round trip. Compare full application rows, not physical IDs."""

import json
import sys
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path
from time import perf_counter_ns

from load import private_action
from workspace import CATALOG, CLIENTS, COLUMNS, INDEXED, digest, elapsed, fixture, mutate, open_db, populate, snapshot, transaction, view
from trial import disk


@contextmanager
def phase(timings, name):
    t = perf_counter_ns()
    yield
    timings[name] = elapsed(t)
    print(name, timings[name], 'ms', file=sys.stderr, flush=True)


def reconstruct(engine, kit, root, race):
    # Replay only the committed calls. A new schedule could pick different shared-tab winners.
    with closing(open_db(engine, kit, root / 'contended', new=True)) as db:
        db.create(*CATALOG)
        for name in CATALOG[:-1]:
            populate(db, name, fixture(name))
        db.index_titles()
        for r, shared in enumerate(race['common_revisions']):
            for action in [*(private_action(i, r) for i in range(len(CLIENTS))), tuple(shared)]:
                with transaction(db):
                    assert mutate(db, action) == 'applied'
        assert digest(snapshot(db)) == race['state_sha256']


def index_fields():
    for table in CATALOG:
        for column in COLUMNS[table].split():
            if column in INDEXED:
                yield table, column, f'{table}_{column}_ASC'
    yield 'Pane', 'title', 'by_title'


def reindex(db):
    for table, column, name in index_fields():
        config = {'Name': name, 'Fields': [{'Name': column, 'Descending': False}], 'Unique': False}
        db.consume(db.lib.create_index(db.node, db.null, table.encode(), json.dumps(config).encode()))


def verify_links(state):
    for table, rows in state.items():
        assert len({row[0] for row in rows}) == len(rows), table
    spaces = {s[0]: s[1] for s in state['Space']}
    tabs = {t[0]: t for t in state['Tab']}
    assert all(parent == -1 or spaces[parent] == -1 for parent in spaces.values())
    assert Counter(t[1] for t in tabs.values()) == {key: 2 for key in spaces}
    assert Counter(p[1] for p in state['Pane']) == {key: 2 for key in tabs}
    # Verify every revision transition and final split independently of the archived Tab rows.
    current = {key: (50, 0) for key in tabs}
    for _, tab, base, split in sorted(state['Change'], key=lambda r: (r[1], r[2])):
        assert current[tab][1] == base
        current[tab] = (split, base + 1)
    assert current == {key: t[-2:] for key, t in tabs.items()}
    return {'nested_spaces': sum(parent != -1 for parent in spaces.values()), 'tabs': len(tabs),
            'panes': len(state['Pane']), 'receipt_transitions': len(state['Change'])}


def project(db):
    def named(table, row):
        return dict(zip(COLUMNS[table].split(), row, strict=True))

    views = {}
    for name in CLIENTS:
        active = view(db, name)
        tab = active['tabs'][0]
        panes = [named('Pane', p) for p in active['panes'] if p[1] == tab[0]]
        assert len(panes) == 2 and tab[1] == active['space'][0]
        views[name] = {'space': named('Space', active['space']), 'tab': named('Tab', tab), 'panes': panes}
    return views


def full(engine, kit, root):
    timings = {}
    archive, target = root / 'archive', root / 'native'
    with closing(open_db(engine, kit, root / 'contended')) as db:
        expected = snapshot(db)
        originals = project(db)
        with phase(timings, 'backup'):
            db.backup(archive)
    t = perf_counter_ns()
    with phase(timings, 'create_target'):
        db = open_db(engine, kit, target, new=True)
    with closing(db):
        if engine == 'defra':
            # basic_import commits documents individually. Avoid maintaining secondary
            # indexes for those writes; rebuild them once on the private generation.
            with phase(timings, 'schema'):
                db.create(*CATALOG, indexed=False)
            with phase(timings, 'load'):
                db.consume(db.lib.basic_import(db.node, bytes(archive)))
            with phase(timings, 'reindex'):
                reindex(db)
        else:
            with phase(timings, 'load'):
                db.restore(archive)
        closing_at = perf_counter_ns()
    timings['close'] = elapsed(closing_at)
    duration = elapsed(t)
    with phase(timings, 'reopen'):
        db = open_db(engine, kit, target)
    with closing(db):
        with phase(timings, 'read_and_verify'):
            state = snapshot(db)
            assert state == expected
            links = verify_links(state)
            with db.reading():
                for table, column, name in index_fields():
                    if engine == 'defra':
                        assert name.encode() in db.consume(db.lib.get_indexes(db.node, db.null, table.encode()))
                    else:
                        actual = 'by_title' if name == 'by_title' else f'{table}_{column}'
                        assert actual in {r[1] for r in db.db.execute(f'PRAGMA index_list({table})')}
                sample = state['Pane'][-1]
                assert 'by_title' in db.plan(sample[2]) and db.rows('Pane', 'title', sample[2]) == [sample]
            with transaction(db):
                for op in state['Change']:
                    assert mutate(db, op) == 'duplicate'
        with phase(timings, 'read_views'):
            views = project(db)
            assert views == originals
    return {'native': {'backup_ms': timings['backup'], 'restore_ms': duration, 'phases_ms': timings,
                       'bytes': archive.stat().st_size, 'retained': disk(target), 'sha256': digest(state),
                       'rows': sum(map(len, state.values())), 'counts': {k: len(v) for k, v in state.items()},
                       'verified_links': links, 'verified_indexes': len(list(index_fields())),
                       'original_views_sha256': digest(originals)},
            'view_source': 'native', 'views': views}


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    engine, kit, root = sys.argv[1:4]
    root, kit = Path(root), Path(kit)
    if len(sys.argv) == 5:
        reconstruct(engine, kit, root, json.loads(Path(sys.argv[4]).read_bytes())[engine]['contend'])
    print(json.dumps(full(engine, kit, root)))
