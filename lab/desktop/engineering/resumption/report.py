"""Cold restart, distinct operations and exact terminal text."""

from ..report import page, read
from .gents import report as gents
from .receipt import report as receipt
from .phone import report as phone
from .terminal import report as terminal

STYLE = '''
article,article details,.handset>*{min-width:0}
article pre{overflow:auto;padding:16px;border-radius:12px;border:1px solid var(--rule);background:var(--card);font-size:13px;line-height:1.55}
article code{overflow-wrap:anywhere}article pre code{overflow-wrap:normal}
article [data-picker]+div,article [data-picker]~div[id]{margin-top:14px}
.handset{display:grid;grid-template-columns:minmax(0,315px) minmax(0,380px);gap:38px;align-items:center;justify-content:center;margin:22px auto}
.handset figure{margin:0}.handset small{font:13px var(--mono);color:var(--mint)}.handset h3{margin-top:10px}
@media(max-width:720px){.handset{grid-template-columns:minmax(0,1fr);gap:6px}.handset>div{grid-row:1}.handset figure{max-width:300px;margin:auto}}
'''


def resumption(document, table, figure, bullets):
    studies = {
        'gents': ('Gents', 'A conversation, not a screenshot', 'A local model proposed a trail name. Can a new process recall it? Can the user fork one exchange without granting anything else?', gents),
        'phone': ('Android', 'Both ends disappear', 'The note was saved. The response never arrived. Now remove the receiving computer and the sending app, then recover without repeating the action.', phone),
        'receipt': ('Receipts', 'When does saved mean saved?', 'A name can be visible in a directory and still disappear on restart. Compare the same Rust note recipient using a linked file or a private DefraDB.rs document.', receipt),
        'terminal': ('Terminal', 'The right cell can still copy wrong', 'Shrink the grid, switch screens and write a Unicode cluster. Check the next cell, the exact text and what remains in history separately.', terminal),
    }
    data = {k: read('resumption/' + k) for k in studies if k != 'receipt'}
    data['receipt'] = receipt.runs()
    data['phone']['windows'] = phone.windows()
    chapters = {k: (label, title, intro, source.chapter(table, figure, bullets))
                for k, (label, title, intro, source) in studies.items()}
    repo = 'https://github.com/shahzadlone/gentrix/'
    chapters['decisions'] = (
        'Decisions', 'Keep evidence with the owner',
        'Each experiment has a different owner. A model process is not a conversation. A browser tab is not an operation. A terminal grid is not a transcript.',
        table(['Owner', 'Recovery rule', 'Next test'], [
            ['Gents session', 'Read native history by session and request. Approve a specific proposed change once, never the window.', 'Exercise a real pending Gents tool decision. Lose the client while deciding. Check native effect and audit before offering another decision.'],
            ['Mobile editor', 'A pending reference is not a grant. Verify its outcome. Preserve other drafts and distinguish unavailable, unknown and denied.', 'Enroll actual devices. Test shared profiles, local storage loss, screen lock, real IMEs, speech and radio handoff.'],
            ['Rust recipient', 'Persist a typed effect and its identity together. Keep permissions in memory. A missing receipt is not authorization to resubmit.', 'Try one DefraDB document per operation, bounded retention, rollback, concurrent writers and full volumes. Keep PTY writes separate.'],
            ['Terminal', 'Measure copy and anchor fidelity independently. Expose clipping, truncated history and displaced edits.', 'Test the combined fixes with the keeper, real interactive programs, native selection and accessible ranges.'],
        ])
        + '<p>Continue with Rust session ownership, a private DefraDB.rs experiment and a replaceable native window. Qt is the Linux reference, not a shipping decision. Only the Android and Chromium studies share the new Rust recipient. The Gents fork and terminal probes are separate; the note ledger cannot guarantee delivery of an arbitrary agent action.</p>'
        + f'<p><a href="{repo}tree/main/lab/desktop/engineering/resumption">Source and raw measurements</a> · <a href="{repo}blob/main/research/desktop-trial.md#after-a-restart">Replay all four</a> · <a href="{repo}blob/main/PLAN.md#next-integrated-proofs">Engineering plan</a></p>',
    )

    def styled(*args, **kwargs):
        kwargs['css'] += STYLE
        return document(*args, **kwargs)

    cuts = sum(len(r[k]['cuts']) for r in data['receipt'] for k in ('file','defra'))
    after = sum(r['after'] for r in data['terminal']['matrix']['candidate'].values())
    return page(styled, 'After a restart', 'What came back?',
                'Restart a local agent. Lose a saved note’s reply. Cut power to a virtual machine. Resize across a line of empty cells. Test what the next action does, not just what reappears.',
                chapters, data, [
                    (str(len(data['gents']['turns'])), 'Local inference turns'),
                    (str(len(data['phone']['pictures'])), 'Android captures'),
                    (str(cuts), 'Controlled VM cuts'),
                    (str(after), 'Exact text matches · patched'),
                ], figure('engineering/resumption/gents/images/review.webp',
                          'A live Gents conversation in the Qt workbench. Deny is focused. Allow once can copy only the first exchange into a new session. Select any image to enlarge it.'))
