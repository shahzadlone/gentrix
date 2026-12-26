"""Offline report fragment; every measurement comes from the sibling results file."""

import json
from html import escape
from pathlib import Path
from statistics import median

ENGINES = {'sqlite': 'SQLite', 'defra': 'DefraDB.rs'}
RESTORE = {'native': 'Native', 'single': 'Commit each', 'serial': 'Group commits',
           'indexed': 'Bulk · early index', 'deferred': 'Bulk · late index',
           'packed': 'Per workspace', 'deflate': 'Per workspace + zlib'}
SYNC = {'full': 'TCP · all', 'delta': 'TCP · changes', 'single': 'P2P · one per edit', 'bundle': 'P2P · bundle'}
REPLAY = r'''# From the checkout on Linux x86-64, CPython 3.14, iproute2, unprivileged
# user/network namespaces, a private executable disk, and libghostty-vt.
set -eu
umask 077
out=$(mktemp -d "${TSCRATCH:?local scratch parent}/save.XXXXXXXX")
# Reuse the pinned kit and keeper by setting KIT and K, or stage them privately:
if [ -z "${KIT:-}" ]; then KIT="$out/kit"; bash lab/storage/fetch.sh "$KIT"; fi
if [ -z "${K:-}" ]; then
    export CARGO_TARGET_DIR="$out/target"
    export PKG_CONFIG_PATH="${GHOSTTY_PREFIX:-/usr}/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
    cargo build --release --locked --manifest-path lab/keeper/Cargo.toml
    K="$CARGO_TARGET_DIR/release/gentrix-keeper-lab"
fi
bash lab/desktop/engineering/compaction/run.sh "$KIT" "$K" "$out" > "$out/results.json"
bash lab/desktop/engineering/compaction/run.sh "$KIT" "$K" "$out" scale > "$out/scale.json"
# Scale reads the two recorded native baselines in engineering/catalog/results.json.
# It does not rerun basic_import on the large catalog.
# Compare trace.sha256, trace.pending_sha256, failures, cuts, restore, sync and handoff.
# The runner removes the test databases. Only first-time dependency staging needs network access.'''


def ms(value):
    return f'{value:,.3f}' if value < 1 else f'{value:,.1f}'


def span(rows, field):
    values = [r[field] for r in rows]
    return f'{ms(median(values))} ({ms(min(values))}–{ms(max(values))})'


def _scale(table, bullets):
    data = json.loads(Path(__file__).with_name('scale.json').read_bytes())
    originals, costs, mixed, limits = [], [], [], []
    records = data['trials']
    for source, label in ENGINES.items():
        old = data['sources'][source]
        native = old['native']
        same = sorted((r for r in records if r['source'] == r['engine'] == source), key=lambda r: r['width'])
        originals.append([label, native['sha256'][:12], f"{native['bytes']:,}", ms(native['restore_ms']),
                          f"{old['portable_bytes']:,}", *(ms(r['restore_ms']) for r in same)])
        cut = data['cuts'][source]
        limits.append([label, str(cut['partial']['Space']), str(cut['partial']['Tab']), str(cut['partial']['Pane']),
                       str(cut['partial']['Change']), str(cut['still_selected']), str(cut['selected']),
                       cut['verified_sha256'][:12]])
        for width in (1, 20):
            samples = [r for r in records if r['engine'] == source and r['width'] == width]
            title = label + ' · ' + str(width)
            for r in samples:
                start = r['fresh']
                costs.append([title, ENGINES[r['source']], ms(r['restore_ms']), ms(r['cpu_ms']),
                              f"{r['retained']['allocated'] / 1024:,.0f}",
                              *(ms(start[key]) for key in ('launch_ms', 'open_ms', 'first_ms')),
                              ms(median(start['warm_ms'])), ms(r['proof']['full_ms'])])
            timings = [[t for r in samples for t in r[key][name]] for key, name in (
                ('lookup', 'indexed_ms'), ('lookup', 'scan_ms'), ('concurrent', 'titles_ms'),
                ('concurrent', 'writes_ms'), ('concurrent', 'body_bytes'))]
            writes = sorted(timings[3])
            mixed.append([title, *(ms(median(a)) for a in timings[:4]), ms(writes[(95 * len(writes) - 1) // 100]),
                          ms(max(writes)), f'{median(timings[4]):,.0f}',
                          f"{median((r['after']['allocated'] - r['retained']['allocated']) / 1024 for r in samples):,.0f}"])
    single, dense = (next(r for r in records if r['engine'] == 'defra' and r['width'] == width)
                     for width in (1, 20))
    proof = single['proof']
    pinned = sum(r['concurrent']['pinned_snapshots'] for r in records)
    return ''.join([
        '<h4>Does packing still help on the original 14,796 records?</h4>',
        '<p><strong>Yes for the DefraDB.rs rebuild. Keep the native SQLite backup for SQLite.</strong> '
        'These are the original 2,100 spaces, 4,200 tabs, 8,400 panes and 96 edit receipts, not a multiplication of the small trace. '
        'The two historical races picked different winners on a shared tab. Both winner lists were replayed against the original generator. Each canonical log had to match its own historical digest before use, then went through both engines.</p>',
        table(['Historical source', 'SHA-256 prefix', 'Native bytes', 'Old native ms', 'JSON bytes', '1 space ms', '20 spaces ms'], originals),
        '<p>Last two columns use the same engine as the source. The old native values are recorded single runs, not repeated here or paired in time. '
        'Both old and new timers cover target creation through close. The new run reads sorted application JSON, not a native file. '
        'It packs layouts, leaves every receipt addressable and replaces eight engine-native indexes with a different lookup design. Do not treat the contrast as a speedup to basic_import itself.</p>',
        f'<p>One or 20 complete spaces per data page ({single["pages"]:,} or {dense["pages"]:,} pages). '
        f'Another {single["buckets"]} on-disk directory pages map {proof["directory_keys"]:,} complete keys to page IDs. A checksum picks a bucket, never a winner; queries compare the full key and returned field. '
        'Space and tab links reuse the corresponding ID entry. Physical plans confirmed indexed page, receipt-ID and receipt-tab searches. No in-memory offset shortcut or assumption about numeric ID spacing. '
        'Restoration commits up to 64 pages at once, then all receipts on the private target.</p>',
        table(['Store · spaces/page', 'History', 'Restore', 'CPU', 'KiB', 'Launch', 'Open', 'First', 'Warm', 'Full'], costs),
        '<p>Milliseconds except allocated KiB. One closed target per engine × historical input × page width; the one-space target went first. '
        'Restore excludes initial binding setup. Launch starts before spawning a fresh Python interpreter and ends at its first active room. Open includes Defra library hashing, CFFI setup and node open; First reads the room via directory and data page. '
        'Warm is the median of nine more identical reads in that process. Full is a separate whole-catalog decode and sort after the probe. Process-cold only: no disk-cache eviction, power cycle or cold-drive claim.</p>',
        table(['Store · spaces/page', 'Title', 'Scan', 'Title + writer', 'Write', 'p95', 'Max', 'Body bytes', 'Δ KiB'], mixed),
        f'<p>Pool both historical inputs per route. Indexed pane-title equality: 30 hits and six misses. Scan: four hits and two misses. '
        'Three separate reader transactions per edit pin the old tab and absent receipt, then search two titles and one miss concurrently with the owner. '
        f'After commit all {pinned} pinned snapshots still saw the old pair; fresh transactions saw both new values. One serialized writer, not simultaneous uncoordinated writers. '
        'The original 15 partitions each get one edit; Quick makes the sixteenth edit on the first partition without changing the fixture. '
        'Title and write times are medians in ms, with nearest-rank p95 and worst of 32 commits. Body bytes are median encoded page size submitted for one split change, not hardware bytes written. Δ KiB is closed allocation change after edits and reopen.</p>',
        '<p>Twenty-space pages reduce the number of inserts but rewrite a much larger body for a tiny edit. Prefer small mutable units for actively edited layouts; use dense pages for sealed, read-mostly snapshots. '
        'A title rename, move or reparent would also need atomic directory maintenance. This experiment edits splits only. A packed document is not an independent CRDT per tab: concurrent whole-page replacements could lose unrelated edits. '
        'Never combine access domains on a page or expose a shared title directory across them. Native DAG ancestry, per-document permissions and peer identity were neither present in the portable input nor reconstructed.</p>',
        '<details><summary>Equivalence and interrupted restore</summary>',
        table(['Store', 'Spaces left', 'Tabs', 'Panes', 'Receipts', 'Still serving', 'Selected later', 'Recovered SHA-256'], limits),
        bullets([
            'SIGKILL after the seventeenth 64-page commit left a real partial generation 2, with no directory or receipts. The fsynced selector still named verified generation 1. Rebuild from scratch and verify generation 3 before switching; never select the partial copy.',
            'All eight targets compared every canonical row, full directory, nesting and revision chain. The 15 historical active views matched their original digest. Each of eight equality paths checked three hits and a miss; all 96 original receipts replayed as duplicates.',
            'After the concurrent phase all new receipts rejected changed-payload reuse and stale bases. Reopen matched the independently reconstructed edited state; the four targets for each historical input had the same final digest. No permission, power-loss or native-history equivalence is inferred.',
        ]),
        '</details>',
    ])


def section(table, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_bytes())
    manifest, trace = data['manifest'], data['trace']
    replay = '<details><summary>Reproduce on private disk</summary><pre>' + escape(REPLAY) + '</pre></details>'
    if data['failures']:
        return ''.join(['<h3>Incomplete storage comparison</h3><p>Do not rank incomplete pairs.</p>',
                        table(['Store', 'Phase', 'Route', 'Round', 'Failure'], [
                            [f['engine'], f['study'], f['mode'], str(f['turn']), f['error']] for f in data['failures']]),
                        replay])

    def rows(engine, study, mode):
        return [r for r in data[engine][study] if r['mode'] == mode]

    def contrast(engine, study, before, after, key):
        levels = [[r[key] for r in rows(engine, study, mode)] for mode in (before, after)]
        wins = sum(a > b for a, b in zip(*levels, strict=True))
        return f'{median(levels[0]) / median(levels[1]):.2f}× · {wins}/{len(levels[0])}'

    restores, comparisons, sync, cuts, live, clients = [], [], [], [], [], []
    for engine, label in ENGINES.items():
        for route, title in RESTORE.items():
            sample = rows(engine, 'restore', route)
            restores.append([label, title, span(sample, 'restore_ms'),
                             *(ms(median(r[field] for r in sample)) for field in ('cpu_ms', 'load_ms', 'close_ms')),
                             f"{median(r['blocks_bytes'] for r in sample) / 1024:,.0f}",
                             ms(median(t for r in sample for t in r['views_ms'])),
                             ms(median(r['full_ms'] for r in sample))])
        for route, title in SYNC.items():
            sample = rows(engine, 'sync', route)
            if not sample:
                continue
            first = sample[0]
            sync.append([label, title, f"{first['rows_sent']:,} / {first['envelopes']}",
                         f"{first['payload_bytes']:,}", span(sample, 'exchange_ms'),
                         ms(median(r['stage_ms'] for r in sample)),
                         *(ms(median(sum(t[field] for t in r['first']) for r in sample))
                           for field in ('receive_ms', 'apply_ms')),
                         ms(median(r['repeat_ms'] for r in sample)), ms(median(r['resolve_ms'] for r in sample))])
        for cut in data[engine]['cuts']:
            cuts.append([label, {'half': '8 staged', 'staged': '16 staged', 'committed': 'Commit, no reply'}[cut['cut']],
                         str(cut['reopened']), str(cut['retry_added']), str(cut['second_added']), ms(cut['open_read_ms'])])
        handoff = data[engine]['handoff']
        bindings = list(handoff['clients'].values())
        live.append([label, RESTORE[handoff['mode']], str(handoff['refused_pending']),
                     str(len(bindings)), str(sum(row['drafts'] for row in bindings)),
                     str(sum(row['reconciled'] for row in bindings)), span(bindings, 'through_open_ms')])
    for before, after in [('single', 'serial'), ('serial', 'deferred'), ('indexed', 'deferred'),
                          ('deferred', 'packed'), ('packed', 'deflate'), ('native', 'packed')]:
        comparisons.append([RESTORE[before] + ' → ' + RESTORE[after],
                            *(contrast(e, 'restore', before, after, 'restore_ms') for e in ENGINES)])
    for name, c in trace['clients'].items():
        view = c['view']
        clients.append([name, str(len(c['predecessors'])), str(c['saves']),
                        ' / '.join(str(width) for width in c['splits'][:2]), str(c['splits'][2]),
                        view['theme'], str(view['active']), c['sha256'][:12]])
    archives = [data[e]['export'] for e in ENGINES]
    native = median(r['restore_ms'] for r in rows('defra', 'restore', 'native'))
    packed = median(r['restore_ms'] for r in rows('defra', 'restore', 'packed'))
    local = median(r['restore_ms'] for r in rows('sqlite', 'restore', 'native'))
    single = median(r['exchange_ms'] for r in rows('defra', 'sync', 'single'))
    bundle = median(r['exchange_ms'] for r in rows('defra', 'sync', 'bundle'))
    return ''.join([
        '<h3>Restore a working layout without discarding its history</h3>',
        '<p><strong>Keep SQLite WAL for the local owner. If native peer transport is required, test DefraDB.rs with immutable bundles and a separate validated journal.</strong> '
        f'On this trace a portable, workspace-packed rebuild took {ms(packed)} ms in DefraDB.rs versus {ms(native)} ms for native import. SQLite native restore took {ms(local)} ms. '
        f'Bundling reduced the two-way native peer exchange from {ms(single)} to {ms(bundle)} ms. Group offline writes; do not delay interactive acknowledgement until an arbitrary batch fills.</p>',
        f'<p>{trace["base"]} controller saves came from real two-PTY sessions. The recorded GPU relay supplied the order of all {trace["relay_transitions"]} directed presenter transitions. '
        'For each destination the controller replayed its incoming order, adding a theme change and pane selection per handoff. It also opened the inbox, resized, swapped, parked and resumed a draft, then checked command output. '
        'Only the order was taken from the relay; the layout actions were driven anew. These are 16 consumers of one owner protocol, not 16 new UI runs.</p>',
        f'<p>Two offline proposals per workspace plus one explicit decision made {trace["rows"]} immutable records. Each includes an operation ID, workspace, actor, action, parents and full layout. '
        'Project and owner references were converted to stable aliases; no machine path, real epoch, shell content or credential was replicated. Both proposals change width. Only the left changes theme, only the right closes the inbox. '
        'The decision names both parents, keeps both unrelated edits and selects a third width.</p>',
        '<h4>Restore from an archive, then reopen</h4>',
        table(['Store', 'Archive path', 'Restore ms (range)', 'CPU', 'Load', 'Close', 'KiB', 'One view', 'Full read'], restores),
        f'<p>{data["rounds"]} fresh targets per route; adjacent rounds reverse order, then rotate the starting route. Milliseconds, median with observed extremes for restore; no confidence claim. '
        'Restore covers creation through close, including schema, decode, insertion and index work. Process CPU includes bindings. Load excludes separate indexing; SQLite native includes its integrity check. '
        'KiB are closed file blocks, not exclusive physical space. After reopen and an index-plan check, one view reads and resolves one entire workspace history (pooled median); full read decodes and orders every record. These are not launch or rendering times.</p>',
        f'<p>Native: SQLite backup API ({archives[0]["native_bytes"]:,} bytes) or DefraDB.rs basic_export/basic_import ({archives[1]["native_bytes"]:,} bytes), with the latter rebuilding the space index after import. '
        f'All other routes read the same {archives[0]["portable_bytes"]:,}-byte canonical JSON. Commit each writes one receipt per transaction; group commits uses up to 64 single-item calls in a transaction. '
        'Bulk submits those 64 together with an early or late index. Per workspace groups the same 43 receipts into one immutable block per client, 16 blocks in one transaction, then indexes. The zlib arm compresses each block at level 1 and encodes it as base64.</p>',
        table(['Change', 'SQLite · ratio / wins', 'DefraDB.rs · ratio / wins'], comparisons),
        '<p>Ratio = old median ÷ new median; wins count faster new targets in matched rounds. The first contrast changes commit frequency alone. The second also reduces calls across the API. '
        'Packing changes both document count and commit count. Native versus packed changes the archive and import path too: it is not a faster implementation of native backup. '
        'A late index is not a universal improvement. Compression here saves more SQLite blocks than Defra blocks; do not assume that extra encoding buys latency.</p>',
        _scale(table, bullets),
        '<h4>Transfer only changes; distinguish transport from policy</h4>',
        table(['Store', 'Protocol', 'Rows / units', 'Body bytes', 'Both ways ms (range)', 'Stage', 'Receive', 'Apply', 'Repeat', 'Resolve'], sync),
        '<p>Two spawned peers start from separate directories on the same disk, each with the verified common prefix and 16 private changes. TCP sends two length-prefixed JSON frames over private loopback. '
        'The all path includes both copies of the common history; changes sends the known offline suffix. P2P publishes the same changes as immutable Defra documents, either 16 or one per sender. Only the mailbox replicates. '
        'Explicit document IDs and addresses travel over the control channel. Body bytes exclude framing, IDs, protocol traffic, discovery and retries; not a bandwidth measurement.</p>',
        f'<p>First exchange includes staging from durable state, connection, transfer, journal validation and comparison of both proofs. Receive includes pull/decode and visibility waits; apply includes durable-history scan, deduplication, parent checks and commit. '
        'Columns are separate medians, not additive. Repeat redelivers the same frames or requests the same documents; neither side added a receipt. Resolve commits decisions on the left, transfers them and verifies both replicas. '
        f'Full → changes: SQLite {contrast("sqlite", "sync", "full", "delta", "exchange_ms")}, DefraDB.rs {contrast("defra", "sync", "full", "delta", "exchange_ms")}. '
        f'One document per edit → bundled P2P: {contrast("defra", "sync", "single", "bundle", "exchange_ms")} (ratio · paired wins). '
        'The TCP control deliberately interrupted an unseen frame before timing transfer; the receiver refused it without changing state. Native requests may benefit from gossip or cached documents. No native link cut was injected. '
        'The application TCP arms isolate the same transport across stores; they lack the native replication stack. Do not interpret the gap as database-only overhead or as a WAN forecast.</p>',
        '<h4>What if the receiver dies before answering?</h4>',
        table(['Store', 'SIGKILL point', 'Reopened rows', 'Retry adds', 'Second adds', 'Open + read ms'], cuts),
        bullets([
            'Disposable receiver, one cut per phase and store. Begin with 656 rows; interrupt the 16 incoming proposals halfway, after staging all, or just after commit. Reopen, redeliver twice, resolve and reopen again. This tests process loss, not power failure.',
            'Each recovered peer rejected a batch ending in an ID reused with different contents, a missing parent and a cross-workspace decision. All pending rows remained intact. A delayed duplicate after resolution did not reopen the conflict.',
            'Every restore compared canonical bytes for every receipt and indexed view, replayed the complete history in reverse as duplicates and checked the bytes again. Sync compared pending heads and digests, then both complete reopened logs. No receipt was discarded by packing.',
        ]),
        '<h4>Can the real controller reopen those views?</h4>',
        table(['Store', 'Source', 'Pending refused', 'Reopened', 'Drafts', 'Half-park repaired', 'Through open ms (range)'], live),
        '<p>One first-round target per store, 16 projections each. Before selection, the same reader refused each two-head history. After selection it read the indexed view, bound aliases to an explicitly created local keeper and project, '
        'wrote the controller’s actual SQLite view and opened Session against both live PTYs. The timer includes that projection and controller work; it excludes launching the keeper. '
        'The second open encountered one parked pane, parked both, blocked input until explicit recovery and checked both unsubmitted drafts. This does not restore a dead process, authorize a remote writer or replace the controller’s SQLite cache.</p>',
        '<details><summary>All 16 checked workspace histories · width in controller pixels</summary>',
        table(['Client', 'Incoming', 'Saves', 'Proposed', 'Chosen', 'Theme', 'Active pane', 'History SHA-256'], clients),
        f'<p>Hash prefixes include both proposals and resolution. Pending log: <code>{trace["pending_sha256"]}</code>. Final log: <code>{trace["sha256"]}</code>.</p></details>',
        f'<p>Linux {escape(manifest["kernel"])} · {escape(manifest["arch"])} · {escape(manifest["filesystem"])} · CPython {escape(manifest["python"])} · SQLite {escape(manifest["sqlite"])} WAL/FULL · DefraDB.rs {escape(manifest["defra"])} default persistent settings. '
        'No flush-equivalence claim, cache purge or CPU isolation. Timings include bindings; shared host activity can affect them. No timed failures. An earlier untimed peer harness collided with a same-named workspace module; it exited before exchange and was excluded.</p>',
        '<p><strong>Boundary:</strong> preserve application semantics, not Defra document identities, native DAGs, authorization or peer configuration. Keep bounded immutable batches within a single access scope. '
        'The measured outbox knows its common prefix and scans for duplicates; production needs durable per-peer acknowledgements, missing-range repair and retention rules. Do not drop old receipts just because an exchange completed.</p>',
        replay,
    ])
