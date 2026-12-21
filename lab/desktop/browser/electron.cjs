const {app, BaseWindow, WebContentsView, session} = require('electron');
const {createInterface} = require('node:readline');
const {join} = require('node:path');
const [root, url] = process.argv.slice(-2);
app.setPath('userData', root);
app.enableSandbox();
const send = value => console.log(JSON.stringify(value));

async function run() {
  await app.whenReady();
  const win = new BaseWindow({width:1100, height:680, x:0, y:0, frame:false});
  const pages = [0, 1].map(i => {
    const store = session.fromPath(join(root, `profile${i}`));
    const view = new WebContentsView({webPreferences:{
      session:store, sandbox:true, contextIsolation:true, nodeIntegration:false,
      backgroundThrottling:false,
    }});
    win.contentView.addChildView(view);
    view.setBounds({x:550*i, y:0, width:550, height:680});
    const page = view.webContents;
    store.on('will-download', (_, item) => {
      item.setSavePath(join(root, `${i}.bin`));
      item.once('done', (_, state) => send(['file', i, state]));
    });
    page.on('did-finish-load', () => send(['load', i]));
    page.on('render-process-gone', (_, details) => send(['lost', i, details.reason]));
    page.loadURL(url);
    return page;
  });
  send(['version', `Electron ${process.versions.electron}, Chromium ${process.versions.chrome}`]);
  for await (const line of createInterface({input:process.stdin})) {
    const [cmd, i, script] = JSON.parse(line);
    const page = pages[i];
    switch (cmd) {
      case 'eval':
        send(['value', i, await page.executeJavaScriptInIsolatedWorld(101, [{code:script}])]);
        break;
      case 'reload': page.reload(); break;
      case 'inspect': page.openDevTools({mode:'detach'}); break;
      case 'lose': page.forcefullyCrashRenderer(); break;
      case 'quit':
        for (const page of pages) page.close();
        win.close();
        app.quit();
        return;
      default: throw Error(cmd);
    }
  }
  app.quit();
}
run().catch(err => {console.error(err); app.exit(1);});
