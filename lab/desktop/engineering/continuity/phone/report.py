"""The phone journey and transport measurements have different endpoints."""

from html import escape
from ...report import panels, read


REPLAY = '''# Repository root. W = existing private workbench build. Keep the kit exports.
p=lab/desktop/engineering/continuity/phone
export Q=/usr  # prefix with bin/qemu-system-x86_64, lib and share/qemu
export V=$(mktemp -d)/seat  # short executable path; use the same V in both shells
printf 'Share this path between terminals: %s\\n' "$V"
bash "$p/stage.sh" "$V" && bash "$p/android.sh"

# Terminal 2, after “Android seat ready”. Set V, p, W and the workbench exports.
bash "$p/run.sh" "$W" "$V" "$V/out"
cat "$V/out/results.json"
printf 'quit\\n' | socat - UNIX-CONNECT:"$V/monitor"'''


def chapter(table, figure, bullets):
    data = read('continuity/phone')
    steps = [
        ('Type', 'typing', 'Local draft', 'Android’s keyboard entered Map through three taps. No remote keystrokes and no writer reservation. The host approved one note, not control of a shell.'),
        ('Resize', 'landscape', 'Same text, less height', 'Android changed from 720 × 1440 to 1440 × 720. The composer retained all three letters. This changes the virtual display size, not a physical orientation sensor.'),
        ('Review', 'review', 'Read the target before sending', 'Back in portrait, the first tap opens a review. The note remains local. Only the second tap can submit to Home / Ridgeline / P1.'),
        ('Return', 'returned', 'Leave the app mid-review', 'Open Android Settings and go back. The draft survives, but the page is a reader. Review is disabled until a fresh approval and refresh. This does not depend on the host receiving a leave message.'),
        ('Takeover', 'changed', 'Another writer got there first', 'The desktop took control after review. The old approval cannot take it back. The host file stayed empty. Parking and recovering the tab next returned a reader, not a renewed approval.'),
        ('Lost reply', 'lost', 'Do not send again', 'After a new approval the consumer recorded Map. The host deliberately closed the connection before returning success. The client preserves the note and offers a receipt check instead of another send.'),
        ('Receipt', 'confirmed', 'Ask what happened', 'Kill and replace the Rust coordinator, then check the original ID over a new connection. One Map record was present. Only now did the page clear the submitted draft.'),
        ('Revoke', 'revoked', 'Removal beats review', 'The gateway rejected the next send after access was removed. This page discarded the local test note on that reply. This does not remotely erase an offline phone, a browser cache or keyboard history.'),
    ]
    gallery = panels('android-note', [
        (label, '<div class="journey' + (' wide' if key == 'landscape' else '') + '">'
         + figure('engineering/continuity/phone/images/' + key + '.webp', f'Android 9 · {data[key][0]} × {data[key][1]} · {label}')
         + f'<div><small>{n:02} / 08</small><h3>{title}</h3><p>{detail}</p></div></div>')
        for n, (label, key, title, detail) in enumerate(steps, 1)
    ])
    latency = table(['Added RTT', 'New connection', 'Warm median', 'Warm range · 5 reads'], [
        [f'{s["added_ms"]} ms', f'{s["cold_ms"]} ms', f'{s["median"]} ms', f'{min(s["warm_ms"])}–{max(s["warm_ms"])} ms']
        for s in data['timing']
    ])
    checks = bullets([
        'The first design reserved a writer during approval. Backgrounding the app left it held even though the screen said Reader. Now an offer remembers the idle writer generation, workspace revision and a short deadline. No input grant exists during editing. Leave is best effort; a 60-second offer can outlive the page.',
        'Send consumes the offer, checks the revision and process, then requests the observed generation from the keeper. A takeover followed by release still increments that generation. The expired offer, interrupted offer and old ID alongside a new offer all failed in direct protocol tests.',
        'Only the fixture owns the private control socket. A dedicated Bash loop reads ID and hex-encoded text as data into a private file. No arbitrary terminal is targeted. The writer connection closes after the write. A partial or uncertain write is not replayed.',
        'A repeated ID with identical bytes returned the existing receipt. Different content under that ID was denied. A second, separately approved Unicode and multiline record was verified byte for byte via the protocol, not typed on Android.',
        'These two complete lines survived coordinator replacement within one run. The relay, file, keeper and consumer stayed alive. This is not a power-loss, gateway restart or distributed exactly-once proof. For production use typed operations with durable, recipient-owned receipts. Do not generalize a note receipt to arbitrary PTY input.',
    ])
    return f'''<p><strong>What would you tap after the connection drops?</strong> Follow one note from an Android keyboard to a home machine. Each image is a captured state of the running experiment, not a reconstruction. ADB supplied taps; Android rendered the keyboard, browser and app switch.</p>
{gallery}
<h3>Approval is not a keyboard lease</h3>
<p>The gateway recorded {sum(e['op'] == 'leave' for e in data['events'])} leave requests. The mobile page can disappear without notifying the host. Releasing on blur alone cannot protect a shared terminal.</p>
{checks}
<p>Same Bash process throughout. The grid stayed at <code>{escape(data['grid'])}</code>. The size grant generations at start, park, coordinator replacement and finish were <code>{' → '.join(map(str, data['size_generations']))}</code>. Parking deliberately invalidates both roles even when nobody holds them. Check the boundaries separately rather than expecting one generation forever.</p>
<h3>What waiting actually cost</h3>
{latency}
<p>Linux netem delayed loopback traffic in both directions. Each row starts with a fresh TCP and mutual TLS 1.3 connection followed by five status requests on that connection. Times cover the Python relay’s call to the host and back, not Android rendering, radio latency or typing. The interactive journey then used 90 ms added RTT. The gateway closes idle channels after six seconds; after a long pause the relay now starts a fresh connection before requesting anything. It never automatically resubmits a failed send.</p>
<details><summary>Device, trust boundary and replay</summary>
<p>Android-x86 {escape(data['android'])} live image in QEMU/KVM, Lightning browser, active WebView <code>{escape(data['webview'])}</code>, keyboard <code>{escape(data['ime'])}</code>. No physical phone was attached. No Android SDK or personal accounts. This old test image must stay isolated. Use only disposable data. No evidence here for a modern phone, iOS, accessibility speech, actual touch ergonomics, device suspend, carrier handoff or battery use.</p>
<p>Android loopback HTTP → private ADB reverse → Unix socket → lab relay → mutual TLS → host. The relay, not the phone, holds the certificate. Other apps in the same guest are not separately authenticated. The access removal test is an application decision, not certificate revocation. The backend starts with only loopback, the VM is in a separate restricted network namespace and the bridge never uses the host’s normal ADB server.</p>
<p>Linux x86-64 with KVM, QEMU VGA, user networking and firmware, unprivileged namespaces, iproute2 with netem, util-linux, socat, curl, bsdtar, OpenSSL 3, a recent Arch userspace and Python 3.14 with Pillow/WebP. Stage downloads with SHA-256 pins; use a fresh disposable directory. The on-screen taps are specific to this image, locale, keyboard and 300 dpi. See the <a href="https://www.android-x86.org/releases/releasenote-9-0-r2.html">image release</a> and <a href="https://f-droid.org/packages/acr.browser.lightning/">browser package</a>.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>'''
