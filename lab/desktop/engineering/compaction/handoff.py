"""Present restored layouts to real Sessions. Keeper authority comes only from a local binding."""

import json
import sqlite3
from contextlib import closing
from time import perf_counter_ns

from journal import Rejected, digest, elapsed, encode, heads, open_store
from journey import NAMES, Session


def select(rows, space):
    choices = heads(rows)[space]
    if len(choices) != 1:
        raise Rejected('unresolved width')
    return next(item[6] for item in rows if item[0] == choices[0])


def apply(layout, name, folder, owner, project):
    # Materialize only a resolved view in Session's real local projection.
    # The source did not export a live epoch or a trusted absolute path.
    view = layout.copy()
    if view.pop('owner') != 'owner:' + name or view.pop('project') != 'project:' + name:
        raise Rejected('foreign binding')
    view.update(epoch=owner.epoch, project=str(project))
    with closing(sqlite3.connect(folder / 'layout.sqlite')) as db, db:
        old, = db.execute('SELECT data FROM view WHERE id=1').fetchone()
        original = json.loads(old)
        assert original.keys() == view.keys() and original['epoch'] == owner.epoch
        assert original['project'] == str(project) and original['width'] != view['width']
        db.execute('UPDATE view SET data=? WHERE id=1', (encode(view),))


def present(db, keeper, folder, space, expected):
    name = NAMES[space]
    folder.mkdir(mode=0o700)
    project = folder / 'project'
    project.mkdir()
    with closing(Session(folder, keeper, project)) as fresh:
        owner = fresh.shells
    try:
        drafts = []
        for pane in (0, 1):
            text = f'echo draft-{name}-{pane}'
            owner.request('send', pane, data=text.encode())
            drafts.append(owner.wait_for(pane, text))
        start = perf_counter_ns()
        with db.reading():
            layout = select(db.scan(space), space)
        read_ms = elapsed(start)
        assert encode(layout) == encode(expected)
        apply(layout, name, folder, owner, project)
        with closing(Session(folder, keeper)) as restored:
            opened_ms = elapsed(start)
            assert restored.shells.epoch == owner.epoch and restored.project == project
            assert restored.lines == drafts
            for key in ('width', 'theme', 'slots', 'active', 'inbox', 'parked'):
                assert getattr(restored, key) == layout[key]
        # A fresh session must defer to the live owner over a stale live view.
        owner.request('park', 1)
        with closing(Session(folder, keeper)) as split:
            assert split.parked
            assert [row.split()[2] for row in owner.request('list').splitlines()[2:]] == ['parked', 'parked']
            split.input('text x')
            split.input('f9')
            assert not split.parked and split.lines == drafts
        return {'read_ms': read_ms, 'through_open_ms': opened_ms, 'layout_sha256': digest(layout),
                'drafts': len(drafts), 'reconciled': True}
    finally:
        owner.request('stop')


def exercise(engine, kit, keeper, root, data):
    mode = 'native' if engine == 'sqlite' else 'packed'
    pending = data['base'] + data['left'] + data['right']
    clients = {}
    with closing(open_store(engine, kit, root / f'0-{mode}')) as db:
        for space, name in enumerate(NAMES):
            try:
                select([item for item in pending if item[1] == space], space)
            except Rejected as exc:
                assert str(exc) == 'unresolved width'
            else:
                raise AssertionError('chose an unresolved branch')
            clients[name] = present(db, keeper, root / name, space, data['decision'][space][6])
    return {'mode': mode, 'clients': clients, 'refused_pending': len(clients)}
