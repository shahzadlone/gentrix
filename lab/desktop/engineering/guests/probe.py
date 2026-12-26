"""Interactive Gents, Roam, cooperative and browser journeys on a private matrix display."""

import argparse
import json
import os
import re
import sys
from contextlib import closing
from pathlib import Path
from select import select
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageStat
from Xlib import X
from Xlib.ext import xtest

import live

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'matrix'))
from study import CLIENTS, Host, Surface, command, process, wait_for
from cli import manifest, terminal


def ms(start):
    return round((monotonic() - start) * 1000, 2)


def reference(pixels, width):
    return Image.frombuffer('RGBA', (width, 448), pixels, 'raw', 'RGBA', 0, 1).convert('RGB').crop((5,5,width-5,443))


class Journey:
    def __init__(self, host, guests, shell, row):
        self.host, self.guests, self.shell, self.row = host, guests, shell, row
        self.frames = 0
        self.wire = 0
        self.errors = []
        self.stale = 0
        self.expected = [None,None]
        self.parked = True
        self.blank = None
        self.active = 0

    def region(self, i, width):
        x = 224 + (self.guests.split if i else 0)
        return self.host.screen.grab(x+5,65,width-10,438)

    def draw(self, changed=None):
        g = self.guests
        names = [p['name'].title() for p in g.state if p]
        status = 'Parked' if self.parked else 'Editing   /   ' + (names[self.active] if self.active < 2 else 'Gents CLI')
        rows = [line.expandtabs().rstrip()[:114] for line in self.shell.output[0].split('\n')]
        assert len(rows)==12
        fields = [str(g.split), 'Private   /   Guest lab', status, *(['  '+s for s in names]+['']*(2-len(names))),
                  '  Gents CLI', '  Offline', *(['']*22), 'Gents   /   isolated CLI', *rows, '', '']
        self.stale += g.info.pop('stale',0)
        self.wire += self.host.paint(fields, g.pixels)
        self.frames += 1
        if self.parked:
            def blank():
                sample = self.host.screen.grab(229,65,1110,438).tobytes()
                if self.blank is None:
                    self.blank = sample
                return sample == self.blank
            wait_for(blank,'clear both guest panes',4)
            self.expected = [None,None]
            return
        # A small new glyph can be invisible to a whole-pane MAE threshold.
        # Compare the changed pixels separately to distinguish an old texture.
        for i, width in enumerate((g.split,1120-g.split)):
            expected = reference(g.pixels[i],width)
            previous = self.expected[i]
            mask = None
            if changed==i:
                assert previous is not None and previous.size==expected.size
                delta = ImageChops.difference(previous,expected).convert('L')
                mask = delta.point(lambda v: 255 if v>35 else 0)
                count = mask.histogram()[255]
                assert count>8, ('no visible change',self.row['stage'],count)
                self.row.setdefault('changed_px',[]).append(count)

            def matches():
                diff = ImageChops.difference(self.region(i,width),expected)
                error = sum(ImageStat.Stat(diff).mean)/3
                if error>=2: return None
                if mask is not None and sum(ImageStat.Stat(diff,mask).mean)/3 >= 12: return None
                return (round(error,4),)

            self.errors.extend(wait_for(matches, 'compositor pixels '+str(i), 4))
            self.expected[i] = expected

    def show(self, names):
        self.active=0
        self.parked=False
        start=monotonic()
        self.guests.show(names)
        self.draw()
        self.row.setdefault('show_ms',[]).append(ms(start))
        self.row['electron'] = self.guests.info['electron']

    def key(self, key):
        g = self.guests
        start=monotonic()
        value = self.host.press(key)
        g.key(self.active,value)
        assert 'denied' not in g.info
        self.draw(self.active)
        return ms(start)

    def select(self, side):
        self.active = int(self.host.press(str(side+1)))-1

    def pointer(self, side):
        g = self.guests
        dx = 224 + (g.split if side else 0)
        x,y = g.state[side]['link']
        assert self.host.owns_focus()
        start = monotonic()
        screen = self.host.screen
        screen.move(dx+x,60+y)
        xtest.fake_input(screen.conn,X.ButtonPress,1)
        screen.conn.sync()
        sleep(0.020)
        xtest.fake_input(screen.conn,X.ButtonRelease,1)
        screen.conn.sync()
        # This is a separate observation, not a fallback for the common
        # keyboard path. Older matrix releases do not all expose coordinates.
        if not select([self.host.proc.stdout],[],[],1)[0]:
            self.row['pointer'] = None
            return
        match = re.fullmatch(rb'click (\d+) (\d+)\s*',self.host.proc.stdout.readline())
        assert match
        xx,yy = map(int,match.groups())
        error = max(abs(xx-x-dx),abs(yy-y-60))
        self.active = 0 if xx < 224+g.split else 1
        assert self.active==side
        g.click(side,xx-dx,yy-60)
        self.draw(side)
        assert g.state[side]['path']=='/preview'
        self.row['pointer'] = {'error':error, 'ms':ms(start)}

    def command(self, word, expected, code):
        start=monotonic()
        self.select(2)
        for letter in word:
            self.shell.write(0,self.host.press(letter))
        wait_for(lambda: 'gentrix $ '+word in self.shell.output[0], 'real PTY input')
        assert self.host.press('Return')=='enter'
        self.shell.write(0,'\r')
        def complete():
            grid=self.shell.output[0]
            return all(part in grid for part in expected) and f'exit={code}' in grid and grid.rstrip().endswith('gentrix $')
        wait_for(complete,'Gents CLI '+word,12)
        self.draw()
        return ms(start)

    def crash(self, side):
        g=self.guests
        old=g.state[side]
        other=g.state[1-side]
        start=monotonic()
        self.host.press('F9')
        g.crash(side)
        assert g.state[side]['pid']!=old['pid'] and g.state[1-side]==other
        for key in ('draft','revision','route','path','review'):
            assert old.get(key)==g.state[side].get(key)
        self.draw()
        self.row.setdefault('crash_ms',{})[old['name']]=ms(start)

    def park(self):
        g=self.guests
        before = g.state.copy()
        start=monotonic()
        self.host.press('F8')
        g.park()
        self.parked=True
        self.draw()
        self.row.setdefault('park_ms',[]).append(ms(start))
        g.key(0,self.host.press('z'),before[0]['lease'])
        assert g.info['denied']=='parked' and not any(g.pixels)
        start=monotonic()
        self.host.press('F8')
        g.recover()
        self.parked=False
        self.draw()
        self.row.setdefault('recover_ms',[]).append(ms(start))
        for i, state in enumerate(g.state):
            assert state['lease']!=before[i]['lease'] and state['pid']!=before[i]['pid']
            for key in ('draft','revision','route','path','review'):
                assert state.get(key)==before[i].get(key)
        g.key(0,self.host.press('z'),before[0]['lease'])
        assert g.info['denied']=='stale'

    def run(self):
        r=self.row
        g=self.guests
        g.reset()
        g.split=560
        self.draw()
        r['stage']='Gents + Pi'
        self.show(['gents','roam'])
        r['gents_ms']=[self.key(c) for c in 'rid']
        self.select(1)
        r['stage']='Pi route'
        r['route_ms']=[self.key('Return')]
        assert g.state[1]['route']=='/settings?tab=1&modal=pi.chrome.me'
        self.host.press('Right')
        g.resize(624)
        assert g.state[1]['inset']==28
        self.draw()
        r['route_ms'].append(self.key('BackSpace'))
        assert g.state[1]['route']=='/settings'
        self.host.press('Left')
        g.resize(560)
        self.draw()
        self.select(0)
        self.crash(0)
        r['gents_ms'].extend(self.key(c) for c in 'ge')
        assert g.state[0]['draft']=='ridge'
        r['stage']='CLI'
        manifest(self.shell,True)
        r['invalid_ms']=self.command('check',['unknown field','enable_bash','"status": "invalid"'],1)
        manifest(self.shell,False)
        r['valid_ms']=self.command('check',['"validation_scope": "offline_shape"','"status": "validated"'],0)
        r['list_ms']=self.command('list',['home is not initialized'],1)
        r['stage']='cooperative'
        self.show(['coop','review'])
        r['coop_ms']=[self.key(c) for c in 'ok']
        r['review_ms']=self.key('Return')
        assert g.state[0]['review']=='Reviewed'
        old=g.state[0].copy()
        g.revoke(0)
        assert not g.state[0]['writable']
        g.key(0,self.host.press('x'),old['lease'])
        assert g.info['denied']=='revoked'
        self.select(1)
        r['gents_ms'].append(self.key('s'))
        assert g.state[0]['draft']=='ok' and g.state[0]['revision']==old['revision']
        g.grant(0)
        g.key(0,self.host.press('x'),old['lease'])
        assert g.info['denied']=='stale'
        self.select(0)
        self.crash(0)
        r['coop_ms'].append(self.key('a'))
        self.park()
        r['coop_ms'].append(self.key('y'))
        assert [p['draft'] for p in g.state]==['okay','s'] and g.state[0]['review']=='Reviewed'
        r['stage']='browser'
        self.show(['blue','gold'])
        r['browser_ms']=[self.key(c) for c in 'sea']
        self.select(1)
        r['browser_ms'].extend(self.key(c) for c in 'sun')
        r['navigate_ms']=[]
        for i in (0,1):
            self.select(i)
            r['navigate_ms'].append(self.key('Return'))
        assert [p['path'] for p in g.state]==['/preview','/preview']
        self.crash(1)
        self.park()
        for i in (1,0):
            self.select(i)
            r['navigate_ms'].append(self.key('Return'))
        assert [p['path'] for p in g.state]==['/edit','/edit']
        r['browser_ms'].append(self.key('s'))
        self.select(1)
        r['browser_ms'].append(self.key('s'))
        assert [p['draft'] for p in g.state]==['seas','suns']
        r['stage']='pointer'
        self.pointer(0)
        r.update(frames=self.frames,wire_bytes=self.wire,worst_mae=max(self.errors),stale=self.stale,stage='pass')


def main(args):
    data={}
    screen=Surface()
    with closing(screen.conn), (args.out/'private.log').open('w') as log, process(live.command(),log) as renderer:
        guest=live.Live(renderer)
        for name in args.clients or CLIENTS:
            row=data[name]={'stage':'launch'}
            start=monotonic()
            try:
                argv = command(name,args.packages)
                row['tiny'] = name=='floem' and os.environ.get('GUEST_TINY')=='1'
                if row['tiny']:
                    argv = ['env','FLOEM_FORCE_TINY_SKIA=1',*argv]
                with terminal(log) as shell, process(argv,log) as client:
                    Journey(Host(screen,client),guest,shell,row).run()
            finally:
                row['total_ms']=ms(start)
                print(name,row['stage'],row['total_ms'],flush=True)
                (args.out/'results.json').write_text(json.dumps(data,separators=(',',':'))+'\n')


if __name__=='__main__':
    if (not __debug__ or os.environ.get('DISPLAY') not in (':755',':844') or
            os.environ['DISPLAY']!=os.environ.get('GENTRIX_PRIVATE_DISPLAY')):
        raise RuntimeError('use guest run.sh')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    parser.add_argument('packages',type=Path)
    parser.add_argument('clients',nargs='*')
    args=parser.parse_args()
    if set(args.clients)-set(CLIENTS): parser.error('unknown matrix client')
    main(args)
