'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { loadConfig, saveConfig, FILE } = require('../../src/lib/config');
const { selfTestEnabled, serverFromArgv } = require('../../src/lib/selftest');

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'mr-cfg-'));

test('missing / corrupt / invalid config yields null', () => {
  const d = tmp();
  const empty = { serverUrl: null, externalAllowHosts: [], devAllowLocalhost: false };
  assert.deepEqual(loadConfig(d), empty);
  fs.writeFileSync(path.join(d, FILE), '{not json');
  assert.deepEqual(loadConfig(d), empty);
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ serverUrl: 'http://evil.com' }));
  assert.deepEqual(loadConfig(d), empty);
  fs.writeFileSync(path.join(d, FILE), '[1,2]');
  assert.deepEqual(loadConfig(d), empty);
});
test('save then load round-trips; creates the directory', () => {
  const d = path.join(tmp(), 'nested');
  const r = saveConfig(d, 'https://review.example.org');
  assert.equal(r.ok, true);
  assert.equal(loadConfig(d).serverUrl, 'https://review.example.org/');
  assert.deepEqual(fs.readdirSync(d), [FILE], 'no temp file left behind');
});
test('invalid URL is refused and nothing written', () => {
  const d = tmp();
  assert.equal(saveConfig(d, 'http://example.org').ok, false);
  assert.equal(fs.existsSync(path.join(d, FILE)), false);
});
test('self-test and --server override are impossible when packaged', () => {
  assert.equal(selfTestEnabled({ isPackaged: true, env: { MUSEUM_REVIEW_SELFTEST: '1' } }), false);
  assert.equal(selfTestEnabled({ isPackaged: false, env: { MUSEUM_REVIEW_SELFTEST: '1' } }), true);
  assert.equal(selfTestEnabled({ isPackaged: false, env: {} }), false);
  assert.equal(serverFromArgv(['x', '--server', 'http://127.0.0.1:1'], true), null);
  assert.equal(serverFromArgv(['x', '--server', 'http://127.0.0.1:1'], false), 'http://127.0.0.1:1');
  assert.equal(serverFromArgv(['--server=https://a.b'], false), 'https://a.b');
});

test('packaged builds refuse a saved local server unless devAllowLocalhost is true', () => {
  const d = tmp();
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ serverUrl: 'http://127.0.0.1:8000' }));
  assert.equal(loadConfig(d, { packaged: true }).serverUrl, null);
  assert.equal(loadConfig(d).serverUrl, null, 'strict by default');
  assert.equal(loadConfig(d, { packaged: false }).serverUrl, 'http://127.0.0.1:8000/');
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ serverUrl: 'http://127.0.0.1:8000', devAllowLocalhost: 'yes' }));
  assert.equal(loadConfig(d, { packaged: true }).serverUrl, null, 'only boolean true counts');
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ serverUrl: 'http://127.0.0.1:8000', devAllowLocalhost: true }));
  const c = loadConfig(d, { packaged: true });
  assert.equal(c.serverUrl, 'http://127.0.0.1:8000/');
  assert.equal(c.devAllowLocalhost, true);
});
test('saveConfig enforces the local rule and keeps the other keys', () => {
  const d = tmp();
  assert.equal(saveConfig(d, 'http://127.0.0.1:8000', { packaged: true }).ok, false);
  assert.equal(fs.existsSync(path.join(d, FILE)), false);
  assert.equal(saveConfig(d, 'http://127.0.0.1:8000', { packaged: false }).ok, true);
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ serverUrl: 'https://a.example.org', externalAllowHosts: ['docs.example.org'], devAllowLocalhost: true }));
  assert.equal(saveConfig(d, 'http://localhost:9000', { packaged: true }).ok, true);
  const c = loadConfig(d, { packaged: true });
  assert.equal(c.serverUrl, 'http://localhost:9000/');
  assert.deepEqual(c.externalAllowHosts, ['docs.example.org']);
});
test('externalAllowHosts is sanitised and defaults to empty', () => {
  const d = tmp();
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ externalAllowHosts: ['Docs.Example.org', 'https://x.org', 'a b', '*.evil.com', 5, 'x.org/path', 'docs.example.org'] }));
  assert.deepEqual(loadConfig(d).externalAllowHosts, ['docs.example.org']);
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ externalAllowHosts: 'docs.example.org' }));
  assert.deepEqual(loadConfig(d).externalAllowHosts, []);
});
