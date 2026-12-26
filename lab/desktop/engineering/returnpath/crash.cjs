// Wrap only the disposable victim. The replacement uses the unmodified launcher.
const { app } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

app.on('web-contents-created', (_, page) => {
  if (page.getType() !== 'window') return;
  process.once('SIGUSR2', () => {
    page.once('render-process-gone', (_, details) => {
      fs.writeFileSync(path.join(process.env.HOME, 'gone'), details.reason, { flag: 'wx' });
    });
    page.forcefullyCrashRenderer();
  });
});
require(process.argv.at(-1));
