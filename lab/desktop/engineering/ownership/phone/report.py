from html import escape
import json
from pathlib import Path
from statistics import median
from ...report import panels, read

HERE = Path(__file__).parent


def measurements():
    data = read("ownership/phone")
    for source in ("browsers", "direct", "cadence"):
        data[source] = json.loads((HERE / (source + ".json")).read_text())
    return data


REPLAY = '''# From Gentrix. Export the QEMU, kernel and native workbench paths as in After a restart.
# Both tests need a private, executable scratch path and a fresh Rust appliance image.
lab=lab/desktop/engineering
s=$(mktemp -d)
export IMAGE=$s/image
bash "$lab/resumption/receipt/build.sh" "$IMAGE"
# Terminal 1, virtual seat only. Staging fetches hash-pinned dependencies.
export V=$s/seat
printf 'Share these with terminal 2: V=%s IMAGE=%s\\n' "$V" "$IMAGE"
bash "$lab/continuity/phone/stage.sh" "$V" && bash "$lab/continuity/phone/android.sh"
# Terminal 2 after Android seat ready. Set V and IMAGE as printed above.
lab=lab/desktop/engineering
bash "$lab/ownership/phone/run.sh" android "$V/observed"
bash "$lab/ownership/phone/run.sh" cadence "$V/cadence"
printf 'quit\\n' | socat - UNIX-CONNECT:"$V/monitor"
# Separate browser path: use a private venv with Playwright 1.66.1 and Pillow.
# Set PHONE_PYTHON to its absolute python and PLAYWRIGHT_BROWSERS_PATH to its cache.
"$PHONE_PYTHON" -m playwright install chromium --only-shell
"$PHONE_PYTHON" -m playwright install firefox webkit
bash "$lab/ownership/phone/run.sh" browsers "$IMAGE/observed"
bash "$lab/ownership/phone/run.sh" direct "$IMAGE/direct.json"'''


def chapter(table, figure, bullets):
    data = measurements()
    linux = data["browsers"]
    sample = data["sample"]
    screens = [
        (
            "Review",
            "ready",
            "The phone has a draft",
            "Taps on the guest’s on-screen keyboard enter Map. Review is local. No note has gone to the machine.",
        ),
        (
            "Switch apps",
            "private",
            "Cover the unsent text",
            "Switch to Android Settings, then come back. Neither the typed word nor the Send action appears in the inspected UI tree. Show draft is a local choice, not permission to send.",
        ),
        (
            "Wake",
            "wake",
            "Wake from display off",
            "The guest reported its display off. After waking, "
            + (
                "the draft remained covered."
                if data["covered_on_wake"]
                else "the word was visible. Web lifecycle events were insufficient."
            )
            + " This is not a secure device unlock test.",
        ),
        (
            "Recheck",
            "paused",
            "Permission is separate",
            "The draft remains in RAM. Review is disabled until the client refreshes its authority. The gateway has still received only the initial status query.",
        ),
        (
            "Save",
            "saved",
            "Time the response",
            f"Hold the response for {data['added_ms']} ms after the receiver writes. The click-to-confirmation interval was {sample['reply']} ms. This is the first record on the recipient’s private disk.",
        ),
        (
            "Interrupt",
            "pending",
            "Commit, then leave",
            "Append an s with Android key events. Save Maps. Before the relay returns the successful reply, switch to Settings. Return with only a pending reference. Never infer failure from the interruption.",
        ),
        (
            "Disconnect",
            "gap",
            "A lookup fails",
            "Reject the request at the relay. The unresolved reference survives. No second Send appears. Force-stop Lightning, restore the relay and launch a different browser process.",
        ),
        (
            "Reopen",
            "back",
            "Read, don’t repeat",
            "Ask for the original operation. It is note 2. The audit reads exactly Map and Maps, in order, from the recipient. Two sends, two effects.",
        ),
    ]
    gallery = panels(
        "handset-proof",
        [
            (
                label,
                '<div class="handset">'
                + figure(
                    f"engineering/ownership/phone/images/{key}.webp",
                    f"Android-x86 · {label}",
                )
                + f"<div><small>{i:02} / 08</small><h3>{title}</h3><p>{body}</p></div></div>",
            )
            for i, (label, key, title, body) in enumerate(screens, 1)
        ],
    )
    rows = []
    for browser, trial in linux["browsers"].items():
        visits = trial["trials"]
        rows.append(
            [
                f"{browser.title()} {trial['version']}",
                f"{median(r['frames'][0] for r in visits):g}",
                *[
                    " / ".join(
                        str(r["reply"]) for r in visits if r["added_ms"] == delay
                    )
                    for delay in (0, 220, 600)
                ],
            ]
        )
    host = table(
        ["Linux engine", "Edit · median", "Reply +0", "Reply +220", "Reply +600"], rows
    )
    events = table(
        ["Operation", "At gateway", "Link"],
        [[e["op"], e["result"], e["tls"]] for e in data["events"]],
    )
    enrolled = table(
        ["Direct path", "Gateway result", "Same ID as interrupted send?"],
        [
            [e["op"], e["result"], str(e.get("same_as_interruption", "—"))]
            for e in data["direct"]["events"]
        ],
    )
    cadence = table(
        [
            "Guest",
            "Added",
            "Host service",
            "Review → Send",
            "Target clock",
            "Send → saved",
        ],
        [
            [
                r["condition"],
                r["added_ms"],
                r["service_ms"],
                r["review_ms"],
                r["target_ms"],
                r["reply"],
            ]
            for r in data["cadence"]["runs"]
        ],
    )
    gates = bullets(
        [
            "No handset was visible over USB; idevice_id could not retrieve the device list. Neither an iPhone nor physical Android was qualified. No result here establishes iOS Safari behavior, secure lock privacy, speech quality or battery impact.",
            "On consenting test phones, use the local exercise below, then repeat on an enrolled private client with disposable notes. Check TalkBack and VoiceOver speech, external keyboard focus, composition, dictation, large text and rotation. Verify task-switcher snapshots independently of the returned page.",
            "Interrupt before send, after host acceptance and during receipt lookup. Test screen lock, memory eviction, low power, Wi-Fi to cellular and back, airplane mode and revoked enrollment. Check the host effect count and the pending reference after every cut. A missing record is not permission to send again.",
            "Keep physical input-to-presentation, host confirmation, reconnect time and power measurements separate. Test multiple device generations. Do not combine virtual samples with hardware percentiles.",
        ]
    )
    return f"""<p><strong>Keep text local until the user sends it.</strong> The interface should respond while the remote machine is slow. After an interruption, distinguish a local draft from a submitted action before showing any button that can change the workspace.</p>
{gallery}
<h3>How long did each side take?</h3>
<p>Android input event to second animation callback: {", ".join(map(str, sample["frames"]))} ms. The first reply took {sample["reply"]} ms including the imposed hold. A callback is a scheduling marker, not proof that a pixel reached a human eye.</p>
<details><summary>Investigate the wait · four more Android sends</summary>
<p>Use a fresh sender and disk. Send the same short text four times as four independent actions. Check the record count each time. The third follows display-off and wake. The wait is applied at the relay only after a successful write.</p>
{cadence}
<p><strong>A misleading timer.</strong> The first instrument listened on the button and read its label. On this older WebView the same button had already changed from Review to Send during the Review tap. The target clock included the time the automation spent inspecting the review screen. In all four trials it matched the sum of both phases to within a millisecond. On all 18 Linux engine trials the target and Send readings agreed to within a millisecond instead. The corrected clock uses the ancestor’s capture phase, before the button updates. Bind production telemetry to explicit action IDs, not labels.</p>
<p>Milliseconds. Host service times a fresh TLS connection from relay to gateway, the Rust operation, storage barrier and return to relay on the host clock. Send → saved is the interval on the Android clock. No synchronized clocks or inference of one-way network latency.</p></details>
<h3>Three independent browser engines</h3>
{host}
<p>Milliseconds. Each engine ran six edits in the order 0, 220, 600, 600, 220, 0 ms of <strong>added wait after persistence</strong>. We show both confirmation samples for each delay, not a ranking. These are taps and a single Unicode insertion per run on headless Linux, not physical keyboards or mobile operating systems. The application sent no request while editing or reviewing. The timer starts at the input event for local work and at the confirmed Send click for the remote response. It ends at the second frame callback or the saved-status DOM change, respectively.</p>
<p><strong>Every engine:</strong> rotate and resize through 320 × 568, 740 × 360 and 390 × 844 with a combining accent, CJK character and emoji in review. Check width and compare the exact saved string. Withdraw the next permission after review; the refusal leaves a draft and no effect. Approve another note, close its page with the reply held, and confirm from a new page in the same browser context. Independent reads found {linux["notes"]} entries: 18 timed notes and three recoveries. A page replacement is not a browser process restart.</p>
<details><summary>Observed events, failure boundaries and replay</summary>{events}
<p>The intentionally failed receipt check stops at the relay, so it does not appear in this gateway trace. The guest ran Android {escape(data["android"])}, {escape(data["webview"])} and {escape(data["ime"])}. The three Linux engines shared one recipient; Android had its own. Each Rust recipient ran inside a networkless Linux VM backed by the earlier bounded DefraDB.rs catalog, not the new per-operation journal. The browser reaches an isolated loopback relay; that relay holds the disposable TLS identity. This tests neither radio transitions nor a hardware-backed key. The bridge never forwards arbitrary shell input.</p>
<p>The page covers nonempty drafts on blur, page hide or a visibility transition. This is not encryption. A rapid sleep trial with only document visibility and page hide left text visible after wake. The measured run also waited for confirmed display-off. Those two changes cannot isolate one cause. Native clients need an OS-level privacy cover as well as the application’s return policy. A stale reply must not clear a different editor.</p>
<p>Use the earlier Linux/KVM recipe with user namespaces, a short scratch path, Python 3.14, Pillow, a matching DefraDB.rs kit and the private Android image. Never point the isolated driver at personal hardware. For headless WebKit use the supported Playwright runtime libraries. This host staged Ubuntu 24.04 WPE libraries under a private <code>WK_DEPS</code> directory; omit it on a supported host. The runs write separate results; the timing and browser editions are archived as cadence.json and browsers.json.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>
<h3>What changes with a device certificate?</h3>
<p>The third path skips the relay. We drove the physical-test operator with a disposable Chromium client certificate. Withdraw after review; try the original submission; verify zero notes. Allow one new action, then accept a second and kill the entire application VM before its reply. Restart that VM without restarting the gateway. Check its receipt. Remove enrollment after reviewing a third note. The final count stays at two, and a fresh page request is refused. The client certificate here belongs to an automated Linux browser, not a phone.</p>
<details><summary>Direct TLS 1.3 log · interrupted request and revocation</summary>{enrolled}
<p>The additional offline send carried the same operation ID. The gateway saw two arrivals around the interruption, not two durable effects. Check the receipt rather than granting another write.</p></details>
<h3>Hardware still required</h3>{gates}<p><a href="#field">Open the offline phone exercise ↓</a></p>"""
