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
  assert.equal(validateServerUrl('http://127.0.0.1:8000').ok, true);
  assert.equal(validateServerUrl('http://localhost:8000/app').ok, true);
  for (const bad of ['http://example.org', 'http://localhost.evil.com', 'http://127.0.0.1.evil.com', 'http://10.0.0.5'])
    assert.equal(validateServerUrl(bad).ok, false, bad);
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
