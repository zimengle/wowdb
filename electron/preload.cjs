const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('wowDataForge', {
  getEnv: () => ipcRenderer.invoke('app:getEnv'),
  selectFolder: (options) => ipcRenderer.invoke('dialog:selectFolder', options),
  detectSource: (payload) => ipcRenderer.invoke('source:detect', payload),
  startExport: (config) => ipcRenderer.invoke('export:start', config),
  stopExport: () => ipcRenderer.invoke('export:stop'),
  openFolder: (targetDir) => ipcRenderer.invoke('shell:openFolder', targetDir),
  onExportEvent: (callback) => {
    const listener = (_event, data) => callback(data);
    ipcRenderer.on('export:event', listener);
    return () => ipcRenderer.removeListener('export:event', listener);
  },
});
