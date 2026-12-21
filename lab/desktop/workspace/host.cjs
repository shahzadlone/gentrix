const {app, BrowserWindow} = require('electron');
const {createInterface} = require('node:readline');
app.enableSandbox();
app.setPath('userData', process.env.HOME);
app.whenReady().then(async () => {
  const window = new BrowserWindow({x: 0, y: 0, width: 1280, height: 960, frame: false,
    webPreferences: {sandbox: true, contextIsolation: true, nodeIntegration: false}});
  const page = window.webContents;
  page.setWindowOpenHandler(() => ({action: 'deny'}));
  await page.loadURL(process.argv.at(-1));
  console.log(JSON.stringify(`Electron ${process.versions.electron} / Chromium ${process.versions.chrome}`));
  for await (const line of createInterface({input: process.stdin})) {
    const result = await page.executeJavaScript(JSON.parse(line));
    console.log(JSON.stringify(result));
  }
  app.quit();
});
