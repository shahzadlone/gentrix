"""Run under run.sh, never on a desktop session."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Queue
import shlex
import subprocess
import sys
import tempfile
import threading
from time import monotonic, sleep

import dbus
import gi
from Xlib import X, XK, error
from Xlib.ext import xtest

gi.require_version('Atspi', '2.0')
from gi.repository import Atspi

HERE = Path(__file__).resolve().parent
CLIENTS = Path(os.environ.get('INPUT_CLIENTS', HERE.parent)).resolve()
sys.path.insert(0, str(CLIENTS))
import trial

AT = 'org.a11y.atspi.'
REGISTRY = (AT + 'Registry', '/org/a11y/atspi/accessible/root')
LABEL = 'Terminal sample 42'


@contextmanager
def service_process(*command):
    with subprocess.Popen(command) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            proc.wait(timeout=3)


@contextmanager
def virtual_display():
    name = os.environ.pop('INPUT_SCREEN')
    with service_process(os.environ.get('XVFB', 'Xvfb'), name, '-screen', '0', '1100x680x24',
                         '-nolisten', 'tcp', '-auth', os.environ['XAUTHORITY'], '-noreset') as server:
        deadline = monotonic() + 4
        while True:
            try:
                screen = trial.Screen(name)
                break
            except error.DisplayConnectionError:
                if server.poll() is not None or monotonic() >= deadline:
                    raise
                sleep(.03)
        # python-xlib caches the keymap when the connection opens.
        screen.conn.close()
        subprocess.run(['setxkbmap', '-display', name, '-layout', 'us', '-variant', 'intl'], check=True)
        screen = trial.Screen(name)
        os.environ['DISPLAY'] = name
        try:
            yield screen
        finally:
            screen.conn.close()


@contextmanager
def accessibility():
    subprocess.run(['gdbus', 'wait', '--session', '--timeout', '3', 'org.a11y.Bus'], check=True)
    service = dbus.SessionBus().get_object('org.a11y.Bus', '/org/a11y/bus')
    service.Set('org.a11y.Status', 'IsEnabled', True, dbus_interface=dbus.PROPERTIES_IFACE)
    address = service.GetAddress(dbus_interface='org.a11y.Bus')
    if not address.startswith('unix:path=' + os.environ['XDG_RUNTIME_DIR'] + '/'):
        raise RuntimeError('Expected a private accessibility socket')
    os.environ['AT_SPI_BUS_ADDRESS'] = str(address)
    bus = dbus.bus.BusConnection(address)
    with service_process('/usr/lib/at-spi2-registryd'):
        subprocess.run(['gdbus', 'wait', '--address', address, '--timeout', '3', REGISTRY[0]], check=True)
        listener = Atspi.EventListener.new(lambda *_: None)
        if not listener.register('object:state-changed:focused'):
            raise RuntimeError('AT-SPI focus subscription failed')
        try:
            yield bus
        finally:
            Atspi.exit()


def tree(bus):
    nodes = []
    unavailable = []
    seen = set()

    def walk(address):
        if address in seen:
            return
        seen.add(address)
        obj = bus.get_object(*address, introspect=False)
        access = dbus.Interface(obj, AT + 'Accessible')
        role = Atspi.Role(int(access.GetRole(timeout=1))).value_nick
        name = str(obj.Get(AT + 'Accessible', 'Name', dbus_interface=dbus.PROPERTIES_IFACE, timeout=1))
        focused = bool(access.GetState(timeout=1)[0] & 1 << int(Atspi.StateType.FOCUSED))
        text = None
        if AT + 'Text' in access.GetInterfaces(timeout=1):
            text = str(obj.GetText(0, -1, dbus_interface=AT + 'Text', timeout=1))
        nodes.append((role, name, focused, text))
        for child in access.GetChildren(timeout=1):
            try:
                walk(tuple(child))
            except dbus.DBusException as exc:
                # Some registered branches lack the Accessible interface. Keep the
                # failure visible and still inspect the other web view and shell.
                if exc.get_dbus_name() not in ('org.freedesktop.DBus.Error.UnknownMethod',
                                              'org.freedesktop.DBus.Error.UnknownObject'):
                    raise
                unavailable.append([str(child[1]), exc.get_dbus_name(), exc.get_dbus_message()])

    walk(REGISTRY)
    return nodes, unavailable


def snapshot(bus, focus):
    deadline = monotonic() + .75
    while True:
        nodes, unavailable = tree(bus)
        if any(name == focus and active for _, name, active, _ in nodes) or monotonic() > deadline:
            break
        sleep(.05)
    print('AT', focus, nodes if os.getenv('VERBOSE') else len(nodes), flush=True)
    return dict(nodes=len(nodes) - 1, unavailable=unavailable,
                focused=[[role, name] for role, name, active, _ in nodes if active],
                roles=sorted({role for role, *_ in nodes[1:]}),
                controls=[[role, name, text] for role, name, _, text in nodes if name.endswith((' draft', ' edge'))],
                terminal=[role for role, name, _, text in nodes if LABEL in (name, text)])


def type_keys(screen, keys):
    # XKB us(intl): physical apostrophe is dead acute, Shift+apostrophe dead diaeresis.
    conn = screen.conn
    for combination in keys:
        codes = [conn.keysym_to_keycode(0xfe51 if key == 'acute' else XK.string_to_keysym(key))
                 for key in combination.split('+')]
        if not all(codes):
            raise ValueError(combination)
        for code in codes:
            xtest.fake_input(conn, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(conn, X.KeyRelease, code)
        conn.sync()
        sleep(.025)


def geometry(screen):
    pixels = list(screen.grab(0, 5, 1100, 1).get_flattened_data())
    if pixels[5] != trial.MINT or trial.BLUE not in pixels:
        return None
    return pixels.index(trial.BLUE)


def focus_window(screen):
    # The virtual server has no WM. Give the visible client keyboard focus explicitly.
    for win in reversed(screen.root.query_tree().children):
        if win.get_attributes().map_state == X.IsViewable and win.get_geometry().width >= 800:
            win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            screen.conn.sync()
            return True
    return False


def exercise(screen, server, bus, name, scale, force_renderer, command, env):
    queue = server.events = Queue()
    pages = {}
    result = dict(client=name, requested=scale, force_renderer=force_renderer, placements=[])

    def event(kind, pane):
        deadline = monotonic() + 4
        while monotonic() < deadline:
            report = queue.get(timeout=deadline - monotonic())
            if report['event'] in ('ready', 'resize'):
                pages[report['pane']] = report
            if report['event'] == 'tab':
                result['dom_tab'] = report['focus']
            if report['event'] == kind and (not pane or report['pane'] == pane):
                return report
            if report['event'] == 'click':
                raise RuntimeError(report)
        raise TimeoutError(kind)

    def issue(line):
        trial.send(app, line)
        trial.reply(app, line.split(' ')[0])

    def click(pane, which):
        # A host may scale a complete offscreen browser bitmap without changing its DPR.
        # Test both coordinate systems when observation and page metrics disagree.
        dpr = pages[pane]['dpr']
        report = place(pane, which, dpr, 'page')
        physical = seam / pages['work']['width']
        if abs(seam - pages['work']['width'] * dpr) > 1:
            report = place(pane, which, physical, 'paint')
        return report

    def place(pane, which, dpr, basis):
        x, y, width, height = pages[pane][which]
        if which == 'target':
            # Hit four physical pixels inside the painted edge, even at fractional scale.
            px = seam + (-4 if pane == 'work' else 4)
        else:
            px = round((0 if pane == 'work' else seam) + (x + width / 3) * dpr)
        py = round((y + height / 2) * dpr)
        if os.getenv('VERBOSE'):
            print(f'{pane} {which} @ {px}, {py} | seam={seam} scale={dpr}', flush=True)
        screen.click(px, py)
        report = event('click', None)
        tag, cx, cy = report['click']
        actual = (px if pane == 'work' else px - seam, py)
        error = max(abs(actual[0] / dpr - cx), abs(actual[1] / dpr - cy))
        result['placements'].append(dict(pane=pane, aim=which, basis=basis, screen=[px, py], received=report['pane'],
                                         dom=[tag, cx, cy], error_css=round(error, 2)))
        return report

    app = trial.launch(command, env, sys.stderr)
    try:
        issue('grid ' + LABEL)
        if name == 'gpui':
            trial.position_gpui(screen.conn)
        else:
            trial.until(lambda: focus_window(screen), 'no visible client')
        issue('open')
        for _ in range(2):
            event('ready', None)
        trial.until(lambda: bool(geometry(screen)), 'no painted seam')
        seam = geometry(screen)
        result['seam'] = [seam]
        result['dpr'] = [pages[role]['dpr'] for role in trial.ROLES]
        initial = result['initial_css_widths'] = [pages[role]['width'] for role in trial.ROLES]
        click('work', 'field')
        type_keys(screen, ['acute', 'e', 'Shift_L+acute', 'u'])
        result['draft'] = snapshot(bus, 'work draft')
        type_keys(screen, ['Tab'])
        result['tab'] = snapshot(bus, 'work edge')
        for role in trial.ROLES:
            current = click(role, 'target')
            if role == 'work':
                result['dead_keys'] = [current['value'], current['log']]
        issue('split')
        while pages['work']['width'] <= initial[0] or pages['review']['width'] >= initial[1]:
            event('resize', None)
        result['split_css_widths'] = [pages[role]['width'] for role in trial.ROLES]
        trial.until(lambda: (geometry(screen) or 0) > seam, 'no split')
        seam = geometry(screen)
        result['seam'].append(seam)
        result['zoom_after_split'] = [pages[role]['zoom'] for role in trial.ROLES]
        for role in trial.ROLES:
            click(role, 'target')
        click('review', 'field')
        type_keys(screen, ['Control_L+Shift_L+u', '9', '6', 'e', 'a', 'Return'])
        sleep(.25)
        result['review'] = snapshot(bus, 'review draft')
        suffix = '-auto' if name in ('qt', 'electron') and not force_renderer else ''
        screen.grab().save(Path(os.environ['XDG_RUNTIME_DIR']) / f'{name}-{scale}{suffix}.png')
        current = click('review', 'target')
        result['unicode'] = [current['value'], current['log']]
        return result
    except Exception:
        screen.grab().save(Path(os.environ['XDG_RUNTIME_DIR']) / 'failure.png')
        raise
    finally:
        trial.stop(app)


def run(screen, bus):
    trial.PAGE = (HERE / 'pane.html').read_bytes()
    records = []
    with trial.ThreadingHTTPServer(('127.0.0.1', 0), trial.Fixture) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for name in sys.argv[1:]:
            chromium = name in ('qt', 'electron')
            scenarios = [(1, chromium), (1.25, chromium)]
            if chromium:
                scenarios.append((1.25, False))
            for scale, force_renderer in scenarios:
                subprocess.run(['xrdb', '-nocpp', '-merge'], input=f'Xft.dpi: {96 * scale:g}\n', text=True, check=True)
                with tempfile.TemporaryDirectory(dir=os.environ['XDG_RUNTIME_DIR']) as home:
                    env = dict(os.environ, HOME=home, TRIAL_DIR=home, TRIAL_URL=f'http://127.0.0.1:{server.server_port}')
                    if name == 'gtk':
                        command = shlex.split(env.get('TRIAL_GTK', sys.executable)) + [str(CLIENTS / 'gtk_trial.py')]
                        env.update(GDK_BACKEND='x11', GTK_A11Y='atspi', GSK_RENDERER='cairo', GTK_IM_MODULE='gtk-im-context-simple')
                    elif name == 'electron':
                        command = [env.get('TRIAL_ELECTRON', 'electron')]
                        if force_renderer:
                            command.append('--force-renderer-accessibility')
                        command.append(str(CLIENTS / 'electron.cjs'))
                    elif name == 'qt':
                        command = [env['TRIAL_QT']]
                        env.update(QT_QPA_PLATFORM='xcb', QT_LINUX_ACCESSIBILITY_ALWAYS_ON='1', QT_IM_MODULE='compose')
                        if force_renderer:
                            env['QTWEBENGINE_CHROMIUM_FLAGS'] = '--force-renderer-accessibility'
                    elif name == 'rune':
                        command = [env['TRIAL_RUNE']]
                        env.update(RUNE_UNIX_BACKEND='x11')
                    elif name == 'gpui':
                        command = [env['TRIAL_GPUI']]
                        env.update(GENTRIX_SCENE='classic', TRIAL_AX='1')
                    else:
                        raise ValueError(name)
                    result = exercise(screen, server, bus, name, scale, force_renderer, command, env)
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                    records.append(result)
        server.shutdown()
    return records


if __name__ == '__main__':
    with (virtual_display() as screen,
          service_process('/usr/lib/at-spi-bus-launcher', '--launch-immediately'),
          accessibility() as bus):
        records = run(screen, bus)
        path = Path(os.environ['XDG_RUNTIME_DIR']) / 'results.json'
        path.write_text(json.dumps(records, ensure_ascii=False, separators=(',', ':')) + '\n')
