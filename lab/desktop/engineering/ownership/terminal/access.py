"""Query Qt from a different process over X selection and the private accessibility bus."""
from contextlib import contextmanager
import dbus
import gi
from hashlib import sha256
import json
from pathlib import Path
import select
import subprocess as sp
import sys
from time import monotonic, sleep

gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, GLib

NOTICES = {
    'clipping': 'Wrap was off. Text may have been clipped in the live pane.',
    'displaced': 'The edit position left the active area. Check where new output landed.',
    'truncated': 'The live pane lost older text. Its first line may start inside a record.',
    'copy_too_large': 'The copy exceeded its limit. No new checkpoint is available.',
}


def units(text):
    return len(text.encode('utf-16-le')) // 2


def find(root, name):
    if root.get_name() == name:
        return root
    for index in range(root.get_child_count()):
        child = root.get_child_at_index(index)
        if child and (item := find(child, name)):
            return item


def accessible(name):
    desktop = Atspi.get_desktop(0)
    deadline = monotonic() + 5
    while monotonic() < deadline:
        try:
            if (node := find(desktop, name)) and node.get_n_selections() == 1:
                return node
        except GLib.Error:
            # Earlier viewers disappear from the registry asynchronously.
            pass
        sleep(.02)
    raise TimeoutError(name)


def inspect(case, out):
    name, text, selected = case['name'], case['text'], case['selected']
    a = text.index(selected)
    b = a + len(selected)
    left, right = units(text[:a]), units(text[:b])
    Path('snapshot').write_bytes(text.encode())
    shot = out / 'images' / f'{name}.webp' if name in ('archive', 'gap') else ''
    title = 'History ' + name
    notice = ' '.join(NOTICES[n] for n in case['warnings'])
    args = ['./view', 'snapshot', str(left), str(right), case['label'], notice, title, shot]
    with sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE) as proc:
        try:
            assert select.select([proc.stdout], [], [], 7)[0]
            line = proc.stdout.readline()
            assert line, proc.wait(timeout=2)
            info = json.loads(line)
            clipboard = sp.check_output(['./view', '--read'], timeout=5)
            node = accessible(title)
            bounds = Atspi.Text.get_selection(node, 0)
            selection = [bounds.start_offset, bounds.end_offset]
            exposed = Atspi.Text.get_text(node, *selection)
            scalar = Atspi.Text.get_text(node, a, b)
            local = info.pop('range')
            row = dict(**info, utf16=[left, right], scalars=[a, b], chars=len(text),
                       bytes=len(text.encode()), selected_bytes=len(selected.encode()),
                       selected_sha256=sha256(selected.encode()).hexdigest(),
                       clipboard_sha256=sha256(clipboard).hexdigest(),
                       clipboard=clipboard == selected.encode(), qt_range=local == selected,
                       atspi_count=node.get_character_count(), atspi_selection=selection,
                       atspi_range=exposed == selected, atspi_scalars=scalar == selected)
            if exposed != selected or scalar != selected or local != selected:
                row.update(wanted=selected, qt_text=local, bus_text=exposed, scalar_text=scalar)
        finally:
            proc.stdin.close()
            if proc.wait(timeout=4) != 0:
                raise RuntimeError((name, proc.returncode))
    return row


@contextmanager
def service(bus, name, *args):
    with sp.Popen(args) as proc:
        try:
            deadline = monotonic() + 4
            while not bus.name_has_owner(name):
                if proc.poll() is not None or monotonic() >= deadline:
                    raise TimeoutError(name)
                sleep(.02)
            yield
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def main(out):
    data = json.loads(Path('measured.json').read_text())
    cases = json.loads(Path('native.json').read_text())
    bus = dbus.SessionBus()
    with service(bus, 'org.a11y.Bus', '/usr/lib/at-spi-bus-launcher', '--launch-immediately'):
        obj = bus.get_object('org.a11y.Bus', '/org/a11y/bus')
        address = obj.GetAddress(dbus_interface='org.a11y.Bus')
        assert address.startswith('unix:')
        with service(dbus.bus.BusConnection(address), 'org.a11y.atspi.Registry', '/usr/lib/at-spi2-registryd'):
            assert Atspi.init() == 0
            try:
                data['native'] = {c['name']: inspect(c, out) for c in cases}
            finally:
                Atspi.exit()
    for row in data['native'].values():
        assert row['clipboard'] and row['readonly'] and [row['start'], row['end']] == row['utf16'], row
        assert row['qt_range'] and row['atspi_range'] and row['atspi_selection'] == row['utf16'], row
    (out/'results.json').write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
