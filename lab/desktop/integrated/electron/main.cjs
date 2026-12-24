// Launch with Electron, not Node. Only the local shell gets a preload.
const { app, BaseWindow, Menu, WebContentsView, session } = require('electron');
const { join } = require('node:path');
const { createInterface } = require('node:readline');

const { TRIAL_DIR, TRIAL_URL } = process.env;
app.setPath('userData', TRIAL_DIR);
app.enableSandbox();

async function run() {
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const bounds = { x: 0, y: 0, width: 1344, height: 900 };
  const win = new BaseWindow({ ...bounds, frame: false,
    backgroundColor: '#090e0b', title: 'Gentrix · Studio' });
  // On bare X11 the initial window can be capped at 1280px.
  win.setBounds(bounds);
  function attach(preferences) {
    const view = new WebContentsView({ webPreferences: {
      ...preferences, contextIsolation: true, nodeIntegration: false, sandbox: true,
      // On bare X11 Chromium can throttle visible siblings before their first frame.
      backgroundThrottling: false,
    }});
    const page = view.webContents;
    page.setWindowOpenHandler(() => ({ action: 'deny' }));
    for (const name of ['will-frame-navigate', 'will-redirect', 'content-bounds-updated']) {
      page.on(name, event => event.preventDefault());
    }
    page.on('render-process-gone', (_, details) => console.error(page.getURL(), details.reason));
    view.setBackgroundColor('#090e0b');
    win.contentView.addChildView(view);
    return view;
  }

  const shell = attach({
    preload: join(__dirname, 'preload.cjs'),
    additionalArguments: process.env.TRIAL_IME_OWNER ? [`--trial-ime=${process.env.TRIAL_IME_OWNER}`] : [],
  });
  shell.setBounds(bounds);
  const host = shell.webContents;
  const names = ['work', 'review'];
  const guests = names.map(name => {
    const profile = session.fromPath(join(TRIAL_DIR, name));
    profile.setPermissionCheckHandler(() => false);
    profile.setPermissionRequestHandler((_, __, respond) => respond(false));
    profile.on('will-download', event => event.preventDefault());
    return attach({ session: profile });
  });

  let left = 550, parked = false, selected = 0;
  function layout() {
    guests[0].setBounds({ x: 240, y: 66, width: left, height: 480 });
    guests[1].setBounds({ x: 240 + left, y: 66, width: 1100 - left, height: 480 });
  }
  layout();
  function resize(width, final) {
    const next = Math.max(300, Math.min(800, Math.round(width)));
    if (next !== left) {
      left = next;
      layout();
      host.send('split', left);
    } else if (!final) return;
    console.log('event split', left);
  }

  // Native pre-dispatch hit testing keeps both browser viewports full-size. The
  // mouse may be delivered to either guest or the shell as the boundary moves.
  let grab = null;
  for (const view of [shell, ...guests]) {
    view.webContents.on('before-mouse-event', (event, mouse) => {
      if (parked) return;
      if (grab === null) {
        if (mouse.type !== 'mouseDown' || mouse.button !== 'left') return;
        const { x, y } = view.getBounds();
        const offset = x + mouse.x - 240 - left;
        if (Math.abs(offset) > 5 || y + mouse.y < 66 || y + mouse.y >= 554) return;
        grab = offset;
      } else if (mouse.type === 'mouseMove' || mouse.type === 'mouseUp') {
        const final = mouse.type === 'mouseUp';
        resize(view.getBounds().x + mouse.x - 240 - grab, final);
        if (final) grab = null;
      }
      event.preventDefault();
    });
  }
  win.on('blur', () => { grab = null; });

  // Scoped to this WebContents, never ipcMain. Guests have no renderer bridge.
  host.ipc.on('action', (event, action, value) => {
    if (event.senderFrame !== host.mainFrame) return;
    if (action === 'key') {
      if (!parked && typeof value === 'string' && value) {
        console.log('key', selected, Buffer.from(value).toString('hex'));
      }
      return;
    }
    if (action === 'split' && !parked && Number.isInteger(value)) {
      resize(value, true);
      return;
    }
    if (value !== 0 && value !== 1) return;
    if (action === 'park') {
      parked = Boolean(value);
      grab = null;
      if (parked) host.focus();
      for (const guest of guests) guest.setVisible(!parked);
    } else if (action === 'terminal' && !parked) selected = value;
    else if (action !== 'matrix' && action !== 'inbox') return;
    console.log('event', action, value);
  });

  win.on('closed', () => {
    // BaseWindow does not own the lifetimes of child WebContents.
    for (const view of [shell, ...guests]) view.webContents.close();
    app.quit();
  });
  await Promise.all([
    host.loadFile(join(__dirname, 'studio.html')),
    ...guests.map((view, i) => view.webContents.loadURL(`${TRIAL_URL}/${names[i]}`)),
  ]);
  win.focus();
  host.focus();
  console.log('ready');
  for await (const message of createInterface({ input: process.stdin })) {
    if (message === 'quit') break;
    const [type, index, col, row, hex] = message.split(' ');
    if (type !== 'grid') throw new Error(`Unexpected command: ${type}`);
    host.send('grid', Number(index), Number(col), Number(row), Buffer.from(hex, 'hex').toString());
  }
  win.close();
}

run().catch(error => { console.error(error); app.exit(1); });
