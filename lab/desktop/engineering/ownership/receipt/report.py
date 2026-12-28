from collections import Counter
from html import escape
from statistics import median

from ...report import panels, read


REPLAY = '''# Run from the checkout root, unprivileged, on an executable Linux filesystem.
# Set DEFRA_KIT to the unpacked pinned workbench kit first.
set -eu
umask 077
export Q=/usr   # prefix of QEMU, SeaBIOS and static BusyBox
export PATH="$Q/bin:$PATH"
export GUEST_KERNEL=/usr/lib/modules/$(uname -r)/vmlinuz
p=lab/desktop/engineering/ownership/receipt
s=$(mktemp -d)
trap 'rm -rf -- "$s"' EXIT
export IMAGE="$s/image"
bash "$p/build.sh" "$IMAGE"
python3 -B "$p/trial.py" "$s/run"
cat "$s/run/results.json"'''


RACES = [('same', 'Same request'), ('changed', 'Same reference, two spellings'),
         ('distinct', 'One grant, eight references'), ('devices', 'Two keys, two grants')]
OUTCOMES = [('inserted', 'New'), ('duplicate', 'Receipt'), ('conflict', 'Conflict'), ('stale', 'Stale')]


def distribution(counts):
    # Areas encode individual submissions, not the number of distinct references.
    total = sum(counts.values())
    parts = []
    x = 0
    for (key, label), color in zip(OUTCOMES, ('#89ecc0', '#b2d9ff', '#ffd692', '#ddd2ff')):
        width = 520 * counts[key] / total
        center = x + width / 2
        parts.append(
            f'<rect x="{x+1:.2f}" y="2" width="{width-2:.2f}" height="66" fill="{color}" rx="7"/>'
            f'<text x="{center:.2f}" y="32" font-size="24" font-weight="600">{counts[key]}</text>'
            f'<text x="{center:.2f}" y="54" font-size="14">{label}</text>')
        x += width
    return ('<figure><svg role="img" aria-label="Signed submissions by outcome" '
            'viewBox="0 0 520 70" width="100%" text-anchor="middle" fill="#132323">'
            + ''.join(parts) + '</svg><figcaption>'
            + f'{total} signed submissions. Only {counts["inserted"]} created notes. '
              f'{counts["duplicate"]} returned the original document and revision, '
              f'{counts["conflict"]} conflicted and {counts["stale"]} lost a revision race.'
            + '</figcaption></figure>')


def native(table, runs):
    rows = []
    for key, label in [('same', 'Identical document'), ('restamped', 'Only time changed by 1 ms'),
                       ('changed', 'Different text'), ('distinct', 'Different reference')]:
        cases = [run['cases'][key] for run in runs]
        commits = sum(c['retry_committed'] for c in cases)
        before = sum(c['before_retry']['count'] for c in cases)
        after = sum(c['after_retry']['count'] for c in cases)
        refs = sum(c['after_retry']['references'] for c in cases)
        rows.append([label, str(before), f'{commits} / {len(cases)}', str(after), str(refs)])
    return ('<p><strong>Bypass the owner on disposable stores.</strong> Two Rust threads each opened a real '
            'write transaction on the same native node. Both read an empty collection and rendezvoused '
            'before inserting at revision 1. Every pair returned one commit and one native '
            '“transaction conflict. Please retry”. No application lock serialized these transactions.</p>'
            '<p>Kill the guest, check the winner, then deliberately follow that advice incorrectly: '
            'submit the losing mutation in a new transaction without checking the winner. Kill again '
            'and enumerate documents. Counts below sum three independent stores per case; references '
            'are counted separately within each store.</p>'
            + table(['Difference', 'Notes before', 'Retry committed', 'Notes after', 'References after'], rows)
            + '<p>Every surviving row still claimed revision 1. A timestamp alone distinguished two '
              'native documents for one command. A different reference also slipped past the stale base. '
              'The schema has no unique constraint on the application reference. This is not a claim '
              'that all DefraDB schemas or backends behave this way.</p>')


def costs(table, data):
    samples = data['samples']
    rows = []
    for key, name, n in [('list', 'List', data['cold_list']), ('docs', 'Per operation', data['cold_docs'])]:
        values = [r[key] / 1000 for r in samples]
        payload = sum(r[key + '_bytes'] for r in samples)
        rows.append([name, f'{median(values[:8]):.2f}', f'{median(values[-8:]):.2f}',
                     f'{max(values):.2f}', f'{payload:,}', str(n)])
    return ('<p>Give both stores the same 32 notes with 640-byte bodies. Alternate which writes first. '
            'The prior workbench adapter compares the head and replaces the entire serialized list. '
            'The candidate inserts one document and checks the returned fields. Timings are guest '
            'milliseconds through commit and the same additional syncfs on the private mount.</p>'
            + table(['Store', '1–8 median', '25–32 median', 'Max', 'JSON bytes', 'Cold notes'], rows)
            + '<p>Bytes count the serialized note or list across all mutations, not GraphQL framing, '
              'native history or physical disk traffic. Cold counts are logical notes, not documents. '
              'Both stores matched all fields after a cold boot. This short paired sample measures '
              'storage only, excluding signature checks, admission, serial transport and the outside '
              'witness. Less serialization does not imply faster writes.</p>')


def chapter(table, figure, bullets):
    data = read('ownership/receipt')
    admission = data['admission']
    totals = Counter()
    rows = []
    for key, label in RACES:
        counts = Counter()
        trials = [r for r in admission['races'] if r['case'] == key]
        for r in trials:
            counts.update(r['counts'])
        totals.update(counts)
        rows.append([label, str(len(trials)), *(str(counts[k]) for k, _ in OUTCOMES)])
    races = (table(['Contenders', 'Races', *(name for _, name in OUTCOMES)], rows)
             + '<p>One Rust thread verifies each request, then all wait at a barrier. A single mutex '
               'serializes the decision, native insert, commit and volume fence. The winner consumes '
               'one grant and advances the base. This tests concurrent callers, <strong>not</strong> '
               'parallel storage acceptance. No cross-process lock was tested.</p>'
               '<p>The note itself is the receipt: operation reference, signing-key fingerprint, target, '
               'expected base, assigned revision, exact text and timestamp. Even two visually identical '
               'spellings of café (combined or decomposed) conflict on the same reference. A valid '
               'repeat returns the saved document ID, never a second note. The controller queried the '
               'native collection after each race and compared the winning bytes, IDs and entire prior '
               'prefix. The same records were checked again after losing all guest memory.</p>')
    checks = admission['authority']
    retention = admission['retention']
    limits = admission['limits']
    access = (f'<p><strong>Keep the oldest receipt.</strong> At {retention["cold_rows"]} records, '
              f'the next insert was refused both before and after restart. After '
              f'{retention["oldest_ms"]/1000:.2f} seconds on the guest clock, beyond the shortened '
              f'{limits["retry_ms"]/1000:g}-second retry window, the original send required a receipt '
              'check. Lookup still returned revision 1 and its original ID. Changed bytes still '
              'conflicted. No eviction, tombstone collection or long-term clock guarantee was tested.</p>'
              + bullets([
                  'Fresh OpenSSL Ed25519 keys signed the boot challenge, actor, target, operation, base, text and grant together. A bad signature, expired or withdrawn grant, wrong proof, changed target, blank note and 642-byte input all failed. Re-signing a pre-boot grant failed too.',
                  'Revoke a key with a live grant and a saved note. The service denied the pending command, an exact repeat, lookup and another grant. The external controller omitted the revoked key at restart. An enrolled reader checking another key’s reference got “unknown”.',
                  f'Delete a different client’s private key. OpenSSL signing exited {checks["sign_without_key_exit"]}. A replacement key could neither sign as the owner nor retrieve the old note as itself. The privileged audit still found the original bytes.',
              ])
              + '<p>This is application-level enrollment and revocation, not native DefraDB access '
                'control, database encryption, secure erasure, a hardware key or account recovery. '
                'The public-key list comes from a trusted lab controller. Grants live only in RAM. '
                'The 64-note ceiling bounds this scan and its cache, not all storage costs.</p>')
    cuts = data['cuts']['trials']
    labels = dict(staged='Insert, before commit', commit='Commit, before fence',
                  fence='Fence, before reply', ack='Reply and external checkpoint')
    backup = data['rollback']
    recovery = ('<p>Kill QEMU at each boundary, discard RAM and boot the same ext4 image. A separate '
                'host file records a count and SHA-256 digest of the ordered rows, including native IDs. '
                'The controller writes it by synced replacement after verifying an observation, not '
                'atomically with the database. The capacity-fill batch shares one checkpoint.</p>'
                + table(['Last step', 'Before', 'Cold rows', 'Initial gate', 'After review'], [
                    [labels[r['phase']], str(r['before']), str(r['cold']), r['gate'], r['result']] for r in cuts])
                + '<p>When the disk was ahead, the service blocked grants, submissions and receipt lookup. '
                  'The test controller compared the extra row with the pending command and every earlier '
                  'byte before advancing the witness and rebooting. Missing data remained unknown. '
                  'One sample at each boundary is not a power-loss guarantee.</p>'
                + table(['Reopen', 'Gate'], [
                    ['Restore an older disk only', backup['old']], ['Restore disk and witness together', backup['both_old']],
                    ['Same count, divergent last note', backup['divergent']], ['Lose the witness', backup['missing']],
                    ['Current disk and matching witness', backup['restored']]])
                + '<p><strong>Both old looked valid.</strong> Restore a one-note disk after confirming '
                  'two. With a current witness the owner blocked it. With the old witness too, the '
                  'owner admitted another note. Restoring the current witness then exposed a fork at '
                  'equal height. This requires a trusted checkpoint outside the rollback domain. '
                  'The lab file is neither tamper-resistant nor an independent production service.</p>')
    pressure = data['pressure']
    error = pressure['raced']
    volume = error['volume']
    space = (f'<p>Use fallocate on a private 192 MiB guest ext4 disk until even one '
             f'{volume["block"]:,}-byte allocation fails with ENOSPC. Available bytes fell from '
             f'{volume["before"]:,} to {volume["after"]:,}. Free blocks including reserved space '
             f'still represented {volume["free_including_reserved"]:,} bytes. No workstation volume '
             'was filled.</p>'
             + table(['When space disappeared', 'Decision', 'Evidence'], [
                 ['Before submission', f'{limits["reserve"] // 2**20} MiB reserve: refused', 'Prior prefix unchanged on live audit'],
                 ['After the reserve check', f'ENOSPC at {error["stage"]}: {error["result"]}', f'{pressure["cold_rows"]} prior note only'],
                 ['After recovery', 'New, separately authorized command', f'{pressure["recovered_rows"]} notes after another boot']])
             + '<p>On a native failure, stop answering from memory. Even another lookup was blocked. '
               'The next guest removed only its own pressure file before opening the database. The '
               'uncertain reference was absent after restart. No automatic retry followed, and the '
               'recovery command used a fresh reference. The reserve is a warning threshold, not a '
               'reservation or a test of opening a still-full disk.</p>')
    proof = panels('receipt-proof', [
        ('Native retry', native(table, data['direct'])), ('One owner', races), ('Access & limits', access),
        ('Cold recovery', recovery), ('Full disk', space), ('Cost', costs(table, data['paired'])),
    ])
    replay = ('<details><summary>Reproduce the receipt experiment</summary>'
              '<p>Linux x86-64 with KVM access, a kernel with built-in virtio block, PCI, serial, '
              'ext4, devtmpfs, tmpfs and initramfs support, Python 3.9+, Rust 2024/Cargo, glibc, '
              'OpenSSL 3+ CLI and development library, static BusyBox, QEMU/SeaBIOS, cpio, GNU '
              'coreutils and mke2fs. The builder checks the pinned DefraDB.rs v0.20.0 lean shared '
              'library hash and uses the workbench lockfile. Use a fresh staging path on ext4. '
              'Never run the guest init directly.</p><p>' + escape(' · '.join(data[k] for k in ('qemu', 'openssl', 'rust')))
              + '</p><pre><code>' + escape(REPLAY) + '</code></pre>'
              '<p>The prior appliance supplies two vCPUs, 640 MiB RAM, a cache=none raw image and '
              'serial-only control with no NIC or host shares. Each scenario disposes of its own '
              'disks and keys. Output excludes keys, signatures, grants, receipt IDs and local paths.</p></details>')
    return ('<p><strong>Do not retry a native conflict blindly.</strong> Two transactions read the '
            'same revision. One lost. Retrying with the same reference and text but a timestamp '
            'one millisecond different left two notes. A single Rust owner kept each race to one effect.</p>'
            + distribution(totals) + proof + replay
            + '<p><strong>Decision:</strong> keep one recipient in charge of the note and its receipt. '
              'On uncertainty, check or reconcile rather than send again. Protect the witness separately '
              'and stop before eviction. None of this makes an external PTY write, tool or email '
              'exactly once. Keep the journal off the terminal loop.</p>')
