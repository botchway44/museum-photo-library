'use strict';
// Run: node --test tests/js   Tests the pure logic module of the team review page.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const R = require(path.join(__dirname, '..', '..', 'cv_experiments', 'js', 'reviewlogic.js'));

const mk = (name) => { const s = R.newState(); s.reviewer = name === undefined ? 'Alice Smith' : name; return s; };
const rec = (task, id, decision, extra) => Object.assign({ task, item_id: id, decision }, extra || {});

test('hash32 matches the Python implementation (vectors from review_build.hash32)', () => {
  const v = { '': 2872998923, a: 444641715, hello: 2290972270, 'Pabc123|x': 1863692330, 'ünï|名前': 1098447919, 'dbl|P1': 423605599 };
  Object.keys(v).forEach((k) => assert.equal(R.hash32(k), v[k], JSON.stringify(k)));
});

test('orderQueue: Python parity vector, whitespace/case-insensitive name, stable', () => {
  const items = []; for (let i = 0; i < 12; i++) items.push({ id: 'i' + String(i).padStart(2, '0'), dbl: i % 4 === 0 ? 1 : 0 });
  const expect = ['i08', 'i02', 'i07', 'i00', 'i03', 'i01', 'i05', 'i04', 'i06', 'i10', 'i11', 'i09'];
  assert.deepEqual(R.orderQueue(items, '  Alice   Smith ').map((x) => x.id), expect);
  assert.deepEqual(R.orderQueue(items, 'alice smith').map((x) => x.id), expect);
  assert.notDeepEqual(R.orderQueue(items, 'Bob Jones').map((x) => x.id), expect);
});

test('doubly reviewed items keep the same relative order for every reviewer', () => {
  const items = []; for (let i = 0; i < 200; i++) items.push({ id: 'p' + i, dbl: i % 4 === 0 ? 1 : 0 });
  const dblOrder = (n) => R.orderQueue(items, n).filter((x) => x.dbl).map((x) => x.id);
  assert.deepEqual(dblOrder('Ann'), dblOrder('Zed'));
  const first = R.orderQueue(items, 'Ann').slice(0, 40).filter((x) => x.dbl).length;
  assert.ok(first >= 4 && first <= 20, 'doubly reviewed items spread through the queue: ' + first);
});

test('setDecision needs a reviewer name and a valid decision', () => {
  assert.throws(() => R.setDecision(mk(''), rec('pair', 'P1', 'same')), /reviewer name/);
  assert.throws(() => R.setDecision(mk(), rec('pair', 'P1', 'correct')), /invalid decision/);
  assert.throws(() => R.setDecision(mk(), rec('pair', '', 'same')), /item_id/);
});

test('decisions, replacement, undo restores previous value, undo of first removes it', () => {
  const s = mk();
  R.setDecision(s, rec('pair', 'P1', 'same'), '2026-01-01T00:00:00Z', 'pk');
  R.setDecision(s, rec('pair', 'P1', 'different', { note: 'hm' }), '2026-01-01T00:00:05Z', 'pk');
  assert.equal(s.decisions['pair|P1'].decision, 'different');
  assert.equal(R.undo(s), 'pair|P1');
  assert.equal(s.decisions['pair|P1'].decision, 'same');
  assert.equal(R.undo(s), 'pair|P1');
  assert.equal(s.decisions['pair|P1'], undefined);
  assert.equal(R.undo(s), null);
});

test('details opened is logged on the decision and kept even with no decision', () => {
  const s = mk();
  R.markDetails(s, 'pair', 'P1');
  const r = R.setDecision(s, rec('pair', 'P1', 'same'), 't1', 'pk');
  assert.equal(r.details_used, 1);
  assert.equal(R.setDecision(s, rec('pair', 'P2', 'same'), 't2', 'pk').details_used, 0);
  R.markDetails(s, 'pair', 'P3');
  assert.deepEqual(JSON.parse(R.toJson(s, 'pk', 'now')).details_opened, ['pair|P1', 'pair|P3']);
});

test('progress and nextUndecided wrap and skip decided items', () => {
  const s = mk(), q = ['a', 'b', 'c', 'd'].map((id) => ({ id }));
  R.setDecision(s, rec('pair', 'b', 'skip'), 't', ''); R.setDecision(s, rec('pair', 'c', 'same'), 't', '');
  assert.deepEqual(R.progress(s, 'pair', q), { done: 2, total: 4 });
  assert.equal(R.nextUndecided(s, 'pair', q, 1), 3);
  assert.equal(R.nextUndecided(s, 'pair', q, 4), 0);
  R.setDecision(s, rec('pair', 'a', 'same'), 't', ''); R.setDecision(s, rec('pair', 'd', 'same'), 't', '');
  assert.equal(R.nextUndecided(s, 'pair', q, 0), -1);
});

test('CSV export parses back identically (quotes, commas, newlines, unicode)', () => {
  const s = mk("Zoë O'Neil");
  R.setDecision(s, rec('pair', 'P1', 'same', { note: 'says "hi", ok\nsecond line', ref_a: 'f_0', ref_b: 'g_1' }), '2026-02-01T10:00:00.000Z', 'pk1');
  R.setDecision(s, rec('label', 'img1', 'wrong', { corrected_name: 'Émile, Jr.', face_id: 'img1_1', extra: 'single', ref_b: 'emile' }), '2026-02-01T10:00:01.000Z', 'pk1');
  const csv = R.toCsv(R.records(s));
  assert.equal(csv.split('\n')[0], R.COLUMNS.join(','));
  const parsed = R.parseImport(csv);
  assert.deepEqual(parsed.records, R.records(s));
  assert.equal(parsed.reviewer, "Zoë O'Neil");
  const pj = R.parseImport(R.toJson(s, 'pk1', 'x'));
  assert.deepEqual(pj.records, R.records(s));
  assert.equal(pj.package_id, 'pk1');
});

test('parseImport rejects foreign files', () => {
  assert.throws(() => R.parseImport('a,b\n1,2\n'), /columns/);
  assert.throws(() => R.parseImport('{"format":"other"}'), /format/);
});

test('importRecords: latest ts wins, other reviewers skipped unless forced, invalid counted', () => {
  const a = mk(), b = mk();
  R.setDecision(a, rec('pair', 'P1', 'same'), '2026-01-01T00:00:00Z', 'pk');
  R.setDecision(a, rec('pair', 'P2', 'same'), '2026-01-03T00:00:00Z', 'pk');
  R.setDecision(b, rec('pair', 'P1', 'different'), '2026-01-02T00:00:00Z', 'pk');
  R.setDecision(b, rec('pair', 'P2', 'different'), '2026-01-02T00:00:00Z', 'pk');
  R.setDecision(b, rec('pair', 'P3', 'skip'), '2026-01-02T00:00:00Z', 'pk');
  const res = R.importRecords(a, R.parseImport(R.toCsv(R.records(b))));
  assert.deepEqual([res.added, res.updated, res.kept], [1, 1, 1]);
  assert.equal(a.decisions['pair|P1'].decision, 'different');
  assert.equal(a.decisions['pair|P2'].decision, 'same');
  const other = mk('Bob'); R.setDecision(other, rec('pair', 'P9', 'same'), 't', 'pk');
  const r2 = R.importRecords(a, R.parseImport(R.toJson(other, 'pk')));
  assert.equal(r2.foreign, 1); assert.equal(a.decisions['pair|P9'], undefined);
  assert.equal(R.importRecords(a, R.parseImport(R.toJson(other, 'pk')), { force: true }).added, 1);
  const bad = R.parseImport(R.toJson(b, 'pk')); bad.records.push(Object.assign({}, bad.records[0], { decision: 'nonsense' }));
  assert.equal(R.importRecords(mk(), bad).invalid, 1);
});

test('export of everything then import into a fresh state is lossless', () => {
  const s = mk();
  ['pair', 'label', 'dup', 'alias'].forEach((t, i) => R.setDecision(s, rec(t, 'X' + i, R.DECISIONS[t][0]), '2026-03-0' + (i + 1) + 'T00:00:00Z', 'pk'));
  R.setDecision(s, rec('comment', 'img', 'comment', { note: 'odd' }), '2026-03-05T00:00:00Z', 'pk');
  R.setDecision(s, rec('flag', 'img', 'flag', { extra: 'wrong_box' }), '2026-03-06T00:00:00Z', 'pk');
  const fresh = mk(); fresh.reviewer = '';
  const res = R.importRecords(fresh, R.parseImport(R.toCsv(R.records(s))));
  assert.equal(res.added, 6);
  assert.deepEqual(R.records(fresh), R.records(s));
});

test('tally, slug, key ignore', () => {
  const s = mk(); R.setDecision(s, rec('pair', 'a', 'same'), 't', ''); R.setDecision(s, rec('pair', 'b', 'same'), 't', ''); R.setDecision(s, rec('pair', 'c', 'skip'), 't', '');
  assert.deepEqual(R.tally(s, 'pair'), { same: 2, skip: 1 });
  assert.equal(R.slug(' Zoë  O\'Neil '), 'zo-o-neil');
  assert.ok(R.shouldIgnoreKey('textarea') && R.shouldIgnoreKey('INPUT') && !R.shouldIgnoreKey('BODY'));
});
