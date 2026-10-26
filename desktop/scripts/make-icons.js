'use strict';
// Renders build/icon.svg to build/icon.png (1024x1024) using Electron itself (no extra deps).
// electron-builder derives .icns and .ico from the PNG. Run: npm run icons
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

app.whenReady().then(async () => {
  const dir = path.join(__dirname, '..', 'build');
  const svg = fs.readFileSync(path.join(dir, 'icon.svg'), 'utf8');
  const win = new BrowserWindow({ width: 1024, height: 1024, show: false, useContentSize: true, transparent: true, frame: false, webPreferences: { sandbox: true } });
  const html = `<!doctype html><body style="margin:0;background:transparent">${svg}</body>`;
  await win.loadURL('data:text/html;base64,' + Buffer.from(html).toString('base64'));
  await new Promise((r) => setTimeout(r, 300));
  const img = await win.webContents.capturePage({ x: 0, y: 0, width: 1024, height: 1024 });
  fs.writeFileSync(path.join(dir, 'icon.png'), img.toPNG());
  app.quit();
});
