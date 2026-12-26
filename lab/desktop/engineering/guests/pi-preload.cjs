const { contextBridge, ipcRenderer } = require('electron');
// The documented app transport, with no general IPC, file or browser access.
contextBridge.exposeInMainWorld('webkit', {
  messageHandlers: {piHost: {postMessage: message => ipcRenderer.send('pi:message', message)}},
});
