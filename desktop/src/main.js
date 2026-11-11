'use strict';
const path = require('node:path');
const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell } = require('electron');
const { validateServerUrl, isExternalOpenable, appUrl } = require('./lib/url');
const { handleExternal } = require('./lib/external');
const guard = require('./lib/guard');
const { loadConfig, saveConfig } = require('./lib/config');
const { selfTestEnabled, serverFromArgv } = require('./lib/selftest');

const PRIVACY = 'Private museum collection - do not share outside the team.';
const PARTITION = 'persist:museum-review';
const RENDERER_DIR = path.join(__dirname, 'renderer');
const SELFTEST = selfTestEnabled({ isPackaged: app.isPackaged, env: process.env });
const FALLBACK_CSP = "default-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'";

let win = null;
let serverUrl = null;      // validated URL (string) or null
let allowedOrigin = null;
let sessionRef = null;
let serverHost = null;
let serverIsLocal = false;   // http://localhost / 127.0.0.1 (developer mode)
let cfg = { serverUrl: null, externalAllowHosts: [], devAllowLocalhost: false };
const promptBusy = { v: false };
const TITLE = 'Museum Review';
const windowTitle = () => (serverIsLocal ? `DEV WARNING - local insecure server - ${TITLE}` : TITLE);
const allowLocal = () => !app.isPackaged || cfg.devAllowLocalhost;
const events = [];         // guard decisions, exposed only in self-test mode
const log = (type, detail) => { if (SELFTEST) events.push({ type, detail }); };

// Certificate errors are never bypassed.
app.on('certificate-error', (event, _wc, _url, _err, _cert, callback) => {
  event.preventDefault();
  callback(false);
});
app.on('select-client-certificate', (event) => event.preventDefault());

function setServer(v) {
  serverUrl = v ? v.url : null;
  allowedOrigin = v ? v.origin : null;
  serverHost = v ? v.host : null;
  serverIsLocal = !!(v && v.local);
  if (win) win.setTitle(windowTitle());
}

/** Single path to the default browser for window.open and the bridge. */
async function openExternalChecked(url, source) {
  const result = await handleExternal(url, { serverHost, allowHosts: cfg.externalAllowHosts }, {
    busy: promptBusy,
    confirm: async (opts) => {
      if (SELFTEST) return 0;  // never show a dialog in automated runs
      const r = await dialog.showMessageBox(win || undefined, opts);
      return r.response;
    },
    open: async (u) => { if (!SELFTEST) await shell.openExternal(u); },
  });
  log('external', { url, source, result });
  return result === 'opened';
}

function showLocal(file, query) {
  return win.loadFile(path.join(RENDERER_DIR, file), query ? { query } : undefined);
}

function connect() {
  if (!win) return;
  if (!serverUrl) return showLocal('setup.html');
  return win.loadURL(appUrl(serverUrl)).catch(() => { /* did-fail-load shows the error page */ });
}

function senderIsLocal(event) {
  const f = event.senderFrame;
  return !!f && win && event.sender === win.webContents && guard.isLocalPage(f.url, RENDERER_DIR);
}

async function clearAllData() {
  await sessionRef.clearStorageData();
  await sessionRef.clearCache();
  await sessionRef.clearAuthCache();
}

function configureSession(ses) {
  ses.setPermissionRequestHandler((_wc, permission, cb) => { log('permission-request', permission); cb(guard.decidePermission()); });
  ses.setPermissionCheckHandler((_wc, permission) => { log('permission-check', permission); return guard.decidePermission(); });
  ses.setDevicePermissionHandler(() => false);
  ses.webRequest.onBeforeRequest({ urls: ['<all_urls>'] }, (details, cb) => {
    const ok = guard.decideRequest(details.url, { allowedOrigin, localRoot: RENDERER_DIR }) === 'allow';
    if (!ok) log('request-blocked', details.url);
    cb({ cancel: !ok });
  });
  ses.webRequest.onHeadersReceived({ urls: ['<all_urls>'] }, (details, cb) => {
    const headers = details.responseHeaders || {};
    if (guard.isSameOrigin(details.url, allowedOrigin) &&
        !Object.keys(headers).some((k) => k.toLowerCase() === 'content-security-policy')) {
      headers['Content-Security-Policy'] = [FALLBACK_CSP];
    }
    cb({ responseHeaders: headers });
  });
}

function guardContents(contents) {
  contents.setWindowOpenHandler(({ url }) => {
    const d = guard.decideWindowOpen(url, { allowedOrigin });
    log('window-open', { url, external: d.external });
    if (d.external) openExternalChecked(url, 'window-open').catch(() => {});
    return { action: 'deny' };
  });
  const onNav = (event, url) => {
    const d = guard.decideNavigation(url, { allowedOrigin, localRoot: RENDERER_DIR, currentUrl: contents.getURL() });
    if (d === 'deny') { log('navigation-blocked', url); event.preventDefault(); }
  };
  contents.on('will-navigate', onNav);
  contents.on('will-frame-navigate', onNav);
  contents.on('will-redirect', onNav);
  contents.on('will-attach-webview', (e) => e.preventDefault());
  if (app.isPackaged) contents.on('devtools-opened', () => contents.closeDevTools());
}
app.on('web-contents-created', (_e, contents) => guardContents(contents));

function createWindow() {
  win = new BrowserWindow({
    width: 1280, height: 860, minWidth: 800, minHeight: 600,
    show: !SELFTEST,
    title: windowTitle(),
    webPreferences: {
      partition: PARTITION,
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      nodeIntegrationInWorker: false,
      nodeIntegrationInSubFrames: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      experimentalFeatures: false,
      webviewTag: false,
      enableBlinkFeatures: '',
      devTools: !app.isPackaged,
      spellcheck: false,
    },
  });
  win.webContents.on('did-fail-load', (_e, code, desc, url, isMainFrame) => {
    if (!isMainFrame || code === -3 /* aborted */) return;
    if (guard.isLocalPage(url, RENDERER_DIR)) return;
    log('load-failed', { code, desc });
    showLocal('error.html', { code: String(desc || code) });
  });
  // The page must not rewrite the window title (it carries the DEV warning).
  win.on('page-title-updated', (e) => { e.preventDefault(); win.setTitle(windowTitle()); });
  win.on('closed', () => { win = null; });
  connect();
}

function aboutText() {
  const dev = serverIsLocal ? '\n\nDEV WARNING: this server address is local and not encrypted.' : '';
  return `Museum Review ${app.getVersion()}\n\nServer: ${serverUrl || '(not set)'}${dev}\n\n${PRIVACY}`;
}

function buildMenu() {
  const isMac = process.platform === 'darwin';
  const about = { label: 'About Museum Review', click: () => dialog.showMessageBox(win || undefined, { type: 'info', title: 'About Museum Review', message: 'Museum Review', detail: aboutText(), buttons: ['OK'] }) };
  const changeServer = { label: 'Change server address...', click: () => win && showLocal('setup.html') };
  const signOut = {
    label: 'Sign out and clear data...',
    click: async () => {
      const r = await dialog.showMessageBox(win || undefined, { type: 'warning', buttons: ['Sign out and clear', 'Cancel'], defaultId: 1, cancelId: 1, message: 'Sign out and clear all stored data?', detail: 'This removes the saved login and cached photos from this computer.' });
      if (r.response === 0) { await clearAllData(); connect(); }
    },
  };
  const view = [{ role: 'reload' }, { role: 'forceReload' }, { type: 'separator' }, { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { type: 'separator' }, { role: 'togglefullscreen' }];
  if (!app.isPackaged) view.push({ type: 'separator' }, { role: 'toggleDevTools' });
  const template = [
    ...(isMac ? [{ label: app.name, submenu: [about, { type: 'separator' }, changeServer, signOut, { type: 'separator' }, { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' }, { type: 'separator' }, { role: 'quit' }] }] : []),
    { label: 'File', submenu: isMac ? [{ role: 'close' }] : [changeServer, signOut, { type: 'separator' }, { role: 'quit' }] },
    { label: 'Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    { label: 'View', submenu: view },
    { label: 'Window', submenu: [{ role: 'minimize' }, { role: 'zoom' }] },
    ...(isMac ? [] : [{ label: 'Help', submenu: [about] }]),
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function registerIpc() {
  ipcMain.handle('shell:getVersion', () => app.getVersion());
  ipcMain.handle('shell:getServerUrl', (e) => (senderIsLocal(e) ? serverUrl : null));
  ipcMain.handle('shell:setServerUrl', async (e, input) => {
    if (!senderIsLocal(e)) return { ok: false, error: 'Not allowed.' };
    const v = validateServerUrl(input, { allowLocal: allowLocal() });
    if (!v.ok) return v;
    const changedOrigin = v.origin !== allowedOrigin;
    const saved = saveConfig(app.getPath('userData'), v.url, { packaged: app.isPackaged });
    if (!saved.ok) return saved;
    setServer(v);
    if (changedOrigin) await clearAllData();
    connect();
    return { ok: true };
  });
  ipcMain.handle('shell:openExternal', async (e, url) => {
    const frameUrl = e.senderFrame && e.senderFrame.url;
    const fromOk = guard.isSameOrigin(frameUrl || '', allowedOrigin) || guard.isLocalPage(frameUrl || '', RENDERER_DIR);
    if (!fromOk || !isExternalOpenable(url) || guard.isSameOrigin(url, allowedOrigin)) return false;
    return openExternalChecked(url, 'bridge');
  });
  ipcMain.handle('shell:retry', (e) => { if (senderIsLocal(e)) connect(); });
  ipcMain.handle('shell:changeServer', (e) => { if (senderIsLocal(e) && win) showLocal('setup.html'); });
}

async function runSelfTest() {
  const wc = win.webContents;
  const done = (async () => {
    await new Promise((r) => { wc.once('did-finish-load', r); setTimeout(r, 8000); });
    await new Promise((r) => setTimeout(r, 2500));
    let page = null;
    try { page = JSON.parse(await wc.executeJavaScript('JSON.stringify(window.__results || null)')); } catch { /* none */ }
    let ready = null;
    try { ready = await wc.executeJavaScript("document.documentElement.dataset.ready || null"); } catch { /* none */ }
    const prefs = win.webContents.getLastWebPreferences();
    return {
      page, ready, events, finalUrl: wc.getURL(), windowCount: BrowserWindow.getAllWindows().length,
      prefs: { contextIsolation: prefs.contextIsolation, sandbox: prefs.sandbox, nodeIntegration: prefs.nodeIntegration, webSecurity: prefs.webSecurity, devTools: prefs.devTools },
      userData: app.getPath('userData'), serverUrl, title: win.getTitle(),
    };
  })();
  const result = await done;
  process.stdout.write(`SELFTEST_RESULT ${JSON.stringify(result)}\n`);
  app.exit(0);
}

app.whenReady().then(() => {
  cfg = loadConfig(app.getPath('userData'), { packaged: app.isPackaged });
  const override = serverFromArgv(process.argv, app.isPackaged);
  const v = validateServerUrl(override || cfg.serverUrl, { allowLocal: allowLocal() });
  setServer(v.ok ? v : null);
  sessionRef = session.fromPartition(PARTITION);
  configureSession(sessionRef);
  registerIpc();
  buildMenu();
  createWindow();
  if (SELFTEST) runSelfTest();
  app.on('activate', () => { if (!BrowserWindow.getAllWindows().length) createWindow(); });
});

app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });
