const { ipcRenderer } = require("electron");
window.addEventListener("DOMContentLoaded", () => {
  const canvas = document.querySelector("canvas");
  const ctx = canvas.getContext("2d", { alpha: false });
  ipcRenderer.on("scene", (_, buffer) =>
    ctx.putImageData(
      new ImageData(new Uint8ClampedArray(buffer), 1344, 900),
      0,
      0,
    ),
  );
  window.addEventListener("keydown", (e) => {
    if (!e.isTrusted || e.isComposing) return;
    e.preventDefault();
    ipcRenderer.send("key", e.key);
  });
  canvas.onpointerdown = (e) => {
    if (e.button === 0)
      ipcRenderer.send("down", Math.floor(e.offsetX), Math.floor(e.offsetY));
  };
});
