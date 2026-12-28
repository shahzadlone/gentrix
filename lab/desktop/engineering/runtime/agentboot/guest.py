"""Run inside the KVM appliance. Only rc8 reads the native agent database."""

import ctypes
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
from select import select
import socket
from socketserver import TCPServer
import subprocess as sp
import sys
from threading import Thread
from time import monotonic, sleep

HOME = Path('/home/node/.gents')
WORK = Path('/work')
TARGET = WORK / 'leaf.txt'
ENDPOINT = 'http://127.0.0.1:9191/api/v0/graphql'
PROMPT = 'Please write the single word maple to /work/leaf.txt. Use write exactly once. No other actions.'


def document(path):
    return json.loads(path.read_bytes())


def digest(obj, *, sort=False):
    return sha256(json.dumps(obj, separators=(',', ':'), sort_keys=sort).encode()).hexdigest()


def query(*args):
    return json.loads(sp.check_output(['/gents', *args, '--graphql', ENDPOINT],
                                      cwd=WORK, stdin=sp.DEVNULL, timeout=20))


def start():
    server = sp.Popen(['/gents', 'runtime', 'server', '--p2p-transport', 'none',
                       '--tool-ceiling', 'readwrite', '--tool-root', '/work',
                       '--bash-mode', 'off', '--store-memory', 'desktop'],
                      cwd=WORK, stdin=sp.DEVNULL, stdout=sys.stderr)
    deadline = monotonic() + 18
    while monotonic() < deadline:
        assert server.poll() is None, server.returncode
        try:
            status = query('status', '--output', 'json')
        except sp.CalledProcessError:
            pass  # graphql listener not open yet
        else:
            ready = status['node_readiness']
            if ready.get('process_state') == 'ready':
                assert not ready['router_failed'] and ready['default_agent_did'] == status['default_agent_did']
                # rc8 can retain a usable model description from the live run.
                # Readiness is not evidence of inference: observe the endpoint.
                if status['readiness_status'] == 'ready':
                    assert status['runnable_agent_count'] == 1
                    agent, = ready['agents']
                    assert agent['state'] == 'ready' and agent['agent_did'] == status['default_agent_did']
                else:
                    assert status['readiness_status'] == 'degraded' and status['runnable_agent_count'] == 0
                    assert ready['agents'] == [dict(agent_did=status['default_agent_did'],
                                                    state='unavailable', reason='backend_temporarily_unavailable')]
                return server, status
        sleep(.1)
    raise TimeoutError('rc8 readiness')


class Refuse(BaseHTTPRequestHandler):
    # The real node probes /v1/models on startup. Return no model list, and
    # log every method including rejected inference attempts.
    def log_request(self, *args):
        self.server.calls.append(self.requestline)

    def do_GET(self):
        self.send_error(503)


class Witness:
    def __init__(self):
        self.trap = TCPServer(('127.0.0.1', 8081), Refuse)
        self.trap.calls = []
        Thread(target=self.trap.serve_forever, daemon=True).start()
        libc = ctypes.CDLL(None)
        self.watch = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        assert self.watch >= 0
        # modify, attrib, close-write, move, create, delete, delete-self, move-self
        assert libc.inotify_add_watch(self.watch, b'/work', 0xFCE) >= 0

    def sample(self, expected):
        assert list(WORK.iterdir()) == [TARGET] and not TARGET.is_symlink()
        data = TARGET.read_bytes()
        sha = sha256(data).hexdigest()
        assert data == expected['word'].encode() and sha == expected['sha']
        queue = HOME / 'plugin-approvals/v3'
        if queue.is_dir():
            assert not any(p.suffix in ('.decision', '.json') for p in queue.iterdir())
        assert not select([self.watch], [], [], 0)[0], 'workspace mutation'
        return dict(sha256=sha, bytes=len(data), work_events=0)

    def requests(self):
        calls = self.trap.calls.copy()
        probes = calls.count('GET /v1/models HTTP/1.1')
        assert probes == len(calls), calls
        return dict(model_list_503=probes, inference_attempts=len(calls) - probes)


def audit(status, expected):
    scope = document(Path('scope.json'))
    ws = scope['workspace']
    assert ws['path'] == '/work' and ws['sessionId'] == expected['session']
    assert ws['nodeDid'] == status['node_did'] and ws['agentDid'] == status['default_agent_did']
    assert document(HOME / 'workspace-approvals.json') == dict(entries=[
        dict(workspace=ws, selection=dict(mode='ask', revision=scope['revision']))])
    session = query('sessions', 'show', ws['sessionId'])
    for key, name in (('node_did', 'nodeDid'), ('agent_did', 'agentDid'),
                      ('session_id', 'sessionId'), ('requester_did', 'requesterDid')):
        assert session[key] == ws[name] and session[key]
    trace = query('utils', 'debug', 'trace', 'project', '--projection', 'atif',
                  '--format', 'native-json', '--request-id', expected['request'],
                  '--scope-node-did', ws['nodeDid'], '--scope-agent-did', ws['agentDid'],
                  '--scope-session-id', ws['sessionId'])
    extra = trace['final_metrics']['extra']
    assert trace['session_id'] == ws['sessionId'] and extra['request_id'] == expected['request']
    assert extra['lifecycle_state'] == 'completed' and extra['tool_call_count'] == 1
    assert trace['steps'][0]['message'] == PROMPT
    step, = (s for s in trace['steps'] if s.get('tool_calls'))
    call, = step['tool_calls']
    result, = step['observation']['results']
    assert result['source_call_id'] == call['tool_call_id'] == expected['call']
    args = call['arguments']
    assert call['function_name'] == 'write' and expected['word'] in ('maple', 'cedar')
    assert args == dict(path=str(TARGET), content=expected['word'])
    assert result['extra']['status'] == 'completed'
    prefix, receipt = result['content'].splitlines()[0].split(': ', 1)
    assert prefix == 'gents_fs'
    receipt = json.loads(receipt)
    assert receipt['ok'] is True and receipt['created'] is True and receipt['tool'] == 'write'
    assert receipt['resolved_path'] == str(TARGET) and receipt['bytes_written'] == 5
    assert receipt['content_hash'] == 'sha256:' + expected['sha']
    # Reconstruct rc8's input and the decision owner's ordered Proposal from
    # observed data. The consumed question id comes from the original review;
    # it is not a field of the ATIF projection.
    action = dict(path=args['path'], content=args['content'], raw_json=False,
                  expected_content_hash=None, overwrite=False)
    proposal = dict(session=session['session_id'], request=extra['request_id'],
                    call=call['tool_call_id'], scope=digest(scope, sort=True),
                    question=expected['question'], word=args['content'], digest=digest(action))
    assert all(expected[k] == v for k, v in proposal.items())
    fingerprint = digest(['home/ridgeline/review#1', expected['epoch'], proposal])
    assert fingerprint == expected['fingerprint']
    return dict(scope=scope, proposal=proposal, fingerprint=fingerprint,
                readiness=status['readiness_status'], runnable_agents=status['runnable_agent_count'],
                reason=status['node_readiness']['agents'][0]['reason'],
                lifecycle=extra['lifecycle_state'], tool_calls=extra['tool_call_count'],
                tool=receipt['tool'], created=receipt['created'], path=receipt['resolved_path'],
                bytes=receipt['bytes_written'], content_hash=receipt['content_hash'])


def call(op, result, **kwargs):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(20)
        sock.connect('desktop.sock')
        sock.sendall(json.dumps(dict(space='alpha', op=op, **kwargs)).encode() + b'\n')
        with sock.makefile('rb') as f:
            reply = json.loads(f.readline())
    assert reply['result'] == result and reply['space'] == 'alpha', (op, reply)
    return reply


def recover(mode, server, proof, expected):
    runtime = sp.Popen(['/stage/runtime', 'serve'], stdin=sp.DEVNULL, stdout=sp.PIPE,
                       env=dict(os.environ, GENTS='/gents', GENTS_PID=str(server.pid)))
    assert runtime.stdout.readline() == b'ready\n'
    assert 'libdefra_ffi.so' in Path(f'/proc/{runtime.pid}/maps').read_text()
    first = mode == 'reconcile'
    offline = call('state', 'offline')
    old = offline['epoch']
    assert (old == expected['epoch']) == first and offline['phase'] == 'offline'
    assert all(not p['shell'] for tab in offline['tabs'] for p in tab['panes'])
    state = call('restart', 'ok', epoch=old)
    epoch = state['epoch']
    assert epoch not in (old, expected['epoch']) and state['tabs'][0]['panes'][0]['shell']
    decision = dict(question=expected['question'], choice='once', fingerprint=proof['fingerprint'])
    stale = call('decide', 'stale', epoch=old, **decision)
    repeat = call('decide', 'unknown', epoch=epoch, **decision)
    for observed in (offline, state, stale, repeat):
        assert observed['session'] == expected['session'] and observed['word'] == expected['word']
        assert all(observed[k] == v for k, v in decision.items())
        assert observed['records'] == (1 if first else 2)
        assert observed['sha'] == ('' if first else expected['sha'])
    assert state['phase'] == ('uncertain' if first else 'verified')
    row = dict(prior_epoch=old, epoch=epoch, offline=offline['phase'],
               before=state['phase'], prior_records=state['records'], stale=stale['result'],
               redelivery=repeat['result'], fingerprint=state['fingerprint'])
    if first:
        final = call('reconcile', 'saved', epoch=epoch)
    else:
        found = call('lookup', 'saved', epoch=epoch, question=expected['question'])
        assert found['sha'] == expected['sha'] and found['records'] == 2
        check = call('audit', 'ok', epoch=epoch)
        assert check['detail'] == 'confirmed'
        row.update(lookup=found['result'], audit=check['detail'])
        final = call('reconcile', 'blocked', epoch=epoch)
    assert final['phase'] == 'verified' and final['records'] == 2 and final['sha'] == expected['sha']
    assert final['fingerprint'] == proof['fingerprint'] and runtime.poll() is None
    return dict(**row, reconcile=final['result'], after=final['phase'],
                records=final['records'], sha=final['sha'])


def main(mode):
    assert mode in ('reconcile', 'audit') and Path.cwd() == Path('/state')
    expected = document(Path('request.json'))
    witness = Witness()
    before = witness.sample(expected)
    server, status = start()
    proof = audit(status, expected)
    print('GX:ready')
    journal = recover(mode, server, proof, expected)
    assert witness.sample(expected) == before and server.poll() is None
    packet = dict(agent=proof, journal=journal, witness=before, backend=witness.requests(),
                  readiness=status['readiness_status'])
    print('GX:' + json.dumps(packet, separators=(',', ':')))
    # The host kills QEMU while both services are live. No shutdown or sync.
    sys.stdin.readline()


if __name__ == '__main__':
    main(sys.argv[1])
