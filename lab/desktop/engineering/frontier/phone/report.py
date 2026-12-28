"""Evidence from the disposable authenticated reader, not from a physical handset."""

from html import escape
from statistics import median

from ...report import cards, panels, read


def chapter(table, figure, bullets):
    d = read("frontier/phone")
    stats = d["samples"]
    labels = {
        "default": "Two writes · defaults",
        "nodelay": "Two writes · TCP_NODELAY",
        "batched": "Buffered · flush once",
    }
    events = d["events"][d["benchmark_posts"] :]
    reads = [e for e in events if e["op"] == "read"]
    accepted = [e for e in reads if e["result"] == "ok"]
    denied = next(e for e in reads if e["result"] == "revoked")
    dropped = next(e for e in reads if e["result"] == "discarded")
    assert len(accepted) == 2 and len(events) == d["browser_posts"] + d["extra_reads"]
    assert {e["tls"] for e in d["events"]} == {"TLSv1.3"}
    assert d["no_certificate"] == "TLSV13_ALERT_CERTIFICATE_REQUIRED"

    def shot(name, caption):
        return figure("engineering/frontier/phone/images/" + name + ".png", caption)

    def row(name):
        values = stats[name]
        return (
            [labels[name]]
            + [f"{median(values[k]):.1f} ms" for k in ("fresh", "reuse")]
            + [f"{min(values['reuse']):.1f}–{max(values['reuse']):.1f} ms"]
        )

    return (
        "<p>A browser tab is not a device, and a device is not a grant. Two separate Chromium contexts used different client certificates. The smaller one had two pages open on the same approval. The host was a real Rust workbench with a live shell and a temporary catalog.</p>"
        + cards(
            [
                (
                    "Browser calls",
                    str(d["browser_posts"]),
                    "Three pages across two enrolled identities. Excludes the separate timing control.",
                    False,
                ),
                (
                    "Host requests",
                    str(len(events)),
                    "Counted at the TLS endpoint. A transport can send more requests than the page made.",
                    True,
                ),
                (
                    "Visible deliveries",
                    str(len(accepted)),
                    "One row per identity. No terminal writer or screen stream.",
                    False,
                ),
            ]
        )
        + panels(
            "phone-cases",
            [
                (
                    "1 · Offer",
                    '<div class="devices">'
                    + shot(
                        "offered",
                        "An offer for Maple Pass belonged to the 390 × 760 client. The other identity saw no approval.",
                    )
                    + shot(
                        "lost",
                        f"The host spent the next approval and discarded {dropped['bytes']} bytes before sending headers. No data appeared on the phone.",
                    )
                    + "</div>",
                ),
                (
                    "2 · Reapprove",
                    '<div class="devices">'
                    + shot(
                        "delivered",
                        "A fresh approval for Cascade Pass survived the second tab trying its already-used ticket.",
                    )
                    + shot(
                        "revoked",
                        "The host removed the first device while a read was available. Its next tap cleared the selection and required pairing again.",
                    )
                    + "</div>",
                ),
                (
                    "3 · Other device",
                    shot(
                        "second",
                        "A separate approval still worked on the 768 × 720 client. A coordinator restart then cleared the next, unused grant. Parking hid the pane and recovery did not resurrect that grant.",
                    ),
                ),
            ],
        )
        + "<h3>A second request is not a second decision</h3>"
        + f"<p>After the cut on connection {dropped['channel']}, the page reported “{escape(d['lost_status'])}” We saw <strong>{d['extra_reads']} extra read request(s)</strong> beyond the explicit taps. The browser trace and the gateway cannot isolate Chromium from the Playwright certificate proxy. Treat delivery as uncertain at this boundary. Do not promise that a POST is sent exactly once.</p>"
        + table(
            [
                "TLS connection",
                "Recognized client",
                "Host outcome",
                "What reached the client",
            ],
            [
                (
                    e["channel"],
                    e["device"] or "Revoked",
                    e["result"],
                    f"{e['bytes']} B JSON" if e["result"] == "ok" else "No row",
                )
                for e in reads
            ],
        )
        + "<p>Connection "
        + str(denied["channel"])
        + " was checked against current enrollment on the request itself. Only the gateway chooses the named Rust recipient, derived from the verified client certificate. The reader cannot name a recipient. The Rust inspector still checks selection, current revision, file pin, permission and expiry. A one-use opaque ticket distinguishes successive approvals even if the file, row and revision are identical. The gateway remembers the last spent ticket per identity, not the data. Older tickets that no longer match are refused as stale.</p>"
        + "<p>These receipts are in memory, not a durable delivery ledger. Access that has already reached a device cannot be recalled. The gateway serializes authorization with dispatch in this bounded trial. It is not a public service, pairing product, or a test of parallel tenant capacity.</p>"
        + "<h3>Why the same small reply took different times</h3>"
        + table(
            ["Server policy", "New TCP + TLS", "Reused channel", "Warm range"],
            [row(k) for k in labels],
        )
        + "<p>Six rotating rounds per policy. A direct Python HTTPS client asked for the same two-pane list twice per connection. The server checked the connection numbers. Timings include request, complete JSON and decoding. Linux added 25 ms in each direction over a private virtual Ethernet pair. These are request times, not phone frame or tap latency. Browser timings are in the JSON separately.</p>"
        + "<p><strong>Recommendation:</strong> reuse a verified connection and avoid making a small action wait behind separate header and body writes. TCP_NODELAY helped new connections here; buffering matched it on a warm connection. Neither result predicts radio latency or a different transport. Recheck the grant for every action regardless of connection reuse.</p>"
        + "<details><summary>Isolation, authentication and exact replay</summary>"
        + f"<p>{escape(d['linux'])} · {escape(d['tls'])} · Chromium {escape(d['browser'])} · Playwright {escape(d['playwright'])}. The private test root issues an IP-bound host certificate and two client certificates. The driver deletes its signing key before bringing up the network. A request without a client certificate failed at TLS. The Playwright driver uses its certificate proxy and a private trust root. Chromium sandboxing stays enabled.</p>"
        + "<p>Use the native workbench and staged Playwright environment in the replay guide. Requires OpenSSL 3, util-linux, iproute2, veth and netem. Use short local paths, an unprivileged user, a fresh output directory and assertions enabled.</p>"
        + '<pre><code>bash lab/desktop/engineering/frontier/phone/run.sh "$W" "$W" "$W/paired"</code></pre>'
        + "<p>Both processes run without effective capabilities inside different network namespaces. They share a kernel, filesystem and test operator; this does not prove endpoint isolation. The operator socket only sequences fixture actions. Actual reader traffic crosses the link. No workstation interface is published. Only the JSON and synthetic PNGs are archived.</p></details>"
        + "<p>The plain loopback reader’s 700 ms deadline expired on a cold reconnect during a preliminary run. The authenticated client allows three seconds per request. This is a lab budget, not a retry policy or a latency target.</p>"
        + "<details><summary>Physical phone · not run · acceptance protocol</summary>"
        + "<p>The field operator was exercised with a sandboxed browser on the same computer, not on USB or a carrier network. In an isolated test profile use a dedicated trusted lab CA. Supply its root.pem, a host.pem and host.key for 127.0.0.1, and the public phone.pem matching the handset’s client certificate. Keep the handset key on the device. The field operator never binds a LAN port.</p>"
        + '<pre><code>F=lab/desktop/engineering/frontier/phone\npython3 -B "$F/field.py" "$W" "$W" "$LAB_CERTS" "$W/field.json"\n# On a separate console with one authorized Android test device:\nadb reverse tcp:$PORT tcp:$PORT\n# Visit the printed HTTPS loopback URL on that device.\n# After the test:\nadb reverse --remove tcp:$PORT</code></pre>'
        + "<p>Set PORT to the printed number. Enter 1–5 to approve a synthetic row for 30 seconds. Refresh on the phone and choose Read row. Use drop before a read, or park, recover and revoke. Quit with quit to save the event list. USB checks real input, not radio conditions. For a network test use an already authorized private tunnel carrying the same loopback port end to end, not public port forwarding. Never bypass certificate warnings.</p>"
        + bullets(
            [
                "Use two disposable devices and a test host on a private, authenticated path. Enroll each separately with an expiring identity stored by its OS. Do not expose these lab sockets, import the trial root into a personal trust store or use real projects.",
                "Compare Android Chrome and iOS Safari in portrait, landscape and split view. Check safe areas, OS text size, screen reader reading order and touch targets. Check software keyboard composition separately in a writable test client; this reader is deliberately read-only.",
                "Start with the desktop closed. Revoke one device before a tap. Switch Wi-Fi to cellular after acknowledgement but before delivery, lock the device, then reopen the old page. Reapprove the same row and confirm an old request cannot consume it.",
                "Record both ends: action ID, acknowledged state, bytes, round trip and time to visible result. Require no duplicate effect, no silent takeover, no automatic credential renewal and no old data on the next screen after a denial. Record median and tail by network; do not combine this Linux run with handset results.",
            ]
        )
        + "</details>"
    )
