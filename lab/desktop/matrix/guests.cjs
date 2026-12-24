// No native child windows: each guest produces its own image for an exact pane.
const { app, BrowserWindow, session } = require('electron');
const { once } = require('node:events');
const { createInterface } = require('node:readline');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { setTimeout: delay } = require('node:timers/promises');
const assert = require('node:assert/strict');
const sessions = require('../wide/gents/sessions.json');
const RoamGuest = require('./roam-guest.cjs');
const { SurfaceHost } = require(join(process.env.GENTRIX_SDK, 'surface.cjs'));
const host = new SurfaceHost(
  (view, resource) => view.actor === 'local' && view.device === 'lab' && view.origin === files[0]
    && view.view === resource.sessionId && /^fixture-[01]$/.test(view.view) && resource.place === 'laptop'
    && resource.namespace === 'gents' && resource.installation === 'lab' && resource.generation === 1
    ? 'draft' : undefined,
  async resource => sessions[Number(resource.sessionId.slice(-1))],
);
const root = process.env.GENTRIX_CHAT;
const canonical = url => url.replaceAll('%7E', '~');
const files = ['index.html', 'pane.css', 'pane.js'].map(name => canonical(pathToFileURL(join(root,name)).href));
app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor','1');
app.on('window-all-closed', () => {});

class Guest {
  constructor(index) {
    this.index = index;
    this.key = `fixture-${index}`;
    this.profile = session.fromPartition(`guest-${index}`);
    this.profile.setPermissionCheckHandler(() => false);
    this.profile.setPermissionRequestHandler((_wc,_permission,done) => done(false));
    this.profile.webRequest.onBeforeRequest(({url},done) => done({cancel:!files.includes(canonical(url))}));
  }
  save(text) {
    const operationId = `edit-${this.writer}-${this.revision}`;
    this.revision = this.attachment.channel.save({operationId, writer:this.writer, revision:this.revision, text});
    this.draft = text;
  }
  async attach(draft) {
    this.attachment = host.attach(
      {actor:'local',device:'lab',view:this.key,origin:files[0]},
      {place:'laptop',namespace:'gents',installation:'lab',sessionId:this.key,generation:1},1);
    this.writer = this.attachment.claim();
    const saved = await this.attachment.channel.read();
    assert.deepEqual(saved.data,sessions[this.index]);
    this.revision = saved.draft.revision;
    if (!this.revision) this.save(draft);
    else {
      assert.equal(saved.draft.text,draft);
      this.draft=saved.draft.text;
    }
  }
  park() {
    this.attachment.park();
    assert.throws(()=>this.save(this.draft+'z'),/detached/);
  }
  async open(width, draft) {
    await this.attach(draft);
    this.window = new BrowserWindow({width,height:448,frame:false,show:false,webPreferences:{
      preload:join(__dirname,'preload.cjs'), session:this.profile, additionalArguments:[`--fixture=${this.index}`],
      offscreen:true, sandbox:true, nodeIntegration:false, contextIsolation:true, backgroundThrottling:false,
    }});
    const page = this.window.webContents;
    page.setWindowOpenHandler(() => ({action:'deny'}));
    page.on('will-navigate', e => e.preventDefault());
    const current = event => event.senderFrame === page.mainFrame && canonical(page.mainFrame.url) === files[0];
    page.ipc.handle('draft:open', event => current(event) ? {[this.key]:this.draft} : {});
    page.ipc.on('draft:change',(event,id,text) => {
      if (current(event) && id === this.key && typeof text === 'string') this.save(text);
    });
    await page.loadURL(files[0]);
    await this.ready(width, draft);
  }
  async ready(width, expected) {
    const page = this.window.webContents;
    const until = Date.now()+6500;
    let state;
    do {
      state = await page.executeJavaScript(`(() => {
        const field = document.querySelector('textarea');
        if (!field) return null;
        field.focus({preventScroll:true});
        field.setSelectionRange(field.value.length,field.value.length);
        return [innerWidth, innerHeight, document.querySelector('nav [aria-pressed=true]')?.textContent, field.value,
          document.querySelector('.chat-main').innerText.includes(${JSON.stringify(sessions[this.index][1])})];
      })()`);
      if (state && state[0]===width && state[1]===448 && state[2]===sessions[this.index][0] && state[3]===expected && state[4] && this.draft===expected) return;
      await delay(8);
    } while(Date.now()<until);
    throw Error(`renderer ${this.index} not ready at ${width}: ${JSON.stringify(state)}`);
  }
  async draw({width,initial,key,crash}) {
    assert(Number.isInteger(width) && width>=432 && width<=688);
    if (crash) {
      const page = this.window.webContents;
      const gone = once(page,'render-process-gone');
      page.forcefullyCrashRenderer();
      await gone;
      this.park();
      this.window.destroy();
      this.window = null;
    }
    if (!this.window) await this.open(width,crash ? this.draft : initial);
    const page = this.window.webContents;
    if (this.window.getBounds().width!==width) {
      this.window.setSize(width,448);
      await this.ready(width,this.draft);
    }
    if (key) {
      assert(/^[a-z ]$/.test(key));
      const expected = this.draft + key;
      await page.insertText(key);
      await this.ready(width,expected);
    }
    const image = await require('./paint.cjs')(page,width);
    return {draft:this.draft, pid:page.getOSProcessId(), image};
  }
}

async function run() {
  await app.whenReady();
  const pair = [new Guest(0),new Guest(1),new RoamGuest()];
  for await (const line of createInterface({input:process.stdin})) {
    const request = JSON.parse(line);
    if (request==='park' || request==='recover') {
      for (const guest of pair.slice(0,2)) {
        if (request==='park') guest.park();
        else await guest.attach(guest.draft);
      }
      process.stdout.write('done\n');
      continue;
    }
    if (request==='unmount') {
      await pair[2].close();
      process.stdout.write('closed\n');
      continue;
    }
    const results = await Promise.all(request.map(({index,...args})=>pair[index].draw(args)));
    process.stdout.write(JSON.stringify(results.map(r=>({draft:r.draft,route:r.route,pid:r.pid,bytes:r.image.length})))+'\n');
    for (const r of results) if (!process.stdout.write(r.image)) await once(process.stdout,'drain');
  }
  await pair[2].close();
  for(const guest of pair.slice(0,2)) {
    guest.attachment?.park();
    guest.window?.destroy();
  }
  app.quit();
}
run().catch(e=>{console.error(e);app.exit(1)});
