"""A native composer against one real Gents session."""

from html import escape


def chapter(data, table, figure, bullets):
    counts, timing = data['request_counts'], data['timings']
    seed, first, last = data['turns']
    anchor, cursor = data['selection']
    access = data['accessibility']
    assert len({turn['id'] for turn in data['turns']}) == 3
    assert [counts[k] for k in ('first_send', 'before_cut', 'reconnected', 'reopened', 'edited', 'second_send')] == [2, 2, 2, 2, 2, 3]
    assert seed['reply'] and data['inference_matches'] == [1, 1]
    assert data['offline_undo_redo'] and access['editable'] and access['readonly']
    assert data['restored'][cursor:anchor] == 'one' and last['question'] != data['restored']
    reply, offline, reopened, sent = [
        figure('engineering/runtime/campaign/' + stem + '.webp', caption)
        for stem, caption in data['shots']
    ]
    body = (
        f'<p>What happens to half a question when the agent stops? The Qt {escape(data["qt"])} window owns the editor, selection and local draft. A separate reader with no display calls the rc8 CLI for completed turns. Gents owns the session. No vendor window was embedded or reparented.</p>'
        + reply
        + '<p>A private Xvfb keyboard typed a question after one seed turn. Ctrl+Enter sent it; pressing again while busy did not add a request. Gents ran local Qwen2.5 0.5B through llama.cpp with tools withheld and output capped at 48 tokens. We compared the reader’s ATIF transcript with the CLI’s canonical terminal answers and checked the exact user text at inference.</p>'
        + table(['Checkpoint', 'Gents requests', 'Time to Qt state'], [
            ['First keyboard send', counts['first_send'], f'{first["observed_ms"]:,.0f} ms'],
            ['F5 after Gents restarted', counts['reconnected'], f'{timing["refresh_ms"]:,.0f} ms'],
            ['New Qt process', counts['reopened'], f'{timing["reopen_ms"]:,.0f} ms'],
            ['Replace selected text', counts['edited'], 'Local edit'],
            ['Second keyboard send', counts['second_send'], f'{last["observed_ms"]:,.0f} ms'],
        ])
        + '<p>Each time is one observation of widget state, not paint latency. Send includes inference and reading the session again. Refresh excludes server startup.</p>'
        + offline
        + f'<p>We killed the Gents server between turns. F5 exposed the loss. Enter had inserted a line break; Ctrl+Enter while offline did nothing. Replacement, undo and redo worked. After reconnecting we killed Qt itself. The fresh process fetched the same turns from Gents and restored the draft from disk, including a backwards selection from {anchor} to {cursor}. Replacing “one” with “just one” still did not send.</p>'
        + reopened + sent
        + bullets([
            f'Ctrl+1 moved to history. We selected “{escape(data["copied"])}”, copied it, returned with Ctrl+2, pasted and undid it. Qt accessibility exposed “{escape(access["reader"])}” as read-only and “{escape(access["editor"])}” as editable. This is not a screen-reader or input-method trial.',
            'The cuts were between sends, not during an uncertain submission. The reader fetches complete replies, not a token stream. One writer, a known session prefix and a disposable plaintext draft are deliberate limits.',
        ])
        + '<p><strong>Decision:</strong> Keep composition and recovery in the host. Reconnect to read, never to send. Require a durable receipt and reconciliation before offering a retry for an interrupted submission.</p>'
    )
    return ('Conversation', 'The draft belongs to the editor',
            'Restarting Gents and then replacing the Qt window preserved the draft without adding a request.', body)
