"""Conversation continuity and a Gentrix-side decision over an actual Gents session."""

from html import escape
from ...report import panels, read


REPLAY = '''# From the Gentrix checkout. W is a matching lab/workbench build on an executable volume.
# Export DEFRA_KIT and GHOSTTY_PREFIX as for that build. This setup downloads public files.
set -euo pipefail
umask 077
g=lab/desktop/engineering/resumption/gents
s=$(mktemp -d "$W/ai.XXXXXX")  # use a short absolute path for Unix sockets
(
    cd "$s"
    curl -qfsSL https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz -o cli.tgz
    echo 'c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f  cli.tgz' | sha256sum -c -
    tar xzf cli.tgz --strip-components=1
    curl -qfsSL https://github.com/ggml-org/llama.cpp/releases/download/b13740/llama-b13740-bin-ubuntu-x64.tar.gz -o llama.tgz
    curl -qfsSL https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf -o q.gguf
)
# Offline from here. The runner checks SHA-256 for the CLI, server archive and model.
export PATH="$W/usr/bin:$GHOSTTY_PREFIX/bin:$PATH"
bash "$g/run.sh" "$W" "$s/gents" "$s/llama.tgz" "$s/q.gguf" "$s" "$s/out"
cat "$s/out/results.json"  # also see out/images/*.webp'''


def chapter(table, figure, bullets):
    r = read('resumption/gents')
    child = r['child']
    base = 'engineering/resumption/gents/images/'
    frames = [
        ('Review', 'review', 'After restarting Qt, the adapter, Gents and llama.cpp, the second message went to the same session. Deny has focus. The proposed fork includes only the first exchange.'),
        ('First reply', 'first', 'A fresh node and an empty session list. The pane displays the completed answer and the beginning of its request ID, not a terminal transcript.'),
        ('Deny', 'denied', 'Space on Deny. A separate Gents session listing still contained just the original.'),
        ('Reopen', 'reopened', 'We opened a second review and killed Qt without deciding. The replacement window recovered both turns, not the review.'),
        ('Allow once', 'allowed', 'Fresh review, Tab, Space. The new session has its own ID. The composer stays on the original and the fork button is disabled.'),
        ('Restart again', 'return', 'The two sessions and the first exchange’s copied message references survived another restart. The workbench host stayed up throughout.'),
    ]
    gallery = panels('gents-fork', [(name, figure(base + file + '.webp', caption)) for name, file, caption in frames])
    turns = [[turn['request'][:8], turn['prompt'], turn['answer'], ' / '.join(map(str, turn['tokens'])), f'{elapsed:,} ms']
             for turn, elapsed in zip(r['turns'], r['enter_to_result_ms'], strict=True)]
    limits = bullets([
        'The private test node has one agent, one original and at most one child. The adapter accepts a single client at a time. It supports up to six short text exchanges, one inference call per user request, no tool calls, no streaming. It rereads the session for each action; that is deliberately not a large-history design.',
        'The Python adapter is trusted with the disposable CLI identity. The socket is private, not a remote authorization scheme. A process with equivalent access to the node could fork directly. The check and CLI mutation are separate: this does not establish atomic exclusion against another writer or exactly-once recovery after an uncertain send.',
        'A stopped wait is not evidence the request failed. While exploring provider setup, a timed-out message later completed after the provider came online. The pane never resends on reconnect. Inspect native request IDs before repeating an uncertain action.',
        'Linux X11 only here. XTEST supplied keystrokes to a real Qt window on an authenticated Xvfb server. These are lossless whole-window captures, not Wayland, physical input or GPU measurements. The conversation split is local to this scratch window, not a durable pane in the Rust catalog.',
        'One run, not a performance distribution. Timing begins before Return and ends when the driver observes the Qt result event, including CLI calls, polling and transcript checks. It is neither first-token latency nor time to paint. IDs, responses and times can vary. No model-quality claim.',
    ])
    return f'''<p><strong>The conversation came back without the model process.</strong> We asked a local agent to name a trail, stopped the window and the entire inference path, then asked what it had suggested. A new native Qt pane read the first exchange from Gents and continued the exact session. We then used a <strong>Gentrix approval</strong> to create one real Gents fork. This was not a Gents tool-permission prompt.</p>
{gallery}
<h3>What the agent actually returned</h3>
{table(['Request', 'Typed in Qt', 'Local reply', 'Input / output tokens', 'Enter to result'], turns)}
<p>Alt+G opens the right pane. Enter runs <code>gents -p</code> through a local adapter, then <code>gents --continue SESSION_ID -p</code> on the next turn. Nothing is pasted into Bash. The first send requires an empty node. On restart the driver passes back only the selected source ID and pinned node and agent identities, not the old conversation. The original ID is <code>{escape(r['source'])}</code>. The keeper, Files and Data remained live with {escape(r['selected'])} selected.</p>
<p><strong>A session summary was not enough.</strong> The rc8 CLI showed previews and a latest request, not full scrollback. The adapter filters AgentRequest by session and client admission, excluding internal work such as title generation. It requests an ATIF trace for each turn with node, agent and session scopes, orders replies by message sequence and checks the prompt and answer against the send. Qt renders plain text, not executable markup. The token counts come from those persisted traces. The OpenAI-compatible wire format went to llama.cpp on private loopback, not a hosted API.</p>
<h3>Exactly what permission bought</h3>
<p>Alt+B requests a new review. The host binds a one-use ticket to that connection and a digest of the node, agent, requester, source, turns and existing child. It rereads the source on Allow. Only the host chooses the command: <code>gents sessions fork --from SESSION_ID --at-user-turn 1 --requester-did REQUESTER</code>. Index 1 cuts <em>before</em> the second user message. There is no arbitrary tool name, command string, destination or persistent grant in the decision.</p>
<p><strong>One new session, zero new requests in it.</strong> Gents returned <code>{escape(child['session'])}</code>. Its fork provenance named the original and cut index 1. Independent AgentMessage queries matched the first prompt and answer’s roles, sequences and output blocks exactly, with neither the runtime context entries nor the second exchange. We checked again after the second restart.</p>
{table(['Negative case', 'Observed adapter refusal'], [[name, r['denied'][key]] for name, key in [('Different session on allow', 'wrong_session'), ('Allow after deny', 'after_deny'), ('Ticket on another connection', 'new_connection'), ('Review after a child exists', 'second_fork')]])}
<p><strong>Decision:</strong> keep conversation identity separate from window lifetime and make the host show the specific effect before authorizing it. This proves a user-initiated, session-bound action on real agent state. It does not authorize an agent to run a tool. For that, use the <a href="https://github.com/gents-ai/gents/blob/v1.0.0-rc8/crates/gents-cli/src/commands/chat/approvals.rs">native Gents pending-request and decision path</a> with explicit scope, not a guess based on the assistant’s words. Do not treat this adapter as a substitute for that API.</p>
<details><summary>Isolation, limits, sources and replay</summary>
<p>Separate Bubblewrap processes share an isolated loopback. Gents gets a fresh node home, minimal tools, a meta-only ceiling, Bash off and peer transport disabled. The model gets its own temporary home, read-only server files and weights. Neither receives the workbench workspace, display, account environment or an API key. The runner removes the scratch node on exit. The study used Qt {escape(r['qt'])}, <a href="https://github.com/gents-ai/gents/releases/tag/v1.0.0-rc8">Gents rc8</a>, <a href="https://github.com/ggml-org/llama.cpp/releases/tag/b13740">llama.cpp b13740</a> and the public <a href="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67">Qwen2.5 0.5B Instruct Q4_K_M weights</a> on CPU. One slot, five threads, 12,288-token context, seed 2, temperature 0 and prediction limit 128 on the server command line.</p>
{limits}
<p>Linux x86-64 with unprivileged nested user and network namespaces, Bubblewrap, util-linux, iproute2, D-Bus, patch, pkg-config, C++17, Qt 6 Widgets and Network with xcb, Xvfb with XTEST, xauth, mcookie, xdpyinfo, Python 3.14, python-xlib and Pillow. Use the matching workbench build and native kit. Downloads require curl and tar; skip them if supplying the same pinned artifacts.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>'''
