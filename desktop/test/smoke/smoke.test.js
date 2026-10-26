'use strict';
// Launches the real Electron app (unpackaged, self-test mode) against fake local servers.
const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const electronPath = require('electron');

const listen = (srv) => new Promise((r) => srv.listen(0, '127.0.0.1', () => r(srv.address().port)));

const PAGE_JS = (otherOrigin) => `
const R = { other: ${JSON.stringify(otherOrigin)} };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  R.inlineScriptRan = !!window.__inlineRan;
  R.hasRequire = typeof require !== 'undefined';
  R.hasProcess = typeof process !== 'undefined';
  R.bridgeKeys = Object.keys(window.museumShell || {}).sort();
  R.version = await window.museumShell.getVersion();
  R.remoteSetServer = await window.museumShell.setServerUrl('https://evil.example.org');
  R.remoteGetServer = await window.museumShell.getServerUrl();
  R.openSame = (window.open(location.origin + '/x') || null) === null;
  R.openOther = (window.open(R.other + '/popup') || null) === null;
  R.openExternalHttps = (window.open('https://example.org/') || null) === null;
  R.bridgeExt = await window.museumShell.openExternal('https://example.org/b');
  R.bridgeHttp = await window.museumShell.openExternal('http://example.org/b');
  R.bridgeCreds = await window.museumShell.openExternal('https://u:p@example.org/b');
  try { await fetch(R.other + '/fetch'); R.fetchOther = 'allowed'; } catch { R.fetchOther = 'blocked'; }
  const perms = {};
  perms.geolocation = await new Promise((res) => navigator.geolocation.getCurrentPosition(() => res('granted'), (e) => res('denied:' + e.code), { timeout: 3000 }));
  perms.notifications = await Notification.requestPermission();
  try { await navigator.mediaDevices.getUserMedia({ video: true, audio: true }); perms.media = 'granted'; } catch (e) { perms.media = 'denied:' + e.name; }
  R.perms = perms;
  window.__results = R;
  location.href = R.other + '/nav';     // must be blocked
  await sleep(300);
  location.href = '/redir';             // server redirects to other origin: must be blocked
})();
`;

test('navigation lock and permission denial in a real Electron window', async (t) => {
  const hits = { other: [], main: [] };
  const other = http.createServer((req, res) => { hits.other.push(req.url); res.end('other'); });
  const otherPort = await listen(other);
  const otherOrigin = `http://127.0.0.1:${otherPort}`;
  const main = http.createServer((req, res) => {
    hits.main.push(req.url);
    if (req.url === '/') {
      res.setHeader('content-type', 'text/html');
      res.end(`<!doctype html><title>fake</title><script>window.__inlineRan=true</script>
        <img src="${otherOrigin}/img.png"><iframe src="${otherOrigin}/frame"></iframe><script src="/t.js"></script>`);
    } else if (req.url === '/t.js') {
      res.setHeader('content-type', 'application/javascript');
      res.end(PAGE_JS(otherOrigin));
    } else if (req.url === '/redir') {
      res.statusCode = 302; res.setHeader('location', `${otherOrigin}/redirected`); res.end();
    } else { res.statusCode = 404; res.end(); }
  });
  const mainPort = await listen(main);
  t.after(() => { main.close(); other.close(); });

  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'mr-smoke-'));
  const appDir = path.resolve(__dirname, '../..');
  const out = await new Promise((resolve, reject) => {
    const p = spawn(electronPath, [appDir, `--user-data-dir=${userData}`, '--server', `http://127.0.0.1:${mainPort}`],
      { env: { ...process.env, MUSEUM_REVIEW_SELFTEST: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
    let so = '';
    p.stdout.on('data', (d) => { so += d; });
    const to = setTimeout(() => { p.kill('SIGKILL'); reject(new Error('timeout; stdout=' + so)); }, 60000);
    p.on('exit', () => { clearTimeout(to); resolve(so); });
  });
  const line = out.split('\n').find((l) => l.startsWith('SELFTEST_RESULT '));
  assert.ok(line, 'no self-test result: ' + out);
  const r = JSON.parse(line.slice('SELFTEST_RESULT '.length));
  const page = r.page;
  assert.ok(page, 'page did not report');

  assert.deepEqual(r.prefs, { contextIsolation: true, sandbox: true, nodeIntegration: false, webSecurity: true });
  assert.equal(page.hasRequire, false);
  assert.equal(page.hasProcess, false);
  assert.equal(page.inlineScriptRan, false, 'fallback CSP should block inline script');
  assert.deepEqual(page.bridgeKeys, ['changeServer', 'getServerUrl', 'getVersion', 'openExternal', 'retry', 'setServerUrl']);
  assert.equal(page.remoteSetServer.ok, false, 'remote content cannot change the server');
  assert.equal(page.remoteGetServer, null);
  assert.equal(page.openSame, true);
  assert.equal(page.openOther, true);
  assert.equal(page.fetchOther, 'blocked');
  assert.deepEqual(page.perms.notifications, 'denied');
  assert.match(page.perms.geolocation, /^denied/);
  assert.match(page.perms.media, /^denied/);
  assert.equal(page.bridgeExt, false, 'untrusted https link is not opened (auto-cancelled in self-test)');
  assert.equal(page.bridgeHttp, false);
  assert.equal(page.bridgeCreds, false);
  const ext = r.events.filter((e) => e.type === 'external').map((e) => `${e.detail.source}:${e.detail.url}:${e.detail.result}`);
  assert.ok(ext.includes('bridge:https://example.org/b:cancelled'), ext.join('|'));
  assert.ok(ext.includes('window-open:https://example.org/:cancelled'), ext.join('|'));
  assert.ok(!ext.some((e) => e.includes('http://example.org') || e.includes('u:p@')), 'rejected URLs never reach the policy: ' + ext);
  assert.match(r.title, /^DEV WARNING/, 'local http server shows the DEV warning in the title');
  assert.equal(r.windowCount, 1, 'no extra windows');
  assert.deepEqual(hits.other, [], 'other origin must never receive a request: ' + hits.other);
  assert.ok(r.finalUrl.startsWith(`http://127.0.0.1:${mainPort}/`), 'still on server origin: ' + r.finalUrl);
  const types = r.events.map((e) => e.type);
  assert.ok(types.includes('window-open'));
  assert.ok(types.includes('navigation-blocked'));
  assert.ok(types.includes('permission-request') || types.includes('permission-check'));
  console.log(JSON.stringify({ perms: page.perms, events: r.events }, null, 1));
});

test('first run shows the setup page; invalid server URLs are not saved', async () => {
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'mr-smoke2-'));
  const out = await new Promise((resolve, reject) => {
    const p = spawn(electronPath, [path.resolve(__dirname, '../..'), `--user-data-dir=${userData}`],
      { env: { ...process.env, MUSEUM_REVIEW_SELFTEST: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
    let so = '';
    p.stdout.on('data', (d) => { so += d; });
    const to = setTimeout(() => { p.kill('SIGKILL'); reject(new Error('timeout')); }, 60000);
    p.on('exit', () => { clearTimeout(to); resolve(so); });
  });
  const r = JSON.parse(out.split('\n').find((l) => l.startsWith('SELFTEST_RESULT ')).slice(16));
  assert.match(r.finalUrl, /^file:.*setup\.html$/);
  assert.equal(r.serverUrl, null);
  assert.equal(r.ready, '1', 'setup.js must run under the page CSP');
  assert.equal(fs.existsSync(path.join(userData, 'config.json')), false);
});

test('unreachable server shows the friendly error page', async () => {
  const srv = http.createServer(); const port = await listen(srv); await new Promise((r) => srv.close(r)); // port now closed
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'mr-smoke3-'));
  const out = await new Promise((resolve, reject) => {
    const p = spawn(electronPath, [path.resolve(__dirname, '../..'), `--user-data-dir=${userData}`, '--server', `http://127.0.0.1:${port}`],
      { env: { ...process.env, MUSEUM_REVIEW_SELFTEST: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
    let so = '';
    p.stdout.on('data', (d) => { so += d; });
    const to = setTimeout(() => { p.kill('SIGKILL'); reject(new Error('timeout')); }, 60000);
    p.on('exit', () => { clearTimeout(to); resolve(so); });
  });
  const r = JSON.parse(out.split('\n').find((l) => l.startsWith('SELFTEST_RESULT ')).slice(16));
  assert.match(r.finalUrl, /error\.html/);
  assert.equal(r.ready, '1');
});
