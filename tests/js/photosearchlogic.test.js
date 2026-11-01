'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const P = require('../../review_server/static/js/photosearchlogic.js');
const A = require('../../review_server/static/js/applogic.js');

test('the notice says photos are not kept, results are proposals and the museum must allow the photo', () => {
  assert.match(P.NOTICE, /not kept/);
  assert.match(P.NOTICE, /proposals/);
  assert.match(P.NOTICE, /museum allows/);
  assert.doesNotMatch(P.NOTICE, /\bis the same person\b/);
});

test('fileProblem: size, type and empty files', () => {
  const ok = { name: 'a.jpg', type: 'image/jpeg', size: 1000 };
  assert.equal(P.fileProblem(ok, { max_bytes: 5000 }), '');
  assert.match(P.fileProblem(null), /Choose/);
  assert.match(P.fileProblem({ name: 'a.jpg', type: 'image/jpeg', size: 0 }), /empty/);
  assert.match(P.fileProblem({ name: 'a.jpg', type: 'image/jpeg', size: 9 * 1048576 }, { max_bytes: 8 * 1048576 }), /9 MB.*8 MB/);
  assert.match(P.fileProblem({ name: 'a.gif', type: 'image/gif', size: 10 }), /JPEG, PNG or WebP/);
  assert.match(P.fileProblem({ name: 'a.pdf', type: 'application/pdf', size: 10 }), /JPEG, PNG or WebP/);
  assert.equal(P.fileProblem({ name: 'x.PNG', type: '', size: 10 }), '', 'an empty type falls back on the extension; the server decides from the bytes anyway');
  assert.match(P.fileProblem({ name: 'x.txt', type: '', size: 10 }), /JPEG/);
  assert.equal(P.fileProblem({ name: 'a.webp', type: 'image/webp', size: 10 }), '');
});

test('errorText covers the server answers in plain words and never shows a code', () => {
  assert.match(P.errorText({ status: 429, retryAfter: 42 }), /42 seconds/);
  assert.match(P.errorText({ status: 429, retryAfter: 200 }), /4 minutes/);
  assert.match(P.errorText({ status: 503, code: 'busy' }), /few seconds/);
  assert.match(P.errorText({ status: 503, code: 'no_gallery' }), /project lead/);
  assert.match(P.errorText({ status: 413 }), /too large/);
  assert.match(P.errorText({ status: 415 }), /JPEG/);
  assert.match(P.errorText({ status: 422, code: 'too_many_pixels' }), /pixels/);
  assert.match(P.errorText({ status: 422, code: 'bad_image' }), /could not be read/);
  assert.match(P.errorText({ status: 404 }), /switched off/);
  assert.match(P.errorText({ status: 0 }), /Cannot reach/);
  assert.doesNotMatch(P.errorText({ status: 503, code: 'no_gallery' }), /no_gallery/);
});

test('wording: looks closer to, never "is"', () => {
  assert.equal(P.closerLine(2, 0.523), 'looks closer to face 2 of your photo (0.52)');
  assert.equal(P.faceLabel(1), 'Face 1 of your photo');
  const label = P.rowLabel({ image: { name: 'Ada Lovelace' }, score: 0.5 }, 1);
  assert.match(label, /provisional/);
  assert.match(label, /looks closer to/);
  assert.doesNotMatch(label, /\bis\b/);
  assert.match(P.rowLabel({ image: { name: '' }, score: 0.5 }, 1), /no name/);
});

test('summary', () => {
  assert.equal(P.summary({ n_faces_found: 0, n_faces_searched: 0 }), 'No face was found in that photograph.');
  assert.equal(P.summary({ n_faces_found: 1, n_faces_searched: 1 }), '1 face found.');
  assert.equal(P.summary({ n_faces_found: 8, n_faces_searched: 5 }), '8 faces found, the clearest 5 searched.');
  assert.equal(P.summary(null), '');
});

test('boxRect and previewSize', () => {
  assert.deepEqual(P.boxRect({ x: 10, y: 20, w: 30, h: 40 }, 200, 100), { x: 20, y: 20, w: 60, h: 40 });
  const r = P.boxRect({ x: 90, y: 90, w: 30, h: 30 }, 200, 100);
  assert.ok(r.x + r.w <= 200 && r.y + r.h <= 100);
  assert.equal(P.boxRect(null, 10, 10), null);
  assert.equal(P.boxRect({ x: 100, y: 0, w: 10, h: 10 }, 100, 100), null);
  assert.deepEqual(P.previewSize(4000, 2000, 900), { w: 900, h: 450 });
  assert.deepEqual(P.previewSize(300, 200, 900), { w: 300, h: 200 });
});

test('navigation: the entry exists only when the feature flag is on', () => {
  const keys = (f) => A.navItems('reviewer', false, f).map(i => i.key);
  assert.ok(!keys().includes('photosearch'));
  assert.ok(!keys({}).includes('photosearch'));
  assert.ok(!keys({ photo_search: false }).includes('photosearch'));
  assert.ok(keys({ photo_search: true }).includes('photosearch'));
  assert.deepEqual(A.navItems('reviewer', false, { photo_search: true }).filter(i => i.group === 'explore').map(i => i.href), ['browse.html', 'graph.html', 'photosearch.html']);
  assert.equal(A.navKey('/photosearch.html', ''), 'photosearch');
});
