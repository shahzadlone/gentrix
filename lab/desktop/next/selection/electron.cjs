const { app, BrowserWindow, Menu } = require('electron');
const { join } = require('node:path');
const { createInterface } = require('node:readline');

app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor', '1');

const commands = new Map([
  ['Home', 'home'], ['End', 'end'], ['ArrowDown', 'down'], ['ArrowUp', 'up'],
  ['PageUp', 'pageup'], ['PageDown', 'pagedown'], ['Enter', 'enter'],
  ['v', 'v'], ['V', 'v'],
  ['a', 'a'], ['s', 's'], ['c', 'c'],
]);

async function run() {
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const win = new BrowserWindow({
    x: 0, y: 0, width: 960, height: 644, frame: false, resizable: false,
    show: false, backgroundColor: '#0c1411',
    webPreferences: {
      preload: join(__dirname, 'preload.cjs'), partition: 'selection',
      sandbox: true, contextIsolation: true, nodeIntegration: false,
      backgroundThrottling: false, devTools: false,
    },
  });
  const page = win.webContents;
  page.setWindowOpenHandler(() => ({ action: 'deny' }));
  page.on('will-frame-navigate', event => event.preventDefault());
  page.session.setPermissionCheckHandler(() => false);
  page.session.setPermissionRequestHandler((_, __, respond) => respond(false));
  page.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown') return;
    const command = commands.get(input.key);
    if (command) {
      event.preventDefault();
      process.stdout.write(command + '\n');
    }
  });
  await win.loadFile(join(__dirname, 'electron.html'));
  win.show();
  win.focus();
  page.focus();
  for await (const line of createInterface({ input: process.stdin })) {
    page.send('viewport', line);
  }
  win.close();
  app.quit();
}

run().catch(error => { console.error(error); app.exit(1); });
