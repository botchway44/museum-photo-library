'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { decideExternal, confirmDialogOptions, handleExternal } = require('../../src/lib/external');

const policy = { serverHost: 'review.example.org', allowHosts: ['docs.example.org'] };

test('server host and allow-listed hosts open directly', () => {
  assert.equal(decideExternal('https://review.example.org:8443/x', policy).action, 'open');
  assert.equal(decideExternal('https://REVIEW.example.org/', policy).action, 'open');
  assert.equal(decideExternal('https://docs.example.org/a?b=1', policy).action, 'open');
});
test('everything else over https needs confirmation; lookalikes do not match', () => {
  for (const u of ['https://example.org/', 'https://review.example.org.evil.com/', 'https://evilreview.example.org/',
    'https://sub.docs.example.org/', 'https://review.example.org./', 'https://xn--exmple-cua.org/'])
    assert.equal(decideExternal(u, policy).action, 'confirm', u);
  assert.equal(decideExternal('https://docs.example.org/', { serverHost: 'review.example.org' }).action, 'confirm', 'default allow-list is empty');
  assert.equal(decideExternal('https://review.example.org/', {}).action, 'confirm');
});
test('non-https, credentials and malformed input are rejected', () => {
  for (const u of ['http://review.example.org/', 'javascript:alert(1)', 'file:///etc/passwd', 'mailto:a@b.c', 'data:text/html,x',
    'ftp://x.org', 'https://user:pw@review.example.org/', 'https://user@docs.example.org/', 'https://:pw@x.org/',
    'https://exa mple.org', 'https://x.org/\nfoo', '', 'x', 'https://', null, undefined, 5, {}, 'https://' + 'a'.repeat(3000)])
    assert.equal(decideExternal(u, policy).action, 'reject', String(u));
});
test('dialog defaults to Cancel and shows the full URL', () => {
  const url = 'https://example.org/path/with/a/very/long/tail?token=abc&x=' + 'y'.repeat(300);
  const o = confirmDialogOptions(url);
  assert.deepEqual(o.buttons, ['Cancel', 'Open in browser']);
  assert.equal(o.defaultId, 0);
  assert.equal(o.cancelId, 0);
  assert.ok(o.detail.includes(url));
  assert.ok(!/xn--/.test(o.detail));
  assert.match(confirmDialogOptions('https://xn--exmple-cua.org/').detail, /xn--/);
});

function io(choice) {
  const calls = { confirm: [], open: [] };
  return {
    calls,
    confirm: async (o) => { calls.confirm.push(o); return typeof choice === 'function' ? choice() : choice; },
    open: async (u) => { calls.open.push(u); },
  };
}
test('trusted host opens without a prompt', async () => {
  const t = io(1);
  assert.equal(await handleExternal('https://docs.example.org/x', policy, t), 'opened');
  assert.equal(t.calls.confirm.length, 0);
  assert.deepEqual(t.calls.open, ['https://docs.example.org/x']);
});
test('untrusted host: Cancel / dismiss / unknown choice never opens; explicit choice opens', async () => {
  for (const c of [0, -1, undefined, 2]) {
    const t = io(c);
    assert.equal(await handleExternal('https://example.org/', policy, t), 'cancelled');
    assert.equal(t.calls.confirm.length, 1);
    assert.deepEqual(t.calls.open, []);
  }
  const t = io(1);
  assert.equal(await handleExternal('https://example.org/', policy, t), 'opened');
  assert.deepEqual(t.calls.open, ['https://example.org/']);
});
test('rejected URLs show no dialog and open nothing', async () => {
  const t = io(1);
  assert.equal(await handleExternal('http://example.org/', policy, t), 'rejected');
  assert.equal(await handleExternal('https://u:p@example.org/', policy, t), 'rejected');
  assert.equal(t.calls.confirm.length + t.calls.open.length, 0);
});
test('only one prompt at a time', async () => {
  const busy = { v: false };
  let release; const gate = new Promise((r) => { release = r; });
  const t1 = { ...io(() => 1), busy, confirm: async () => { await gate; return 1; } };
  const first = handleExternal('https://example.org/1', policy, t1);
  const t2 = { ...io(1), busy };
  assert.equal(await handleExternal('https://example.org/2', policy, t2), 'busy');
  assert.equal(t2.calls.open.length, 0);
  release();
  assert.equal(await first, 'opened');
  assert.equal(busy.v, false);
});
test('a failing dialog releases the lock', async () => {
  const busy = { v: false };
  await assert.rejects(handleExternal('https://example.org/', policy, { busy, confirm: async () => { throw new Error('x'); }, open: async () => {} }));
  assert.equal(busy.v, false);
});
