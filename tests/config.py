"""No service, remote access or shell dispatch is needed to review a profile."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import unittest

from runtime import BIN, LocalDesk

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

    def test_offline_canonical_intent_and_exact_export(self):
        bare = self.config('show')
        self.assertFalse(self.path.exists())
        self.assertEqual(bare['origins']['navigation.park_seconds'], 'daily-1')
        self.assertEqual(bare['intent']['navigation']['park_seconds'], 600)
        minimal = self.config('check', '--strict', '-', data=b'# different\r\npreset="daily-1"\r\nschema=1\r\n')
        self.assertEqual(bare['fingerprint'], minimal['fingerprint'])
        report = self.config('check', '--strict', EXAMPLE)
        intent = report['intent']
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

    def test_terminal_winners_are_not_portable_defaults(self):
        source = b'''schema=1
[bindings]
"ctrl+b"="leader"
"leader z"="files.open"
"leader %"="split.right"
"primary+shift+p"="pane.left"
"alt+shift+left"="pane.zoom"
"ctrl+alt+e"="pane.next"
"alt+tab"="tab.next"
"leader c"="tab.new"
"leader w"="tab.list"
"leader n"="tab.picker"
"leader r"="tab.rename"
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
        self.assertEqual(winners[True, 'shift+5']['action'], 'split.right')
        self.assertEqual(winners[True, 'z']['shadows'], 'pane.zoom')
        self.assertFalse(winners[True, 'z']['available'])
        self.assertTrue(winners[True, 'c']['available'])
        self.assertIn('without a picker', ' '.join(winners[True, 'c']['warnings']))
        self.assertTrue(winners[True, 'w']['available'])
        self.assertFalse(winners[True, 'n']['available'])
        self.assertTrue(winners[True, 'r']['available'])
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
        restored = next(r for r in reset['rules'] if r['source'] == 'leader z')
        self.assertEqual(restored['action'], 'pane.zoom')
        self.assertTrue(restored['available'])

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
rex.bind('alt+w', function() os.execute('touch sensitive-token') end)
if false then
rex.bind("alt+u", "pane.zoom")
end
''')
        self.assertEqual(selected(rows), [('ctrl+b', 'leader'), ('leader d', 'split.right'),
                         ('leader z', 'pane.zoom'), ('alt+h', 'pane.left'), ('alt+j', 'remove'),
                         ('alt+x', 'tab.2')])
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
        orca = read('orca', '''{"version":1, "keybindings":{"terminal.focusNextPane":["Alt+J","Alt+L"]},
                             "platforms":{"linux":{"terminal.equalizePaneSizes":"Alt+="}}}''')
        self.assertEqual([r['chord'] for r in orca if r['selected']], ['alt+j', 'alt+l'])
        held(orca[-1], 'alt+=', 'pane.equalize')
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

    def test_desktop_reload_reports_only_current_presentation(self):
        self.assertFalse(self.config('desktop')['present'])
        self.assertFalse(self.path.exists())
        applied = self.apply(FIRST + b'[bindings]\n"ctrl+b"="leader"\n')
        self.assertEqual(self.config('desktop'), dict(present=True, tabStyle='mini_maps', tabWheel=None,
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
