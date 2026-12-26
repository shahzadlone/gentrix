const { app, BrowserWindow, Menu } = require("electron");
const { join } = require("node:path");
app.enableSandbox();
app.commandLine.appendSwitch("force-device-scale-factor", "1");
const keys = new Map([
  [" ", "space"],
  ["Enter", "enter"],
  ["Backspace", "backspace"],
  ["Tab", "tab"],
  ["F8", "f8"],
  ["F9", "f9"],
  ["ArrowLeft", "left"],
  ["ArrowRight", "right"],
]);
async function open() {
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const win = new BrowserWindow({
    x: 0,
    y: 0,
    width: 1344,
    height: 900,
    show: false,
    frame: false,
    enableLargerThanScreen: true,
    backgroundColor: "#0a100d",
    webPreferences: {
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      devTools: false,
      backgroundThrottling: false,
      partition: "gentrix-stage",
      preload: join(__dirname, "preload.cjs"),
    },
  });
  const page = win.webContents;
  // Windows GUI builds can start with closed stdio. Only the private
  // transport trial supplies a loopback port; normal clients use stdio.
  const port = process.env.GENTRIX_TRIAL_PORT;
  const stream = port && require("node:net").createConnection(Number(port), "127.0.0.1");
  const output = stream || process.stdout;
  page.setWindowOpenHandler(() => ({ action: "deny" }));
  page.on("will-frame-navigate", (e) => e.preventDefault());
  page.session.setPermissionRequestHandler((_, __, reply) => reply(false));
  // Keyboard and pointer must take the same ordered path through the renderer.
  // Handling keys in before-input-event overtakes an earlier click in transit.
  page.ipc.on("key", (e, input) => {
    if (e.senderFrame !== page.mainFrame || typeof input !== "string") return;
    const key =
      keys.get(input) ?? (/^[!-~]$/.test(input) ? "text " + input : null);
    if (key) output.write(key + "\n");
  });
  page.ipc.on("down", (e, x, y) => {
    if (
      e.senderFrame === page.mainFrame &&
      Number.isInteger(x) &&
      x >= 0 &&
      x < 1344 &&
      Number.isInteger(y) &&
      y >= 0 &&
      y < 900
    )
      output.write(`click ${x} ${y}\n`);
  });
  await win.loadFile(join(__dirname, "index.html"));
  win.show();
  win.setBounds({ x: 0, y: 0, width: 1344, height: 900 });
  win.focus();
  const frame = new Uint8Array(1344 * 900 * 4);
  let at = 0;
  for await (const chunk of stream || process.stdin) {
    for (let i = 0; i < chunk.length;) {
      const length = Math.min(chunk.length - i, frame.length - at);
      chunk.copy(frame, at, i, i + length);
      i += length;
      at += length;
      if (at === frame.length) {
        page.send("scene", frame.buffer);
        at = 0;
      }
    }
  }
  app.quit();
}
open().catch((error) => {
  console.error(error);
  app.exit(1);
});
