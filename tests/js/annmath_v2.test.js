'use strict';
// Node tests for the schema-v2 features: zoom/pan round trips, small boxes, undo, state transitions,
// export header, import merge, blind lock. Run: node --test tests/js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const M = require(path.join(__dirname, '..', '..', 'cv_experiments', 'js', 'annmath.js'));

const near = (a, b, eps = 0.011) => assert.ok(Math.abs(a - b) <= eps, `${a} !~ ${b}`);
const META = [
  { id: 'aaaa', category: 'album', album: '', w: 3000, h: 2000, dw: 1600, dh: 1067, scale: 1600 / 3000, src: 'x',
    faces: [{ id: 'aaaa_0', box: [100, 50, 40, 60], score: 0.9 }, { id: 'aaaa_1', box: [300, 300, 80, 80], score: 0.6 }] },
  { id: 'bbbb', category: 'identified', album: '', w: 640, h: 480, dw: 640, dh: 480, scale: 1, src: 'y', faces: [] },
  { id: 'cccc', category: 'album', album: '', w: 640, h: 480, dw: 640, dh: 480, scale: 1, src: 'z', faces: [], blind: true },
];
const NOW = '2026-01-01T00:00:00.000Z';

test('schema fields match annotation_schema.json (single source of truth)', () => {
  const schema = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'cv_experiments', 'annotation_schema.json'), 'utf8'));
  assert.deepEqual(M.FIELDS, schema.fields);
  assert.deepEqual(M.REQUIRED_FIELDS, schema.required_fields);
  assert.deepEqual(M.SKIP_REASONS, schema.skip_reasons);
});

test('view round trip at several zooms, pans and container sizes (one conversion pair)', () => {
  const m = META[0];
  for (const [cw, ch] of [[1000, 700], [640, 900], [1900, 1100]]) {
    for (const zoom of [1, 1.5, 2.5, 8, 33, 40]) {
      let vs = M.newView(m);
      vs = M.zoomAt(m, vs, zoom, { x: cw * 0.3, y: ch * 0.4 }, cw, ch);
      vs = M.panBy(m, vs, 37, -22, cw, ch);
      const vp = M.viewParams(m, vs, cw, ch);
      // draw a box with two screen points, convert to original, back to screen
      const p0 = { x: cw * 0.45, y: ch * 0.4 }, p1 = { x: cw * 0.45 + 90, y: ch * 0.4 + 60 };
      const box = M.rectFromPoints(M.toOriginal(p0, vp.s, vp.pan), M.toOriginal(p1, vp.s, vp.pan), m.w, m.h);
      const back = M.toScreen(box, vp.s, vp.pan);
      const tol = 0.01 * vp.s + 1e-6; // 2-decimal rounding in original px
      near(back.x, p0.x, tol); near(back.y, p0.y, tol); near(back.w, 90, tol * 2); near(back.h, 60, tol * 2);
      // original -> screen -> original is exact up to float error
      const o = M.toOriginal(M.toScreen({ x: 1234.5, y: 987.25, w: 0, h: 0 }, vp.s, vp.pan), vp.s, vp.pan);
      near(o.x, 1234.5, 1e-6); near(o.y, 987.25, 1e-6);
    }
  }
});

test('zoomAt keeps the point under the cursor fixed; pan moves the image with the drag', () => {
  const m = META[0], cw = 1000, ch = 700, pt = { x: 400, y: 300 };
  let vs = M.newView(m);
  let vp = M.viewParams(m, vs, cw, ch);
  const o = M.toOriginal(pt, vp.s, vp.pan);
  for (const f of [2, 2, 2, 1.5]) {
    vs = M.zoomAt(m, vs, f, pt, cw, ch);
    vp = M.viewParams(m, vs, cw, ch);
    const sp = M.toScreen({ x: o.x, y: o.y, w: 0, h: 0 }, vp.s, vp.pan);
    near(sp.x, pt.x, 1e-6); near(sp.y, pt.y, 1e-6);
  }
  const before = M.toScreen({ x: 500, y: 500, w: 0, h: 0 }, vp.s, vp.pan);
  vs = M.panBy(m, vs, 50, 20, cw, ch);
  vp = M.viewParams(m, vs, cw, ch);
  const after = M.toScreen({ x: 500, y: 500, w: 0, h: 0 }, vp.s, vp.pan);
  near(after.x - before.x, 50, 1e-6); near(after.y - before.y, 20, 1e-6);
  // zoom out to 1 re-centres; limits are enforced
  vs = M.zoomAt(m, vs, 1e-6, pt, cw, ch);
  assert.deepEqual(vs, { zoom: 1, cx: 1500, cy: 1000 });
  assert.equal(M.zoomAt(m, vs, 1e6, pt, cw, ch).zoom, M.MAX_ZOOM);
});

test('at zoom 1 the image is centred and the scale equals the old fit scale', () => {
  const m = META[1], vp = M.viewParams(m, M.newView(m), 800, 600);
  near(vp.s, M.viewScale(1, M.fitFactor(640, 480, 792, 592)), 1e-12);
  const tl = M.toScreen({ x: 0, y: 0, w: m.w, h: m.h }, vp.s, vp.pan);
  near(tl.x + tl.w / 2, 400, 1e-9); near(tl.y + tl.h / 2, 300, 1e-9);
});

test('small boxes: handles move outside the box, body stays grabbable, tiny boxes get a minimum grab area', () => {
  const tiny = { x: 100, y: 100, w: 3, h: 3 }, s = 2; // 6x6 screen px
  const sb = M.toScreen(tiny, s);
  assert.ok(M.isSmall(sb));
  const hs = M.handlePositions(sb);
  assert.equal(hs.length, 4);
  hs.forEach((h) => assert.ok(h.x < sb.x || h.x > sb.x + sb.w, 'handle outside box (x)'));
  assert.equal(M.hitTest(tiny, { x: 203, y: 203 }, s, 7), 'move');     // centre
  assert.equal(M.hitTest(tiny, { x: 208, y: 208 }, s, 7), 'move');     // within the 14px grab area, not a handle
  const nw = hs.find((h) => h.name === 'nw');
  assert.equal(M.hitTest(tiny, { x: nw.x, y: nw.y }, s, 7), 'nw');
  assert.equal(M.hitTest(tiny, { x: 300, y: 300 }, s, 7), null);
  // large box keeps 8 on-edge handles
  assert.equal(M.handlePositions({ x: 0, y: 0, w: 100, h: 100 }).length, 8);
  // pickBox: tiny box inside a big one is reachable; handles of the selection win
  const faces = [{ x: 0, y: 0, w: 500, h: 500 }, tiny];
  assert.deepEqual(M.pickBox(faces, null, { x: 203, y: 203 }, s, { x: 0, y: 0 }), { i: 1, hit: 'move' });
  assert.deepEqual(M.pickBox(faces, null, { x: 600, y: 600 }, s, { x: 0, y: 0 }), { i: 0, hit: 'move' });
  assert.deepEqual(M.pickBox(faces, 1, { x: nw.x, y: nw.y }, s, { x: 0, y: 0 }), { i: 1, hit: 'nw' });
});

test('resizeBoxGrab: no jump on grab, same result as resizeBox when grabbed exactly on the edge', () => {
  const b = { x: 100, y: 100, w: 4, h: 4 };
  // grab the se handle 6 original px outside the corner, then move by +10,+10
  const start = { x: 110, y: 110 };
  const r = M.resizeBoxGrab(b, 'se', start, { x: 110, y: 110 }, 1000, 1000);
  assert.deepEqual(r, { x: 100, y: 100, w: 4, h: 4 });                       // no movement -> no change
  assert.deepEqual(M.resizeBoxGrab(b, 'se', start, { x: 120, y: 125 }, 1000, 1000), { x: 100, y: 100, w: 14, h: 19 });
  assert.deepEqual(M.resizeBoxGrab(b, 'nw', { x: 95, y: 95 }, { x: 90, y: 90 }, 1000, 1000), { x: 95, y: 95, w: 9, h: 9 });
  assert.deepEqual(M.resizeBoxGrab(b, 'e', { x: 104, y: 102 }, { x: 110, y: 999 }, 1000, 1000), M.resizeBox(b, 'e', 110, 999, 1000, 1000));
});

test('a tiny box can be moved and resized with the outside handle at high zoom (end to end maths)', () => {
  const m = META[0], cw = 1000, ch = 700;
  let vs = M.zoomAt(m, M.newView(m), 8, { x: 500, y: 350 }, cw, ch);
  const vp = M.viewParams(m, vs, cw, ch);
  const tiny = M.rectFromPoints(M.toOriginal({ x: 480, y: 330 }, vp.s, vp.pan), M.toOriginal({ x: 486, y: 336 }, vp.s, vp.pan), m.w, m.h);
  assert.ok(M.validBox(tiny), JSON.stringify(tiny));
  const moved = M.moveBox(tiny, 10 / vp.s, 0, m.w, m.h);
  near(M.toScreen(moved, vp.s, vp.pan).x - M.toScreen(tiny, vp.s, vp.pan).x, 10, 0.1 * vp.s);
  const sb = M.toScreen(tiny, vp.s, vp.pan), se = M.handlePositions(sb).find((h) => h.name === 'se');
  assert.equal(M.hitTest(tiny, { x: se.x, y: se.y }, vp.s, 7, vp.pan), 'se');
  const o = M.toOriginal({ x: se.x + 30, y: se.y + 30 }, vp.s, vp.pan);
  const r = M.resizeBox(tiny, 'se', o.x, o.y, m.w, m.h);
  assert.ok(r.w > tiny.w && r.h > tiny.h);
});

function fresh() { return { st: M.newState(), h: M.newHistory() }; }

test('done is not a toggle, needs no pending boxes, and re-open is a separate transition', () => {
  const { st, h } = fresh();
  assert.equal(M.setDecision(st, META[0], 'done', { history: h, now: NOW }).ok, false); // 2 pending
  assert.equal(M.getImage(st, META[0]).decision, '');
  M.setFaceStatus(st, META[0], 0, 'accepted', { history: h });
  M.setFaceStatus(st, META[0], 1, 'rejected', { history: h });
  assert.equal(M.setDecision(st, META[0], 'done', { history: h, now: NOW }).ok, true);
  assert.equal(M.setDecision(st, META[0], 'done', { history: h, now: NOW }).ok, true); // pressing again keeps done
  assert.equal(st.images.aaaa.decision, 'done');
  assert.equal(st.images.aaaa.updated_at, NOW);
  assert.equal(M.setDecision(st, META[0], '', { history: h, now: NOW }).ok, true);
  assert.equal(st.images.aaaa.decision, '');
});

test('skip reasons: validated, cleared on done/re-open', () => {
  const { st, h } = fresh();
  assert.equal(M.setDecision(st, META[1], 'skip', { reason: 'ambiguous', history: h, now: NOW }).ok, true);
  assert.equal(st.images.bbbb.skip_reason, 'ambiguous');
  assert.equal(M.setSkipReason(st, META[1], 'bogus').ok, false);
  assert.equal(M.setSkipReason(st, META[1], 'hard').ok, true);
  assert.equal(st.images.bbbb.skip_reason, 'hard');
  M.setDecision(st, META[1], 'done', { history: h });
  assert.equal(st.images.bbbb.skip_reason, '');
  assert.equal(M.setSkipReason(st, META[1], 'hard').ok, false); // not skipped
});

test('undo restores the previous image record, 50 steps, and removes images that did not exist', () => {
  const { st, h } = fresh();
  M.setFaceStatus(st, META[0], 0, 'accepted', { history: h });
  assert.equal(st.images.aaaa.faces[0].status, 'accepted');
  assert.equal(M.undo(h, st), 'aaaa');
  assert.equal(st.images.aaaa.faces[0].status, 'pending'); // snapshot taken after getImage created it
  assert.equal(M.undo(h, st), null);
  for (let i = 0; i < 60; i++) {
    M.setFaceStatus(st, META[0], 0, i % 2 ? 'accepted' : 'rejected', { history: h });
  }
  assert.equal(h.stack.length, 50);
  let n = 0; while (M.undo(h, st)) n++;
  assert.equal(n, 50);
});

test('delete manual box: model boxes protected, undo brings the box back with its id', () => {
  const { st, h } = fresh();
  const f = M.addManual(st, META[1], { x: 10, y: 10, w: 20, h: 20 }, 'r', NOW);
  assert.equal(M.deleteManual(st, META[0], 0, { history: h }).ok, false); // model box
  assert.equal(M.deleteManual(st, META[1], 0, { history: h, now: NOW }).ok, true);
  assert.equal(st.images.bbbb.faces.length, 0);
  assert.equal(M.undo(h, st), 'bbbb');
  assert.equal(st.images.bbbb.faces[0].face_id, f.face_id);
});

test('reset box restores the model geometry, clears the edited flag, and is undoable', () => {
  const { st, h } = fresh();
  const img = M.getImage(st, META[0]);
  assert.equal(M.isEdited(img.faces[0], META[0]), 0);
  assert.equal(M.resetBox(st, META[0], 0, { history: h }).ok, false); // nothing to reset
  Object.assign(img.faces[0], { x: 150, w: 55 });
  assert.equal(M.isEdited(img.faces[0], META[0]), 1);
  assert.equal(M.resetBox(st, META[0], 0, { history: h, now: NOW }).ok, true);
  assert.deepEqual([img.faces[0].x, img.faces[0].y, img.faces[0].w, img.faces[0].h], [100, 50, 40, 60]);
  assert.equal(M.isEdited(img.faces[0], META[0]), 0);
  M.undo(h, st);
  assert.equal(st.images.aaaa.faces[0].x, 150);
  const man = M.addManual(st, META[1], { x: 1, y: 1, w: 5, h: 5 }, '');
  assert.equal(M.resetBox(st, META[1], 0, {}).ok, false); // manual boxes have no model geometry
  assert.equal(M.isEdited(man, META[1]), 1);
});

test('shortcuts are ignored for form controls', () => {
  for (const t of ['INPUT', 'textarea', 'Select']) assert.equal(M.shouldIgnoreKey(t, false), true);
  assert.equal(M.shouldIgnoreKey('DIV', true), true);
  assert.equal(M.shouldIgnoreKey('BODY', false), false);
  assert.equal(M.shouldIgnoreKey('BUTTON', false), false);
});

test('blind-subset images are locked in the assisted page until the blind CSV is imported', () => {
  const { st, h } = fresh();
  assert.equal(M.isLocked(st, META[2]), true);
  assert.equal(M.setDecision(st, META[2], 'skip', { history: h }).ok, false);
  assert.equal(M.setFaceStatus(st, META[2], 0, 'accepted', {}).ok, false);
  assert.equal(M.isLocked(st, META[0]), false);
  assert.equal(M.progress(st, META).locked, 1);
  const blindState = M.newState();
  blindState.images.cccc = { decision: 'done', skip_reason: '', updated_at: NOW, faces: [] };
  assert.deepEqual(M.unlockFromBlind(st, blindState, META), ['cccc']);
  assert.equal(M.isLocked(st, META[2]), false);
});

function stateWith(dec, ts, name) {
  const st = M.newState(); st.reviewer = 'Rev';
  const img = M.getImage(st, META[0]);
  img.faces[0].status = 'accepted'; img.faces[0].person_name = name || '';
  img.faces[1].status = 'rejected'; img.decision = dec; img.updated_at = ts || '';
  return st;
}

test('export header + new columns round-trip; edited flag in CSV; legacy CSV without new columns still imports', () => {
  const st = stateWith('done', NOW);
  st.images.aaaa.faces[0].x = 120; // edited model box
  M.addManual(st, META[0], { x: 5, y: 5, w: 30, h: 30 }, 'Rev', NOW);
  const meta = [['annotation_csv_version', 2], ['mode', 'assisted'], ['box_set_sha256', 'abc'], ['policy_sha256', 'def']];
  const csv = M.encodeCsv(st, META, meta);
  assert.ok(csv.startsWith('# annotation_csv_version=2\r\n# mode=assisted\r\n'));
  const rows = M.parseCsv(M.splitHeader(csv).text);
  assert.deepEqual(rows[0], M.FIELDS);
  const ed = rows.slice(1).map((r) => r[M.FIELDS.indexOf('edited')]);
  assert.deepEqual(ed, ['1', '0', '1']); // edited model box, unedited (rejected) model box, manual
  assert.equal(rows[1][M.FIELDS.indexOf('updated_at')], NOW);
  const back = M.decodeCsv(csv, META, M.newState());
  assert.equal(back.meta.mode, 'assisted'); assert.equal(back.meta.policy_sha256, 'def');
  assert.equal(M.encodeCsv(back.state, META, meta), csv);
  // legacy v1 file: 14 columns, no header lines
  const legacy = M.FIELDS.slice(0, 14).join(',') + '\r\naaaa,aaaa_0,100,50,40,60,model,aaaa_0,Accepted ,,,,r, DONE\r\n';
  const lg = M.decodeCsv(legacy, META, M.newState());
  assert.equal(lg.state.images.aaaa.decision, 'done');
  assert.equal(lg.state.images.aaaa.faces[0].status, 'accepted');
  assert.deepEqual(lg.meta, {});
});

test('import compatibility: stale boxes and wrong mode are refused, blind CSV unlocks', () => {
  const page = { mode: 'assisted', box_set_hash: 'H1', blind_box_set_hash: 'B1' };
  assert.equal(M.checkCompat({ mode: 'assisted', box_set_sha256: 'H1' }, page).ok, true);
  const stale = M.checkCompat({ mode: 'assisted', box_set_sha256: 'H2' }, page);
  assert.equal(stale.ok, false); assert.match(stale.msg, /different set of detection boxes/);
  assert.equal(M.checkCompat({ mode: 'blind', box_set_sha256: 'B1' }, page).kind, 'unlock_blind');
  assert.equal(M.checkCompat({ mode: 'blind', box_set_sha256: 'B9' }, page).ok, false);
  assert.equal(M.checkCompat({ mode: 'assisted', box_set_sha256: 'H1' }, { mode: 'blind', box_set_hash: 'B1' }).ok, false);
  const legacy = M.checkCompat({}, page);
  assert.equal(legacy.ok, true); assert.ok(legacy.warnings.length);
});

test('merge: keeps the newer record per image by updated_at, never silently overwrites the reviewer', () => {
  const local = stateWith('done', '2026-02-01T00:00:00.000Z', 'Local');
  const newer = stateWith('done', '2026-03-01T00:00:00.000Z', 'File');
  let plan = M.planMerge(local, newer);
  assert.equal(plan.items[0].status, 'file_newer'); assert.equal(plan.items[0].pick, 'file');
  M.applyMerge(local, newer, plan);
  assert.equal(local.images.aaaa.faces[0].person_name, 'File');

  const l2 = stateWith('done', '2026-05-01T00:00:00.000Z', 'Local');
  const older = stateWith('done', '2026-03-01T00:00:00.000Z', 'File');
  plan = M.planMerge(l2, older);
  assert.equal(plan.items[0].status, 'local_newer');
  M.applyMerge(l2, older, plan);
  assert.equal(l2.images.aaaa.faces[0].person_name, 'Local');
  // explicit override
  M.applyMerge(l2, older, plan, { aaaa: 'file' });
  assert.equal(l2.images.aaaa.faces[0].person_name, 'File');

  // identical, new, tie / missing timestamps (keep local by default)
  const a = stateWith('done', NOW, 'X'), b = stateWith('done', '2030-01-01T00:00:00.000Z', 'X');
  assert.equal(M.planMerge(a, b).items[0].status, 'same');
  assert.equal(M.planMerge(M.newState(), b).items[0].status, 'new');
  const t1 = stateWith('done', '', 'A'), t2 = stateWith('done', '', 'B');
  const tie = M.planMerge(t1, t2);
  assert.equal(tie.items[0].status, 'tie'); assert.equal(tie.items[0].pick, 'local');
  // a file record with a timestamp beats a local record without one
  assert.equal(M.planMerge(t1, stateWith('done', NOW, 'B')).items[0].status, 'file_newer');

  // reviewer
  const rl = stateWith('done', NOW, 'A'), rf = stateWith('done', NOW, 'B'); rf.reviewer = 'Someone Else';
  const rp = M.planMerge(rl, rf);
  assert.equal(rp.reviewer.action, 'keep_local');
  M.applyMerge(rl, rf, rp);
  assert.equal(rl.reviewer, 'Rev');
  const empty = M.newState(); const ep = M.planMerge(empty, rf);
  assert.equal(ep.reviewer.action, 'adopt_file'); assert.match(ep.reviewer.note, /Someone Else/);
  M.applyMerge(empty, rf, ep);
  assert.equal(empty.reviewer, 'Someone Else');
});

test('accept stats expose anchoring: accepted-unedited vs edited', () => {
  const st = stateWith('done', NOW);
  st.images.aaaa.faces[1].status = 'accepted'; st.images.aaaa.faces[1].x += 3;
  assert.deepEqual(M.acceptStats(st, META), { accepted: 2, accepted_unedited: 1, rejected: 0 });
});
