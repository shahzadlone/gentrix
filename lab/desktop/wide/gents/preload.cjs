// Only attached to the reviewed, network-disabled component, never a web page.
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('privateDraft', {
  load: () => ipcRenderer.invoke('draft:open'),
  save: (id, text) => ipcRenderer.send('draft:change', id, text),
});
