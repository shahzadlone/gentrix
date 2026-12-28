"""One local Gents approval queue, five real write calls and a separate filesystem witness."""

from html import escape
from ...report import panels, read


REPLAY = '''# From the Gentrix checkout; use an executable scratch volume outside it.
# Export GHOSTTY_PREFIX (staged usr containing the GUI dependencies).
set -euo pipefail
umask 077
g=lab/desktop/engineering/ownership/gents
s=$(mktemp -d "${TMPDIR:-/tmp}/tool.XXXXXX")
(
    cd "$s"
    curl -qfsSL https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz -o cli.tgz
    echo 'c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f  cli.tgz' | sha256sum -c -
    tar xzf cli.tgz --strip-components=1
    curl -qfsSL https://github.com/ggml-org/llama.cpp/releases/download/b13740/llama-b13740-bin-ubuntu-x64.tar.gz -o llama.tgz
    curl -qfsSL https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf -o q.gguf
)
# Offline; the runner verifies the executable, server archive and model.
bash "$g/run.sh" "$s/gents" "$s/llama.tgz" "$s/q.gguf" "$s" "$s/out"
cat "$s/out/results.json"  # captures in out/images/*.webp'''


def chapter(table, figure, bullets):
    result = read('ownership/gents')
    rows = result['rows']
    deny, lost, changed, once, repeat = rows
    question = once['question']
    receipt = once['audit']
    names = ['Deny after review expiry', 'Reviewer killed', 'Scope revised', 'Reinspect and allow', 'Same input again']
    outcomes = [[label, row['request'][:8], row['question']['id'][:8], row['outcome']['extra']['status'],
                 f"{row['outcome']['extra']['latency_ms']:,} ms", ' → '.join(row['audit']['events']) or 'None']
                for label, row in zip(names, rows, strict=True)]
    frames = [
        ('Pending', 'once-before', 'A real Gents write is waiting. This is our disposable Tk reviewer, not the Gents desktop. Deny has focus. We killed this process without answering.'),
        ('Reopened', 'reopened', 'A new reader reloaded the scoped question. Compare all three IDs with Pending: no new message, no new write and no inherited answer.'),
        ('Allow once', 'sent', 'Tab, Space in a fresh reviewer. This screen acknowledges only sending the decision. The trace and Linux file events below establish the effect.'),
        ('Second click', 'spent', 'A second still-open reader tried Allow on the consumed question. Its locked reread found no current question. Nothing was sent.'),
        ('Repeat input', 'repeat', 'Another explicit turn proposed the same bytes in the same session. New question, now for an existing file. We denied it.'),
        ('Deny', 'denied', 'In the first trial an eight-second review elapsed. We reopened the still-live question and pressed Space on Deny.'),
        ('Disconnect', 'lost-before', 'We killed this reviewer and did not replace it. The runtime stopped waiting when the listener mark became stale.'),
        ('Scope change', 'stale', 'While this review was open we advanced the permission revision. The runtime retired the question. Tab, Space in the old view could not answer it.'),
    ]
    gallery = panels('gents-proof', [(name, figure('engineering/ownership/gents/images/' + image + '.webp', text))
                                     for name, image, text in frames])
    limits = bullets([
        'The queue lives inside the local OS-user trust boundary. The Tk client reads and writes the private rc8 v3 format, not a stable API, the stock Gents desktop or its Rust decision helper. It does not create questions. Gents runs the native waiter, validates the binding, performs the write and removes the queue files. Do not grant an untrusted client write access to a real node’s queue.',
        'The question carries a session and action binding, not the Gents request or tool-call ID. We serialized turns, required one pending question and one running call, then matched the scoped input digest. That does not disambiguate simultaneous identical calls. The heartbeat is per queue, not per session or window; another listener could keep an unanswered question alive.',
        'One disposable Linux node stayed up. The process cuts were to reviewers, not to the runtime, disk or model. This did not test a crash between approval and write, a malicious same-user writer, the full ten-minute question deadline or a multi-device lease. inotify is a local observer, not a durable receipt or a syscall counter. The existing-file repeat also had no overwrite flag.',
        'The model was steered to a tiny safe tool surface, not evaluated for judgment. IDs, times and model output can change. A reply describing a tool is insufficient: the replay requires an actual queue entry, native trace and observed filesystem outcome. These lossless Xvfb window captures use synthetic XTEST input, not physical device measurements.',
    ])
    return f'''<p><strong>A lost window was not a denial.</strong> We killed the client looking at a pending native Gents write. A new client could still inspect and approve that very question. In a separate cut with no replacement, the runtime refused the call. Across five real attempts, only one created a file: <code>leaf.txt</code>, containing <code>maple</code> with no newline. This was an agent tool, not a host-approved session fork.</p>
{gallery}
<h3>One session, five separate questions</h3>
<p>Each deliberate request said “{escape(result['prompt'])}” The file was confined to the scratch tool root <code>/work</code>. Request and question prefixes below identify different things. Status and latency come from the individual tool observation, not from the assistant’s answer or the overall turn, which completed even when the tool failed.</p>
{table(['Case', 'Request', 'Question', 'Native tool', 'Tool time', 'Workspace events'], outcomes)}
<p><strong>Three different clocks.</strong> Our first review closed after about {deny['review_ms']/1000:.1f} s. The underlying question still existed; a fresh review sent Deny. With a killed reviewer and no successor, the queue cleared at a measured listener age of {lost['listener_age_ms']/1000:.2f} s. Gents recorded <code>policyDenied</code>: “{escape(lost['outcome']['content'])}”. This was listener expiry, not the question’s advertised {(lost['question']['expires_at_ms']-lost['question']['created_at_ms'])/1000:.0f} s deadline. A separate change from permission revision 1 to 2, still in Ask mode, ended another wait: “{escape(changed['outcome']['content'])}”</p>
<h3>What established the effect</h3>
<p>After a second kill we reread the running trace and opened two independent views of question <code>{escape(question['id'])}</code>. Both read the same scope, revision, action and deadline. One fresh view sent Allow once; an attempted second Allow from the other view was stale after consumption. The next explicit turn had the same normalized input but a new question <code>{escape(repeat['question']['id'])}</code> with <code>existed=true</code>. Denying it produced no write. No remembered grant appeared.</p>
<p>The running call ID <code>{escape(once['call']['tool_call_id'])}</code> matched the terminal observation’s source. Gents reported a successful creation. Independently, an inotify watch over the whole scratch root observed one create, modify and writable close sequence. The driver read {receipt['bytes']} bytes from disk and matched their SHA-256 to the native receipt: <code>{escape(receipt['sha256'])}</code>. The other four trials had no workspace events. No conclusion depended on a model saying “done.”</p>
<p><strong>Decision:</strong> discard a disconnected view’s authority immediately, then re-read the native queue. Show the exact bytes, path, session and current scope. Never infer cancellation from a lost view, carry over a click or resend a prompt to discover its outcome. After sending an answer, check the tool result and the effect separately.</p>
<details><summary>Native boundary, isolated inference, limitations and replay</summary>
<p>We initialized one private <a href="https://github.com/gents-ai/gents/releases/tag/v1.0.0-rc8">Gents rc8</a> node with the write package, a read/write ceiling restricted to the scratch tool root, Bash off and P2P disabled. A tool-free seed established the signed requester. The harness set session-scoped Ask in the disposable node’s workspace preferences. It used <code>utils debug request submit --no-wait</code> with the session and cwd, not <code>gents -p</code> (which denies unattended questions). It queried <code>sessions show</code> and <code>utils debug trace project --projection atif</code> scoped by node, agent and session before and after the decision. It excluded internal work such as title generation.</p>
<p>A local forwarding process narrowed the OpenAI-compatible request to one required, nonparallel <code>write</code>, one path, two possible words (maple or cedar), no extra properties. For each tool selection it forwarded the system and initial context messages plus the current prompt, excluding earlier answers and calls. No tools were offered for the seed or the follow-up after a tool result. The proxy forwarded real llama.cpp response bytes without changing or generating any. <a href="https://github.com/ggml-org/llama.cpp/releases/tag/b13740">llama.cpp b13740</a> ran <a href="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67">Qwen2.5 0.5B Instruct Q4_K_M</a> on CPU, one slot, five threads, context 12,288, seed 2, temperature 0.</p>
<p>Separate Bubblewrap sandboxes used private homes and isolated loopback. Only the node and CLI saw the disposable Gents identity. The reviewer got a separate network namespace, an authenticated private display, the v3 queue and its advisory lock, not the tool root or node keys. It matched node, requester, agent, session, root, revision, existence and path, and reproduced the SHA-256 of rc8’s serialized <a href="https://github.com/gents-ai/gents/blob/v1.0.0-rc8/crates/gents-tools/src/native/args.rs">WriteFileArgs including defaults</a>. The client touched the listener mark on inspection and reread the same question under lock before atomically publishing a bound allow/deny decision. See the native <a href="https://github.com/gents-ai/gents/blob/v1.0.0-rc8/crates/gents-tools/src/plugin/approval.rs">approval queue and timeouts</a> and <a href="https://github.com/gents-ai/gents/blob/v1.0.0-rc8/crates/gents-tools/src/native/file_tools/write_file.rs">file tool and overwrite checks</a>.</p>
{limits}
<p>Linux x86-64 with nested unprivileged user and network namespaces, Bubblewrap, util-linux, iproute2, Python 3.14 with Tk, python-xlib and Pillow WebP support. Use the matching staged usr with Tcl/Tk 8.6 under lib and Python packages under lib/python3.14/site-packages, Xvfb with XTEST, xdpyinfo, mcookie, xauth and DejaVu Sans. Requires tar, sha256sum and curl for public downloads; skip the download block with the pinned files already staged. Work directories are removed on exit.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>'''
