const {app, BrowserWindow, session} = require('electron');
const assert = require('node:assert/strict');
const {once} = require('node:events');
const {readFileSync} = require('node:fs');
const {createServer} = require('node:http');
const {networkInterfaces} = require('node:os');
const {join} = require('node:path');
const {createInterface} = require('node:readline');
const {setTimeout: delay} = require('node:timers/promises');
const {pathToFileURL} = require('node:url');
const {SurfaceHost} = require(join(process.env.GENTRIX_SDK, 'surface.cjs'));
const {Pi, close} = require('./pi.cjs');
const paint = require('../../matrix/paint.cjs');
const sessions = require('../../wide/gents/sessions.json');
const clean = url => url.replaceAll('%7E', '~');
const chat = ['index.html','pane.js','pane.css'].map(name => clean(pathToFileURL(join(process.env.GENTRIX_CHAT,name)).href));
const kinds = ['gents','review','coop','blue','gold','roam'];
const html = readFileSync(join(__dirname,'notes.html'));
const server = createServer((req,res) => {
  if (req.method !== 'GET' || !['/edit','/preview'].includes(req.url)) return res.writeHead(404).end();
  res.writeHead(200,{'Content-Type':'text/html; charset=utf-8', 'Cache-Control':'no-store',
    'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'"});
  res.end(html);
});
let origin;
app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor','1');
app.on('window-all-closed', () => {});

async function wait(check, label) {
  const end = Date.now()+16000;
  do {
    const value = await check();
    if (value) return value;
    await delay(10);
  } while (Date.now()<end);
  throw Error('did not settle: '+label);
}

// Only observations and focus positioning here. User edits are delivered through
// Chromium input; links and controls receive native pointer events, not DOM calls.
const observe = `(() => {
  const point = element => {
    if (!element) return;
    const box = element.getBoundingClientRect();
    return [Math.floor(box.x + box.width/2), Math.floor(box.y + box.height/2)];
  };
  const field = document.querySelector('textarea');
  const nav = document.querySelector('nav [aria-pressed=true]');
  const chat = document.querySelector('.chat-main');
  return {width:innerWidth, height:innerHeight, draft:field?.value ?? document.querySelector('article')?.textContent,
    focus:!!field && document.activeElement === field, title:nav?.textContent,
    prompt:chat?.innerText, button:point(document.querySelector('button')), link:point(document.querySelector('a')),
    field:point(field), review:document.querySelector('output')?.textContent,
    path:location.protocol==='http:'?location.pathname:undefined,
    cookie: location.protocol==='http:'?document.cookie:undefined,
    stored: location.protocol==='http:'?localStorage.note:undefined};
})()`;
let serial=0;
class Pane {
  constructor(name) {
    this.name = name;
    this.profile = session.fromPartition('trial-'+ ++serial);
    this.profile.setPermissionCheckHandler(()=>false);
    this.profile.setPermissionRequestHandler((_wc,_kind,done)=>done(false));
    this.profile.on('will-download',event=>event.preventDefault());
    this.gents = ['gents','review'].includes(name);
    this.index = Number(name==='review');
    this.id = 'fixture-'+this.index;
    this.coop = name==='coop';
    this.url = this.gents ? chat[0] : origin+'/edit';
    this.draft = '';
    if (name==='roam') this.pi = new Pi();
    else this.profile.webRequest.onBeforeRequest(({url},done)=>done({cancel:this.gents ?
      !chat.includes(clean(url)) : ![origin+'/edit',origin+'/preview'].includes(url)}));
    if (this.gents || this.coop) {
      this.sdk = new SurfaceHost((view, resource) =>
        this.writable && view.actor==='tester' && view.device==='lab' && view.view===name && view.origin===this.url &&
        resource.place==='private' && resource.installation==='demo' && resource.namespace===name &&
        resource.sessionId===this.id && resource.generation===1 ? 'draft' : undefined,
        async () => this.gents ? sessions[this.index] : 'board');
    }
  }
  async attach() {
    this.writable = true;
    this.lease = ++serial;
    if (!this.sdk) return;
    this.attachment = this.sdk.attach({actor:'tester',device:'lab',view:this.name,origin:this.url},
      {place:'private',installation:'demo',namespace:this.name,sessionId:this.id,generation:1},1);
    this.writer = this.attachment.claim();
    const {draft} = await this.attachment.channel.read();
    assert.equal(draft.text,this.draft);
    this.revision = draft.revision;
  }
  revoke() {
    this.writable=false;
    if (this.attachment) {
      this.sdk.revoke('tester');
      assert.throws(()=>this.save(this.draft+'x'),/detached/);
      this.attachment=undefined;
    }
  }
  save(text) {
    this.revision = this.attachment.channel.save({writer:this.writer,revision:this.revision,
      operationId:`edit-${this.lease}-${this.revision}`,text});
    this.draft=text;
  }
  async open(width) {
    this.width=width;
    await this.attach();
    const options = this.pi ? {preload:join(__dirname,'pi-preload.cjs')} : this.sdk ? {
      preload:join(__dirname,'../../matrix/preload.cjs'), additionalArguments:['--fixture='+this.index]} : {};
    this.win = new BrowserWindow({width,height:448,frame:false,show:false,webPreferences:{...options,
      session:this.profile,offscreen:true,sandbox:true,nodeIntegration:false,contextIsolation:true,
      backgroundThrottling:false,spellcheck:false}});
    const page = this.page = this.win.webContents;
    page.setWindowOpenHandler(()=>({action:'deny'}));
    page.on('will-navigate',(e,url)=>{
      if (this.sdk || this.pi || ![origin+'/edit',origin+'/preview'].includes(url)) e.preventDefault();
    });
    if (this.pi) {
      await this.pi.connect(page,this.profile,wait);
      await this.pi.inset(16);
      return;
    }
    if (this.sdk) {
      const current = event => event.senderFrame===page.mainFrame && clean(page.getURL())===this.url;
      page.ipc.handle('draft:open',event=>current(event) && this.writable ? {[this.id]:this.draft} : {});
      page.ipc.on('draft:change',(event,id,text)=> {
        if (current(event) && this.writable && id===this.id && typeof text==='string') this.save(text);
      });
    }
    await page.loadURL(this.url);
    await this.inspect(this.draft);
    if (this.url!==origin+'/preview') await this.focus();
  }
  async focus() {
    await this.page.executeJavaScript(`(() => {const field=document.querySelector('textarea');
      field.focus({preventScroll:true}); field.setSelectionRange(field.value.length,field.value.length)})()`);
  }
  async inspect(expected) {
    if (this.pi) return this.pi.state();
    return wait(async () => {
      const state=await this.page.executeJavaScript(observe);
      if (state.width!==this.width || state.height!==448 || state.draft!==expected) return;
      if (this.gents && (state.title!==sessions[this.index][0] || !state.prompt?.includes(sessions[this.index][1]))) return;
      if (this.sdk && this.draft!==expected) return;
      if (!this.sdk && ((state.stored??'')!==expected || state.cookie!==(expected ? 'note='+encodeURIComponent(expected) : '') ||
          state.path!==this.url.slice(origin.length))) return;
      const {draft,focus,button,link,field,path,review}=state;
      return {draft,focus,button,link,field,path,review,revision:this.revision};
    },this.name+' DOM and checkpoint');
  }
  async resize(width) {
    this.width=width;
    this.win.setSize(width,448);
    await wait(()=>this.page.executeJavaScript(`innerWidth===${width} && innerHeight===448`),'guest width');
    if (this.pi) await this.pi.inset(width<560 ? 28 : 16);
  }
  async key(key) {
    if (this.pi) return this.pi.key(key);
    if (key==='enter' && !this.gents) {
      const selector=this.coop ? 'button' : 'a';
      assert(await this.page.executeJavaScript(`(() => {
        const control=document.querySelector('${selector}');
        control.focus(); return document.activeElement===control;
      })()`));
      return this.activate(()=>{
        this.page.sendInputEvent({type:'keyDown', keyCode:'Enter'});
        this.page.sendInputEvent({type:'char', keyCode:'\r'});
        this.page.sendInputEvent({type:'keyUp', keyCode:'Enter'});
      });
    }
    assert(/^[a-z ]$/.test(key));
    const expected=this.draft+key;
    if (!(await this.inspect(this.draft)).focus) await this.focus();
    await this.page.insertText(key);
    await this.inspect(expected);
    this.draft=expected;
  }
  async click(x,y) {
    assert(!this.pi && Number.isInteger(x) && Number.isInteger(y) && x>=0 && x<this.width && y>=0 && y<448);
    return this.activate(()=>{
      for (const type of ['mouseMove','mouseDown','mouseUp']) {
        this.page.sendInputEvent({type, x,y,button:'left',clickCount:1});
      }
    });
  }
  async activate(send) {
    const next = this.sdk ? null : once(this.page,'did-finish-load',{signal:AbortSignal.timeout(5000)});
    send();
    if (next) {
      await next;
      this.url=this.page.getURL();
      await this.inspect(this.draft);
    } else if (this.coop) {
      await wait(()=>this.page.executeJavaScript(`document.querySelector('output').textContent==='Reviewed'`),'review button');
    }
  }
  async dispose(crash=false) {
    if (!this.win) return;
    this.revoke();
    if (this.pi) this.pi.bridge.leave();
    if (crash) {
      const gone=once(this.page,'render-process-gone');
      this.page.forcefullyCrashRenderer();
      await gone;
    }
    this.win.destroy();
    this.win=null;
    this.last=null;
  }
  async capture(changed, info) {
    // Even a post-RAF invalidation can hand back the previous texture. An
    // acknowledged edit cannot be visible in byte-identical pixels. Hold it
    // here, never upload it to the native workspace or repeat the input.
    const image=await wait(async ()=>{
      const next=await paint(this.page,this.width);
      if (changed && this.last?.equals(next)) {
        info.stale++;
        return;
      }
      return next;
    },'changed guest pixels');
    this.last=image;
    return image;
  }
  async frame() {
    const content=await this.inspect(this.draft);
    return {name:this.name,lease:this.lease,writable:this.writable,pid:this.page.getOSProcessId(),...content};
  }
}

const pool = new Map();
let pair=[];
async function handle(request) {
  const {op,names,side,split,lease}=request;
  const pane = pair[side];
  const info = {electron:process.versions.electron,stale:0};
  let images = [0,1];
  if (op==='show' || op==='resize') assert(Number.isInteger(split) && split>=432 && split<=688);
  if (op==='show' || op==='park' || op==='reset') {
    await Promise.all(pair.map(p=>p.dispose()));
    if (op==='reset') {pool.clear(); pair=[];}
    if (op==='show') {
      assert(names.length===2 && names[0]!==names[1] && names.every(n=>kinds.includes(n)));
      pair = names.map(name=>{
        if (!pool.has(name)) pool.set(name,new Pane(name));
        return pool.get(name);
      });
    } else images=[];
  }
  if (op==='show' || op==='recover') {
    await Promise.all(pair.map((p,i)=>p.open(split ? (i ? 1120-split : split) : p.width)));
  } else if (op==='resize') {
    await Promise.all(pair.map((p,i)=>p.resize(i ? 1120-split : split)));
  } else if (pane) {
    images=[side];
    if (op==='crash') {
      const old=pane.page.getOSProcessId();
      await pane.dispose(true);
      await pane.open(pane.width);
      assert.notEqual(pane.page.getOSProcessId(),old);
    } else if (op==='revoke') pane.revoke();
    else if (op==='grant') {
      // Don't let IPC queued by an old page arrive on the new writer.
      assert(!pane.writable);
      await pane.dispose();
      await pane.open(pane.width);
    }
    else if (!pane.win || !pane.writable || (lease!=null && lease!==pane.lease)) {
      info.denied = !pane.win ? 'parked' : (!pane.writable ? 'revoked' : 'stale');
      images=[];
    } else if (op==='key') await pane.key(request.key);
    else if (op==='click') await pane.click(request.x,request.y);
    else throw Error('unknown input');
  }
  const state = await Promise.all([0,1].map(i=>pair[i]?.win ? pair[i].frame() : null));
  if (state[0] && state[1]) assert.notEqual(state[0].pid,state[1].pid);
  const pixels = await Promise.all(images.map(i=>pair[i].capture(op==='key' || op==='click',info)));
  process.stdout.write(JSON.stringify({info,state,images})+'\n');
  for (const image of pixels) if (!process.stdout.write(image)) await once(process.stdout,'drain');
}

async function main() {
  assert(Object.values(networkInterfaces()).flat().every(a=>a.internal),'isolated loopback required');
  await app.whenReady();
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  origin='http://127.0.0.1:'+server.address().port;
  for await (const line of createInterface({input:process.stdin})) await handle(JSON.parse(line));
  await Promise.all(pair.map(p=>p.dispose()));
  server.close();
  await close();
  app.quit();
}
main().catch(error=>{ console.error(error); app.exit(1); });
