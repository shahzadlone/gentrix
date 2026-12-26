"""Publisher adapter. The observations belong to the common owner, not any toolkit."""

from html import escape
import json
from statistics import median


REPLAY = """# Linux x86-64; CPython 3.14, uv, curl, tar, unzip, iproute2 and unprivileged user/network namespaces.
# From the checkout. Use a disposable executable local disk; TSCRATCH is an existing directory.
set -eu
umask 077
trial=$(mktemp -d "${TSCRATCH:?set a private local scratch parent}/catalog.XXXXXXXX")
bash lab/storage/fetch.sh "$trial/kit"
bash lab/desktop/engineering/catalog/run.sh "$trial/kit" "$trial" > "$trial/results.json"
# Native round trip alone, replaying the recorded winners on the matching host and kit:
bash lab/desktop/engineering/catalog/run.sh "$trial/kit" "$trial" \\
    lab/desktop/engineering/catalog/results.json > "$trial/restores.json"
# Compare the clients, digests and transaction outcomes before interpreting timings.
# Only the kit fetch needs external access. The runner removes its disposable databases.
# Keep $trial/results.json for comparison; remove your private staging directory when finished."""


def metric(data, name):
    row = data["clients"][name]
    return ("2 stores · same view",
            f"Shared catalog fixture: {len(row['active']['tabs'])} tabs, {len(row['active']['panes'])} panes. "
            f"Verified after six edits; both peers retained both proposals before resolving to {row['sync']['resolved']}%. "
            "No toolkit execution or storage score.", False)


def num(value):
    return f"{value:,.3f}" if abs(value) < 10 else f"{value:,.1f}"


def mib(value):
    return f"{value / 2**20:,.2f}"


def pair(stats):
    return f"{num(stats['p50_ms'])} / {num(stats['p95_ms'])}"


def section(data, table, bullets, details):
    manifest, clients = data["manifest"], data["clients"]
    engines = {"SQLite": data["sqlite"], "DefraDB.rs": data["defra"]}
    count = len(clients) * data["per_client"]
    startup, usage, searches, writes, cuts, backups, histories, sync = [], [], [], [], [], [], [], []
    native_phases = []
    for label, engine in engines.items():
        build, starts, race = engine["build"], engine["start"], engine["contend"]
        startup.append([label, *(num(median(s[k] for s in starts)) for k in
                                 ("launch_to_view_ms", "open_ms", "active_ms", "all_ms")),
                        num(max(s["launch_to_view_ms"] for s in starts))])
        usage.append([label, num(build["seed_ms"]), num(build["seed_cpu_ms"]),
                      *(mib(median(s[k]["pss_kib"] for s in starts) * 1024) for k in ("at_view", "at_all")),
                      mib(median(s["at_all"]["peak_rss_kib"] for s in starts) * 1024),
                      mib(build["retained"]["logical"]), mib(build["retained"]["allocated"]),
                      mib(race["retained"]["allocated"])])
        searches.append([label, build["scan"]["plan"], pair(build["scan"]), num(build["build_ms"]),
                         build["indexed"]["plan"], pair(build["indexed"])])
        address = engine["addressing"]
        writes.append([label, num(address["filter"]["p50_ms"]), num(address["identity"]["p50_ms"]),
                       pair(race["service"]), pair(race["roundtrip"]), num(race["wall_ms"])])
        for row in engine["recover"]:
            cuts.append([label, row["phase"].replace("_", " "), row["receipts"], row["replay"],
                         num(row["open_active_ms"]), num(row["open_all_ms"])])
        migration, saved = engine["upgrade"], engine["restore"]
        native = saved["native"]
        phases = native["phases_ms"]
        native_phases.append([label, mib(native["bytes"]), *(num(phases[key]) if key in phases else "in backup"
                              for key in ("create_target", "schema", "load", "reindex", "close", "reopen",
                                          "read_and_verify", "read_views"))])
        backups.append([label, num(saved["backup_ms"]), num(saved["restore_ms"]),
                        num(saved["native"]["backup_ms"]), num(saved["native"]["restore_ms"]),
                        num(migration["clone_through_switch_ms"]), migration["receipts_after_rollback"]])
        for kind, h in engine["history"].items():
            base = h["initial"]["allocated"]
            histories.append([label + (" + files" if kind == "segments" else " inline"),
                              num(h["append_ms"]), num(h["append_cpu_ms"]), pair(h["batch"]),
                              num(h["tail_64k"]["p50_ms"]), num(h["trim_ms"]),
                              mib(h["closed"]["allocated"] - base), mib(h["after_trim"]["allocated"] - base),
                              mib((h["after_append"]["pss_kib"] - h["baseline"]["pss_kib"]) * 1024)])
        p = engine["peers"]
        sync.append([label, "Application TCP" if label == "SQLite" else "Native document sync",
                     p["before"], p["after"], num(p["exchange_ms"]), num(p["resolution_ms"])])
    parity = []
    for client in clients.values():
        view = client["active"]
        parity.append([client["name"], view["space"][0], view["tabs"][0][3], view["tabs"][0][4],
                       f"{view['panes'][0][0]}–{view['panes'][-1][0]}", client["sha256"][:12],
                       " / ".join(map(str, client["sync"]["disjoint"])), client["defra_scalar"]])
    commits = data["sqlite"]["contend"]["calls"]
    restore = data["sqlite"]["restore"]
    return "".join([
        '<h3>Restore the active space before rebuilding the tree</h3>',
        '<p><strong>Use SQLite WAL as the local prototype baseline. Keep a separate DefraDB.rs replication experiment.</strong> '
        'The two embedded engines restored the same logical state. The measured local read path and on-disk footprint favor SQLite here; '
        'DefraDB.rs supplied a real peer transport that SQLite did not. Neither result settles the production choice.</p>',
        f'<p>{count:,} spaces nested one level, {2*count:,} tabs and {4*count:,} panes. Each of the {len(clients)} client keys '
        'owns an equal partition. An active restore reads one space, two tabs and four panes under one snapshot. '
        'The full read loads and sorts all four collections including receipts. These are metadata reads, not PTY reattachment, '
        'process resurrection or a first painted frame.</p>',
        table(['Store', 'Launch → active', 'Open', 'Read active', 'Read all', 'Worst launch → active'], startup),
        '<p>Milliseconds, medians except the maximum. Fifteen fresh interpreters per store, one active room each. '
        'Launch includes Python, imports and open. Open includes the Defra shared-library hash, CFFI header parse and load; '
        'SQLite imports before that timer. Active follows open; full follows active. Do not add the medians. '
        'No cache flush, reboot, CPU isolation or storage reset between trials.</p>',
        table(['Store', 'Seed ms', 'CPU ms', 'Active PSS', 'Full PSS', 'Peak RSS', 'Closed size', 'Blocks', 'After edits'], usage),
        '<p>Seed uses 256-row transactions except the final batches, excluding schema setup and the later title index. '
        'Process memory in MiB includes Python, libraries, results and caches. PSS apportions shared pages; peak is median process '
        'high-water RSS through full read. Disk MiB: closed logical length, allocated file blocks after indexing, then blocks '
        'after contention and reopen. Block counts are not exclusive physical bytes on copy-on-write filesystems. '
        'Default engine maintenance may change the totals.</p>',
        '<h3>What changes the write and search paths?</h3>',
        table(['Store', 'Before', 'Scan ms', 'Build ms', 'After', 'Indexed ms'], searches),
        '<p>Identical pane-title equality filters before and after building a secondary index. Fifteen distinct hits plus '
        'three misses each, checked against the generator. Query plans from EXPLAIN QUERY PLAN and GraphQL @explain. '
        'Pairs are median / nearest-rank p95 in milliseconds (at n=18 the p95 is the maximum). This tests exact lookup, not '
        'substring, semantic search or terminal full-text search.</p>',
        table(['Store', 'Filter update', 'ID update', 'Owner service', 'Caller round trip', 'All waves ms'], writes),
        '<p>First two columns: eight paired writes, alternating order; both pay for an indexed revision check and commit. '
        'The second path reuses its rowid or document ID instead of asking the mutation to match the business key again. '
        'On DefraDB.rs the distinction matters even when equality <em>reads</em> are indexed. Use identity-addressed writes '
        'behind the owner; keep stable application keys in portable state.</p>',
        f'<p>{sum(commits.values())} calls per engine from 15 concurrent producer threads, six barrier-synchronized rounds. '
        'One owner serializes transactions. Each producer edits a private tab, races all others on a shared revision, '
        f'retries its first request, then reuses its key with a different payload. Both stores: {commits["applied"]} commits, '
        f'{commits["stale"]} stale requests, {commits["duplicate"]} duplicates and {commits["conflict"]} payload conflicts. '
        'The complete projection was reconstructed from receipts and checked across reopen. Race winners can differ. '
        'Service and caller pairs include refusals, not just writes; caller time includes queueing, not barrier wait. '
        'This is not a multi-writer isolation benchmark.</p>',
        '<h3>Where can recovery safely resume?</h3>',
        table(['Store', 'SIGKILL point', 'Receipts seen', 'Retry × 15', 'Open → active ms', 'Through full read ms'], cuts),
        '<p>A disposable process dies after seven of 15 layout/receipt pairs, after all 15 but before commit, or immediately '
        'after commit. Each run starts from a separate closed clone. Reopen checks every row, retries all 15 requests once, '
        'and checks again after close. The timers start in an existing process, so first-use library setup can affect the first '
        'row. No torn-sector, power-loss, disk-full or side-effect guarantee follows.</p>',
        table(['Store', 'JSON export', 'JSON rebuild', 'Native save', 'Native restore', 'Upgrade → switch', 'Rollback receipts'], backups),
        f'<p>Milliseconds except receipts. Both native and portable restores cover <strong>all {restore["native"]["rows"]:,} '
        'records</strong> per store, including 96 edit receipts. Portable export writes sorted application rows to JSON and '
        'fsyncs the file; rebuild inserts in batches and recreates indexes. Native timing starts at target creation and ends '
        'when the target closes. Reopening and checking the restored state are measured separately below.</p>',
        table(['Native path', 'Archive MiB', 'Create', 'Schema', 'Load', 'Indexes', 'Close', 'Reopen', 'Verify', '15 views'], native_phases),
        '<p>One disk-backed native round trip per engine, phase times in ms. SQLite copies the database with the backup API, '
        'including schema and indexes; its load includes an integrity check. DefraDB.rs uses basic_export and basic_import. '
        'The <a href="https://github.com/sourcenetwork/defradb.rs/blob/v0.20.0/crates/db/src/backup/import.rs" '
        'rel="noopener noreferrer">pinned importer</a> creates documents individually via an auto-commit mutator. '
        'We avoid maintaining eight secondary indexes during those writes: create the empty schema, import the full archive, '
        'then build all eight indexes on the private target before opening it to readers. The earlier combined pilot had no '
        'isolated load timing, so this is not a measured speedup. The new run had a separate 420-second limit per engine.</p>',
        '<p>The isolated replay rebuilt each source from the same fixture and its recorded winning edits, requiring the '
        'original complete state digest before export. After closing and reopening each target, we compared all fields with '
        'the source; checked unique keys, parent links, two tabs per room and two panes per tab; replayed revision chains '
        'to reproduce final splits; checked all index names, the title plan and a title lookup; and confirmed all 96 retries '
        'were duplicates. The first tab and its two panes were then read back for every client. These 30 views match their '
        'source queries, the earlier active projections and each other by client. This is logical application-level equality: '
        'scalar links, not native relation remapping, document identity, DAG history, ACLs or peer state.</p>',
        details('Restored active tabs · native database reads by store and client', json.dumps(data["restored_views"], indent=2)),
        bullets([
            'Stage the upgrade on a closed clone. Convert all tab percentages into a separate parts-per-million position table. Kill halfway: 2,100 positions survived in the candidate, but the selector still pointed at the unchanged original. Discard that partial generation.',
            'On a fresh clone, verify 4,200 converted values plus every original row before switching the fsynced generation selector. Refuse an old reader before opening the new store. Switch back before accepting v2-only writes; verify the frozen file digests and idempotent retry. Later rollback would require reconciliation, not a pointer swap.',
            f'Independent small lineage check: create a real earlier-engine catalog (SQLite {manifest["sqlite_prior"]} or Defra {manifest["defra_prior"]}), migrate its clone, kill before selection and reopen on the current engine. Check the original files, restored marker, duplicate retry and next edit. This is not a general downgrade guarantee.',
        ]),
        '<h3>Offline changes need explicit conflict semantics</h3>',
        table(['Store', 'Transport', 'After exchange', 'After resolution', 'Exchange ms', 'Resolve ms'], sync),
        '<p>Two independent directories per engine. Each side commits 30 proposals offline and closes. Two worker processes '
        'reopen them, check isolation, then exchange proposals on private loopback. Each room gets two disjoint edits and two '
        'competing splits (30% and 70%). Both proposals stay visible until a new 55% decision names both parents. Repeating '
        'the exchange adds no rows. After resolution both peers close, reopen and match the full 75-operation log.</p>',
        '<p>SQLite transfers a whole JSON proposal list over TCP and deduplicates in application code. Defra uses embedded '
        'libp2p and explicit document sync with known IDs supplied out of band. It also merges 15 concurrently edited scalar '
        'documents: the single visible value in the table below is <em>not</em> a user decision. Preserve conflicting intents '
        'for review rather than inferring authorization from a converged field. Timings cover different protocols and work '
        'including coordination and state comparison, one run each; they are not throughput rankings. No physical second host, '
        'discovery, authentication policy, real WAN loss or long partitions were tested.</p>',
        '<h4>Fifteen consumer projections · not fifteen GUI benchmarks</h4>',
        table(['Client key', 'Space', 'Split %', 'Revision', 'Pane IDs', 'View SHA-256 prefix', 'Disjoint %', 'Native scalar %'], parity),
        '<p>Each key comes from the desktop matrix. The private-tab edit, receipt replay and full active projection were checked in '
        'both catalogs. Hashes include all active titles and layout fields; the last two columns come from the independent peer trial. '
        'No desktop client opened the database. The shared owner, not the toolkit, incurred the costs above.</p>',
        '<h3>Should terminal history live in the catalog?</h3>',
        table(['Store', 'Append ms', 'CPU ms', 'Batch ms', 'Tail ms', 'Trim ms', 'Added MiB', 'After trim', 'Δ PSS MiB'], histories),
        '<p>Same 131,072 synthetic 128-byte build lines, 16 MiB total, on separate clones of the populated catalog. Inline: '
        '512 indexed 32 KiB text chunks in 32 transactions. Files: 32 independent 512 KiB segments, each flushed, fsynced, '
        'renamed and directory-synced. Append excludes line generation and digest work; batch shows median / p95. Tail is '
        'median of seven 64 KiB reads after reopen. Verify the entire stream, delete its oldest 75%, close, reopen and verify '
        'the surviving 4 MiB and active layout. Disk columns subtract the closed starting catalog; process PSS change is through append. '
        'No VACUUM or forced engine compaction. A logical delete need not immediately return blocks.</p>',
        '<p><strong>Keep a bounded, separately retained history stream.</strong> Files give direct control over reclaiming old segments '
        'without growing the structured backup or peer payload. Keep only range references in the catalog. This does not provide '
        'atomic cross-store commit, secure erasure, full-text indexing, compression or crash-safe repair of a dangling reference. '
        'For a product, publish segment data before references and reconcile missing or orphaned segments on recovery.</p>',
        f'<p>Host: Linux {escape(manifest["linux"])} · {escape(manifest["arch"])} · {escape(manifest["filesystem"])} · '
        f'CPython {escape(manifest["python"])}. SQLite {escape(manifest["sqlite"])} WAL, synchronous FULL vs '
        f'DefraDB.rs {escape(manifest["defra"])} embedded, default persistent backend. Timings include SQL bindings or GraphQL, '
        'CFFI and JSON costs. They do not isolate either storage kernel or demonstrate equivalent flush policies.</p>',
        details('Replay · fresh disposable disk, no private user data', REPLAY),
        details('Engine identifiers and pinned artifacts', json.dumps(manifest, indent=2)),
        details('Consumer projections and checked conflict state', json.dumps(clients, indent=2)),
        details('Per-engine observations, plans and full-state digests', json.dumps(engines, indent=2)),
    ])
