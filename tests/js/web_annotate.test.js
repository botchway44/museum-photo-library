'use strict';
// node --test tests/js : the web face-labelling page's pure helpers (annotatecore.js) driving the web copy of AnnMath.
const test = require('node:test'), assert = require('node:assert');
const path = require('path');
const S = path.resolve(__dirname, '..', '..', 'review_server', 'static', 'js');
const AC = require(path.join(S, 'annotatecore.js'));
const M = require(path.join(S, 'annmath.js'));
const Orig = require(path.resolve(__dirname, '..', '..', 'cv_experiments', 'js', 'annmath.js'));

const entry = (o) => Object.assign({ id: 'img1', blind: false, unlocked: false, category: 'album', album: 'A', w: 400, h: 300, dw: 200, dh: 150, scale: 0.5 }, o || {});
const detail = { image: { id: 'img1', category: 'album', album: 'A', w: 400, h: 300, dw: 200, dh: 150, scale: 0.5,
  faces: [{ id: 'img1_0', box: [10, 10, 100, 100], score: 0.9 }, { id: 'img1_1', box: [200, 10, 100, 100], score: 0.8 }] } };

test('the web copy of AnnMath exposes exactly the original API', () => {
  assert.deepEqual(Object.keys(M).sort(), Object.keys(Orig).sort());
  assert.equal(M.MAX_UNDO, 50);
  assert.equal(M.encodeCsv.toString(), Orig.encodeCsv.toString());
});

test('which pass is shown, and when it is read-only', () => {
  assert.equal(AC.viewMode(entry(), false), 'assisted');
  assert.equal(AC.viewMode(entry({ blind: true }), false), 'blind');
  assert.equal(AC.viewMode(entry({ blind: true }), true), 'blind');
  assert.equal(AC.viewMode(entry({ blind: true, unlocked: true }), false), 'assisted');
  assert.equal(AC.viewMode(entry({ blind: true, unlocked: true }), true), 'blind');
  assert.equal(AC.readOnly(entry({ blind: true, unlocked: true }), 'blind'), true);   // frozen
  assert.equal(AC.readOnly(entry({ blind: true, unlocked: false }), 'blind'), false);
  assert.equal(AC.readOnly(entry({ blind: true, unlocked: true }), 'assisted'), false);
  assert.equal(AC.readOnly(entry(), 'assisted'), false);
});

test('blind meta carries no model boxes even if the detail had some; assisted meta copies them', () => {
  assert.deepEqual(AC.metaFor(entry({ blind: true }), detail, 'blind').faces, []);
  const m = AC.metaFor(entry(), detail, 'assisted');
  assert.equal(m.faces.length, 2);
  assert.notEqual(m.faces[0].box, detail.image.faces[0].box);   // copied, not shared
  assert.deepEqual([m.w, m.h, m.dw, m.dh, m.scale, m.album], [400, 300, 200, 150, 0.5, 'A']);
  assert.equal(AC.metaFor(entry(), null, 'assisted').faces.length, 0);
});

test('server record <-> AnnMath image <-> request body', () => {
  const rec = { image_decision: 'skip', skip_reason: 'hard', updated_at: 'T1', faces: [
    { face_id: 'img1_0', source: 'model', model_face_id: 'img1_0', status: 'pending', x: 10, y: 10, w: 100, h: 100, person_name: '', certainty: '', evidence: '', edited: 0 },
    { face_id: 'img1_m1', source: 'manual', model_face_id: '', status: 'accepted', x: 5, y: 6, w: 20, h: 30, person_name: '<img src=x onerror=1>', certainty: 'probable', evidence: 'a\nb', edited: 1 }] };
  const img = AC.recordToImage(rec);
  assert.equal(img.decision, 'skip');
  assert.equal(img.updated_at, 'T1');
  assert.equal(img.faces[1].person_name, '<img src=x onerror=1>');   // kept as data
  const body = AC.imageToBody(img);
  assert.deepEqual(Object.keys(body).sort(), ['faces', 'image_decision', 'skip_reason']);
  assert.deepEqual(Object.keys(body.faces[0]).sort(), ['certainty', 'evidence', 'face_id', 'h', 'model_face_id', 'person_name', 'source', 'status', 'w', 'x', 'y']);
  assert.equal(body.faces[0].status, 'pending');
  assert.equal(body.skip_reason, 'hard');
  img.decision = 'done';
  assert.equal(AC.imageToBody(img).skip_reason, '');        // a reason only belongs to a skip
  assert.equal(AC.recordToImage({ faces: [{ face_id: 'x', source: 'manual', status: 'weird', x: 1, y: 1, w: 3, h: 3 }] }).faces[0].status, 'pending');
});

test('web flow on the AnnMath copy: blind draws only manual boxes; assisted needs every model box resolved; undo keeps 50 steps', () => {
  const state = M.newState(), hist = M.newHistory();
  const mb = AC.metaFor(entry({ blind: true }), detail, 'blind');
  const box = { x: 10, y: 10, w: 50, h: 50 };
  M.pushUndo(hist, state, 'img1');
  const f = M.addManual(state, mb, box, 'alice', '');
  assert.equal(f.face_id, 'img1_m1');                // the id pattern the server demands
  assert.equal(state.images.img1.updated_at, '');     // the server stamps updated_at, the client must not
  assert.equal(M.setDecision(state, mb, 'done', { history: hist, now: '' }).ok, true);
  assert.equal(AC.imageToBody(state.images.img1).faces.every((x) => x.source === 'manual'), true);

  const ma = AC.metaFor(entry(), detail, 'assisted'), sa = M.newState();
  M.getImage(sa, ma);
  assert.equal(M.setDecision(sa, ma, 'done', { now: '' }).ok, false);     // pending model boxes
  assert.equal(M.setFaceStatus(sa, ma, 0, 'accepted', { now: '' }).ok, true);
  assert.equal(M.setFaceStatus(sa, ma, 1, 'rejected', { now: '' }).ok, true);
  assert.equal(M.setDecision(sa, ma, 'done', { now: '' }).ok, true);
  assert.equal(AC.imageToBody(sa.images.img1).faces[1].status, 'rejected');

  const h2 = M.newHistory();
  for (let i = 0; i < 60; i++) M.pushUndo(h2, sa, 'img1');
  let n = 0; while (M.undo(h2, sa) !== null) n++;
  assert.equal(n, 50);
});

test('keys are off while typing in fields', () => {
  for (const t of ['INPUT', 'TEXTAREA', 'SELECT', 'input']) assert.equal(M.shouldIgnoreKey(t, false), true, t);
  assert.equal(M.shouldIgnoreKey('DIV', true), true);
  assert.equal(M.shouldIgnoreKey('BUTTON', false), false);
  assert.equal(M.shouldIgnoreKey('BODY', false), false);
});

test('conflict summaries, status text and progress', () => {
  const d = AC.describe({ image_decision: 'skip', skip_reason: 'hard', faces: [{ status: 'accepted', person_name: 'Ann' }, { status: 'rejected', person_name: '' }] });
  assert.equal(d.faces, 2);
  assert.match(d.text, /skip \(hard\), 2 box\(es\), 1 accepted, names: Ann/);
  assert.equal(AC.describe(null).text, 'no saved version');
  assert.match(AC.describeLocal({ decision: 'done', skip_reason: '', faces: [] }).text, /^done, 0 box/);
  assert.equal(AC.saveText({ cls: 'saved', text: 'All answers saved' }, 2, false).cls, 'failed');
  assert.match(AC.saveText({ cls: 'saved', text: 'x' }, 1, false).text, /1 image saved elsewhere/);
  assert.equal(AC.saveText({ cls: 'saved', text: 'x' }, 0, true).text, 'Saving...');
  assert.equal(AC.saveText({ cls: 'failed', text: 'bad' }, 0, true).cls, 'failed');
  const entries = [entry({ id: 'b1', blind: true, unlocked: true }), entry({ id: 'b2', blind: true }), entry({ id: 'p1' }), entry({ id: 'p2' })];
  const dec = { 'b1|blind': 'done', 'b1|assisted': 'skip', 'b2|blind': 'done', 'p1|assisted': 'done' };
  const p = AC.localProgress(entries, (id, mode) => dec[id + '|' + mode] || '');
  assert.deepEqual(p.blind, { total: 2, done: 2, skipped: 0 });
  assert.deepEqual(p.assisted, { total: 3, done: 1, skipped: 1 });   // b1 (unlocked) + p1 + p2
  assert.match(AC.progressText(p), /Blind 2\/2 \| Assisted 1\/3 \(skipped 1\)/);
  assert.equal(AC.matchesFilter('', 'unannotated'), true);
  assert.equal(AC.matchesFilter('done', 'unannotated'), false);
  assert.equal(AC.matchesFilter('skip', 'skip'), true);
  assert.equal(AC.matchesFilter('x', 'all'), true);
});

test('save queue keeps the face-labelling pending list under its own key (never mixes with the review page)', () => {
  const { createSaveQueue, STORE_KEY } = require(path.join(S, 'savequeue.js'));
  const mem = {};
  const storage = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = v; }, removeItem: (k) => { delete mem[k]; } };
  const never = () => new Promise(() => {});   // the sender never answers: the entry stays pending
  const api = { putDecision: never, deleteDecision: never, putComment: never };
  const q = createSaveQueue({ api, storage, userId: 7, storeKey: 'museum-annotate-pending-v1', setTimeout: () => 0, clearTimeout: () => {} });
  q.enqueue({ op: 'put', task: 'blind', id: 'img1', body: { image_decision: 'done', faces: [] } });
  assert.deepEqual(Object.keys(mem), ['museum-annotate-pending-v1']);
  assert.notEqual('museum-annotate-pending-v1', STORE_KEY);
  assert.deepEqual(q.pendingKeys(), ['blind|img1']);
  const q2 = createSaveQueue({ api, storage, userId: 7, storeKey: 'museum-annotate-pending-v1', setTimeout: () => 0, clearTimeout: () => {} });
  assert.equal(q2.restore(), 1);
  const q3 = createSaveQueue({ api, storage, userId: 7, setTimeout: () => 0, clearTimeout: () => {} });   // the review page's queue sees nothing
  assert.equal(q3.restore(), 0);
});
