"""Read-only selection providers, separate from the workbench's built-in tools."""

from html import escape as h
import json
from pathlib import Path
from ...report import cards, panels

REPLAY = r"""# Bash, from the repository root. W, GHOSTTY_PREFIX and DEFRA_KIT as
# in the workbench build. Rebuild if using an older workbench without lens.
set -euo pipefail
umask 077
A=lab/desktop/engineering/advance/sdk
bash lab/workbench/build.sh "$W"
export LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
python3 -B "$A/trial.py" "$W" "$W" "$W/lens-results.json"

# Interactive: in a separate terminal, run demo.sh as in the Linux instructions.
# In a fresh tab, open Files, then routes.csv, then select Maple Pass in Data.
# This sample expects p3. Use inspect list if the pane numbers differ.
L=$(mktemp -d "$W/lenses.XXXXXXXX")
install -m 600 "$A/record.lens" "$A/trail.lens" "$L/"
app=("$W/gentrix-workbench" "$W/session")
lens=("$W/lens" "$W/session" "$L")
"${app[@]}" inspect '{"op":"list"}'
choices=$("${lens[@]}" choices p3)
jq . <<< "$choices"
offer=$(jq -ce '.[] | select(.recipient | startswith("trail:"))' <<< "$choices")
# Explicit approval via the trusted workspace, not the general Share once button.
read -rp 'Share this one display row with the reviewed trail package? Type YES: ' answer
[[ $answer == YES ]]
"${app[@]}" call "$(jq -c '. + {op:"share"}' <<< "$offer")" | jq .notice
"${lens[@]}" render "$offer" | jq .card"""


def chapter(table, figure, bullets):
    data = json.loads(Path(__file__).with_name("results.json").read_text())

    def preview(key):
        card = data[key]
        return (
            "<h3>"
            + h(card["title"])
            + "</h3>"
            + table(["Label", "Value"], card["fields"])
        )

    return (
        "<p>One Data selection, two independently installed Python providers. The Rust host offers both; neither wins by directory order. Pick a result below. These cards are reconstructed from the two actual CLI receipts, not a graphical package installer.</p>"
        + panels(
            "lens-result",
            [
                ("Trail · unit conversion", preview("trail")),
                ("Record · column labels", preview("record")),
            ],
        )
        + cards(
            [
                (
                    "First card",
                    f"{data['render_ms']:.1f} ms",
                    "One render invocation, including selection checks, process launch, isolation, Python and return. Not paint time.",
                    False,
                ),
                (
                    "Blocked lens",
                    f"{data['timeout_ms']:.1f} ms",
                    "End to end. The worker had a 900 ms deadline after launch. Approval was already consumed.",
                    True,
                ),
                (
                    "Shell while blocked",
                    f"{data['shell_ms']:.1f} ms",
                    "Take control through observed echo output. Same keeper, one PTY. The extension was a separate client.",
                    False,
                ),
            ]
        )
        + "<h3>What the provider gets</h3>"
        + "<p>The supervisor points at a private installation directory, never the open repository. Discovery reads a versioned first-line manifest without executing it. The user chooses one eligible package. An offer binds its ID and digest to the pane, layout revision and pin. A trusted caller authorizes that specific offer for one read within 30 seconds. Approval is not transferable to the ordinary reader or to the other provider through these methods.</p>"
        + "<p>The host executes the reviewed bytes, not a command supplied by the document. The worker receives only <code>"
        + h(", ".join(data["input"]))
        + "</code>. The row is a clipped, escaped display projection. Its output is a title and inert label/value pairs. A second check withholds a late result if the package or selection has changed. This cannot recall previously disclosed bytes.</p>"
        + table(
            ["Fault or transition", "Result", "Implication"],
            [
                (
                    "Duplicate ID",
                    data["duplicate"],
                    "No order-based handler selection. Invalid registry entries block the scan, not the workspace.",
                ),
                (
                    "Unknown protocol or a shell capability",
                    data["incompatible"] + " / " + data["permission"],
                    "Version 1 asks for selection.read-once only.",
                ),
                (
                    "Package bytes changed",
                    data["upgrade"],
                    "The previous offer failed. A newly approved version ran.",
                ),
                (
                    "Command-shaped output / oversize / failed exit",
                    " / ".join(data[k] for k in ("action", "oversize", "exit")),
                    "No partial card or silent re-execution.",
                ),
                (
                    "Late results",
                    ", ".join(data["discarded"]),
                    "Both withheld. A changed row needs a new choice.",
                ),
            ],
        )
        + "<details><summary>Reproduce · package contract and interactive commands</summary>"
        + '<p>Linux x86-64, unprivileged user namespaces, Bubblewrap 0.13.1, Arch-compatible /usr and CPython 3.14, Bash, jq, Rust 1.100, Qt 6.12.1 and the pinned workbench dependencies. Use a disposable account and the <a href="https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#native-workbench">native workbench build</a> or stage the kit using the phone chapter. Run the short disposable trial independently of the interactive commands. Default desktop sharing remains a separate unaddressed inspector operation.</p>'
        + "<pre><code>"
        + h(REPLAY)
        + "</code></pre>"
        + "<p>Up to 32 regular .lens files, 32 KiB each, in an owner-private directory. A fixed interpreter runs with isolated Python flags and a fresh Bubblewrap namespace, a read-only system library tree, Python and a minimal device directory. No home, project, workspace socket, parent environment or external network is mounted for the worker. The fixture checks input keys and absent home and project. Replies are bounded to 32 KiB, 32 pairs and 1,024 bytes per string. Resource limits apply to the child, not a hostile process tree.</p>"
        + "</details><p><strong>Not a public plugin trust model.</strong> This is a local CLI study. The fingerprint checks the package choice; it is not a signature or authenticated process identity. Other programs running as the same user can access the host. The 30 seconds bound starting the read, not retention. Removing and reinstalling identical bytes between checks is not detectable. Require a broker-owned installation generation, revocation, resource groups and platform-specific isolation before admitting third-party code. The built-in Files/Data process still has its own synchronous request path.</p>"
    )
