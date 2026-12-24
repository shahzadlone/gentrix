const { contextBridge, ipcRenderer } = require('electron');
const initialSession = Number(process.argv.find(s => s.startsWith('--fixture=')).split('=')[1]);
contextBridge.exposeInMainWorld('privateDraft', {
  initialSession,
  load: () => ipcRenderer.invoke('draft:open'),
  save: (id, text) => ipcRenderer.send('draft:change', id, text),
});
