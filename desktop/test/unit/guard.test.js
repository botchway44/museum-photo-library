'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const g = require('../../src/lib/guard');

const root = path.resolve(__dirname, '../../src/renderer');
const local = (f) => pathToFileURL(path.join(root, f)).href;
const ctx = { allowedOrigin: 'https://review.example.org', localRoot: root };

test('same-origin check is exact', () => {
  assert.equal(g.isSameOrigin('https://review.example.org/a', ctx.allowedOrigin), true);
  for (const u of ['https://review.example.org.evil.com/', 'http://review.example.org/', 'https://review.example.org:8443/', 'https://evil.com/', 'about:blank', 'garbage'])
    assert.equal(g.isSameOrigin(u, ctx.allowedOrigin), false, u);
});
test('navigation: server origin allowed, others denied', () => {
  const cur = 'https://review.example.org/';
  assert.equal(g.decideNavigation('https://review.example.org/x', { ...ctx, currentUrl: cur }), 'allow');
  assert.equal(g.decideNavigation('https://evil.com/', { ...ctx, currentUrl: cur }), 'deny');
  assert.equal(g.decideNavigation('file:///etc/passwd', { ...ctx, currentUrl: cur }), 'deny');
  assert.equal(g.decideNavigation(local('setup.html'), { ...ctx, currentUrl: cur }), 'deny', 'remote page cannot go to local files');
  assert.equal(g.decideNavigation('javascript:alert(1)', { ...ctx, currentUrl: cur }), 'deny');
});
test('navigation: local pages stay inside renderer dir', () => {
  assert.equal(g.decideNavigation(local('error.html'), { ...ctx, currentUrl: local('setup.html') }), 'allow');
  assert.equal(g.decideNavigation('file:///etc/passwd', { ...ctx, currentUrl: local('setup.html') }), 'deny');
  assert.equal(g.decideNavigation(pathToFileURL(root + '/../main.js').href, { ...ctx, currentUrl: local('setup.html') }), 'deny');
  assert.equal(g.decideNavigation('https://evil.com', { ...ctx, currentUrl: local('setup.html') }), 'deny');
});
test('no server configured: nothing remote allowed', () => {
  assert.equal(g.decideNavigation('https://evil.com/', { allowedOrigin: null, localRoot: root, currentUrl: local('setup.html') }), 'deny');
});
test('window.open never opens a window; only https external goes to browser', () => {
  assert.deepEqual(g.decideWindowOpen('https://review.example.org/x', ctx), { action: 'deny', external: false });
  assert.deepEqual(g.decideWindowOpen('https://other.org/', ctx), { action: 'deny', external: true });
  for (const u of ['http://other.org/', 'file:///x', 'javascript:1', 'mailto:a@b.c', 'https://u:p@other.org/'])
    assert.deepEqual(g.decideWindowOpen(u, ctx), { action: 'deny', external: false }, u);
});
test('request filter', () => {
  assert.equal(g.decideRequest('https://review.example.org/api', ctx), 'allow');
  assert.equal(g.decideRequest(local('style.css'), ctx), 'allow');
  assert.equal(g.decideRequest('data:image/png;base64,AA', ctx), 'allow');
  for (const u of ['https://cdn.evil.com/x.js', 'http://review.example.org/x', 'file:///etc/hosts', 'wss://review.example.org/ws', 'bad'])
    assert.equal(g.decideRequest(u, ctx), 'deny', u);
});
test('permissions always denied', () => {
  for (const p of ['media', 'geolocation', 'notifications', 'camera', 'clipboard-read']) assert.equal(g.decidePermission(p), false);
});
