// A replacement for the volatile two-pane broker in the follow-up only. Keep
// the upstream Gents components, matrix preload, paint helper and Live wire.
const {app, BrowserWindow, session} = require('electron');
const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const {once} = require('node:events');
const fs = require('node:fs');
const {networkInterfaces} = require('node:os');
const {join} = require('node:path');
const {createInterface} = require('node:readline');
const {setTimeout: delay} = require('node:timers/promises');
const {pathToFileURL} = require('node:url');
const paint = require('../../matrix/paint.cjs');
const sessions = require('../../wide/gents/sessions.json');

const root = process.env.HOME;
const epoch = randomUUID();
const clean = url => url.replaceAll('%7E', '~');
const files = ['index.html', 'pane.js', 'pane.css'].map(name =>
  clean(pathToFileURL(join(process.env.GENTRIX_CHAT, name)).href));
const panes = [];
app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor', '1');
app.on('window-all-closed', () => {});

function checkpoint(pane) {
  // The save acknowledgement is after the file AND its directory have synced.
  // No pending keystrokes, window identifiers or writer grants in this format.
  const value = {id: pane.id, revision: pane.saved.revision + 1, text: pane.draft};
  const tmp = pane.path + '.new';
  const file = fs.openSync(tmp, 'w', 0o600);
  try {
    fs.writeFileSync(file, JSON.stringify(value));
    fs.fsyncSync(file);
  } finally { fs.closeSync(file); }
  fs.renameSync(tmp, pane.path);
  const directory = fs.openSync(root, 'r');
  try { fs.fsyncSync(directory); } finally { fs.closeSync(directory); }
  pane.saved = value;
}

async function settle(pane, expected) {
  const end = Date.now() + 10000;
  do {
    const observed = await pane.page.executeJavaScript(`({
      title: document.querySelector('nav [aria-pressed=true]')?.textContent,
      draft: document.querySelector('textarea')?.value,
      transcript: document.querySelector('.chat-main')?.innerText
    })`);
    if (observed.title === sessions[pane.side][0] && observed.transcript?.includes(sessions[pane.side][1]) &&
        observed.draft === expected && pane.draft === expected) return;
    await delay(10);
  } while (Date.now() < end);
  throw Error('composer and broker did not converge');
}

async function open(side) {
  const id = 'fixture-' + side;
  const path = join(root, id + '.json');
  const saved = fs.existsSync(path) ? JSON.parse(fs.readFileSync(path, 'utf8')) : {id, revision: 0, text: ''};
  assert.equal(saved.id, id);
  const profile = session.fromPartition('scratch-' + side);
  profile.setPermissionCheckHandler(() => false);
  profile.setPermissionRequestHandler((_web, _kind, answer) => answer(false));
  profile.webRequest.onBeforeRequest(({url}, done) => done({cancel: !files.includes(clean(url))}));
  const win = new BrowserWindow({width: 560, height: 448, frame: false, show: false,
    webPreferences: {session: profile, preload: join(__dirname, '../../matrix/preload.cjs'),
      additionalArguments: ['--fixture=' + side], offscreen: true, sandbox: true, spellcheck: false,
      nodeIntegration: false, contextIsolation: true, backgroundThrottling: false}});
  const page = win.webContents;
  const pane = {id, side, path, saved, draft: saved.text, lease: null, win, page};
  page.setWindowOpenHandler(() => ({action: 'deny'}));
  page.on('will-navigate', event => event.preventDefault());
  const current = event => event.senderFrame === page.mainFrame && clean(page.getURL()) === files[0];
  page.ipc.handle('draft:open', event => current(event) ? {[id]: saved.text} : {});
  page.ipc.on('draft:change', (event, key, text) => {
    if (current(event) && pane.lease && key === id && typeof text === 'string') pane.draft = text;
  });
  await page.loadURL(files[0]);
  await settle(pane, saved.text);
  return pane;
}

async function handle(req) {
  const info = {epoch};
  let images = [];
  const pane = panes[req.side];
  if (req.op === 'show') {
    assert.equal(panes.length, 0);
    assert.deepEqual(req.names, ['gents', 'review']);
    panes.push(...await Promise.all([open(0), open(1)]));
    images = [0, 1];
  } else if (req.op === 'resize') {
    assert.equal(req.split, 560);
    images = [0, 1];
  } else if (req.op === 'grant') {
    if (req.epoch !== epoch) info.denied = 'generation';
    else {
      assert.equal(pane.lease, null);
      pane.lease = randomUUID();
    }
  } else {
    assert.equal(req.op, 'key');
    if (!pane.lease) info.denied = 'ungranted';
    else if (req.lease !== pane.lease) info.denied = 'stale';
    else if (req.key === 'enter') checkpoint(pane);
    else {
      assert.match(req.key, /^[a-z]$/);
      const expected = pane.draft + req.key;
      await pane.page.executeJavaScript(`(() => { const field = document.querySelector('textarea');
        field.focus({preventScroll:true}); field.setSelectionRange(field.value.length, field.value.length); })()`);
      await pane.page.insertText(req.key);
      await settle(pane, expected);
      images = [req.side];
    }
  }
  const state = await Promise.all(panes.map(async p => {
    await settle(p, p.draft);
    return {draft: p.draft, revision: p.saved.revision, dirty: p.draft !== p.saved.text,
            lease: p.lease, writable: !!p.lease, pid: p.page.getOSProcessId()};
  }));
  assert.notEqual(state[0].pid, state[1].pid);
  const textures = await Promise.all(images.map(async i => {
    const p = panes[i];
    const deadline = Date.now() + 6000;
    do {
      const image = await paint(p.page, 560);
      if (req.op !== 'key' || !p.last.equals(image)) return p.last = image;
    } while (Date.now() < deadline);
    throw Error('unchanged composer image');
  }));
  process.stdout.write(JSON.stringify({state, images, info}) + '\n');
  for (const image of textures) if (!process.stdout.write(image)) await once(process.stdout, 'drain');
}

async function main() {
  assert(Object.values(networkInterfaces()).flat().every(item => item.internal));
  await app.whenReady();
  for await (const line of createInterface({input: process.stdin})) await handle(JSON.parse(line));
  for (const pane of panes) pane.win.destroy();
  app.quit();
}
main().catch(error => {console.error(error); app.exit(1);});
