"""Three independent interruptions, each followed through the next action."""

from ..report import page, read
from .terminal import report as terminal
from .guest import report as guest
from .phone import report as phone

STYLE = '''
article,article details,.journey>*{min-width:0}
article pre{overflow:auto;padding:16px;border-radius:12px;border:1px solid var(--rule);background:var(--card);font-size:13px;line-height:1.55}
article code{overflow-wrap:anywhere}article pre code{overflow-wrap:normal}
.journey{display:grid;grid-template-columns:minmax(0,310px) minmax(0,400px);gap:32px;align-items:center;justify-content:center;margin:20px auto}
.journey.wide{grid-template-columns:minmax(0,1fr) minmax(0,230px)}.journey figure{margin:0}
.journey small{font:13px var(--mono);color:var(--mint)}.journey h3{margin-top:10px}
@media(max-width:720px){.journey,.journey.wide{grid-template-columns:minmax(0,1fr);gap:6px}.journey>div{grid-row:1}.journey:not(.wide) figure{max-width:295px;margin:auto}}
'''


def session(document, table, figure, bullets):
    studies = {
        'terminal': ('Terminal', 'The character after Vim', 'A successful resize has to preserve the insertion point, including when a full-screen program has temporarily hidden it.', terminal),
        'guest': ('Gents', 'Lose a reader, keep the workspace', 'The Gents node, its reader and the native window can fail separately. Which state belongs to each?', guest),
        'phone': ('Android', 'One note from far away', 'Keep typing local. Check who controls the session at send time. When the answer disappears, offer evidence instead of a second send.', phone),
    }
    data = {k: read('continuity/' + k) for k in studies}
    chapters = {k: (label, title, intro, source.chapter(table, figure, bullets))
                for k, (label, title, intro, source) in studies.items()}
    repo = 'https://github.com/shahzadlone/gentrix/'
    chapters['decisions'] = (
        'Decisions', 'Restore work, not permission',
        'The tests are separate Linux studies. They narrow the architecture without selecting a shipping GUI or changing the installed terminal library.',
        table(['Boundary', 'Keep', 'Still required'], [
            ['Terminal', 'Let the VT library track both insertion points. The Rust keeper alone coordinates actual size changes.', 'Submit a minimal upstream reproducer. Separate copy formatting, lost history, clipping and off-screen restore before adoption.'],
            ['Guest', 'Versioned readings rendered by the host. Detach on park. A local draft and a live connection have different lifetimes.', 'Move admission to Rust. Exercise a real conversation, one scoped approval, restart and independent platform clients.'],
            ['Remote', 'Type and review locally. One operation, one ID. Query a receipt on an uncertain outcome.', 'Bind approvals to an enrolled device and target. Test durable receipts, simultaneous clients, partial writes and real Android and iOS handoff.'],
            ['Persistence', 'Keep the private DefraDB.rs catalog for layout intent, not live permissions, sensitive drafts or PTY bytes.', 'Fault-test a separate operation journal and rollback. This experiment did not choose a durable receipt store.'],
        ])
        + '<p>Continue with Rust ownership and a replaceable native presentation. Qt Widgets is the reference for the next integrated proof. Native Wayland and X11 exercised two client paths on Linux, not a cross-platform product. Keep unsupported applications external rather than depending on window adoption.</p>'
        + f'<p><a href="{repo}tree/main/lab/desktop/engineering/continuity">Source and measurements</a> · <a href="{repo}blob/main/research/desktop-trial.md#session-continuity">Replay all three</a> · <a href="{repo}blob/main/PLAN.md#next-integrated-proofs">Engineering plan</a></p>',
    )

    def styled(*args, **kwargs):
        kwargs['css'] += STYLE
        return document(*args, **kwargs)

    fixed = data['terminal']['fixed']
    return page(styled, 'Session continuity', 'After the interruption',
                'Resize during Vim. Stop a Gents reader. Drop a phone reply after the host saves the note. In each case, check the next action against the process that actually owns the work.',
                chapters, data, [
                    (f"{fixed['frontier']['appended']}/48", 'Next writes · patched'),
                    (str(sum(r['cell_ok'] for r in fixed['challenges'].values())), 'Stress writes on target'),
                    (str(len(data['guest']['denied'])), 'Reader requests denied'),
                    (str(len(data['phone']['timing'])), 'Network delay profiles'),
                ], figure('engineering/continuity/guest/images/xcb-reading.webp',
                          'The native workbench with a live Gents status reader. Focus is on a local note; the shell below Files and Data has no writer. Select an image to enlarge it.'))
