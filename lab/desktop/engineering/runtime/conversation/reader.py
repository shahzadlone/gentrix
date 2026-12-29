"""One display-free rc8 transaction. Only an explicit send carries editor text."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ownership.gents import trial


class Reader(trial.Node):
    def __init__(self, workspace):
        # Attach to a running node, never initialize one from the desktop.
        self.node = workspace['nodeDid']
        self.agent = workspace['agentDid']
        self.session = workspace['sessionId']
        self.requester = workspace['requesterDid']

    def inspect(self):
        doc = self.session_doc()
        assert doc['requester_did'] == self.requester and doc['state'] == 'open'
        return doc['request_count'], doc['observation']['latest_request']['request_id']

    def turn(self, rid):
        trace = self.query('utils', 'debug', 'trace', 'project', '--projection', 'atif',
                           '--format', 'native-json', '--request-id', rid,
                           '--scope-node-did', self.node, '--scope-agent-did', self.agent,
                           '--scope-session-id', self.session)
        scope = trace['agent']['extra']
        assert scope['node_did'] == self.node and scope['agent_did'] == self.agent
        state = trace['final_metrics']['extra']
        assert state['request_id'] == rid and trace['session_id'] == self.session
        assert state['lifecycle_state'] == 'completed' and state['tool_call_count'] == 0
        first = trace['steps'][0]
        assert first['source'] == 'user'
        answer, = [s for s in trace['steps'] if s['source'] == 'agent']
        assert answer['extra']['gents_role'] == 'assistant' and answer['message'].strip()
        return dict(id=rid, question=first['message'], answer=answer['message'])

    def transact(self, ids, send=None):
        # Bounded to a known prefix plus at most one new external turn. Don't
        # submit against a changed head or mistake a preview for a transcript.
        count, latest = self.inspect()
        if send is not None:
            assert send.strip() and (count, latest) == (len(ids), ids[-1])
            rid = self.submit(send)
            self.wait(rid)
            assert self.inspect() == (count + 1, rid)
            ids.append(rid)
        elif count == len(ids) + 1:
            ids.append(latest)
        else:
            assert (count, latest) == (len(ids), ids[-1])
        assert len(ids) == len(set(ids))
        rows = [self.turn(rid) for rid in ids]
        if send is not None:
            assert rows[-1]['question'] == send
        return rows


if __name__ == '__main__':
    if not __debug__ or os.getenv('DISPLAY') or os.getenv('XAUTHORITY'):
        raise RuntimeError('reader requires assertions and no display')
    with ExitStack() as stack:
        # Use the trial CLI sandbox, not its setup() which truncates gents.log.
        trial.GENTS = Path(os.environ['GENTS'])
        trial.log = stack.enter_context(Path('reader.log').open('ab'))
        request = json.load(sys.stdin)
        print(json.dumps(Reader(request.pop('workspace')).transact(**request)))
