"""Controller experiment on local XTEST frames; no listener on the user's display."""

from collections import Counter, deque
from contextlib import ExitStack
from dataclasses import dataclass
import os
from select import select
from struct import unpack_from
from time import monotonic

from Xlib.ext import ge, xinput

from fixture import (ERRORS, HOSTS, Session, Surface, X, XK, arguments, command,
                     failure, hidden, inject, paint, process, record, view, wait_for, xtest)


@dataclass(frozen=True)
class Lease:
    epoch: str
    window: int
    focus_generation: int
    pane: int
    writer_generation: int


@dataclass(frozen=True)
class Packet:
    lease: Lease
    serial: int
    line: str
    denial: str | None


class Gate:
    """Only dispatch a native line once, with a current grant and a physical press.

    The disposable XTEST-only server supplies XI2 press witnesses without
    competing for delivery on the toolkit window. Only the probe's four
    unmodified keys are supported. No server-wide input hook belongs in the app.
    The authority is the keeper epoch plus controller-local window/writer grants.
    """
    def __init__(self, screen, model):
        self.conn = screen.conn
        self.model = model
        assert os.environ['DISPLAY'] == os.environ['GENTRIX_PRIVATE_DISPLAY'] == ':842'
        self.conn.xinput_query_version()
        self.xi = self.conn.query_extension('XInputExtension').major_opcode
        screen.root.xinput_select_events([(xinput.AllMasterDevices, 1 << xinput.RawKeyPress)])
        self.generation = self.writer = self.serial = self.retired = 0
        self.tickets = deque()
        self.stage = self.focus = self.lease = None
        self.blocked = True
        self.commands = {
            self.conn.keysym_to_keycode(XK.string_to_keysym(key)): message
            for key, message in [('F8', 'f8'), ('BackSpace', 'backspace'),
                                 ('a', 'text a'), ('q', 'text q')]
        }
        self.stats = Counter()

    def revoke(self):
        self.lease = None
        self.focus = None
        self.tickets.clear()
        self.blocked = True

    def grant(self, stage, pane, *, switch_window=True):
        self.revoke()
        if switch_window:
            self.generation += 1
            if self.stage and self.stage != stage:
                hidden(self.stage.host)
            self.stage = stage
            win = stage.host.window
            win.map()
            wait_for(lambda: win.get_attributes().map_state == X.IsViewable, 'map', 4)
            stage.host.focus()
        assert stage is self.stage and stage.host.owns_focus()
        self.model.active = pane
        self.model.save()
        self.writer += 1
        self.focus = self.conn.get_input_focus().focus
        # Admission begins at a clean server boundary. Rebinding an identical
        # window and pane still revokes all tickets from the former grant.
        self.conn.sync()
        while self.conn.pending_events():
            self.conn.next_event()
        # An inactive presenter's unread stream retains the previous grant.
        # Never bind those bytes to the next visit, even for the same pane.
        fd = stage.proc.stdout.fileno()
        while select([fd], [], [], 0)[0]:
            stale = os.read(fd, 4096)
            if not stale or not stale.endswith(b'\n'):
                raise RuntimeError('unclean old stream')
            self.stats['pregrant'] += stale.count(b'\n')
        self.lease = Lease(self.model.shells.epoch, stage.host.window.id,
                           self.generation, pane, self.writer)
        self.blocked = any(self.conn.query_keymap())
        self.stats['deferred'] += self.blocked

    def observe(self):
        self.conn.sync()
        while self.conn.pending_events():
            event = self.conn.next_event()
            if (event.type != ge.GenericEventCode or event.extension != self.xi
                    or event.evtype != xinput.RawKeyPress or self.blocked):
                continue
            # XI2 RawEvent detail follows device-id (2) and timestamp (4).
            command = self.commands.get(unpack_from('=I', event.data, 6)[0])
            if command and self.conn.get_input_focus().focus == self.focus:
                self.tickets.append(command)
                self.stats['witnessed'] += 1
        if self.blocked and not any(self.conn.query_keymap()):
            self.blocked = False
            self.stats['released'] += 1

    def receive(self, wait):
        """Stamp at ingress, before any scheduling delay or writer switch."""
        fd = self.stage.proc.stdout.fileno()
        if not select([fd], [], [], wait)[0]:
            return []
        data = os.read(fd, 4096)
        if not data or not data.endswith(b'\n'):
            self.revoke()
            raise RuntimeError('closed or partial transport')
        self.observe()
        packets = []
        for line in data.decode().splitlines():
            if self.blocked:
                denial = 'held'
            elif not self.tickets or self.tickets[0] != line:
                denial = 'unwitnessed'
            else:
                self.tickets.popleft()
                denial = None
            self.serial += 1
            packets.append(Packet(self.lease, self.serial, line, denial))
        return packets

    def dispatch(self, packet):
        grant = packet.lease
        live = self.lease
        if packet.denial:
            result = packet.denial
        elif not live or (grant.window, grant.focus_generation) != (live.window, live.focus_generation):
            result = 'old window'
        elif (grant != live or grant.epoch != self.model.shells.epoch
              or grant.pane != self.model.active or self.model.parked):
            result = 'old writer'
        elif not self.stage.host.owns_focus() or self.conn.get_input_focus().focus != self.focus:
            self.revoke()
            result = 'lost focus'
        elif self.blocked:
            result = 'held'
        elif packet.serial <= self.retired:
            result = 'replayed'
        else:
            self.retired = packet.serial
            self.model.input(packet.line)
            result = 'accepted'
        self.stats[result] += 1
        return result


def collect(gate, count):
    deadline = monotonic() + 2
    batch = []
    while len(batch) < count:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError('missing native receipt')
        for packet in gate.receive(remaining):
            # Raw duplicates are measurements too. They have no second
            # server press; submit them to the gate and require rejection.
            if packet.denial:
                assert gate.dispatch(packet) == packet.denial
            else:
                batch.append(packet)
    return batch


def held_switch(gate, source, target, key, row):
    """Withhold an actual source packet; switch to the other host mid-press."""
    conn = gate.conn
    code = conn.keysym_to_keycode(XK.string_to_keysym(key))
    row['step'] = 'source press'
    gate.grant(source, 0)
    paint(source, row)
    xtest.fake_input(conn, X.KeyPress, code)
    conn.sync()
    try:
        packets = collect(gate, 1)
        assert len(packets) == 1 and packets[0].denial is None
        row['step'] = 'held switch'
        gate.grant(target, 1)
        assert gate.blocked
        assert gate.dispatch(packets[0]) == 'old window'
        paint(target, row)
        # The 50 ms is a measurement window, not a reopening condition.
        for packet in gate.receive(.05):
            assert gate.dispatch(packet) == 'held'
    finally:
        xtest.fake_input(conn, X.KeyRelease, code)
        conn.sync()
    gate.observe()
    assert not gate.blocked
    for packet in gate.receive(0):
        assert gate.dispatch(packet) == 'unwitnessed'


def drafts(model):
    assert not model.parked
    model.refresh()
    return tuple(model.lines)


def double(gate, baseline, row):
    pane = gate.model.active
    row['step'] = 'double edit'
    for symbol, expected_command in [('a', 'text a'), ('BackSpace', 'backspace')]:
        inject(gate.stage, symbol, 20)
        inject(gate.stage, symbol, 20)
        packets = collect(gate, 2)
        decisions = [gate.dispatch(p) for p in packets]
        assert decisions.count('accepted') == 2 and all(p.line == expected_command for p in packets)
        assert gate.dispatch(packets[0]) == 'replayed'
        expected = list(baseline)
        if symbol == 'a':
            expected[pane] = expected[pane].replace('draft\n', 'draftaa\n')
        gate.model.shells.wait_for(pane, 'draftaa\n' if symbol == 'a' else 'draft\n')
        assert drafts(gate.model) == tuple(expected)
    row['edits'] += 1


def delayed(gate):
    inject(gate.stage, 'q', 20)
    pending = collect(gate, 1)
    assert len(pending) == 1 and pending[0].denial is None and pending[0].line == 'text q'
    return pending[0]


def trial(gate, source, target, origin, baseline, row):
    gate.stats = row['counts'] = Counter()
    row['edits'] = 0
    held_switch(gate, source, target, row['key'], row)
    assert drafts(gate.model) == baseline
    double(gate, baseline, row)
    # Same native window, different writer. A second switch returns to the
    # original pane: comparing just the target number would accept this packet.
    row['step'] = 'writer switch'
    packet = delayed(gate)
    gate.grant(target, 0, switch_window=False)
    assert gate.dispatch(packet) == 'old writer'
    assert drafts(gate.model) == baseline
    double(gate, baseline, row)
    row['step'] = 'writer ABA'
    packet = delayed(gate)
    gate.grant(target, 1, switch_window=False)
    gate.grant(target, 0, switch_window=False)
    assert gate.dispatch(packet) == 'old writer'
    # Also leave a real receipt unread at the pipe while changing writers.
    # It cannot be retagged as a command for the newly selected shell.
    row['step'] = 'queued key'
    before = gate.stats['pregrant']
    inject(target, 'q', 20)
    assert select([target.proc.stdout], [], [], 2)[0]
    gate.grant(target, 1, switch_window=False)
    assert gate.stats['pregrant'] > before
    gate.grant(target, 0, switch_window=False)
    assert drafts(gate.model) == baseline
    # Same window and pane after leaving and returning, but a new focus owner.
    row['step'] = 'window ABA'
    packet = delayed(gate)
    gate.grant(source, 1)
    gate.grant(target, 0)
    paint(target, row)
    assert gate.dispatch(packet) == 'old window'
    # Force focus away behind the controller's back after ingress.
    row['step'] = 'unannounced loss'
    packet = delayed(gate)
    origin.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    gate.conn.sync()
    assert gate.conn.get_input_focus().focus == origin
    assert gate.dispatch(packet) == 'lost focus'
    assert drafts(gate.model) == baseline
    gate.grant(target, 0)
    paint(target, row)
    double(gate, baseline, row)
    row['step'] = 'finished'


def main(root, release, keeper):
    screen = Surface()
    with ExitStack() as scope:
        scope.callback(screen.conn.close)
        out = scope.enter_context((root / 'samples.jsonl').open('x'))
        log = scope.enter_context((root / 'private.log').open('w'))
        seat = root / 'session'
        seat.mkdir(mode=0o700)
        model = Session(seat, keeper, seat)
        scope.callback(model.shells.request, 'stop')
        scope.callback(model.close)
        for i in (0, 1):
            model.shells.request('send', i, data=f'echo pane{i}-$$\recho draft'.encode())
            model.shells.wait_for(i, 'echo draft\n')
        baseline = drafts(model)
        assert baseline[0] != baseline[1]
        origin = screen.root.create_window(-8, -8, 1, 1, 0, X.CopyFromParent,
                                           X.InputOutput, X.CopyFromParent, override_redirect=1)
        origin.map()
        views = {}
        for name in HOSTS:
            proc = scope.enter_context(process(command(name, release), log))
            stage = views[name] = view(screen, model, proc)
            stage.render(check=True)
            hidden(stage.host)
        gate = Gate(screen, model)
        for rep in range(2):
            for i, name in enumerate(HOSTS):
                other = HOSTS[(i + (1 if rep else -1)) % len(HOSTS)]
                row = dict(host=name, source=other, key=('a', 'F8')[(i + rep) % 2])
                try:
                    trial(gate, views[other], views[name], origin, baseline, row)
                except ERRORS as exc:
                    failure(row, exc, log)
                    assert drafts(model) == baseline
                record(out, row)
                print(name, row['key'], row['step'], flush=True)


if __name__ == '__main__':
    main(*arguments())
