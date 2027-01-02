"""Independent wire consumer against live Linux PTYs."""
from base64 import b64encode
import json
import os
import select
import socket
import struct
import unittest
import zlib

from runtime import LocalDesk, stop, until


def png_chunk(name, data):
    return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))


def png_image(width, height, rows, *, depth=8, color=6, extra=b''):
    header = struct.pack('>IIBBBBB', width, height, depth, color, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', header) + extra +
            png_chunk(b'IDAT', zlib.compress(rows)) + png_chunk(b'IEND', b''))


def mouse(epoch, action, button, col, row, mods=0, x=0, y=0):
    return struct.pack('>QBBBHHBB', epoch, action, button, mods, col, row, x, y)


class Viewport(LocalDesk):
    def _connect(self, target, methods, control=65536):
        stream = socket.socket(socket.AF_UNIX)
        self.addCleanup(stream.close)
        stream.settimeout(5)
        stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))
        reader = stream.makefile('rb')
        self.addCleanup(reader.close)

        def send(record, payload=b''):
            data = json.dumps(record).encode()
            stream.sendall(struct.pack('>I', len(data)) + data + payload)

        def receive():
            header = reader.read(4)
            if not header:
                raise EOFError('closed before response')
            length, = struct.unpack('>I', header)
            return json.loads(reader.read(length))

        send(dict(min=1, max=1, platform='linux', role='client', required=methods,
                  optional=[], limits=dict(control=control, input=1024, outstanding=1)))
        self.assertEqual(receive()['welcome']['instance'], target['instance'])
        seq = 0

        def rpc(payload=b'', defer=False, **action):
            nonlocal seq
            seq += 1
            send(dict(callId=str(seq), action=action), payload)

            def finish(expected=seq):
                reply = receive()
                self.assertEqual(reply['callId'], str(expected))
                return reply['outcome']
            return (stream, finish) if defer else finish()
        return rpc, reader

    def connect_view(self, target, mapped=False, mouse=False, title=False, echo=False, images=False, notice=False):
        methods = ['viewport.v1', 'pane.history']
        if notice:
            methods.extend(['viewport.image_notice', 'viewport.follow'])
        if images:
            methods.append('viewport.images')
        if title:
            methods.append('viewport.title')
        if echo:
            methods.append('viewport.echo')
        if mapped:
            methods.append('viewport.cells')
        if mouse:
            methods.extend(['terminal.input', 'terminal.mouse'])
        rpc, reader = self._connect(target, methods)

        def request(after=None, stall=False, defer=False, follow=False):
            if after == 'history':
                history = dict(target=target, frame=None, start=0, count=1)
                return rpc(history=history)['history']['rows'][0]
            stream, finish = rpc(**{'follow' if follow else 'viewport': dict(target=target, after=after)}, defer=True)
            if defer:
                return stream, lambda: decode(finish(), stall)
            return decode(finish(), stall)

        def decode(outcome, stall):
            if 'refused' in outcome:
                return outcome['refused']
            cut = outcome['viewport']
            self.assertEqual(cut['target'], target)
            self.assertEqual(cut.get('mapped', False), mapped)
            if stall:
                return cut
            rows = {}
            for n in cut['lengths']:
                self.assertLessEqual(n, 256 << 10)
                data = reader.read(n)
                y, wrap, length, count = struct.unpack_from('>HBIH', data)
                self.assertNotIn(y, rows)
                text = data[9:9+length].decode()
                end = 9 + length + count * 18
                styles = list(struct.iter_unpack('>IIIIH', data[9+length:end]))
                self.assertEqual(len(styles), count)
                rows[y] = (text, wrap, styles)
                if mapped:
                    rows[y] += (list(struct.iter_unpack('>HBI', data[end:])),)
                else:
                    self.assertEqual(end, n)
            if images:
                scene = cut.get('images')
                sources = scene['draw']['sources'] if isinstance(scene, dict) else []
                return cut, rows, [reader.read(s['width'] * s['height'] * s['channels']) for s in sources]
            return cut, rows
        return request

    def _mouse_guest(self, *modes):
        os.mkfifo(self.root / 'ready')
        self.ready = os.open(self.root / 'ready', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, self.ready)
        # A cursor reply gates each mode change. A literal ! fences all preceding
        # slave input, including any bytes sent despite a zero or refused receipt.
        self.pane = self.cli('open', '--cell-pixels', '9x17', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
out = os.open('ready', os.O_WRONLY)
for mode in %r:
    os.write(1, mode + b'\x1b[6n')
    while os.read(0, 1) != b'R': pass
    os.write(out, b'parsed')
    data = bytearray()
    while not data.endswith(b'!'):
        data.extend(os.read(0, 4096))
    os.write(out, data)
''' % (modes,))
        self.assertEqual(until(self.ready, b'parsed'), b'parsed')
        self.target = self.status(self.pane)['target']
        self.cut = self.connect_view(self.target, mouse=True)
        self.rpc, _ = self._connect(self.target, ['view.attach', 'terminal.input', 'terminal.mouse',
                                                  'terminal.paste', 'terminal.maintain', 'terminal.clear_prompt'])
        self.view = self.rpc(attach=dict(target=self.target))['attached']['view']
        grant = self.rpc(grant=dict(view=self.view, right='write', expected='0'))
        self.generation = grant['granted']['generation']
        self.expected = bytearray()

    def _epoch(self, tracking, pixels=False):
        route = self.cut()[0]['mouse']
        epoch = int(route['epoch'])
        self.assertEqual(route, dict(epoch=str(epoch), tracking=tracking, pixels=pixels))
        return epoch

    def _input(self, seq, data, kind='mouse', **overrides):
        event = dict(target=self.target, view=self.view, generation=self.generation,
                     sequence=str(seq), kind=kind, length=len(data))
        event.update(overrides)
        return self.rpc(data, input=event)

    def _report(self, seq, packet, encoded=b''):
        self.assertEqual(self._input(seq, packet), {'written': {'bytes': len(encoded)}})
        self.expected.extend(encoded)

    def _advance(self, seq):
        self.assertEqual(self._input(seq, b'!', 'bytes'), {'written': {'bytes': 1}})
        self.assertEqual(until(self.ready, b'parsed'), self.expected + b'!parsed')
        self.expected.clear()

    def _detach(self, release=b''):
        self.assertEqual(self.rpc(detach=dict(view=self.view)), {'accepted': {}})
        self.cli('send', self.pane, data=b'!')
        self.assertEqual(until(self.ready, b'!'), self.expected + release + b'!')
        self.assertEqual(json.loads(self.cli('wait', self.pane, '3'))['exit'], 0)

    def _image_guest(self, *updates, partial=b''):
        os.mkfifo(self.root / 'ready')
        ready = os.open(self.root / 'ready', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, ready)
        # The initial write can end inside an APC. Fence subsequent updates
        # with a cursor reply, even those that don't change a single text cell.
        pane = self.cli('open', '--grid', '30x6', '--cell-pixels', '8x16', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
out = os.open('ready', os.O_WRONLY)
os.write(1, b'ready' + %r)
for data in %r:
    os.read(0, 1)
    os.write(1, data + b'\x1b[6n')
    while os.read(0, 1) != b'R': pass
    os.write(out, b'parsed')
os.read(0, 1)
''' % (partial, updates))
        self.cli('wait-output', pane, '3', '--screen', 'ready')

        def advance():
            self.cli('send', pane, data=b'x')
            until(ready, b'parsed')

        return self.status(pane)['target'], advance

    def test_images_follow_exact_bases_replacements_and_active_screen(self):
        original = bytes.fromhex('ff0000ff 00ff00ff 0000ffff ffff0000 ff00ff80 00ffffff')
        replacement = original[12:] + original[:12]
        upload = b'\x1b_Ga=t,f=32,s=3,v=2,i=7,q=2;'
        # Restore the caret so cursor padding isn't a separate text change.
        place = b'\x1b[2;4H\x1b_Ga=p,i=7,p=1,x=1,w=2,h=2,c=6,r=2,C=1,q=2;\x1b\\\x1b[H'
        first = upload + b64encode(original) + b'\x1b\\' + place
        split = len(upload) + 7
        target, advance = self._image_guest(
            first[split:], b'\x1b[6;1Hfooter',
            upload + b64encode(replacement) + b'\x1b\\' + place,
            b'\x1b[?1049h\x1b[Hother', b'\x1b[?1049l',
            b'\x1b_Ga=d,d=I,i=7,q=2;\x1b\\', partial=first[:split])
        view = self.connect_view(target, mapped=True, images=True, notice=True)
        legacy = self.connect_view(target, mapped=True)
        text_only = self.connect_view(target, mapped=True, notice=True)
        pending, text, pixels = view()
        self.assertEqual(text[0][0], 'ready')
        self.assertNotIn('images', pending)
        self.assertEqual(pixels, [])
        self.assertEqual(text_only(), (pending, text))

        advance()
        shown, _, pixels = view(pending['frame'])
        draw = dict(cell=dict(width=8, height=16), sources=[dict(width=3, height=2, channels=4)],
                    placements=[dict(source=0, x=24, y=16, w=48, h=32, sx=1, sy=0, sw=2, sh=2, layer=2)])
        self.assertEqual(shown['images'], dict(draw=draw))
        self.assertEqual(pixels, [original])
        old, rows = legacy()
        self.assertNotIn('images', old)
        self.assertEqual(rows, text)
        self.assertEqual(old['frame'], shown['frame'])
        self.assertEqual(text_only(), (dict(old, images='omitted'), rows))

        advance()
        written, rows, pixels = view(shown['frame'])
        self.assertEqual(written['base'], shown['frame'])
        self.assertEqual(written['images'], 'reuse')
        self.assertEqual(pixels, [])
        self.assertEqual(rows[5][0], 'footer')
        # A stray pixel body on either socket would corrupt the next header.
        old, delta = legacy(old['frame'])
        self.assertNotIn('images', old)
        self.assertEqual(delta, rows)
        self.assertEqual(text_only(shown['frame'], follow=True), (dict(old, images='omitted'), rows))

        advance()
        changed, rows, pixels = view(written['frame'])
        self.assertEqual(rows, {})
        self.assertEqual(changed['images'], dict(draw=draw))
        self.assertEqual(pixels, [replacement])
        self.assertEqual(text_only(written['frame']), (dict(changed, images='omitted'), {}))
        full, grid, pixels = self.connect_view(target, images=True)()
        self.assertIsNone(full['base'])
        self.assertEqual(full['frame'], changed['frame'])
        self.assertEqual(full['images'], dict(draw=draw))
        self.assertEqual(pixels, [replacement])
        self.assertEqual(grid[5][0], 'footer')

        advance()
        alt, rows, pixels = view(changed['frame'])
        self.assertTrue(alt['modes']['alternate'])
        self.assertEqual(rows[0][0], 'other')
        self.assertNotIn('images', alt)
        self.assertEqual(pixels, [])
        advance()
        restored, rows, pixels = view(alt['frame'])
        self.assertFalse(restored['modes']['alternate'])
        self.assertEqual(rows[5][0], 'footer')
        self.assertEqual(restored['images'], dict(draw=draw))
        self.assertEqual(pixels, [replacement])
        sample = json.loads(self.cli('retention', target['pane']))
        receipt = json.loads(self.cli('release-cache', target['pane'], sample['cachedFrame'], sample['evictions'],
                                      '--target', json.dumps(target)))
        self.assertEqual(receipt['encodedBytes'], sum(restored['lengths']) + len(replacement))
        self.assertEqual(json.loads(self.cli('cache'))['encodedBytes'], 0)
        rebuilt, again, pixels = view()
        self.assertEqual(rebuilt['frame'], restored['frame'])
        self.assertEqual(rebuilt['images'], dict(draw=draw))
        self.assertEqual((again, pixels), (rows, [replacement]))
        advance()
        deleted, _, pixels = view(restored['frame'])
        self.assertNotIn('images', deleted)
        self.assertEqual(pixels, [])
        self.assertEqual(text_only(restored['frame'], follow=True)[0], deleted)
        self.assertNotIn('images', view()[0])

    def test_text_first_readers_defer_pixels_without_breaking_reuse_or_release_pins(self):
        def show(color):
            return b'\x1b_Ga=T,f=24,s=1,v=1,i=7,p=1,c=4,r=1,C=1,q=2;' + b64encode(color) + b'\x1b\\'

        red, blue = bytes.fromhex('f34f6a'), bytes.fromhex('367ef2')
        target, advance = self._image_guest(show(red), b'footer', show(blue), b'\x1b_Ga=d,d=I,i=7,q=2;\x1b\\')
        pane = target['pane']
        sample = lambda: json.loads(self.cli('retention', pane))
        legacy = self.connect_view(target, mapped=True)
        notice = self.connect_view(target, mapped=True, notice=True)
        graphics = self.connect_view(target, mapped=True, images=True, notice=True)
        before, _ = graphics()[:2]
        advance()
        initial, rows = legacy()
        self.assertNotIn('images', initial)
        self.assertEqual(notice(), (dict(initial, images='omitted'), rows))
        text = sample()
        self.assertEqual(text['encodedBytes'], sum(initial['lengths']))
        # Same-frame promotion must preserve row bases but retire the old
        # cache receipt. A second viewer reuses the same reservation.
        drawn, delta, pixels = graphics(before['frame'], follow=True)
        self.assertEqual((drawn['base'], drawn['frame']), (before['frame'], initial['frame']))
        self.assertEqual((delta, pixels), ({}, [red]))
        hot = sample()
        self.assertEqual(hot['encodedBytes'], text['encodedBytes'] + len(red))
        self.cli('release-cache', pane, text['cachedFrame'], text['evictions'], '--target', json.dumps(target), failure='Stale')
        self.assertEqual(graphics()[2], [red])
        self.assertEqual(sample(), hot)

        advance()
        written, delta = notice(initial['frame'], follow=True)
        self.assertEqual(written['images'], 'omitted')
        reuse, changes, pixels = graphics(drawn['frame'])
        self.assertEqual((reuse['images'], changes, pixels), ('reuse', delta, []))
        self.assertIn('footer', delta[0][0])
        advance()
        replaced, delta = notice(written['frame'])
        self.assertEqual((replaced['images'], delta), ('omitted', {}))
        self.assertEqual(sample()['encodedBytes'], sum(legacy()[0]['lengths']))
        changed, delta, pixels = graphics(reuse['frame'])
        self.assertEqual(changed['base'], reuse['frame'])
        self.assertEqual((delta, pixels), ({}, [blue]))
        advance()
        cleared, _ = notice(changed['frame'], follow=True)
        self.assertNotIn('images', cleared)
        self.assertEqual(graphics(changed['frame']), (cleared, {}, []))
        self.assertEqual(sample()['encodedBytes'], sum(legacy()[0]['lengths']))

    def test_static_png_is_direct_only_bounded_and_decoded_before_attachment(self):
        def show(image, medium=b'd'):
            return b'\x1b_Ga=T,t=' + medium + b',f=100,i=7,p=1,c=4,r=1,C=1,q=2;' + b64encode(image) + b'\x1b\\'

        rgb = png_image(2, 1, b'\0\x12\x34\x56\x78\x9a\xbc', color=2)
        gray = png_image(3, 1, bytes.fromhex('00 1abc 20ff 3abc 40ff 5abc 60ff'), color=4, depth=16)
        palette = png_chunk(b'PLTE', bytes.fromhex('ff3400 7755ff')) + png_chunk(b'tRNS', b'\x80\0')
        indexed = png_image(2, 1, b'\0\x40', depth=1, color=3, extra=palette)
        encoded = b64encode(indexed)
        first = b'\x1b_Ga=T,f=100,i=7,p=1,c=4,r=1,C=1,q=2,m=1;' + encoded[:44] + b'\x1b\\'
        last = b'\x1b_Gm=0,q=2;' + encoded[44:] + b'\x1b\\'
        animation = png_chunk(b'acTL', struct.pack('>II', 1, 0))
        animation += png_chunk(b'fcTL', struct.pack('>IIIIIHHBB', 0, 1, 1, 0, 0, 1, 1, 0, 0))
        corrupt = bytearray(rgb)
        corrupt[-13] ^= 1  # IDAT CRC
        refused = [show(image) for image in (
            b'bad header', corrupt, rgb[:-12], png_image(1, 1, bytes(5), extra=animation),
            png_image(4097, 1, bytes(4097 * 4 + 1)), png_image(1024, 513, bytes(4097 * 513)))]
        path = self.root / 'private.png'
        path.write_bytes(rgb)
        refused.extend(show(os.fsencode(path), medium) for medium in (b'f', b't', b's'))
        limit = png_image(4096, 128, bytes((4096 * 4 + 1) * 128))
        target, advance = self._image_guest(*refused, first, last, show(gray), show(rgb), show(limit))
        view = self.connect_view(target, images=True)
        for _ in (*refused, first):
            advance()
            cut, rows, pixels = view()
            self.assertNotIn('images', cut)
            self.assertEqual(pixels, [])
            self.assertEqual(rows[0][0], 'ready')
        self.assertEqual(path.read_bytes(), rgb)
        for width, height, expected in [(2, 1, bytes.fromhex('ff340080 7755ff00')),
                                        (3, 1, bytes.fromhex('1a1a1a20 3a3a3a40 5a5a5a60')),
                                        (2, 1, bytes.fromhex('123456ff 789abcff')),
                                        (4096, 128, bytes(2 << 20))]:
            advance()
            cut, rows, pixels = view()
            self.assertEqual(cut['images']['draw']['sources'], [dict(width=width, height=height, channels=4)])
            self.assertEqual(pixels, [expected])
            late = self.connect_view(target, images=True)()
            self.assertEqual(late[0]['images'], cut['images'])
            self.assertEqual(late[2], pixels)
            self.assertEqual(rows[0][0], 'ready')

    def test_images_omit_whole_scene_above_placement_limit_not_text(self):
        rgb = b'\x10\x80\xf0'
        upload = b'\x1b_Ga=t,f=24,s=1,v=1,i=9,q=2;' + b64encode(rgb) + b'\x1b\\'

        def place(n):
            return b'\x1b[%d;%dH\x1b_Ga=p,i=9,p=%d,c=1,r=1,C=1,q=2;\x1b\\' % (
                2 + n // 16, 1 + n % 16, n + 1)

        target, advance = self._image_guest(upload + b''.join(place(n) for n in range(32)),
                                            place(32) + b'\x1b[6;1Hstill readable')
        view = self.connect_view(target, images=True)
        advance()
        shown, _, pixels = view()
        draw = shown['images']['draw']
        self.assertEqual(draw['sources'], [dict(width=1, height=1, channels=3)])
        self.assertEqual(pixels, [rgb])
        self.assertCountEqual([(p['source'], p['x'], p['y']) for p in draw['placements']],
                              [(0, 8 * col, 16 * row) for row in (1, 2) for col in range(16)])
        advance()
        for base in (shown['frame'], None):
            cut, rows, pixels = view(base)
            self.assertEqual(cut['images'], 'omitted')
            self.assertEqual(pixels, [])
            self.assertEqual(rows[5][0], 'still readable')

    def test_canonical_echo_is_live_optional_and_never_inferred_from_output(self):
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        'echo ready; read a; stty -echo; echo hidden; read b; '
                        'stty echo; echo restored; read c; stty -icanon; echo raw; read d')
        target = self.status(pane)['target']
        legacy = self.connect_view(target)
        live = self.connect_view(target, echo=True)
        for prompt, expected in [('ready', True), ('hidden', False), ('restored', True), ('raw', False)]:
            self.cli('wait-output', pane, '3', '--screen', prompt)
            self.assertNotIn('canonicalEcho', legacy()[0])
            self.assertIs(live()[0].get('canonicalEcho', False), expected)
            self.cli('send', pane, data=b'next\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertNotIn('canonicalEcho', live()[0])
        self.assertNotIn('canonicalEcho', self.cli('saved'))

    def test_titles_are_negotiated_ephemeral_plain_text(self):
        self._mouse_guest(b'\x1b]2;  build & test  \x07', '\x1b]0;東京\x1b\\'.encode(),
                          '\x1b]2;hidden\u202ehost\x07'.encode(), b'\x1b]2;' + b'x' * 257 + b'\x07',
                          b'\x1b]2;fresh\x07', b'\x1b]2;\x07')
        titled = self.connect_view(self.target, title=True)
        cut = titled()[0]
        self.assertEqual(cut['title'], 'build & test')
        self.assertNotIn('title', self.cut()[0])
        for command in ('list', 'tabs', 'saved'):
            self.assertNotIn('build & test', self.cli(command))
        for seq, expected in enumerate(('東京', None, None, 'fresh', None), 1):
            self._advance(seq)
            cut, damage = titled(cut['frame'])
            self.assertEqual(cut.get('title'), expected)
            self.assertEqual(damage, {})
            self.assertNotIn('title', self.cut()[0])
        self._detach()

    def test_scrolled_prompt_keeps_the_program_cursor_and_raw_input(self):
        self._mouse_guest(b'previous\r\n' * 23 + b'\x1b]133;A\x07label\r\n$ \x1b]133;B\x07' + b'x' * 83,
                          b'\r\n' * 24 + b'no prompt')
        first, grid = self.cut()
        self.assertEqual(grid[21][0], 'label')
        initial = self.status(self.pane)
        history = json.loads(self.cli('history', self.pane))['history']['rows']
        request = dict(target=self.target, view=self.view, generation=self.generation,
                       frame=first['frame'], operation='clear_above_prompt')
        result = self.rpc(maintain=request)['status']
        self.assertEqual(result['grants'], initial['grants'])
        changed, after = self.cut()
        for key in ('parsed', 'cursor', 'geometry', 'modes'):
            self.assertEqual(changed[key], first[key])
        self.assertEqual([after[i] for i in range(21, 24)], [grid[i] for i in range(21, 24)])
        self.assertFalse(any(after[i][0] for i in range(21)))
        self.assertEqual(json.loads(self.cli('history', self.pane))['history']['rows'], history)
        self._advance(1)
        request['frame'] = self.cut()[0]['frame']
        self.assertEqual(self.rpc(maintain=request), {'refused': 'unsupported'})
        self._detach()

    def test_link_reads_exact_cell_and_frame_only_on_request(self):
        uri = 'https://example.org/private?x=%0A&b=2'
        marked = lambda u: ('\x1b]8;id=abc;' + u + '\x07界\x1b]8;;\x07').encode()
        self._mouse_guest(b'a' + marked(uri) + b'z' + marked('https://bad/\u202eorg') +
                          marked('https://example.org/' + 'x' * 2048),
                          b'\r\n' * 24 + b'next', b'\x1b[?1049h\x1b[H' + marked('urn:sample:item'))
        original = self.status(self.pane)
        cut, grid = self.cut()
        self.assertEqual(grid[0][0], 'a界z界界')
        rpc, _ = self._connect(self.target, ['pane.link'])
        denied, _ = self._connect(self.target, ['pane.history'])
        cell = dict(target=self.target, frame=cut['frame'], row=0, column=2)
        with self.assertRaises(EOFError):
            denied(link=cell)
        stale = dict(self.target, occupant='2')
        self.assertEqual(rpc(link=dict(cell, target=stale)), dict(refused='stale'))
        self.cli('link', self.pane, cut['frame'], '0', '2', '--target', json.dumps(stale), failure='Stale')
        self.assertEqual(rpc(link=cell), dict(link=dict(cell=cell, uri=uri)))
        self.assertEqual(json.loads(self.cli('link', self.pane, cut['frame'], '0', '2',
                                             '--target', json.dumps(self.target))), rpc(link=cell))
        # Ghostty discards an OSC larger than its 2048-byte buffer before
        # assigning any link. Never expose a truncated destination.
        for col, reason in [(0, 'missing'), (3, 'missing'), (4, 'unsupported'), (6, 'missing'), (80, 'invalid')]:
            self.assertEqual(rpc(link=dict(cell, column=col)), dict(refused=reason))
        for row in (-2147483648, -1, 24):
            self.assertEqual(rpc(link=dict(cell, row=row)), dict(refused='invalid'))
        self.assertEqual(self.status(self.pane), original)
        self._advance(1)
        self.assertEqual(rpc(link=cell), dict(refused='gap'))
        frame = self.cut()[0]['frame']
        saved = json.loads(self.cli('link', self.pane, frame, '-1', '1'))
        self.assertEqual(saved['link']['uri'], uri)
        for evidence in (cut, grid, self.cli('history', self.pane), self.cli('capture', self.pane), self.cli('saved')):
            self.assertNotIn('example.org/private', str(evidence))
        self._advance(2)
        self.cli('link', self.pane, frame, '-1', '1', failure='Gap')
        alt = self.cut()[0]
        self.assertTrue(alt['modes']['alternate'])
        self.assertEqual(rpc(link=dict(cell, frame=alt['frame'], column=0))['link']['uri'], 'urn:sample:item')
        self._detach()

    def test_control_sample_follows_the_active_screen_without_fetching_its_contents(self):
        self._mouse_guest(b'private-main\x1b[?2004h\x1b[>3u',
                          b'\x1b[?1049hprivate-alt\x1b[?2004l\x1b[?1h\x1b[>11u',
                          b'\x1b[?1049l\x1b[?1l\x1b[?2004h')
        rpc, _ = self._connect(self.target, ['terminal.controls'])
        for i, modes in enumerate([(False, True, False, 3), (True, False, True, 11), (False, True, False, 3)]):
            if i:
                self._advance(i)
            sample = rpc(controls=dict(target=self.target))['controls']
            self.assertEqual(sample['modes'], dict(zip(('alternate', 'bracketedPaste', 'applicationCursor', 'kittyFlags'), modes)))
            self.assertEqual(sample['grants']['writer'], dict(owner=self.view, generation=self.generation))
            self.assertNotIn('private-', json.dumps(sample))
            self.assertEqual(json.loads(self.cli('controls', self.pane)), sample)
        self._detach()

    def test_submit_requires_both_gestures_and_its_own_capability(self):
        pane = self.cli('open', '--', '/bin/cat')
        initial = self.status(pane)
        target = initial['target']
        methods = {'terminal.key', 'terminal.input', 'terminal.paste', 'terminal.submit'}
        for missing in sorted(methods):
            for kind in ('plain_submit', 'paste_submit', 'paste_submit_end'):
                rpc, _ = self._connect(target, sorted(methods - {missing}))
                event = dict(target=target, view='1' * 32, generation='1', sequence='1', kind=kind, length=1)
                # A missing capability must close the channel before reading
                # payload bytes, not just reject a later writer check.
                with self.assertRaises(EOFError):
                    rpc(input=event)
        self.assertEqual(self.status(pane), initial)

    def test_marked_captures_are_observational_and_never_rebased(self):
        self._mouse_guest(b'\x1b]133;A\x07$ \x1b]133;B\x07command\r\n'
                          b'\x1b]133;C;cmdline_url=not-displayed\x07' + b'a' * 81 + b'\r\n'
                          b'\x1b]133;D;0\x07\x1b]133;A\x07$ \x1b]133;B\x07draft',
                          b'\r\n\x1b]133;C\x07incomplete',
                          b'\x1b]133;D\x07\x1b[?1049h')
        initial = self.status(self.pane)
        target = self.target
        frame = self.cut()[0]['frame']
        rpc, _ = self._connect(target, ['pane.marked'])
        query = dict(target=target, frame=frame, scope='command')
        result = rpc(marked=query)['marked']
        self.assertEqual(result, dict(**query, rows=[dict(text='command', wrapped=False),
                                                     dict(text='', wrapped=False)]))
        self.assertEqual(self.cli('capture', self.pane, '--command'), 'command')
        self.assertEqual(self.cli('capture', self.pane, '--output'), 'a' * 81)
        pin = ('--target', json.dumps(target))
        self.assertEqual(self.cli('capture', self.pane, '--command', *pin), 'command')
        self.assertEqual(self.cli('capture', self.pane, '--output', *pin), 'a' * 81)
        self.assertEqual(self.cli('capture', self.pane, '--command', '--frame', frame, *pin), 'command')
        self.assertEqual(self.cli('capture', self.pane, '--output', '--frame', frame, *pin), 'a' * 81)
        self.assertEqual(self.status(self.pane), initial)
        self._advance(1)
        self.assertEqual(rpc(marked=query), {'refused': 'gap'})
        self.assertEqual(self.cli('capture', self.pane, '--command', '--frame', frame, *pin, failure='Gap'), '')
        self.cli('capture', self.pane, '--command', failure='Missing')
        self._advance(2)
        self.cli('capture', self.pane, '--output', failure='Unsupported')
        self._detach()

    def test_styled_reads_require_negotiation_and_the_exact_presentation(self):
        self._mouse_guest(('\x1b]133;A\x07$ \x1b]133;B\x07a\x1b[1;38;2;23;45;67m𐐀e\u0301\x1b[0m\r\n'
                           '\x1b]133;C\x07\x1b[3;48;2;1;2;3m界\x1b[0m!\r\n\x1b]133;D\x07' +
                           '\r\n' * 25 + 'ready').encode(), b'changed')
        target, cut = self.target, self.cut()[0]['frame']
        initial = self.status(self.pane)
        rpc, _ = self._connect(target, ['pane.history', 'pane.marked', 'pane.styled', 'viewport.cells'])
        page = dict(target=target, frame=cut, start=0, count=3, styled=True)
        mark = dict(target=target, frame=cut, scope='command', styled=True)
        rows = rpc(history=page)['history']['rows']
        self.assertEqual([r['text'] for r in rows], ['$ a𐐀é', '界!', ''])
        ink = [0x172d43, 0xffffffff, 1]
        self.assertEqual(rows[0]['paint'], [[3, 4, *ink]])
        self.assertEqual(rows[1]['paint'], [[0, 1, 0xffffffff, 0x010203, 2]])
        self.assertEqual(rows[1]['spans'], [[0, 2, 1]])
        self.assertEqual(rows[2]['paint'], [])
        command = rpc(marked=mark)['marked']['rows']
        self.assertEqual(command[0], dict(text='a𐐀é', wrapped=False, paint=[[1, 4, *ink]]))
        self.assertEqual(rpc(marked=dict(mark, scope='output'))['marked']['rows'][0]['paint'], rows[1]['paint'])
        pin = ('--frame', cut, '--target', json.dumps(target))
        self.assertEqual(self.cli('capture', self.pane, '--command', '--format', 'ansi', *pin),
                         'a\x1b[0;1;38;2;23;45;67m𐐀é\x1b[0m')
        html = self.cli('capture', self.pane, '--output', '--format', 'html')
        self.assertIn('background-color:#010203;font-style:italic;">界</span>!\n</span></pre>', html)
        self.assertNotIn('ready', html)
        self.assertNotIn('𐐀', html)
        for action, request in [('history', page), ('marked', mark)]:
            plain = rpc(**{action: dict(request, styled=False)})[action]
            self.assertNotIn('paint', plain['rows'][0])
            self.assertEqual(rpc(**{action: dict(request, frame=None)}), {'refused': 'invalid'})
            self.assertEqual(rpc(**{action: dict(request, target=dict(target, occupant='2'))}), {'refused': 'stale'})
            legacy, _ = self._connect(target, ['pane.' + action])
            with self.assertRaises(EOFError):
                legacy(**{action: request})
        self.assertEqual(self.status(self.pane), initial)
        self._advance(1)
        self.assertEqual(rpc(marked=mark), {'refused': 'gap'})
        self.assertEqual(rpc(history=page), {'refused': 'gap'})
        for scope in (['--output'], ['--recent', '4']):
            self.assertEqual(self.cli('capture', self.pane, *scope, '--format', 'html', *pin, failure='Gap'), '')
        self._detach()

    def test_dense_paint_pages_and_atomic_marked_plain_text(self):
        # Dense SGR changes must not silently truncate the marked range or
        # displace a history row at a style-dependent page boundary.
        script = r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b]133;A\x07$ \x1b]133;B\x07cmd\r\n\x1b]133;C\x07')
for _ in range(155):
    os.write(1, b'\x1b[31mx\x1b[32my' * 40 + b'\x1b[0m\r\n')
os.write(1, b'\x1b]133;D\x07ready')
os.read(0, 1)
'''
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', script)
        self.cli('wait-output', pane, '5', '--screen', 'ready')
        status = self.status(pane)
        target, frame = status['target'], status['frame']
        rpc, _ = self._connect(target, ['pane.history', 'pane.marked', 'pane.styled'], control=1 << 20)
        rows = rpc(marked=dict(target=target, frame=frame, scope='output', styled=True))['marked']['rows']
        self.assertTrue(all('paint' not in row for row in rows))
        self.assertEqual([r['text'] for r in rows], ['xy' * 40] * 155 + [''])
        for fmt in ('html', 'ansi'):
            self.assertEqual(self.cli('capture', pane, '--output', '--format', fmt, failure='style budget'), '')
        self.assertEqual(self.cli('capture', pane, '--output', '--format', 'text').splitlines(), ['xy' * 40] * 155)
        # The last 64 history rows span several independently bounded paint replies.
        html = self.cli('capture', pane, '--recent', '64', '--format', 'html')
        self.assertEqual(html.count('>x</span>'), 87 * 40)
        self.assertEqual(html.count('>y</span>'), 87 * 40)
        self.assertTrue(html.endswith('ready\n</span></pre>'))
        page = dict(target=target, frame=frame, start=1, count=64, styled=True)
        styled = rpc(history=page)['history']['rows']
        self.assertTrue(0 < len(styled) < 64)
        rest = rpc(history=dict(page, start=1 + len(styled), count=1))['history']['rows']
        for row in styled + rest:
            self.assertEqual(row['text'], 'xy' * 40)
            self.assertEqual([paint[0] for paint in row['paint']], list(range(80)))
        self.assertEqual(self.status(pane), status)

    def test_reviewed_emulator_changes_do_not_write_or_advance_guest_bytes(self):
        self._mouse_guest(b'old\r\n' * 28 + b'visible\x1b[?1h\x1b[?2004h\x1b[?1002h\x1b[?1006h',
                          b'fresh', b'\x1b[?1049h\x1b[Hfull-screen\x07\x1b[>11u')

        def maintain(action, cut, **override):
            record = dict(target=self.target, view=self.view, generation=self.generation,
                          frame=cut['frame'], operation=action)
            record.update(override)
            return self.rpc(maintain=record)

        def history():
            return json.loads(self.cli('history', self.pane))['history']

        first, _ = self.cut()
        initial = self.status(self.pane)
        before = history()
        self.assertGreater(before['retained'], 0)
        self.assertEqual(maintain('clear', first, generation='0'), {'refused': 'stale'})
        self.assertEqual(maintain('reset', first, target=dict(self.target, occupant='2')), {'refused': 'stale'})
        observer, _ = self._connect(self.target, ['view.attach', 'terminal.input', 'terminal.maintain'])
        other = observer(attach=dict(target=self.target))['attached']['view']
        self.assertEqual(maintain('purge', first, view=other), {'refused': 'denied'})
        self.assertEqual(observer(maintain=dict(target=self.target, view=other, generation=self.generation,
                                                frame=first['frame'], operation='clear')), {'refused': 'denied'})
        self.assertEqual(self._input(1, b'ab', 'paste_start'), {'staged': {'bytes': 2}})
        self.assertEqual(maintain('reset', first), {'refused': 'busy'})
        self.assertEqual(self._input(2, b'c', 'paste_end'), {'written': {'bytes': 3}})
        self.expected.extend(b'\x1b[200~abc\x1b[201~')
        epoch = self._epoch(3)
        self._report(3, mouse(epoch, 1, 1, 2, 3), b'\x1b[<0;3;4M')
        self.assertEqual(maintain('clear', first), {'refused': 'busy'})
        self._report(4, mouse(epoch, 2, 1, 2, 3), b'\x1b[<0;3;4m')
        self.assertEqual(self.status(self.pane), initial)
        receipt = maintain('clear', first)['status']
        self.assertEqual(receipt['grants'], initial['grants'])
        self.assertEqual(maintain('clear', first), {'refused': 'stale'})
        cleared, _ = self.cut(first['frame'])
        self.assertEqual(cleared['frame'], receipt['frame'])
        self.assertEqual(cleared['parsed'], first['parsed'])
        self.assertEqual(cleared['modes'], first['modes'])
        self.assertEqual(self.cli('capture', self.pane), '')
        self.assertEqual(history()['rows'][-1]['text'], 'visible')
        self._advance(5)
        fresh, _ = self.cut()
        self.assertEqual(maintain('purge', cleared), {'refused': 'stale'})
        self.assertIn('status', maintain('purge', fresh))
        purged, damage = self.cut(fresh['frame'])
        self.assertEqual(damage, {})
        self.assertEqual(purged['parsed'], fresh['parsed'])
        self.assertEqual(purged['cursor'], fresh['cursor'])
        self.assertEqual(purged['modes'], fresh['modes'])
        self.assertEqual(self.cli('capture', self.pane), 'fresh')
        self.assertEqual(history()['retained'], 0)
        self.assertTrue(history()['gap'])
        self.cli('history', self.pane, fresh['frame'], '0', '1', failure='Gap')
        self._advance(6)
        alt, _ = self.cut()
        for op in ('clear', 'purge'):
            self.assertEqual(maintain(op, alt), {'refused': 'unsupported'})
        self.assertEqual(self.cli('capture', self.pane), 'full-screen')
        mark = json.loads(self.cli('output-cursor', self.pane, '--bells'))
        self.assertEqual(mark['bells'], '1')
        final = maintain('reset', alt)['status']
        self.assertEqual(json.loads(self.cli('output-cursor', self.pane, '--bells')), mark)
        reset, _ = self.cut(alt['frame'])
        for key in ('pid', 'target', 'grants', 'size'):
            self.assertEqual(final[key], initial[key])
        self.assertEqual(reset['parsed'], alt['parsed'])
        self.assertEqual(reset['geometry'], first['geometry'])
        self.assertFalse(reset['modes']['alternate'] or reset['modes']['applicationCursor'] or
                         reset['modes']['bracketedPaste'])
        self.assertNotIn('mouse', reset)
        self.assertEqual(self.cli('capture', self.pane), '')
        self._detach()

    def test_mouse_sgr_writer_paste_and_drag_handoff(self):
        self._mouse_guest(b'\x1b[?1002h\x1b[?1006h\x1b[?2004h')
        self.assertNotIn('mouse', self.connect_view(self.target)()[0])
        epoch = self._epoch(3)
        press = mouse(epoch, 1, 1, 2, 4, mods=4)
        other, _ = self._connect(self.target, ['view.attach', 'terminal.input', 'terminal.mouse'])
        observer = other(attach=dict(target=self.target))['attached']['view']
        self.assertEqual(self._input(1, press, view=observer), {'refused': 'denied'})
        for bad in (press[:-1], press + b'x', mouse(epoch, 2, 4, 1, 1), mouse(epoch, 1, 1, 1, 1, mods=8)):
            self.assertEqual(self._input(1, bad), {'refused': 'invalid'})
        self._report(1, press, b'\x1b[<16;3;5M')
        self._report(2, mouse(epoch, 3, 1, 5, 6, mods=2), b'\x1b[<40;6;7M')
        self._report(3, mouse(epoch, 2, 1, 5, 6), b'\x1b[<0;6;7m')
        self._report(4, mouse(epoch, 2, 1, 5, 6))
        self._report(5, mouse(epoch, 3, 0, 4, 1))
        self._report(6, mouse(epoch, 1, 4, 0, 0), b'\x1b[<64;1;1M')
        self._report(7, mouse(epoch, 1, 5, 79, 23, mods=1), b'\x1b[<69;80;24M')
        self._report(8, mouse(epoch, 1, 4, 80, 0))
        self.assertEqual(self._input(9, b'ab', 'paste_start'), {'staged': {'bytes': 2}})
        self.assertEqual(self._input(10, press), {'refused': 'conflict'})
        self.assertEqual(self._input(10, b'c', 'paste_end'), {'written': {'bytes': 3}})
        self.expected.extend(b'\x1b[200~abc\x1b[201~')

        self._report(11, press, b'\x1b[<16;3;5M')
        old = self.generation
        released = self.rpc(release=dict(view=self.view, right='write', expected=old))['granted']
        self.expected.extend(b'\x1b[<0;3;5m')
        self.rpc = other
        grant = self.rpc(grant=dict(view=observer, right='write', expected=released['generation']))
        self.view, self.generation = observer, grant['granted']['generation']
        self.assertEqual(self._input(1, press, generation=old), {'refused': 'stale'})
        self._report(1, mouse(epoch, 2, 1, 2, 4))
        self._report(2, mouse(epoch, 1, 2, 3, 1), b'\x1b[<2;4;2M')
        self._report(3, mouse(epoch, 3, 2, 6, 8, mods=4), b'\x1b[<50;7;9M')
        self._detach(b'\x1b[<2;7;9m')

    def test_mouse_epochs_follow_modes_and_resize_not_output(self):
        self._mouse_guest(b'\x1b[?1000h\x1b[?1006h', b'ordinary output',
                          b'\x1b[?1003h', b'\x1b[?1016h', b'\x1b[?1003l\x1b[?1000l')
        normal = self._epoch(2)
        self._advance(1)
        self.assertEqual(self._epoch(2), normal)
        self._advance(2)
        motion = self._epoch(4)
        self.assertNotEqual(motion, normal)
        self._report(3, mouse(normal, 1, 1, 2, 3))
        self._report(4, mouse(motion, 2, 1, 2, 3))
        self._report(5, mouse(motion, 3, 0, 1, 2), b'\x1b[<35;2;3M')
        self._report(6, mouse(motion, 1, 3, 4, 5), b'\x1b[<1;5;6M')
        self._report(7, mouse(motion, 3, 3, 8, 9, mods=2), b'\x1b[<41;9;10M')
        self.cli('resize', self.pane, '97', '31')
        self.expected.extend(b'\x1b[<1;9;10m')
        resized = self._epoch(4)
        self.assertNotEqual(resized, motion)
        self._report(8, mouse(motion, 1, 4, 2, 3))
        self._report(9, mouse(resized, 2, 3, 8, 9))
        self._advance(10)
        pixels = self._epoch(4, pixels=True)
        self.assertNotEqual(pixels, resized)
        self._report(11, mouse(resized, 1, 4, 2, 3))
        self._report(12, mouse(pixels, 1, 4, 2, 3, x=255, y=128), b'\x1b[<64;26;59M')
        self._advance(13)
        self.assertNotIn('mouse', self.cut()[0])
        self._report(14, mouse(pixels, 1, 1, 2, 3))
        self._detach()

    def test_cell_map_is_optional_and_shared_with_history(self):
        text = 'ab界e\u0301\U0001f600!'
        pane = self.cli('open', '--', '/usr/bin/python3', '-c',
                        f'import os; os.write(1, ({text!r} + "\\n"*24 + {text!r}).encode())')
        final = json.loads(self.cli('wait', pane, '3'))
        mapped = self.connect_view(final['target'], True)
        legacy = self.connect_view(final['target'])
        cut, rows = mapped()
        spans = [(2, 2, 1), (4, 1, 2), (5, 2, 2)]
        self.assertEqual(rows[23], (text, 0, [], spans))
        self.assertEqual(rows[1], ('', 0, [], []))
        base, plain = legacy()
        self.assertEqual(base['frame'], cut['frame'])
        self.assertNotIn('mapped', base)
        self.assertEqual(plain[23], (text, 0, []))
        self.assertEqual(legacy('history'), dict(text=text, wrapped=False))
        self.assertEqual(mapped('history'), dict(text=text, wrapped=False, spans=[list(s) for s in spans]))
        self.assertEqual(mapped(), (cut, rows))
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        pin = ('--target', json.dumps(final['target']))
        visible = ('evidence', task)
        older = ('history', task, cut['frame'], '0', '1')
        plain = json.loads(self.cli(*visible, *pin))
        evidence = json.loads(self.cli(*visible, *pin, '--cells'))
        self.assertEqual(evidence.pop('cells'), dict(columns=80, screen=[[]] * 23 + [[list(s) for s in spans]]))
        self.assertEqual(evidence, plain)
        self.assertEqual(evidence['text'], '\n' * 23 + text)
        self.assertEqual(json.loads(self.cli(*older, *pin))['history']['rows'], [legacy('history')])
        self.assertEqual(json.loads(self.cli(*older, *pin, '--cells'))['history']['rows'], [mapped('history')])
        for command in (visible, older):
            self.assertFalse(self.cli(*command, '--target', json.dumps(dict(final['target'], occupant='9')),
                                      '--cells', failure='Stale'))
            self.assertFalse(self.cli(*command, '--cells', '--cells', failure='Gentrix · local runtime'))
        self.assertEqual(self.status(pane)['grants'], final['grants'])

    def test_follow_sleeps_through_no_echo_and_wakes_every_view_on_commit_and_exit(self):
        os.mkfifo(self.root / 'ack')
        fd = os.open(self.root / 'ack', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'ready')
assert os.read(0,1) == b'x'
os.write(os.open('ack', os.O_WRONLY), b'quiet')
assert os.read(0,1) == b'y'
os.write(1, b'\r\nchanged')
assert os.read(0,1) == b'z'
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        initial = self.status(pane)
        target = initial['target']
        request = dict(target=target, after=initial['frame'])
        methods = ['viewport.v1', 'viewport.follow']
        for only in methods:
            old, _ = self._connect(target, [only])
            with self.assertRaises(EOFError):
                old(follow=request)
        attached, _ = self._connect(target, [*methods, 'view.attach'])
        attached(attach=dict(target=target))
        self.assertEqual(attached(follow=request), dict(refused='busy'))
        viewers = []
        for _ in range(2):
            rpc, reader = self._connect(target, methods)
            self.assertEqual(rpc(follow=dict(request, after='18446744073709551615')), dict(refused='gap'))
            stale = dict(target, occupant='9')
            self.assertEqual(rpc(follow=dict(request, target=stale)), dict(refused='stale'))
            stream, finish = rpc(follow=request, defer=True)
            viewers.append((stream, finish, reader, rpc))
        self.cli('send', pane, data=b'x')
        until(fd, b'quiet')
        # Cross the legacy five-second Unchanged boundary. A live follower
        # must neither time out nor wake because input was accepted.
        self.assertFalse(select.select([v[0] for v in viewers], [], [], 5.2)[0])
        self.cli('send', pane, data=b'y')
        cuts = []
        for _, finish, reader, rpc in viewers:
            cut = finish()['viewport']
            self.assertEqual(cut['target'], target)
            body = reader.read(sum(cut['lengths']))
            self.assertIn(b'changed', body)
            self.assertFalse(cut['finished'])
            cuts.append((cut, body))
        self.assertEqual(*cuts)
        self.cli('send', pane, data=b'z')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        for _, _, reader, rpc in viewers:
            final = rpc(follow=dict(request, after=cut['frame']))['viewport']
            self.assertTrue(final['finished'])
            reader.read(sum(final['lengths']))
            self.assertTrue(rpc(follow=dict(request, after=final['frame']))['viewport']['finished'])

    def test_quiet_disconnect_releases_both_connection_slots_without_another_frame(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        target = before['target']
        # More than the live limit at either hop. Waiting for a timer or
        # retaining a keeper peer on downstream EOF would exhaust admission.
        for _ in range(96):
            rpc, reader = self._connect(target, ['viewport.v1', 'viewport.follow'])
            stream, _ = rpc(follow=dict(target=target, after=before['frame']), defer=True)
            reader.close()
            stream.close()
        self.assertEqual(self.status(pane), before)
        self.cli('send', pane, data=b'still-alive')
        self.cli('wait-output', pane, '2', '--screen', 'still-alive')

    def test_cancelled_bounded_reads_release_slots_before_the_deadline(self):
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        target = before['target']
        after = json.loads(self.cli('events'))['snapshot']['cursor']
        waits = [
            ('program.wait', dict(wait=dict(target=target, millis=5000))),
            ('program.exit', dict(wait_exit=dict(target=target, millis=5000))),
            ('output.wait', dict(wait_output=dict(target=target, after={'frame': before['frame']}, millis=5000))),
            ('events.subscribe', dict(events=dict(after=after, millis=5000))),
            ('viewport.v1', dict(viewport=dict(target=target, after=before['frame']))),
            ('pane.capture', dict(watch=dict(target=target, after=before['frame']))),
        ]
        # No publication or timeout between readers. Leaking a slot at
        # either hop keeps a later viewer from inspecting the same job.
        for _ in range(16):
            for method, action in waits:
                rpc, reader = self._connect(target, [method])
                stream, _ = rpc(defer=True, **action)
                reader.close()
                stream.close()
        self.assertEqual(self.status(pane), before)
        self.cli('send', pane, data=b'still-alive')
        self.cli('wait-output', pane, '2', '--screen', 'still-alive')

    def test_full_client_budget_includes_rescue_and_does_not_evict_the_node_feed(self):
        pane = self.cli('open', '--', '/bin/sh', '-c', 'echo active; exec cat')
        self.cli('wait-output', pane, '3', '--screen', 'active')
        before = self.status(pane)
        target = before['target']
        # Hold 62 real public clients plus one grant-free rescue viewer.
        # The final client can still inspect and then service the terminal.
        peers = [self._connect(target, ['program.wait'])[0] for _ in range(62)]
        fd, rescue = self.attach(pane, '--read-only')
        until(fd, b'active')
        last, _ = self._connect(target, ['program.wait'])
        for call in [*peers, last]:
            self.assertEqual(call(wait=dict(target=target, millis=0))['status']['grants'], before['grants'])
        with self.assertRaises((ConnectionError, EOFError)):
            self._connect(target, ['program.wait'])
        os.write(fd, b'never-input\x1d')
        self.assertEqual(rescue.wait(timeout=3), 0)
        self.cli('send', pane, data=b'after-detach\n')
        self.cli('wait-output', pane, '3', '--screen', 'after-detach')
        self.assertNotIn('never-input', self.cli('capture', pane))
        self.assertEqual(last(wait=dict(target=target, millis=0))['status']['pid'], before['pid'])

    def test_follow_burst_across_29_logs_does_not_block_foreground_editing(self):
        os.mkfifo(self.root / 'go')
        gate = os.open(self.root / 'go', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, gate)
        program = r'''
import os
os.read(os.open('go', os.O_RDONLY), 1)
os.write(1, b'noise\n'*1500 + b'drained\n')
'''
        panes = [self.cli('open', '--', '/usr/bin/python3', '-c', program) for _ in range(29)]
        active = self.cli('open', '--', '/bin/sh', '-i')
        fd, writer = self.attach(active)
        until(fd, b'gx-ready>')
        os.write(fd, b'echo draft')
        until(fd, b'echo draft')
        jobs = {s['target']['pane']: s for s in json.loads(self.cli('list'))}
        waiting = []
        for pane in panes:
            job = jobs[pane]
            rpc, reader = self._connect(job['target'], ['viewport.v1', 'viewport.follow', 'program.wait'])
            _, finish = rpc(follow=dict(target=job['target'], after=job['frame']), defer=True)
            waiting.append((finish, reader, job['target'], rpc))
        os.write(gate, b'x' * len(waiting))
        # Leave every log reader unattended while finishing the same line.
        os.write(fd, b'-complete > proof; echo fin"ished"\r')
        until(fd, b'finished')
        self.assertEqual((self.root / 'proof').read_text(), 'draft-complete\n')
        self.assertEqual(self.status(active)['grants'], jobs[active]['grants'])
        for finish, reader, target, rpc in waiting:
            cut = finish()['viewport']
            self.assertEqual(cut['target'], target)
            self.assertIn(b'noise', reader.read(sum(cut['lengths'])))
            end = rpc(wait=dict(target=target, millis=2000))['status']
            self.assertEqual((end['eof'], end['exit']), (True, 0))
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)

    def test_parked_parser_finishes_a_palette_change_across_cache_release_and_node_restart(self):
        for name in ('advance', 'reply'):
            os.mkfifo(self.root / name)
        gate, reply = [os.open(self.root / name, os.O_RDWR | os.O_NONBLOCK) for name in ('advance', 'reply')]
        self.addCleanup(os.close, gate)
        self.addCleanup(os.close, reply)
        pane = self.cli('open', '--grid', '30x3', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
out = os.open('reply', os.O_WRONLY)
gate = os.open('advance', os.O_RDONLY)
def report():
    os.write(1, b'\x1b[6n')
    data = bytearray()
    while not data.endswith(b'R'):
        data += os.read(0, 1)
    os.write(out, data)
os.write(1, ('\x1b]4;1;#123456\x07\x1b[31mold界\x1b[m\r\nplain\r\n'
             '\x1b[31mink界\x1b[m\r\ncaret界\x1b[?1h\x1b[?2004h\x1b[6 q').encode())
report()
os.read(gate, 1)
os.write(1, b'\x1b]4;1;#42')
os.read(gate, 1)
os.write(1, b'8ace\x07')
report()
assert os.read(0, 1) == b'!'
''')
        query = b'\x1b[3;8R'
        self.assertEqual(until(reply, b'R'), query)
        original = self.status(pane)
        target = original['target']
        view = self.connect_view(target, mapped=True)
        cut, rows = view()
        self.assertEqual(cut['cursor'], dict(row=2, column=7, utf16=6))
        self.assertEqual(cut['modes'], dict(applicationCursor=True, bracketedPaste=True,
                                            alternate=False, cursorShape=1))
        self.assertEqual(rows[1], ('ink界', 0, [(0, 4, 0x123456, 0xffffffff, 0)], [(3, 2, 1)]))
        def history():
            rpc, _ = self._connect(target, ['pane.history', 'pane.styled', 'viewport.cells'])
            return lambda frame: rpc(history=dict(target=target, frame=frame, start=0, count=1, styled=True))
        before = history()
        old = before(cut['frame'])['history']['rows']
        self.assertEqual(old, [dict(text='old界', wrapped=False, paint=[[0, 4, 0x123456, 0xffffffff, 0]], spans=[[3, 2, 1]])])
        # Park between the halves of an OSC 4 color value. Wait on parsed
        # bytes, not on the visible effect of a still-unfinished sequence.
        cursor = json.loads(self.cli('output-cursor', pane))['resume']
        os.write(gate, b'a')
        progress = json.loads(self.cli('wait-output', pane, '3', '--after', cursor))
        self.assertEqual(int(progress['newBytes']), len(b'\x1b]4;1;#42'))
        tab = json.loads(self.cli('address', pane))['tab']
        hold = json.loads(self.cli('park', tab, '1', 'unlimited'))['changed']['hold']
        held, same = view()
        self.assertEqual((same, held['cursor'], held['modes']), (rows, cut['cursor'], cut['modes']))
        self.assertEqual(before(held['frame'])['history']['rows'], old)
        sample = json.loads(self.cli('retention', pane))
        self.cli('release-cache', pane, sample['cachedFrame'], sample['evictions'], '--target', json.dumps(target))
        stop(self.node)
        os.write(gate, b'b')
        self.assertEqual(until(reply, b'R'), query)
        self.node = self.service('gentrix-node')
        self.cli('send', pane, data=b'wrong', failure='Busy')
        self.cli('resize', pane, '80', '25', failure='Busy')
        after = history()
        self.assertEqual(after(held['frame']), {'refused': 'gap'})
        fresh = self.connect_view(target, mapped=True)
        advanced, visible = fresh(held['frame'])
        self.assertIsNone(advanced['base'])
        self.assertEqual((advanced['cursor'], advanced['modes']), (cut['cursor'], cut['modes']))
        self.assertEqual(visible, dict(rows) | {1: ('ink界', 0, [(0, 4, 0x428ace, 0xffffffff, 0)], [(3, 2, 1)])})
        updated = after(advanced['frame'])['history']['rows']
        self.assertEqual(updated, [dict(old[0], paint=[[0, 4, 0x428ace, 0xffffffff, 0]])])
        current = self.status(pane)
        for key in ('target', 'pid', 'grants', 'size'):
            self.assertEqual(current[key], original[key])
        self.cli('recover', tab, '2', hold['operation'])
        self.assertEqual(self.status(pane), current)
        self.assertEqual(fresh(), (advanced, visible))
        self.assertEqual(after(advanced['frame'])['history']['rows'], updated)
        self.cli('send', pane, data=b'!')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)

    def test_cold_viewport_preserves_history_progress_and_rebases_after_idle(self):
        os.mkfifo(self.root / 'ready')
        fd = os.open(self.root / 'ready', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('open', '--grid', '30x3', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
out = os.open('ready', os.O_WRONLY)
for data in [b'private-row\r\nfirst\r\nsecond\r\nthird', b'\r\nnext', b'\x1b[?1049halt']:
    os.write(1, data + b'\x1b[6n')
    while os.read(0, 1) != b'R': pass
    os.write(out, b'parsed')
    os.read(0, 1)
''')
        until(fd, b'parsed')
        initial = self.status(pane)
        target = initial['target']
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        pin = ('--target', json.dumps(target))
        def sample():
            return json.loads(self.cli('retention', task, *pin))
        cold = sample()
        owner = target['instance']
        observer, _ = self._connect(target, ['viewport.cache'])
        usage = observer(viewport_cache={})['viewport_cache']
        self.assertEqual(usage, dict(encodedBytes=0, budgetBytes=usage['budgetBytes'], coldAfterMs=cold['coldAfterMs'], bypasses='0'))
        self.assertEqual(cold['historyRows'], 1)
        self.assertFalse(cold['historyGap'] or cold['replyGap'])
        self.assertEqual(cold['target'], target)
        self.assertIsNone(cold['cachedFrame'])
        self.assertEqual(cold['encodedBytes'], 0)
        self.assertNotIn('private-row', str(cold))
        self.assertNotIn('grants', cold)
        self.cli('retention', pane, '--target', json.dumps(dict(target, occupant='2')), failure='Stale')
        old, _ = self._connect(target, ['viewport.v1'])
        with self.assertRaises(EOFError):
            old(retention=dict(target=target))
        view = self.connect_view(target, mapped=True)
        cut, rows = view()
        hot = sample()
        self.assertEqual(hot['cachedFrame'], cut['frame'])
        self.assertEqual(hot['encodedBytes'], sum(cut['lengths']))
        self.assertGreater(hot['encodedBytes'], 0)
        expected = dict(usage, encodedBytes=hot['encodedBytes'])
        self.assertLessEqual(expected['encodedBytes'], expected['budgetBytes'])
        self.assertEqual(json.loads(self.cli('cache', '--instance', owner['boot'], owner['keeper'])), expected)
        self.cli('cache', '--instance', owner['boot'], '5' * 32, failure='Stale')
        self.assertEqual(observer(viewport_cache={})['viewport_cache'], expected)
        # A quiet, bounded event wait lets the actual poll timer expire. No
        # lifecycle change or synthetic terminal frame should wake us early.
        cursor = json.loads(self.cli('events'))['resume']
        idle = json.loads(self.cli('events', '--after', cursor, '--wait', str(hot['coldAfterMs'])))
        self.assertEqual(idle['events'], [])
        self.assertEqual(sample(), dict(cold, evictions='1'))
        self.cli('release-cache', task, hot['cachedFrame'], hot['evictions'], *pin, failure='Stale')
        self.assertEqual(observer(viewport_cache={})['viewport_cache'], usage)
        self.assertEqual(self.status(pane), initial)
        self.assertEqual(view('history')['text'], 'private-row')
        self.cli('send', task, data=b'x')
        until(fd, b'parsed')
        new, after = view(cut['frame'])
        self.assertIsNone(new['base'])
        self.assertEqual([after[y][0] for y in range(3)], ['second', 'third', 'next'])
        self.assertEqual(after[0], rows[1])
        self.assertGreater(int(new['parsed']), int(hot['parsed']))
        self.assertEqual(new['geometry'], hot['geometry'])
        self.cli('send', task, data=b'y')
        until(fd, b'parsed')
        alt = sample()
        self.assertTrue(alt['alternate'])
        self.assertEqual(alt['historyRows'], 0)
        self.assertEqual(alt['cachedFrame'], new['frame'])
        self.assertGreater(int(alt['frame']), int(alt['cachedFrame']))
        self.assertNotIn('private-row', str(alt))

    def test_explicit_release_competes_for_one_cached_generation_not_a_frame_number(self):
        pane = self.cli('open', '--grid', '40x3', '--', '/bin/sh', '-c',
                        'printf "private-history\\nfirst\\nsecond\\nthird"; read line; printf "next"; exec cat')
        self.cli('wait-output', pane, '3', '--screen', 'third')
        before = self.status(pane)
        target = before['target']
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        guard = ('--target', json.dumps(target))
        view = self.connect_view(target, mapped=True)
        initial, rows = view()
        held = json.loads(self.cli('retention', task, '--actions', *guard))
        self.assertTrue(held.pop('releaseSupported'))
        self.assertEqual(held, json.loads(self.cli('retention', pane)))
        self.assertEqual(view('history')['text'], 'private-history')
        pin = {key: held[key] for key in ('target', 'cachedFrame', 'evictions')}
        release = ('release-cache', task, pin['cachedFrame'], pin['evictions'])
        self.cli(*release, failure='Gentrix · local runtime')
        self.cli(*release, '--target', json.dumps(dict(target, attempt='a' * 32)), failure='Stale')
        observer, _ = self._connect(target, ['pane.retention', 'viewport.cache'])
        with self.assertRaises(EOFError):
            observer(release_cache=pin)
        peers = [self._connect(target, ['viewport.release'])[0] for _ in range(2)]
        for key in ('cachedFrame', 'evictions'):
            changed = dict(pin, **{key: str(int(pin[key]) + 1)})
            self.assertEqual(peers[0](release_cache=changed), {'refused': 'stale'})
        wrong = dict(pin, target=dict(target, occupant='2'))
        self.assertEqual(peers[0](release_cache=wrong), {'refused': 'stale'})
        self.assertEqual(json.loads(self.cli('retention', task)), held)
        cursor = json.loads(self.cli('events'))['resume']
        journal = self.cli('journal')
        # Send both requests before consuming either receipt.
        finishes = [rpc(release_cache=pin, defer=True)[1] for rpc in peers]
        self.assertCountEqual([finish() for finish in reversed(finishes)],
                              [{'cache_released': dict(pin=pin, encodedBytes=held['encodedBytes'])}, {'refused': 'stale'}])
        self.assertEqual(json.loads(self.cli('retention', pane)),
                         dict(held, encodedBytes=0, cachedFrame=None, evictions=str(int(pin['evictions']) + 1)))
        self.assertEqual(json.loads(self.cli(*release, *guard, failure='Stale')), {'refused': 'stale'})
        self.assertEqual(self.status(pane), before)
        self.assertEqual(view('history')['text'], 'private-history')
        self.assertEqual(view(), (initial, rows))
        # The frame number and bytes are identical but this is a new reservation.
        self.cli(*release, *guard, failure='Stale')
        rebuilt = json.loads(self.cli('retention', pane))
        self.assertEqual(rebuilt, dict(held, evictions=str(int(pin['evictions']) + 1)))
        self.assertEqual(json.loads(self.cli('events', '--after', cursor))['events'], [])
        self.assertEqual(self.cli('journal'), journal)
        self.cli('send', task, data=b'complete\n')
        self.cli('wait-output', task, '3', '--screen', 'next')
        newer, _ = view()
        self.assertNotEqual(newer['frame'], initial['frame'])
        self.cli('release-cache', task, pin['cachedFrame'], rebuilt['evictions'], *guard, failure='Stale')
        self.assertEqual(json.loads(self.cli('retention', task))['cachedFrame'], newer['frame'])

    def test_shared_cache_counts_one_cut_per_pane_not_per_reader(self):
        targets = [self.status(self.cli('open', '--', '/bin/cat'))['target'] for _ in range(2)]
        reader, _ = self._connect(targets[0], ['pane.retention'])
        with self.assertRaises(EOFError):
            reader(viewport_cache={})
        cuts = []
        for target in targets:
            self.cli('send', target['pane'], data=b'private-row')
            self.cli('wait-output', target['pane'], '3', '--screen', 'private-row')
            cut, _ = self.connect_view(target, mapped=True)()
            cuts.append(sum(cut['lengths']))
            self.connect_view(target)()
            self.assertEqual(json.loads(self.cli('cache'))['encodedBytes'], sum(cuts))
        tab = json.loads(self.cli('address', targets[1]['pane']))['tab']
        self.cli('park', tab, '1', 'unlimited')
        self.assertEqual(json.loads(self.cli('cache'))['encodedBytes'], sum(cuts))
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        info = self.cli('cache')
        self.assertEqual(json.loads(info)['encodedBytes'], sum(cuts))
        self.assertNotIn('private-row', info)
        self.assertNotIn(targets[0]['pane'], info)
        held = targets[1]
        before = self.status(held['pane'])
        sample = json.loads(self.cli('retention', held['pane']))
        receipt = json.loads(self.cli('release-cache', held['pane'], sample['cachedFrame'], sample['evictions'],
                                      '--target', json.dumps(held)))
        self.assertEqual(receipt['encodedBytes'], cuts[1])
        self.assertEqual(json.loads(self.cli('cache'))['encodedBytes'], cuts[0])
        self.assertEqual(self.status(held['pane']), before)
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'access')

    def _fragment_guest(self, *fragments):
        # No parser fence can be injected into a partial control sequence.
        # Wait on consumed bytes, and fence replies at the slave with '!'.
        self.pane = self.cli('open', '--grid', '30x3', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'base')
for data, reply in %r:
    assert os.read(0, 1) == b'!'
    assert os.write(1, data) == len(data)
    for byte in reply:
        assert os.read(0, 1) == bytes([byte])
assert os.read(0, 1) == b'!'
''' % (fragments,))
        self.cli('wait-output', self.pane, '3', '--screen', 'base')
        self.target = self.status(self.pane)['target']
        self.rpc, _ = self._connect(self.target, ['view.attach', 'terminal.input', 'terminal.resize'])
        self.view = self.rpc(attach=dict(target=self.target))['attached']['view']
        self.generation = self.rpc(grant=dict(view=self.view, right='write', expected='0'))['granted']['generation']
        monitor, _ = self._connect(self.target, ['output.wait'])
        parsed = len(b'base')
        for seq, (data, _) in enumerate(fragments, 1):
            self.assertEqual(self._input(seq, b'!', 'bytes'), {'written': {'bytes': 1}})
            end = parsed + len(data)
            while parsed < end:
                marker = dict(target=self.target, after=dict(parsed=str(parsed)), millis=3000)
                progress = monitor(wait_output=marker)['output']
                self.assertGreater(int(progress['parsed']), parsed)
                parsed = int(progress['parsed'])
            self.assertEqual(parsed, end)
            yield progress
        self.assertEqual(self._input(len(fragments) + 1, b'!', 'bytes'), {'written': {'bytes': 1}})
        self.assertEqual(json.loads(self.cli('wait', self.pane, '3'))['exit'], 0)

    def test_two_viewers_join_inside_utf8_title_cursor_and_size_queries(self):
        guest = self._fragment_guest(
            (b'\xe7\x95', b''),
            (b'\x8c\x1b]2;new title', b''),
            (b'\x1b\\\x1b[6', b''),
            (b'n\x1b[18', b'\x1b[1;7R'),
            (b't\x1b[6n', b'\x1b[8;4;36t\x1b[1;7R'))
        prior = None
        for index, progress in enumerate(guest):
            before = self.status(self.pane)
            first, second = [self.connect_view(self.target, mapped=True, title=True) for _ in range(2)]
            cut, rows = first()
            self.assertEqual(second(), (cut, rows))
            self.assertEqual(self.status(self.pane), before)
            self.assertEqual(cut['parsed'], progress['parsed'])
            self.assertEqual(cut['frame'], progress['frame'])
            self.assertEqual(cut.get('title'), 'new title' if index >= 2 else None)
            self.assertEqual(rows[0], ('base界', 0, [], [(4, 2, 1)]) if index else ('base', 0, [], []))
            self.assertEqual(cut['cursor'], dict(column=6 if index else 4, row=0, utf16=5 if index else 4))
            if prior:
                reader, frame, grid = prior
                delta, changed = reader(frame)
                self.assertEqual(delta['base'], frame)
                self.assertEqual(delta['frame'], cut['frame'])
                self.assertEqual(grid | changed, rows)
            if index == 3:
                size = dict(cols=36, rows=4)
                generation = self.rpc(grant=dict(view=self.view, right='size', expected='0'))['granted']['generation']
                resized = self.rpc(resize=dict(view=self.view, generation=generation, size=size))['status']
                cut, rows = first(cut['frame'])
                self.assertIsNone(cut['base'])
                self.assertEqual(cut['size'], size)
                self.assertEqual(cut['frame'], resized['frame'])
                self.assertEqual(cut['parsed'], progress['parsed'])
                self.assertEqual(second(), (cut, rows))
            prior = second, cut['frame'], rows

    def test_synchronized_joins_publish_a_single_screen_and_release_stuck_output(self):
        guest = self._fragment_guest(
            (b'\x1b[?2026h\x1b[?1049h\x1b[Hpartial\x1b[6n', b'\x1b[1;8R'),
            (b'\r\x1b[2Kcomplete\x1b[?2026l\x1b[6n', b'\x1b[1;9R'),
            (b'\x1b[?2026h\x1b[?1049l!\x1b[6n', b'\x1b[1;6R'),
            (b'\x1b[?2026l\x1b[5n', b'\x1b[0n'))
        held = next(guest)
        viewers = [self.connect_view(self.target, mapped=True) for _ in range(2)]
        waiting = [view(defer=True) for view in viewers]
        self.assertFalse(select.select([stream for stream, _ in waiting], [], [], 0)[0])
        self.assertEqual(self.status(self.pane)['frame'], held['frame'])
        released = next(guest)
        self.assertGreater(int(released['frame']), int(held['frame']))
        left, right = [finish() for _, finish in waiting]
        self.assertEqual(left, right)
        cut, rows = left
        self.assertTrue(cut['modes']['alternate'])
        self.assertEqual(cut['frame'], released['frame'])
        self.assertEqual([rows[y][0] for y in range(3)], ['complete', '', ''])
        # No DEC 2026 release yet. Both viewers must still get a coherent
        # replacement for the old alternate screen within the socket bound.
        stuck = next(guest)
        self.assertEqual(stuck['frame'], cut['frame'])
        waiting = [view(cut['frame'], defer=True) for view in viewers]
        left, right = [finish() for _, finish in waiting]
        self.assertEqual(left, right)
        published, rows = left
        self.assertIsNone(published['base'])
        self.assertFalse(published['modes']['alternate'])
        self.assertEqual(published['parsed'], stuck['parsed'])
        self.assertGreater(int(published['frame']), int(stuck['frame']))
        self.assertEqual([rows[y][0] for y in range(3)], ['base!', '', ''])
        final = next(guest)
        for view in viewers:
            delta, changed = view(published['frame'])
            self.assertEqual(delta['frame'], final['frame'])
            self.assertEqual(delta['base'], published['frame'])
            self.assertEqual(changed, {})
        self.assertIsNone(next(guest, None))

    def test_damage_is_relative_to_each_observer_and_resize_rebases(self):
        os.mkfifo(self.root / 'ready')
        fd = os.open(self.root / 'ready', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
out = os.open('ready', os.O_WRONLY)
for data in [b'\x1b[?1h\x1b[?2004h\x1b[6 q\x1b[38;2;10;20;30m' + '界\U0001f600'.encode(),
             b'\x1b[0m\x1b[2;1Hsecond', b'\x1b[5;1Hfifth', b'\x1b[?1049hother',
             b'\x1b[H' + b'\x1b[31ma\x1b[32mb' * 24000]:
    os.write(1, data + b'\x1b[6n')
    while os.read(0, 1) != b'R': pass
    os.write(out, b'parsed')
    os.read(0, 1)
''')
        until(fd, b'parsed')
        target = self.status(pane)['target']
        fast = self.connect_view(target)
        slow = self.connect_view(target)
        first, rows = slow()
        self.assertEqual(len(rows), 24)
        self.assertEqual(rows[0], ('界\U0001f600', 0, [(0, 3, 0x0a141e, 0xffffffff, 0)]))
        self.assertEqual(first['cursor'], dict(column=4, row=0, utf16=3))
        self.assertEqual(first['modes'], dict(applicationCursor=True, bracketedPaste=True,
                                             alternate=False, cursorShape=1))
        self.assertEqual(fast(), (first, rows))

        def advance():
            self.cli('send', pane, data=b'x')
            until(fd, b'parsed')

        advance()
        second, rows = fast(first['frame'])
        self.assertEqual(second['base'], first['frame'])
        self.assertEqual(rows, {1: ('second', 0, [])})
        advance()
        third, rows = fast(second['frame'])
        self.assertEqual(rows, {4: ('fifth', 0, [])})
        catchup, rows = slow(first['frame'])
        self.assertEqual(catchup['frame'], third['frame'])
        self.assertEqual(set(rows), {1, 4})
        self.assertGreater(int(third['parsed']), int(second['parsed']))
        self.assertEqual(fast('18446744073709551615'), 'gap')
        advance()
        alternate, rows = fast(third['frame'])
        self.assertIsNone(alternate['base'])
        self.assertTrue(alternate['modes']['alternate'])
        self.assertEqual(len(rows), 24)
        self.cli('resize', pane, '240', '200')
        resized, rows = fast(alternate['frame'])
        self.assertIsNone(resized['base'])
        self.assertGreater(int(resized['geometry']), int(alternate['geometry']))
        self.assertEqual(len(rows), 200)
        advance()
        blocked = slow(stall=True)
        self.assertGreater(sum(blocked['lengths']), 256 << 10)
        full, rows = fast(resized['frame'])
        self.assertEqual(full['frame'], blocked['frame'])
        self.assertEqual(len(rows[199][2]), 240)
        self.assertEqual(rows[199][0], 'ab' * 120)
        self.cli('send', pane, data=b'q')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
