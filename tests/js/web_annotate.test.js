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

// ---------------------------------------------------------------- 'looks like' suggestions (task A5)
const SUGG = { candidates: [{ key: 'ka', name: 'Kay Alpha', crop: 'c1_0' }, { key: 'kb', name: 'Kay Beta', crop: 'c2_0' }], filename: { key: 'kf', name: 'Fay File' }, caption_name: 'Cap Name' };
const mkFace = () => ({ face_id: 'img1_0', source: 'model', model_face_id: 'img1_0', status: 'pending', x: 10, y: 10, w: 100, h: 100, person_name: '', certainty: '', evidence: '' });

test('suggestion entries: lookup by model face, nothing for manual boxes or missing entries', () => {
  const sug = { img1_0: SUGG };
  assert.equal(AC.suggestEntry(sug, mkFace()), SUGG);
  assert.equal(AC.suggestEntry(sug, Object.assign(mkFace(), { source: 'manual' })), null);
  assert.equal(AC.suggestEntry({}, mkFace()), null);
  assert.equal(AC.suggestEntry(null, mkFace()), null);
  assert.equal(AC.hasSuggestions(SUGG), true);
  assert.equal(AC.hasSuggestions({ candidates: [], filename: null, caption_name: '' }), false);
});

// ---------------------------------------------------------------- caption on the photo (task A6)
const CAP = (link) => ({ url: '/media/caption/img1_cap0', link: link });

test('caption crop: shown for typed and handwritten captions, note text never carries machine text', () => {
  const typed = { candidates: [], filename: null, caption_name: 'Cap Name', caption: CAP('linked') };
  const hand = { candidates: [], filename: null, caption_name: '', caption: CAP('linked') };
  const amb = { candidates: [], filename: null, caption_name: '', caption: CAP('ambiguous') };
  assert.deepEqual([AC.hasCaption(typed), AC.hasCaption(hand), AC.hasCaption(amb), AC.hasCaption(SUGG), AC.hasCaption(null)], [true, true, true, false, false]);
  assert.equal(AC.captionNote(typed).kind, 'typed');
  assert.match(AC.captionNote(typed).text, /machine reading/);
  assert.equal(AC.captionNote(hand).kind, 'read');
  assert.match(AC.captionNote(hand).text, /Read the caption yourself/);
  assert.equal(AC.captionNote(amb).kind, 'ambiguous');
  assert.match(AC.captionNote(amb).text, /neighbouring face/);
  for (const e of [typed, hand, amb]) assert.equal(AC.captionNote(e).text.indexOf('Cap Name'), -1);
  assert.deepEqual(AC.captionNote(SUGG), { kind: '', text: '' });
  // a crop alone does not make a 'looks like' box; a typed name does
  assert.equal(AC.hasSuggestions(hand), false);
  assert.equal(AC.hasSuggestions(typed), true);
});

test('typed caption name keeps the same Yes / Not them semantics as the other suggestions; a crop-only face has no caption answer', () => {
  const typed = { candidates: [], filename: null, caption_name: 'Cap Name', caption: CAP('linked') };
  const f = mkFace();
  assert.equal(AC.answerSuggestion(f, typed, { type: 'caption' }), true);
  assert.deepEqual([f.person_name, f.sg.action, f.sg.accepted_source, f.sg.accepted_key], ['Cap Name', 'accepted', 'caption', '']);
  assert.equal(AC.answerSuggestion(f, typed, { type: 'notthem' }), true);
  assert.deepEqual([f.person_name, f.sg.action], ['', 'rejected_all']);
  const hand = { candidates: [], filename: null, caption_name: '', caption: CAP('linked') };
  const g = mkFace();
  assert.equal(AC.answerSuggestion(g, hand, { type: 'caption' }), false);      // handwriting has no machine reading to accept
  assert.equal(g.sg, undefined);
  assert.equal(AC.nameFieldEdited(g, hand, 'Read By Me'), true);               // the reviewer types what they read
  assert.deepEqual([g.sg.action, g.sg.typed_name], ['typed', 'Read By Me']);
});

test('answering suggestions sets name and answer, one click each', () => {
  const f = mkFace();
  assert.equal(AC.answerSuggestion(f, SUGG, { type: 'candidate', key: 'kb' }), true);
  assert.deepEqual(f.sg, { action: 'accepted', accepted_key: 'kb', accepted_source: 'looks_like', typed_name: '' });
  assert.equal(f.person_name, 'Kay Beta');
  assert.equal(AC.answerSuggestion(f, SUGG, { type: 'candidate', key: 'kb' }), false);   // same answer: nothing changes (no extra save)
  assert.equal(AC.answerSuggestion(f, SUGG, { type: 'candidate', key: 'nobody' }), false);  // not offered
  AC.answerSuggestion(f, SUGG, { type: 'filename' });
  assert.deepEqual([f.sg.accepted_source, f.sg.accepted_key, f.person_name], ['filename', 'kf', 'Fay File']);
  AC.answerSuggestion(f, SUGG, { type: 'caption' });
  assert.deepEqual([f.sg.accepted_source, f.sg.accepted_key, f.person_name], ['caption', '', 'Cap Name']);
  AC.answerSuggestion(f, SUGG, { type: 'notthem' });
  assert.deepEqual([f.sg.action, f.person_name], ['rejected_all', '']);                    // the name that came from a suggestion is withdrawn
  AC.answerSuggestion(f, SUGG, { type: 'typed', name: '  Someone Else ' });
  assert.deepEqual([f.sg.action, f.sg.typed_name, f.person_name], ['typed', 'Someone Else', 'Someone Else']);
  AC.answerSuggestion(f, SUGG, { type: 'skip' });
  assert.deepEqual([f.sg.action, f.person_name], ['skipped', 'Someone Else']);              // a typed name is never silently dropped by Skip
  assert.equal(AC.answerSuggestion(mkFace(), null, { type: 'skip' }), false);
});

test('editing the name field of a face with suggestions is a typed answer; clearing withdraws it', () => {
  const f = mkFace();
  AC.answerSuggestion(f, SUGG, { type: 'candidate', key: 'ka' });
  assert.equal(AC.nameFieldEdited(f, SUGG, 'Kay Alpha Jr'), true);
  assert.deepEqual([f.sg.action, f.sg.typed_name], ['typed', 'Kay Alpha Jr']);
  assert.equal(AC.nameFieldEdited(f, SUGG, ''), true);
  assert.equal(f.sg, undefined);
  assert.equal(AC.nameFieldEdited(f, null, 'x'), false);                                   // no suggestions for this face: plain field
});

test('answers survive the record <-> body round trip; faces without answers are unchanged', () => {
  const rec = { image_decision: 'done', skip_reason: '', updated_at: 't', faces: [
    { face_id: 'img1_0', source: 'model', model_face_id: 'img1_0', status: 'accepted', x: 1, y: 2, w: 30, h: 40, person_name: 'Kay Beta', certainty: '', evidence: '', edited: 0,
      suggest: { action: 'accepted', accepted_key: 'kb', accepted_source: 'looks_like', typed_name: '' } },
    { face_id: 'img1_1', source: 'model', model_face_id: 'img1_1', status: 'rejected', x: 5, y: 6, w: 30, h: 40, person_name: '', certainty: '', evidence: '', edited: 0, suggest: null }] };
  const img = AC.recordToImage(rec);
  assert.equal(img.faces[0].sg.accepted_key, 'kb');
  assert.equal('sg' in img.faces[1], false);
  const body = AC.imageToBody(img);
  assert.deepEqual(body.faces[0].suggest, { action: 'accepted', accepted_key: 'kb', accepted_source: 'looks_like', typed_name: '' });
  assert.equal('suggest' in body.faces[1], false);                    // byte-identical request for faces that have no answer
  assert.equal(JSON.stringify(JSON.parse(JSON.stringify(img))), JSON.stringify(img));   // undo snapshots (JSON) keep the answer
});

test('describeAnswer and progress text per set', () => {
  assert.match(AC.describeAnswer(SUGG, { action: 'accepted', accepted_key: 'ka', accepted_source: 'looks_like', typed_name: '' }), /that is Kay Alpha \(looks-like/);
  assert.match(AC.describeAnswer(SUGG, { action: 'accepted', accepted_key: 'kf', accepted_source: 'filename', typed_name: '' }), /Fay File.*file name/);
  assert.match(AC.describeAnswer(SUGG, { action: 'rejected_all' }), /none of these/);
  assert.equal(AC.describeAnswer(SUGG, null), '');
  const p = { blind: { total: 0, done: 0, skipped: 0 }, assisted: { total: 59, done: 3, skipped: 0 } };
  assert.equal(AC.progressText(p, 'groups'), 'Groups set: Assisted 3/59');
  assert.equal(AC.progressText({ blind: { total: 3, done: 1, skipped: 0 }, assisted: { total: 4, done: 2, skipped: 0 } }, 'pilot'), 'Blind 1/3 | Assisted 2/4');
});
