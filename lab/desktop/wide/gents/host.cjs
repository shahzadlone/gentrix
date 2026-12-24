// Private X11 lab. Only the bundled, offline component may load.
const { app, BrowserWindow, WebContentsView, Menu, session } = require('electron');
const { createInterface } = require('node:readline');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');

app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor', '1');
async function open() {
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const profile = session.fromPartition('gentrix-component-lab');
  profile.setPermissionCheckHandler(() => false);
  profile.setPermissionRequestHandler((_page, _permission, respond) => respond(false));
  const root = process.env.GENTRIX_CHAT;
  // Chromium serializes unreserved tildes differently from Node's pathToFileURL.
  const canonical = url => url.replaceAll('%7E', '~');
  const files = new Set(['index.html', 'pane.css', 'pane.js'].map(file => canonical(pathToFileURL(join(root, file)).href)));
  profile.webRequest.onBeforeRequest(({ url }, respond) => respond({ cancel: !files.has(canonical(url)) }));
  const win = new BrowserWindow({
    x: 960, y: 0, width: 384, height: 644, frame: false, show: false,
    backgroundColor: '#0c1411', webPreferences: { sandbox: true, nodeIntegration: false },
  });
  const retain = process.env.GENTRIX_DRAFT_HOST === '1';
  const pane = new WebContentsView({webPreferences: {
    sandbox: true, contextIsolation: true, nodeIntegration: false, session: profile,
    ...(retain ? {preload: join(__dirname, 'preload.cjs')} : {}),
  }});
  win.contentView.addChildView(pane);
  const page = pane.webContents;
  page.setWindowOpenHandler(() => ({ action: 'deny' }));
  page.on('will-navigate', event => event.preventDefault());
  if (retain) {
    // Device-private memory, not a session message, shell command or disk backup.
    const drafts = new Map();
    const documentURL = canonical(pathToFileURL(join(root,'index.html')).href);
    const live = event => event.senderFrame === page.mainFrame &&
      canonical(page.mainFrame.url) === documentURL;
    page.ipc.handle('draft:open', event => live(event) ? Object.fromEntries(drafts) : {});
    page.ipc.on('draft:change', (event, id, text) => {
      if (live(event) && (id === 'fixture-0' || id === 'fixture-1') &&
          typeof text === 'string' && Buffer.byteLength(text) <= 8192) {
        drafts.set(id, text);
      }
    });
  }
  page.on('page-title-updated', (_, title) => {
    const m = /^Gentrix · (Ridgeline|Review) · (read|edit) · (\d+) · (\d+)$/.exec(title);
    if (m) console.log('state', ...m.slice(1));
  });
  page.on('render-process-gone', (_, event) => console.log('gone', event.reason));
  function layout(width) {
    win.setBounds({x:1344-width, y:0, width, height:644});
    pane.setBounds({x:0, y:0, width, height:644});
  }
  layout(384);
  await page.loadFile(join(root, 'index.html'));
  win.show();
  page.focus();
  console.log('ready');
  for await (const line of createInterface({input:process.stdin})) {
    if (line === 'park') win.hide();
    else if (line === 'recover') {win.show();page.focus()}
    else if (line === 'lost') {
      console.log('ack', line);
      page.forcefullyCrashRenderer();
      continue;
    }
    else if (line === 'restart') {await page.loadFile(join(root, 'index.html'));page.focus()}
    else if (line === 'focus') {win.focus();page.focus()}
    else if (/^width (384|504|624)$/.test(line)) layout(Number(line.split(' ')[1]));
    else throw new Error('unsupported host action');
    console.log('ack', line);
  }
  page.close();
  win.close();
  app.quit();
}
open().catch(error => {console.error(error);app.exit(1)});
