/**
 * Preload — the only bridge between the renderer and Electron.
 * Exposes a deliberately small, typed surface.
 */
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('ruhitDesktop', {
  isDesktop: true,

  whatsapp: {
    status: () => ipcRenderer.invoke('whatsapp-status'),
    qr: () => ipcRenderer.invoke('whatsapp-qr'),
    send: (to, text) => ipcRenderer.invoke('whatsapp-send', to, text),
    onQr: (cb) => ipcRenderer.on('whatsapp-qr', (_e, dataUrl) => cb(dataUrl)),
    onStatus: (cb) => ipcRenderer.on('whatsapp-status', (_e, status) => cb(status)),
    onMessage: (cb) => ipcRenderer.on('whatsapp-message', (_e, msg) => cb(msg)),
  },

  listening: {
    set: (value) => ipcRenderer.invoke('set-listening', value),
    onCommand: (cb) => ipcRenderer.on('set-listening', (_e, value) => cb(value)),
  },

  showWindow: () => ipcRenderer.invoke('show-window'),
  onShowWhatsApp: (cb) => ipcRenderer.on('show-whatsapp', () => cb()),
  onBackendDown: (cb) => ipcRenderer.on('backend-down', (_e, info) => cb(info)),
  info: () => ipcRenderer.invoke('app-info'),
})
