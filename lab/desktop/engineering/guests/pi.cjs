// The production page disallows framing. Use the app transport in a dedicated
// WebContents instead of weakening its CSP or running a page inside our own DOM.
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const {join} = require('node:path');
const assert = require('node:assert/strict');
const {Roam} = require(join(process.env.GENTRIX_SDK, 'roam.js'));

let child, replies;
async function identity() {
  if (!child) {
    const root = process.env.GUEST_RUNTIME;
    const path = '/runtime/node_modules/.bin:/usr/bin';
    child = spawn('bwrap', ['--die-with-parent', '--unshare-pid', '--clearenv',
      '--setenv','HOME','/tmp', '--setenv','PATH',path, '--ro-bind','/usr','/usr',
      '--symlink','usr/lib','/lib', '--symlink','usr/lib','/lib64', '--dev','/dev',
      '--proc','/proc','--tmpfs','/tmp', '--ro-bind',join(root,'passwd'),'/etc/passwd',
      '--ro-bind',join(root,'node_modules'),'/runtime/node_modules',
      '--ro-bind',join(__dirname,'pi.mjs'),'/runtime/pi.mjs', '--chdir','/runtime',
      '/runtime/node_modules/.bin/node','pi.mjs'], {stdio:['pipe','pipe','inherit']});
    replies = createInterface({input:child.stdout})[Symbol.asyncIterator]();
  }
  child.stdin.write('new\n');
  const response = await replies.next();
  if (response.done) throw Error('Pi test server stopped');
  return JSON.parse(response.value);
}

class Pi {
  async connect(page, profile, wait) {
    this.bridge = new Roam();
    this.page = page;
    this.wait = wait;
    if (!this.origin) {
      const {origin, path, storage, value} = await identity();
      this.origin = origin;
      this.path = path;
      this.route = path;
      const ws = origin.replace('http:', 'ws:');
      profile.webRequest.onBeforeRequest(({url}, done) => {
        done({cancel: ![origin,ws].includes(new URL(url).origin)});
      });
      // Official openPage setup. One disposable in-memory partition; the value
      // stays inside this namespace, not in a command, trace, URL or profile.
      await page.loadURL(origin + '/_pi-roam/signed-in');
      await page.executeJavaScript(`localStorage.setItem(${JSON.stringify(storage)},${JSON.stringify(value)})`);
    }
    page.ipc.on('pi:message', (event, message) => {
      if (event.senderFrame !== page.mainFrame || !page.getURL().startsWith(this.origin+'/w/')) return;
      const reply = this.bridge.take(message);
      if (reply) void this.send(reply);
    });
    await page.loadURL(this.origin + this.route);
    await this.settle();
  }
  async send(msg) {
    assert(msg);
    await this.page.executeJavaScript(`window.dispatchEvent(new CustomEvent('pi-host',{detail:${JSON.stringify(msg)}}))`);
  }
  async settle() {
    await this.wait(async () => !this.bridge.covered && this.bridge.route === this.route &&
      this.page.getURL() === this.origin + this.route &&
      await this.page.executeJavaScript(`document.body.innerText.length>20 &&
        !!document.querySelector('[data-me]') === ${this.route !== this.path}`), 'Pi page and route');
  }
  async inset(top) {
    const hello = this.bridge.inset(top, true);
    assert(this.bridge.covered);
    await this.send(hello);
    await this.settle();
    this.top = top;
    assert.equal(await this.page.executeJavaScript(`document.documentElement.style.getPropertyValue('--safe-area-inset-top')`), top+'px');
  }
  async key(key) {
    if (key === 'enter') this.route = this.path + '?tab=1&modal=pi.chrome.me';
    else if (key === 'backspace') this.route = this.path;
    else throw Error('unsupported Pi input');
    // Both are route commands. Browser Back can leave the Pi application and
    // traverse to the bootstrap document, so do not use it as a close command.
    await this.send(this.bridge.navigate(this.route));
    await this.settle();
    // The application publishes a route before the sheet's opening transition.
    // Wait for layout and the real finite transitions, not a fixed delay or a
    // single acknowledgement that can still leave the previous image visible.
    await this.wait(()=>this.page.executeJavaScript(`new Promise(resolve=>
      requestAnimationFrame(()=>requestAnimationFrame(()=>{
        const moving=document.getAnimations().some(a=>a.playState==='running' &&
          Number.isFinite(a.effect?.getComputedTiming().endTime));
        const sheet=document.querySelector('[data-me]');
        resolve(!moving && (!sheet || sheet.checkVisibility({opacityProperty:true})));
      })))`),'Pi motion');
  }
  state() {
    assert(!this.bridge.covered && this.bridge.route === this.route);
    return {route:this.route.replace(this.path,'/settings'), inset:this.top};
  }
}

async function close() {
  if (!child) return;
  const gone = once(child,'exit');
  child.stdin.end();
  const [code] = await gone;
  assert.equal(code,0);
}
module.exports = {Pi, close};
