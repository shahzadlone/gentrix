from html import escape
import json
from pathlib import Path
from ...report import panels, read


REPLAY = '''# Use the receipt chapter's IMAGE, Q and GUEST_KERNEL. Keep the workbench kit exports.
c=lab/desktop/engineering/continuity/phone
p=lab/desktop/engineering/resumption/phone
export V=$(mktemp -d)/seat
printf 'Use this V in the other terminal: %s\\n' "$V"
bash "$c/stage.sh" "$V" && bash "$c/android.sh"
# Terminal 2, after Android seat ready. Use the same V, IMAGE, Q, p and GHOSTTY_PREFIX.
bash "$p/run.sh" "$V/out"
cat "$V/out/results.json"
printf 'quit\\n' | socat - UNIX-CONNECT:"$V/monitor"
# Separate Chromium test. PHONE_PYTHON and PLAYWRIGHT_BROWSERS_PATH as in Joined workspace.
bash "$p/run.sh" "$IMAGE/windows.json" --windows'''


def windows():
    return json.loads(Path(__file__).with_name('windows.json').read_text())


def chapter(table, figure, bullets):
    a = read('resumption/phone')
    w = windows()
    stages = [
        ('Type','draft','Start on Android','Three taps on LatinIME enter Map. The remote service has approved one note. No terminal input or shell ownership is involved.'),
        ('Review','review','Choose the destination','The target is Home / Ridgeline / Trail review. Confirming records the operation ID on this browser before transmission. It does not save the note or send permission to local storage.'),
        ('Lost reply','lost','Stop the entire recipient','The Linux VM completed the storage barrier and paused before answering. Kill the VM, abandon the response and show a receipt check. No second Send button.'),
        ('Reopen','return','Replace the phone app too','Force-stop the Android browser. Remove and recreate the bridge, gateway and TLS connections. A new browser process on the same Android VM recognizes the reference. There is no draft in the reopened page.'),
        ('Offline','offline','Check too early','The app is back before the host. Checking cannot turn an unreachable host into success or failure. The original reference stays available.'),
        ('Confirmed','confirmed','One note on disk','Boot Linux from the same scratch ext4 disk. A second certificate cannot retrieve the receipt. The original identity gets sequence 1. Audit the recipient directly: exactly one record, matching target, device, ID and text.'),
        ('Read only','reader','Reopen once more','After confirmation the reference is gone. A new browser process opens as a reader, without the previous permission or a new request to write.'),
        ('Revoked','revoked','Remove access','Remove the test identity at the gateway. Refresh cannot obtain another offer. This is an online access check, not remote erasure.'),
    ]
    gallery = panels('two-guests',[(label,
        '<div class="handset">' + figure(f'engineering/resumption/phone/images/{key}.webp',f'Android 9 · {label} · real guest screen')
        + f'<div><small>{i:02} / 08</small><h3>{title}</h3><p>{description}</p></div></div>')
        for i,(label,key,title,description) in enumerate(stages,1)])
    challenge = table(['Chromium control','What happened'],[
        ['Local storage disabled','Send stayed disabled. No operation request left the page.'],
        ['One permission, two separate browser profiles','North saved. The stale submission South was denied and stayed in its editor.'],
        ['Two tabs sharing a profile','East was saved just before the host stopped. The other tab checked its receipt without losing West. The sender checked independently before clearing East.'],
        ['Interrupted submission',f'One Playwright-observed send, {w["interrupted_arrivals"]} arrival(s) at the gateway with that same ID. One East record.'],
    ])
    gate = bullets([
        'On a dedicated enrolled Android and iPhone, compare virtual and external keyboards, composition and dictation. With TalkBack and VoiceOver, check that the destination, pending outcome and receipt are announced once. Verify one local draft and zero remote keystrokes before Send.',
        'Repeat before send, after commit and during confirmation: lock, switch apps, evict the process, then move Wi-Fi to cellular and back. Record local interaction latency separately from network confirmation, power use and reconnection. A late response must not clear an unrelated draft.',
        'Verify revocation on a warm connection and sign-out on shared devices. Lose the device key, clear site data and restore a stale backup. Show an unresolved outcome with a host-side way to inspect it. Never restore a permission from a pending ID.',
        'This study found no attached USB handset. These tests require a physical device and an approved private transport. Never expose this test bridge to the public network or run the disposable VM driver against a personal phone.',
    ])
    return f'''<p><strong>Only a reference crosses the app restart.</strong> Follow the same eight-character prefix through three screens. Each picture is an Android-x86 capture. The full operation ID is separate from the one-use proof. Restoring a page cannot spend the old permission.</p>
{gallery}
<h3>Can another tab erase my work?</h3>
{challenge}
<p>Chromium {escape(w['chromium'])} in a separate Linux trial, with touch emulation and Playwright client certificates. The two profiles share a lab identity, not storage. A fresh ID per editor separates permission to act from evidence of a particular submission. Shared storage signals an outstanding ID; deleting it does not count as success. The gateway log counts received messages, not user taps. No assertion about which network layer repeats a request.</p>
<h3>Where trust actually ends</h3>
<p>The Android VM ran Lightning with a software keyboard. ADB drove taps and force-stop. Local HTTP on Android passed through a private reverse bridge to a disposable relay. Only relay → gateway used mutual TLS 1.3. The trusted controller passed its certificate identity over a private serial connection to the Rust process in a second VM. No physical radio or end-device enrollment. The gateway and bridge were recreated in the test process, not on independent machines. Test certificates stayed available. Neither the Android OS nor the physical host rebooted.</p>
<p>Local storage may be cleared or unavailable. This one-outstanding-note prototype has no offline outbox, draft backup or resolution for a permanently missing record. It proves the saved-but-unacknowledged path. Production needs a protected per-account journal, identity-bound recovery and a separate way to inspect unresolved effects before starting over.</p>
<details><summary>Physical-device qualification · still open</summary>{gate}</details>
<details><summary>Ordered gateway events and replay</summary>
{table(['Android path','Observed outcome','Relay link'],[[e['op'],e['result'],e['tls']] for e in a['events']])}
<p>The unknown receipt is a deliberate query with the other certificate, not the original device. Use the Android 9 x86-64 kit and dependencies from Session continuity, including QEMU/KVM, software VGA, restricted user networking and the isolated ADB socket. Staging downloads the pinned live image, APK and native bridge packages. Use only the disposable VM: the test clears the test browser before typing. All captures are 720 × 1440. The separate Chromium run needs no mobile VM.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>'''
