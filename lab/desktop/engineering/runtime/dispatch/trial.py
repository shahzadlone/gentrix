"""One admission loop, three local Gents agents, one two-slot llama.cpp server."""

from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from threading import Thread
from time import monotonic
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

from ownership.gents import review, trial
from dispatch.plot import timeline


PROMPTS = {
    'A1': 'Count from one to thirty in order, in decimal digits separated by spaces. Just the numbers. Do not use tools.',
    'B1': trial.PROMPT,
    'B2': trial.PROMPT,
    'A2': 'Reply with just one word: violet. Do not use tools.',
    'A3': 'Reply with just one word: blue. Do not use tools.',
    'A4': 'Reply with just one word: orange. Do not use tools.',
    'A5': 'Reply with just one word: red. Do not use tools.',
    'C1': 'Reply with just one word: robin. Do not use tools.',
    'C2': 'Reply with just one word: eagle. Do not use tools.',
}


class Decode(trial.Narrow):
    """Keep the ownership trial's two-choice write grammar and original SSE bytes."""

    def do_POST(self):
        assert self.path == '/v1/chat/completions'
        raw = self.rfile.read(int(self.headers['Content-Length']))
        data = json.loads(raw)
        last = data['messages'][-1]
        if last['role'] == 'tool' or last['content'] == trial.PROMPT:
            stream = self.rfile
            try:
                self.rfile = BytesIO(raw)
                super().do_POST()
            except (BrokenPipeError, ConnectionResetError):
                # Gents can drop its stream before the next upstream token arrives.
                self.server.disconnects += 1
            finally:
                self.rfile = stream
        else:
            assert last['role'] == 'user' and last['content'] in PROMPTS.values()
            self.server.text.append(last['content'])
            data.pop('tools', None)
            data.update(tool_choice='none', temperature=0, max_tokens=96)
            self.forward(json.dumps(data))


def active():
    with urlopen('http://127.0.0.1:8080/slots', timeout=5) as stream:
        slots = json.load(stream)
    assert len(slots) == 2
    return {s['id_task']: dict(slot=s['id'], prompt=s['n_prompt_tokens_processed'],
                                decoded=s['next_token'][0]['n_decoded'])
            for s in slots if s['is_processing']}


class Shared(trial.Node):
    def __init__(self, stack, model):
        init = json.loads(sp.check_output(trial.cli(
            'init', '--node-name', 'desk', '--tool-root', '/work', '--tool-package', 'write',
            '--backend-preset', 'llama-cpp', '--inference-url', 'http://127.0.0.1:8081/v1',
            '--model-name', 'qwen', '--openai-wire-api', 'chat-completions', '--max-concurrent', '2'),
            stderr=trial.log, timeout=15))
        assert init['init']['api_key'] is None
        self.node, self.agent = init['node_did'], init['default_agent_did']
        self.model = stack.enter_context(trial.running([
            *trial.sandbox(), '--setenv', 'HOME', '/tmp', '--chdir', '/tmp',
            '--setenv', 'LD_LIBRARY_PATH', '/ll', '--ro-bind', trial.WORK / 'll', '/ll',
            '--ro-bind', model, '/q.gguf', '/ll/llama-server', '--model', '/q.gguf',
            '--alias', 'qwen', '--host', '127.0.0.1', '--port', '8080', '--no-webui',
            '--ctx-size', '24576', '--parallel', '2', '--threads', '5', '--threads-batch', '5',
            '--batch-size', '64', '--ubatch-size', '64', '--seed', '2', '--temp', '0', '--predict', '128']))

        def healthy():
            assert self.model.poll() is None
            try:
                with urlopen('http://127.0.0.1:8080/health', timeout=1) as stream:
                    return json.load(stream)['status'] == 'ok'
            except URLError:
                return False

        trial.until(healthy, 'llama.cpp')
        self.proxy = stack.enter_context(ThreadingHTTPServer(('127.0.0.1', 8081), Decode))
        self.proxy.choices = self.proxy.disconnects = 0
        self.proxy.text = []
        Thread(target=self.proxy.serve_forever, daemon=True).start()
        stack.callback(self.proxy.shutdown)
        self.start(stack)
        self.agents = {'B': self.agent}
        for space in 'AC':
            clone = self.query('config', 'agent', 'clone', self.agent, '--display-name', space,
                               '--profile-id', init['inference_profile_id'])
            assert clone['admitted'] and clone['committed']
            self.agents[space] = clone['agent_did']
        assert len(set(self.agents.values())) == 3
        self.query('config', 'workspace-root', 'set', '--node-did', self.node, '--path', '/work',
                   *(arg for did in self.agents.values() for arg in ('--reader-agent', did)))
        trial.until(lambda: self.query('status', '--output', 'json')['runnable_agent_count'] == 3,
                    'three local agents')
        self.sessions = {space: str(uuid4()) for space in self.agents}
        self.session = self.sessions['B']
        self.audit = trial.Audit(stack)

    def identity(self, space):
        return dict(node_did=self.node, agent_did=self.agents[space], session_id=self.sessions[space])

    def send(self, space, prompt):
        args = dict(cwd='/work', initial_title=dict(text='Space ' + space, source='user'))
        submitted = self.query('utils', 'debug', 'request', 'submit', '--no-wait',
                               '--input', json.dumps(args), '--agent-did', self.agents[space],
                               '--session-id', self.sessions[space], '--content', prompt)
        assert self.identity(space).items() <= submitted.items()
        return submitted['request_id']

    def allow(self, rid):
        trial.until(lambda: list(trial.QUEUE.glob('*.json')), 'write question', 35)
        call, _ = self.trace(rid, 'processing')
        assert call['extra']['status'] == 'running' and not self.audit.read_events()
        assert call['arguments'] == dict(path='/work/leaf.txt', content='maple')
        assert not trial.TARGET.exists() and self.session_doc()['requester_did'] == self.workspace['requesterDid']
        question = review.inspect(self.scope, call, False, trial.QUEUE)
        assert review.answer(question, True, trial.QUEUE, trial.HOME / '.plugin-approvals.lock',
                             lambda: self.runtime.poll() is None) == 'once'
        return question['id'], call['tool_call_id']

    def finish(self, job, rid):
        if job == 'B2':
            question, tool = self.allow(rid)
        reply = self.query('utils', 'debug', 'response', 'wait', rid, '--timeout-secs', '22')
        req, out = reply['request'], reply['output']
        assert (self.identity(job[0]) | dict(request_id=rid)).items() <= req.items()
        doc = self.query('utils', 'debug', 'request', 'show', rid, '--output', 'json')
        assert len(doc['tool_calls']) == int(job == 'B2')
        result = dict(state=req['lifecycle_state'], kind=out['kind'])
        if job == 'B1':
            assert result == dict(state='interrupted', kind='terminal_no_message')
            return result
        assert result == dict(state='completed', kind='terminal_message')
        assert out['header']['request_doc_id'] == req['request_doc_id']
        assert out['header']['session_id'] == req['session_id'] and out['message']['role'] == 'assistant'
        block, = out['message']['content']
        text = result['reply'] = block['text'].strip()
        assert text, job
        if job == 'A1':
            assert text.split() == [str(i) for i in range(1, 31)], text
        elif job == 'B2':
            call, observation = self.trace(rid, 'completed')
            assert call['tool_call_id'] == tool and observation['extra']['status'] == 'completed'
            receipt = json.loads(observation['content'].splitlines()[0].removeprefix('gents_fs: '))
            witness = self.audit.sample()
            assert receipt['ok'] and receipt['created'] and receipt['resolved_path'] == '/work/leaf.txt'
            assert witness['events'] == ['create', 'modify', 'close-write']
            assert receipt['content_hash'] == 'sha256:' + witness['sha256']
            assert receipt['bytes_written'] == witness['bytes'] == 5
            assert trial.TARGET.read_text() == call['arguments']['content'] == 'maple'
            result.update(question=question, tool=tool, witness=witness)
        else:
            assert text.lower().rstrip('.') == PROMPTS[job].split(': ')[1].split('.')[0], (job, text)
        return result


class Dispatch:
    """The only submitter. One outstanding request per space; rotate on each start."""

    def __init__(self, node, pool):
        self.node, self.pool = node, pool
        self.capacity = dict(running=2, waiting=5, per_space=3)
        self.cursor = deque('ABC')
        self.queues = {space: deque() for space in self.cursor}
        self.running, self.jobs, self.events = {}, {}, []
        self.origin = monotonic()

    def ms(self):
        return round(1000 * (monotonic() - self.origin), 3)

    def waiting(self):
        return sum(map(len, self.queues.values()))

    def record(self, action, job):
        self.events.append(dict(ms=self.ms(), action=action, job=job,
                                running=len(self.running), waiting=self.waiting()))
        return action

    def offer(self, space, job, prompt):
        if job in self.jobs:
            return self.record('duplicate', job)
        queue = self.queues[space]
        if len(queue) == self.capacity['per_space']:
            return self.record('space full', job)
        if self.waiting() == self.capacity['waiting']:
            return self.record('queue full', job)
        queue.append(job)
        self.jobs[job] = dict(space=space, prompt=prompt, enqueued=self.ms())
        self.record('queued', job)
        self.pump()
        return 'accepted'

    def pump(self):
        while len(self.running) < self.capacity['running'] and self.waiting():
            for space in self.cursor:
                if self.queues[space] and space not in self.running:
                    break
            else:
                return
            self.cursor.rotate(-self.cursor.index(space) - 1)
            job = self.queues[space].popleft()
            row = self.jobs[job]
            row['start'] = self.ms()
            rid = row['request'] = self.node.send(space, row['prompt'])
            self.running[space] = (job, self.pool.submit(self.node.finish, job, rid))
            self.record('sent', job)

    def cancel(self, owner, job):
        row = self.jobs[job]
        if row['space'] != owner:
            return self.record('foreign cancellation refused', job)
        if job in self.queues[owner]:
            self.queues[owner].remove(job)
            row.update(state='withdrawn', end=self.ms())
            return self.record('withdrawn', job)
        if owner not in self.running or self.running[owner][0] != job or 'cancel' in row:
            return self.record('not running', job)
        assert 'task' in row, 'running cancellation requires a witnessed model task'
        row['cancel'] = self.ms()
        response = self.node.query('utils', 'debug', 'request', 'interrupt', row['request'],
                                   '--output', 'json', '--wait', '--timeout', '12s')
        assert (self.node.identity(owner) | dict(request_id=row['request'])).items() <= response.items()
        assert response['terminal'] and response['lifecycle_state'] == 'interrupted'
        assert response['cause'] == 'userCancelled' and not response['already_interrupted']
        row.update(terminal=self.ms(), cause=response['cause'])
        self.record('interrupted', job)

        # An interrupt acknowledgement isn't a model fence. Only recycle a
        # permit after both terminal output and retirement of the observed task.
        def retired():
            before = self.ms()
            if row['task'] not in active():
                return True
            row['last_active'] = before

        trial.until(retired, 'model task release', 25)
        row['vacant'] = self.ms()
        return self.record('retired', job)

    def drain(self):
        while self.running:
            completed, _ = wait([task for _, task in self.running.values()], timeout=45,
                                return_when=FIRST_COMPLETED)
            assert completed
            for space, (job, task) in list(self.running.items()):
                if task in completed:
                    self.jobs[job].update(task.result(), end=self.ms())
                    del self.running[space]
                    self.record('released', job)
            self.pump()
        assert not self.waiting()


def exercise(Lab, stack, STAGE, MODEL, ROOT, OUT, call, do, pane, output):
    trial.setup(stack, Path(os.environ['GENTS']), MODEL, Path(sys.argv[3]), OUT)
    node = Shared(stack, MODEL)
    with ThreadPoolExecutor(2) as pool:
        broker = Dispatch(node, pool)

        def offer(job):
            return broker.offer(job[0], job, PROMPTS[job])

        # No title inference (explicit user titles). Observe the first model task
        # before admitting the second, so the two slot IDs can be attributed.
        assert not active() and offer('A1') == 'accepted'
        first, = trial.until(active, 'first task')
        requester = node.query('sessions', 'show', node.sessions['A'])['requester_did']
        node.workspace = dict(nodeDid=node.node, agentDid=node.agent, sessionId=node.session,
                              requesterDid=requester, path='/work')
        node.configure(1)
        assert offer('B1') == 'accepted'
        samples = []

        def overlap():
            before = broker.ms()
            pair = active()
            if len(pair) == 2:
                other, = pair.keys() - {first}
                a, b = pair[first], pair[other]
                samples.append(dict(before=before, after=broker.ms(), A=a, B=b))
                if (a['decoded'] > samples[0]['A']['decoded'] and
                        b['prompt'] > samples[0]['B']['prompt'] and not b['decoded']):
                    return other

        second = trial.until(overlap, 'overlapping decode and prefill', 20)
        assert samples[-1]['before'] > samples[0]['after'] and node.proxy.choices == 1
        broker.jobs['A1']['task'], broker.jobs['B1']['task'] = first, second
        for job in ('A2', 'A3', 'A4'):
            assert offer(job) == 'accepted'
        assert offer('A5') == 'space full'
        assert offer('B2') == offer('C1') == 'accepted'
        assert offer('C2') == 'queue full'
        assert broker.cancel('C', 'A3') == broker.cancel('C', 'B1') == 'foreign cancellation refused'
        assert broker.cancel('A', 'A3') == 'withdrawn'
        assert offer('C2') == 'accepted'
        assert broker.cancel('B', 'B1') == 'retired'
        assert offer('B1') == 'duplicate'
        before_write = node.audit.sample()
        assert not before_write['events'] and before_write['bytes'] is None
        assert not list(trial.QUEUE.glob('*.json'))
        broker.drain()

    order = [e['job'] for e in broker.events if e['action'] == 'sent']
    assert order[:3] == ['A1', 'B1', 'C1'] and set(order) == PROMPTS.keys() - {'A3', 'A5'}
    assert order.index('A2') < order.index('A4') and order.index('C1') < order.index('C2')
    assert len({broker.jobs[j]['request'] for j in order}) == len(order)
    assert sorted(node.proxy.text) == sorted(PROMPTS[j] for j in order if PROMPTS[j] != trial.PROMPT)
    assert node.proxy.choices == 2 and not active() and node.runtime.poll() is None
    assert not list(trial.QUEUE.glob('*.json')) and not list(trial.QUEUE.glob('*.decision'))
    assert not node.audit.read_events() and list(trial.ROOT.iterdir()) == [trial.TARGET]
    counts = {}
    for space, session in node.sessions.items():
        doc = node.query('sessions', 'show', session)
        assert node.identity(space).items() <= doc.items() and doc['requester_did'] == requester
        counts[space] = doc['request_count']
        assert counts[space] == sum(j.startswith(space) for j in order)
    shot = timeline(trial.VT, OUT / 'images', order, broker.jobs)
    return dict(capacity=broker.capacity, order=order, events=broker.events, jobs=broker.jobs,
                node=node.node, agents=node.agents, sessions=node.sessions, requests=counts,
                samples=samples, disconnects=node.proxy.disconnects, before_write=before_write,
                overlap_ms=round(samples[-1]['before'] - samples[0]['after'], 3),
                write_prompts=node.proxy.choices, shots=[shot])
