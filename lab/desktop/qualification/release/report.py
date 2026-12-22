"""Render the saved measurements and dated licensing review without network access."""

import json
from pathlib import Path

here = Path(__file__).resolve().parent
data = json.loads((here / "results.json").read_text())
components = data["components"]
names = {
    "qt": "Qt · system engine",
    "qt-private": "Qt · private WebEngine",
    "electron": "Electron · bundled",
    "rune": "Rune + CEF · bundled",
}


def mib(value):
    return f"{value / 1048576:,.2f}"


sizes, checks = [], []
for route, row in data["routes"].items():
    parts = [components["common"], components["A"], row["app"]]
    if row["engine"]:
        parts.append(row["engine"])
    libs = row["external_elf_bytes"]
    sizes.append(
        [
            names[route],
            mib(sum(p["bytes"] for p in parts)),
            mib(sum(p["zstd"] for p in parts)),
            mib(row["app"]["zstd"]),
            mib(row["engine"]["zstd"]) if row["engine"] else "Distro",
            f"{len(libs)} / {mib(sum(libs.values()))}",
        ]
    )
    launches = row["launches"]
    if "failure" in launches:
        checks.append([names[route], launches["failure"], "—", "—", "—", "—"])
        continue

    def status(key, launches=launches):
        item = launches[key]
        return (
            f"{item['owner']} · {item['ready']}/2"
            if item["vim"] and item["unsent_draft"]
            else "PTY failure"
        )

    resumed = launches["resumed"]
    checks.append(
        [
            names[route],
            *map(status, ["initial", "upgrade", "rollback", "resumed"]),
            f"{resumed['previous_matching']} own, {resumed['previous_foreign']} foreign",
        ]
    )

base, patch = data["qt_chromium_and_security_patch"]
update = components["B"]
report = {
    "title": "What ships, what updates, what stays alive",
    "lead": "Qt is small only when the distribution supplies WebEngine. Carrying that engine puts the download near Electron, with more native dependencies still outside the archive. Keeping the Rust owner separate made a small update possible for every client.",
    "tables": [
        {
            "title": "Relocated Linux x86-64 payloads · MiB",
            "columns": [
                "Route",
                "Installed",
                "Download",
                "UI part",
                "Engine part",
                "External ELF count / MiB",
            ],
            "rows": sizes,
            "caption": "Installed sums regular file lengths. Download sums sorted tar archives, zstd level 6, before detached signatures. UI and engine columns are compressed components, also the cost of resending those exact components whole. Totals include owner A, libghostty-vt, simdutf, their MIT notices, the Python bridge and local page. External is the deduplicated ldd closure outside the payload for the owner, client and CEF host, not additional download or memory; shared files may already exist. It misses dynamic plugins and data.",
        },
        {
            "title": "Offline launches · active owner and guest pages ready",
            "columns": [
                "Route",
                "Install",
                "Upgrade",
                "Roll back",
                "Reattach original",
                "Returning storage",
            ],
            "rows": checks,
            "caption": "Private Xvfb :198 and D-Bus, software rendering, unprivileged network namespace with loopback only, no renderer sandbox bypass. Each new workspace had shell prompts, Vim and an unsent Codex draft in the owner grids. Work and Review each executed the local page and reported its own storage value. Returning storage counts prior values on the original profile pair. This checks startup and state, not pixel fidelity.",
        },
        {
            "title": "Who delivers a browser fix?",
            "columns": ["Runtime tested", "Patch channel", "Distribution and outstanding obligations"],
            "rows": [
                [
                    "Qt 6.12.1 · WebEngine 6.140.0",
                    f"Library reports Chromium {base}, security fixes through {patch}. Qt backports at patch releases and can expedite critical fixes. Track distro builds or republish the private module.",
                    "System or private WebEngine; both still use host Qt Quick, QML, platform plugins and ICU. Audit every module. For LGPLv3: prominent attribution, GPL and LGPL texts, compatible library replacement or relinking, debugging rights, applicable source and installation information. Commercial Qt does not clear Chromium or LGPL 2.1 components.",
                ],
                [
                    f"Electron {data['electron']}",
                    "Latest minor on three stable majors; roughly eight-week major cadence. Track Chromium and Node updates. The 44 line has a tentative 2 March 2027 end date, not a guarantee for this patch.",
                    "Copied the distro Electron runtime including MIT LICENSE and Chromium credits. Review Node, bundled FFmpeg switches, source duties and codecs. No built-in Linux autoUpdater: use a signed distro repository or maintain a separate feed.",
                ],
                [
                    "Rune · CEF " + data["cef"].split("+")[0],
                    "CEF tracks even Chromium branches about every four weeks. M156 extended branch lists 4 January 2027 as last refresh. Manual upstream integration can lag Chromium. Republish the matched helper, library and resources.",
                    "CEF BSD-3-Clause text and CREDITS included; preserve disclaimer and no endorsement. Add Rune MIT and embedded Inter OFL attribution, audit Rust crates and assets. Keep a versioned offline engine component; do not fetch it at first use.",
                ],
            ],
            "caption": "Policy snapshot, not a security certification. Assign a release owner to check advisories daily, verify the actual patch build, rehearse expedited updates and retire unsupported branches. Test profile migration and rollback separately from owner upgrades.",
        },
    ],
    "findings": [
        f"Owner B numbered both prompts and doubled configured scrollback from 10,000 to 20,000 rows. Its entire replacement archive was {update['zstd']:,} bytes plus a {update['signature']}-byte signature. A local atomic symlink switch selected B, then A, with fresh workspaces and separate profiles. The original A stayed alive; after reattachment both shell and foreground identities matched, Vim took another edit and the Codex draft remained unsent.",
        f"The private Qt run loaded the relocated WebEngineCore mapping, with explicit helper, QML, locales and resource paths. The CEF minimal SDK retained debug data: stripping unneeded symbols cut libcef alone from {mib(data['libcef_original'])} to {mib(data['libcef_stripped'])} MiB. Keep matching debug symbols separately for crash analysis.",
        "OpenSSL verified each archive before extraction with a disposable P-256 key. "
        + (
            "B failed verification against A’s detached signature."
            if data["wrong_owner_signature_rejected"]
            else "The signature mismatch check failed."
        )
        + " That is not publisher authentication. Use repository trust or signed, expiring metadata binding all component versions, platform, hashes and sizes, with protected keys, rotation and an explicit recovery policy.",
    ],
    "limits": [
        "One prepared glibc 2.44 host, not a clean distro install. Python, sh, Vim, Codex CLI, Highway, graphics and font stacks, desktop services and other shared libraries remain external. Electron and CEF still need host libraries such as NSS and X11. Neither portable archives nor a Flatpak runtime guarantee working host PTYs or nested renderer isolation on another distribution.",
        "No browser binary changed during A/B/A. No engine delta, interrupted install, concurrent profile writer or downgrade of migrated browser data tested. Retain compatible profile snapshots or refuse incompatible rollback. Already running owners do not receive the patch until replaced.",
        "Research archives only; no trusted release key, installer, full notice and source bundle, dependency inventory, codec patent clearance or store approval. Prefer a signed native package on a supported distro; evaluate Flatpak with explicit host-session access separately.",
    ],
    "commands": 'From the repository root, prepare the integrated binaries and export TRIAL_QT, TRIAL_RUNE, TRIAL_CEF, TRIAL_ELECTRON (actual ELF), CEF_ROOT and GHOSTTY_PREFIX. Requires the tested Arch Qt layout, Codex CLI, Vim, Rust, C/C++, pkg-config, OpenSSL, GNU tar/binutils, zstd, util-linux, iproute2, Xvfb, xauth, xdpyinfo, Python and D-Bus. Use a disposable unprivileged host with user namespaces.\nR=lab/desktop/qualification/release\nbash "$R/measure.sh" "$T/release"\npython3 "$R/report.py"',
    "sources": [
        {"title": title, "url": url}
        for title, url in [
            ("Qt WebEngine deployment", "https://doc.qt.io/qtwebengine/qtwebengine-deploying.html"),
            ("Qt Chromium patch policy", "https://doc.qt.io/qtwebengine/qtwebengine-overview.html"),
            ("Qt and Chromium licensing", "https://doc.qt.io/qtwebengine/qtwebengine-licensing.html"),
            ("LGPLv3 · combined works", "https://github.com/qt/qtbase/blob/dev/LICENSES/LGPL-3.0-only.txt"),
            ("Electron MIT notice", "https://github.com/electron/electron/blob/v44.11.2/LICENSE"),
            (
                "Electron support policy",
                "https://www.electronjs.org/docs/latest/tutorial/electron-timelines",
            ),
            ("Electron schedule", "https://releases.electronjs.org/schedule"),
            ("Linux updater limitations", "https://www.electronjs.org/docs/latest/api/auto-updater"),
            (
                "CEF support channels",
                "https://github.com/chromiumembedded/cef/blob/master/docs/branches_and_building.md",
            ),
            (
                "CEF license",
                "https://github.com/chromiumembedded/cef/blob/ee5e2fa6b9f1e76853dbb0e88f866bbbca58ee78/LICENSE.txt",
            ),
            (
                "Rune license",
                "https://github.com/anomalyco/rune/blob/b6c9b4de0da611c9da4a9647fd4b6cd2d0e144d4/LICENSE",
            ),
            (
                "Rune embedded fonts",
                "https://github.com/anomalyco/rune/blob/b6c9b4de0da611c9da4a9647fd4b6cd2d0e144d4/crates/rune/Cargo.toml#L87-L97",
            ),
            ("Inter OFL", "https://github.com/rsms/inter/blob/master/LICENSE.txt"),
            ("FFmpeg distribution checklist", "https://ffmpeg.org/legal.html"),
            ("Flatpak publishing", "https://docs.flatpak.org/en/latest/distributing-applications.html"),
            ("TUF signed metadata", "https://theupdateframework.io/docs/metadata/"),
        ]
    ],
    "images": [],
}
(here / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
