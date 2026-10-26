'use strict';
// Run: node --test tests/js   (node >= 18). Tests the box maths / CSV / state module used by the annotation page.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const M = require(path.join(__dirname, '..', '..', 'cv_experiments', 'js', 'annmath.js'));

const near = (a, b, eps = 0.011) => assert.ok(Math.abs(a - b) <= eps, `${a} !~ ${b}`);
const META = [
  { id: 'aaaa', category: 'album', album: '', w: 1000, h: 800, dw: 500, dh: 400, scale: 0.5, src: 'images/aaaa.jpg',
    faces: [{ id: 'aaaa_0', box: [100, 50, 40, 60], score: 0.9 }, { id: 'aaaa_1', box: [300, 300, 80, 80], score: 0.6 }] },
  { id: 'bbbb', category: 'identified', album: '', w: 640, h: 480, dw: 640, dh: 480, scale: 1, src: 'images/bbbb.jpg', faces: [] },
  { id: 'cccc', category: 'unidentified', album: '', w: 640, h: 480, dw: 640, dh: 480, scale: 1, src: 'images/cccc.jpg', faces: [] },
];

test('view scale conversion round-trips and is independent of display scaling', () => {
  const s = M.viewScale(0.5, 1.2); // 0.6 screen px per original px
  near(s, 0.6, 1e-12);
  const sb = M.toScreen({ x: 100, y: 50, w: 40, h: 20 }, s);
  assert.deepEqual([sb.x, sb.y, sb.w, sb.h].map((v) => Math.round(v * 1e6) / 1e6), [60, 30, 24, 12]);
  const o = M.toOriginal({ x: 60, y: 30 }, s);
  near(o.x, 100); near(o.y, 50);
  // the same on-image drag at two different fit factors gives the same ORIGINAL box
  const draw = (fit) => {
    const sc = M.viewScale(0.5, fit);
    const p0 = M.toOriginal({ x: 100 * sc, y: 40 * sc }, sc), p1 = M.toOriginal({ x: 160 * sc, y: 100 * sc }, sc);
    return M.rectFromPoints(p0, p1, 1000, 800);
  };
  assert.deepEqual(draw(1), draw(0.37)); // identical up to 2-decimal rounding
  assert.deepEqual(draw(1), { x: 100, y: 40, w: 60, h: 60 });
});

test('fitFactor', () => {
  near(M.fitFactor(1000, 500, 500, 500), 0.5, 1e-12);
  near(M.fitFactor(100, 100, 1000, 1000), 2, 1e-12); // capped upscale
  near(M.fitFactor(800, 1200, 1200, 600), 0.5, 1e-12);
});

test('rectFromPoints normalises and clamps', () => {
  assert.deepEqual(M.rectFromPoints({ x: 50, y: 60 }, { x: 10, y: 20 }, 100, 100), { x: 10, y: 20, w: 40, h: 40 });
  assert.deepEqual(M.rectFromPoints({ x: -5, y: 90 }, { x: 120, y: 130 }, 100, 100), { x: 0, y: 90, w: 100, h: 10 });
});

test('moveBox keeps size and clamps to the image', () => {
  assert.deepEqual(M.moveBox({ x: 10, y: 10, w: 20, h: 20 }, 5, -30, 100, 100), { x: 15, y: 0, w: 20, h: 20 });
  assert.deepEqual(M.moveBox({ x: 70, y: 70, w: 20, h: 20 }, 50, 50, 100, 100), { x: 80, y: 80, w: 20, h: 20 });
});

test('resizeBox handles, including flipping through the opposite edge', () => {
  const b = { x: 10, y: 10, w: 20, h: 20 };
  assert.deepEqual(M.resizeBox(b, 'se', 50, 40, 100, 100), { x: 10, y: 10, w: 40, h: 30 });
  assert.deepEqual(M.resizeBox(b, 'e', 45, 999, 100, 100), { x: 10, y: 10, w: 35, h: 20 }); // e ignores y
  assert.deepEqual(M.resizeBox(b, 'nw', 5, 2, 100, 100), { x: 5, y: 2, w: 25, h: 28 });
  assert.deepEqual(M.resizeBox(b, 'nw', 40, 40, 100, 100), { x: 30, y: 30, w: 10, h: 10 }); // flipped
  assert.deepEqual(M.resizeBox(b, 's', 0, 500, 100, 100), { x: 10, y: 10, w: 20, h: 90 }); // clamped
});

test('hitTest: handles, body, outside', () => {
  const b = { x: 100, y: 100, w: 200, h: 100 }, s = 0.5; // screen box 50,50,100,50 (not small)
  assert.equal(M.hitTest(b, { x: 50, y: 50 }, s, 6), 'nw');
  assert.equal(M.hitTest(b, { x: 150, y: 100 }, s, 6), 'se');
  assert.equal(M.hitTest(b, { x: 100, y: 50 }, s, 6), 'n');
  assert.equal(M.hitTest(b, { x: 100, y: 75 }, s, 6), 'move');
  assert.equal(M.hitTest(b, { x: 10, y: 10 }, s, 6), null);
});

test('iou hand-computed', () => {
  near(M.iou({ x: 0, y: 0, w: 10, h: 10 }, { x: 5, y: 0, w: 10, h: 10 }), 1 / 3, 1e-9);
  assert.equal(M.iou({ x: 0, y: 0, w: 10, h: 10 }, { x: 20, y: 20, w: 5, h: 5 }), 0);
  assert.equal(M.iou({ x: 0, y: 0, w: 10, h: 10 }, { x: 0, y: 0, w: 10, h: 10 }), 1);
});

test('csv parse handles quotes, commas, newlines, CRLF and BOM', () => {
  const rows = M.parseCsv('﻿a,b\r\n"x,1","he said ""hi""\nline2"\r\n');
  assert.deepEqual(rows, [['a', 'b'], ['x,1', 'he said "hi"\nline2']]);
});

function sampleState() {
  const st = M.newState();
  st.reviewer = 'Rev, One';
  const a = M.getImage(st, META[0]);
  a.faces[0].status = 'accepted'; a.faces[0].x = 101.25; a.faces[0].person_name = 'Mary "May" Smith, Sr.';
  a.faces[0].certainty = 'probable'; a.faces[0].evidence = 'caption on\nback, "Mary"'; a.faces[0].reviewer = 'Rev, One';
  a.faces[1].status = 'unassessable'; a.faces[1].reviewer = 'Rev, One';
  const mf = M.addManual(st, META[0], { x: 600, y: 500, w: 33.5, h: 40 }, 'Rev, One');
  mf.person_name = 'Unknown'; mf.certainty = 'uncertain';
  a.decision = 'done';
  const b = M.getImage(st, META[1]); b.decision = 'done'; // zero faces, done
  M.getImage(st, META[2]); // untouched: must not be exported
  return st;
}

test('csv export -> import reproduces the state', () => {
  const st = sampleState();
  const csv = M.encodeCsv(st, META);
  const lines = M.parseCsv(csv);
  assert.deepEqual(lines[0], M.FIELDS);
  assert.equal(lines.length, 1 + 3 + 1); // 3 faces for aaaa + image-level row for bbbb; cccc untouched
  const back = M.decodeCsv(csv, META, M.newState());
  assert.deepEqual(back.warnings, []);
  assert.equal(back.state.reviewer, 'Rev, One');
  assert.ok(!back.state.images.cccc);
  assert.deepEqual(back.state.images.aaaa, st.images.aaaa);
  assert.deepEqual(back.state.images.bbbb, st.images.bbbb);
  assert.equal(M.encodeCsv(back.state, META), csv); // stable
});

test('import restores pending model faces missing from the CSV and warns on unknown images', () => {
  const csv = M.FIELDS.join(',') + '\r\n' +
    'aaaa,aaaa_1,300,300,80,80,model,aaaa_1,rejected,,,,r,done\r\n' +
    'zzzz,zzzz_0,1,1,5,5,model,zzzz_0,accepted,,,,r,done\r\n';
  const res = M.decodeCsv(csv, META, M.newState());
  assert.equal(res.warnings.length, 1);
  const f = res.state.images.aaaa.faces;
  assert.deepEqual(f.map((x) => [x.face_id, x.status]), [['aaaa_0', 'pending'], ['aaaa_1', 'rejected']]);
  assert.throws(() => M.decodeCsv('image_id,x\r\na,1\r\n', META, M.newState()), /missing column/);
});

test('manual ids are max+1 of existing manual ids; filter and progress', () => {
  const st = sampleState();
  const im = st.images.aaaa;
  im.faces = im.faces.filter((f) => f.face_id !== 'aaaa_m1');
  const f2 = M.addManual(st, META[0], { x: 1, y: 1, w: 5, h: 5 }, '');
  assert.equal(f2.face_id, 'aaaa_m1'); // only manual face removed -> number free again
  const f3 = M.addManual(st, META[0], { x: 1, y: 1, w: 5, h: 5 }, '');
  assert.equal(f3.face_id, 'aaaa_m2');
  assert.equal(M.matchesFilter(st, META[0], 'unannotated'), false);
  assert.equal(M.matchesFilter(st, META[2], 'unannotated'), true);
  assert.deepEqual(M.progress(st, META), { done: 2, skip: 0, locked: 0, total: 3 });
  assert.equal(M.pendingCount(M.getImage(M.newState(), META[0])), 2);
});
