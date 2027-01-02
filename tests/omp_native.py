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

    def record(self, session, prompt):
        # No profile, checkout, bus, CLI settings or account inherited from the caller.
        pane = self.cli('open', '--cwd', self.root, '--', OMP, '--print', '--offline', '--untrusted-project',
                        '--cwd', self.project, '--session-dir', self.sessions, '--session-id', session,
                        '--no-tools', '--no-extensions', '--no-skills', '--no-rules', '--no-context-files',
                        '--no-title', '--no-lsp', '--approval-mode', 'always-ask', '--model', 'private-local/local',
                        '--system-prompt', 'Give a one-word answer.', '--max-time', '20', prompt)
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
