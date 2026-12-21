// Run with Electron, never Node. The local fixture has no IPC or Node access.
const { app, BaseWindow, WebContentsView, session } = require('electron');
const { createInterface } = require('node:readline');
const { join } = require('node:path');

const root = process.env.TRIAL_DIR;
app.setPath('userData', root);
app.enableSandbox();
if (!process.env.DISPLAY) app.commandLine.appendSwitch('ozone-platform', 'wayland');
const input = createInterface({ input: process.stdin });
const ready = app.whenReady();

async function run() {
  let win, terminal, overlay;
  const pages = [];
  const make = (bounds, storage) => {
    const view = new WebContentsView({ webPreferences: {
      session: storage, sandbox: true, contextIsolation: true, nodeIntegration: false,
      // Without a window manager Chromium throttled the first visible sibling before its first frame.
      backgroundThrottling: false,
    }});
    view.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    view.setBounds(bounds);
    win.contentView.addChildView(view);
    return view;
  };
  const html = (view, body) => view.webContents.loadURL('data:text/html;charset=UTF-8,' + encodeURIComponent(body));
  const layout = width => pages.forEach((page, i) => page.setBounds({
    x: i ? width : 0, y: 0, width: i ? 1100 - width : width, height: 480,
  }));
  for await (const message of input) {
    await ready;
    const cmd = message.split(' ', 1)[0];
    switch (cmd) {
      case 'grid':
        if (!win) {
          win = new BaseWindow({ width: 1100, height: 680, x: 0, y: 0, frame: false, backgroundColor: '#101413' });
          terminal = make({x: 0, y: 480, width: 1100, height: 200});
          await html(terminal, '<body style="margin:12px;background:#101413;color:#80edaf;white-space:pre;font:16px/21px monospace">');
        }
        await terminal.webContents.executeJavaScript(`document.body.textContent=${JSON.stringify(message.slice(5).replaceAll('|','\n'))}`);
        break;
      case 'open':
        for (const name of ['work', 'review']) {
          const store = session.fromPath(join(root, name));
          store.setPermissionRequestHandler((_, __, cb) => cb(false));
          store.setPermissionCheckHandler(() => false);
          const page = make({ x: pages.length * 550, y: 0, width: 550, height: 480 }, store);
          page.webContents.on('render-process-gone', (_, info) => console.error(name, info));
          pages.push(page);
          page.webContents.loadURL(process.env.TRIAL_URL + '/' + name).catch(error => {
            console.error(name, error);
            app.exit(1);
          });
        }
        break;
      case 'overlay':
        overlay = make({x: 400, y: 175, width: 300, height: 80});
        overlay.webContents.on('console-message', event => {
          if (event.message === 'blocked') console.log('blocked');
        });
        await html(overlay, `<body style="background:#41e58c;font:600 16px sans-serif;display:grid;place-content:center">Search across panes<script>window.onclick=()=>console.log('blocked')</script>`);
        break;
      case 'clear':
        win.contentView.removeChildView(overlay);
        overlay.webContents.close();
        break;
      case 'split': layout(Number(message.split(' ')[1] ?? 650)); break;
      case 'park': case 'recover':
        for (const page of pages) page.setVisible(cmd === 'recover');
        break;
      case 'act': await pages[0].webContents.executeJavaScript('window.trialAction()'); break;
      case 'quit':
        for (const page of pages) await page.webContents.session.cookies.flushStore();
        for (const view of win.contentView.children) view.webContents.close();
        win.close();
        console.log('quit');
        app.quit();
        return;
      default: throw new Error(cmd);
    }
    console.log(cmd);
  }
  app.quit();
}
run().catch(error => { console.error(error); app.exit(1); });
