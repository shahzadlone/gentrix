"""Balance every host × dispatch slot × focus policy on one software display."""

from contextlib import ExitStack
from time import monotonic, sleep

from fixture import (ERRORS, HOSTS, Pair, Surface, X, arguments, command, failure,
                     hidden, ms, paint, process, receipt, record, view, wait_for)

# Williams order: no repeated predecessor across the 16 rows. The second
# block reverses policy for each matched cell, *not* the dispatch order.
ORDER = (0, 1, 15, 2, 14, 3, 13, 4, 12, 5, 11, 6, 10, 7, 9, 8)


def plan(epoch, position):
    block, shift = divmod(epoch, 16)
    offset = ORDER[position]
    host = HOSTS[(shift + offset) % 16]
    # Per host and per position, all sixteen combinations once per block.
    mask = (shift + 2 * offset) % 16
    return dict(host=host, block=block, epoch=epoch, slot=position + 1,
                fenced=bool(mask & 8) != bool(block), hold_ms=20 if mask & 4 else 0,
                first='F9' if mask & 2 else 'F8', late=bool(mask & 1))


def remap(stage, row):
    d = stage.host
    row['step'] = 'map'
    start = monotonic()
    d.window.map()
    wait_for(lambda: d.window.get_attributes().map_state == X.IsViewable, 'map', 5)
    paint(stage, row)
    row['auto_focus'] = d.owns_focus()
    row['step'] = 'focus'
    d.focus()
    row['map_ms'] = ms(start)
    if row['fenced']:
        t = monotonic()
        paint(stage, row)
        row['fence_ms'] = ms(t)


def visit(pair, stage, row):
    m = pair.model
    # The active scene is prepared with one new job record. The second
    # appears either just before park or deliberately during the park.
    row['step'] = 'job'
    before = pair.advance()
    if not row['late']:
        before = pair.advance()
    m.refresh()
    assert m.lines == [pair.draft, before]
    if row['first'] == 'F8':
        remap(stage, row)
        assert receipt(stage, row, 'F8', 'f8', row['hold_ms']) == 'park'
        paint(stage, row)
    else:
        # Set up a pre-parked visit without injecting a key into an unmapped window.
        assert m.park(True) == 'park'
    pair.state(True)
    ready = pair.advance() if row['late'] else before
    row['at_park'] = pair.n
    if row['first'] == 'F9':
        remap(stage, row)
    else:
        receipt(stage, row, 'x', 'text x')
        pair.check_draft()
        row['blocked'] = True
    assert receipt(stage, row, 'F9', 'f9', row['hold_ms']) == 'recover'
    pair.state(False)
    row['step'] = 'return'
    row['changed'] = m.lines[1] != before
    assert row['changed'] == row['late'] and m.lines[1] == ready
    paint(stage, row)
    pair.exercise(stage, row)
    row['step'] = 'finished'


def main(root, release, keeper):
    assert len(HOSTS) == len(ORDER)
    screen = Surface()
    with ExitStack() as scope:
        scope.callback(screen.conn.close)
        log = scope.enter_context((root / 'private.log').open('w'))
        out = scope.enter_context((root / 'samples.jsonl').open('x'))
        live = {}
        for name in HOSTS:
            pair = Pair(scope, root / name, keeper)
            proc = scope.enter_context(process(command(name, release), log))
            stage = view(screen, pair.model, proc)
            stage.render(check=True)
            hidden(stage.host)
            live[name] = pair, stage, monotonic()
        prior = monotonic()
        for epoch in range(32):
            sleep(1)
            for slot in range(16):
                row = plan(epoch, slot)
                name = row['host']
                pair, stage, unmapped = live[name]
                row['quiet_ms'] = ms(prior)
                row['hidden_ms'] = ms(unmapped)
                try:
                    visit(pair, stage, row)
                except ERRORS as exc:
                    failure(row, exc, log)
                    # A suspect reply never reaches the keeper. Do not retry
                    # it or retire that slot: verify the next independent visit
                    # starts with the original draft and a clean event boundary.
                    if pair.model.parked:
                        pair.model.park(False)
                    pair.check_draft()
                record(out, row)
                hidden(stage.host)
                prior = monotonic()
                live[name] = pair, stage, prior
            print('completed rotation', epoch + 1, flush=True)


if __name__ == '__main__':
    main(*arguments())
