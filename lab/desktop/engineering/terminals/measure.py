"""Collect counts, explicit fixture outcomes and elapsed samples, never PTY contents."""
import hashlib
import json
import os
import subprocess as sp
from pathlib import Path
from statistics import median

import live
from cut import workload

ENGINES = ['Ghostty', 'Alacritty', 'WezTerm']
CLUSTERS = {'accent': 'e\u0301', 'CJK': '界', 'VS16': '\u2764\ufe0f',
            'ZWJ': '\U0001f469\u200d\U0001f4bb', 'flag': '\U0001f1ef\U0001f1f5',
            'keycap': '1\ufe0f\u20e3', 'Indic': '\u0915\u094d\u0937',
            'skin': '\U0001f44b\U0001f3fd'}


def replay(stages):
    replies = sp.check_output(['terminal-replay', 'replay'], input=json.dumps(stages), text=True, timeout=15)
    return [json.loads(line) for line in replies.splitlines()]


def text(frame):
    # Preserve coordinates for ASCII marker checks. Equality uses the full sparse view, below.
    lines = []
    for row in frame['view']:
        line, last = '', -1
        for x, cell in row:
            line += ' ' * (x - last - 1) + cell
            last = x
        lines.append(line)
    return '\n'.join(lines)


def trajectory(stages):
    whole, single = replay(stages)
    observed = {}
    labels = [s['label'] for s in stages]
    for name in ENGINES:
        frames = whole[name]
        observed[name] = {
            'fragmentDiff': [labels[i] for i, pair in enumerate(zip(frames, single[name])) if pair[0] != pair[1]],
            'gridDiff': [labels[i] for i, pair in enumerate(zip(frames, whole['Ghostty'])) if pair[0] != pair[1]],
            'history': [f['state'][3] for f in frames],
            'miss': [s['label'] for s, f in zip(stages, frames) if s['marker'] and s['marker'] not in text(f)],
            'alt': [labels[i] for i, frame in enumerate(frames) if frame['state'][2]],
            'ink': [sum(map(len, f['view'])) for f in frames],
        }
    return dict(labels=labels, bytes=[s['size'] for s in stages], engines=observed,
                checked=[s['label'] for s in stages if s['marker']])


def stage(name, data, cols=80, rows=24, marker=''):
    Path(name).write_bytes(data)
    return dict(label=name, path=name, cols=cols, rows=rows, marker=marker, size=len(data))


def applications():
    sessions = {'Neovim': trajectory(live.editor())}
    for name in live.APPS:
        views, stages, alive = live.app(name)
        witnesses = {'OMP': ['v19.8.14', 'to skip', 'Tip:'],
                     'Claude Code': ['Unable to connect to Anthropic services'],
                     'Codex': ['Sign in with ChatGPT', 'Welcome to Codex'],
                     'Gents': ['Gents home', 'Welcome to Gents']}[name]
        for s, view in zip(stages, views):
            if not s['marker']:
                s['marker'] = next((m for m in witnesses if m in view), '')
        assert stages[0]['marker'], f'unrecognized {name} startup'
        sessions[name] = dict(trajectory(stages), alive=alive, markers=[s['marker'] for s in stages])
    muxes = {}
    for name in ('tmux', 'zellij'):
        stages, fresh, muxes[name] = live.mux(name)
        sessions[name] = trajectory(stages)
        sessions[name + ' join'] = trajectory(fresh)
    return sessions, muxes


def grid_cases():
    # The first and last sentinel surround the full string, not just a shared prefix.
    token = ('A' + '0123456789' * 13 + 'Z').encode()
    stages = [stage('wide', token, 80, 12), stage('thin', b'', 23, 12),
              stage('back', b'', 80, 12), stage('append', b'!', 80, 12)]
    whole, _ = replay(stages)
    cases = {}
    for name, frames in whole.items():
        cases[name] = dict(
            history=[f['state'][3] for f in frames],
            retained=[text(f).replace('\n', '').encode() == token + (b'!' if i == 3 else b'')
                      for i, f in enumerate(frames)], cursors=[f['state'][:2] for f in frames])
    widths = {}
    for mode in ('default', '2027'):
        prefix = b'' if mode == 'default' else b'\x1b[?2027h'
        widths[mode] = {}
        for case, grapheme in CLUSTERS.items():
            whole, single = replay([stage('width', prefix + grapheme.encode() + b'!')])
            def col(frame):
                return next(x for x, t in frame['view'][0] if t == '!')
            widths[mode][case] = {k: [col(whole[k][0]), col(single[k][0]), whole[k] == single[k]] for k in ENGINES}
    return cases, widths


def streams():
    units = 16384
    with open('build.c', 'w') as f:
        for i in range(units):
            f.write(f'#warning "fixture unit {i:05} obsolete dispatch; use task_v2"\n')
        f.write('int main(void) {return 0;}\n')
    # This is compiler output from a real, generated build, not a production project.
    compiler = sp.run(['gcc', '-O1', '-fdiagnostics-color=always', 'build.c', '-o', 'built'],
                      capture_output=True, check=True)
    sp.run(['./built'], check=True)
    build = compiler.stderr.replace(b'\n', b'\r\n') + b'BUILD-DONE'
    assert build.count(b'warning:') == units
    log = b'\r\n'.join(f'LOG-{i:05}  incremental output  build/task-{i%67:02}'.encode() for i in range(65536))
    return [('diagnostics', build), ('scroll', log)]


def timed():
    jobs = []
    result = {}
    for name, payload in streams():
        Path(name).write_bytes(payload)
        jobs.append(dict(file=name, samples=5, ends=[*range(4096, len(payload), 4096), len(payload)]))
        result[name] = dict(bytes=len(payload), engines={})

    def run(name, items):
        args = dict(cols=80, rows=24, history=10000, jobs=items, engine=name)
        data = sp.check_output(['terminal-replay'], input=json.dumps(args), text=True, timeout=30)
        return [json.loads(line) for line in data.splitlines()]

    for engine in ENGINES:
        for spec, frame in zip(jobs, run(engine, jobs)):
            name = spec['file']
            item = result[name]
            assert ('LOG-65535' if name == 'scroll' else 'BUILD-DONE') in text(frame)
            stats = dict(ns=frame['ns'], mib=round(item['bytes'] * 1e9 / (2**20 * median(frame['ns'])), 2),
                         history=frame['history'])
            if name == 'scroll':
                stats['oldest'] = int(text({'view': [frame['oldest']]})[4:9])
            item['engines'][engine] = stats
    joins, = run('resume', [jobs[1]])
    assert all(sample['sameProjection'] for sample in joins)
    result['resume'] = {k: [s[k] for s in joins] for k in joins[0] if k != 'suffixCells'}
    return result


def main():
    assert os.listdir('/home/lab') == [] and Path('/proc/net/dev').read_text().count(':') == 1
    data = dict(features=json.loads(sp.check_output(['terminal-replay', 'features'])))
    data['sessions'], data['mux'] = applications()
    data['reflow'], data['width'] = grid_cases()
    cut = workload()
    check = trajectory([stage('desktop', cut, marker='GENTRIX CUT OK')])
    assert all(not e['miss'] and not e['alt'] for e in check['engines'].values())
    data['desktop'] = dict(check, sha256=hashlib.sha256(cut).hexdigest())
    data['bench'] = timed()
    print(json.dumps(data))


if __name__ == '__main__':
    main()
