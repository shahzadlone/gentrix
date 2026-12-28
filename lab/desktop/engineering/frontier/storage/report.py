"""Two released engines, an application migration and measured history rotation."""

from html import escape as h
from statistics import median

from ...report import read


REPLAY = r'''# Bash from the checkout root. Use a short disk-backed home and Rust 1.100.0.
set -euo pipefail
umask 077
D=$(mktemp -d "$HOME/gx.XXXXXX")
trap 'rm -rf -- "$D"' EXIT
A=lab/desktop/engineering/frontier/storage
export DEFRA_KIT="$D/kit" GHOSTTY_PREFIX="$D/usr" CARGO_TARGET_DIR="$D/target"
bash lab/storage/fetch.sh "$DEFRA_KIT"
curl -fsSL https://archive.archlinux.org/packages/l/libghostty-vt/libghostty-vt-1.0.2-1-x86_64.pkg.tar.zst -o "$D/vt"
(cd "$D" && echo '01e22903cee27febfae677e427625e6d7f78116c1fa4e0d54750a3bd56118b62  vt' | sha256sum -c - && bsdtar -xf vt usr)
for unit in keeper workbench; do
    cargo build --release --locked --manifest-path "lab/$unit/Cargo.toml"
done
bash "$A/build.sh" "$D/v2"
mkdir "$D/home"
env -i PATH=/usr/bin HOME="$D/home" TMPDIR="$D" PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 PYTHONPATH="$DEFRA_KIT/wheels" DEFRA_KIT="$DEFRA_KIT" \
    GHOSTTY_PREFIX="$GHOSTTY_PREFIX" LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib" \
    python3.14 "$A/trial.py" "$D/target/release" "$D/v2/target/release/gentrix-workbench" "$D"
# JSON goes to stdout. No catalog path is an input.'''


def chapter(table, figure, bullets):
    data = read('frontier/storage')
    native, migration, restore = data['native'], data['migration'], data['restore']
    cuts = migration['cuts']
    after = cuts['after']['recovered']
    full, rolling = data['control'], data['rolling']
    last, tip = full[-1], rolling[-1]
    regular = [p for p in rolling if 'cut' not in p]
    gc = last['maintenance']
    saved = 1 - tip['final_closed']['allocated'] / last['final_closed']['allocated']
    opening = (
        '<p><strong>Upgrade the engine and the layout separately.</strong> DefraDB.rs 0.20.0 lean read and extended '
        'the 0.19.0 disk catalog without changing its document ID or losing any earlier commit. The old engine '
        'could even edit a copy of that result. The old application could not read the new layout.</p>'
        + table(['Disk path · separate branches', 'Layout', 'Revision', 'Records', 'Payload B', 'History SHA-256 · prefix'], [
            [label, row['schema'], row['revision'], row['commits'], row['payload_bytes'], row['history_sha256'][:12]]
            for label, row in (
                ('0.19.0 · original closed', native['original']),
                ('0.20.0 lean · edit on clone', native['forward']),
                ('A · 0.19.0 edit, 0.20.0 reread', native['backward']),
                ('B · 0.20.0 conversion', after),
                ('B · new Rust writer edits', migration['edited']))
        ])
        + f'<p>Branches A and B both reached revision {after["revision"]} with the <em>same</em> document ID '
        'and record count, but different payloads and histories. A revision checks freshness inside one lineage; '
        'it does not select a backup. Seal the whole closed directory and compare the expected head and history before switching.</p>'
    )
    migration_section = (
        '<h4>What survives a stopped migration?</h4>'
        '<p>Two clones started with <code>ratio: 58</code>. A transaction compared the complete old head, replaced '
        'that field with <code>split: [58, 42]</code>, changed the payload version and incremented the revision. '
        'This is an application schema experiment, not a change to the Workspace collection. A scratch build of the '
        'actual Rust workbench reads and writes the pair while keeping the same socket commands.</p>'
        + table(['Migrator SIGKILL', 'Layout / revision', 'Records', 'Reopen ms', 'Retry', 'Final revision'], [
            [label, f'{cut["recovered"]["schema"]} / {cut["recovered"]["revision"]}', cut['recovered']['commits'],
             f'{cut["reopen_ms"]:.1f}', cut['retry'], cut['retried_revision']]
            for label, cut in (('Staged · before commit', cuts['before']), ('Commit returned · before close', cuts['after']))
        ])
        + '<p>The new reader rejected a stale edit, then wrote <code>[69, 31]</code> and reopened it. A later '
        'migration retry refused to overwrite the edit. The old reader rejected the missing ratio; the candidate '
        'rejected a deliberately inconsistent <code>[69, 32]</code>. Neither refusal changed logical history.</p>'
        + f'<p>A one-bit change to a separate restore copy failed the file-manifest check <em>before</em> opening. '
        f'A clean copy of the {native["files"]}-file archive restored the original revision {restore["revision"]} '
        f'and every commit under 0.19.0. The application reopened in {restore["reopen_ms"]:.1f} ms. That is an '
        'explicit rollback, not a way to retain newer edits. The source archive still matched its original seal.</p>'
    )
    retention = (
        '<h4>What does a bounded rollback window cost?</h4>'
        f'<p>Two copies of the same converted workspace each received {last["edits"]:,} acknowledged split changes, '
        f'closing every {data["batch"]}. One kept all history. The other rebuilt just the current head into a fresh '
        'catalog each time and kept the just-closed native generation as its only rollback copy. Every checkpoint '
        'matched on revision and exact payload. The two policies did <em>not</em> preserve equivalent history.</p>'
        + table(['After final reopen and close', 'Records kept', 'Files', 'Length B', 'Allocated KiB'], [
            [label, records, row['files'], f'{row["bytes"]:,}', f'{row["allocated"] / 1024:,.0f}']
            for label, records, row in (
                ('Full history', f'{last["head"]["commits"]:,}', last['final_closed']),
                ('Fresh head + one closed reserve', f'{tip["renewed"]["commits"]} + {tip["head"]["commits"]}', tip['final_closed']))
        ])
        + f'<p>At revision {tip["head"]["revision"]:,} the layout still occupied {tip["head"]["payload_bytes"]} B. '
        f'The rolling pair used {saved:.1%} less allocated space when closed. Each of {len(rolling)} switches '
        'created a new document ID and three new records. The prior document returned no commits in the replacement. '
        f'The last reserve restored the same revision with its {tip["head"]["commits"]} records and original ID '
        f'instead of three; the application reopened in {tip["rollback_ms"]:.1f} ms.</p>'
        + table(['Edits', 'Full records', 'Full closed KiB', 'Rolling records before → after',
                 'Pair closed KiB', 'Staging KiB', 'Rolling live KiB'], [
            [a['edits'], f'{a["head"]["commits"]:,}', a['closed']['allocated'] // 1024,
             f'{b["head"]["commits"]} → {b["renewed"]["commits"]}', b['retained']['allocated'] // 1024,
             b['staged_total']['allocated'] // 1024, b['live_total']['allocated'] // 1024]
            for a, b in zip(full, rolling, strict=True)
        ])
        + '<p>Allocated space at distinct checkpoints, not an absolute cap. Live includes the previous reserve; '
        'staging also counts the candidate before retirement. The first reserve inherited pre-trial history. '
        f'The largest sampled live total was {max(r["live_total"]["allocated"] for r in rolling) // 1024} KiB. '
        f'The {len(regular)} uninterrupted switches took a median {median(r["pause_ms"] for r in regular):.1f} ms '
        'from shutdown request to reopened state and stale-edit check, including inspection copies and verification.</p>'
        + f'<p>On two matching full-history clones, plain reopen left {gc["reopen"]["bytes"]:,} B and '
        f'<code>gc_downsample_histories</code> left {gc["downsample"]["bytes"]:,} B. Both retained all '
        f'{gc["commits"]:,} records. Do not use downsample GC as a Workspace retention policy.</p>'
    )
    switching = (
        '<h4>Switch only while the owner is stopped</h4>'
        '<p>The harness synced the candidate, then exchanged two sibling directories with Linux '
        '<code>renameat2(RENAME_EXCHANGE)</code>. A helper died immediately before or after the swap. '
        'The parent compared both manifests and the active head and history before completing the switch.</p>'
        + table(['Switch helper SIGKILL', 'Active records', 'Other directory', 'Recovery'], [
            [r['cut']['point'].capitalize(), r['cut']['active_commits'], r['cut']['staged_commits'],
             'Exchange once' if r['cut']['point'] == 'before' else 'Keep exchanged names']
            for r in rolling if 'cut' in r
        ])
        + '<p><strong>Decision:</strong> Keep native copies for identity-sensitive history. Consider replacement only '
        'for disposable layout history, with explicit lineage changes, room for staging and a verified reserve. '
        'Do not retire the prior reserve until the new reader opens the expected panes without a writer. Never '
        'silently roll back after accepting later edits, or substitute a fresh document for one referenced by peers.</p>'
    )
    method = (
        '<details><summary>Reproduce · inputs, checks and limits</summary>'
        f'<p>Linux x86-64 · {h(data["kernel"])} · {h(data["fs"])} · CPython {h(data["python"])} · '
        'Rust 1.100.0. Use a local filesystem supporting directory exchange, /proc, Bash, a C compiler, patch, '
        'coreutils, curl, bsdtar, tar, unzip and uv. The fetch script verifies both release archives and pins '
        'cffi and pycparser. Build the base binaries first; the scratch patch then compiles offline.</p>'
        + bullets([
            'One synthetic keeper, 24 CSV rows, file pane and grid on Maple Pass. Sixty-four seed edits precede the archive. Each reopen checks keeper epoch, split, park state, provider tools, both data panes and no input grant. No shell contents, data files or permissions are restored from the catalog.',
            'The two release headers matched byte for byte. Checks pin library hashes and inspect the coordinator’s mapped library. The 0.19.0 snapshot reader runs in its own interpreter. These are the default disk stores, not an export/import upgrade, replicated peers or every supported API.',
            'The harness reads one Workspace and all _commits by document on inspection copies. It checks contiguous heights, unique CIDs and all earlier field/height/CID tuples within a lineage. Each edit contributes revision, payload and composite records. A fresh store receives only the exact revision and payload, not a history replay.',
            'Full history ran first. Ratios follow 25 + (19 × zero-based edit) mod 51. Edit times cover the synchronous socket call; per-window p50 and p95 in the receipt are nearest rank. A single run does not establish a latency advantage.',
            'Lengths count regular files. Allocation is 512 × st_blocks, not exclusive extents or device bytes recovered. Pair size uses synced closed candidate and reserve lengths before reopening; final totals include the last close. Seven superseded reserves were removed. Separate upgrade fixtures and temporary verification clones are excluded from policy totals, not from the measured pause.',
            'The helper cuts leave the parent, keeper, OS and caches alive. The parent retains the expected manifests in memory. This is not power-loss qualification, durable recovery of the orchestrator itself, an authenticated backup format or permission to open an original database with an untested engine.',
        ])
        + f'<pre>{h(REPLAY)}</pre></details>'
    )
    return opening + migration_section + retention + switching + method
