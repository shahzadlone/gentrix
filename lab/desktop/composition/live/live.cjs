// Pull the latest independent offscreen paints, not synchronized screenshots.
const { app, BrowserWindow, session } = require('electron');
const { once, EventEmitter } = require('node:events');
const { createInterface } = require('node:readline');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { setTimeout: delay } = require('node:timers/promises');
const assert = require('node:assert/strict');
const { SurfaceHost } = require(join(process.env.GENTRIX_SDK, 'surface.cjs'));
const url = pathToFileURL(join(__dirname, 'panel.html')).href;
const host = new SurfaceHost((view, target) =>
  view.actor === 'local' && view.device === 'lab' && view.origin === url &&
  view.view === target.sessionId && /^station-[01]$/.test(view.view) &&
  target.place === 'laptop' && target.namespace === 'stations' &&
  target.installation === 'lab' && target.generation === 1 ? 'draft' : undefined,
  async target => target.sessionId);
const updates = new EventEmitter();
app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor', '1');
app.on('window-all-closed', () => {});

function tag(data, w, y) {
  let x = (w-384)/2 + 2;
  const key = Buffer.alloc(12);
  for (let i=0; i<96; i++, x+=4) {
    if (data[(y*w+x)*4+1] > 128) key[i>>3] |= 128 >> (i%8);
  }
  return key;
}

class Guest {
  constructor(i) {
    this.i = i;
    this.name = `station-${i}`;
    this.width = 560;
    this.generation = 1;
    this.paints = 0;
    this.discarded = 0;
    this.prior = 0;
    this.profile = session.fromPartition(this.name);
    this.profile.setPermissionCheckHandler(() => false);
    this.profile.setPermissionRequestHandler((_wc,_permission,done) => done(false));
    this.profile.webRequest.onBeforeRequest(({url:request},done) =>
      done({cancel:request.replaceAll('%7E','~') !== url.replaceAll('%7E','~')}));
  }
  async bind() {
    this.link = host.attach({actor:'local',device:'lab',view:this.name,origin:url},
      {place:'laptop',namespace:'stations',installation:'lab',sessionId:this.name,generation:1},1);
    this.writer = this.link.claim();
    const {data,draft} = await this.link.channel.read();
    assert.equal(data, this.name);
    this.draft = draft.text;
    this.revision = draft.revision;
  }
  save(text) {
    this.revision = this.link.channel.save({text,operationId:`edit-${this.writer}-${this.revision}`,
      writer:this.writer, revision:this.revision});
    this.draft = text;
  }
  detach() {
    this.link.park();
    assert.throws(() => this.save(this.draft+'z'), /detached/);
    this.latest = null;
    this.generation++;
  }
  accept(image) {
    this.paints++;
    const {width:w, height:h} = image.getSize();
    if (w !== this.width || h !== 448) return false;
    const pixels = image.toBitmap();
    const key = tag(pixels,w,12);
    if (key[0] !== 0xd0+this.i || key[1] !== this.generation || key[2]*4 !== w ||
        key.reduce((a,b)=>a^b) || !key.equals(tag(pixels,w,436))) return false;
    const serial = key.readUInt16BE(3);
    if (!this.latest || serial > this.latest.serial) {
      this.latest = {pixels,serial,word:key.readUIntBE(5,3)};
      updates.emit('paint');
    }
    return true;
  }
  async open() {
    await this.bind();
    this.prior = 0;
    this.window = new BrowserWindow({width:this.width,height:448,show:false,frame:false,
      webPreferences:{session:this.profile,offscreen:true,sandbox:true,nodeIntegration:false,
        contextIsolation:true,backgroundThrottling:false}});
    const page = this.page = this.window.webContents;
    page.setWindowOpenHandler(() => ({action:'deny'}));
    page.on('will-navigate', e => e.preventDefault());
    page.setFrameRate(60);
    page.on('paint', (_e,_rect,image) => { if (!this.accept(image)) this.discarded++; });
    await page.loadURL(url);
    await page.executeJavaScript(`boot(${this.i},${this.generation},${JSON.stringify(this.draft)})`);
    this.pid = page.getOSProcessId();
  }
  async resize(width) {
    this.width = width;
    this.latest = null;
    this.window.setSize(width,448);
    await this.page.executeJavaScript(`generation=${++this.generation}`);
  }
  async type(key) {
    assert.match(key, /^[a-z]$/);
    for (const type of ['keyDown','char','keyUp']) this.page.sendInputEvent({type,keyCode:key});
    for (let tries=0; ; tries++) {
      const state = await this.page.executeJavaScript('inspect()');
      if (state.draft === this.draft+key && state.events.at(-1)?.[0]==='keyup') {
        assert.deepEqual(state.events.slice(-3), ['keydown','input','keyup'].map(e => [e,key,true]));
        this.save(state.draft);
        return;
      }
      if (tries===100) throw Error(`key not delivered: ${JSON.stringify(state)}`);
      await delay(5);
    }
  }
  async state() {
    const state = await this.page.executeJavaScript('inspect()');
    assert.equal(this.page.getOSProcessId(), this.pid);
    assert.equal(state.draft, this.draft);
    return {...state, painting:this.page.isPainting(), paints:this.paints, discarded:this.discarded};
  }
  async recover() {
    await this.bind();
    await this.page.executeJavaScript(`resume(${this.generation})`);
    this.page.startPainting();
  }
  async crash() {
    const gone = once(this.page,'render-process-gone');
    this.page.forcefullyCrashRenderer();
    const [,info] = await gone;
    this.detach();
    this.window.destroy();
    this.window = this.page = null;
    return info.reason;
  }
  ready() {
    let word = 0;
    for (const c of this.draft) word = word*27 + c.charCodeAt(0)-96;
    return this.latest?.word === word;
  }
}

async function main() {
  await app.whenReady();
  const pair = [new Guest(0),new Guest(1)];
  const [left,right] = pair;
  for await (const line of createInterface({input:process.stdin})) {
    const {op, split, side, key} = JSON.parse(line);
    const reply = {};
    switch (op) {
      case 'open':
        await Promise.all(pair.map(g => g.open()));
        assert(left.pid && right.pid && left.pid !== right.pid);
        reply.electron = process.versions.electron;
        break;
      case 'resize': await Promise.all([left.resize(split),right.resize(1120-split)]); break;
      case 'type': await pair[side].type(key); break;
      case 'park': for (const g of pair) { g.page.stopPainting(); g.detach(); } break;
      case 'suspend': await Promise.all(pair.map(g => g.page.executeJavaScript('suspend()'))); break;
      case 'recover': await Promise.all(pair.map(g => g.recover())); break;
      case 'crash': reply.loss = await left.crash(); break;
      case 'rebind': {
        const old = left.pid;
        await left.open();
        assert(left.pid && left.pid !== old && left.pid !== right.pid);
        break;
      }
      case 'state': break;
      case 'next': break;
      default: throw Error('unknown request');
    }
    const current = pair.filter(g => g.page);
    let changed = [];
    if (op === 'state' || op === 'park' || op === 'suspend') {
      reply.state = await Promise.all(current.map(g => g.state()));
    } else {
      const newer = g => g.latest && g.latest.serial > g.prior;
      const timeout = AbortSignal.timeout(5000);
      while (!current.every(g => g.ready()) || !current.some(newer)) {
        await once(updates,'paint',{signal:timeout});
      }
      changed = current.filter(newer).map(g => {
        g.prior = g.latest.serial;
        return {i:g.i, pixels:g.latest.pixels};
      });
    }
    reply.sides = changed.map(g => g.i);
    process.stdout.write(JSON.stringify(reply)+'\n');
    for (const {pixels} of changed) if (!process.stdout.write(pixels)) await once(process.stdout,'drain');
  }
  for (const g of pair) g.window?.destroy();
  app.quit();
}
main().catch(e => {console.error(e); app.exit(1);});
