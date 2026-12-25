const { app, BrowserWindow, Menu } = require('electron');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');

app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor', '1');
app.commandLine.appendSwitch('disable-background-networking');

async function run() {
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const win = new BrowserWindow({
    x: 0, y: 0, width: 840, height: 420, resizable: false, frame: false,
    show: false, backgroundColor: '#070d10',
    webPreferences: {
      preload: join(__dirname, 'preload.cjs'), partition: 'gentrix-source',
      sandbox: true, contextIsolation: true, nodeIntegration: false, devTools: false,
      additionalArguments: process.env.GENTRIX_REDUCE === '1' ? ['--gentrix-reduce'] : [],
    },
  });
  const page = win.webContents;
  page.setWindowOpenHandler(() => ({ action: 'deny' }));
  page.on('will-frame-navigate', event => event.preventDefault());
  page.session.setPermissionCheckHandler(() => false);
  page.session.setPermissionRequestHandler((_, __, respond) => respond(false));

  // Chromium and Node serialize unreserved tildes differently.
  const canonical = url => url.replaceAll('%7E', '~');
  const local = name => canonical(pathToFileURL(join(__dirname, name)).href);
  const documentURL = local('index.html');
  const files = new Set([documentURL, local('source.css')]);
  page.session.webRequest.onBeforeRequest(({ url }, respond) => respond({ cancel: !files.has(canonical(url)) }));
  page.ipc.on('edit', (event, value) => {
    if (event.senderFrame === page.mainFrame && canonical(page.mainFrame.url) === documentURL &&
        typeof value === 'string' && value.length <= 32767 && !/[\r\n]/.test(value)) {
      process.stdout.write(`EDIT:${value}\n`);
    }
  });

  await win.loadFile(join(__dirname, 'index.html'));
  win.show();
  win.focus();
  page.focus();
}

run().catch(error => { console.error(error); app.exit(1); });
