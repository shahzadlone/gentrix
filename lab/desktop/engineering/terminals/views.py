"""Private desktop input: no raw escape streams, profiles, styles or host paths."""
import json
import subprocess as sp
import sys
import unicodedata
from pathlib import Path

import live
from measure import ENGINES, replay, streams


def plain(row):
    # Suppress the empty continuation slot following a full-width base character.
    # Preserve other gaps as spaces; the originating cell positions are not a text API.
    pieces = []
    end = 0
    for x, cell in row:
        if any(unicodedata.category(ch) == 'Cc' for ch in cell):
            raise ValueError('control code in grid text')
        if end < x:
            pieces.append(' ' * (x - end))
        pieces.append(cell)
        end = x + (2 if unicodedata.east_asian_width(cell[0]) in ('W', 'F') else 1)
    return ''.join(pieces).rstrip()


def frame(spec, projection):
    lines = [plain(row) for row in projection['view']]
    assert len(lines) == spec['rows'] and any(lines)
    marker = spec['marker'] or None
    if marker:
        assert any(marker in line for line in lines), spec['label']
    return dict(label=spec['label'], cols=spec['cols'], rows=spec['rows'], marker=marker, lines=lines)


def projected(stages):
    whole, _ = replay(stages)
    return {e: [frame(spec, f) for spec, f in zip(stages, whole[e])
                if spec['label'] not in ('shell', 'detach', 'exit') and spec['size']]
            for e in ENGINES}


def output(name, payload):
    Path(name).write_bytes(payload)
    terminal = 'BUILD-DONE' if name == 'diagnostics' else 'LOG-65535'
    cuts = [(4096, 'burst', None), (len(payload), 'complete', terminal)]
    jobs = [dict(file=name, samples=0, ends=[*range(4096, end, 4096), end]) for end, _, _ in cuts]
    result = {}
    for e in ENGINES:
        job = dict(engine=e, cols=80, rows=24, history=10000, jobs=jobs)
        lines = sp.check_output(['terminal-replay'], input=json.dumps(job), text=True, timeout=20)
        result[e] = [frame(dict(label=label, cols=80, rows=24, marker=marker), json.loads(line))
                     for (_, label, marker), line in zip(cuts, lines.splitlines(), strict=True)]
    return result


def main():
    if sys.stdout.isatty():
        raise SystemExit('Redirect to a private file (umask 077).')
    data = {editor: projected(live.editor(editor)) for editor in ('Neovim', 'Vim')}
    for name in live.APPS:
        _, stages, _ = live.app(name)
        data[name] = projected(stages)
    for name in ('tmux', 'Zellij'):
        stages, fresh, _ = live.mux(name.lower())
        initial, joined = projected(stages), projected(fresh)
        data[name] = {e: initial[e] + joined[e] for e in ENGINES}
    for name, payload in streams():
        data['GCC diagnostics' if name == 'diagnostics' else 'Scrollback'] = output(name, payload)
    json.dump(data, sys.stdout, ensure_ascii=False)


if __name__ == '__main__':
    main()
