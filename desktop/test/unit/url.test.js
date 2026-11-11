'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { validateServerUrl, isExternalOpenable } = require('../../src/lib/url');

test('accepts https and normalises', () => {
  const r = validateServerUrl('  https://Review.Example.org/?x=1#y ');
  assert.equal(r.ok, true);
  assert.equal(r.url, 'https://review.example.org/');
  assert.equal(r.origin, 'https://review.example.org');
});
test('http only for localhost / 127.0.0.1', () => {
  const dev = { allowLocal: true };
  assert.equal(validateServerUrl('http://127.0.0.1:8000', dev).ok, true);
  assert.equal(validateServerUrl('http://localhost:8000/app', dev).ok, true);
  assert.equal(validateServerUrl('http://127.0.0.1:8000', dev).local, true);
  assert.equal(validateServerUrl('https://example.org', dev).local, false);
  for (const bad of ['http://example.org', 'http://localhost.evil.com', 'http://127.0.0.1.evil.com', 'http://10.0.0.5'])
    assert.equal(validateServerUrl(bad, dev).ok, false, bad);
});
test('local http is refused by default (packaged builds) without the developer flag', () => {
  for (const u of ['http://127.0.0.1:8000', 'http://localhost:8000/app'])
    for (const opts of [undefined, {}, { allowLocal: false }])
      assert.equal(validateServerUrl(u, opts).ok, false, u);
  assert.equal(validateServerUrl('https://localhost:8443').ok, true);
});
test('rejects invalid input', () => {
  for (const bad of ['', '   ', 'not a url', 'example.org', 'ftp://x.org', 'file:///etc/passwd', 'javascript:alert(1)',
    'https://user:pw@example.org', 'http://localhost@evil.com', 'https://exa mple.org', null, undefined, 5, 'https://' + 'a'.repeat(3000)])
    assert.equal(validateServerUrl(bad).ok, false, String(bad));
});
test('external openable only for https', () => {
  assert.equal(isExternalOpenable('https://example.org/x'), true);
  for (const bad of ['http://example.org', 'file:///x', 'javascript:1', 'mailto:a@b.c', 'https://u:p@x.org', 'x', 5])
    assert.equal(isExternalOpenable(bad), false, String(bad));
});

test('the app opens at /app/ whatever path was typed (the old page addresses are redirects now)', () => {
  const { appUrl } = require('../../src/lib/url');
  assert.equal(appUrl('https://review.example.org/'), 'https://review.example.org/app/');
  assert.equal(appUrl('https://review.example.org/login.html?next=/x#y'), 'https://review.example.org/app/');
  assert.equal(appUrl('http://localhost:8000/app'), 'http://localhost:8000/app/');
});
