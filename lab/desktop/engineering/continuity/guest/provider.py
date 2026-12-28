"""Read a disposable local Gents node. No GUI, user commands or client-selected URLs."""

import hashlib
import json
from pathlib import Path
import secrets
import socket
import subprocess as sp
import sys


ENDPOINT = 'http://127.0.0.1:9191/api/v0/graphql'
CAPS = ['status', 'tools']


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def query(*args):
    # The only two call sites supply literals, never request values.
    result = sp.run(['/gents', *args, '--output', 'json', '--graphql', ENDPOINT],
                    stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL,
                    timeout=1.5, check=True)
    return json.loads(result.stdout)


def snapshot(node, tools):
    status = query('status')
    if digest(status['node_did']) != node:
        return {'error': 'identity'}
    if status['process_state'] != 'ready':
        return {'error': 'offline'}
    fields = [('process_state', 'Process'), ('readiness_status', 'Readiness'),
              ('runnable_agent_count', 'Runnable agents'),
              ('unavailable_agent_count', 'Unavailable agents'),
              ('agent_executor_queue_depth', 'Executor queue'),
              ('reconcile_phase', 'Reconcile'), ('p2p_transport', 'Peer transport')]
    rows = [[key, label, str(status[key])] for key, label in fields]
    if tools:
        documents = query('config', 'tools', 'list')['items']
        if len(documents) > 24:
            return {'error': 'limit'}
        for item in sorted(documents, key=lambda d: d['display_name']):
            if digest(item['node_did']) != node:
                return {'error': 'identity'}
            files = item.get('host', {}).get('files', {})
            rows.append([digest(item['_docID']), item['display_name'], files.get('mode', 'Not set')])
    return {'node': node, 'name': status['runtime_state']['node_name'], 'rows': rows}


def serve(stream, send, node):
    lease = None
    seq = 0
    while True:
        line = stream.readline(1025)
        if not line:
            return
        if len(line) > 1024 or not line.endswith(b'\n'):
            send(b'{"error":"limit"}\n')
            return
        try:
            req = json.loads(line)
        except (ValueError, RecursionError):
            req = None
        issue = None
        if not isinstance(req, dict):
            issue = 'format'
        elif type(req.get('v')) is not int or req['v'] != 1:
            issue = 'version'
        elif not lease:
            if set(req) != {'v', 'op', 'node', 'caps'} or req['op'] != 'attach':
                issue = 'attach'
            elif req['node'] != node:
                issue = 'identity'
            elif req['caps'] not in (['status'], CAPS):
                issue = 'scope'
            else:
                caps = req['caps']
                lease = secrets.token_hex(16)
        elif set(req) != {'v', 'op', 'lease', 'seq'}:
            issue = 'format'
        elif req['lease'] != lease or type(req['seq']) is not int or req['seq'] != seq:
            issue = 'stale'
        elif req['op'] not in caps:
            issue = 'scope'
        if issue:
            reply = {'error': issue}
        else:
            try:
                reply = snapshot(node, req['op'] == 'tools')
            except (sp.SubprocessError, KeyError, ValueError, TypeError):
                reply = {'error': 'offline'}
            if 'error' not in reply:
                reply.update(v=1, lease=lease, caps=caps, seq=seq, op=req['op'])
                seq += 1
        # Private trial telemetry deliberately excludes the lease and CLI output.
        print(reply.get('error', reply.get('op')), flush=True)
        encoded = json.dumps(reply, separators=(',', ':')).encode()
        if len(encoded) >= 8192:
            send(b'{"error":"limit"}\n')
            return
        send(encoded + b'\n')
        if 'error' in reply:
            return


def main(node):
    address = Path('/wire/guest')
    address.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(address))
        listener.listen(4)
        print('listening', flush=True)
        while True:
            conn, _ = listener.accept()
            with conn, conn.makefile('rb') as stream:
                conn.settimeout(30)
                try:
                    serve(stream, conn.sendall, node)
                except (ConnectionError, TimeoutError):
                    pass  # Client departed, including mid-read. Discard this lease.


if __name__ == '__main__':
    main(sys.argv[1])
