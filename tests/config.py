"""No service, remote access or shell dispatch is needed to review a profile."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import pty
import shutil
import signal
import subprocess as sp
import tempfile
import unittest

from runtime import BIN, LocalDesk, until

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples/gentrix.toml'
FIRST = b'# first\r\nschema = 1\r\n[navigation]\r\npark_seconds = 77 # retained\r\n'
NEXT = b'schema=1\n[navigation]\npark_seconds="unlimited"\n'


class Config(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(prefix='gx-profile-')
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.env = dict(HOME=home.name, XDG_CONFIG_HOME=str(self.home / 'custom settings'))
        self.path = Path(self.env['XDG_CONFIG_HOME']) / 'gentrix/gentrix.toml'

    def invoke(self, *args, data=b''):
        return sp.run([BIN / 'gentrix', 'config', *args], env=self.env, cwd=self.home,
                      input=data, capture_output=True, timeout=4)

    def config(self, *args, data=b'', failure=None):
        result = self.invoke(*args, data=data)
        if failure is not None:
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn(failure, result.stderr.decode())
            self.assertFalse(result.stdout)
            return result.stderr.decode()
        self.assertEqual(result.returncode, 0, (args, result.stderr))
        return json.loads(result.stdout)

    def apply(self, data):
        review = self.config('plan', '-', data=data)
        return self.config('apply', '-', review['plan'], data=data)

    def completions(self, *args, refused=None):
        result = sp.run([BIN / 'gentrix', 'completions', *args], env=self.env, cwd=self.home,
                        capture_output=True, timeout=4)
        if refused:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout), {'refused': refused})
            return
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return result.stdout

    def programs(self, command=None):
        args = [BIN / 'gentrix', 'programs']
        data = b''
        if command is not None:
            args.append('--stdin')
            data = json.dumps({'command': command}).encode()
        result = sp.run(args, env=self.env, cwd=self.home, input=data, capture_output=True, timeout=4)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return json.loads(result.stdout)

    def test_programs_search_is_private_ordered_and_never_executes_a_known_name(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'private invalid profile')
        marker = self.home / 'must not run'
        def install(directory, name, mode=0o700):
            path = self.home / directory / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(f'#!/bin/sh\necho "$@" > "{marker}"\n')
            path.chmod(mode)
            return path
        install('.', 'gents')
        install('relative', 'gents')
        first = install('one', 'gents', 0o600)
        second = install("two's tools", 'gents')
        extra = install('three', 'gents')
        custom = install("two's tools", "literal ; $(bad) ' cmd")
        install('one', 'claude', 0o600)
        (first.parent / 'pi').mkdir()
        (first.parent / 'omp').symlink_to(first.parent / 'omp')
        (first.parent / 'opencode').symlink_to(extra)
        os.mkfifo(first.parent / 'gemini', 0o700)
        self.env['PATH'] = os.pathsep.join(('', '.', 'relative', '/bad\u202eplace', '/private\udcff',
            str(first.parent), str(second.parent), str(second.parent) + '/', str(extra.parent)))
        self.env['GENTRIX_GENTS_RC8'] = '/different/private/native'
        report = self.programs()
        self.assertEqual((report['source'], report['skipped'], report['pathAvailable']), ('client', 5, True))
        self.assertNotIn('private', str(report))
        rows = {r['command']:r for r in report['programs']}
        self.assertEqual(set(rows['gents']), {'name', 'command', 'status', 'path', 'alternatives'})
        self.assertEqual((rows['gents']['path'], rows['gents']['alternatives']), (str(second), 1))
        self.assertEqual(rows['opencode']['path'], str(first.parent / 'opencode'))
        for key, status in [('claude','notExecutable'), ('pi','notExecutable'), ('gemini','notExecutable'),
                            ('codex','missing'), ('omp','unavailable')]:
            self.assertEqual((rows[key]['status'], rows[key]['path']), (status, None))
        self.assertEqual(self.programs(custom.name)['programs'][0]['path'], str(custom))
        first.chmod(0o700)
        row, = self.programs('gents')['programs']
        self.assertEqual((row['path'], row['alternatives']), (str(first), 2))
        self.assertFalse(marker.exists())
        self.assertEqual(self.path.read_bytes(), b'private invalid profile')
        self.assertFalse((self.home / 'gentrix').exists())

    def test_programs_absolute_check_survives_absent_truncated_or_unsafe_search(self):
        exe = self.home / 'codex'
        exe.symlink_to('/bin/true')
        for path, skipped in [(None, 0), ('', 1), ('.:../other', 2)]:
            if path is not None:
                self.env['PATH'] = path
            result = self.programs('codex')
            self.assertEqual((result['pathAvailable'], result['skipped']), (path is not None, skipped))
            self.assertEqual(result['programs'][0]['status'], 'unavailable')
            exact = self.programs(str(exe))
            self.assertEqual(exact['skipped'], 0)
            self.assertEqual(exact['programs'][0]['path'], str(exe))
        self.env['PATH'] = ':'.join([str(self.home / str(n)) for n in range(64)] + [str(self.home)])
        result = self.programs('codex')
        self.assertEqual(result['skipped'], 1)
        self.assertIsNone(result['programs'][0]['path'])
        self.env['PATH'] = self.env['PATH'].split(':', 1)[1]
        self.assertEqual(self.programs('codex')['programs'][0]['path'], str(exe))
        exe.unlink()
        self.assertEqual(self.programs(str(exe))['programs'][0]['status'], 'missing')

    def test_programs_reject_ambiguous_commands_and_never_echo_a_bad_path(self):
        bad = [json.dumps(dict(command=c)).encode() for c in ('', '.', '..', './private', '../private',
               'bin/private', 'private\x00', 'private\u202e', 'private\n', 'é' * 2048)]
        bad += [b'{"command":"private","command":"other"}', b'{"command":"private","args":[]}',
                b'{"command":"private"} {}', b' ' * 32768 + b'{"command":"private"}']
        for args, data in [(['--stdin'], d) for d in bad] + [(['private'], b''), (['--stdin', 'private'], b'')]:
            result = sp.run([BIN / 'gentrix', 'programs', *args], env=self.env, cwd=self.home,
                            input=data, capture_output=True, timeout=4)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b'')
            self.assertNotIn(b'private', result.stderr)

    def test_completion_install_pins_script_and_directory_without_touching_a_profile(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'broken private profile')
        dot = self.home / '.bashrc'
        dot.write_bytes(b'private shell initialization')
        folder = self.home / 'completion files'
        folder.mkdir(mode=0o700)
        script = self.completions('bash')
        self.assertNotIn(b'private', script)
        plan = json.loads(self.completions('bash', 'review', folder))
        self.assertFalse(list(folder.iterdir()))
        self.completions('zsh', 'install', folder, plan['review'], refused='stale')
        folder.rename(self.home / 'before')
        folder.mkdir(mode=0o700)
        self.completions('bash', 'install', folder, plan['review'], refused='stale')
        self.assertFalse(list(folder.iterdir()))
        folder.chmod(0o777)
        self.completions('bash', 'review', folder, refused='denied')
        folder.chmod(0o700)
        plan = json.loads(self.completions('bash', 'review', folder))
        target = folder / 'gentrix'
        target.symlink_to(dot)
        self.completions('bash', 'install', folder, plan['review'], refused='conflict')
        self.assertTrue(target.is_symlink())
        for args in (['sh'], ['bash', 'install', folder], ['bash', 'review', folder, 'extra']):
            result = sp.run([BIN / 'gentrix', 'completions', *args], cwd=self.home, env=self.env,
                            capture_output=True, timeout=4)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b'')
        self.assertEqual(dot.read_bytes(), b'private shell initialization')
        self.assertEqual(self.path.read_bytes(), b'broken private profile')
        self.assertFalse((self.home / 'gentrix').exists())

    def installed_completion(self, shell, name):
        folder = self.home / 'completion files'
        folder.mkdir(mode=0o700)
        path = folder / name
        script = self.completions(shell)
        plan = json.loads(self.completions(shell, 'review', folder))
        self.assertEqual((plan['path'], plan['shell'], plan['bytes']), (str(path), shell, len(script)))
        self.assertFalse(path.exists())
        result = json.loads(self.completions(shell, 'install', folder, plan['review']))
        self.assertTrue(result['saved'])
        self.completions(shell, 'install', folder, plan['review'], refused='conflict')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.read_bytes(), script)
        return path

    @unittest.skipUnless(shutil.which('fish'), 'requires Fish')
    def test_fish_completes_installed_commands_without_querying_the_desk_or_guest(self):
        script = self.installed_completion('fish', 'gentrix.fish')
        def candidates(line):
            run = sp.run(['fish', '--no-config', '-c', 'source "$argv[1]"; complete -C "$argv[2]"', script, line],
                         env=self.env, cwd=self.home, check=True, capture_output=True, timeout=5)
            self.assertFalse(run.stderr, run.stderr)
            return run.stdout.decode().splitlines()
        self.assertEqual(set(candidates('gentrix project-g')), {'project-group'})
        self.assertEqual(set(candidates('gentrix gents queue')), {'queue', 'queue-review', 'queue-move'})
        self.assertEqual(candidates('gentrix completions z'), ['zsh'])
        self.assertIn('program-review', candidates('gentrix program-'))
        self.assertTrue({'completed', 'completions'} <= set(candidates('gentrix comple')))
        self.assertNotIn('project-open', candidates('gentrix open -- /bin/echo project-o'))
        self.assertFalse((self.home / 'gentrix').exists())

    def interactive_completion(self, shell):
        target = self.installed_completion(shell, '_gentrix' if shell == 'zsh' else 'gentrix')
        program = shutil.which(shell)
        env = dict(self.env, TERM='xterm', PATH=f'{BIN}:/usr/bin:/bin', SCRIPT=str(target))
        for installed in (False, True):
            with self.subTest(shell=shell, installed=installed):
                pid, fd = pty.fork()
                if not pid:
                    os.chdir(self.home)
                    options = ['-f'] if shell == 'zsh' else ['--noprofile', '--norc']
                    os.execve(program, [program, *options, '-i'], env)
                try:
                    init = ''
                    if shell == 'zsh':
                        if installed:
                            init = 'fpath=("$SCRIPT:h" $fpath); '
                        init += 'autoload -Uz compinit; compinit -D -u; '
                    if not installed:
                        init += f'source <(gentrix completions {shell}); '
                    elif shell == 'bash':
                        init += 'source "$SCRIPT"; '
                    os.write(fd, (init + "printf '%s%s\\n' completion ready\n").encode())
                    until(fd, b'completionready')
                    # Let the shell's real line editor expand both words. Only
                    # the fully completed command prints a Fish definition.
                    # "comple" also matches the Completed turns reader.
                    os.write(fd, b'gentrix completi\tfi\t\n')
                    until(fd, b'complete -c gentrix -f')
                finally:
                    os.close(fd)
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    os.waitpid(pid, 0)
        self.assertFalse((self.home / 'gentrix').exists())

    @unittest.skipUnless(shutil.which('bash'), 'requires Bash')
    def test_bash_completes_in_temporary_and_installed_sessions(self):
        self.interactive_completion('bash')

    @unittest.skipUnless(shutil.which('zsh'), 'requires Zsh')
    def test_zsh_completes_in_temporary_and_autoloaded_sessions(self):
        self.interactive_completion('zsh')

    def test_practice_routes_and_bays_do_not_open_a_profile_library_or_position(self):
        state = self.home / '.local/state/gentrix-desktop'
        state.mkdir(parents=True, exist_ok=True)
        for name in ('guide', 'route-bindings', 'session-map'):
            (state / name).write_bytes(b'damaged')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text('schema=1\n[workspace]\nstartup="private tool"\n')
        def example(name):
            return json.loads(sp.check_output([BIN / 'gentrix', 'guide', 'example', name],
                                              cwd=self.home, env=self.env, timeout=4))
        desk, runner = example('remote')['routes']
        self.assertEqual(desk['route']['workspace'], runner['route']['workspace'])
        self.assertEqual((desk['state'], runner['state']), ('unbound', 'unsupported place'))
        self.assertIsNone(runner['project'])
        self.assertEqual([r['kind'] for r in example('bay')['entries']], ['local', 'bay'])
        self.assertEqual({p.name: p.read_bytes() for p in state.iterdir()},
                         {name: b'damaged' for name in ('guide', 'route-bindings', 'session-map')})

    def test_starting_folder_is_separate_from_the_profile_and_rechecks_the_real_local_folder(self):
        def run(*args, failure=False):
            result = sp.run([BIN / 'gentrix', 'starting-folder', *args], env=self.env, cwd=self.home,
                            capture_output=True, timeout=4)
            if failure:
                self.assertNotEqual(result.returncode, 0, args)
                self.assertFalse(result.stdout)
                return
            self.assertEqual(result.returncode, 0, (args, result.stderr))
            return json.loads(result.stdout)
        default = dict(mode='pane', revision='none')
        self.assertEqual(run(), default)
        root = self.home / 'private fixed root'
        alias = self.home / 'alias'
        root.mkdir()
        alias.symlink_to(root)
        run('review', 'none', 'home', '/', failure=True)
        for bad in ['relative', 'file://remote/directory', str(self.home / 'missing')]:
            run('review', 'none', 'fixed', bad, failure=True)
        before = run('review', 'none', 'fixed', alias)
        self.assertEqual((before['source'], before['cwd']), (str(alias), str(root)))
        save = ('save', 'none', 'fixed', alias, '--review', before['review'])
        run('save', 'none', 'fixed', root, '--review', before['review'], failure=True)
        alias.unlink()
        alias.symlink_to(self.home)
        run(*save, failure=True)
        alias.unlink()
        alias.symlink_to(root)
        root.rename(self.home / 'gone')
        root.mkdir()
        run(*save, failure=True)
        self.assertEqual(run(), default)
        current = run(*save[:-1], run('review', 'none', 'fixed', alias)['review'])
        state = self.home / '.local/state/gentrix-desktop/starting-folder'
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(current, run())
        run(*save, failure=True)
        self.assertFalse(self.path.exists())
        self.config('init')
        self.assertNotIn(str(root), json.dumps(self.config('show')))
        exported = self.invoke('export', '--exact')
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertNotIn(bytes(root), exported.stdout)
        for mode in ['home', 'pane']:
            rev = current['revision']
            change = run('review', rev, mode)
            current = run('save', rev, mode, '--review', change['review'])
            self.assertEqual(current['mode'], mode)
            self.assertNotEqual(current['revision'], rev)
            self.assertNotIn(bytes(root), state.read_bytes())
        state.write_bytes(b'torn')
        run(failure=True)
        run('review', current['revision'], 'home', failure=True)
        self.assertEqual(state.read_bytes(), b'torn')

    def test_guide_is_offline_private_and_cannot_rewind_another_window(self):
        def run(*args):
            return sp.run([BIN / 'gentrix', 'guide', *args], cwd=self.home, env=self.env,
                          capture_output=True, timeout=4)
        self.assertEqual(json.loads(run().stdout), dict(position='new', revision='none'))
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda p: run('set', 'none', p), ['quiet', 'split']))
        saved, stale = sorted(results, key=lambda r: r.returncode)
        self.assertEqual(saved.returncode, 0)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn(b'changed', stale.stderr)
        first = json.loads(saved.stdout)
        self.assertEqual(json.loads(run().stdout), first)
        prior = first
        for name in ('changes', 'question', 'source', 'search', 'harness', 'remote', 'bay'):
            saved = json.loads(run('set', prior['revision'], name).stdout)
            self.assertEqual(saved['position'], name)
            self.assertNotEqual(run('set', prior['revision'], 'done').returncode, 0)
            self.assertEqual(json.loads(run().stdout), saved)
            prior = saved
        replay = json.loads(run('set', prior['revision'], first['position']).stdout)
        self.assertNotEqual(first['revision'], replay['revision'])
        for args in [(first['revision'], 'done'), (replay['revision'], 'new'), (replay['revision'], 'private-draft')]:
            self.assertNotEqual(run('set', *args).returncode, 0)
        path = self.home / '.local/state/gentrix-desktop/guide'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(path.read_bytes()[32:]), dict(v1=replay))
        self.assertFalse(self.path.exists())
        for damaged in [b'torn', hashlib.sha256(b'{"v2":{}}').digest() + b'{"v2":{}}']:
            path.write_bytes(damaged)
            self.assertNotEqual(run().returncode, 0)
            self.assertNotEqual(run('set', 'none', 'quiet').returncode, 0)
            self.assertEqual(path.read_bytes(), damaged)

    def test_offline_canonical_intent_and_exact_export(self):
        bare = self.config('show')
        self.assertFalse(self.path.exists())
        self.assertEqual(bare['origins']['navigation.park_seconds'], 'daily-1')
        self.assertEqual(bare['intent']['navigation']['park_seconds'], 600)
        minimal = self.config('check', '--strict', '-', data=b'# different\r\npreset="daily-1"\r\nschema=1\r\n')
        self.assertEqual(bare['fingerprint'], minimal['fingerprint'])
        report = self.config('check', '--strict', EXAMPLE)
        intent = report['intent']
        attention, = [rule for rule in report['keyboard']['rules'] if rule['action'] == 'attention.next']
        self.assertTrue(attention['available'])
        self.assertEqual(attention['chord'], 'ctrl+shift+n')
        self.assertIn('Gents question metadata', ' '.join(attention['warnings']))
        expected = hashlib.sha256(json.dumps(intent, ensure_ascii=False, separators=(',', ':'),
                                             sort_keys=True).encode()).hexdigest()
        self.assertEqual(report['fingerprint'], expected)
        for route in ['atlas', 'beacon']:
            self.assertIn(route, ' '.join(report['readiness']).lower())
        self.assertNotIn(self.home.name, str(intent))
        self.assertFalse(self.path.exists())
        saved = self.apply(EXAMPLE.read_bytes())
        export = self.invoke('export', '--exact')
        self.assertEqual(export.returncode, 0, export.stderr)
        self.assertEqual(self.config('check', '--strict', '-', data=export.stdout)['intent'], intent)
        self.assertEqual(saved['fingerprint'], expected)
        self.assertEqual(self.path.read_bytes(), EXAMPLE.read_bytes())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        explanation = self.config('explain', 'navigation.park_seconds')
        self.assertEqual(explanation['origins'], {'navigation.park_seconds': 'profile'})

    def test_draft_export_is_offline_and_only_adds_or_updates_explicit_shortcuts(self):
        self.path.parent.mkdir(parents=True)
        installed = self.home / 'managed.toml'
        installed.write_bytes(b'schema=99 # unreadable on purpose')
        self.path.symlink_to(installed)
        draft = '# private note\nschema=1\n[navigation]\npark_seconds=108\n[bindings]\n"alt+z"="pane.zoom"\n"leader %"="split.right"'
        fresh = self.config('export', 'draft', data=draft.encode())['source']
        self.assertNotIn('private note', fresh)
        self.assertIn('daily-1', fresh)
        self.assertEqual(self.config('check', '-', data=fresh.encode())['intent'],
                         self.config('check', '-', data=draft.encode())['intent'])
        def update(text, source=draft, failure=None):
            return self.config('export', 'bindings', data=json.dumps(dict(source=source, incoming=text)).encode(), failure=failure)
        target = FIRST.decode() + '[bindings] # work\r\n"Control-B"="leader"\r\n"Alt+z" = "pane.next" # zoom\r\n"alt+k"="palette"'
        merged = update(target)
        expected = target.replace('work\r\n', 'work\r\n"leader shift+5" = "split.right"\r\n').replace('pane.next', 'pane.zoom')
        self.assertEqual(merged, dict(source=expected, added=1, changed=1))
        self.assertEqual(update(expected), dict(source=expected, added=0, changed=0))
        self.assertEqual(update(target, 'schema=1')['source'], target)
        for fragment in ['bindings."alt+z"="pane.next" # keep', 'bindings={"alt+z"="pane.next"} # keep', '']:
            result = update('schema=1\n' + fragment)['source']
            if fragment:
                self.assertIn('# keep', result)
            report = self.config('check', '-', data=result.encode())['intent']
            self.assertEqual(report['bindings']['alt+z'], 'pane.zoom')
            self.assertEqual(report['bindings']['leader shift+5'], 'split.right')
            self.assertEqual(report['navigation']['park_seconds'], 600)
        update(target, 'schema=1\n[bindings]\n"ctrl+a"="leader"', 'one direct chord')
        update('schema=1\n[bindings]\n"primary+k"="palette"',
               'schema=1\n[bindings]\n"ctrl+shift+k"="pane.next"', 'duplicate physical chord')
        update('schema=2', failure='unsupported schema')
        update(target, 'schema=2', 'unsupported schema')
        update('schema=1\n#'.ljust(256 * 1024), failure='edited profile exceeds')
        update(target, 'x' * (256 * 1024 + 1), 'profile exceeds')
        self.config('export', 'draft', data=b'\xff', failure='UTF-8')
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(installed.read_bytes(), b'schema=99 # unreadable on purpose')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_backup_preserves_only_the_on_disk_bytes_without_loading_a_recovery_revision(self):
        self.apply(FIRST)
        accepted = self.path.with_name('.gentrix.toml.gentrix-accepted')
        previous = self.path.with_name('.gentrix.toml.gentrix-previous')
        baseline = (accepted.read_bytes(), previous.read_bytes())
        for n, raw in enumerate((b'', b'schema=99\r\n# private-comment', b'\xff\x00\r\n', FIRST, b'x' * (256 << 10))):
            self.path.write_bytes(raw)
            folder = self.home / f'backup {n}'
            folder.mkdir(mode=0o700)
            dest = folder / 'gentrix-profile.backup'
            review = self.config('backup', 'review', folder, data=NEXT)
            self.assertEqual(set(review), {'review', 'sourcePath', 'path', 'bytes'})
            self.assertEqual((review['sourcePath'], review['path'], review['bytes']), (str(self.path), str(dest), len(raw)))
            self.assertFalse(dest.exists())
            self.assertNotIn('private-comment', json.dumps(review))
            result = self.config('backup', 'save', folder, review['review'], data=NEXT)
            self.assertEqual(result, dict(saved=True, path=str(dest), sourcePath=str(self.path), bytes=len(raw)))
            self.assertEqual(dest.read_bytes(), raw)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.read_bytes(), raw)
            self.assertEqual((accepted.read_bytes(), previous.read_bytes()), baseline)
        self.assertFalse((self.home / 'gentrix').exists())

    def test_backup_rejects_unsafe_input_source_replacement_folder_drift_and_overwrite(self):
        self.path.parent.mkdir(parents=True)
        folder = self.home / 'backups'
        folder.mkdir(mode=0o700)
        dest = folder / 'gentrix-profile.backup'
        def refuse(why, token=None):
            args = ('save', folder, token) if token else ('review', folder)
            result = self.invoke('backup', *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout), {'refused': why})
        def review():
            return self.config('backup', 'review', folder)['review']
        refuse('missing')
        self.assertFalse(self.path.exists())
        os.mkfifo(self.path, 0o600)
        refuse('denied')
        self.path.unlink()
        managed = self.home / 'managed.toml'
        self.path.symlink_to(managed)
        refuse('missing')
        managed.write_bytes(b'x' * ((256 << 10) + 1))
        managed.chmod(0o644)
        refuse('exhausted')
        managed.write_bytes(FIRST)
        managed.chmod(0o660)
        refuse('denied')
        managed.chmod(0o444)
        other = self.home / 'replacement.toml'
        other.hardlink_to(managed)
        refuse('denied')
        other.unlink()
        self.assertEqual(self.config('backup', 'review', folder)['sourcePath'], str(managed))
        token = review()
        other.write_bytes(FIRST)
        other.chmod(0o600)
        self.path.unlink()
        self.path.symlink_to(other)
        refuse('stale', token)
        token = review()
        other.write_bytes(FIRST.replace(b'first', b'third'))
        refuse('stale', token)
        other.write_bytes(FIRST)
        token = review()
        other.unlink()
        other.write_bytes(FIRST)
        other.chmod(0o600)
        refuse('stale', token)
        token = review()
        prior = folder.rename(self.home / 'moved')
        folder.mkdir(mode=0o700)
        refuse('stale', token)
        self.assertFalse(any(prior.iterdir()) or any(folder.iterdir()))
        refuse('stale', self.config('export', 'review', folder, data=FIRST)['review'])
        token = review()
        dest.symlink_to(self.home / 'never')
        refuse('conflict', token)
        self.assertTrue(dest.is_symlink())
        self.assertFalse(dest.exists())
        dest.unlink()
        args = ('--file', self.path, 'backup', 'save', folder, token)
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: self.invoke(*args), range(2)))
        success, conflict = sorted(replies, key=lambda p: p.returncode)
        self.assertEqual(success.returncode, 0, success.stderr)
        self.assertEqual(json.loads(conflict.stdout), {'refused': 'conflict'})
        self.assertEqual(dest.read_bytes(), FIRST)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(managed.read_bytes(), FIRST)
        self.assertEqual(other.read_bytes(), FIRST)

    def test_private_profile_copy_binds_bytes_and_folder_and_never_replaces(self):
        folder = self.home / 'copies'
        folder.mkdir(mode=0o700)
        link = self.home / 'folder'
        link.symlink_to(folder)
        path = folder / 'gentrix-profile.toml'
        def refuse(*args, data=FIRST, reason):
            result = self.invoke('export', *args, data=data)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout), {'refused': reason})
        refuse('review', link, data=b'schema=8', reason='invalid')
        refuse('review', link, data=b'#' * (256 * 1024 + 1), reason='exhausted')
        folder.chmod(0o770)
        refuse('review', link, reason='denied')
        folder.chmod(0o700)
        plan = self.config('export', 'review', link, data=FIRST)
        self.assertEqual(plan['path'], str(path))
        args = ('save', link, plan['review'])
        refuse(*args, data=FIRST.replace(b'\r\n', b'\n'), reason='stale')
        moved = folder.rename(self.home / 'original')
        folder.mkdir(mode=0o700)
        refuse(*args, reason='stale')
        self.assertFalse(any(moved.iterdir()) or any(folder.iterdir()))
        args = ('save', link, self.config('export', 'review', link, data=FIRST)['review'])
        path.symlink_to(self.home / 'absent')
        refuse(*args, reason='conflict')
        self.assertTrue(path.is_symlink())
        self.assertFalse(path.exists())
        path.unlink()
        self.assertTrue(self.config('export', *args, data=FIRST)['saved'])
        self.assertEqual(path.read_bytes(), FIRST)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        refuse(*args, reason='conflict')
        refuse('review', folder, data=NEXT, reason='conflict')
        self.assertEqual(path.read_bytes(), FIRST)
        self.assertFalse(self.path.exists())

    def test_leader_contexts_come_from_surviving_followups_not_direct_bindings(self):
        base = b'''schema=1
[bindings]
"ctrl+b"="leader"
"leader f"="tab.rename"
"leader r"="pane.next"
"alt+g"="files.open"
'''
        def contexts(source):
            report = self.config('check', '-', data=source)
            self.assertNotIn('contexts', report['intent'])
            return {row['source']: row['contexts'] for row in report['keyboard']['rules']}
        terminal = contexts(base)
        self.assertEqual(terminal['ctrl+b'], ['terminal'])
        self.assertEqual(terminal['leader r'], ['terminal'])
        self.assertEqual(terminal['leader shift+t'], ['terminal'])
        self.assertEqual(terminal['leader shift+r'], ['terminal'])
        self.assertEqual(terminal['alt+g'], ['terminal', 'inspector'])
        self.assertEqual(terminal['alt+t'], ['terminal', 'inspector', 'desk'])
        self.assertEqual(terminal['f6'], ['window'])
        panel = contexts(base + b'"leader i"="review.open"\n')
        self.assertEqual(panel['ctrl+b'], ['terminal', 'inspector'])
        self.assertEqual(panel['leader i'], panel['ctrl+b'])
        desk = contexts(base + b'"leader i"="review.open"\n"leader t"="tab.all"\n')
        self.assertEqual(desk['ctrl+b'], ['terminal', 'inspector', 'desk'])
        self.assertEqual(desk['leader t'], desk['ctrl+b'])
        self.assertEqual(desk['leader i'], ['terminal', 'inspector'])
        self.assertEqual(desk['leader f'], ['terminal'])

    def test_alternate_leaders_share_scopes_and_reserve_only_their_own_literal_escape(self):
        source = b'''schema=1
[bindings]
"ctrl+b"="leader"
"ctrl+a"="leader.alternate"
"primary+m"="leader.alternate"
"leader f"="pane.next"
"leader r"="pane.previous"
'''
        alternate = self.config('check', '-', data=source)
        self.assertEqual(alternate['keyboard']['leader'], 'ctrl+b')
        rules = {row['source']: row for row in alternate['keyboard']['rules']}
        for chord in ('ctrl+b', 'ctrl+a', 'primary+m'):
            self.assertTrue(rules[chord]['available'])
            self.assertEqual(rules[chord]['contexts'], ['terminal'])
        with_desk = self.config('check', '-', data=source + b'"leader u"="tab.all"\n')
        for row in with_desk['keyboard']['rules']:
            if row['action'] in ('leader', 'leader.alternate'):
                self.assertEqual(row['contexts'], ['terminal', 'inspector', 'desk'])
        for chord in ('leader ctrl+a', 'leader ctrl+shift+m', 'leader meta+m', 'leader ctrl+m', 'ctrl+shift+m'):
            for data in (source + f'"{chord}"="pane.next"\n'.encode(),
                         source.replace(b'[bindings]\n', f'[bindings]\n"{chord}"="pane.next"\n'.encode())):
                self.config('check', '-', data=data, failure='conflict')
        self.config('check', '-', data=source + b'"leader x"="leader.alternate"', failure='direct chord')
        self.config('check', '-', data=source + b'"ctrl+shift+v"="leader.alternate"', failure='protected')
        self.config('check', '-', data=b'schema=1\n[bindings]\n"ctrl+space"="leader.alternate"', failure='conflict')
        def merge(blob, chord, action):
            request = dict(source=blob.decode(), rows=[dict(chord=chord, action=action)])
            return self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(request).encode())
        replaced = merge(source, 'ctrl+y', 'leader')
        self.assertEqual(replaced['keyboard']['leader'], 'ctrl+y')
        def bindings(staged):
            return {rule['source']: rule['action'] for rule in staged['keyboard']['rules']}
        self.assertNotIn('ctrl+b', bindings(replaced))
        self.assertEqual(bindings(replaced)['ctrl+a'], 'leader.alternate')
        removed = merge(replaced['source'].encode(), 'ctrl+a', 'remove')
        self.assertNotIn('ctrl+a', bindings(removed))
        self.assertEqual(bindings(removed)['primary+m'], 'leader.alternate')
        self.assertEqual(removed['keyboard']['leader'], 'ctrl+y')
        self.assertFalse(self.path.exists())

    def test_held_task_switch_requires_one_unambiguous_release(self):
        for chord in ('leader t', 'leader ctrl+tab', 'f12', 'ctrl+alt+t', 'shift+ctrl+tab', 'primary+tab'):
            source = f'schema=1\n[bindings]\n"{chord}"="task.hold"\n'.encode()
            self.config('check', '-', data=source, failure='exactly one')
        for chord in ('ctrl+tab', 'alt+t', 'meta+f12'):
            source = f'schema=1\n[bindings]\n"{chord}"="task.hold"\n'.encode()
            keyboard = self.config('plan', '-', data=source)['keyboard']
            row, = [r for r in keyboard['rules'] if r['action'] == 'task.hold']
            self.assertEqual((row['chord'], row['contexts'], row['available']), (chord, ['terminal'], True))
            self.assertIn('Escape cancels', ' '.join(row['warnings']))
        self.assertFalse(self.path.exists())

    def test_terminal_winners_are_not_portable_defaults(self):
        source = b'''schema=1
[bindings]
"ctrl+b"="leader"
"leader z"="files.open"
"leader %"="split.right"
"primary+shift+p"="pane.left"
"alt+shift+left"="pane.zoom"
"leader d"="pane.share"
"leader j"="tab.panes"
"leader y"="pane.alias"
"ctrl+alt+e"="pane.next"
"alt+tab"="tab.next"
"leader c"="tab.new"
"leader w"="tab.list"
"leader n"="tab.picker"
"leader o"="tab.all"
"alt+o"="tab.list"
"alt+j"="task.next"
"leader k"="task.previous"
"leader shift+b"="tab.next"
"alt+right"="navigation.forward"
"leader r"="tab.rename"
"leader x"="tab.close"
"leader v"="pane.next"
"alt+u"="terminal.quote"
"leader ?"="refresh"
"alt+h"="keyboard.help"
"alt+m"="task.switch"
"alt+enter"="split.best"
'''
        plan = self.config('plan', '-', data=source)
        self.assertFalse(self.path.exists())
        self.assertNotIn('leader p', plan['intent']['bindings'])
        saved = self.config('apply', '-', plan['plan'], data=source)
        keyboard = self.config('explain', 'bindings')['keyboard']
        self.assertEqual(keyboard, plan['keyboard'])
        self.assertEqual(keyboard, saved['keyboard'])
        self.assertEqual((keyboard['leader'], keyboard['timeoutMs']), ('ctrl+b', 2200))
        winners = {(row['afterLeader'], row['chord']): row for row in keyboard['rules']}
        self.assertEqual(len(winners), len(keyboard['rules']))
        self.assertEqual(winners[True, 'ctrl+b']['action'], 'leader.send')
        self.assertEqual(winners[True, 'v']['shadows'], 'terminal.quote')
        self.assertEqual(winners[True, 'shift+/']['shadows'], 'keyboard.help')
        self.assertEqual(winners[True, 'shift+/']['action'], 'refresh')
        for chord in ((True, 'shift+/'), (False, 'alt+h'), (False, 'alt+m'), (True, 'shift+t')):
            self.assertTrue(winners[chord]['available'])
            self.assertEqual(winners[chord]['contexts'], ['terminal'])
        self.assertEqual(winners[False, 'alt+u']['contexts'], ['terminal'])
        self.assertTrue(winners[False, 'alt+u']['available'])
        self.assertIn('Escape cancels', ' '.join(winners[False, 'alt+u']['warnings']))
        self.assertEqual(winners[True, 'shift+5']['action'], 'split.right')
        fit = winners[False, 'alt+enter']
        self.assertTrue(fit['available'])
        self.assertEqual(fit['contexts'], ['terminal'])
        self.assertIn('Nothing opens until confirmed', ' '.join(fit['warnings']))
        self.assertEqual(winners[True, 'z']['shadows'], 'pane.zoom')
        self.assertEqual(winners[True, 'd']['action'], 'pane.share')
        self.assertTrue(winners[True, 'd']['available'])
        self.assertEqual(winners[True, 'd']['contexts'], ['terminal'])
        self.assertTrue(winners[True, 'j']['available'])
        self.assertEqual(winners[True, 'j']['contexts'], ['terminal'])
        self.assertTrue(winners[True, 'y']['available'])
        self.assertEqual(winners[True, 'y']['contexts'], ['terminal'])
        self.assertEqual(winners[True, 'shift+b']['shadows'], 'navigation.forward')
        self.assertEqual(winners[False, 'alt+right']['action'], 'navigation.forward')
        self.assertTrue(winners[False, 'alt+right']['available'])
        self.assertTrue(winners[True, 'z']['available'])
        self.assertEqual(winners[True, 'r']['shadows'], 'review.open')
        self.assertEqual(winners[True, 'f']['action'], 'files.open')
        self.assertTrue(winners[True, 'c']['available'])
        self.assertIn('without a picker', ' '.join(winners[True, 'c']['warnings']))
        self.assertTrue(winners[True, 'w']['available'])
        self.assertTrue(winners[True, 'n']['available'])
        self.assertEqual(winners[False, 'alt+t']['action'], 'tab.picker')
        self.assertEqual(winners[False, 'alt+t']['origin'], 'desktop')
        self.assertEqual(winners[False, 'alt+o']['shadows'], 'tab.all')
        self.assertEqual(winners[False, 'alt+o']['action'], 'tab.list')
        self.assertTrue(winners[True, 'o']['available'])
        for binding in (winners[False, 'alt+j'], winners[True, 'k']):
            self.assertTrue(binding['available'])
            self.assertEqual(binding['contexts'], ['terminal'])
            self.assertIn('across local spaces', ' '.join(binding['warnings']))
        self.assertTrue(winners[True, 'r']['available'])
        self.assertTrue(winners[True, 'x']['available'])
        self.assertIn('Park review', ' '.join(winners[True, 'x']['warnings']))
        self.assertEqual(winners[False, 'ctrl+shift+p']['shadows'], 'palette')
        self.assertEqual(winners[False, 'alt+shift+left']['shadows'], 'split.left')
        self.assertEqual(winners[False, 'alt+shift+right']['origin'], 'desktop')
        self.assertIn('nested', ' '.join(winners[False, 'ctrl+b']['warnings']))
        self.assertIn('AltGr', ' '.join(winners[False, 'ctrl+alt+e']['warnings']))
        self.assertIn('reserve', ' '.join(winners[False, 'alt+tab']['warnings']))
        for leader in ['meta+x', 'f13']:
            alternate = self.config('check', '-', data=source.replace(b'ctrl+b', leader.encode()))
            row = next(r for r in alternate['keyboard']['rules'] if r['action'] == 'leader')
            self.assertIn('no literal', ' '.join(row['warnings']))
        undo = self.config('plan', '--previous')
        reset = self.config('rollback', undo['plan'])['keyboard']
        self.assertEqual(reset['leader'], 'ctrl+space')
        self.assertEqual(next(r for r in reset['rules'] if r['source'] == 'alt+o')['action'], 'tab.all')
        self.assertEqual(next(r for r in reset['rules'] if r['source'] == 'leader shift+b')['action'], 'navigation.forward')
        restored = next(r for r in reset['rules'] if r['source'] == 'leader z')
        self.assertEqual(restored['action'], 'pane.zoom')
        self.assertTrue(restored['available'])
        self.assertEqual({r['source']: r['action'] for r in reset['rules'] if r['available'] and
                          r['source'] in ('leader f', 'leader r')}, {'leader f':'files.open', 'leader r':'review.open'})

    def test_three_way_source_changes_are_exact_and_offline(self):
        base = '# base Ω\r\nschema=1\r\n[navigation]\r\npark_seconds=70\r\n# keep\r\n'.encode()
        draft = base.replace(b'base', b'my edit').replace(b'70', b'81')
        disk = base.replace(b'70', b'92') + b'alerts = "badges"'
        self.apply(base)
        self.path.write_bytes(disk)
        original = self.home / 'original'
        original.write_bytes(base)
        comparison = self.config('compare', original, '-', data=draft)
        self.assertIsNone(comparison['error'])
        self.assertEqual(comparison['source'].encode(), disk)
        self.assertEqual(comparison['base'], self.config('show')['base'])
        self.assertTrue(comparison['present'])
        regions = comparison['regions']
        self.assertEqual([r['kind'] for r in regions], ['draft', 'conflict', 'disk'])
        self.assertEqual([r['line'] for r in regions], [1, 4, 6])
        for side, expected in [('draft', draft), ('disk', disk)]:
            output = base
            for item in reversed(regions):
                output = output[:item['start']] + item[side].encode() + output[item['end']:]
            self.assertEqual(output, expected)
        self.assertEqual(self.path.read_bytes(), disk)
        self.assertEqual(original.read_bytes(), base)
        self.assertEqual(self.config('compare', data=json.dumps(
            dict(original=base.decode(), draft=draft.decode())).encode()), comparison)
        self.path.write_bytes(b'schema=1\n[malformed\n')
        rejected = self.config('compare', original, '-', data=draft)
        self.assertIn('line', rejected['error'])
        self.assertEqual(rejected['source'].encode(), self.path.read_bytes())
        self.assertNotEqual(rejected['source'], self.config('show')['source'])
        self.path.unlink()
        removed = self.config('compare', original, '-', data=draft)
        self.assertFalse(removed['present'])
        self.assertEqual(removed['source'], self.config('show')['source'])
        self.assertFalse(self.path.exists())

    def test_profile_comparison_bounds_and_destination_identity(self):
        raw = b'schema=1\n#' + b'x' * (256 * 1024 - 10)
        a, b = self.home / 'a', self.home / 'b'
        for target in [a, b]:
            target.write_bytes(raw)
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(a)
        before = self.config('compare', a, b)
        self.assertEqual(before['regions'], [])
        self.path.unlink()
        self.path.symlink_to(b)
        after = self.config('compare', a, b)
        self.assertEqual(after['regions'], [])
        self.assertNotEqual(before['base'], after['base'])
        self.assertEqual(after['path'], str(b))
        self.config('compare', a, '-', data=raw + b'x', failure='256 KiB')
        self.config('compare', data=json.dumps(dict(original='', draft='x' * 262145)).encode(), failure='256 KiB')
        self.config('compare', a, '-', data=b'\xff', failure='UTF-8')
        self.assertEqual(a.read_bytes(), raw)
        self.assertEqual(b.read_bytes(), raw)
        self.assertTrue(self.path.is_symlink())

    def stage_import(self, source, incoming, *groups, failure=None):
        data = json.dumps(dict(source=source, incoming=incoming)).encode()
        return self.config('import', 'stage', *groups, data=data, failure=failure)

    def test_migration_request_uses_only_selected_builtins_and_no_user_data(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('schema=8\n# private sentinel')
        for fmt, expected in [('tmux', 'tmux'), ('rex', 'Rex'), ('t3', 'T3 Code'), ('orca', 'Orca v1'),
                              ('herdr', 'Herdr'), ('gentrix', 'Gentrix TOML'), ('other', 'other configuration')]:
            result = self.config('migrate', 'request', fmt, 'bindings', data=b'never send this')
            request = result['request']
            for present in [expected, 'schema = 1', '[bindings]', 'leader.send', 'tab.all', 'pane.next']:
                self.assertIn(present, request)
            for absent in ['[appearance]', '[navigation]', '[workspace]', '[bay]', 'private sentinel',
                           'never send this', str(self.home)]:
                self.assertNotIn(absent, request)
        request = self.config('migrate', 'request', 'other', 'appearance', 'navigation', 'workspace', 'bay')['request']
        for present in ['[appearance.custom]', 'TokyoNight', 'caret_echo', '[workspace]', 'auto_start', 'Plain shell',
                        '[bay]', 'suggestions', '[navigation]', 'park_seconds', 'unlimited', 'status_order']:
            self.assertIn(present, request)
        for absent in ['[bindings]', 'leader.send', 'pinned', 'route', 'private sentinel']:
            self.assertNotIn(absent, request)
        for opts in [(), ('bindings', 'bindings'), ('layout',), ('pinned',)]:
            self.config('migrate', 'request', 'tmux', *opts, failure='distinct migration sections')
            self.config('migrate', 'check', *opts, data=b'schema=1', failure='distinct migration sections')
        self.config('migrate', 'request', 'tmux\nprivate', 'bindings', failure='supported migration source')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_migration_reply_checks_the_actual_source_and_never_expands_authority(self):
        def check(*sections, text, failure=None):
            return self.config('migrate', 'check', *sections, data=text.encode(), failure=failure)
        shortcuts = 'schema = 1\r\n[bindings]\r\n"alt+z" = "pane.zoom"\r\n'
        self.assertEqual(check('bindings', 'workspace', text=shortcuts), {'settings': False, 'shortcuts': True})
        both = shortcuts + '[workspace]\nauto_start=true\n[bay]\nmode="copy"\n[navigation]\npark_seconds=87\n'
        self.assertEqual(check('bindings', 'workspace', 'bay', 'navigation', text=both), {'settings': True, 'shortcuts': True})
        self.assertEqual(check('appearance', text='schema=1\nappearance.custom.base="#001144"'),
                         {'settings': True, 'shortcuts': False})
        for extra in ['workspace.auto_start=true', 'navigation={park_seconds=81}', '[appearance]', 'preset="daily-1"',
                      '[list_keys]', '[layout]', '[attention]', '[bay]\nsuggestions=true']:
            check('bindings', text='schema=1\n' + extra, failure='not requested')
        for text in ['```toml\n' + shortcuts + '```', '# schema = 1\n' + shortcuts, 'schema=0x1', 'schema=1 # reply',
                     'schema=8', '[bindings]', '']:
            check('bindings', text=text, failure='schema = 1 on its own line')
        check('navigation', text='schema=1\nnavigation.pinned=[]', failure='pins cannot be migrated')
        check('bindings', text='schema=1\n[bindings]', failure='empty migration')
        check('workspace', text='schema=1', failure='no settings or shortcuts')
        check('bindings', text=shortcuts + '"ALT-Z"="pane.next"', failure='duplicate physical chord')
        check('bindings', text=shortcuts + '"alt+k"="run-shell touch unexpected"', failure='unknown binding action')
        check('bindings', text=shortcuts + '#' * (256 * 1024), failure='profile exceeds')
        check('workspace', text='schema=1\n[workspace]\nstartup="$(touch unexpected)"', failure='one of')
        self.assertEqual(list(self.home.iterdir()), [])

    def test_import_inspection_and_independent_workspace_choices(self):
        source = ('schema=1\r\nworkspace = { auto_start=false, startup="Work", environment="Host" } # draft\r\n'
                  'bay.mode="original"\r\nbay.suggestions=false # keep')
        incoming = ('schema=1\n[workspace]\nauto_start=true\nstartup="Browser"\nenvironment="Bay"\n'
                    '[bay]\nmode="copy" # donor')
        choices = [
            ('auto_start', 'New spaces', 'auto_start=false', 'auto_start=true'),
            ('startup', 'Startup tool', '"Work"', '"Browser"'),
            ('environment', 'Terminal default', '"Host"', '"Bay"'),
            ('bay', 'New Bay defaults', '"original"', '"copy"'),
        ]
        review = self.stage_import(source, incoming)
        self.assertEqual(review['source'], source)
        self.assertEqual(review['ignored'], [])
        self.assertCountEqual([(g['id'], g['label'], g['selected']) for g in review['groups']],
                              [(key, label, False) for key, label, _, _ in choices])
        for key, _, old, new in choices:
            with self.subTest(key=key):
                staged = self.stage_import(source, incoming, key)
                self.assertEqual(staged['source'], source.replace(old, new))
                self.assertCountEqual(staged['groups'], [dict(g, selected=g['id'] == key) for g in review['groups']])
        self.assertFalse(self.path.exists())

    def test_import_readiness_follows_the_merged_draft_not_the_donor(self):
        base = 'schema=1\nappearance.font="Draft Mono"\nworkspace.auto_start=false\n'
        donor = ('schema=1\nappearance.font="Incoming Mono"\nappearance.size=140\n'
                 'workspace={auto_start=true, startup="Browser", environment="Bay"}')
        for groups, expected, absent in [
            ((), 'show the launcher', 'Browser'),
            (('auto_start',), 'one plain shell on Host', 'Bay terminals'),
            (('auto_start', 'startup'), 'stay empty', 'Bay terminals'),
            (('environment', 'appearance'), 'show the launcher', 'Browser'),
            (('auto_start', 'environment', 'appearance'), 'stay empty', 'Browser'),
        ]:
            with self.subTest(groups=groups):
                report = self.stage_import(base, donor, *groups)
                local = self.config('check', '-', data=report['source'].encode())
                self.assertEqual(report['readiness'], local['readiness'])
                self.assertEqual(report['appearance'], local['intent']['appearance'])
                self.assertEqual(report['appearance']['font'], 'Incoming Mono' if 'appearance' in groups else 'Draft Mono')
                notes = ' '.join(report['readiness'])
                self.assertIn(expected, notes)
                self.assertNotIn(absent, notes)
                self.assertEqual('Bay terminals are unavailable' in notes, 'environment' in groups)
                self.assertEqual('Browser' in notes, 'startup' in groups)
        self.assertFalse(self.path.exists())

    def test_import_partial_appearance_resets_only_on_opt_in(self):
        source = ('schema=1\r\n[appearance]\r\neffect = "Aurora" # preview\r\nfont="Draft Mono"\r\n'
                  'custom.accent="#123456"\r\n[navigation]\r\npark_seconds=77 # pending')
        incoming = 'schema=1\nappearance.theme="Tide" # donor\nnavigation.park_seconds=77'
        keep = self.stage_import(source, incoming, 'navigation')
        self.assertEqual(keep['source'], source)
        rows = {g['id']: g for g in keep['groups']}
        self.assertEqual(rows['navigation'], dict(id='navigation', label='Navigation', selected=True, changes=[]))
        self.assertEqual(rows['appearance']['label'], 'Appearance')
        self.assertCountEqual(rows['appearance']['changes'], [
            dict(key='appearance.theme', before='Source', after='Tide'),
            dict(key='appearance.background', before='Aurora', after='Matrix'),
            dict(key='appearance.font', before='Draft Mono', after='bundled-mono-1'),
            dict(key='appearance.custom.accent', before='#123456', after='#06b250'),
        ])
        staged = self.stage_import(source, incoming, 'appearance')['source']
        self.assertIn('effect = "Matrix" # preview\r\n', staged)
        self.assertIn('[navigation]\r\npark_seconds=77 # pending', staged)
        self.assertNotIn('donor', staged)
        self.assertNotIn('\n', staged.replace('\r\n', ''))
        self.assertEqual(self.config('appearance', data=staged.encode())['appearance'],
                         self.config('appearance', data=incoming.encode())['appearance'])

    def test_import_navigation_order_timers_and_unsaved_dotted_keys(self):
        source = ('schema=1\r\n"navigation" . park_seconds=77 # mine\r\nnavigation.bay_empty_seconds="unlimited"\r\n'
                  'navigation.group_by=["project", "host"]\r\nnavigation.tab_width=0xc8\r\n'
                  '[appearance]\r\ntheme="Tide" # pending')
        incoming = ('schema=1\n[navigation]\ngroup_by=["host", "project"]\npark_seconds="unlimited"\n'
                    'bay_empty_seconds=80\ntab_edge="left" # donor')
        staged = self.stage_import(source, incoming, 'navigation')
        row, = staged['groups']
        self.assertCountEqual(row['changes'], [
            dict(key='navigation.group_by', before=['project', 'host'], after=['host', 'project']),
            dict(key='navigation.park_seconds', before=77, after='unlimited'),
            dict(key='navigation.bay_empty_seconds', before='unlimited', after=80),
            dict(key='navigation.tab_edge', before=None, after='left'),
        ])
        text = staged['source']
        self.assertIn('"navigation" . park_seconds="unlimited" # mine\r\n', text)
        self.assertIn('navigation.tab_width=0xc8\r\n[appearance]\r\ntheme="Tide" # pending', text)
        self.assertNotIn('donor', text)
        before = self.config('check', '-', data=source.encode())['intent']
        before['navigation'].update(group_by=['host', 'project'], park_seconds='unlimited',
                                    bay_empty_seconds=80, tab_edge='left')
        self.assertEqual(self.config('check', '-', data=text.encode())['intent'], before)

    def test_import_never_copies_routes_pins_layouts_attention_or_shortcuts(self):
        incoming = EXAMPLE.read_text() + '\n[list_keys]\nsearch_next="ctrl+j"\n'
        source = (incoming.replace('atlas', 'local').replace('62, 38', '50, 50').replace('800', '700')
                  .replace('primary+k', 'alt+k').replace('ctrl+j', 'alt+up').replace('park_seconds = 600',
                                                                                     'park_seconds = 77'))
        staged = self.stage_import(source, incoming, 'navigation', 'startup')
        self.assertCountEqual(staged['ignored'], ['navigation.pinned', 'route', 'layout', 'attention',
                                                  'bindings', 'list_keys'])
        self.assertCountEqual([g['id'] for g in staged['groups']],
                              ['appearance', 'auto_start', 'startup', 'environment', 'bay', 'navigation'])
        self.assertCountEqual([g['id'] for g in staged['groups'] if g['selected']], ['navigation', 'startup'])
        self.assertEqual(staged['source'], source.replace('park_seconds = 77', 'park_seconds = 600'))
        self.assertEqual(self.stage_import('schema=1', 'schema=1')['groups'], [])
        self.assertFalse(self.path.exists())

    def test_import_several_sections_after_an_unterminated_header(self):
        incoming = ('schema=1\nworkspace={auto_start=true,environment="Bay",startup="Work"}\n'
                    'appearance.theme="Tide"\nbay.mode="copy"\nnavigation.park_seconds=77')
        for source in ['schema=1\r\n[workspace] # last', 'schema=1\n[appearance.custom]',
                       'schema=1\n[bay]', 'schema=1\nnavigation={}']:
            with self.subTest(source=source):
                staged = self.stage_import(source, incoming, 'appearance', 'startup', 'auto_start',
                                           'environment', 'bay', 'navigation')
                actual = self.config('check', '-', data=staged['source'].encode())
                self.assertEqual(actual['intent'], self.config('check', '-', data=incoming.encode())['intent'])
                self.assertIn('Bay terminals are unavailable', ' '.join(staged['readiness']))
                if '\r\n' in source:
                    self.assertNotIn('\n', staged['source'].replace('\r\n', ''))

    def test_import_plan_applies_only_the_reviewed_merge(self):
        self.apply(FIRST)
        incoming = NEXT + b'[workspace]\nauto_start=true\n'
        donor = self.home / 'incoming.toml'
        donor.write_bytes(incoming)
        review = self.config('import', 'plan', donor, 'navigation')
        self.assertEqual(review['changes'], [dict(key='navigation.park_seconds', before=77, after='unlimited')])
        self.assertEqual(self.path.read_bytes(), FIRST)
        edited = FIRST + b'# external\r\n'
        self.path.write_bytes(edited)
        self.config('apply', '-', review['plan'], data=review['source'].encode(), failure='review again')
        self.assertEqual(self.path.read_bytes(), edited)
        fresh = self.config('import', 'plan', '-', 'navigation', data=incoming)
        merged = edited.replace(b'77', b'"unlimited"')
        self.assertEqual(fresh['source'].encode(), merged)
        self.config('apply', '-', fresh['plan'], data=merged)
        self.assertEqual(self.path.read_bytes(), merged)
        self.assertEqual(donor.read_bytes(), incoming)

    def test_import_rejects_invalid_profiles_and_selections_without_disclosure(self):
        self.apply(FIRST)
        for groups, reason in [(('bindings',), 'unknown'), (('startup',), 'not provided'),
                               (('navigation', 'navigation'), 'duplicate')]:
            self.stage_import(FIRST.decode(), NEXT.decode(), *groups, failure=reason)
        self.config('import', 'plan', '-', data=NEXT, failure='gentrix:')
        for invalid in ['schema=2\n', 'navigation.tabs="mini_maps"', NEXT.decode() + 'pinned=["sensitive-token"]',
                        NEXT.decode() + '[bindings]\n"ctrl+j"="sensitive-token"']:
            for base, incoming in [(invalid, NEXT.decode()), (FIRST.decode(), invalid)]:
                error = self.stage_import(base, incoming, 'navigation', failure='gentrix:')
                self.assertNotIn('sensitive-token', error)
            error = self.config('import', 'plan', '-', 'navigation', data=invalid.encode(), failure='gentrix:')
            self.assertNotIn('sensitive-token', error)
        self.assertEqual(self.path.read_bytes(), FIRST)
        self.path.write_bytes(b'schema=2\n')
        self.config('import', 'plan', '-', 'navigation', data=NEXT, failure='gentrix:')
        self.assertEqual(self.path.read_bytes(), b'schema=2\n')

    def test_import_stage_requires_two_bounded_toml_strings(self):
        for data in [b'{', NEXT, b'{"incoming":"schema=1"}', b'{"source":"schema=1","incoming":false}',
                     b'{"source":"schema=1","incoming":"schema=1","other":"sensitive-token"}']:
            error = self.config('import', 'stage', data=data, failure='gentrix:')
            self.assertNotIn('sensitive-token', error)
        full = 'schema=1\n#'.ljust(256 * 1024, 'x')
        self.assertEqual(self.stage_import(full, full)['source'], full)
        self.stage_import(full + 'x', NEXT.decode(), failure='256 KiB')
        self.stage_import(FIRST.decode(), full + 'x', failure='256 KiB')
        self.assertFalse(self.path.exists())

    def test_setting_effects_distinguish_reload_next_use_and_stored_only_without_changing_intent(self):
        source = (b'schema=1\n[appearance]\nfont="Private Face"\n[navigation]\npark_seconds=77\n'
                  b'tab_edge="right"\n[workspace]\nauto_start=true\n[list_keys]\nsearch_first="off"\n'
                  b'[layout.private]\naxis="rows"\nweights=[50,50]\npanes=["terminal","work"]\n')
        report = self.apply(source)
        for path, owner, timing in (
                ('navigation.park_seconds', 'Park', 'Next hold'),
                ('navigation.tab_edge', 'Desktop', 'On reload'),
                ('navigation.sort', 'Spaces rail', 'On reload'),
                ('navigation.bay_empty_seconds', 'Portable profile', 'Stored only'),
                ('navigation.pinned', 'Portable profile', 'Stored only'),
                ('appearance.leading', 'Portable profile', 'Stored only'),
                ('appearance.font', 'Desktop', 'On reload'),
                ('appearance.custom.accent', 'Desktop', 'On reload'),
                ('workspace.environment', 'Local launcher', 'Next launch'),
                ('workspace.auto_start', 'New space', 'On creation'),
                ('workspace.startup', 'Local launcher', 'Next startup'),
                ('attention.notify', 'Desktop Inbox', 'On reload'),
                ('list_keys.search_first', 'Desktop', 'On reload'),
                ('bindings', 'Desktop', 'On reload'),
                ('layout.private', 'Route checker', 'Next match check')):
            with self.subTest(path=path):
                if path == 'navigation.pinned':
                    effect, = [e for e in report['effects'] if path in e['paths']]
                else:
                    effect, = self.config('explain', path)['effects']
                self.assertIn(effect, report['effects'])
                self.assertEqual((effect['owner'], effect['when']), (owner, timing))
        self.assertEqual({e['when'] for e in self.config('explain', 'workspace')['effects']},
                         {'Next launch', 'Next startup', 'On creation'})
        for key in report['origins']:
            matches = [e for e in report['effects'] if any(key == p or key.startswith(p + '.') for p in e['paths'])]
            self.assertEqual(len(matches), 1, key)
        self.assertNotIn('Private Face', str(report['effects']))
        self.assertNotIn('layout.private', str(report['effects']))
        self.assertNotIn('effects', report['intent'])
        self.assertNotIn('effects', self.config('desktop', '--local-font'))
        undo = self.config('plan', '--previous')
        self.assertEqual(undo['effects'], report['effects'])
        self.assertTrue(any(c['key'] == 'navigation.tab_edge' and c['after'] is None for c in undo['changes']))
        self.path.write_bytes(b'schema=2\n')
        fallback = self.config('explain', 'workspace.environment')
        self.assertIn('last approved', fallback['warning'])
        self.assertIn('Rechecked', fallback['effects'][0]['detail'])
        self.assertEqual(self.path.read_bytes(), b'schema=2\n')

    def test_source_spans_follow_exact_review_bytes_not_aliases_defaults_or_rejected_disk(self):
        raw = ('# 𐐀 φ park_seconds = 1_73\r\nschema = 1\r\n'
               'navigation = { "park_seconds" = 1_73, group_by = ["host"] }\r\n'
               'appearance.effect = "Matrix" # legacy spelling\r\n'
               'list_keys.search_first = "off"\r\n[bindings]\r\n"Prefix+Period" = "pane.zoom"\r\n'
               '[layout.build]\r\naxis="columns"\r\nweights=[62,38]\r\npanes=["work", "shell"]\r\n').encode()
        saved = self.apply(raw)
        def value(report, key):
            span = report['sourceSpans'][key]
            return report['source'].encode()[span['start']:span['end']]
        for key, literal in [('navigation.park_seconds', b'1_73'), ('navigation.group_by', b'["host"]'),
                             ('appearance.background', b'"Matrix"'), ('list_keys.search_first', b'"off"'),
                             ('bindings.leader .', b'"pane.zoom"'), ('layout.build.weights', b'[62,38]'),
                             ('layout.build.panes', b'["work", "shell"]')]:
            self.assertEqual(value(saved, key), literal)
            self.assertEqual(self.config('explain', key)['sourceSpans'], {key: saved['sourceSpans'][key]})
        self.assertEqual(saved['sourceSpans']['navigation.park_seconds']['start'], raw.rindex(b'1_73'))
        for key in ['layout.build.compact', 'bindings.ctrl+space', 'navigation.tabs']:
            self.assertNotIn(key, saved['sourceSpans'])
            self.assertEqual(self.config('explain', key)['sourceSpans'], {})
        shifted = b'# comment only\n' + raw
        plan = self.config('plan', '--editor', '-', data=shifted)
        self.assertEqual((plan['fingerprint'], plan['changes'], plan['originChanges']), (saved['fingerprint'], [], []))
        self.assertEqual(plan['sourceSpans']['navigation.park_seconds']['start'], shifted.rindex(b'1_73'))
        self.apply(shifted)
        self.assertEqual(self.config('plan', '--previous')['sourceSpans'], saved['sourceSpans'])
        self.path.write_bytes(b'schema=99\n# private-rejection\n')
        fallback = self.config('explain', 'navigation')
        self.assertIn('last approved', fallback['warning'])
        self.assertEqual(fallback['sourceSpans'], {k: v for k, v in plan['sourceSpans'].items() if k.startswith('navigation.')})
        self.assertNotIn('private-rejection', str(fallback))
        self.assertNotIn('sourceSpans', saved['intent'])

    def test_review_separates_origin_changes_from_portable_values_in_both_directions(self):
        layout = b'[layout.build]\naxis="columns"\nweights=[62,38]\npanes=["work","terminal"]\n'
        original = b'schema=1\n' + layout
        baseline = self.apply(original)
        pinned = (b'schema=1\n[navigation]\npark_seconds=600\n[bindings]\n"ctrl+space"="leader"\n'
                  + layout + b'compact="tabs"\n')
        plan = self.config('plan', '-', data=pinned)
        self.assertEqual(plan['fingerprint'], baseline['fingerprint'])
        self.assertEqual(plan['changes'], [])
        keys = ['bindings.ctrl+space', 'layout.build.compact', 'navigation.park_seconds']
        self.assertEqual(plan['originChanges'], [dict(key=k, before='daily-1', after='profile') for k in keys])
        self.assertEqual(self.path.read_bytes(), original)
        self.config('apply', '-', plan['plan'], data=pinned)
        undo = self.config('plan', '--previous')
        self.assertEqual(undo['changes'], [])
        self.assertEqual(undo['originChanges'], [dict(key=k, before='profile', after='daily-1') for k in keys])
        self.assertEqual(self.config('plan', '-', data=pinned + b'# comment\n')['originChanges'], [])
        self.config('rollback', undo['plan'])
        self.assertEqual(self.path.read_bytes(), original)
        merged = self.config('import', 'plan', '-', 'navigation', data=b'schema=1\n[navigation]\npark_seconds=71\ntab_edge="left"\n')
        self.assertEqual(merged['originChanges'], [dict(key='navigation.park_seconds', before='daily-1', after='profile')])
        self.assertEqual(merged['changes'], [dict(key='navigation.park_seconds', before=600, after=71),
                                             dict(key='navigation.tab_edge', before=None, after='left')])

    def test_route_plan_tracks_id_not_label_or_position_and_never_needs_the_private_book(self):
        book = self.home / '.local/state/gentrix-desktop/route-bindings'
        book.parent.mkdir(parents=True)
        book.write_bytes(b'damaged private book')
        base = b'schema=1\n[layout.main]\naxis="rows"\nweights=[50,50]\npanes=["work","shell"]\n'
        def route(key):
            return (f'[[route]]\nid="{key}"\nlabel="Same"\nplace="local"\nworkspace="checkout"\n'
                    'entry="shell"\nlayout="main"\n').encode()
        a, b, c, d = map(route, 'abcd')
        original = base + a + b + c
        self.apply(original)
        draft = base.replace(b'"shell"', b'"terminal"') + b + a + b'tags=["team"]\n' + d
        plan = self.config('plan', '-', data=draft)
        self.assertEqual(plan['routeChanges'], [
            dict(id='b', before=2, after=1, matchScope='unchanged', fields=[]),
            dict(id='a', before=1, after=2, matchScope='unchanged', fields=['tags']),
            dict(id='d', before=None, after=3, matchScope='added', fields=[]),
            dict(id='c', before=3, after=None, matchScope='removed', fields=[]),
        ])
        self.assertEqual(plan['changes'][0]['key'], 'route')
        self.config('apply', '-', plan['plan'], data=draft)
        undo = self.config('plan', '--previous')
        self.assertEqual([(r['id'], r['matchScope']) for r in undo['routeChanges']],
                         [('a', 'unchanged'), ('b', 'unchanged'), ('c', 'added'), ('d', 'removed')])
        self.assertEqual(self.config('plan', '-', data=draft)['routeChanges'], [])
        self.assertEqual(book.read_bytes(), b'damaged private book')

    def test_editor_diagnostic_locates_only_the_submitted_draft_and_preserves_normal_plans(self):
        self.apply(FIRST)
        plan = self.config('plan', '-', data=NEXT)
        self.assertEqual(self.config('plan', '--editor', '-', data=NEXT), plan)
        for draft, expected in [('', 'missing schema'), ('schema=99', 'unsupported schema'),
                                ('schema=1\r\n# 𐐀 φ private-value\r\n[navigation]\r\npark_seconds=0', 'whole seconds'),
                                ('schema="𐐀private-value" !!', 'invalid TOML'),
                                ('schema=1\n"private-value"=42', 'unknown'),
                                ('schema=1\n[bindings]\n"alt+z"="private-value"', 'action'),
                                ('schema=1\nschema=2', 'duplicate'), ('schema=1\nnavigation = [', 'invalid TOML')]:
            with self.subTest(draft=draft):
                data = draft.encode()
                result = self.invoke('plan', '--editor', '-', data=data)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'private-value', result.stdout + result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(set(report), {'base', 'draftError'})
                self.assertEqual(report['base'], plan['base'])
                issue = report['draftError']
                self.assertEqual(set(issue), {'byte', 'line', 'column', 'reason'})
                self.assertIn(expected, issue['reason'])
                self.assertTrue(0 <= issue['byte'] <= len(data))
                before = data[:issue['byte']].decode()
                self.assertEqual(issue['line'], 1 + before.count('\n'))
                self.assertEqual(issue['column'], 1 + len(before.rsplit('\n', 1)[-1]))
                if 'park_seconds' in draft:
                    self.assertEqual(data[issue['byte']:], b'0')
                if '!!' in draft:
                    self.assertEqual(data[issue['byte']:], b'!!')
                regular = self.invoke('plan', '-', data=data)
                self.assertEqual(regular.stdout, b'')
                self.assertEqual(regular.stderr, result.stderr)
        self.assertEqual(self.path.read_bytes(), FIRST)
        self.config('plan', '--editor', '-', data=b'\xff', failure='UTF-8')
        self.config('plan', '--editor', '-', data=b'x' * ((256 << 10) + 1), failure='256 KiB')
        self.path.write_bytes(b'schema=8')
        self.config('plan', '--editor', '-', data=b'schema=99', failure='Profile rejected')
        self.assertEqual(self.path.read_bytes(), b'schema=8')

    def test_reviewed_external_source_becomes_the_fallback_without_rotating_rollback(self):
        self.assertFalse(self.config('plan', '-', data=self.config('show')['source'].encode())['sourceUnchanged'])
        self.apply(NEXT)
        self.apply(b'schema=1\n')
        self.path.write_bytes(FIRST)
        source = self.path.stat()
        review = self.config('plan', self.path)
        self.assertTrue(review['sourceUnchanged'])
        self.assertFalse(self.config('plan', '-', data=FIRST.replace(b'\r\n', b'\n'))['sourceUnchanged'])
        self.path.write_bytes(b'schema=9\n')
        self.assertEqual(self.config('show')['source'], 'schema=1\n')
        self.path.write_bytes(FIRST + b'# later\r\n')
        self.config('apply', '-', review['plan'], data=FIRST, failure='review again')
        self.path.write_bytes(FIRST)
        self.config('apply', self.path, review['plan'])
        self.assertEqual(self.path.stat().st_ino, source.st_ino)
        self.assertEqual(self.config('plan', '--previous')['source'].encode(), NEXT)
        accepted = self.path.with_name('.gentrix.toml.gentrix-accepted')
        approved = accepted.stat()
        self.apply(FIRST)
        self.assertEqual(accepted.stat().st_ino, approved.st_ino)
        self.path.write_bytes(b'schema=2\n')
        backup = self.config('show')
        self.assertIn('last approved', backup['warning'])
        self.assertEqual(backup['source'].encode(), FIRST)
        self.assertEqual(self.path.read_bytes(), b'schema=2\n')

    def test_initial_approval_checks_the_managed_target_and_refuses_unsafe_recovery(self):
        self.path.parent.mkdir(parents=True)
        target = self.home / 'managed.toml'
        target.write_bytes(FIRST)
        self.path.symlink_to(target)
        accepted = self.home / '.managed.toml.gentrix-accepted'
        previous = self.home / '.managed.toml.gentrix-previous'
        plan = self.config('plan', '-', data=FIRST)
        self.assertTrue(plan['sourceUnchanged'])
        target.chmod(0o400)
        self.config('apply', '-', plan['plan'], data=FIRST, failure='read-only')
        self.assertFalse(accepted.exists())
        target.chmod(0o600)
        accepted.write_bytes(NEXT)
        accepted.chmod(0o400)
        self.config('apply', '-', plan['plan'], data=FIRST, failure='read-only')
        self.assertEqual(accepted.read_bytes(), NEXT)
        accepted.unlink()
        accepted.symlink_to(target)
        self.config('apply', '-', plan['plan'], data=FIRST, failure='unsafe')
        self.assertTrue(accepted.is_symlink())
        accepted.unlink()
        self.config('apply', '-', plan['plan'], data=FIRST)
        self.assertEqual(accepted.read_bytes(), FIRST)
        self.assertEqual(accepted.stat().st_mode & 0o777, 0o600)
        self.assertFalse(previous.exists())
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), FIRST)

    def test_exact_bytes_preview_races_and_rollback(self):
        self.config('init')
        self.config('init', failure='already exists')
        self.apply(FIRST)
        review = self.config('plan', '-', data=NEXT)
        self.assertEqual(review['changes'], [{'key': 'navigation.park_seconds', 'before': 77, 'after': 'unlimited'}])
        self.assertEqual(self.path.read_bytes(), FIRST)
        self.config('apply', '-', review['plan'], data=NEXT + b'# later\n', failure='review again')
        self.path.write_bytes(FIRST + b'# unrelated edit\r\n')
        self.config('apply', '-', review['plan'], data=NEXT, failure='review again')
        self.assertTrue(self.path.read_bytes().endswith(b'# unrelated edit\r\n'))
        self.path.write_bytes(FIRST)
        other = b'schema=1\n[navigation]\npark_seconds=12\n'
        competing = self.config('plan', '-', data=other)
        def submit(pair):
            candidate, plan = pair
            return self.invoke('apply', '-', plan['plan'], data=candidate)
        with ThreadPoolExecutor(2) as executor:
            results = list(executor.map(submit, [(NEXT, review), (other, competing)]))
        self.assertCountEqual([r.returncode for r in results], [0, 1])
        self.assertEqual(self.path.read_bytes(), NEXT if results[0].returncode == 0 else other)
        undo = self.config('plan', '--previous')
        self.assertEqual(undo['source'].encode(), FIRST)
        self.config('rollback', undo['plan'])
        self.assertEqual(self.path.read_bytes(), FIRST)
        self.config('rollback', undo['plan'], failure='review again')

    def test_literal_shortcuts_are_data_not_programs(self):
        def read(fmt, source):
            report = self.config('shortcuts', 'read', fmt, '-', data=source.encode())
            self.assertNotIn('sensitive-token', json.dumps(report))
            return report['rows']
        first, second = read('tmux', 'set -g prefix C-b\nset -g prefix2 C-a')
        self.assertEqual((first['chord'], first['action'], first['selected']), ('ctrl+b', 'leader', True))
        self.assertEqual((second['chord'], second['action'], second['held'], second['selected']),
                         ('ctrl+a', 'leader.alternate', True, False))
        rex = read('rex', 'rex.bind("ctrl+b>x", "pane.zoom")\nrex.bind("ctrl+a>y", "pane.focus.left")')
        self.assertEqual([(row['chord'], row['action']) for row in rex[2:]],
                         [('ctrl+a', 'leader.alternate'), ('leader y', 'pane.left')])
        self.assertTrue(all(row['held'] and not row['selected'] for row in rex[2:]))
        for fmt, source in [('tmux', 'bind x kill-window'), ('rex', 'rex.bind("alt+x", "client.tab.close")')]:
            row, = read(fmt, source)
            self.assertEqual(row['action'], 'tab.close')
            self.assertTrue(row['held'])
            self.assertFalse(row['selected'])
            self.assertIn('Park review', row['note'])
        for fmt, source in [('tmux', 'bind l last-pane'), ('tmux', 'bind l select-pane -l'),
                            ('herdr', '[keys]\nlast_pane="prefix+l"')]:
            row, = read(fmt, source)
            self.assertEqual((row['chord'], row['action']), ('leader l', 'pane.last'))
            self.assertTrue(row['held'] and not row['selected'])
            self.assertIn('this tab and window', row['note'])
        mode, = read('herdr', '[keys]\nresize_mode="prefix+r"')
        self.assertEqual((mode['chord'], mode['action']), ('leader r', 'resize.mode'))
        self.assertTrue(mode['held'] and not mode['selected'])
        self.assertIn('Enter or Escape', mode['note'])
        proposal = dict(source='schema=1\n', rows=[dict(chord=mode['chord'], action=mode['action'])])
        staged = self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(proposal).encode())
        winners = {row['source']: row for row in staged['keyboard']['rules']}
        self.assertEqual(winners['leader r']['shadows'], 'review.open')
        for chord in ('leader r', 'leader shift+r'):
            row = winners[chord]
            self.assertEqual((row['action'], row['contexts'], row['available']), ('resize.mode', ['terminal'], True))
            self.assertIn('Ordinary typing is blocked', ' '.join(row['warnings']))
        for command in ('last-window', 'last'):
            recent, = read('tmux', 'bind l ' + command)
            self.assertEqual((recent['chord'], recent['action']), ('leader l', 'tab.recent'))
            self.assertTrue(recent['held'] and not recent['selected'])
            self.assertIn('not the last strip position', recent['note'])
            targeted, = read('tmux', 'bind l ' + command + ' -t other')
            self.assertFalse(targeted['selected'] or targeted['action'])
        for source in ('bind l last-pane -t other', 'bind l select-pane -l -t other'):
            row, = read('tmux', source)
            self.assertFalse(row['selected'] or row['action'])
        remove, = read('tmux', 'bind x kill-pane')
        self.assertEqual(remove['action'], 'pane.close')
        self.assertTrue(remove['held'])
        self.assertFalse(remove['selected'])
        self.assertIn('finished split only', remove['note'])
        rows = read('tmux', '''set -g prefix C-b
bind % split-window -h
bind '"' split-window -v
bind -r H resize-pane -L 5
bind -n M-Left select-pane -L
bind C-b send-prefix
unbind-key p
source-file sensitive-token
bind x run-shell "touch sensitive-token"
bind q split-window -h sh -c 'touch sensitive-token'
bind a select-pane -L ; run-shell "touch sensitive-token"
%if 1
bind i select-pane -U
%endif
''')
        selected = lambda rules: [(r['chord'], r['action']) for r in rules if r['selected']]
        self.assertEqual(selected(rows), [('ctrl+b', 'leader'), ('leader shift+5', 'split.right'),
                         ("leader shift+'", 'split.down'), ('leader shift+h', 'resize.left'),
                         ('alt+left', 'pane.left'), ('leader leader', 'leader.send'), ('leader p', 'remove')])
        self.assertTrue(all(row['note'] for row in rows if not row['selected']))
        rows = read('rex', '''rex.bind("ctrl+b>d", "pane.split", { direction = "right" })
rex.bind("ctrl+b>z", "pane.zoom")
rex.bind('alt+h', 'pane.focus.left')
rex.unbind("alt+j")
rex.bind('alt+x', 'client.tab.goto', {index=2})
rex.bind('alt+9', 'client.tab.goto', {index=-1})
rex.bind('alt+7', 'client.tab.goto', {index=-2})
rex.bind('alt+6', 'client.tab.goto', {index=2-1})
rex.bind('alt+w', function() os.execute('touch sensitive-token') end)
if false then
rex.bind("alt+u", "pane.zoom")
end
''')
        self.assertEqual(selected(rows), [('ctrl+b', 'leader'), ('leader d', 'split.right'),
                         ('leader z', 'pane.zoom'), ('alt+h', 'pane.left'), ('alt+j', 'remove'),
                         ('alt+x', 'tab.2'), ('alt+9', 'tab.last')])
        self.assertFalse((self.home / 'sensitive-token').exists())
        self.assertFalse(self.path.exists())

    def test_structured_shortcuts_hold_scoped_rules_and_refuse_duplicates(self):
        def read(fmt, text):
            return self.config('shortcuts', 'read', fmt, '-', data=text.encode())['rows']
        def held(row, chord, action):
            self.assertEqual((row['chord'], row['action']), (chord, action))
            self.assertTrue(row['held'] and not row['selected'])
            self.assertIn('global', row['note'])
        t3 = read('t3', '''[{"key":"mod+alt+d","command":"terminal.splitVertical"},
                            {"key":"mod+g","command":"terminal.toggle","when":"sensitive-token"},
                            {"key":"ctrl+c","command":"terminal.next"}]''')
        self.assertEqual((t3[0]['chord'], t3[0]['action']), ('primary+alt+d', 'split.down'))
        held(t3[1], 'primary+g', 'terminal.open')
        self.assertNotIn('sensitive-token', str(t3))
        self.assertFalse(t3[2]['selected'])
        self.assertIn('protected', t3[2]['note'])
        for fmt, text, action in [
            ('t3', '[{"key":"alt+j","command":"thread.next"}]', 'task.next'),
            ('herdr', '{"global":{"alt+k":"space.prev"}}', 'task.previous'),
            ('herdr', '[keys]\nnext_workspace="alt+j"', 'task.next'),
        ]:
            row, = read(fmt, text)
            self.assertEqual(row['action'], action)
            self.assertTrue(row['held'] and not row['selected'])
            self.assertIn('across local spaces', row['note'])
        agents = read('herdr', '[keys]\nfocus_agent="prefix+1..9"\nnext_agent="alt+j"\nprevious_agent="alt+k"')
        agent_keys = {f'leader {i}': f'agent.{i}' for i in range(1, 10)}
        agent_keys.update({'alt+j': 'agent.next', 'alt+k': 'agent.previous'})
        self.assertEqual({r['chord']: r['action'] for r in agents}, agent_keys)
        for row in agents:
            self.assertTrue(row['held'] and not row['selected'])
            self.assertIn('filtered display order', row['note'])
        chosen = [dict(chord=k, action=v) for k, v in agent_keys.items()]
        plan = self.config('shortcuts', 'stage', 'merge', '-',
                           data=json.dumps(dict(source='schema=1\n', rows=chosen)).encode())
        rules = {row['source']: row for row in plan['keyboard']['rules']}
        for key, action in agent_keys.items():
            self.assertEqual(rules[key]['action'], action)
            self.assertTrue(rules[key]['available'])
            self.assertIn('filtered display order', ' '.join(rules[key]['warnings']))
            self.assertEqual(rules[key]['contexts'], ['terminal', 'inspector', 'desk'])
        self.assertIn('desk', rules['ctrl+space']['contexts'])
        positions = read('herdr', '[keys]\nswitch_workspace="alt+1..9"')
        self.assertEqual([(row['chord'], row['action']) for row in positions],
                         [(f'alt+{n}', f'task.{n}') for n in range(1, 10)])
        single, = read('t3', '[{"key":"alt+5","command":"thread.jump.5"}]')
        space, = read('herdr', '{"global":{"alt+9":"space.select:9"}}')
        self.assertEqual((single['action'], space['action']), ('task.5', 'task.9'))
        for row in [*positions, single, space]:
            self.assertTrue(row['held'] and not row['selected'])
            self.assertIn('across local spaces', row['note'])
        proposal = dict(source='schema=1\n', rows=[dict(chord=r['chord'], action=r['action']) for r in positions])
        staged = self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(proposal).encode())
        effective = {row['source']: row for row in staged['keyboard']['rules']}
        for row in positions:
            winner = effective[row['chord']]
            self.assertTrue(winner['available'])
            self.assertEqual(winner['contexts'], ['terminal'])
            self.assertEqual(winner['action'], row['action'])
            self.assertIn('root then splits', ' '.join(winner['warnings']))
        history = read('t3', '[{"key":"alt+right","command":"navigation.forward"},{"key":"alt+left","command":"navigation.back"}]')
        self.assertEqual({r['chord']: r['action'] for r in history if r['selected']},
                         {'alt+right':'navigation.forward', 'alt+left':'navigation.back'})
        orca = read('orca', '''{"version":1, "keybindings":{"terminal.focusNextPane":["Alt+J","Alt+L"]},
                             "platforms":{"linux":{"terminal.equalizePaneSizes":"Alt+="}}}''')
        self.assertEqual([r['chord'] for r in orca if r['selected']], ['alt+j', 'alt+l'])
        held(orca[-1], 'alt+=', 'pane.equalize')
        for fmt, excerpt in [('t3', '[{"key":"alt+g","command":"filePicker.toggle"},{"key":"alt+h","command":"diff.toggle"}]'),
                             ('orca', '{"version":1,"keybindings":{"sidebar.explorer.toggle":"Alt+G","sidebar.sourceControl.toggle":"Alt+H"}}')]:
            rows = read(fmt, excerpt)
            self.assertEqual({r['chord']: r['action'] for r in rows if r['selected']}, {'alt+g':'files.open', 'alt+h':'review.open'})
        desktop = read('herdr', '{"global":{"alt+g":"pane.go:left"},"terminal":{"alt+3":"tab.select:3"}}')
        self.assertEqual(desktop[0]['action'], 'pane.left')
        held(desktop[1], 'alt+3', 'tab.3')
        tui = read('herdr', '''[keys]
prefix = "ctrl+b"
switch_tab = "prefix+1..9"
focus_pane_left = ["prefix+h","alt+h"]
''')
        self.assertEqual(len(tui), 12)
        self.assertIn(('leader 9', 'tab.9'), [(r['chord'], r['action']) for r in tui])
        for fmt, text, reason in [
            ('t3', b'[{"key":"ctrl+p","key":"ctrl+h","command":"terminal.new"}]', 'duplicate'),
            ('orca', b'{"version":2}', 'version 1'),
            ('orca', b'{"platforms":{"linux":{"unknown":1,"unknown":2}}}', 'duplicate'),
            ('herdr', b'[keys]\nzoom="ctrl+b"\nzoom="alt+z"', 'duplicate'),
            ('gentrix', b'schema=2', 'unsupported schema'),
        ]:
            self.config('shortcuts', 'read', fmt, '-', data=text, failure=reason)

    def test_directional_swaps_require_review_even_after_import(self):
        directions = dict(h='left', j='down', k='up', l='right')
        source = '[keys]\n' + ''.join(f'swap_pane_{side}="prefix+{key.upper()}"\n' for key, side in directions.items())
        rows = self.config('shortcuts', 'read', 'herdr', '-', data=source.encode())['rows']
        expected = {'leader shift+' + key: 'swap.' + side for key, side in directions.items()}
        self.assertEqual({row['chord']: row['action'] for row in rows}, expected)
        for row in rows:
            self.assertTrue(row['held'] and not row['selected'])
            self.assertIn('shared layout for all windows', row['note'])
        proposal = dict(source='schema=1\n', rows=[dict(chord=k, action=v) for k, v in expected.items()])
        staged = self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(proposal).encode())
        keys = {row['source']: row for row in staged['keyboard']['rules']}
        for chord, action in expected.items():
            row = keys[chord]
            self.assertEqual((row['action'], row['contexts'], row['available']), (action, ['terminal'], True))
            self.assertIn('visible neighbor', ' '.join(row['warnings']))

    def test_herdr_tui_preserves_prefix_arrays_and_exact_indexed_triggers(self):
        def read(text):
            return self.config('shortcuts', 'read', 'herdr', '-', data=text.encode())['rows']
        source = '''[keys]
prefix = ["ctrl+b", "meta+Q", "super+l"]
switch_tab = ["prefix+3", "5+control"]
switch_workspace = "prefix+shift+7"
focus_agent = "option+9"
zoom = "prefix+Z"
next_agent = "meta+j"
previous_agent = "cmd+k"
[keys.indexed]
tabs = "super+shift"
workspaces = "control+option"
agents = "meta+shift"
'''
        rows = read(source)
        expected = {'ctrl+b':'leader', 'alt+shift+q':'leader.alternate', 'meta+l':'leader.alternate',
                    'leader 3':'tab.3', 'ctrl+5':'tab.5', 'leader shift+7':'task.7', 'alt+9':'agent.9',
                    'leader shift+z':'pane.zoom', 'alt+j':'agent.next', 'meta+k':'agent.previous'}
        for prefix, action, group in [('meta+shift', 'tab', 'tabs'), ('ctrl+alt', 'task', 'workspaces'),
                                      ('alt+shift', 'agent', 'agents')]:
            expected.update({f'{prefix}+{i}': f'{action}.{i}' for i in range(1, 10)})
            origins = [source.splitlines()[int(r['location'].split()[1]) - 1] for r in rows
                       if r['chord'].startswith(prefix + '+') and r['chord'][-1].isdigit()]
            self.assertEqual([line.split()[0] for line in origins], [group] * 9)
        self.assertEqual({row['chord']: row['action'] for row in rows}, expected)
        for row in rows:
            held = row['action'].startswith(('agent.', 'task.', 'leader.alternate'))
            self.assertEqual((row['held'], row['selected']), (held, not held))
        chosen = [dict(chord=k, action=v) for k, v in expected.items()]
        stage = dict(source='schema=1\n', rows=chosen)
        plan = self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(stage).encode())
        self.assertEqual(plan['keyboard']['leader'], 'ctrl+b')
        winners = {r['source']: r['action'] for r in plan['keyboard']['rules'] if r['origin'] == 'profile'}
        self.assertEqual(winners, expected)
        duplicates = read('[keys]\nswitch_tab="alt+4"\n[keys.indexed]\nagents="meta"')
        stage['rows'] = [dict(chord=r['chord'], action=r['action']) for r in duplicates]
        self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(stage).encode(), failure='duplicate shortcut')
        self.assertFalse(self.path.exists())

    def test_herdr_tui_never_expands_invalid_groups_or_exposes_unknown_source(self):
        rows = self.config('shortcuts', 'read', 'herdr', '-', data=b'''[keys]
prefix = ["prefix+q", "super+v", "ctrl+y"]
focus_agent = ["prefix+0", "alt+10", "alt+11..9", "1..9+1..9", "primary+1..9"]
tabs = "ctrl"
[keys.indexed]
agents = "prefix+alt"
workspaces = ["alt"]
tabs = "hyper"
private-token = "secret-value"
''')['rows']
        self.assertEqual(len(rows), 13)
        self.assertFalse(any(r['selected'] for r in rows))
        self.assertEqual([(r['chord'], r['action']) for r in rows if r['chord']], [('ctrl+y', 'leader.alternate')])
        self.assertNotIn('private-token', str(rows))
        self.assertNotIn('secret-value', str(rows))
        self.assertIn('protected', rows[1]['note'])
        many = b'[keys]\nfocus_agent = [' + b'"prefix+1..9",' * 57 + b']'
        self.config('shortcuts', 'read', 'herdr', '-', data=many, failure='512')

    def test_shortcut_revision_preserves_comments_crlf_and_symlink(self):
        self.path.parent.mkdir(parents=True)
        managed = self.home / 'dotfile'
        old = FIRST + b'[bindings] # my shortcuts\r\n"Control-B" = "leader" # old\r\n"Alt+z" = "pane.next" # zoom\r\n'
        managed.write_bytes(old)
        self.path.symlink_to(managed)
        def plan(mode, *pairs):
            data = json.dumps([dict(chord=k, action=a) for k, a in pairs]).encode()
            return self.config('shortcuts', 'plan', mode, '-', data=data)
        proposed = plan('merge', ('alt+z', 'pane.zoom'), ('leader %', 'split.right'))
        self.assertEqual(managed.read_bytes(), old)
        text = proposed['source'].encode()
        self.assertIn(b'"Alt+z" = "pane.zoom" # zoom\r\n', text)
        self.assertIn(b'"leader shift+5" = "split.right"\r\n', text)
        self.assertTrue(text.startswith(FIRST))
        self.assertNotIn(b'\n', text.replace(b'\r\n', b''))
        self.assertEqual(proposed['keyboard']['leader'], 'ctrl+b')
        managed.write_bytes(old + b'# concurrent\r\n')
        self.config('apply', '-', proposed['plan'], data=text, failure='review again')
        managed.write_bytes(old)
        applied = self.config('apply', '-', proposed['plan'], data=text)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(managed.read_bytes(), text)
        self.assertEqual(applied['base'], self.config('show')['base'])
        self.assertNotEqual(proposed['base'], applied['base'])
        self.assertEqual(self.config('plan', '--previous')['source'].encode(), old)
        removal = plan('merge', ('ctrl+b', 'remove'))
        self.assertEqual(removal['keyboard']['leader'], 'ctrl+space')
        self.assertIn('alt+z', removal['intent']['bindings'])
        replacement = plan('replace', ('alt+h', 'pane.left'))
        self.assertEqual(replacement['intent']['bindings'],
                         {'alt+h': 'pane.left', 'ctrl+space': 'leader', 'leader leader': 'leader.send'})
        self.assertIn('# zoom', replacement['source'])
        self.assertEqual(replacement['intent']['navigation']['park_seconds'], 77)
        reset = self.config('shortcuts', 'plan', 'reset')
        self.assertTrue(reset['source'].encode().startswith(FIRST))
        self.assertFalse(any(r['origin'] == 'profile' for r in reset['keyboard']['rules']))
        self.assertEqual(managed.read_bytes(), text)

    def test_shortcut_removals_cannot_hide_physical_conflicts(self):
        source = b'schema=1\n[bindings]\n"primary+k"="palette"\n"ctrl+b"="leader"\n'
        self.apply(source)
        self.config('shortcuts', 'plan', 'replace', '-', failure='conflict',
                    data=b'[{"chord":"primary+i","action":"files.open"},{"chord":"ctrl+shift+i","action":"review.open"}]')
        for left, right in [
            ('primary+k', 'ctrl+shift+k'), ('primary+alt+k', 'meta+alt+k'),
            ('primary+shift+k', 'ctrl+shift+k'), ('leader primary+k', 'leader ctrl+k'),
            ('leader leader', 'leader ctrl+b'),
        ]:
            for action in ('remove', 'pane.zoom'):
                for order in (False, True):
                    rows = [dict(chord=left, action='remove'), dict(chord=right, action=action)]
                    if order:
                        rows.reverse()
                    rows.append(dict(chord='ctrl+b', action='leader'))
                    with self.subTest(left=left, right=right, action=action, reverse=order):
                        self.config('shortcuts', 'plan', 'replace', '-', data=json.dumps(rows).encode(),
                                    failure='conflict')
        self.config('shortcuts', 'plan', 'merge', '-',
                    data=b'[{"chord":"ctrl+shift+k","action":"remove"}]', failure='conflict')
        plan = self.config('shortcuts', 'plan', 'merge', '-',
                           data=b'[{"chord":"Mod-K","action":"remove"},{"chord":"leader k","action":"palette"}]')
        self.assertEqual(plan['intent']['bindings'], {'ctrl+b': 'leader', 'leader leader': 'leader.send',
                                                      'leader k': 'palette'})
        self.assertEqual(self.path.read_bytes(), source)

    def test_shortcut_staging_forms_and_boundaries(self):
        def stage(source, mode, pairs, failure=None):
            request = dict(source=source, rows=[dict(chord=k, action=a) for k, a in pairs])
            return self.config('shortcuts', 'stage', mode, '-', data=json.dumps(request).encode(), failure=failure)
        inputs = [
            'schema=1\n[bindings]\n"alt+h"="pane.left"\n"alt+j"="pane.down"',
            'schema=1\nbindings."alt+h"="pane.left"\nbindings."alt+j"="pane.down" # here',
            'schema=1\nbindings = { "alt+h" = "pane.left", "alt+j" = "pane.down" }',
            'schema=1\n[bindings] # no newline',
            'schema=1 # [bindings]',
        ]
        for source in inputs:
            with self.subTest(source=source):
                proposal = stage(source, 'merge', [('alt+j', 'remove'), ('leader %', 'pane.zoom')])
                read = self.config('shortcuts', 'read', 'gentrix', '-', data=proposal['source'].encode())
                pairs = {r['chord']: r['action'] for r in read['rows']}
                self.assertEqual(pairs.get('leader shift+5'), 'pane.zoom')
                self.assertNotIn('alt+j', pairs)
                self.assertEqual('alt+h' in pairs, 'alt+h' in source)
                reset = stage(proposal['source'], 'reset', [])
                self.assertEqual(self.config('shortcuts', 'read', 'gentrix', '-', data=reset['source'].encode())['rows'], [])
        for rows, reason in [
            ([], 'select shortcuts'),
            ([('leader %', 'pane.zoom'), ('leader shift+5', 'pane.left')], 'duplicate'),
            ([('ctrl+shift+k', 'pane.next'), ('primary+k', 'palette')], 'conflict'),
            ([('ctrl+c', 'palette')], 'protected'),
            ([('ctrl+b', 'leader'), ('leader ctrl+b', 'split.right')], 'conflict'),
            ([('alt+k', 'run-shell')], 'supported action'),
            ([('alt+k', 'pane.left')] * 513, '512'),
        ]:
            stage('schema=1', 'replace', rows, failure=reason)
        many = b'bind h select-pane -L\n' * 512
        self.assertEqual(len(self.config('shortcuts', 'read', 'tmux', '-', data=many)['rows']), 512)
        self.config('shortcuts', 'read', 'tmux', '-', data=many * 2, failure='512')
        full = b'bind h select-pane -L\n#'.ljust(256 * 1024, b'x')
        self.assertEqual(len(self.config('shortcuts', 'read', 'tmux', '-', data=full)['rows']), 1)
        self.config('shortcuts', 'read', 'tmux', '-', data=full + b'x', failure='256 KiB')
        self.config('shortcuts', 'read', 'tmux', '-', data=b'\xff', failure='UTF-8')
        self.assertFalse(self.path.exists())

    def test_list_keys_project_independent_winners_and_preserve_absence(self):
        source = FIRST + b'[bindings]\r\n"ctrl+j"="pane.next" # terminal only\r\n'
        base = self.config('check', '-', data=source)
        self.assertNotIn('list_keys', base['intent'])
        default = dict(first='ctrl+home', last='ctrl+end', page_up='pageup', page_down='pagedown',
                       previous='off', next='off')
        defaults = dict(search=default, palette=default, activity=default)
        draft = self.config('list-keys', data=source)
        self.assertEqual(draft['source'].encode(), source)
        self.assertEqual(draft['overrides'], {})
        self.assertEqual(draft['lists'], defaults)
        self.assertEqual(draft['lists'], base['keyboard']['lists'])
        self.assertEqual(self.config('explain', 'list_keys')['keyboard']['lists'], defaults)
        self.assertCountEqual(draft['choices'], [
            'off', 'pageup', 'pagedown', 'home', 'end', 'ctrl+home', 'ctrl+end', 'ctrl+j', 'ctrl+k',
            'alt+up', 'alt+down', 'alt+home', 'alt+end', 'ctrl+pageup', 'ctrl+pagedown',
        ])
        overrides = dict(search_next='ctrl+j', search_first='off', palette_previous='ctrl+j',
                         activity_page_down='ctrl+j', activity_last='ctrl+end')
        staged = self.config('list-keys', *(f'{k}={v}' for k, v in overrides.items()), data=source)
        updated = staged['source'].encode()
        self.assertTrue(updated.startswith(source))
        self.assertNotIn(b'\n', updated.replace(b'\r\n', b''))
        expected = dict(search=dict(default, first='off', next='ctrl+j'),
                        palette=dict(default, previous='ctrl+j'),
                        activity=dict(default, page_down='ctrl+j'))
        self.assertEqual(staged['lists'], expected)
        self.assertEqual(staged['overrides'], overrides)
        plan = self.config('plan', '-', data=updated)
        self.assertFalse(self.path.exists())
        self.assertEqual(plan['keyboard']['rules'], base['keyboard']['rules'])
        self.assertNotEqual(plan['fingerprint'], base['fingerprint'])
        self.assertEqual(plan['intent']['list_keys'], overrides)
        self.assertEqual(plan['keyboard']['lists'], expected)
        saved = self.config('apply', '-', plan['plan'], data=updated)
        explanation = self.config('explain', 'list_keys')
        self.assertEqual(explanation['value'], overrides)
        self.assertEqual(explanation['origins'], {f'list_keys.{k}': 'profile' for k in overrides})
        self.assertEqual(self.config('explain', 'list_keys.search_first')['value'], 'off')
        for report in [saved, explanation, self.config('explain', 'bindings'), self.config('desktop')]:
            self.assertEqual(report['keyboard'], plan['keyboard'])
        export = self.invoke('export', '--exact')
        self.assertEqual(export.returncode, 0, export.stderr)
        self.assertEqual(self.config('check', '-', data=export.stdout)['intent'], saved['intent'])
        reset = self.config('list-keys', *(f'{k}=default' for k in overrides), data=updated)
        self.assertEqual(reset['overrides'], {})
        self.assertEqual(reset['lists'], defaults)
        self.assertEqual(self.path.read_bytes(), updated)
        self.path.write_bytes(updated + b'activity_first="ctrl+j"\r\n')
        self.config('desktop', failure='conflict')
        self.assertEqual(self.config('show')['keyboard']['lists'], expected)
        self.path.write_text(reset['source'])
        self.assertEqual(self.config('desktop')['keyboard']['lists'], defaults)
        self.assertEqual(self.config('show')['fingerprint'], base['fingerprint'])

    def test_list_key_splices_preserve_comments_and_other_draft_edits(self):
        header = 'schema=1 # [list_keys]\r\n'
        tail = '\r\n[appearance]\r\nfont = "Draft Mono" # pending\r\n[bindings]\r\n"alt+up"="pane.up"'
        for before, after in [
            ('[list_keys] # scoped\r\n"search_next"  = \'alt+up\' # next\r\npalette_last="off" # last',
             '[list_keys] # scoped\r\nactivity_first = "home"\r\n"search_next"  = "ctrl+j" # next\r\n # last'),
            ('  "list_keys" . search_next="alt+up" # next\r\nlist_keys.palette_last="off" # last',
             'list_keys.activity_first = "home"\r\n  "list_keys" . search_next="ctrl+j" # next\r\n # last'),
            ('list_keys = { search_next = "alt+up", palette_last="off" } # inline',
             'list_keys = {activity_first = "home",  search_next = "ctrl+j"  } # inline'),
        ]:
            with self.subTest(before=before):
                source = (header + before + tail).encode()
                stage = self.config('list-keys', 'search_next=ctrl+j', 'palette_last=default',
                                    'activity_first=home', data=source)
                self.assertEqual(stage['source'], header + after + tail)
                self.assertEqual(stage['overrides'], dict(activity_first='home', search_next='ctrl+j'))
                same = self.config('list-keys', 'search_next=ctrl+j', data=stage['source'].encode())
                self.assertEqual(same, stage)
                shortcut = dict(source=stage['source'], rows=[dict(chord='ctrl+j', action='palette')])
                merged = self.config('shortcuts', 'stage', 'merge', '-', data=json.dumps(shortcut).encode())
                self.assertEqual(merged['keyboard']['lists'], stage['lists'])
                self.assertIn(header + after, merged['source'])
                reset = self.config('list-keys', 'activity_first=default', 'search_next=default',
                                    data=merged['source'].encode())
                self.assertEqual(reset['overrides'], {})
                self.assertIn('# pending\r\n', reset['source'])
                self.assertIn('"ctrl+j" = "palette"', reset['source'])
        for source in [b'schema=1 # [list_keys]', b'schema=1\n[list_keys] # no newline',
                       b'schema=1\nlist_keys={}', b'schema=1\nlist_keys.search_last="off"']:
            with self.subTest(source=source):
                staged = self.config('list-keys', 'search_page_down=ctrl+pagedown', data=source)
                self.assertEqual(staged['lists']['search']['page_down'], 'ctrl+pagedown')
        self.assertFalse(self.path.exists())

    def test_list_key_validation_and_atomic_reassignment(self):
        header = b'schema=1\n[list_keys]\n'
        for body, reason in [
            (b'search_nex="home"', 'did you mean search_next'),
            (b'activity_next="default"', 'one of'),
            (b'palette_previous=false', 'one of'),
            (b'search_first="Ctrl+Home"', 'one of'),
            (b'search_first="ctrl+end"', 'search_last (default)'),
            (b'activity_previous="pageup"', 'activity_page_up (default)'),
            (b'palette_page_up="ctrl+j"\npalette_last="ctrl+j"', 'line 4'),
            (b'palette_next="off"\npalette_next="home"', 'duplicate'),
        ]:
            with self.subTest(body=body):
                error = self.config('check', '--strict', '-', data=header + body, failure=reason)
                self.assertRegex(error, r'line [34], column \d+')
                self.config('list-keys', 'search_next=off', data=header + body, failure=reason)
        self.config('list-keys', data=b'schema=1\nlist_keys="bad"', failure='must be a table')
        for args, reason in [
            (['search_next'], 'KEY=VALUE'),
            (['unknown=home'], 'unknown'),
            (['search_next=home', 'search_next=default'], 'duplicate'),
            (['search_next=Ctrl+J'], 'one of'),
            (['search_next=ctrl+c'], 'one of'),
            (['search_next=home" # sensitive-token'], 'one of'),
            (['palette_first=pageup'], 'conflict'),
        ]:
            with self.subTest(args=args):
                error = self.config('list-keys', *args, data=header, failure=reason)
                self.assertNotIn('sensitive-token', error)
        swapped = self.config('list-keys', 'search_first=ctrl+end', 'search_last=ctrl+home', data=header)
        self.assertEqual(swapped['lists']['search']['first'], 'ctrl+end')
        self.config('list-keys', 'search_first=default', data=swapped['source'].encode(), failure='conflict')
        full = (header + b'#').ljust(256 * 1024, b'x')
        self.assertEqual(self.config('list-keys', data=full)['source'].encode(), full)
        self.config('list-keys', 'search_next=home', data=full, failure='256 KiB')
        self.config('list-keys', data=full + b'x', failure='256 KiB')
        self.config('list-keys', data=b'\xff', failure='UTF-8')
        self.assertFalse(self.path.exists())

    def test_settings_catalog_omits_values_and_private_names(self):
        source = b'''schema=1 # sensitive comment
[appearance]
font="Private Font"
[bindings]
"ctrl+k"="palette"
[list_keys]
search_first="alt+home"
[layout.PrivateLayout]
axis="rows"
weights=[50,50]
panes=["terminal","work"]
[[route]]
id="PrivateRoute"
label="Private label"
place="PrivatePlace"
workspace="PrivateSpace"
entry="PrivateEntry"
layout="PrivateLayout"
'''
        saved = self.apply(source)
        catalog = self.config('keys')
        self.assertIn('appearance.font', catalog['keys'])
        self.assertIn('navigation.tabs', catalog['keys'])
        names = [k for k in saved['origins'] if k.split('.')[0] not in ('bindings', 'list_keys', 'layout', 'route')]
        self.assertEqual(catalog, dict(keys=sorted(names), warning=False))
        for private in ('Private', 'sensitive', 'ctrl+k', 'alt+home', self.home.name):
            self.assertNotIn(private, str(catalog))
        self.path.write_bytes(b'schema=2\n')
        self.assertEqual(self.config('keys'), dict(keys=catalog['keys'], warning=True))

    def test_desktop_reload_reports_only_current_presentation(self):
        self.assertFalse(self.config('desktop')['present'])
        self.assertFalse(self.path.exists())
        applied = self.apply(FIRST + b'[bindings]\n"ctrl+b"="leader"\n')
        self.assertEqual(self.config('desktop'), dict(present=True, tabStyle='mini_maps', tabWheel=None, tabDisplay={},
                                                      appearance=dict(theme='Source', background='Matrix',
                                                                      motion='Expressive', speed=100, intensity=100,
                                                                      pointer_shadow=True, caret_echo=True, density='Roomy',
                                                                      finish='Outline'),
                                                      keyboard=applied['keyboard']))
        for setting in ('standard', 'deliberate', 'fast', 'off'):
            self.path.write_text(f'schema=1\n[navigation]\ntab_wheel="{setting}"\n')
            self.assertEqual(self.config('desktop')['tabWheel'], setting)
            self.assertEqual(self.config('explain', 'navigation.tab_wheel')['value'], setting)
        self.path.write_text('schema=1\n[navigation]\ntab_wheel="unknown"\n')
        self.config('desktop', failure='line 3')
        self.path.write_bytes(b'schema=1\n[navigation]\ntabs="compact"\n')
        self.config('desktop', failure='line 3')
        self.assertEqual(self.config('show')['keyboard'], applied['keyboard'])
        self.path.write_bytes(b'schema=1\n[navigation]\ntabs="detailed_maps"\n')
        current = self.config('desktop')
        self.assertEqual(current['tabStyle'], 'detailed_maps')
        self.assertEqual(current['keyboard']['leader'], 'ctrl+space')

    def test_tab_display_absence_and_portable_projection(self):
        source = EXAMPLE.read_bytes()
        original = self.apply(source)
        self.assertEqual(self.config('tab-display', data=source),
                         dict(source=source.decode(), navigation=dict(tabs='mini_maps', agents='nested_sub_agents', sort='manual')))
        optional = ['tab_wheel', 'tab_edge', 'tab_visibility', 'tab_fill', 'tab_width', 'tab_text',
                    'tab_labels', 'status_order']
        for key in optional:
            self.assertNotIn(key, original['intent']['navigation'])
            self.assertNotIn(f'navigation.{key}', original['origins'])
        for edge, visibility, fill, width, text, labels in [
            ('top', 'always', 'natural', 210, 100, 'full'),
            ('bottom', 'multiple', 'even', 400, 75, 'name'),
            ('left', 'hover', 'natural', 140, 150, 'position'),
            ('right', 'hidden', 'even', 280, 125, 'smart'),
            ('top', 'hover', 'natural', 210, 150, 'maps'),
        ]:
            with self.subTest(edge=edge):
                display = dict(tab_edge=edge, tab_visibility=visibility, tab_fill=fill, tab_width=width,
                               tab_text=text, tab_labels=labels)
                settings = dict(display, tabs='detailed_maps', tab_wheel='deliberate', agents='inbox', sort='recent')
                draft = self.config('tab-display', *(f'{k}={v}' for k, v in settings.items()), data=source)
                self.assertEqual(draft['navigation'], settings)
                saved = self.apply(draft['source'].encode())
                self.assertEqual(saved['intent']['navigation'], dict(original['intent']['navigation'], **settings))
                self.assertNotEqual(saved['fingerprint'], original['fingerprint'])
                view = self.config('desktop')
                self.assertEqual(view['tabStyle'], 'detailed_maps')
                self.assertEqual(view['tabWheel'], 'deliberate')
                self.assertEqual(view['tabDisplay'], display)
                self.assertEqual(self.config('desktop', '--local-font')['tabDisplay'],
                                 dict(display, agents='inbox', sort='recent'))
                self.assertNotIn('atlas', str(view).lower())
        exported = self.invoke('export', '--exact')
        self.assertEqual(self.config('check', '--strict', '-', data=exported.stdout)['intent'], saved['intent'])
        self.assertEqual(self.config('explain', 'navigation.tab_text')['origins'], {'navigation.tab_text': 'profile'})

    def test_workspace_launcher_retains_preferred_tool_and_environment(self):
        raw = (b'schema=1\r\nworkspace = { startup=\'Preview\', auto_start=true, environment="Bay" } # private\r\n'
               b'[bay]\r\nmode="copy" # retained')
        inspect = self.config('workspace', data=raw)
        self.assertEqual(inspect['mode'], 'unavailable')
        self.assertEqual(inspect['source'].encode(), raw)
        self.assertEqual(inspect['workspace'], dict(startup='Browser', auto_start=True, environment='Bay'))
        self.assertEqual(inspect['origins'], dict(startup='profile', auto_start='profile', environment='profile'))
        off = self.config('workspace', 'new_spaces=launcher', data=raw)
        self.assertEqual(off['mode'], 'empty')
        self.assertEqual(off['source'].encode(), raw.replace(b'=true', b'=false'))
        only_host = self.config('workspace', 'environment=Host', data=raw)
        self.assertEqual(only_host['mode'], 'unavailable')
        self.assertEqual(only_host['source'].encode(), raw.replace(b'"Bay"', b'"Host"'))
        self.config('workspace', 'new_spaces=shell', data=raw, failure='select Host explicitly')
        for args in [('new_spaces=shell', 'environment=Host'), ('environment=Host', 'new_spaces=shell')]:
            staged = self.config('workspace', *args, data=off['source'].encode())
            self.assertEqual(staged['mode'], 'shell')
            self.assertEqual(staged['source'], only_host['source'].replace("'Preview'", "'Plain shell'"))
        self.assertFalse(self.path.parent.exists())

    def test_workspace_shell_requires_opt_in_and_whole_profile_review(self):
        raw = b'schema=1\r\nworkspace.startup="Terminal" # keep alias\r\n[appearance]\r\ntheme="Source"'
        self.apply(raw)
        idle = self.config('workspace', data=raw)
        self.assertEqual(idle['mode'], 'empty')
        self.assertEqual(idle['origins'], dict(startup='profile', auto_start='daily-1', environment='daily-1'))
        draft = raw.replace(b'Source', b'Tide')
        staged = self.config('workspace', 'new_spaces=shell', data=draft)
        self.assertEqual(staged['mode'], 'shell')
        self.assertEqual(staged['source'].encode(), draft.replace(b'workspace.', b'workspace.auto_start = true\r\nworkspace.'))
        self.assertEqual(staged['origins']['auto_start'], 'profile')
        self.assertEqual(self.path.read_bytes(), raw)
        plan = self.config('plan', '-', data=staged['source'].encode())
        self.assertEqual({c['key'] for c in plan['changes']}, {'workspace.auto_start', 'appearance.theme'})
        self.path.write_bytes(raw + b'\r\n# concurrent edit')
        self.config('apply', '-', plan['plan'], data=staged['source'].encode(), failure='review again')
        self.assertTrue(self.path.read_bytes().endswith(b'# concurrent edit'))
        fresh = self.config('workspace', 'new_spaces=shell', data=b'schema=1')
        self.assertEqual(fresh['origins'], dict(startup='profile', auto_start='profile', environment='daily-1'))
        self.assertEqual(self.config('workspace', data=fresh['source'].encode()), fresh)

    def test_workspace_draft_rejects_ambiguous_assignments_before_saving(self):
        for args in [('new_spaces=shell', 'new_spaces=launcher'), ('environment=Host',) * 2,
                     ('startup=Browser',), ('auto_start=true',), ('new_spaces=agent:OMP',),
                     ('environment=Bay',), ('workspace.auto_start=false',), ('new_spaces=shell\n[private]',)]:
            reason = self.config('workspace', *args, data=FIRST, failure='expected new_spaces')
            self.assertNotIn('private', reason)
        self.config('workspace', 'new_spaces=shell', data=b'schema=1\n[workspace]\nauto_start=1', failure='boolean')
        self.config('workspace', data=b'schema=1\n[appearance]\ntheme="Alien"', failure='appearance.theme')
        raw = b'schema=1\n#'.ljust(256 * 1024, b'x')
        self.config('workspace', 'new_spaces=shell', data=raw, failure='256 KiB')
        self.config('workspace', data=raw + b'x', failure='256 KiB')
        self.assertFalse(self.path.exists())

    def test_alert_draft_preserves_other_routes_and_dotted_inline_or_quoted_fields(self):
        source = b"schema=1\r\nnavigation.alerts = 'badges' # old\r\n[attention]\r\nnotify = ['failure','approval'] # keep"
        draft = self.config('alerts', 'questions=on', 'coalesce_ms=0', 'quiet_hours=23:59-07:30', 'alerts=grouped', data=source)
        self.assertEqual(draft['delivery'], dict(alerts='grouped', questions='on', coalesce_ms=0, quiet_hours='23:59-07:30'))
        self.assertIn("navigation.alerts = 'grouped' # old\r\n", draft['source'])
        self.assertTrue(draft['source'].endswith(' # keep'))
        active = draft['source'].encode()
        self.assertEqual(self.config('check', '--strict', '-', data=active)['intent']['attention']['notify'],
                         ['failure', 'approval', 'question'])
        self.assertEqual(self.config('alerts', 'questions=on', data=active)['source'], draft['source'])
        for layout in ["attention={quiet_hours='10:00-21:00'}", "attention={notify=[], quiet_hours='10:00-21:00'}",
                       "attention={quiet_hours='10:00-21:00', notify=[]}", "'attention'.'quiet_hours'='10:00-21:00'",
                       "[attention]\r\nquiet_hours='''10:00-21:00'''"]:
            with self.subTest(layout=layout):
                raw = f"schema=1\r\n{layout} # leave this".encode()
                edited = self.config('alerts', 'quiet_hours=off', 'questions=off', 'coalesce_ms=2147483647', data=raw)
                self.assertNotIn('quiet_hours', edited['source'])
                self.assertIn('# leave this', edited['source'])
                self.assertEqual(edited['delivery']['quiet_hours'], 'off')
                saved = self.config('check', '--strict', '-', data=edited['source'].encode())['intent']['attention']
                self.assertEqual(saved, dict(notify=[] if 'notify=[]' in layout else ['approval', 'failure'], coalesce_ms=2147483647))
        self.assertFalse(self.path.exists())

    def test_alert_draft_refuses_invalid_or_ambiguous_edits_without_writing(self):
        for arg in ('quiet_hours=24:00-00:01', 'quiet_hours=21:00-21:00', 'quiet_hours=22:59-5:30',
                    'quiet_hours=22:00-08:00" #', 'coalesce_ms=+42', 'coalesce_ms=2147483648',
                    'coalesce_ms=-1', 'questions=true', 'notify=failure', 'alerts=no', 'unknown'):
            self.config('alerts', arg, data=FIRST, failure='invalid alert setting')
        self.config('alerts', 'questions=on', 'questions=off', data=NEXT, failure='duplicate alert setting')
        self.config('alerts', 'quiet_hours=off', data=b'schema=1\n[attention]\nquiet_hours="broken"', failure='line 3')
        self.assertFalse(self.path.exists())

    def test_recovery_draft_preserves_current_source_across_timer_type_changes(self):
        self.assertEqual(self.config('recovery', data=b'schema=1'),
                         dict(source='schema=1', navigation=dict(park_seconds=600, bay_empty_seconds=600)))
        self.apply(FIRST)
        for old, new in [
            ("[navigation]\r\npark_seconds=1 # hold\r\nbay_empty_seconds='''unlimited'''",
             '[navigation]\r\npark_seconds="unlimited" # hold\r\nbay_empty_seconds=2147483647'),
            ('navigation = { park_seconds=0x10, sort="name" }',
             'navigation = {bay_empty_seconds = 2147483647, park_seconds="unlimited", sort="name" }'),
            ('navigation.bay_empty_seconds=1_000',
             'navigation.park_seconds = "unlimited"\r\nnavigation.bay_empty_seconds=2147483647'),
        ]:
            head = 'schema=1\r\n# pending\r\n'
            tail = '\r\n[appearance]\r\ntheme="Tide" # unsaved'
            args = ('recovery', 'park_seconds=unlimited', 'bay_empty_seconds=2147483647')
            draft = self.config(*args, data=(head + old + tail).encode())
            self.assertEqual(draft, dict(source=head + new + tail,
                                         navigation=dict(park_seconds='unlimited', bay_empty_seconds=2147483647)))
            self.assertEqual(self.config(*args, data=draft['source'].encode()), draft)
            self.assertEqual(self.config('recovery', 'park_seconds=1', data=draft['source'].encode())
                             ['navigation'], dict(park_seconds=1, bay_empty_seconds=2147483647))
        self.assertEqual(self.path.read_bytes(), FIRST)

    def test_recovery_draft_rejects_invalid_durations_and_non_policy_keys(self):
        for key in ('park_seconds', 'bay_empty_seconds'):
            for raw in ('0', '2147483648', '+10', '-1', '', '1.2', '0x40', '5m', 'Unlimited', 'unlimited\\n'):
                result = self.invoke('recovery', f'{key}={raw}', data=FIRST)
                self.assertNotEqual(result.returncode, 0, (key, raw))
                self.assertFalse(result.stdout)
            self.config('recovery', f'{key}=1', f'{key}=2', data=FIRST, failure='duplicate')
        self.config('recovery', 'tab_edge=left', data=FIRST, failure='unknown')
        self.config('recovery', 'park_seconds=65', data=FIRST + b'bay_empty_seconds=0', failure='line')
        self.assertFalse(self.path.exists())

    def test_tab_display_splices_only_requested_draft_fields(self):
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(self.home / 'absent')
        head = 'schema=1 # [navigation]\r\n'
        tail = '\r\n[appearance]\r\nfont = "Draft Mono" # pending'
        for before, after in [
            ("[navigation] # strip\r\ntabs = '''mini_maps''' # style\r\ntab_width=0xc8",
             "[navigation] # strip\r\ntab_edge = \"left\"\r\ntabs = '''detailed_maps''' # style\r\ntab_width=0xc8"),
            ("  'navigation' . tabs='mini_maps'\r\nnavigation.tab_width=0xc8",
             "navigation.tab_edge = \"left\"\r\n  'navigation' . tabs='detailed_maps'\r\nnavigation.tab_width=0xc8"),
            ('navigation = { tabs="mini_maps", tab_width=0xc8, sort="name" }',
             'navigation = {tab_edge = "left", tabs="detailed_maps", tab_width=0xc8, sort="name" }'),
        ]:
            with self.subTest(before=before):
                args = ('tabs=detailed_maps', 'tab_width=200', 'tab_edge=left')
                draft = self.config('tab-display', *args, data=(head + before + tail).encode())
                self.assertEqual(draft, dict(source=head + after + tail,
                                             navigation=dict(tabs='detailed_maps', tab_width=200, tab_edge='left',
                                                             agents='nested_sub_agents',
                                                             sort='name' if 'sort=' in before else 'manual')))
                self.assertEqual(self.config('tab-display', *args, data=draft['source'].encode()), draft)
        self.assertTrue(self.path.is_symlink())
        self.assertFalse(self.path.exists())

    def test_tab_display_edits_require_review_of_the_whole_current_draft(self):
        initial = b'schema=1\r\n'
        self.apply(initial)
        pending = initial + b"[appearance]\r\ntheme='Tide' # unsaved"
        draft = self.config('tab-display', 'tab_text=115', data=pending)['source'].encode()
        self.assertEqual(draft, pending + b'\r\n[navigation]\r\ntab_text = 115')
        self.assertEqual(self.path.read_bytes(), initial)
        review = self.config('plan', '-', data=draft)
        self.assertEqual(review['changes'], [dict(key='appearance.theme', before='Source', after='Tide'),
                                             dict(key='navigation.tab_text', before=None, after=115)])
        self.config('apply', '-', review['plan'], data=draft + b'\n', failure='review again')
        self.path.write_bytes(FIRST)
        self.config('apply', '-', review['plan'], data=draft, failure='review again')
        self.assertEqual(self.path.read_bytes(), FIRST)

    def test_ordered_status_draft_preserves_scope_and_can_hide_optional_fields(self):
        raw = (b'schema=1\r\n[navigation]\r\ntab_labels=\'name\' # narrow\r\n'
               b'status_order = ["tabs", "clock"] # private layout\r\npark_seconds=0x40')
        original = self.apply(raw)
        draft = self.config('tab-display', 'status_order=clock,tabs', 'tab_labels=position', data=raw)
        self.assertEqual(draft['source'].encode(), raw.replace(b'"tabs", "clock"', b'"clock","tabs"')
                         .replace(b"'name'", b"'position'"))
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(self.config('tab-display', 'status_order=tabs,clock', data=raw)['source'].encode(), raw)
        saved = self.apply(draft['source'].encode())
        self.assertNotEqual(saved['fingerprint'], original['fingerprint'])
        self.assertEqual(self.config('desktop')['tabDisplay'], dict(tab_labels='position', status_order=['clock', 'tabs']))
        self.assertEqual(self.config('explain', 'navigation.status_order')['value'], ['clock', 'tabs'])
        cleared = self.config('tab-display', 'status_order=', data=raw)
        self.assertEqual(cleared['navigation']['status_order'], [])
        self.assertIn('status_order = [] # private layout', cleared['source'])
        formerly = self.stage_import(raw.decode(), 'schema=1\nnavigation.tab_labels="full"', 'navigation')
        self.assertEqual(formerly['source'], raw.decode().replace("'name'", "'full'"))
        self.assertEqual(self.stage_import(raw.decode(), cleared['source'], 'navigation')['source'], cleared['source'])
        order = ['reviews', 'view', 'parked', 'position', 'panes', 'clock', 'tabs']
        via_inline = self.config('tab-display', 'status_order=' + ','.join(order), data=b'schema=1\nnavigation={}')
        self.assertEqual(self.config('check', '--strict', '-', data=via_inline['source'].encode())
                         ['intent']['navigation']['status_order'], order)
        self.apply(via_inline['source'].encode())
        self.assertEqual(self.config('desktop')['tabDisplay']['status_order'], order)

    def test_tab_display_rejects_malformed_profiles_and_assignments(self):
        head = b'schema=1\n[navigation]\n'
        for field in ('tab_edge="Left"', 'tab_visibility="auto"', 'tab_fill="wide"', 'tab_fill=true',
                      'tab_width="210"', 'tab_width=139', 'tab_width=401', 'tab_text=74', 'tab_text=151',
                      'tab_text=100.0', 'tab_text=100\ntab_text=110', 'tab_labels="quiet"', 'tab_labels=false',
                      'status_order="tabs"', 'status_order=[0]', 'status_order=["clock","clock"]',
                      'status_order=["machine"]', 'status_order=["requests"]'):
            with self.subTest(field=field):
                source = head + field.encode()
                self.config('check', '--strict', '-', data=source, failure='line')
                self.config('tab-display', 'tab_edge=top', data=source, failure='line')
        for args, reason in [
            (['tab_edge'], 'KEY=VALUE'),
            (['tab_edge=right', 'tab_edge=top'], 'duplicate'),
            (['park_seconds=600'], 'unknown'),
            (['custom.base=#ffffff'], 'unknown'),
            (['tabs=Detailed_maps'], 'one of'),
            (['sort=most_recent'], 'one of'),
            (['sort=name', 'sort=recent'], 'duplicate'),
            (['agents=flat'], 'one of'),
            (['agents=inbox', 'agents=nested_sub_agents'], 'duplicate'),
            (['tab_wheel=slow'], 'one of'),
            (['tab_edge=side'], 'one of'),
            (['tab_labels=hidden'], 'one of'),
            (['status_order=clock,tabs,clock'], 'duplicate'),
            (['status_order=clock,'], 'choice'),
            (['status_order=clock,,tabs'], 'choice'),
            (['status_order=clock', 'status_order='], 'duplicate'),
            (['status_order=tabs,panes,clock,parked,tabs'], 'duplicate'),
            (['status_order=reviews,reviews'], 'duplicate'),
            (['status_order=tabs,panes,clock,parked,view,position,reviews,view'], 'at most'),
            (['status_order=approval'], 'invalid entry'),
            (['status_order=tabs,"sensitive-token"'], 'choice'),
            (['tab_edge=left"\npinned=["sensitive-token"]'], 'choice'),
            (['tab_width=+200'], 'decimal'),
            (['tab_width=0xc8'], 'decimal'),
            (['tab_width=401'], '140 to 400'),
            (['tab_text=74'], '75 to 150'),
        ]:
            with self.subTest(args=args):
                error = self.config('tab-display', *args, data=head, failure=reason)
                self.assertNotIn('sensitive-token', error)
        self.config('tab-display', 'tab_visibility=hover', data=(head + b'#').ljust(262144, b'x'), failure='256 KiB')
        self.assertFalse(self.path.exists())

    def test_appearance_editor_splices_draft_without_opening_the_destination(self):
        raw = (b'# source\r\nschema=1\r\n[appearance]\r\neffect = "Matrix" # preview\r\n'
               b'font = "Draft Mono"\r\n[navigation]\r\npark_seconds = 61')
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(self.home / 'absent')
        self.assertEqual(self.config('appearance', data=raw)['source'].encode(), raw)
        data = self.config('appearance', 'theme=Custom', 'background=Aurora', 'intensity=10', 'speed=200',
                           'custom.base=#abdeef', 'custom.secondary=#1144aa', 'density=Compact', 'finish=Flush', data=raw)
        edited = data['source'].encode()
        self.assertIn(b'effect = "Aurora" # preview', edited)
        self.assertIn(b'font = "Draft Mono"', edited)
        self.assertIn(b'[navigation]\r\npark_seconds = 61', edited)
        self.assertNotIn(b'\n', edited.replace(b'\r\n', b''))
        self.assertEqual(self.config('appearance', data=edited), data)
        self.assertEqual(data['appearance']['custom']['base'], '#abdeef')
        self.assertEqual(data['appearance']['custom']['secondary'], '#1144aa')
        self.assertEqual(data['appearance']['background'], 'Aurora')
        self.assertEqual(data['appearance']['speed'], 200)
        self.assertEqual(data['appearance']['density'], 'Compact')
        self.assertEqual(data['appearance']['finish'], 'Flush')
        self.assertTrue(self.path.is_symlink())
        self.assertFalse(self.path.exists())
        for args in [('motion=Still', 'motion=Subtle'), ('effect=Off',), ('theme=Unlisted',), ('density=compact',),
                     ('finish=glass',), ('finish=Flush', 'finish=Outline'), ('leading=Shell',),
                     ('intensity=9',), ('speed=201',), ('custom.panel=#00f',), ('workspace.auto_start=true',),
                     ('custom.secondary=#123456"\n[workspace]\nauto_start=true',)]:
            result = self.invoke('appearance', *args, data=raw)
            self.assertNotEqual(result.returncode, 0, args)
            self.assertFalse(result.stdout)
        self.config('appearance', 'theme=Source', data=b'schema=2\n', failure='schema')
        self.config('appearance', 'theme=Clay', data=b'schema=1\n#'.ljust(262144, b'a'), failure='256 KiB')

    def test_type_draft_preserves_literal_style_and_private_projection(self):
        raw = b"schema=1\r\n[appearance]\r\nfont='Old Mono' # private family\r\nsize=14\r\n"
        draft = self.config('appearance', 'font=New Mono', 'size=28', data=raw)
        expected = raw.replace(b'Old Mono', b'New Mono').replace(b'14', b'28')
        self.assertEqual(draft['source'].encode(), expected)
        self.assertFalse(self.path.exists())
        self.apply(expected)
        self.assertNotIn('New Mono', str(self.config('desktop')))
        private = self.config('desktop', '--local-font')['appearance']
        self.assertEqual((private['font'], private['size']), ('New Mono', 28))
        for size in 1, 256:
            changed = self.config('appearance', f'size={size}', data=expected)
            self.assertEqual(changed['appearance']['size'], size)
        for invalid in ('size=0', 'size=257', 'size=-1', 'size=15.5', 'font=/tmp/f', 'font= bad',
                        'font=bad\\name', "font=foo'\nspeed=100 #", 'font=' + 'a' * 97):
            result = self.invoke('appearance', invalid, data=raw)
            self.assertNotEqual(result.returncode, 0, invalid)
            self.assertFalse(result.stdout)
        self.assertEqual(self.path.read_bytes(), expected)

    def test_terminal_padding_is_optional_bounded_and_resets_only_on_whole_look_import(self):
        source = b"schema=1\r\n[appearance]\r\nfont='Private Mono' # unchanged\r\n"
        original = self.config('check', '--strict', '-', data=source)
        self.assertNotIn('padding', original['intent']['appearance'])
        for value in (0, 4, 32):
            edited = self.config('appearance', f'padding={value}', data=source)['source'].encode()
            self.assertEqual(edited, source.replace(b'font=', f'padding = {value}\r\nfont='.encode()))
            report = self.apply(edited)
            self.assertNotEqual(report['fingerprint'], original['fingerprint'])
            self.assertEqual(report['origins']['appearance.padding'], 'profile')
            effect, = self.config('explain', 'appearance.padding')['effects']
            self.assertEqual((effect['owner'], effect['when']), ('Desktop', 'On reload'))
            self.assertEqual(self.config('desktop')['appearance']['padding'], value)
            self.assertNotIn('Private Mono', str(self.config('desktop')))
            self.assertEqual(self.config('desktop', '--local-font')['appearance']['padding'], value)
            exported = self.invoke('export', '--exact')
            self.assertEqual(exported.returncode, 0, exported.stderr)
            self.assertEqual(self.config('check', '--strict', '-', data=exported.stdout)['intent'], report['intent'])
        for value in ('-1', '33', '1.5', 'false', '"4"', ''):
            self.config('appearance', 'padding=' + value, data=source, failure='appearance.padding')
            self.config('check', '-', data=source + ('padding=' + value).encode(), failure='gentrix:')
        donor = 'schema=1\nappearance.theme="Tide"\nnavigation.park_seconds=40'
        keep = self.stage_import(edited.decode(), donor, 'navigation')
        self.assertEqual(keep['appearance']['padding'], 32)
        replace = self.stage_import(edited.decode(), donor, 'appearance')
        self.assertEqual(replace['appearance']['padding'], 4)
        self.assertIn(dict(key='appearance.padding', before=32, after=4), replace['groups'][0]['changes'])
        self.assertNotIn('padding', self.stage_import(source.decode(), donor, 'appearance')['appearance'])
        self.assertEqual(self.stage_import(source.decode(), edited.decode(), 'appearance')['appearance']['padding'], 32)
        self.assertEqual(self.path.read_bytes(), edited)

    def test_operator_ligatures_are_optional_and_import_without_disclosing_the_font(self):
        source = b"schema=1\r\n[appearance]\r\nfont='Private Mono' # keep\r\n"
        old = self.config('check', '--strict', '-', data=source)
        self.assertNotIn('ligatures', old['intent']['appearance'])
        for mode in ('font', 'off', 'on'):
            edited = self.config('appearance', 'ligatures=' + mode, data=source)['source'].encode()
            self.assertEqual(edited, source.replace(b'font=', f'ligatures = "{mode}"\r\nfont='.encode()))
            report = self.apply(edited)
            self.assertNotEqual(report['fingerprint'], old['fingerprint'])
            self.assertEqual(report['origins']['appearance.ligatures'], 'profile')
            self.assertEqual(self.config('desktop')['appearance']['ligatures'], mode)
            self.assertNotIn('Private Mono', str(self.config('desktop')))
            self.assertEqual(self.config('desktop', '--local-font')['appearance']['ligatures'], mode)
            exported = self.invoke('export', '--exact')
            self.assertEqual(self.config('check', '--strict', '-', data=exported.stdout)['intent'], report['intent'])
        effect, = self.config('explain', 'appearance.ligatures')['effects']
        self.assertEqual((effect['owner'], effect['when']), ('Desktop', 'On reload'))
        for bad in ('true', '1', 'unknown', 'on\nmotion=Still', ''):
            self.assertNotEqual(self.invoke('appearance', 'ligatures=' + bad, data=source).returncode, 0)
        for bad in ('true', '1', '"unknown"'):
            self.config('check', '-', data=source + ('ligatures=' + bad).encode(), failure='gentrix:')
        donor = 'schema=1\nappearance.theme="Tide"\nnavigation.park_seconds=40'
        self.assertEqual(self.stage_import(edited.decode(), donor, 'navigation')['appearance']['ligatures'], 'on')
        reset = self.stage_import(edited.decode(), donor, 'appearance')
        self.assertEqual(reset['appearance']['ligatures'], 'font')
        self.assertIn(dict(key='appearance.ligatures', before='on', after='font'), reset['groups'][0]['changes'])
        self.assertNotIn('ligatures', self.stage_import(source.decode(), donor, 'appearance')['appearance'])
        self.assertEqual(self.stage_import(source.decode(), edited.decode(), 'appearance')['appearance']['ligatures'], 'on')
        self.assertEqual(self.path.read_bytes(), edited)

    def test_cursor_choices_survive_palette_changes_and_still_motion(self):
        raw = b'schema=1\r\n[appearance]\r\npointer_shadow=true # pointer\r\nmotion="Still"'
        draft = self.config('appearance', 'pointer_shadow=false', data=raw)
        self.assertEqual(draft['source'].encode(), raw.replace(b'true', b'false'))
        self.assertTrue(draft['appearance']['caret_echo'])
        self.apply(draft['source'].encode())
        frozen = self.config('desktop')['appearance']
        self.assertFalse(frozen['pointer_shadow'])
        changed = self.config('appearance', 'theme=Iris', 'motion=Expressive', 'caret_echo=false',
                              data=draft['source'].encode())
        self.assertEqual(self.config('desktop')['appearance'], frozen)
        self.apply(changed['source'].encode())
        self.assertEqual(self.config('desktop')['appearance'],
                         dict(frozen, theme='Iris', motion='Expressive', caret_echo=False))
        for bad in ('1', 'yes', 'True', '"false"', 'false #'):
            self.config('appearance', 'caret_echo=' + bad, data=raw, failure='true or false')

    def test_appearance_projection_hides_unused_colors_and_private_fonts(self):
        source = b'''schema=1
[appearance]
theme="Delft"
background="Contours"
intensity=10
speed=200
motion="Subtle"
finish="Glass"
font="Unshared font"
[appearance.custom]
base="#004400"
panel="#116611"
accent="#ffee11"
secondary="#ccffcc"
[navigation]
pinned=["Unshared"]
[layout.test]
axis="rows"
weights=[50,50]
panes=["terminal","work"]
[[route]]
id="Unshared"
label="Unshared project"
place="Local"
workspace="Lab"
entry="Draft"
layout="test"
'''
        self.apply(source)
        look = self.config('desktop')
        self.assertNotIn('Unshared', str(look))
        self.assertEqual(look['appearance'], dict(theme='Delft', background='Contours', intensity=10,
                                                  speed=200, motion='Subtle', pointer_shadow=True, caret_echo=True,
                                                  density='Roomy', finish='Glass'))
        self.path.write_bytes(source.replace(b'Delft', b'Custom'))
        custom = self.config('desktop')['appearance']
        self.assertEqual(custom.pop('custom'), dict(base='#004400', panel='#116611', accent='#ffee11',
                                                    secondary='#ccffcc'))
        self.assertEqual(custom, dict(look['appearance'], theme='Custom'))
        for invalid in (source.replace(b'10', b'9'), source.replace(b'200', b'201'),
                        source.replace(b'Delft', b'delft'), source.replace(b'#004400', b'#00440')):
            self.path.write_bytes(invalid)
            self.config('desktop', failure='line')
            self.assertEqual(self.config('show')['intent']['appearance']['theme'], 'Delft')

    def test_managed_symlink_read_only_and_destination_change(self):
        self.path.parent.mkdir(parents=True)
        a, b = self.home / 'a', self.home / 'b'
        for target in [a, b]:
            target.write_bytes(FIRST)
        self.path.symlink_to(a)
        plan = self.config('plan', '-', data=NEXT)['plan']
        self.path.unlink()
        self.path.symlink_to(b)
        self.config('apply', '-', plan, data=NEXT, failure='review again')
        b.chmod(0o400)
        plan = self.config('plan', '-', data=NEXT)['plan']
        self.config('apply', '-', plan, data=NEXT, failure='read-only')
        self.assertEqual(b.read_bytes(), FIRST)
        b.chmod(0o600)
        self.config('apply', '-', plan, data=NEXT)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(a.read_bytes(), FIRST)
        self.assertEqual(b.read_bytes(), NEXT)
        self.assertEqual(self.config('--file', a, 'show')['intent']['navigation']['park_seconds'], 77)
        b.unlink()
        self.config('show', failure='cannot resolve')
        self.assertTrue(self.path.is_symlink())

    def test_strict_rejections_and_no_interpretation(self):
        self.apply(FIRST)
        header = b'schema=1\n'
        for body in [b'schema=1', b'unknown="sensitive-token"', b'[navigation]\ntabs="compact"',
                     b'[navigation]\npark_seconds=0', b'[navigation]\nbay_empty_seconds=2147483648',
                     b'[bay]\nmode="local"', b'[bay]\nsuggestions="true"',
                     b'[workspace]\nstartup="/bin/touch hidden"',
                     b'[bindings]\n"ctrl+k"="palette"\n"primary+k"="pane.zoom"',
                     b'[bindings]\n"ctrl+shift+s"="pane.zoom"',
                     b'[bindings]\n"leader ctrl+c"="pane.next"',
                     b'[bindings]\n"ctrl+b"="leader"\n"leader ctrl+b"="pane.zoom"',
                     b'[bindings]\n"leader %"="pane.zoom"\n"leader shift+5"="pane.left"',
                     b'[layout.build]\naxis="rows"\nweights=[1.5,2]\npanes=["work","terminal"]\ncompact="tabs"',
                     b'[navigation]\npinned=["missing"]', b'\xff']:
            with self.subTest(body=body):
                diagnostic = self.config('plan', '-', data=header + body, failure='gentrix:')
                self.assertNotIn('sensitive-token', diagnostic)
        for n in [1, 2147483647]:
            text = header + f'[navigation]\npark_seconds={n}\n'.encode()
            self.assertEqual(self.config('check', '-', data=text)['intent']['navigation']['park_seconds'], n)
        full = (header + b'#').ljust(256 * 1024, b'x')
        self.config('check', '-', data=full)
        self.config('check', '-', data=full + b'x', failure='256 KiB')
        self.assertFalse((self.home / 'hidden').exists())
        self.assertEqual(self.path.read_bytes(), FIRST)
        self.path.write_bytes(b'schema=2\n')
        fallback = self.config('show')
        self.assertIn('last approved', fallback['warning'])
        self.assertEqual(fallback['intent']['navigation']['park_seconds'], 77)
        self.config('plan', '-', data=NEXT, failure='Profile rejected')
        self.assertEqual(self.path.read_bytes(), b'schema=2\n')


class RuntimeConfig(LocalDesk):
    def test_delivery_preferences_are_private_and_question_routing_is_explicit(self):
        self.cli('open', '--', '/bin/cat')
        self.assertNotIn('questionDelivery', json.loads(self.cli('tabs')))
        self.assertNotIn('questionDelivery', json.loads(self.cli('config', 'desktop')))
        readiness = ' '.join(json.loads(self.cli('config', 'show'))['readiness'])
        self.assertIn('Agents default: Nested sub-agents', readiness)
        self.assertIn('badge only. No grouped summaries', readiness)
        self.assertEqual(json.loads(self.cli('desk', '--workspace-ui'))['questionDelivery'],
                         dict(grouped=False, quietHours=None, coalesceMs=800))
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True, exist_ok=True)
        for notify, grouped in (('failure', False), ('question', True)):
            path.write_text('schema=1\n[navigation]\nalerts="grouped"\n[attention]\nquiet_hours="22:00-07:30"\n'
                            f'coalesce_ms=0\nnotify=["{notify}"]\n')
            readiness = ' '.join(json.loads(self.cli('config', 'show'))['readiness'])
            self.assertIn('Saving does not start checks', readiness)
            self.assertEqual('grouped summaries after 0 ms' in readiness, grouped)
            self.assertEqual('Questions are excluded' in readiness, not grouped)
            self.assertEqual('22:00-07:30' in readiness, grouped)
            for command in [('config', 'desktop', '--local-font'), ('tabs', '--workspace-ui')]:
                self.assertEqual(json.loads(self.cli(*command))['questionDelivery'],
                                 dict(grouped=grouped, quietHours='22:00-07:30', coalesceMs=0))
            self.assertNotIn('22:00', self.cli('tabs'))

    def test_safe_keyboard_is_independent_of_custom_lists_and_rejected_source(self):
        self.cli('open', '--', '/bin/cat')
        defaults = json.loads(self.cli('config', 'desktop'))['keyboard']
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("schema=1\n[bindings]\n'ctrl+b'='leader'\n[list_keys]\nsearch_next='ctrl+j'\n")
        self.assertNotIn('builtinKeyboard', json.loads(self.cli('tabs')))
        for command in ('tabs', 'desk'):
            data = json.loads(self.cli(command, '--workspace-ui'))
            self.assertEqual(data['builtinKeyboard'], defaults)
            self.assertEqual(data['keyboard']['leader'], 'ctrl+b')
            self.assertNotEqual(data['keyboard']['lists'], defaults['lists'])
        path.write_text('schema=2\n')
        data = json.loads(self.cli('tabs', '--workspace-ui'))
        self.assertTrue(data['profileRejected'])
        self.assertIsNone(data['keyboard'])
        self.assertEqual(data['builtinKeyboard'], defaults)

    def test_host_gate_is_live_and_never_taken_from_approved_backup(self):
        raw = b'schema=1\n[workspace]\nstartup="Browser"\nauto_start=true\n'
        plan = json.loads(self.cli('config', 'plan', '-', data=raw))['plan']
        self.cli('config', 'apply', '-', plan, data=raw)
        self.assertNotIn('hostAllowed', json.loads(self.cli('tabs')))
        self.assertNotIn('hostAllowed', json.loads(self.cli('config', 'desktop')))
        path = self.root / '.config/gentrix/gentrix.toml'
        for extra, allowed in [(b'', True), (b'environment="Bay"', False)]:
            path.write_bytes(raw + extra)
            view = json.loads(self.cli('tabs', '--workspace-ui'))
            self.assertIs(view['hostAllowed'], allowed)
            self.assertNotIn('Browser', str(view))
            self.assertIs(json.loads(self.cli('config', 'desktop', '--local-font'))['hostAllowed'], allowed)
        path.write_bytes(b'schema=2\n')
        view = json.loads(self.cli('tabs', '--workspace-ui'))
        self.assertTrue(view['profileRejected'])
        self.assertIsNotNone(view['appearance'])
        self.assertFalse(view['hostAllowed'])
        self.cli('open', failure='Profile rejected')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_tabs_bootstrap_only_exposes_configured_display_choices(self):
        source = EXAMPLE.read_bytes().replace(b'[navigation]', b'[navigation]\ntab_edge="right"\ntab_width=240')
        plan = json.loads(self.cli('config', 'plan', '-', data=source))['plan']
        self.cli('config', 'apply', '-', plan, data=source)
        tabs = json.loads(self.cli('tabs'))
        self.assertEqual(tabs['tabDisplay'], dict(tab_edge='right', tab_width=240))
        self.assertNotIn('atlas', str(tabs).lower())

    def test_reload_changes_future_holds_only_and_never_substitutes_host(self):
        pane = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', pane))['tab']
        def apply(data):
            plan = json.loads(self.cli('config', 'plan', '-', data=data))['plan']
            self.cli('config', 'apply', '-', plan, data=data)
        apply(FIRST)
        initial = json.loads(self.cli('park', tab, '1'))['changed']['hold']
        self.assertEqual(initial['seconds'], 77)
        apply(NEXT + b'[workspace]\nenvironment="Bay"\n')
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'][0]['hold'], initial)
        self.cli('recover', tab, '2', initial['operation'])
        self.cli('open', '--', '/bin/true', failure='not supported')
        self.cli('split', pane, 'right', '3', failure='not supported')
        (self.root / '.config/gentrix/gentrix.toml').write_text('schema = [')
        self.cli('open', failure='Profile rejected')
        self.assertIsNone(json.loads(self.cli('park', tab, '3'))['changed']['hold']['deadlineMs'])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
