"""Lifecycle of the single DefraDB.rs workspace head."""

from html import escape as h
import json
from math import ceil
from pathlib import Path
from statistics import median

from ...report import cards, panels


REPLAY = r'''# Bash, from the repository root. Use a disposable account and local disk.
set -euo pipefail
umask 077
T=$(mktemp -d "$HOME/k08.XXXXXXXX")
trap 'rm -rf -- "$T"' EXIT
export DEFRA_KIT="$T/kit" GHOSTTY_PREFIX="$T/usr" CARGO_TARGET_DIR="$T/target"
bash lab/storage/fetch.sh "$DEFRA_KIT"
curl -fsSL https://archive.archlinux.org/packages/l/libghostty-vt/libghostty-vt-1.0.2-1-x86_64.pkg.tar.zst -o "$T/vt"
(cd "$T" && echo '01e22903cee27febfae677e427625e6d7f78116c1fa4e0d54750a3bd56118b62  vt' | sha256sum -c - && bsdtar -xf vt usr)
for unit in keeper workbench; do
    cargo +1.100.0 build --locked --release --manifest-path "lab/$unit/Cargo.toml"
done
A=lab/desktop/engineering/advance/catalog
mkdir "$T/home"
env -i PATH=/usr/bin HOME="$T/home" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    DEFRA_KIT="$DEFRA_KIT" GHOSTTY_PREFIX="$GHOSTTY_PREFIX" PYTHONPATH="$DEFRA_KIT/wheels" \
    LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib" \
    python3.14 "$A/measure.py" "$CARGO_TARGET_DIR/release" "$T"'''


def latency(values):
    if not values:
        return '—'
    return f'{median(values):.2f} / {sorted(values)[ceil(.95 * len(values)) - 1]:.2f}'


def chapter(table, figure, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    points = data['growth']
    first, last = points[0], points[-1]
    edits = [ms for point in points for ms in point['edit_ms']]
    growth = (last['closed']['bytes'] - first['closed']['bytes']) / len(edits)
    backup, maintenance = data['backup'], data['maintenance']
    summary = cards([
        ('Split edit · ms', latency(edits), f'Median / p95 over {len(edits)} acknowledged edits through the Rust socket.', False),
        ('Closed store', f'+{growth:,.0f} B/edit', f'Average growth with a {last["payload_bytes"]} B layout. One document, three commit records per edit.', True),
        ('Last cold reopen', f'{last["reopen_ms"]:.1f} ms', 'New coordinator through first state, including provider startup. The keeper stayed alive.', False),
    ])
    history = (
        '<p>The same terminal, file browser and selected CSV row stayed open. Only the split moved. '
        'The document ID stayed fixed and every earlier commit ID remained queryable.</p>'
        + table(['Split edits', 'Revision', 'Payload B', 'Commit records', 'Closed B', 'Allocated B',
                 'Edit ms · p50 / p95', 'Resident pages', 'Reopen ms'], [
            [p['edits'], p['revision'], p['payload_bytes'], sum(p['counts'].values()),
             f'{p["closed"]["bytes"]:,}', f'{p["closed"]["allocated"]:,}', latency(p['edit_ms']),
             f'{p["cache"]["resident"]} / {p["cache"]["pages"]}', f'{p["reopen_ms"]:.2f}']
            for p in points
        ])
        + '<p>Commit on release, not every pointer move. History grows even if the live layout stays tiny. '
        'The observed slope is for this payload and close cadence, not a long-run bound.</p>'
    )
    interruptions = (
        '<p>One outstanding split change, no reply in either run. A barrier stopped the coordinator at the real '
        'Defra transaction boundary, then the harness sent SIGKILL. The keeper and OS stayed up.</p>'
        + table(['Kill point', 'Recovered revision', 'Split', 'Commit records', 'Reopen ms'], [
            [label, cut['revision'], f'{cut["ratio"]}%', cut['commits'], f'{cut["reopen_ms"]:.2f}']
            for label, cut in zip(('Mutation staged, before commit', 'Commit succeeded, before reply'),
                                  (data['cuts']['before'], data['cuts']['after']), strict=True)
        ])
        + '<p>The first cut kept the old layout; the second recovered the new one and rejected a retry at the old revision. '
        'Reconnect and read before deciding whether to retry. This tests process death, not a torn write, machine reset or power loss.</p>'
    )
    restore = (
        f'<p>After clean exit, copying all {len(backup["manifest"])} native catalog files took {backup["copy_ms"]:.2f} ms. '
        f'The live copy advanced to revision {backup["advanced"]}. With the owner stopped again, restoring into an absent '
        f'directory took {backup["restore_ms"]:.2f} ms. The same keeper reopened revision {backup["restored"]} in '
        f'{backup["reopen_ms"]:.2f} ms, with both data panes, the same selection and no writer grant.</p>'
        + table(['Recovery path', 'Closed B', 'Commit records', 'Document identity'], [
            ['Native backup', f'{backup["closed"]["bytes"]:,}', sum(last['counts'].values()), 'Preserved'],
            ['Downsample GC on clone', f'{maintenance["after_gc"]["bytes"]:,}', maintenance['gc_commits'], 'Preserved'],
            ['Export → fresh schema → import', f'{maintenance["rebuilt"]["bytes"]:,}', maintenance['rebuilt_commits'], 'Replaced'],
        ])
        + f'<p>The {maintenance["export_bytes"]} B JSON export recovered the exact payload and revision. A new edit reached '
        f'{maintenance["next_revision"]} and survived reopen. But import replaced the document ID and reset its history. '
        'Treat this as a deliberate new lineage, not routine compaction. Use a closed copy for same-epoch rollback; '
        'it is neither replication nor a backup of the shell, files or permissions.</p>'
        + table(['Rejected startup', 'Diagnostic'], [
            [label, data['refusals'][key]] for label, key in (
                ('Malformed epoch', 'malformed_epoch'), ('Valid second keeper with copied store', 'foreign_keeper'),
                ('Layout schema 2, original keeper', 'layout_schema_2'))
        ])
        + '<p>The malformed epoch created no catalog. The other two attempts left their logical heads and histories unchanged. '
        'Those two causes share one diagnostic; neither permits silently adopting a backup on a new keeper.</p>'
    )
    method = (
        '<details><summary>Reproduce · design, checks and limits</summary>'
        f'<p>Linux x86-64 · {h(data["kernel"])} · {h(data["fs"])} · CPython {h(data["python"])} · GCC 16.2.1. '
        'Use Rust 1.100.0 via rustup, locked manifests, Arch libghostty-vt 1.0.2-1, Bash, coreutils, bsdtar, tar, curl, '
        'unzip and uv. The kit script pins DefraDB.rs 0.20.0 lean, cffi 2.0.0 and pycparser 2.23 by SHA-256. '
        'Use a short, disk-backed home path for Unix sockets. No display or real workspace required.</p>'
        + bullets([
            'The journey fixture seeds 24 synthetic rows. Baseline includes creation, file pane, table, grid and selection. Three batches of 64 synchronous ratio calls each include JSON, socket and full reply; p95 is nearest rank. Reopen is one observation per checkpoint, not a distribution.',
            'Closed bytes sum regular file lengths; allocated uses 512 × st_blocks, not unique physical storage. At each checkpoint a separate copy supplies _commits(docID) with contiguous heights for revision, payload and _C. These are field and composite records, not three independent user actions.',
            'Only the closed catalog files were synced and advised DONTNEED. mincore measured page residency immediately before startup. Executables, provider inputs, filesystem metadata and device caches were not flushed. No global cache drop.',
            'Local directory-copy times exclude SHA-256 comparison, logical checks and any durability barrier. The archive was never opened as a database. The source had one additional reopen and close since the last size sample. Neither live backup nor cross-machine portability was tested.',
            'The pinned header exposes no general document-history prune or manual compaction request identified here. Matching API names: ' + ', '.join(data['abi_matches']) + '. gc_downsample_histories applies to downsample views, not Workspace. No claim about internal automatic compaction.',
            'Only the two bare test coordinators load cut.c. It blocks immediately before forwarding commit_txn or after real success. There is no forced file sync between kill and recovery. Each restart checks full data panes and absent input authority. The schema refusal changes only the payload version on a clone, not the database schema.',
        ])
        + f'<pre>{h(REPLAY)}</pre></details>'
    )
    return summary + panels('advance-catalog', [('One head', history), ('Interrupted writes', interruptions),
                                                 ('Restore & retention', restore)]) + method
