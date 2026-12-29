"""Interactive guests through real outer PTYs, using no user startup files."""
import json
import os
import signal
import shutil
import subprocess as sp
import termios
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

    def test_rescue_styles_are_local_and_concealed_cells_never_reach_the_outer_pty(self):
        code = r"""import os, tty
tty.setraw(0)
os.write(1, b'\x1b]2;unsafe-title\x07\x1b]52;c;Y2xpcA==\x07'
            b'\x1b]8;;https://unsafe.example\x1b\\link\x1b]8;;\x1b\\ '
            b'\x1b[1;3;4;7;9;38;2;255;0;0;48;2;8;8;8m' +
            '日e\u0301'.encode() + b'\x1b[0m!\x1b[8mhidden\x1b[0mready')
os.read(0,1)
"""
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', code)
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        before = self.status(pane)['grants']
        for term, env, style in [
            ('xterm-256color', dict(COLORTERM='truecolor'), b';38;2;255;0;0;48;2;8;8;8'),
            ('xterm-256color', {}, b';38;5;196;48;5;232'),
            ('xterm-256color', dict(NO_COLOR='1', COLORTERM='24bit'), b''),
            ('dumb', {}, None),
        ]:
            with self.subTest(term=term, env=env):
                self.env.pop('COLORTERM', None)
                self.env.pop('NO_COLOR', None)
                self.env.update(env, TERM=term)
                fd, watcher = self.attach(pane, '--read-only')
                raw = until(fd, b'ready')
                self.assertIn(b'link ', raw)
                for unsafe in (b'hidden', b'unsafe', b'Y2xpcA', b'\x1b]'):
                    self.assertNotIn(unsafe, raw)
                text = '日e\u0301'.encode()
                if style is None:
                    self.assertIn(text + b'!      ready', raw)
                else:
                    self.assertIn(b'\x1b[0;1;3;4;7;9' + style + b'm' + text + b'\x1b[0m!', raw)
                os.write(fd, b'\x1d')
                self.assertEqual(watcher.wait(timeout=3), 0)
        self.assertEqual(self.status(pane)['grants'], before)
        self.cli('send', pane, data=b'x')
        self.finish(pane)

    def test_rescue_damage_and_local_resize_follow_the_cursor_not_a_size_grant(self):
        code = r"""import os, tty
tty.setraw(0)
os.write(1, b'unchanged\x1b[4;1Hreplace-me\x1b[6;1H' + '日ABC'.encode())
os.read(0,1)
os.write(1, b'\x1b[4;1H\x1b[2Kdone\x1b[6;6H')
os.read(0,1)
"""
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', code)
        self.cli('wait-output', pane, '3', '--screen', 'replace-me')
        fd, writer = self.attach(pane)
        shown = b'\x1b[?25h'
        self.assertIn(b'replace-me', until(fd, b'\x1b[6;6H' + shown))
        before = self.status(pane)
        os.write(fd, b'x')
        damage = until(fd, b'\x1b[6;6H' + shown)
        self.assertIn(b'\x1b[4;1H\x1b[2Kdone', damage)
        self.assertNotIn(b'unchanged', damage)
        self.assertNotIn(b'\x1b[2J', damage)
        # openpty() did not make this subprocess a foreground process group.
        quiet = self.status(pane)['frame']
        termios.tcsetwinsize(fd, (2, 5))
        writer.send_signal(signal.SIGWINCH)
        small = until(fd, b'\x1b[2;5H' + shown)
        self.assertIn(b'\r\n ABC', small)
        self.assertNotIn('日'.encode(), small)
        self.assertNotIn(b'done', small)
        termios.tcsetwinsize(fd, (24, 80))
        writer.send_signal(signal.SIGWINCH)
        restored = until(fd, b'\x1b[6;6H' + shown)
        self.assertIn(b'unchanged', restored)
        self.assertIn(b'done', restored)
        self.assertIn('日ABC'.encode(), restored)
        after = self.status(pane)
        self.assertEqual(after['frame'], quiet)
        for field in ('size', 'grants', 'pid'):
            self.assertEqual(after[field], before[field])
        os.write(fd, b'y')
        self.finish(pane)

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
