// Run under Electron on a disposable display with the offline report or stage preview.
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const [page, output] = process.argv.slice(-2).map((p) => path.resolve(p));
app
  .whenReady()
  .then(async () => {
    fs.mkdirSync(output);
    const win = new BrowserWindow({
      width: 1280,
      height: 880,
      webPreferences: { sandbox: true, contextIsolation: true },
    });
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    await win.loadFile(page);
    await win.webContents.executeJavaScript(`(async()=>{
    const lab = document.querySelector('[data-studio]');
    lab.scrollIntoView();
    await document.fonts.ready;
    await new Promise(requestAnimationFrame);
    if (lab.querySelector('input').disabled) throw Error('Need an expressive-motion test seat');
  })()`);
    for (const scene of ['park', 'recover', 'pane', 'tab', 'window', 'space', 'focus', 'trace']) {
      const frames = await win.webContents.executeJavaScript(`(() => {
      const find=s=>document.querySelector('[data-studio] '+s);
      const control=find('[data-scene="${scene}"]');
      if(control) control.click(); else {
        find('[data-end="${scene}"]').click();
        find('[data-action="confirm"]').click();
      }
      const rail=find('input');
      return [0,16,32,48,64,80,100].map(step=>{
        rail.value=step;rail.dispatchEvent(new Event('input'));
        return find('canvas').toDataURL('image/png').split(',')[1];
      });
    })()`);
      for (const [i, b64] of frames.entries())
        fs.writeFileSync(path.join(output, `${scene}-${i}.png`), Buffer.from(b64, 'base64'));
    }
    app.quit();
  })
  .catch((error) => {
    console.error(error);
    app.exit(1);
  });
