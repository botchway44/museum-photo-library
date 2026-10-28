'use strict';
// node --test tests/js : never-lose-work helpers of the web face-labelling page (flagging, failure text) and the save queue's
// coalescing, which is what keeps autosave under the server's per-user write limit.
const test = require('node:test'), assert = require('node:assert');
const path = require('path');
const S = path.resolve(__dirname, '..', '..', 'review_server', 'static', 'js');
const AC = require(path.join(S, 'annotatecore.js'));
const SQ = require(path.join(S, 'savequeue.js'));

test('isStarted: boxes but no decision', () => {
  assert.equal(AC.isStarted('', 2), true);
  assert.equal(AC.isStarted('', 0), false);
  assert.equal(AC.isStarted('done', 2), false);
  assert.equal(AC.isStarted('skip', 2), false);
});

test('started filter and progress text count only images with boxes and no decision', () => {
  assert.equal(AC.matchesFilter('', 'started', 3), true);
  assert.equal(AC.matchesFilter('', 'started', 0), false);
  assert.equal(AC.matchesFilter('done', 'started', 3), false);
  assert.equal(AC.matchesFilter('', 'unannotated'), true);   // the old two-argument form is unchanged
  const entries = [{ id: 'a' }, { id: 'b' }, { id: 'c' }, { id: 'd', blind: true, unlocked: false }];
  const dec = { 'b|assisted': 'done' }, faces = { 'a|assisted': 2, 'b|assisted': 1, 'c|assisted': 0, 'd|blind': 3 };
  const p = AC.localProgress(entries, (id, m) => dec[id + '|' + m] || '', (id, m) => faces[id + '|' + m] || 0);
  assert.equal(p.started, 2);                                // a and d (the blind pass counts for a blind-subset image still locked)
  assert.match(AC.progressText(p, 'pilot'), /\| 2 with boxes not marked done$/);
  const p0 = AC.localProgress(entries, () => '');
  assert.equal(p0.started, 0);
  assert.doesNotMatch(AC.progressText(p0, 'pilot'), /not marked done/);
});

test('failure text is loud, names the count, and is empty when nothing failed', () => {
  assert.equal(AC.failureText([]), '');
  assert.equal(AC.failureText(null), '');
  assert.match(AC.failureText([{ key: 'assisted|x', message: 'Too many saves' }]), /^NOT SAVED: 1 image was refused by the server \(Too many saves\)\. Press Retry/);
  assert.match(AC.failureText([{ key: 'a', message: '' }, { key: 'b', message: 'x' }]), /2 images were refused.*unknown reason/);
  assert.match(AC.saveText({ cls: 'failed', text: 'Not saved: boom' }, 0, false).text, /^Failed - Not saved: boom \(press Retry\)$/);
  assert.equal(AC.saveText({ cls: 'saved', text: 'All answers saved' }, 0, false).text, 'All answers saved');
});

test('autosave bursts are coalesced: 300 edits of one image while a save is in flight send at most two requests', async () => {
  const sent = [];
  let release;
  const api = { putDecision: (task, id, body) => { sent.push(body.n); return new Promise((r) => { release = r; }); }, deleteDecision: async () => {}, putComment: async () => {} };
  const timers = [];
  const q = SQ.createSaveQueue({ api, userId: '1', storage: null, setTimeout: (fn) => { timers.push(fn); return timers.length; }, clearTimeout: () => {} });
  q.enqueue({ op: 'put', task: 'assisted', id: 'img', body: { n: 0 } });
  timers.shift()();                                          // first send starts
  for (let i = 1; i <= 300; i++) q.enqueue({ op: 'put', task: 'assisted', id: 'img', body: { n: i } });
  assert.equal(q.pending().length, 1);                       // one entry for the image, holding only the latest state
  release(); await new Promise((r) => setImmediate(r));
  assert.deepEqual(sent, [0, 300]);                          // 2 requests, the second carries the final state
  release(); await new Promise((r) => setImmediate(r));
  assert.equal(q.status().pending, 0);
  assert.equal(q.status().state, 'idle');
});

test('a refused save is reported as failed, and re-enqueueing the image clears the failure', async () => {
  const calls = [];
  const api = { putDecision: (t, id) => { calls.push(id); const e = new Error('Too many saves'); e.status = 422; return Promise.reject(e); }, deleteDecision: async () => {}, putComment: async () => {} };
  const timers = [];
  const q = SQ.createSaveQueue({ api, userId: '1', storage: null, setTimeout: (fn) => { timers.push(fn); return timers.length; }, clearTimeout: () => {} });
  q.enqueue({ op: 'put', task: 'assisted', id: 'img', body: {} });
  timers.shift()(); await new Promise((r) => setImmediate(r));
  let st = q.status();
  assert.equal(st.state, 'failed'); assert.equal(st.failed.length, 1); assert.equal(st.failed[0].key, 'assisted|img');
  q.enqueue({ op: 'put', task: 'assisted', id: 'img', body: {} });          // what the Retry button does
  assert.equal(q.status().failed.length, 0);
  assert.equal(q.status().pending, 1);
});
