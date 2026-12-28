"""Disposable single-agent host. Its only approved mutation is one fixed Gents fork."""

import hashlib
import json
import secrets
import socket
import subprocess as sp
import sys
from time import monotonic


ENDPOINT = 'http://127.0.0.1:9191/api/v0/graphql'
LIMIT = 6


class Refused(Exception):
    pass


def require(test, reason='Session changed'):
    if not test:
        raise Refused(reason)


def cli(*args, send=False):
    command = ['/gents', *args]
    if not send:
        command.extend(['--graphql', ENDPOINT])
    result = sp.run(command, stdin=sp.DEVNULL, stdout=sp.PIPE, timeout=45 if send else 5, check=True)
    return result.stdout.decode().strip() if send else json.loads(result.stdout)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def transcript(node, agent, source):
    # Internal title requests are not user messages. Session previews aren't a transcript either.
    query = {'session_id': {'_eq': source}, 'admission_kind': {'_eq': 'client'}}
    data = cli('utils', 'data', 'query', 'find', '--collection', 'AgentRequest', '--field', 'request_id',
               '--filter', json.dumps(query), '--limit', str(LIMIT + 1))
    require(not data['truncated'] and len(data['results']) <= LIMIT, 'Outside study limits')
    turns = []
    for request in data['results']:
        rid = request['request_id']
        projection = cli('utils', 'debug', 'trace', 'project', '--projection', 'atif', '--format', 'native-json',
                         '--request-id', rid, '--scope-node-did', node, '--scope-agent-did', agent,
                         '--scope-session-id', source)
        metrics = projection['final_metrics']
        extra = metrics['extra']
        steps = projection['steps']
        require(projection['session_id'] == source and extra['request_id'] == rid and
                extra['lifecycle_state'] == 'completed' and extra['inference_call_count'] == 1 and
                extra['tool_call_count'] == 0 and [s['source'] for s in steps] == ['user', 'user', 'agent'] and
                steps[1]['message'].startswith('<context>') and steps[2]['extra']['gents_role'] == 'assistant',
                'Not a completed text exchange')
        prompt, answer = steps[0]['message'], steps[2]['message']
        require(0 < len(prompt) <= 160 and 0 < len(answer) <= 1000, 'Outside study limits')
        turns.append(dict(request=rid, prompt=prompt, answer=answer, sequence=steps[2]['extra']['message_sequence'],
                          tokens=[metrics['total_prompt_tokens'], metrics['total_completion_tokens']],
                          wire=projection['extra']['rendered_captures'][0]['source']))
    return sorted(turns, key=lambda t: t['sequence'])


class Host:
    def __init__(self, node, agent, source):
        self.node, self.agent, self.source = node, agent, source

    def read(self, creating=False):
        status = cli('status', '--output', 'json')
        require(status['node_did'] == self.node and status['default_agent_did'] == self.agent and
                status['runnable_agent_count'] == 1, 'Wrong node or agent unavailable')
        sessions = cli('sessions', 'list', '--output', 'json')['items']
        if creating:
            require(not self.source and len(sessions) == 1)
            self.source = sessions[0]['session_id']
        turns, child, requester = [], '', ''
        if self.source:
            doc = cli('sessions', 'show', self.source)
            requester = doc['requester_did']
            require(doc['node_did'] == self.node and doc['agent_did'] == self.agent and requester and
                    doc['state'] == 'open' and doc['session_id'] == self.source and not doc.get('provenance'))
            turns = transcript(self.node, self.agent, self.source)
            require(turns and doc['request_count'] == len(turns) and
                    doc['observation']['latest_request']['request_id'] == turns[-1]['request'])
            for item in sessions:
                if item['session_id'] != self.source:
                    require(not child and item['requester_did'] == requester and item['agent_did'] == self.agent and
                            item.get('provenance', {}).get('fork') == {'at_user_turn': 1, 'source_session_id': self.source})
                    child = item['session_id']
        require(len(sessions) == int(bool(self.source)) + int(bool(child)))
        view = dict(session=self.source, turns=turns, child=child)
        view['revision'] = digest([self.node, self.agent, requester, view])
        return view, requester

    def exchange(self, stream):
        pending = None
        while raw := stream.readline(2049):
            if len(raw) > 2048 or not raw.endswith(b'\n'):
                return
            msg = json.loads(raw)
            op = msg.get('op')
            previous, pending = pending, None  # every new command consumes the old review
            if op in ('deny', 'allow'):
                require(previous is not None and previous[0] == msg.get('ticket') and
                        monotonic() < previous[1], 'No current review')
            view, requester = self.read()
            if op != 'open':
                require(msg.get('session') == self.source and msg.get('revision') == view['revision'])
            if op == 'send':
                prompt = msg['prompt']
                require(type(prompt) is str and prompt.isprintable() and 0 < len(prompt.strip()) <= len(prompt) <= 160 and
                        len(view['turns']) < LIMIT, 'Outside study limits')
                args = ['--continue', self.source] if self.source else []
                answer = cli(*args, '-p', prompt, send=True)
                before = view['turns']
                view, requester = self.read(creating=not self.source)
                last = view['turns'][-1]
                require(view['turns'][:-1] == before and last['prompt'] == prompt and last['answer'].strip() == answer,
                        'Inspect session before sending again')
            elif op == 'review':
                require(len(view['turns']) >= 2 and not view['child'])
                pending = (secrets.token_hex(16), monotonic() + 30, view['revision'])
                view['ticket'] = pending[0]
            elif op == 'allow':
                require(view['revision'] == previous[2] and monotonic() < previous[1], 'Review expired or changed')
                result = cli('sessions', 'fork', '--from', self.source, '--at-user-turn', '1', '--requester-did', requester)
                view, _ = self.read()
                require(view['child'] == result['session_id'] and result['source_session_id'] == self.source and
                        result['copied_messages'] == 2 and result['fork_at_user_turn'] == 1, 'Inspect fork outcome')
            else:
                require(op in ('open', 'deny'), 'Unsupported operation')
            stream.write(json.dumps(dict(op=op, **view)).encode() + b'\n')


def main():
    host = Host(*sys.argv[1:])
    with socket.socket(socket.AF_UNIX) as server:
        server.bind('/wire/chat')
        server.listen(1)
        while True:
            client, _ = server.accept()
            with client, client.makefile('rwb', buffering=0) as stream:
                client.settimeout(120)
                try:
                    try:
                        host.exchange(stream)
                    except Refused as exc:
                        stream.write(json.dumps({'error': str(exc)}).encode() + b'\n')
                    except (sp.SubprocessError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
                        print(exc, file=sys.stderr)
                        stream.write(b'{"error":"Check Gents before retrying"}\n')
                except (ConnectionError, TimeoutError):
                    pass  # No automatic retry of an interrupted send or fork.


if __name__ == '__main__':
    main()
