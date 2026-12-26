"""A narrow X11 companion on a second private seat. Only fixed test actions are offered."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess as sp

from PIL import Image, ImageDraw
from Xlib import X, display
from Xlib.ext import xtest

from scene import PALETTES, Scene
from acceptance import wait_for

WIDTH, HEIGHT = 390, 520


@contextmanager
def handset(log):
    seat = ':845'
    if any(Path(p).exists() for p in ('/tmp/.X11-unix/X845', '/tmp/.X845-lock')):
        raise RuntimeError('phone seat occupied')
    sp.run(['xauth', 'add', seat, '.', sp.check_output(['mcookie']).strip()], check=True)
    with sp.Popen(['Xvfb', seat, '-screen', '0', f'{WIDTH}x{HEIGHT}x24', '-auth',
                   os.environ['XAUTHORITY'], '-nolisten', 'tcp', '-noreset'],
                  stdout=log, stderr=log) as server:
        try:
            wait_for(lambda: sp.run(['xdpyinfo', '-display', seat], stdout=sp.DEVNULL,
                                    stderr=sp.DEVNULL).returncode == 0, 'phone display', 6)
            assert server.poll() is None
            conn = display.Display(seat)
            try:
                yield Phone(conn)
            finally:
                conn.close()
        finally:
            server.terminate()
            server.wait(timeout=5)


class Phone(Scene):
    def __init__(self, conn):
        super().__init__(None)
        self.conn = conn
        self.base, self.panel, self.ink, self.muted, self.accent, self.warn, _ = PALETTES['Source']
        self.root = conn.screen().root
        self.window = self.root.create_window(0, 0, WIDTH, HEIGHT, 0, 24, X.InputOutput,
                                              X.CopyFromParent, event_mask=X.ButtonReleaseMask)
        self.gc = self.window.create_gc()
        self.window.map()
        conn.sync()

    def show(self, snap, status, action, note, caution=False):
        self.action = action
        self.im = Image.new('RGB', (WIDTH, HEIGHT), self.base)
        self.draw = ImageDraw.Draw(self.im)
        self.icon('weave', 21, 32, 26, self.accent)
        self.title(56, 32, 'Gentrix', 22)
        self.mono(249, 32, 'HOME  /  SHELL 1')
        color = self.warn if caution else self.accent
        self.dot(26, 84, color, 4)
        self.t(40, 84, status, color, 16, 610)
        self.box(16, 114, 358, 238, self.panel, 12, '#333735')
        self.mono(33, 140, 'Ridgeline')
        if snap:
            self.mono(294, 140, f"{snap['cols']} x {snap['rows']}")
            for i, line in enumerate(snap['text'].splitlines()):
                self.mono(33, 182 + i * 23, line, self.ink, 13)
        self.t(21, 391, note, self.muted, 14)
        if action:
            self.box(18, 437, 354, 54, self.accent, 10)
            self.t(195, 464, action, self.base, 15, 650, align='m')
        for y in range(0, HEIGHT, 100):  # X11 request size limit
            part = self.im.crop((0, y, WIDTH, min(y + 100, HEIGHT)))
            self.window.put_image(self.gc, 0, y, WIDTH, part.height, X.ZPixmap, 24, 0,
                                  part.tobytes('raw', 'BGRX'))
        raw = self.root.get_image(0, 0, WIDTH, HEIGHT, X.ZPixmap, 0xffffffff)
        image = Image.frombytes('RGB', (WIDTH, HEIGHT), raw.data, 'raw', 'BGRX')
        assert image == self.im, 'phone pixels'
        return image

    def tap(self):
        assert self.action
        xtest.fake_input(self.conn, X.MotionNotify, x=195, y=464)
        for event in (X.ButtonPress, X.ButtonRelease):
            xtest.fake_input(self.conn, event, 1)
        self.conn.sync()
        wait_for(self.conn.pending_events, 'phone touch', 2)
        e = self.conn.next_event()
        assert e.type == X.ButtonRelease and 18 <= e.event_x < 372 and 437 <= e.event_y < 491
        action, self.action = self.action, None
        return (action + '\n').encode()
