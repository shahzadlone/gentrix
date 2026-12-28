"""One short-lived rc8 v3 reviewer. No node keys, tool root, shell or model access."""

import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from time import monotonic, time_ns

LEASE = 8


def write_action(call, existed):
    # Check the *native* WriteFileArgs serialization including rc8's defaults.
    args = call['arguments']
    if call['function_name'] != 'write' or args not in (
            {'path': '/work/leaf.txt', 'content': word} for word in ('maple', 'cedar')):
        raise ValueError('Unexpected write')
    normalized = dict(path=args['path'], content=args['content'], raw_json=False,
                      expected_content_hash=None, overwrite=False)
    digest = sha256(json.dumps(normalized, separators=(',', ':')).encode()).hexdigest()
    return dict(kind='fileMutation', tool='write', inputDigest=digest, path=args['path'],
                root='/work', existed=existed)


def inspect(scope, call, existed, queue):
    action = write_action(call, existed)
    path, = queue.glob('*.json')
    question = json.loads(path.read_bytes())
    qid = path.stem
    if not re.fullmatch('[0-9a-f]{32}', qid) or question != dict(
            id=qid, session_id=scope['workspace']['sessionId'], created_at_ms=question['created_at_ms'],
            expires_at_ms=question['expires_at_ms'], binding=dict(scope=scope, action=action)):
        raise ValueError('Unexpected scope or question')
    return question


def current(question, queue):
    qid = question['id']
    try:
        return (question['created_at_ms'] <= time_ns() // 1_000_000 < question['expires_at_ms'] and
                not (queue / f'{qid}.decision').exists() and
                json.loads((queue / f'{qid}.json').read_bytes()) == question)
    except (FileNotFoundError, ValueError):
        return False


def answer(question, allow, queue, lock_path, valid):
    # Same advisory lock and decision wire as rc8. The Gents waiter validates
    # the binding against its live preferences; we cannot change those here.
    with open(lock_path, 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not valid() or not current(question, queue):
            return 'stale'
        with tempfile.NamedTemporaryFile(dir=queue, mode='w', delete=False) as tmp:
            json.dump(dict(allow=allow, binding=question['binding']), tmp)
        os.replace(tmp.name, queue / (question['id'] + '.decision'))
    return 'once' if allow else 'deny'


def show(scope, call, existed, request, lock_path):
    import tkinter as tk

    queue = Path('/queue')
    root = tk.Tk()
    root.title('Gentrix · Gents tool review')
    root.geometry('950x480+80+80')
    bg, fg, muted, mint = '#11202c', '#f1f4f6', '#a4bbce', '#78ebc5'
    root.configure(bg=bg)
    root.tk.call('tk', 'scaling', 1.33)
    question = inspect(scope, call, existed, queue)
    workspace = scope['workspace']
    if not current(question, queue):
        raise ValueError('No pending action')
    (queue / '.listening').touch()
    until = monotonic() + LEASE

    def label(x, y, text, size=14, color=fg, bold=False):
        item = tk.Label(root, text=text, fg=color, bg=bg,
                        font=('DejaVu Sans', size, 'bold' if bold else 'normal'))
        item.place(x=x, y=y)
        return item

    label(35, 24, 'GENTRIX    /    TOOL REVIEW                                      Gents rc8    ·    native queue v3', 13, mint, True)
    label(35, 73, 'Write  /work/leaf.txt  ?', 26, bold=True)
    verb = 'File already exists · no overwrite permission' if existed else 'Create file · no overwrite permission'
    label(35, 134, f'{verb}    ·    text:  “{call["arguments"]["content"]}”', 16)
    label(35, 194, f'Session  {workspace["sessionId"]}    ·    revision  {scope["revision"]}', 13, muted)
    label(35, 229, f'Request  {request}', 13, muted)
    label(35, 264, f'Question  {question["id"]}    ·    input SHA-256 checked', 13, muted)
    label(35, 318, 'This review lasts 8 seconds. Closing it does not cancel the native request.', 13)
    status = label(35, 399, 'Awaiting decision', 16, mint, True)
    buttons = []

    def finish(result):
        for button in buttons:
            button.destroy()
        status.config(text={'stale': 'Review closed · inspect the queue again',
                            'once': 'Allow once sent · check the file and tool result',
                            'deny': 'Denial sent · check the tool result'}[result])
        root.update_idletasks()
        print(result, flush=True)

    def choose(allow):
        root.after_cancel(timer)
        finish(answer(question, allow, queue, lock_path, lambda: monotonic() < until))

    for x, name, allow in [(494, 'Deny', False), (698, 'Allow once', True)]:
        button = tk.Button(root, text=name, font=('DejaVu Sans', 15, 'bold'), bg='#224258', fg=fg,
                           activebackground=mint, activeforeground=bg, highlightcolor=mint,
                           highlightbackground=bg, highlightthickness=4, command=lambda a=allow: choose(a))
        button.place(x=x, y=379, width=190, height=70)
        buttons.append(button)
    timer = root.after(LEASE * 1000, lambda: finish('stale'))
    root.update()
    buttons[0].focus_force()
    root.update()
    print(json.dumps(question), flush=True)
    root.mainloop()


if __name__ == '__main__':
    show(**json.loads(sys.argv[1]))
