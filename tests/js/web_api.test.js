'use strict';
// node --test tests/js : api.js (CSRF, 401/403/429/422), savequeue.js (retry, backoff, persistence), webcore.js helpers.
const test = require('node:test'), assert = require('node:assert');
const path = require('path');
const S = path.resolve(__dirname, '..', '..', 'review_server', 'static', 'js');
const { createApi, safeNext, ApiError, formatWait } = require(path.join(S, 'api.js'));
const { createSaveQueue, STORE_KEY } = require(path.join(S, 'savequeue.js'));
const WC = require(path.join(S, 'webcore.js'));
const RL = require(path.join(S, 'reviewlogic.js'));

function resp(status, body, headers) {
  const h = new Map(Object.entries(headers || {}).map(([k, v]) => [k.toLowerCase(), v]));
  return { status, ok: status >= 200 && status < 300, headers: { get: k => h.get(k.toLowerCase()) || null }, text: async () => (body === undefined ? '' : (typeof body === 'string' ? body : JSON.stringify(body))) };
}
function mockFetch(handler) {
  const calls = [];
  const f = async (url, init) => { calls.push({ url, init, headers: init.headers }); return handler(url, init, calls.length); };
  f.calls = calls; return f;
}
const loc = (p, s) => ({ pathname: p || '/review.html', search: s || '', assigned: [], assign(u) { this.assigned.push(u); } });
const ME = { user: { id: 1, username: 'a', role: 'reviewer' }, csrf: 'TOK1', must_change: false };

test('safeNext only allows same-site absolute paths', () => {
  assert.equal(safeNext('/review.html?x=1'), '/review.html?x=1');
  for (const bad of ['//evil.com', 'https://evil.com', '/\\evil.com', 'javascript:alert(1)', '', null, undefined, 'review.html', '/a\nb', '/login.html', '/'])
    assert.equal(safeNext(bad), 'home.html', String(bad));
});

test('requests send credentials and, for writes only, the CSRF token from /api/me (kept in memory)', async () => {
  const f = mockFetch(async (u, i) => u === '/api/me' ? resp(200, ME) : resp(200, { ok: true }));
  const api = createApi({ fetch: f, location: loc() });
  await api.packageInfo();
  assert.equal(f.calls[0].init.credentials, 'same-origin');
  assert.equal(f.calls[0].headers['X-CSRF-Token'], undefined);
  await api.putDecision('pair', 'P1', { decision: 'same' });
  const put = f.calls.find(c => c.init.method === 'PUT');
  assert.equal(put.headers['X-CSRF-Token'], 'TOK1');
  assert.equal(put.url, '/api/decisions/pair/P1');
  assert.equal(put.headers['Content-Type'], 'application/json');
  assert.ok(!put.url.includes('TOK1') && !JSON.stringify(put.init.body).includes('TOK1'));
});

test('401 redirects to login keeping the target; the login call itself does not redirect', async () => {
  const l = loc('/admin.html', '?a=1');
  const api = createApi({ fetch: mockFetch(async () => resp(401, { error: { code: 'unauthenticated', message: 'x' } })), location: l });
  await assert.rejects(api.progress(), e => e.status === 401);
  assert.deepEqual(l.assigned, ['login.html?next=' + encodeURIComponent('/admin.html?a=1')]);
  const l2 = loc();
  const api2 = createApi({ fetch: mockFetch(async () => resp(401, { error: { code: 'invalid_credentials', message: 'Invalid username or password.' } })), location: l2 });
  await assert.rejects(api2.login('u', 'p'), e => e.status === 401 && e.message === 'Invalid username or password.');
  assert.equal(l2.assigned.length, 0);
});

test('login sends the password only in the JSON body', async () => {
  const f = mockFetch(async () => resp(200, { user: ME.user, csrf: 'C', must_change: true }));
  const api = createApi({ fetch: f, location: loc() });
  const j = await api.login('rev1', 'secret-pass-123');
  assert.equal(j.must_change, true);
  assert.ok(!f.calls[0].url.includes('secret'));
  assert.equal(JSON.parse(f.calls[0].init.body).password, 'secret-pass-123');
  assert.equal(api.csrf(), 'C');
});

test('429 exposes retry time and a readable message', async () => {
  const api = createApi({ fetch: mockFetch(async () => resp(429, { error: { code: 'too_many_requests', message: 'x' } }, { 'Retry-After': '120' })), location: loc() });
  await assert.rejects(api.login('u', 'p'), e => e.status === 429 && e.retryAfter === 120 && /2 minutes/.test(e.message));
  assert.equal(formatWait(30), '30 seconds');
  assert.equal(formatWait(1), '1 second');
});

test('422 and 5xx become ApiError with the server message; network failure is status 0', async () => {
  let n = 0;
  const api = createApi({ fetch: mockFetch(async (u) => { if (u === '/api/me') return resp(200, ME); n++; if (n === 1) return resp(422, { error: { code: 'invalid_decision', message: 'Decision not allowed for this task.' } }); if (n === 2) return resp(500, '<html>boom</html>'); throw new TypeError('Failed to fetch'); }), location: loc() });
  await assert.rejects(api.putDecision('pair', 'P1', {}), e => e.status === 422 && e.code === 'invalid_decision' && /not allowed/.test(e.message));
  await assert.rejects(api.putDecision('pair', 'P1', {}), e => e.status === 500 && !/boom/.test(e.message));
  await assert.rejects(api.putDecision('pair', 'P1', {}), e => e.status === 0 && e.code === 'network');
});

test('403 on a write refreshes the CSRF token once and retries; password_change_required goes to the password page', async () => {
  let csrf = 'OLD', puts = 0;
  const f = mockFetch(async (u, i) => {
    if (u === '/api/me') return resp(200, Object.assign({}, ME, { csrf }));
    puts++;
    if (i.headers['X-CSRF-Token'] !== 'NEW') { csrf = 'NEW'; return resp(403, { error: { code: 'csrf_failed', message: 'bad' } }); }
    return resp(200, { ok: true });
  });
  const api = createApi({ fetch: f, location: loc() });
  assert.deepEqual(await api.putDecision('pair', 'P1', { decision: 'same' }), { ok: true });
  assert.equal(puts, 2);
  const l = loc('/review.html');
  const api2 = createApi({ fetch: mockFetch(async () => resp(403, { error: { code: 'password_change_required', message: 'x' } })), location: l });
  await assert.rejects(api2.progress(), e => e.status === 403);
  assert.deepEqual(l.assigned, ['password.html?next=' + encodeURIComponent('/review.html')]);
});

// ------------------------------------------------------------------ save queue
function timers() {
  const q = []; let t = 0;
  return { q, setTimeout: (fn, ms) => { const h = { fn, ms, at: t + ms }; q.push(h); return h; }, clearTimeout: h => { const i = q.indexOf(h); if (i >= 0) q.splice(i, 1); },
    now: () => t, async run() { const h = q.shift(); if (h) { t = Math.max(t, h.at); h.fn(); } await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r)); return h; } };
}
const mem = () => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; }, m }; };
const settle = async () => { for (let i = 0; i < 6; i++) await new Promise(r => setImmediate(r)); };
function fakeApi(script) { const log = []; return { log, putDecision: async (t, id, b) => { log.push(['put', t, id, b.decision]); return script(log.length); }, deleteDecision: async (t, id) => { log.push(['del', t, id]); return script(log.length); }, putComment: async (id, b) => { log.push(['comment', id]); return script(log.length); } }; }
const bad = (status, extra) => Object.assign(ApiError(status, 'x', 'msg' + status), extra || {});

test('queue saves in order and coalesces to the latest answer per item', async () => {
  const tm = timers(), api = fakeApi(() => ({})), sq = createSaveQueue({ api, userId: 1, storage: null, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'same' } });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'different' } });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P2', body: { decision: 'skip' } });
  assert.equal(sq.status().pending, 2);
  await tm.run(); await settle();
  assert.deepEqual(api.log, [['put', 'pair', 'P1', 'different'], ['put', 'pair', 'P2', 'skip']]);
  assert.equal(sq.status().state, 'idle'); assert.equal(sq.status().saved, 2);
});

test('network failure keeps the answer, retries with growing backoff, then succeeds', async () => {
  const tm = timers(); let fail = 3;
  const api = fakeApi(() => { if (fail-- > 0) throw bad(0); return {}; });
  const sq = createSaveQueue({ api, userId: 1, storage: null, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'same' } });
  await tm.run(); await settle();
  assert.equal(sq.status().state, 'retrying'); assert.equal(sq.status().netdown, true); assert.equal(sq.status().pending, 1);
  assert.equal(tm.q[0].ms, 1000);
  await tm.run(); await settle(); assert.equal(tm.q[0].ms, 2000);
  await tm.run(); await settle(); assert.equal(tm.q[0].ms, 4000);
  await tm.run(); await settle();
  assert.equal(sq.status().state, 'idle'); assert.equal(api.log.length, 4);
});

test('going back online retries immediately instead of waiting for the backoff', async () => {
  const tm = timers(); let fail = 1;
  const api = fakeApi(() => { if (fail-- > 0) throw bad(0); return {}; });
  const sq = createSaveQueue({ api, userId: 1, storage: null, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'same' } });
  await tm.run(); await settle();
  sq.setOnline(false); sq.setOnline(true);
  assert.equal(tm.q[0].ms, 0);
  await tm.run(); await settle();
  assert.equal(sq.status().pending, 0);
});

test('429 waits for Retry-After; 422 is reported and not retried; 5xx retries', async () => {
  const tm = timers(); const seq = [bad(429, { retryAfter: 45 }), bad(422), bad(503), null];
  const api = fakeApi(() => { const e = seq.shift(); if (e) throw e; return {}; });
  const sq = createSaveQueue({ api, userId: 1, storage: null, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'same' } });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P2', body: { decision: 'same' } });
  await tm.run(); await settle();
  assert.equal(tm.q[0].ms, 45000);
  await tm.run(); await settle();                 // P1 retried: 422 -> failed, P2 next: 503 -> retry
  assert.equal(sq.status().failed.length, 1); assert.equal(sq.status().failed[0].key, 'pair|P1');
  assert.equal(sq.status().state, 'failed');
  assert.equal(sq.status().pending, 1);
  await tm.run(); await settle();
  assert.equal(sq.status().pending, 0);
});

test('delete of something the server never had counts as saved (404)', async () => {
  const tm = timers(), api = fakeApi(() => { throw bad(404); });
  const sq = createSaveQueue({ api, userId: 1, storage: null, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'delete', task: 'pair', id: 'P1' });
  await tm.run(); await settle();
  assert.equal(sq.status().pending, 0); assert.equal(sq.status().failed.length, 0);
});

test('401 pauses the queue and keeps answers in sessionStorage; same user restores them, another user does not', async () => {
  const tm = timers(), st = mem(); let unauth = true;
  const api = fakeApi(() => { if (unauth) throw bad(401); return {}; });
  const sq = createSaveQueue({ api, userId: 7, storage: st, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'same', note: 'n' } });
  await tm.run(); await settle();
  assert.equal(sq.status().state, 'paused');
  const saved = JSON.parse(st.m[STORE_KEY]);
  assert.equal(saved.user, '7'); assert.equal(saved.items.length, 1);
  assert.ok(!JSON.stringify(saved).match(/csrf|password/i));
  unauth = false;
  const other = createSaveQueue({ api, userId: 8, storage: st, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  assert.equal(other.restore(), 0);
  const again = createSaveQueue({ api, userId: 7, storage: st, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  assert.equal(again.restore(), 1);
  await tm.run(); await settle();
  assert.equal(again.status().pending, 0); assert.equal(st.m[STORE_KEY], undefined);
});

test('queue works when sessionStorage throws', async () => {
  const tm = timers(), st = { getItem() { throw new Error('no'); }, setItem() { throw new Error('no'); }, removeItem() { throw new Error('no'); } };
  const api = fakeApi(() => ({})), sq = createSaveQueue({ api, userId: 1, storage: st, setTimeout: tm.setTimeout, clearTimeout: tm.clearTimeout, now: tm.now });
  sq.enqueue({ op: 'put', task: 'pair', id: 'P1', body: { decision: 'same' } });
  await tm.run(); await settle();
  assert.equal(sq.status().pending, 0); assert.equal(sq.restore(), 0);
});

// ------------------------------------------------------------------ webcore + logic copy
test('webcore: record mapping, media urls, indicator text, password generator', () => {
  const S0 = RL.newState(); S0.reviewer = 'rev1';
  const r = RL.setDecision(S0, { task: 'label', item_id: 'imgA', decision: 'wrong', note: 'n', face_id: 'f1', corrected_name: 'Z' }, '2026-01-01T00:00:00Z', '');
  assert.deepEqual(WC.toBody(r), { decision: 'wrong', note: 'n', details_used: false, client_ts: '2026-01-01T00:00:00Z', face_id: 'f1', corrected_name: 'Z' });
  const back = WC.fromServer('label', 'imgA', { decision: 'wrong', note: 'n', details_used: 1, face_id: 'f1', corrected_name: 'Z', client_ts: 'T' }, 'rev1');
  assert.equal(back.details_used, 1); assert.equal(back.item_id, 'imgA');
  assert.equal(WC.mediaUrl('thumb', 'a/../b?x'), '/media/thumb/a%2F..%2Fb%3Fx');
  assert.equal(WC.saveView({ state: 'idle', pending: 0, failed: [] }, true, 0).text, 'All answers saved');
  assert.equal(WC.saveView({ state: 'saving', pending: 1, failed: [] }, true, 0).cls, 'saving');
  assert.match(WC.saveView({ state: 'retrying', pending: 2, failed: [], nextRetryAt: 5000 }, true, 1000).text, /2 waiting.*4 s/);
  assert.equal(WC.saveView({ state: 'idle', pending: 0, failed: [] }, false, 0).cls, 'retrying');
  assert.equal(WC.saveView({ state: 'failed', pending: 0, failed: [{ message: 'nope' }] }, true, 0).cls, 'failed');
  const crypto = require('crypto');
  const pws = new Set(); for (let i = 0; i < 50; i++) { const p = WC.genPassword(n => crypto.randomBytes(n)); assert.equal(p.length, 20); assert.match(p, /^[A-HJ-NP-Za-km-z2-9]+$/); pws.add(p); }
  assert.equal(pws.size, 50);
});

test('logic copy: undo and details flag work as in the offline page', () => {
  const s = RL.newState(); s.reviewer = 'u';
  RL.markDetails(s, 'pair', 'P1');
  RL.setDecision(s, { task: 'pair', item_id: 'P1', decision: 'same' }, 't', '');
  assert.equal(s.decisions['pair|P1'].details_used, 1);
  assert.equal(RL.undo(s), 'pair|P1'); assert.equal(s.decisions['pair|P1'], undefined);
});

test('explore calls are read-only GETs with encoded ids and parameters; empty text parameters are left out', async () => {
  const f = mockFetch(async () => resp(200, { items: [] }));
  const api = createApi({ fetch: f, location: loc() });
  await api.explore.browse({ q: 'ada lovelace', album: '', has_suggestions: 1, offset: 0, limit: 90 });
  await api.explore.people({ q: 'x&y', limit: 60 });
  await api.explore.albums();
  await api.explore.photo('a/b c');
  await api.explore.similar('img1', { face: 'img1_0', limit: 12 });
  await api.explore.graph({ center: 'p:ada lovelace', depth: 2, min_score: 0.3, show: 'proposed,confirmed', album: '' });
  assert.deepEqual(f.calls.map(c => c.url), [
    '/api/browse?q=ada%20lovelace&has_suggestions=1&offset=0&limit=90',
    '/api/browse/people?q=x%26y&limit=60',
    '/api/browse/albums',
    '/api/photo/a%2Fb%20c',
    '/api/photo/img1/similar?face=img1_0&limit=12',
    '/api/graph?center=p%3Aada%20lovelace&depth=2&min_score=0.3&show=proposed%2Cconfirmed'
  ]);
  assert.ok(f.calls.every(c => c.init.method === 'GET' && !c.headers['X-CSRF-Token']), 'no CSRF header, no writes');
});

test('names() reads /api/names with a plain GET (no CSRF header, no body)', async () => {
  const f = mockFetch(async () => resp(200, { names: [{ name: 'A B', count: 2 }], total: 1 }));
  const api = createApi({ fetch: f, location: loc() });
  const j = await api.names();
  assert.equal(j.names[0].name, 'A B');
  assert.equal(f.calls[0].url, '/api/names');
  assert.equal(f.calls[0].init.method, 'GET');
  assert.equal(f.calls[0].headers['X-CSRF-Token'], undefined);
});
