"""Opt-in, loopback-only OMP session qualification using a pinned local model."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import unittest

from archive import KEYRING, isolated_keyring
from local_inference import start_model
from omp_history import HistoryDesk
from runtime import stop

OMP = os.environ.get('GENTRIX_TEST_OMP')
MODEL = os.environ.get('GENTRIX_TEST_GENTS_MODEL')


@unittest.skipUnless(OMP and MODEL and KEYRING, 'requires OMP 19.9.0, isolated keyring, llama.cpp and Qwen')
class NativeHistory(HistoryDesk):
    def setUp(self):
        self.assertEqual([name for _, name in socket.if_nameindex()], ['lo'])
        self.assertTrue(Path(OMP).is_absolute())
        with open(OMP, 'rb') as stream:
            self.assertEqual(hashlib.file_digest(stream, 'sha256').hexdigest(),
                             '567e8faef49761125e8ac6e0e6c02b299c2ca38d9d696f151d130da4d577d142')
        super().setUp()
        self.project = self.root / 'same folder'
        self.project.mkdir(mode=0o700)
        agent = self.root / '.omp/agent'
        agent.mkdir(mode=0o700, parents=True)
        (agent / 'models.yml').write_text('''providers:
  private-local:
    baseUrl: http://127.0.0.1:8080/v1
    api: openai-completions
    auth: none
    models:
      - id: local
        name: Local
        contextWindow: 12288
        maxTokens: 128
        reasoning: false
        input: [text]
''')
        self.model = start_model(self, MODEL)

    def record(self, session, prompt, *, desktop=False):
        # No profile, checkout, bus, CLI settings or account inherited from the caller.
        args = ['--print', '--offline', '--untrusted-project', '--cwd', str(self.project),
                '--session-dir', str(self.sessions), '--session-id', session, '--no-tools', '--no-extensions',
                '--no-skills', '--no-rules', '--no-context-files', '--no-title', '--no-lsp', '--approval-mode',
                'always-ask', '--model', 'private-local/local', '--system-prompt', 'Give a one-word answer.',
                '--max-time', '20', prompt]
        if desktop:
            origin = self.cli('open', '--', '/bin/cat')
            tools = self.root / 'agent tools'
            tools.mkdir(mode=0o700)
            program = tools / 'omp'
            program.symlink_to(OMP)
            env = dict(self.env, PATH=str(tools), QT_QPA_PLATFORM='offscreen')
            sp.run([self.bin / 'gentrix-qt-test', '--agent-omp', origin, program, json.dumps(args)],
                   cwd=self.root, env=env, check=True, timeout=35)
            pane, = [job['target']['pane'] for job in json.loads(self.cli('list')) if job['target']['pane'] != origin]
            self.assertEqual(self.cli('capture', origin), 'untouched')
            self.assertEqual(self.status(origin)['grants']['writer']['generation'], '1')
        else:
            pane = self.cli('open', '--cwd', self.root, '--', OMP, *args)
        address = json.loads(self.cli('address', pane))
        scope = dict(task=address['task'], target=address['target'])
        result = sp.run([self.bin / 'gentrix', 'wait', pane, '30'], cwd=self.root, env=self.env, capture_output=True,
                        check=True, timeout=35)
        state = json.loads(result.stdout)
        if state['exit'] != 0:
            self.fail(f"OMP exited {state['exit']}: {self.cli('capture', pane)}")
        path, = self.sessions.glob(f'*_{session}.jsonl')
        info = self.scan(path)
        source = info['source']
        self.assertEqual((source['cwd'], source['session']), (str(self.project), session))
        leaf = info['active']
        self.assertIn(leaf, [head['leaf'] for head in info['heads']])
        page = self.omp('read', dict(source=source, leaf=leaf))
        self.assertEqual([item['text'] for item in page['items'] if item['kind'] == 'user'], [prompt])
        answers = [item for item in page['items'] if item['kind'] == 'assistant']
        self.assertTrue(answers and answers[-1]['text'].strip())
        return scope, path, page

    def test_start_agent_reviews_and_opens_one_real_offline_conversation(self):
        scope, path, page = self.record('019ddfca-7231-7002-9cc1-98541fdd58c3', 'What color is snow?', desktop=True)
        self.assertEqual(set(self.sessions.glob('*.jsonl')), {path})
        self.assertIsNone(self.omp('linked', scope)['link'])
        # OMP may append non-message records after the final answer.
        answer = next(item['text'] for item in reversed(page['items']) if item['kind'] == 'assistant')
        terminal = self.cli('capture', scope['target']['pane'])
        self.assertIn(' '.join(answer.split()), ' '.join(terminal.split()))
        self.assertEqual(json.loads(self.cli('reminders')), dict(reminders=[]))

    def test_two_real_conversations_in_one_folder_keep_separate_ends_offline(self):
        older = self.record('019ddfca-7110-7001-9cc1-98541fdd58c2', 'What color is grass?')
        newer = self.record('019ddfca-7111-7002-9cc1-98541fdd58c3', 'How many legs does a cat have?')
        stop(self.model)
        self.assertNotEqual(older[0], newer[0])
        self.assertNotEqual(older[2]['source']['identity'], newer[2]['source']['identity'])
        isolated_keyring(self)
        original = {path: path.read_bytes() for _, path, _ in (older, newer)}
        for scope, _, page in (older, newer):
            current = self.omp('linked', scope)
            self.assertIsNone(current['link'])
            request = dict(scope=scope, revision=current['revision'], source=page['source'], leaf=page['head']['leaf'])
            proposal = self.omp('link-review', request, *self.instance())
            self.assertEqual(proposal['link']['cut'], page['cut'])
            self.apply(request, proposal)
        stop(self.node)
        stop(self.keeper)
        index = json.loads(self.cli('omp', 'references'))
        self.assertCountEqual([row['scope'] for row in index['entries']], [older[0], newer[0]])
        for scope, path, page in (older, newer):
            checked = self.omp('check', dict(scope=scope, revision=index['revision']))['link']
            self.assertEqual(checked['source']['path'], str(path))
            self.assertEqual(checked['cut'], page['cut'])
            self.assertEqual(self.omp('read', dict(source=checked['source'], leaf=checked['head']['leaf'])), page)
            self.assertEqual(path.read_bytes(), original[path])
        self.assertEqual(set(self.sessions.glob('*.jsonl')), set(original))


if __name__ == '__main__':
    unittest.main(verbosity=2)
