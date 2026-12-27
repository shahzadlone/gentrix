"""Exercise real Blink editing and touch paths. No page-side event synthesis."""

from importlib.metadata import version
import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright
from bridge import identity, serve, trial, wire

SIZES = [(390, 844), (390, 464), (844, 390), (844, 202), (320, 568)]
CASES = [('にほん', '日本'), ('hanguk', '한국'), ('zhong', '中')]
PREFIX = 'Cafe\u0301 '
OTHER = '창'


def viewport(page, cdp, width, height):
    landscape = width > height
    cdp.send('Emulation.setDeviceMetricsOverride', {
        'width': width, 'height': height, 'deviceScaleFactor': 2, 'mobile': True,
        'screenOrientation': {'type': 'landscapePrimary' if landscape else 'portraitPrimary',
                              'angle': 90 if landscape else 0},
    })
    page.wait_for_function('''([w,h]) => visualViewport.height === h && visualViewport.width === w &&
        document.querySelector('main').getBoundingClientRect().height === h''', arg=[width, height])
    # Test actual hit targets rather than CSS declarations. A center hit must
    # resolve to the right element even when the simulated keyboard is up.
    boxes = page.evaluate('''() => [...document.querySelectorAll('button, #strip, input:not([hidden])')]
        .map(el => {
            const b = el.getBoundingClientRect();
            return [b.left, b.top, b.right, b.bottom, b.width, b.height,
                    document.elementFromPoint(b.x + b.width/2, b.y + b.height/2) === el];
        })''')
    assert len(boxes) == 5
    for x, y, right, bottom, w, h, hit in boxes:
        assert hit and min(w, h) >= 44 and min(x, y) >= 0 and right <= width and bottom <= height, boxes
    return min(min(b[4], b[5]) for b in boxes)


def swipe(page, cdp, outcome):
    rail = page.locator('#strip')
    rect = rail.bounding_box()
    x = rect['x'] + rect['width'] * 0.8
    y = rect['y'] + rect['height'] / 2

    def touch(kind, offset=None):
        points = [] if offset is None else [{'x': x - offset, 'y': y, 'id': 1}]
        cdp.send('Input.dispatchTouchEvent', {'type': 'touch' + kind, 'touchPoints': points})

    touch('Start', 0)
    touch('Move', 120)
    page.locator('#strip[data-preview]').wait_for()
    if outcome == 'reverse':
        touch('Move', 12)
        page.locator('#strip:not([data-preview])').wait_for()
    # Release a deliberate drag, not an instantaneous fling. Blink can
    # consume the next tap to stop a fling instead of focusing the editor.
    if outcome == 'switch':
        page.wait_for_timeout(150)
    touch('Cancel' if outcome == 'cancel' else 'End')
    page.locator('#strip:not([data-preview])').wait_for()


def fast_release(context, origin, candidate, direct):
    # A separate local-only trial: release immediately after the preview,
    # then tap the new draft exactly once. Never retry a missed focus.
    page = context.new_page()
    page.goto(origin + ('#tap' if direct else ''))
    page.evaluate('''() => {
        window.touches = [];
        for (const kind of ['pointerdown','pointerup','click']) {
          document.querySelectorAll('input')[1].addEventListener(kind, e => {
            if (e.isTrusted) touches.push(kind);
          });
        }
    }''')
    cdp = context.new_cdp_session(page)
    left, right = page.locator('input').all()
    left.tap()
    cdp.send('Input.imeSetComposition', {
        'text': candidate, 'selectionStart': len(candidate), 'selectionEnd': len(candidate),
    })
    assert left.input_value() == candidate
    swipe(page, cdp, 'quick')
    assert right.is_visible() and left.input_value() == ''
    assert not right.evaluate('e => e === document.activeElement')
    right.tap()
    focused = right.evaluate('e => e === document.activeElement')
    cdp.send('Input.insertText', {'text': OTHER})
    assert left.input_value() == '' and right.input_value() == (OTHER if focused else '')
    trace = page.evaluate('touches')
    page.close()
    return {'focus': focused, 'events': trace}


def run(context, candidate, committed):
    with serve() as (origin, panes):
        page = context.new_page()
        page.set_default_timeout(4000)
        errors, actions = [], []
        page.on('pageerror', lambda err: errors.append(str(err)))
        page.on('request', lambda r: actions.append(r.post_data_json) if r.method == 'POST' else None)
        page.add_init_script('''window.trace = [];
          for (const t of ['compositionstart','compositionupdate','compositionend','pointerdown','pointercancel']) {
            document.addEventListener(t, e => trace.push([t, e.isTrusted, e.data, e.pointerType]), true);
          }''')
        cdp = context.new_cdp_session(page)
        page.goto(origin)
        left, right = page.locator('input').all()
        shell, build = page.locator('nav button').all()
        action = page.locator('#action')
        times = {}

        def wait(state, key=None):
            page.locator(f'output[data-state={state}]').wait_for()
            times[key or state] = float(left.get_attribute('data-ms'))

        def put(text):
            cdp.send('Input.insertText', {'text': text})

        def compose(text):
            cdp.send('Input.imeSetComposition', {
                'text': text, 'selectionStart': len(text), 'selectionEnd': len(text),
            })

        def preedit():
            assert left.input_value() == PREFIX + candidate
            assert left.evaluate('e => e === document.activeElement')
            assert action.is_disabled() and right.is_hidden()

        action.tap()
        wait('reader')
        assert 'Ready · pane 0' in page.locator('pre').inner_text()
        action.tap()
        wait('writer')
        left.tap()
        put(PREFIX)
        compose(candidate[0])
        compose(candidate)
        sizes = []
        for size in SIZES:
            sizes.append(viewport(page, cdp, *size))
            preedit()
        viewport(page, cdp, *SIZES[0])
        for outcome in ('reverse', 'cancel'):
            swipe(page, cdp, outcome)
            preedit()
        swipe(page, cdp, 'switch')
        assert right.is_visible() and left.input_value() == PREFIX
        # A late commit with no new editor focused must not land on Build.
        put(committed)
        assert right.input_value() == '' and left.input_value() == PREFIX
        right.tap()
        assert right.evaluate('e => e === document.activeElement')
        compose('cha')
        put(OTHER)
        assert right.input_value() == OTHER
        shell.tap()
        left.tap()
        compose(candidate)
        build.tap()
        assert right.is_visible() and right.input_value() == OTHER and left.input_value() == PREFIX
        shell.tap()
        left.tap()
        compose(candidate)
        compose('')
        assert left.input_value() == PREFIX and action.is_enabled()
        compose(candidate)
        put(committed)
        text = PREFIX + committed
        assert left.input_value() == text and action.is_enabled()
        assert actions == [{'pane': 0, 'op': op} for op in ('read', 'take')]
        assert all(p.log.read_bytes() == b'' for p in panes)

        action.tap()
        wait('stale')
        assert left.input_value() == text and panes[0].stale and not panes[0].log.read_bytes()
        action.tap()
        wait('writer', 'retake')
        with page.expect_event('requestfailed', predicate=lambda r: r.url.endswith('/action')):
            action.tap()
            assert action.is_disabled()
            build.tap()  # Resolve the lost response while another pane is active.
        assert right.input_value() == OTHER and action.inner_text() == 'Read'
        shell.tap()
        wait('unknown')
        assert action.inner_text() == 'Read latest' and left.evaluate('e => e.readOnly')
        action.tap()
        wait('joined')
        terminal = page.locator('pre').inner_text()
        assert action.is_disabled() and terminal.count('Recorded 1 · ' + text) == 1
        assert [a['op'] for a in actions] == ['read', 'take', 'send', 'take', 'send', 'read']
        assert all(a['pane'] == 0 and a.get('text', text) == text for a in actions)
        assert actions[2]['grant'] != actions[4]['grant']
        assert panes[0].log.read_bytes() == (text + '\n').encode()
        assert not panes[1].log.read_bytes() and panes[1].desktop.get().text == panes[1].original.text
        assert all(identity(p.original) == identity(p.desktop.get()) for p in panes)
        events = page.evaluate('trace')
        # Explicit blur may finish composition with an untrusted end event.
        assert all(trusted for t, trusted, _, _ in events if t != 'compositionend') and not errors, errors
        assert all(device == 'touch' for t, _, _, device in events if t.startswith('pointer'))
        ends = [data for t, _, data, _ in events if t == 'compositionend']
        assert len(ends) == 5 and ends[1] == OTHER and ends[3:] == ['', committed], ends
        count = lambda name: sum(t == name for t, *_ in events)
        assert count('pointercancel') == 1 and count('compositionstart') == 5
        page.close()
        quick = {key: [] for key in ('default', 'direct')}
        for direct in (False, True, True, False, False, True):
            quick['direct' if direct else 'default'].append(fast_release(context, origin, candidate, direct))
        return {'preedit': candidate, 'committed': committed, 'blur_end': [ends[0], ends[2]],
                'tap': quick,
                'trusted_ends': [trusted for t, trusted, _, _ in events if t == 'compositionend'],
                'touch_down': count('pointerdown'), 'touch_cancel': count('pointercancel'),
                'updates': count('compositionupdate'), 'target_min': min(sizes), 'ms': times,
                'grid': [panes[0].original.cols, panes[0].original.rows], 'denied': panes[0].denials,
                'requests': len(actions), 'stale': panes[0].stale,
                'pty_lines': [len(p.log.read_bytes().splitlines()) for p in panes]}


def measure():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True)
        context = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2,
                                      has_touch=True, is_mobile=True)
        runs = [run(context, *case) for case in CASES]
        context.close()
        browser.close()
        return {'chromium': browser.version, 'playwright': version('playwright'), 'sizes': SIZES,
                'delay': wire.DELAY, 'jitter': wire.JITTER, 'runs': runs}


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    trial.BIN = Path(sys.argv[1]).resolve(strict=True)
    Path(sys.argv[2]).write_text(json.dumps(measure(), indent=2, ensure_ascii=False) + '\n')
