'use strict';
// Tiny typed bridge. Sandboxed preload: only `electron` may be required.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('museumShell', Object.freeze({
  /** @returns {Promise<string>} app version */
  getVersion: () => ipcRenderer.invoke('shell:getVersion'),
  /** @returns {Promise<string|null>} configured server URL */
  getServerUrl: () => ipcRenderer.invoke('shell:getServerUrl'),
  /** Local app pages only; remote content is refused by the main process. */
  setServerUrl: (url) => ipcRenderer.invoke('shell:setServerUrl', String(url)),
  /** Opens an https link in the default browser (main re-validates). */
  openExternal: (url) => ipcRenderer.invoke('shell:openExternal', String(url)),
  retry: () => ipcRenderer.invoke('shell:retry'),
  changeServer: () => ipcRenderer.invoke('shell:changeServer'),
}));
