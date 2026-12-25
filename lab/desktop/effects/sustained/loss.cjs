// Use an OS-level hard loss instead of Chromium's diagnostic crash path. The
// matrix controller still waits for render-process-gone and recreates the view.
const { app } = require('electron');
app.on('web-contents-created', (_, page) => {
  page.forcefullyCrashRenderer = () => {
    const pid = page.getOSProcessId();
    if (pid <= 1 || pid === process.pid) throw Error('No live renderer');
    process.kill(pid, 'SIGKILL');
  };
});
require('../../matrix/guests.cjs');
