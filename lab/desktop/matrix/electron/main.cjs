const { app, BrowserWindow, Menu } = require('electron');
const { join } = require('node:path');
const { pathToFileURL } = require('node:url');

app.enableSandbox();
app.commandLine.appendSwitch('force-device-scale-factor', '1');

const commands = new Map([
  ['Tab', 'tab'], ['ArrowLeft', 'left'], ['ArrowRight', 'right'],
  ['ArrowUp', 'up'], ['ArrowDown', 'down'], ['F8', 'f8'], ['F9', 'f9'],
  ['Backspace', 'backspace'], ['Enter', 'enter'], [' ', 'space'],
]);

// Only main owns the command stream. No renderer API for injecting keystrokes.
function bridge(page) {
  page.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown') return;
    const key = input.key;
    const command = /^[a-zA-Z1-4]$/.test(key) ? key.toLowerCase() : commands.get(key);
    if (command) {
      event.preventDefault();
      process.stdout.write(command + '\n');
    }
  });
  page.ipc.on('press', (event, x, y) => {
    if (event.senderFrame !== page.mainFrame || !Number.isInteger(x) || !Number.isInteger(y)) return;
    if (x >= 0 && x < 1344 && y >= 0 && y < 900) process.stdout.write(`click ${x} ${y}\n`);
  });
}

// Preserve UTF-8 across partial headers. Once the header is complete, a newline
// can be pixel data: consume exactly the dimensions declared for this frame.
async function present(page) {
  let partial, fields, pixels, copied;
  for await (const chunk of process.stdin) {
    let offset = 0;
    while (offset < chunk.length) {
      if (!fields) {
        const end = chunk.indexOf(10, offset);
        let header = chunk.subarray(offset, end < 0 ? chunk.length : end);
        if (partial) header = Buffer.concat([partial, header]);
        if (end < 0) {
          partial = header;
          break;
        }
        partial = null;
        fields = header.toString('utf8').split('\t');
        offset = end + 1;
        const split = Number(fields[1]);
        const flags = Number(fields[45]);
        if (fields.length !== 46 || !Number.isInteger(split) || split < 432 || split > 688 ||
            !Number.isInteger(flags) || flags < 0 || flags > 3) throw new Error('Invalid workspace header');
        const width = (flags & 1 ? split : 0) + (flags & 2 ? 1120 - split : 0);
        pixels = width ? new Uint8Array(width * 448 * 4) : null;
        copied = 0;
      }
      if (pixels) {
        const count = Math.min(pixels.length - copied, chunk.length - offset);
        chunk.copy(pixels, copied, offset, offset + count);
        copied += count;
        offset += count;
        if (copied < pixels.length) break;
      }
      page.send('frame', fields, pixels?.buffer);
      fields = pixels = null;
    }
  }
}

async function run() {
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const win = new BrowserWindow({
    x: 0, y: 0, width: 1344, height: 900, frame: false, enableLargerThanScreen: true,
    show: false, backgroundColor: '#080e0c',
    webPreferences: {
      preload: join(__dirname, 'preload.cjs'), partition: 'gentrix-matrix',
      sandbox: true, contextIsolation: true, nodeIntegration: false,
      backgroundThrottling: false, devTools: false,
    },
  });
  const page = win.webContents;
  page.setWindowOpenHandler(() => ({ action: 'deny' }));
  page.on('will-frame-navigate', event => event.preventDefault());
  page.session.setPermissionCheckHandler(() => false);
  page.session.setPermissionRequestHandler((_, __, respond) => respond(false));
  const canonical = url => url.replaceAll('%7E', '~');
  const files = new Set(['index.html', 'workspace.css'].map(name =>
    canonical(pathToFileURL(join(__dirname, name)).href)));
  page.session.webRequest.onBeforeRequest(({ url }, respond) => respond({ cancel: !files.has(canonical(url)) }));
  bridge(page);
  await win.loadFile(join(__dirname, 'index.html'));
  win.show();
  win.setBounds({ x: 0, y: 0, width: 1344, height: 900 });
  win.focus();
  page.focus();
  await present(page);
  win.close();
  app.quit();
}

run().catch(error => { console.error(error); app.exit(1); });
