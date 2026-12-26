const { app, BrowserWindow, Menu } = require("electron");
const { join } = require("node:path");

app.enableSandbox();
app.commandLine.appendSwitch("force-device-scale-factor", "1");
app.on("window-all-closed", () => app.quit());
app.whenReady().then(async () => {
  Menu.setApplicationMenu(null);
  const win = new BrowserWindow({
    title: "Gentrix Lab",
    width: 1000, height: 640, x: 0, y: 0,
    frame: false, resizable: false, show: false,
    backgroundColor: "#0d1110",
    webPreferences: {
      sandbox: true, contextIsolation: true, nodeIntegration: false,
      devTools: false, partition: "gentrix-controls",
    },
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-frame-navigate", event => event.preventDefault());
  await win.loadFile(join(__dirname, "index.html"));
  win.show();
}).catch(error => {
  console.error(error);
  app.exit(1);
});
