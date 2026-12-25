const { app, BrowserWindow } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
app.commandLine.appendSwitch("force-device-scale-factor", "1");
app.commandLine.appendSwitch("disable-background-networking");
const read = (file) => fs.readFileSync(path.join(__dirname, file), "utf8");
let win;
app.whenReady().then(async () => {
  win = new BrowserWindow({
    width: 1120,
    height: 448,
    x: 0,
    y: 0,
    frame: false,
    resizable: false,
    webPreferences: {
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  const html = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
    <style>body{margin:0;overflow:hidden;background:black}</style>
    <canvas width="1120" height="448"></canvas><script>${read("webgl.js")}
    const render=makePrism(document.querySelector('canvas'),${JSON.stringify(read("light.glsl"))});
    if(render) render(${Number(process.env.PHASE)});else console.error('WebGL2 unavailable');
    </script>`;
  win.webContents.on("console-message", (event) =>
    console.error(event.message),
  );
  await win.loadURL("data:text/html;charset=UTF-8," + encodeURIComponent(html));
  console.error(app.getGPUFeatureStatus().webgl);
});
