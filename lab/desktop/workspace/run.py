"""Exercise the unmodified Spaces page through a private X server; JS only observes."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from itertools import combinations
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import threading
from time import monotonic, sleep

from PIL import Image
from Xlib import X, display
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
SIZE = 1280, 960


class Offline(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Content-Security-Policy', "default-src 'self' data: 'unsafe-inline'; connect-src 'self'")
        super().end_headers()

    def log_message(self, *args):
        pass


class Trial:
    def __init__(self, host):
        self.host = host
        self.x = display.Display()
        self.screen = self.x.screen().root
        self.version = self.read()
        print(self.version, flush=True)

    def read(self):
        if not select.select([self.host.stdout], [], [], 10)[0]:
            raise TimeoutError('No page response')
        return json.loads(self.host.stdout.readline())

    def start(self, code):
        print(json.dumps(code), file=self.host.stdin, flush=True)

    def js(self, code):
        self.start(code)
        return self.read()

    def point(self, selector):
        result = self.js('''(s=>{
          const el=document.querySelector(s); if(!el)return 'absent';
          const r=el.getBoundingClientRect(), x=Math.round(r.x+r.width/2), y=Math.round(r.y+r.height/2);
          const hit=document.elementFromPoint(x,y);
          return el.contains(hit)?[x,y]:[x,y,hit?.outerHTML.slice(0,120)];
        })(''' + json.dumps(selector) + ')')
        assert len(result) == 2, (selector, result)
        return result

    def move(self, x, y):
        xtest.fake_input(self.x, X.MotionNotify, x=round(x), y=round(y))
        self.x.sync()

    def button(self, down):
        xtest.fake_input(self.x, X.ButtonPress if down else X.ButtonRelease, 1)
        self.x.sync()

    def click(self, selector):
        self.move(*self.point(selector))
        self.button(True)
        self.button(False)
        sleep(.19)

    def switch(self, mode):
        self.move(*self.point(f'#agentViews [data-mode={mode}]'))
        self.start('''new Promise(resolve=>{
          document.addEventListener('click',e=>{
            const start=performance.now();
            requestAnimationFrame(()=>resolve([e.isTrusted,
              document.querySelector('#agents').dataset.mode, +(performance.now()-start).toFixed(2)]));
          }, {capture:true,once:true});
        })''')
        sleep(.05)
        self.button(True)
        self.button(False)
        trusted, actual, ms = self.read()
        assert trusted and actual == mode, (trusted, actual)
        return ms

    def drag(self, selector, to, held=None):
        x, y = self.point(selector)
        dx, dy = to[0]-x, to[1]-y
        self.move(x, y)
        self.button(True)
        try:
            for step in range(1, 17):
                self.move(x+dx*step/16, y+dy*step/16)
                sleep(.018)
            sleep(.1)
            if held:
                held()
        finally:
            self.button(False)
        sleep(.24)

    def capture(self, name):
        data = self.screen.get_image(0, 0, *SIZE, X.ZPixmap, 0xffffffff).data
        image = Image.frombytes('RGB', SIZE, data, 'raw', 'BGRX')
        image.save(self.out / (name + '.webp'), quality=93, method=5)

    def cadence(self, mode):
        self.move(1, 1)
        sleep(.4)
        state = self.js('''[document.documentElement.dataset.ambience||'Off',
            document.documentElement.dataset.motion, document.querySelector('#ambience').hidden]''')
        assert state == [mode, 'Expressive', mode == 'Off'], state
        self.start('''new Promise(resolve=>{
          let t=[];
          function frame(now){
            t.push(now);
            if(now-t[0]<1800)requestAnimationFrame(frame);
            else resolve(t.slice(1).map((v,i)=>+(v-t[i]).toFixed(2)));
          }
          requestAnimationFrame(frame);
        })''')
        start = monotonic()
        samples, changes, last = [], [], None
        while monotonic()-start < 1.8:
            data = self.screen.get_image(700, 415, 400, 300, X.ZPixmap, 0xffffffff).data
            now = monotonic()-start
            samples.append(round(now*1000, 1))
            if last is not None and data != last:
                changes.append(len(samples)-1)
            last = data
            sleep(max(0, len(samples)/40-now))
        intervals = self.read()
        return dict(state=state, raf_ms=intervals, sample_ms=samples, changed_at=changes)

    def snapshot(self):
        return self.js('''(()=>{
          const all=s=>Array.from(document.querySelectorAll(s));
          const map=id=>all('#'+id+' [aria-current=true] .map i').map(el=>[
            ...['left','top','width','height'].map(k=>+parseFloat(el.style[k]).toFixed(4)),el.classList.contains('target')]);
          const box=el=>{const r=el.getBoundingClientRect(); return [r.x,r.y,r.width,r.height]};
          return {tab:map('tabs'),space:map('spaces'),
            active:document.querySelector('#tabs [aria-current=true]').dataset.open,
            rects:Object.fromEntries(all('#layout article[data-pane]').map(el=>[el.dataset.pane,box(el)])),
            bounds:box(document.querySelector('#layout')),
            client: [document.querySelector('#layout').clientWidth, document.querySelector('#layout').clientHeight]};
        })()''')

    def rail(self):
        return self.js('''(()=>{
          const values=(s,k)=>Array.from(document.querySelectorAll('#agents '+s),el=>el.dataset[k]);
          return {mode:document.querySelector('#agents').dataset.mode,
            children:values('.rail-branches [data-agent]','agent'),
            agents:values('[data-agent]','agent'),groups:values('.rail-inbox','status'),
            via:Array.from(document.querySelectorAll('.parent-task'),el=>el.innerText)};
        })()''')

    def run(self, engine):
        sleep(.5)
        viewport = self.js('[innerWidth,innerHeight,devicePixelRatio,screenX,screenY]')
        assert viewport == [*SIZE,1,0,0], viewport
        matrix = self.cadence('Matrix')
        for selector in ['#customize','[data-page=Background]','[data-look=Off]','#modal [data-close]']:
            self.click(selector)
        off = self.cadence('Off')
        for selector in ['#customize','[data-page=Background]','[data-look=Matrix]','#modal [data-close]']:
            self.click(selector)
        rail = {'nested': self.rail()}
        for key, selector in [('folded','[data-family]'),('inbox','#agentViews [data-mode=inbox]'),
                              ('back','#agentViews [data-mode=nested_sub_agents]'),('expanded','[data-family]')]:
            self.click(selector)
            rail[key] = self.rail()
        assert rail['nested'] == rail['expanded'] and rail['folded'] == rail['back']
        assert rail['nested']['children'] == ['12','3'] and rail['folded']['children'] == ['12']
        assert sorted(rail['inbox']['agents']) == sorted(rail['nested']['agents'])
        assert rail['inbox']['groups'] == ['Needs you','Working','Ready']
        assert rail['inbox']['via'] == ['Gents · Sidebar navigation']*2
        switches = {'inbox': [], 'nested_sub_agents': []}
        for _ in range(6):
            for mode, times in switches.items():
                times.append(self.switch(mode))
        sleep(.2)
        layouts = {'design': self.snapshot()}
        self.click('#agents .rail-branches [data-agent] button')
        layouts['checks'] = self.snapshot()
        self.move(1, 1)
        sleep(.25)
        if engine in ('electron', 'gpui'):
            self.capture('checks')
        self.click('#agents [data-agent="1"] button')
        layouts['return'] = self.snapshot()
        bar = '#layout .splitter[aria-orientation=vertical]'
        x,y = self.point(bar)
        self.drag(bar, (x+136,y), lambda: layouts.update(held=self.snapshot()))
        layouts['resized'] = self.snapshot()
        self.drag('#layout [data-pane="1"] .grip', self.point('#layout [data-pane="2"]'))
        layouts['swapped'] = self.snapshot()
        self.click('#tabs [aria-label^=Build]')
        layouts['build'] = self.snapshot()
        self.click('#tabs [aria-label^=Design]')
        layouts['restored'] = self.snapshot()
        self.click('#agentViews [data-mode=inbox]')
        self.move(1,1)
        sleep(.3)
        if engine in ('gtk', 'gpui'):
            self.capture('inbox')
        check_layouts(layouts)
        assert matrix['changed_at'] and not off['changed_at']
        self.x.close()
        return dict(version=self.version, matrix=matrix, off=off, rail=rail,
                    click_to_raf_ms=switches, layouts=layouts)


def check_layouts(layouts):
    for name, scene in layouts.items():
        x, y, w, h = scene['bounds']
        rects = scene['rects']
        assert scene['space'] == scene['tab'] and len(rects) == len(scene['tab']), name
        assert sum(tile[-1] for tile in scene['tab']) == 1, name
        for left, top, width, height in rects.values():
            assert x <= left < left+width <= x+w and y <= top < top+height <= y+h, name
        for a, b in combinations(rects.values(), 2):
            assert any(a[i]+a[i+2] <= b[i] or b[i]+b[i+2] <= a[i] for i in (0,1)), name
        # Map order follows spatial order in these two specific split trees.
        ordered = sorted(rects, key=rects.get)
        assert scene['tab'][ordered.index(scene['active'])][-1], name
        first, second = (rects[i] for i in ordered[:2])
        assert second[0]-first[0]-first[2] == 12, name
        assert abs(first[2] - (first[2]+second[2])*scene['tab'][0][2]/100) <= 1, name
        if len(ordered) == 3:
            third = rects[ordered[2]]
            assert third[1]-second[1]-second[3] == 12 and third[2:] == second[2:], name
            assert scene['tab'][2][:4] == [50,50,50,50], name
    assert layouts['checks']['active'] == '12'
    assert layouts['held'] == layouts['resized']
    assert layouts['held']['rects']['1'][2] - layouts['return']['rects']['1'][2] == 136
    assert layouts['swapped']['rects']['2'] == layouts['resized']['rects']['1']
    assert layouts['swapped']['rects']['1'] == layouts['resized']['rects']['2']
    assert layouts['restored']['tab'] == layouts['swapped']['tab']
    assert layouts['restored']['active'] == '1'


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--gpui':
        screen, out = ':178', Path(sys.argv[2])
        out.mkdir()
        commands = [('gpui', [sys.executable, HERE.parent / 'next/history/host.py'])]
    elif len(sys.argv) == 1:
        screen, out = ':188', HERE
        commands = [('electron',[os.environ['ELECTRON'], '--ozone-platform=x11', HERE/'host.cjs']),
                    ('gtk',[os.environ.get('GTK_PYTHON','python3'), HERE/'host.py'])]
    else:
        raise SystemExit('usage: run.py [--gpui NEW_DIRECTORY]')
    if os.environ.get('DISPLAY') != screen or not __debug__:
        raise SystemExit(f'Requires isolated Xvfb {screen} and assertions enabled')
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Offline, directory=HERE.parents[2]/'design'))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}/spaces.html#desk'
    results = {}
    for engine, command in commands:
        with tempfile.TemporaryDirectory(dir=os.environ['XDG_RUNTIME_DIR']) as home:
            env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home+'/config', XDG_CACHE_HOME=home+'/cache',
                       XDG_DATA_HOME=home+'/data', GSK_RENDERER='cairo', GTK_A11Y='none', GDK_BACKEND='x11')
            with subprocess.Popen([*command,url], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as host:
                try:
                    trial = Trial(host)
                    trial.out = out
                    results[engine] = trial.run(engine)
                finally:
                    host.stdin.close()
                    try:
                        host.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        host.kill()
            if host.returncode:
                raise RuntimeError(f'{engine} host exited {host.returncode}')
    server.shutdown()
    (out/'results.json').write_text(json.dumps(results, separators=(',',':'))+'\n')


if __name__ == '__main__':
    main()
