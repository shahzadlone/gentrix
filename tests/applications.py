"""Interactive guests through real outer PTYs, using no user startup files."""
import json
import os
import shutil
import subprocess as sp
import unittest

from runtime import LocalDesk, stop, until


class Applications(LocalDesk):
    def start(self, name, *argv):
        program = shutil.which(name)
        self.assertIsNotNone(program, f'install {name} to qualify this guest')
        pane = self.cli('open', '--', program, *argv)
        fd, _ = self.attach(pane)
        return pane, fd

    def finish(self, pane):
        result = json.loads(self.cli('wait', pane, '5'))
        self.assertEqual((result['exit'], result['eof']), (0, True))

    def test_vim_wide_and_combining_input(self):
        pane, fd = self.start('vim', '-Nu', 'NONE', '-N', '-n', '-i', 'NONE', 'note.txt')
        until(fd, b'note.txt')
        os.write(fd, b'i')
        until(fd, b'INSERT')
        text = 'wide 日本 and e\u0301'
        os.write(fd, text.encode())
        until(fd, '日本'.encode())
        os.write(fd, b'\x1b:wq\r')
        self.finish(pane)
        self.assertEqual((self.root / 'note.txt').read_bytes(), (text + '\n').encode())

    def test_pager_and_repl(self):
        (self.root / 'lines').write_text(''.join(f'line-{i:03d}\n' for i in range(120)))
        pane, fd = self.start('less', 'lines')
        until(fd, b'line-000')
        os.write(fd, b'G')
        until(fd, b'line-119')
        os.write(fd, b'q')
        self.finish(pane)
        pane, fd = self.start('python3', '-q', '-i', '-S')
        until(fd, b'>>>')
        os.write(fd, b'6*7\r')
        until(fd, b'42')
        os.write(fd, b'raise SystemExit(0)\r')
        self.finish(pane)

    def test_nested_session_keeps_its_own_prefix_and_draft(self):
        socket = str(self.root / 'inner.sock')
        args = ('-S', socket, '-f', '/dev/null')
        program = shutil.which('tmux')
        self.assertIsNotNone(program, 'install tmux to qualify nested sessions')
        self.addCleanup(sp.run, [program, *args, 'kill-server'], env=self.env, cwd=self.root,
                        stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=4)
        pane, fd = self.start('tmux', *args, 'new-session', '-s', 'inner', '/bin/sh', '-i')
        until(fd, b'gx-ready>')
        pid = sp.check_output([program, *args, 'display-message', '-p', '#{pane_pid}'],
                              env=self.env, cwd=self.root, timeout=4).strip()
        os.write(fd, b'echo $$ multi')
        until(fd, b'echo $$ multi')
        # Ctrl+B d belongs to the nested mux, not the Gentrix attachment.
        os.write(fd, b'\x02d')
        self.finish(pane)
        self.assertFalse((self.root / 'receipt').exists())
        stop(self.node)
        self.node = self.service('gentrix-node')
        replacement, fd = self.start('tmux', *args, 'attach-session', '-t', 'inner')
        until(fd, b'echo $$ multi')
        os.write(fd, b'plexer >> receipt; exit\r')
        self.finish(replacement)
        self.assertEqual((self.root / 'receipt').read_bytes(), pid + b' multiplexer\n')


if __name__ == '__main__':
    unittest.main(verbosity=2)
