"""Offline chapter: interleave real shell input and a live right-hand PTY."""

import json
from html import escape
from pathlib import Path
from statistics import median

from ...report import ARMS, cards, panels, p95

REPLAY = '''# From the repository root with the workspace lab environment loaded.
# T/b: full staged build with release/; K: absolute Rust keeper executable.
# Same software Vulkan ICD (HISTORY_LAVAPIPE), workspace fonts and adapters,
# Xvfb, XTest, Xauth, Python Xlib/Pillow, D-Bus, glxinfo and libghostty-vt.
# Use a short private parent R outside the checkout; leave :842 unused.
out=$(mktemp -d "$R/load.XXXXXX")
LIVE_PATH=xvfb GENTRIX_LIVE_DISPLAY=842 bash lab/desktop/composition/live/run.sh \\
    "$T/b" "$out/run" --pressure "$K"
# Only $out/run/results.json is published. Keep logs and PTYs private.
# Append e.g. qt for one presenter (phase order depends on run position).'''


def times(sample, index=3):
    return [r[index] for r in sample['key_ms']]


def rate(sample):
    return sum(sample['hidden_bytes']) * 1000 / (1048576 * sample['elapsed_ms'])


def chapter(table, figure, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    runs = data['runs']
    complete = [r['samples'] for r in runs.values() if r['phase'] == 'complete']
    samples = [s for row in complete for s in row.values()]
    hot = [r['scoped'] for r in complete]
    sweep = [r['sweep'] for r in complete]
    count = len(complete)
    delays, costs = [], []
    for name, run in runs.items():
        label = ARMS[name]
        if run['phase'] != 'complete':
            failure = f"{run['phase']} · {run['error']}"
            delays.append([label, failure, *['—'] * 6])
            costs.append([label, failure, *['—'] * 6])
            continue
        quiet, local, all_grids = [run['samples'][k] for k in ('quiet', 'scoped', 'sweep')]
        a, b, c = [median(times(s)) for s in (quiet, local, all_grids)]
        delays.append([label, f'{a:.1f}', f'{b:.1f}', f'{b-a:+.1f}', f'{c:.1f}',
                       f'{median(times(all_grids, 2)):.1f}', f'{median(times(local, 1)):.1f}',
                       f'{max(times(local)):.1f}'])
        pss = local['client']['pss_mib']
        costs.append([label, f'{rate(local):.1f}', f'{rate(all_grids):.1f}',
                      f"{median(local['job_ms']):.1f}", f"{100 * local['client_cpu_ms']/local['elapsed_ms']:.0f}%",
                      f"{100 * local['owner_cpu_ms']/local['elapsed_ms']:.0f}%",
                      f'{pss:.1f}' if pss is not None else '—', f"{local['owner_kib']/1024:.0f}"])

    keys = data['keys'] * len(samples)
    load_delta = median(median(times(r['scoped'])) - median(times(r['quiet'])) for r in complete)
    sweep_delta = median(median(times(r['sweep'])) - median(times(r['scoped'])) for r in complete)
    reads = [t for s in sweep for t in times(s, 2)]
    slower = sum(median(times(r['sweep'])) > median(times(r['scoped'])) for r in complete)
    owner_pss = median(s['owner_kib'] for s in hot) / 1024
    peak = max(s['peak_error'] for s in samples)
    gaps = [n for s in hot for n in s['advanced_rows']]
    phases = []
    for policy, label in (('quiet', 'Quiet'), ('scoped', 'Scoped'), ('sweep', 'Sweep')):
        group = [r[policy] for r in complete]
        ready = [t for s in group for t in times(s, 1)]
        display = [t for s in group for t in times(s)]
        phases.append([label, f'{median(ready):.1f}', f'{p95(ready):.1f}', f'{median(display):.1f}',
                       f'{p95(display):.1f}', f'{max(display):.1f}',
                       f"{median(100 * s['owner_cpu_ms']/s['elapsed_ms'] for s in group):.0f}%"])
    return ''.join([
        '<h3>What happens to a keystroke while 32 other jobs print?</h3>',
        cards([
            ('One keeper · 34 PTYs', f'{count}/{len(runs)} stages',
             f'{keys:,} echoed characters and {keys:,} separate job updates in completed runs.', count != len(runs)),
            ('Hidden traffic', f'{median(map(rate, hot)):.1f} MiB/s',
             'Median aggregate rate across 32 jobs. Neither displayed pane is in this count.', False),
            ('Enable background jobs', f'{load_delta:+.1f} ms',
             'Median paired change to key → displayed draft with reads scoped to the changing pane.', False),
            ('Also read all hidden grids', f'{sweep_delta:+.1f} ms',
             'Median paired change from scoped delivery. Same jobs and same visible workload.', True),
        ]),
        '<p>Each stage starts a fresh Rust keeper and admission node. Bash owns the left prompt. A second PTY prints numbered build rows on the right. '
        'Another 32 session leaders wait or print in the background. All 34 share one owner loop and separate terminal grids. '
        'The trial adapts the workspace’s two-slot view to a larger fresh inventory; it does not add 34 tabs to the shipping UI.</p>',
        panels('pressure', [
            ('Key delivery', table(['Stage · ms', 'Quiet', 'Scoped', 'Δ busy', 'Sweep', '32 reads', 'Echo', 'Worst'], delays)
             + '<p>Medians per stage, except Worst. Quiet: only the visible job runs. Scoped: all jobs run, but the draft does not wait for another pane. '
               'Δ busy is Scoped minus Quiet. Sweep: after every echo, synchronously request and decode every hidden grid once, over persistent sockets. '
               '32 reads isolates that extra interval. Echo and Worst are scoped key → matching shell grid and slowest key → display. A dash marks an incomplete run.</p>'),
            ('Output and cost', table(['Stage', 'Scoped MiB/s', 'Sweep MiB/s', 'Job ms', 'UI CPU', 'Rust CPU', 'UI MiB', 'Rust MiB'], costs)
             + '<p>Rates use keeper output offsets bracketing the measured loop; sequential boundary reads add a small timing skew. Remaining columns use Scoped. '
               'Job: median right-hand request → displayed update. CPU: process ticks during the loop divided by wall time; 100% is one core. '
               'MiB: proportional memory after pausing the jobs, not peak. UI includes presenter descendants (dash if inaccessible); Rust is just the owner. '
               'Neither includes the controller, Xvfb, admission node or PTY programs. History can survive between phases.</p>'),
            ('Tail latency', table(['Pooled · ms', 'Echo p50', 'Echo p95', 'Display p50', 'Display p95', 'Display max', 'Rust CPU'], phases)
             + f'<p>{len(hot)*data["keys"]} keys per policy across completed stages. P95 uses nearest rank. CPU is a median of stage percentages. '
               'Pooling describes this run, not the latency of an individual toolkit. Per-stage deltas are differences of medians, not differences between pooled percentiles.</p>'),
        ]),
        '<h4>Separate the work, not the order of input</h4>',
        f'<p>The 32 reads alone took a median {median(reads):.1f} ms (p95 {p95(reads):.1f}). '
        f'Sweeping increased median display latency on {slower}/{count} stages; the total also depends on scheduling and paint timing. '
        f'With scoped reads, the visible job advanced a median {median(gaps):,.0f} rows between displayed snapshots. '
        'Keep the parser draining every PTY; publish cheap progress for hidden jobs instead of requiring full screen reads on the typing path. '
        'Replace stale visual snapshots, never input or the byte stream.</p>',
        f'<p><strong>Budget the owner separately.</strong> After Scoped, the Rust owner alone occupied a median {owner_pss:.0f} MiB of proportional memory. '
        'Choosing a lighter presenter cannot remove that cost. Set an aggregate history budget before scaling the session count; this run does not separate scrollback, parser grids and allocator retention.</p>',
        bullets([
            f'Each policy alternated {data["keys"]} real XTest keys with {data["keys"]} job-only updates. The native presenter reported each key to the workspace, which sent it through the keeper CLI. Read back every Bash draft and cursor before painting. Submit once after all policies and require the exact appended file, absent before submission. The policy order rotates and reverses across stages.',
            f'After each measured 1344 × 900 frame witness, compare both terminal panels against the controller scene. Worst channel error {peak}/255. Each changed pane had at least {min(min(a) for s in samples for a in s["changed_px"])} pixels meeting the 32-level difference threshold, the other pane zero. This tests independent state updates over a full-frame transport, not partial GPU damage or independent render threads.',
            f'Raw PTYs write {data["batch"]} × {data["width"]} bytes per burst, then wait 3 ms hidden or 1/60 second visible. Each busy hidden PTY advanced at least {min(min(s["hidden_bytes"]) for s in hot+sweep)/1024:.0f} KiB during its loop; quiet ones advanced zero. At pause, check every producer’s exact byte delta against its reported row count, the final 128 rows byte-for-byte in the journal and the screen suffix. Also verify every displayed job row. This is not a byte-for-byte audit of discarded history.',
            'Display timing ends at X11 readback of a frame marker, before panel comparison. It includes the focus check, native input, CLI dispatch, echo, scene raster and full-image handoff. No next key is offered until both frames have been checked. One short run per presenter on a contended Linux software Xvfb seat, Floem on Tiny Skia. No physical scanout, sustained typing queue, hardware GPU, remote connection or interactive task mix.',
        ]),
        '<details><summary>Repeat the 34-PTY run</summary><pre><code>', escape(REPLAY), '</code></pre></details>',
    ])
