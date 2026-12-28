from html import escape
import json
from pathlib import Path
from statistics import median
from ...report import read, panels


REPLAY = '''# From the checkout root. Linux x86-64, unprivileged. Use a fresh path on ext4.
set -eu
export Q=/usr  # prefix of QEMU, SeaBIOS and static BusyBox
export PATH="$Q/bin:$PATH"
export GUEST_KERNEL=/usr/lib/modules/$(uname -r)/vmlinuz
# Export DEFRA_KIT as for the native workbench.
s=$(mktemp -d)
export IMAGE=$s/image
p=lab/desktop/engineering/resumption/receipt
bash "$p/build.sh" "$IMAGE"
python3 -B "$p/trial.py" "$s/first"
python3 -B "$p/trial.py" "$s/second" & a=$!
python3 -B "$p/trial.py" "$s/third" & b=$!
wait "$a"; wait "$b"'''


def runs():
    return [read('resumption/receipt')] + [json.loads((Path(__file__).parent / f'repeat{i}.json').read_text()) for i in (2,3)]


def chapter(table,figure,bullets):
    data=runs()
    phases=[('before','Before storage'),('staged','Temporary file synced'),('visible','Published before extra fence'),('durable','After fence, before reply'),('ack','After success reply')]
    names = [('file', 'Linked file'),('defra','DefraDB.rs')]
    def survived(key,phase):
        tests=[c for run in data for c in run[key]['cuts'] if c['boundary']==phase]
        return f'{sum(c["result"]=="saved" for c in tests)} / {len(tests)}' if tests else 'No temporary file'
    outcomes=table(['Power cut', 'Linked file · saved', 'DefraDB.rs · saved'], [
        [label,*(survived(k,phase) for k,_ in names)] for phase,label in phases])
    def ms(value):return f'{value/1000:.2f} ms'
    def timings(k):
        pairs=[v for run in data for v in run[k]['writes_us']]
        return [str(len(pairs)),ms(median(v[0] for v in pairs)),ms(median(v[1] for v in pairs)),ms(max(v[1] for v in pairs))]
    summary=table(['Store','Writes','Published · median','Fenced · median','Fenced · max'],[[label,*timings(k)] for k,label in names])
    details=panels('receipt-tests',[
        ('Storage', '<p><strong>One object is both the effect and its receipt.</strong> A record contains the target, device, operation ID, exact bytes and sequence. No second table of “completed” flags can get ahead of the effect. This only works here because the note is the effect. A PTY, email or agent tool needs cooperation from its own recipient.</p>'
        '<p><strong>Linked file:</strong> sync a new private file, hard-link it under the ID without replacement, unlink the temporary name and sync the directory. A staged file is not a published record. Never truncate a leftover temporary link: it might also name a committed note.</p>'
        '<p><strong>DefraDB.rs:</strong> use the pinned v0.20.0 workbench adapter against a separate, disposable catalog, not the layout database. Replace a bounded list and its revision in one transaction, then call <code>syncfs</code> on the dedicated guest volume. This is an experimental extra barrier, not a recommendation to flush a shared workstation disk. Native commit can already perform sync work. A successful crash sample cannot establish a universal durability guarantee.</p>'),
        ('Authority',bullets([
            'A trusted controller supplies device and target. The Rust process serializes submissions. An offer binds the current sequence, device, target, a proof and a monotonic deadline. It lives only in RAM. The host suggests a fresh random operation ID per editor, separate from the shared one-use permission. The ID alone cannot authorize anything.',
            'Two devices receive offers for the same revision. The first valid send invalidates the second. Try a wrong target, other device, bad proof, expired offer, withdrawal, empty note and 642-byte UTF-8 input. None appends a note.',
            'After every cold boot both devices are readers. A second device cannot look up the first device’s receipt. The same device repeating a saved ID and content gets the old sequence; different bytes conflict. An unresolved ID has no replay authority.',
            'A separate 4 KiB tmpfs was filled. The file path hit ENOSPC, returned unknown and stopped rather than answering from memory. This is not a disk-full test of DefraDB.rs or ext4.'])),
        ('Costs',summary+'<p>Guest clock from entry into append through publication or the additional persistence barrier. First eight writes per fresh store, including the first insert. The second and third runs shared the host. No networking or user input in these times. The document rewrites a small list capped at 32 notes. Do not extrapolate to an unbounded journal, a shared store or storage on another machine.</p>'),
        ('Replay','<p>'+escape(data[0]['qemu'])+', KVM, static BusyBox, cpio, glibc, mke2fs, Rust 2024, Python 3 and a kernel with virtio block, PCI, ext4, devtmpfs, tmpfs, serial and initramfs built in. Never run the guest init directly. Each mode creates a new regular 192 MiB raw disk with cache=none, no host shares and no virtual NIC. Only the serial controller crosses the boundary. Reuse neither the disk nor its directory for a second run.</p><pre><code>'+escape(REPLAY)+'</code></pre>')])
    return ('<p>Start with eight confirmed notes. Pause the recipient at a named boundary, kill QEMU without shutdown, discard RAM and boot from the same ext4 disk. Query the original operation before doing anything else. A separate audit compares the entire earlier prefix and any new record byte for byte.</p>'
        +outcomes+'<p>Each fraction is the number of matching receipts after a cold boot. “Published” means the hard link exists or the DefraDB transaction returned. The linked file appeared to exist but lost its directory entry in all three unfenced cuts. An unknown result is not a safe invitation to replay.</p>'+details+
        '<p><strong>Recommendation:</strong> keep DefraDB.rs in the next recipient prototype. Test a per-operation schema, retention and backup rollback before committing to a store. This experiment killed a guest, not the physical host, disk controller or power supply. The kernel, filesystem and synthetic note service are real; the device authority is a lab fixture.</p>')
