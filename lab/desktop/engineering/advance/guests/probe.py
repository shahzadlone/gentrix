"""Offline Linux exercise: inspection grant -> browser -> keeper PTY -> Gents CLI."""

import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import shlex
import signal
import socket
import subprocess as sp
import sys
from time import monotonic

from playwright.sync_api import sync_playwright, expect

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / 'workbench'))
from journey import workspace, wait_for

PAGE = (HERE / 'review.html').as_uri()
CLI_SHA = 'edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72'


def elapsed(start):
    return round((monotonic() - start) * 1000, 2)


def prepare(root, gents):
    with gents.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == CLI_SHA
    config = root / 'config'
    config.mkdir()
    sandbox = [
        'bwrap', '--unshare-all', '--die-with-parent', '--clearenv', '--setenv', 'HOME', '/tmp',
        '--setenv', 'PATH', '/usr/bin', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
        '--symlink', 'usr/lib', '/lib64', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
        '--ro-bind', str(gents), '/gents', '--ro-bind', str(config), '/config', '--chdir', '/tmp', '/gents',
    ]
    release = sp.check_output([*sandbox, 'runtime', 'version'], text=True).splitlines()[0]
    # Fit the actual status and the first diagnostic into one 120-column terminal line.
    # Only this local script and a monotonically increasing index reach Bash, never page text.
    command = shlex.join([*sandbox, 'config', 'validate', '--root', '/config'])
    (root / 'check').write_text(command + r''' | jq -r --arg n "$1" '
        [$n, .status, .validation_scope, .counts.contexts, .counts.tools,
         ((.errors[0] // "") | split(",")[0])] | join("|")'
echo "exit:$1:${PIPESTATUS[0]}"
''')
    return release


def pack(row, legacy):
    tools = {'tools_id': 'local', 'host': {'files': {'mode': 'ReadOnly'},
              'bash': {'mode': 'ReadOnly', 'network_mode': 'disabled'}}}
    if legacy:
        tools['enable_bash'] = True
    return {
        'node': {'node_did': 'did:key:zguest', 'enabled': True}, 'tools': [tools],
        'contexts': [{'context_id': row[0].lower().replace(' ', '-'), 'tools_id': 'local',
                      'system_prompt': 'Review this trail record: ' + json.dumps(row)}],
    }


class Review:
    def __init__(self, trial):
        self.trial = trial
        self.host = trial.start()
        self.inspect = trial.link('inspect')
        files = self.host.act('launch', host='home', tool='files')['panes'][1]
        self.pane = self.host.act('open', pane=files['id'], pin=files['pin'])['panes'][2]['id']
        self.writer = self.host.act('take')['grant']
        self.checks = []
        self.reads = []

    def select(self, index):
        state = self.host.act('select', pane=self.pane, row=index)
        data = state['panes'][2]
        return dict(pane=self.pane, revision=state['revision'], pin=data['pin'])

    def transcript(self):
        return self.host.state()['panes'][0]['text'].splitlines()

    def validate(self, target, row, choice):
        config = self.trial.root / 'config/pack_config.json'
        number = len(self.checks) + 1
        manifest = json.dumps(pack(row, choice == 'legacy'))
        config.write_text(manifest)
        start = monotonic()
        try:
            self.host.act('send', grant=self.writer, revision=target['revision'], text=f'bash ../check {number}')
            def completed():
                lines = self.transcript()
                if any(line.startswith(f'exit:{number}:') for line in lines):
                    return lines
            lines = wait_for(completed, 'Gents result in the live terminal')
        finally:
            config.unlink()
        report = next(line for line in lines if line.startswith(f'{number}|'))
        code = next(line for line in lines if line.startswith(f'exit:{number}:'))
        _, status, scope, contexts, tools, diagnostic = report.split('|')
        result = dict(status=status, scope=scope, contexts=int(contexts), tools=int(tools),
                      errorText=diagnostic, exit=int(code.split(':')[-1]))
        self.checks.append(dict(trail=row[0], revision=target['revision'], template=choice,
                                manifest_sha256=hashlib.sha256(manifest.encode()).hexdigest(),
                                shell_ms=elapsed(start), **result))
        return result

    def page(self, browser, target):
        context = browser.new_context(viewport={'width': 880, 'height': 508}, offline=True)
        page = context.new_page()
        page.set_default_timeout(4000)
        row = None

        def bridge(source, action):
            nonlocal row
            assert source['frame'] == page.main_frame and source['frame'].url == PAGE
            assert action in ('read', 'legacy', 'current')
            if action == 'read':
                info = self.inspect.ask('selected', pane=self.pane, revision=target['revision'])
                response = self.inspect.ask('read', **target)
                if 'error' in response:
                    self.reads.append('denied')
                    return {'error': 'No current approval. Share this row once at the host.'}
                row = response['row']
                self.reads.append(row[0])
                assert 'error' in self.inspect.ask('read', **target)
                return dict(row=row, number=info['row'] + 1, revision=response['revision'])
            # Recheck the original pane and revision before dispatch; never follow focus.
            info = self.inspect.ask('selected', pane=self.pane, revision=target['revision'])
            if row is None or info.get('pin') != target['pin']:
                row = None
                return {'error': 'Selection expired. Reopen this review from the workbench.'}
            return self.validate(target, row, action)

        page.expose_binding('review', bridge)
        page.goto(PAGE)
        return page


def sandbox(browser):
    processes = browser.new_browser_cdp_session().send('SystemInfo.getProcessInfo')['processInfo']
    pid, = [p['id'] for p in processes if p['type'] == 'browser']
    assert b'--no-sandbox' not in Path(f'/proc/{pid}/cmdline').read_bytes()
    renderers = []
    for process in processes:
        if process['type'] != 'renderer':
            continue
        status = Path('/proc', str(process['id']), 'status').read_text()
        values = dict(line.split(':', 1) for line in status.splitlines())
        depth = len(values['NSpid'].split())
        assert depth > 1 and int(values['NoNewPrivs']) == 1 and int(values['Seccomp']) == 2
        renderers.append(dict(pid_levels=depth, seccomp_filters=int(values['Seccomp_filters'])))
    assert renderers
    return pid, renderers


def read_row(page, trail=None):
    page.locator('#read').click()
    if not trail:
        expect(page.locator('output')).to_contain_text('No current approval')
        expect(page.locator('#pack')).to_be_hidden()
    else:
        expect(page.locator('h2')).to_have_text(trail)
    for other in ('Maple Pass', 'Cascade Pass', 'Skyline', 'Tolmie Peak', 'Rialto'):
        if other != trail:
            assert other not in page.locator('body').text_content()


def check(page, expected, dest=None):
    page.locator('#check').click()
    expect(page.locator('output')).to_contain_text(expected)
    if dest:
        assert page.evaluate('document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=dest)


def run(trial, gents, dest, pw):
    release = prepare(trial.root, gents)
    review = Review(trial)
    first = review.select(1)
    original = trial.inventory()[0].split()[10]
    before = review.host.state()
    browser = pw.chromium.launch(chromium_sandbox=True)
    page = review.page(browser, first)
    pid, initial = sandbox(browser)
    read_row(page)
    review.host.act('share', **first)
    read_row(page, 'Maple Pass')
    page.locator('#legacy').check()
    check(page, 'unknown field `enable_bash`', dest / 'rejected.png')
    assert review.checks[-1]['exit'] == 1 and review.checks[-1]['status'] == 'invalid'

    start = monotonic()
    with page.context.expect_event('close', timeout=4000):
        os.kill(pid, signal.SIGKILL)
    review.host.act('send', revision=first['revision'], grant=review.writer, text='echo alive:$BASHPID')
    wait_for(lambda: f'alive:{original}' in review.transcript(), 'original shell after browser death')
    alive_ms = elapsed(start)
    after = review.host.state()
    fields = ('revision', 'grant', 'provider', 'owner')
    assert all(after[key] == before[key] for key in fields) and after['panes'][2] == before['panes'][2]
    assert trial.inventory()[0].split()[10] == original

    browser = pw.chromium.launch(chromium_sandbox=True)
    page = review.page(browser, first)
    replacement, returned = sandbox(browser)
    assert replacement != pid
    read_row(page)
    denied_ms = elapsed(start)
    review.host.act('share', **first)
    read_row(page, 'Maple Pass')
    check(page, 'validated  /  offline_shape  /  exit 0', dest / 'accepted.png')
    # Give the *new* row a valid grant before the obsolete page asks again.
    second = review.select(2)
    review.host.act('share', **second)
    transcript = review.transcript()
    check(page, 'Selection expired')
    assert review.transcript() == transcript and len(review.checks) == 2
    assert 'Maple Pass' not in page.locator('body').text_content()
    read_row(page)
    page.context.close()
    page = review.page(browser, second)
    read_row(page, 'Cascade Pass')
    check(page, 'validated  /  offline_shape  /  exit 0')
    assert all(r['contexts'] == r['tools'] == 1 for r in review.checks[1:])
    assert review.host.state()['grant'] == review.writer
    assert trial.inventory()[0].split()[10] == original
    browser.close()
    return dict(python=platform.python_version(), playwright=version('playwright'), chromium=browser.version,
                renderers=[initial, returned], gents=release, reads=review.reads, checks=review.checks,
                kill_to_shell_ms=alive_ms, kill_to_denial_ms=denied_ms,
                continued=[*fields, 'selection', 'bash_pid'], stale_sent=False)


if __name__ == '__main__':
    if not __debug__ or socket.if_nameindex() != [(1, 'lo')]:
        raise RuntimeError('Use the isolated network namespace and enable assertions')
    binaries, volume, gents, dest = (Path(arg).resolve() for arg in sys.argv[1:])
    dest.mkdir(exist_ok=True)
    with workspace(binaries, volume, 5) as trial, sync_playwright() as pw:
        data = run(trial, gents, dest, pw)
    text = json.dumps(data, indent=2) + '\n'
    (dest / 'results.json').write_text(text)
    print(text)
