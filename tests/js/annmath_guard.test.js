'use strict';
// Run: node --test tests/js   Tests the export guard of the local annotation page (and its verbatim copy in the web app).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const M = require(path.join(__dirname, '..', '..', 'cv_experiments', 'js', 'annmath.js'));
const W = require(path.join(__dirname, '..', '..', 'review_server', 'static', 'js', 'annmath.js'));

const mk = (id, faces, extra) => Object.assign({ id, category: 'album', album: '', w: 1000, h: 800, dw: 500, dh: 400, scale: 0.5, src: id + '.jpg',
  faces: (faces || []).map((b, i) => ({ id: id + '_' + i, box: b, score: 0.9 })) }, extra || {});
const BOX = [100, 50, 40, 60];
const METAS = [mk('a', [BOX]), mk('b', []), mk('c', []), mk('d', [BOX, [300, 300, 80, 80]]), mk('e', [], { blind: true }), mk('f', [])];

function scenario(M) {
  const st = M.newState();
  M.getImage(st, METAS[0]);                       // a: opened, model box pending      -> unresolved
  M.addManual(st, METAS[1], { x: 10, y: 10, w: 30, h: 30 }, 'r', '');  // b: a manual box -> withBoxes
  M.getImage(st, METAS[2]);                       // c: opened, no boxes at all          -> noBoxes
  M.getImage(st, METAS[3]);                       // d: opened, both model boxes rejected -> noBoxes
  M.setFaceStatus(st, METAS[3], 0, 'rejected', {}); M.setFaceStatus(st, METAS[3], 1, 'rejected', {});
  return st;                                      // e: locked blind-subset image; f: never opened
}

for (const [name, Mod] of [['local', M], ['web copy', W]]) {
  test(name + ': guardSummary buckets every unlocked image and counts locked ones apart', () => {
    const g = Mod.guardSummary(scenario(Mod), METAS);
    assert.deepEqual([g.total, g.locked, g.finished, g.notFinished], [5, 1, 0, 5]);
    assert.deepEqual(g.unresolved, ['a']);
    assert.deepEqual(g.withBoxes, ['b']);
    assert.deepEqual(g.noBoxes.sort(), ['c', 'd']);
    assert.deepEqual(g.unvisited, ['f']);
  });
}

test('done and skipped images are finished; reopening makes them unfinished again', () => {
  const st = scenario(M);
  assert.equal(M.setDecision(st, METAS[1], 'done', {}).ok, true);
  assert.equal(M.setDecision(st, METAS[2], 'skip', { reason: 'hard' }).ok, true);
  let g = M.guardSummary(st, METAS);
  assert.equal(g.finished, 2); assert.equal(g.notFinished, 3);
  M.setDecision(st, METAS[1], '', {});
  assert.equal(M.guardSummary(st, METAS).finished, 1);
});

test('applyGuardChoice only touches the chosen bucket and never an unvisited, unresolved or locked image', () => {
  const st = scenario(M);
  const r = M.applyGuardChoice(st, METAS, 'boxes-done', '2026-01-01T00:00:00Z', 'rev');
  assert.deepEqual([r.ok, r.changed], [true, 1]);
  assert.equal(st.images.b.decision, 'done');
  assert.equal(st.images.c.decision, ''); assert.equal(st.images.a.decision, '');
  assert.equal(st.images.f, undefined);      // unvisited stays absent
  assert.equal(st.images.e, undefined);      // locked stays absent
  const r2 = M.applyGuardChoice(st, METAS, 'nobox-skip', 'T', 'rev');
  assert.equal(r2.changed, 2);
  assert.deepEqual([st.images.c.decision, st.images.c.skip_reason, st.images.d.decision, st.images.d.skip_reason], ['skip', 'no-faces-visible', 'skip', 'no-faces-visible']);
  const st2 = scenario(M);
  const r3 = M.applyGuardChoice(st2, METAS, 'nobox-done', 'T', 'rev');
  assert.equal(r3.changed, 2); assert.equal(st2.images.c.decision, 'done'); assert.equal(st2.images.c.skip_reason, '');
  assert.equal(M.applyGuardChoice(st2, METAS, 'bogus', 'T', 'rev').ok, false);
  // the first summary now has only the unresolved and unvisited images left
  const g = M.guardSummary(st2, METAS);
  assert.deepEqual([g.unresolved, g.unvisited, g.withBoxes, g.noBoxes], [['a'], ['f'], ['b'], []]);
});

test('a guard choice leaves the exported CSV schema untouched and exports no row for an untouched image', () => {
  const st = scenario(M);
  M.applyGuardChoice(st, METAS, 'nobox-done', 'T', 'rev');
  const csv = M.encodeCsv(st, METAS, []);
  assert.equal(csv.split('\r\n')[0], M.FIELDS.join(','));
  const ids = csv.split('\r\n').slice(1).filter(Boolean).map((l) => l.split(',')[0]);
  assert.ok(ids.includes('c') && ids.includes('d') && ids.includes('b'));
  assert.ok(!ids.includes('f'));             // never opened: no row (unchanged behaviour)
  assert.ok(!ids.includes('e'));
});

test('bannerView: counts, last-export text, and escalation', () => {
  const g = { total: 10, locked: 0, notFinished: 4 };
  let v = M.bannerView(g, { at: '', changes: 0 }, 0);
  assert.equal(v.lines[0], '4 of 10 images not marked done or skipped');
  assert.equal(v.lines[1], 'Last exported: never');
  assert.equal(v.level, 'warn');
  v = M.bannerView(g, { at: '', changes: 3 }, 0);
  assert.match(v.lines[1], /never, 3 changes not exported/); assert.equal(v.level, 'alert');
  const at = new Date(2026, 0, 5, 9, 7).toISOString();
  v = M.bannerView({ total: 10, locked: 2, notFinished: 0 }, { at, changes: 1 }, 0);
  assert.equal(v.lines[1], 'Last exported: 09:07, 1 change since export');
  assert.match(v.lines[0], /0 of 10 images.*2 locked/); assert.equal(v.level, 'warn');
  assert.equal(M.bannerView({ total: 3, locked: 0, notFinished: 0 }, { at, changes: 0 }, 0).level, 'ok');
  assert.equal(M.bannerView(g, { at, changes: 25 }, 0).level, 'alert');
});
