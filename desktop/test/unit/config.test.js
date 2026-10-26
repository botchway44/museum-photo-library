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
  assert.deepEqual(loadConfig(d), { serverUrl: null });
  fs.writeFileSync(path.join(d, FILE), '{not json');
  assert.deepEqual(loadConfig(d), { serverUrl: null });
  fs.writeFileSync(path.join(d, FILE), JSON.stringify({ serverUrl: 'http://evil.com' }));
  assert.deepEqual(loadConfig(d), { serverUrl: null });
});
test('save then load round-trips; creates the directory', () => {
  const d = path.join(tmp(), 'nested');
  const r = saveConfig(d, 'https://review.example.org');
  assert.equal(r.ok, true);
  assert.deepEqual(loadConfig(d), { serverUrl: 'https://review.example.org/' });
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
