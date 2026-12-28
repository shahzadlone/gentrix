"""Replay independent keeper instances. Use binary comparisons, not screenshots, as oracles."""
from itertools import chain
import json
from pathlib import Path
import platform
import subprocess
import sys

from session import HERE, ENTER, LEAVE, digest, fragments, session, trial

sys.path.insert(0, str(HERE.parents[1] / 'frontier/terminal'))
from history import records

ARMS = ('published', 'cursor', 'candidate')
OFF, ON = b'\x1b[?7l', b'\x1b[?7h'
WIDE = (120, 40)
CUT = [(17, 18), WIDE]
EXTREME = [(10, 2), (240, 80), (10, 2), WIDE]
VIM = [(37, 19), (80, 24), (23, 17)]
NATIVE = []


def show(name, label, warnings, text, selected):
    assert text.startswith(selected) or text.count(selected) == 1
    NATIVE.append(dict(name=name, label=label, warnings=warnings, text=text.decode(),
                       selected=selected.decode()))


def matrix(arm, name, w, line, before, expected, marker, x, y, start=0):
    data = fragments(line.replace('\n', '\r\n').encode())
    enter, leave, edit = map(fragments, [ENTER, LEAVE, marker.encode()])
    with session(arm, chain(data, enter, leave, edit)) as p:
        p.emit(data)
        saved = p.capture()
        assert p.fetch(saved) == before.encode()
        assert p.emit(enter).alt
        p.resize(w, 18)
        assert not p.emit(leave).alt
        restored = p.inspect()
        p.emit(edit)
        after = p.inspect()
        rows, grid = p.grid()
        target = rows[y].endswith(marker)
        pos = y*w+x
        if len(marker.encode('utf-16-le')) > 2:
            target &= [pos, 2 if marker.startswith(('葛', '文')) else 1,
                       len(marker.encode('utf-16-le'))//2] in grid['clusters']
        else:
            target &= len(rows[y]) == x+1
        selection = p.inspect(f'range {start} 0 {x} {y}')
        p.resize(*WIDE)
        wide = p.inspect()
        assert p.fetch(saved) == before.encode()
        r = dict(width=w, separate_writes=len(data+enter+leave+edit), restored=restored == before.encode(),
                 cell=target, copied=after == expected.encode(), selection=selection == expected[start:].encode(),
                 wide=wide == expected.encode(), warnings=p.warnings())
        if w == 23:
            r.update(expected=expected, output=after.decode(), selected=selection.decode(),
                     written_row=rows[y], target=[x, y])
            if arm == 'candidate' and name in ('gap', 'split', 'marks'):
                show(name, f'Live primary  /  {w} columns', r['warnings'], after, selection)
        return r


def cases(arm):
    groups = {}
    for w in (17, 23, 43):
        def run(key, *args):
            groups.setdefault(key, []).append(matrix(arm, key, w, *args))
        top = 'top é\n\ngap'
        run('gap', top+'\x1b[85G', top, top+' '*81+'!', '!', 84 % w, 2 + 84//w)
        hard = 'first\n\n\nlast'
        run('hard', hard, hard, hard+'!', '!', 4, 3)
        text = 'P𠀀' + 'a'*(w-4) + '界é𝕏'
        run('split', text, text, text+'葛\U000e0100', '葛\U000e0100', 4, 1, 1)
        text = '𝕏' + 'x'*(w-2) + 'ẹ́'
        run('marks', text, text, text+'ö́', 'ö́', 0, 1, 2)
        text = 'c' * (w-1)
        run('wide', text, text, text+'文', '文', 0, 1)
    return groups


def history(arm, policy, sizes, *, pressure=False, editor=False):
    original = b'\n'.join(records(pressure))
    data = original.replace(b'\n', b'\r\n')
    chunks = [data, b'!'] if editor else [data, ENTER, LEAVE, b'!']
    with session(arm, chunks, policy) as p:
        memory = [p.pss()]
        initial = p.emit([data])
        memory.append(p.pss())
        warnings_before = p.warnings()
        saved = p.capture()
        memory.append(p.pss())
        before = p.inspect()
        assert before and original.endswith(before)
        assert bool(saved['ticket']) == (len(before) <= 524288) and saved['bytes'] == len(before)
        # Only in the cut case, also kill and replace the admission node.
        replaced = not pressure and arm == 'candidate' and policy == 'original' and sizes == CUT
        if replaced:
            p.replace_node()
        p.client.close()
        observer = trial.Stream(p.rig, observer=True)
        assert observer.ask(f"study read {saved['ticket'] or 1} 0") == 'observer'
        observer.close()
        p.attach()
        tag, floor, *_ = p.client.ask('tail 0').split()
        assert tag == 'gap' and int(floor) == initial.offset-65536
        if editor:
            app = p.vim(sizes)
            path = []
        else:
            assert p.emit([ENTER]).alt
            assert p.study('freeze') == 'alternate'
            path = [p.resize(*size) for size in sizes]
            assert not p.emit([LEAVE]).alt
            app = None
        f = p.client.get()
        back = p.inspect()
        if replaced:
            fragment = p.inspect('range 0 0 8 0')
            assert fragment == 'fé界𝕏·012'.encode()
            show('fragment', 'Live primary  /  partial first record', p.warnings(), back, fragment)
        p.emit([b'!'])
        marked = p.inspect()
        p.resize(*WIDE)
        wide = p.inspect()
        after = p.warnings()
        start = trial.NOW()
        protected = p.fetch(saved) if saved['ticket'] else None
        read_ms = trial.elapsed(start)
        assert protected is None or protected == before
        assert back and original.endswith(back)
        whole = original == back or original.endswith(b'\n'+back)
        if replaced:
            assert protected == original and not whole
            selected = protected.split(b'\n', 1)[0]
            assert selected not in wide
            show('archive', 'Before resize  /  read-only copy', after, protected, selected)
        # A second explicit save supersedes, not merges with, this generation.
        if saved['ticket']:
            p.capture()
            assert p.study(f"read {saved['ticket']} 0") == 'expired'
        return dict(arm=arm, policy=policy, pressure=pressure, app=app, path=path,
                    node_replaced=replaced, first_selection=fragment.decode() if replaced else None,
                    pss_kib=memory, initial_rows=initial.history, back_rows=f.history,
                    warnings_before=warnings_before, warnings=after, journal_gap=int(floor),
                    freeze=saved, read_ms=read_ms if protected else None,
                    source_bytes=len(original), before_bytes=len(before), back_bytes=len(back),
                    head=back.split(b'\n', 1)[0].decode()[:36], whole=whole,
                    complete_records=back.count(b'\n')+int(whole), cursor=[f.x, f.y],
                    saved_input=protected == original, saved_before=protected == before,
                    live_input=back == original, appended=marked == back+b'!',
                    wide_appended=wide == back+b'!', wide_input=wide == original+b'!',
                    hashes={k:digest(v) for k,v in [('input',original),('before',before),('back',back),
                            ('marked',marked),('wide',wide),('protected',protected)] if v is not None})


def boundary(name, count=None, row=None, grow=False, mode=OFF):
    if row is None:
        logical = data = b'X'*count
        expected = logical + b'!'
    else:
        lines = [f'row-{i:04}'.encode() for i in range(40)]
        logical = b'\n'.join(lines)
        data = b'\r\n'.join(lines) + f'\x1b[{row+1};5H'.encode()
        lines[row] = lines[row][:4] + b'!' + lines[row][5:]
        expected = b'\n'.join(lines)
        mode = b''
    switch, leave = ENTER + mode, (ON if mode else b'') + LEAVE
    with session('candidate', [data, switch, leave, b'!']) as p:
        p.emit([data])
        saved = p.capture()
        assert p.emit([switch]).alt
        path = [p.resize(23, 18)]
        if grow:
            path.append(p.resize(*WIDE))
        f = p.emit([leave])
        restored = p.inspect()
        p.emit([b'!'])
        marked = p.inspect()
        p.resize(*WIDE)
        wide = p.inspect()
        copy = p.fetch(saved)
        warnings = p.warnings()
        assert copy == logical
        if name == 'clip':
            show('clip', 'Before resize  /  read-only copy', warnings, copy, copy)
        if name == 'grow':
            show('displaced', 'Before resize  /  original target', warnings, copy, b'row-0000')
        return dict(warnings=warnings, path=path, before=len(logical), back=len(restored),
                    cursor=[f.x, f.y], restored=restored == logical, protected=copy == logical,
                    edit=marked == expected, wide=wide == expected,
                    changed=next(r for r in marked.decode().split('\n') if '!' in r))


def quota():
    # Exactly one byte over the limit must not silently expose the old slot.
    data = (b'0123456789'*52429)[:524288]
    with session('candidate', [data, b'!'], 'reserve') as p:
        p.emit([data])
        ok = p.capture()
        assert p.fetch(ok) == data
        p.emit([b'!'])
        failed = p.capture()
        assert not failed['ticket'] and failed['bytes'] == len(data)+1
        expired = p.study(f"read {ok['ticket']} 0")
        assert expired == 'expired' and p.inspect() == data+b'!'
        assert p.warnings() == ['copy_too_large']
        return dict(fit=ok, overflow=failed, old_ticket=expired, warnings=p.warnings())


def main():
    matrix = {arm: cases(arm) for arm in ARMS}
    outcomes = {
        'published': history('published', 'original', CUT),
        'cut': history('candidate', 'original', CUT),
        'reserve': history('candidate', 'reserve', CUT),
        'extreme': history('candidate', 'original', EXTREME),
        'room': history('candidate', 'reserve', EXTREME),
        'tight': history('candidate', 'tight', EXTREME),
        'pressure': history('candidate', 'original', CUT, pressure=True),
        'full': history('candidate', 'reserve', CUT, pressure=True),
        'vim_stock': history('published', 'original', VIM, editor=True),
        'vim': history('candidate', 'original', VIM, editor=True),
        'vim_room': history('candidate', 'reserve', VIM, editor=True),
    }
    edges = dict(clip=boundary('clip', 49), clip_grow=boundary('clip-grow', 49, grow=True),
                 short=boundary('short', 12), early=boundary('early', 49, mode=OFF+ON),
                 **{f'row{row}': boundary('outside', row=row) for row in (0, 21, 22, 39)},
                 grow=boundary('grow', row=0, grow=True))
    limits = quota()
    result = dict(version=dict(vt='1.1.0', python=platform.python_version(),
        vim=subprocess.check_output(['vim', '--version'], text=True).splitlines()[0]),
        matrix=matrix, history=outcomes, edges=edges, quota=limits)
    Path('measured.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    Path('native.json').write_text(json.dumps(NATIVE, ensure_ascii=False))
    for group in matrix['candidate'].values():
        for item in group:
            assert all(item[k] for k in ('restored','cell','copied','selection','wide')), item
    assert outcomes['cut']['warnings'] == ['truncated'] and not outcomes['cut']['whole']
    assert outcomes['reserve']['wide_input'] and outcomes['room']['wide_input']
    for key in ('cut', 'extreme', 'tight'):
        assert outcomes[key]['saved_before'] and not outcomes[key]['wide_input']
    assert outcomes['extreme']['saved_input'] and not outcomes['tight']['saved_input']
    for key in ('pressure', 'full'):
        assert 'copy_too_large' in outcomes[key]['warnings'] and not outcomes[key]['saved_before']
    assert outcomes['pressure']['warnings_before'] == ['truncated']
    assert outcomes['vim']['app']['file_sha256'] == outcomes['vim_stock']['app']['file_sha256']
    assert outcomes['vim_room']['wide_input'] and outcomes['vim']['wide_input']
    assert not outcomes['vim_stock']['appended'] and outcomes['vim_stock']['live_input']
    for key in ('clip', 'clip_grow', 'short'):
        assert 'clipping' in edges[key]['warnings']
    for key in ('row0','row21','grow'):
        assert 'displaced' in edges[key]['warnings'] and not edges[key]['edit']
    for key in ('early','row22','row39'):
        assert edges[key]['edit'] and not edges[key]['warnings']


if __name__ == '__main__':
    main()
