'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const T = require('../../review_server/static/js/treelogic.js');

test('counts at every level read in plain words', () => {
  assert.equal(T.countsText({ kind: 'root', count_folders: 4, count_people: 65, count_photos: 215, count_faces: 429 }), '4 album folders, 65 people, 215 photographs, 429 faces');
  assert.equal(T.countsText({ kind: 'folder', count_people: 1, count_photos: 1, count_faces: 1 }), '1 person, 1 photograph, 1 face');
  assert.equal(T.countsText({ kind: 'person', count_photos: 2, count_faces: 3 }), '2 photographs, 3 faces');
  assert.equal(T.countsText({ kind: 'unnamed', count_photos: 8, count_faces: 0 }), '8 photographs, 0 faces');
  assert.equal(T.countsText({ kind: 'photo', count_faces: 1 }), '1 face');
  assert.equal(T.countsText({ kind: 'face' }), '');
  assert.equal(T.countsText(null), '');
});

test('names from file names are marked provisional in the spoken label of a row', () => {
  const r = T.rowLabel({ kind: 'person', label: 'Ada Lovelace', name_note: T.NAME_NOTE, count_photos: 2, count_faces: 3 });
  assert.match(r, /^Person Ada Lovelace \(file name says \(provisional\)\), 2 photographs, 3 faces$/);
  assert.match(T.rowLabel({ kind: 'unnamed', label: '(no name in the file name)', count_photos: 1, count_faces: 1 }), /^No name /);
  assert.equal(T.labelOf({ kind: 'photo', name: '', file: 'a.jpg' }), 'a.jpg');
  assert.equal(T.labelOf({ kind: 'face', label: 'Face 2' }), 'Face 2');
});

test('which rows can be opened', () => {
  assert.equal(T.expandable({ kind: 'folder' }), true);
  assert.equal(T.expandable({ kind: 'photo', count_faces: 2 }), true);
  assert.equal(T.expandable({ kind: 'photo', count_faces: 0 }), false, 'a photograph without faces has nothing inside');
  assert.equal(T.expandable({ kind: 'face', leaf: true }), false);
  assert.equal(T.expandable({ kind: 'more', leaf: true }), false);
  assert.equal(T.expandable({ kind: 'person', children: [] }), false, 'loaded and empty');
  assert.equal(T.expandable({ kind: 'photo', id: 'a', children: [{}] }), true, 'picture tree: has branches');
});

function sample() {
  const f1 = { key: 'f1', kind: 'face', leaf: true, label: 'Face 1' };
  const p1 = { key: 'p1', kind: 'photo', count_faces: 1, label: 'img1', children: [f1] };
  const ada = { key: 'ada', kind: 'person', label: 'Ada', children: [p1] };
  const bob = { key: 'bob', kind: 'person', label: 'Bob', children: null };
  const al = { key: 'al', kind: 'folder', label: 'Album A', children: [ada, bob] };
  const root = { key: 'root', kind: 'root', label: 'Collection', children: [al] };
  return { root, al, ada, bob, p1, f1 };
}

test('flatten shows only what is open, with levels and positions', () => {
  const s = sample();
  const open = new Set(['root', 'al']);
  const rows = T.flatten([s.root], n => open.has(n.key));
  assert.deepEqual(rows.map(r => r.node.key), ['root', 'al', 'ada', 'bob']);
  assert.deepEqual(rows.map(r => r.level), [1, 2, 3, 3]);
  assert.deepEqual(rows.map(r => [r.pos, r.size]), [[1, 1], [1, 1], [1, 2], [2, 2]]);
  open.add('ada'); open.add('p1');
  assert.deepEqual(T.flatten([s.root], n => open.has(n.key)).map(r => r.node.key), ['root', 'al', 'ada', 'p1', 'f1', 'bob']);
});

test('tree keys follow the WAI-ARIA pattern', () => {
  const s = sample(), open = new Set(['root', 'al', 'ada']);
  const isOpen = n => open.has(n.key);
  const rows = T.flatten([s.root], isOpen);                     // root, al, ada, p1, bob
  const idx = k => rows.findIndex(r => r.node.key === k);
  assert.deepEqual(T.keyNav(rows, idx('al'), 'ArrowDown', isOpen), { type: 'focus', index: idx('ada') });
  assert.deepEqual(T.keyNav(rows, 0, 'ArrowUp', isOpen), null);
  assert.deepEqual(T.keyNav(rows, idx('bob'), 'ArrowDown', isOpen), null);
  assert.deepEqual(T.keyNav(rows, 2, 'Home', isOpen), { type: 'focus', index: 0 });
  assert.deepEqual(T.keyNav(rows, 0, 'End', isOpen), { type: 'focus', index: rows.length - 1 });
  // right: closed -> expand; open -> first child; leaf -> nothing
  assert.deepEqual(T.keyNav(rows, idx('p1'), 'ArrowRight', isOpen), { type: 'expand' });
  assert.deepEqual(T.keyNav(rows, idx('ada'), 'ArrowRight', isOpen), { type: 'focus', index: idx('p1') });
  open.add('p1');
  const rows2 = T.flatten([s.root], isOpen);
  assert.equal(T.keyNav(rows2, rows2.findIndex(r => r.node.key === 'f1'), 'ArrowRight', isOpen), null);
  // left: open -> collapse; closed or leaf -> parent
  assert.deepEqual(T.keyNav(rows2, rows2.findIndex(r => r.node.key === 'ada'), 'ArrowLeft', isOpen), { type: 'collapse' });
  assert.deepEqual(T.keyNav(rows2, rows2.findIndex(r => r.node.key === 'f1'), 'ArrowLeft', isOpen), { type: 'focus', index: rows2.findIndex(r => r.node.key === 'p1') });
  assert.deepEqual(T.keyNav(rows2, rows2.findIndex(r => r.node.key === 'bob'), 'ArrowLeft', isOpen), { type: 'focus', index: rows2.findIndex(r => r.node.key === 'al') });
  assert.deepEqual(T.keyNav(rows2, 0, 'ArrowLeft', isOpen), { type: 'collapse' }, 'the open root can be closed');
  open.delete('root');
  assert.equal(T.keyNav(T.flatten([s.root], isOpen), 0, 'ArrowLeft', isOpen), null, 'a closed root has no parent');
  assert.deepEqual(T.keyNav(rows2, 1, 'Enter', isOpen), { type: 'activate' });
  assert.deepEqual(T.keyNav(rows2, 1, ' ', isOpen), { type: 'activate' });
  assert.equal(T.keyNav(rows2, 1, 'x', isOpen), null);
  assert.equal(T.keyNav([], 0, 'ArrowDown', isOpen), null);
});

test('typing a letter jumps to the next row that starts with it, wrapping', () => {
  const s = sample(), open = new Set(['root', 'al']);
  const rows = T.flatten([s.root], n => open.has(n.key));       // Collection, Album A, Ada, Bob
  assert.equal(T.typeahead(rows, 0, 'b'), 3);
  assert.equal(T.typeahead(rows, 3, 'a'), 1, 'wraps to Album A (the next "a" after Bob)');
  assert.equal(T.typeahead(rows, 1, 'a'), 2, 'one letter moves on to the next match');
  assert.equal(T.typeahead(rows, 1, 'al'), 1, 'more letters keep the current row when it still matches');
  assert.equal(T.typeahead(rows, 0, 'zz'), -1);
  assert.equal(T.typeahead(rows, 0, ''), -1);
});

test('picture tree wording: always a proposal, never an identity', () => {
  assert.equal(T.closerText(0.5249), 'looks closer to (0.52)');
  assert.equal(T.closerLine('Ada', 0.8), 'looks closer to Ada (0.80)');
  assert.equal(T.closerLine('', 0.3), 'looks closer to (no name in the file name) (0.30)');
  assert.match(T.closerStatus('proposed'), /Proposed by the computer/);
  assert.match(T.closerStatus('confirmed'), /Reviewers agree/);
  assert.match(T.CLOSER_NOTE, /proposals/);
  assert.match(T.CLOSER_NOTE, /not a probability/);
  [T.closerText(0.4), T.closerLine('A', 0.4), T.closerStatus('proposed')].forEach(t => assert.ok(!/\b(is|are) (the same|related)\b/i.test(t), t));
});

test('picture tree address state', () => {
  assert.deepEqual(T.parsePicture(''), { root: '', branches: 5, depth: 2, rejected: false });
  assert.deepEqual(T.parsePicture('?root=p%3Aada&branches=8&depth=1&rejected=1'), { root: 'p:ada', branches: 8, depth: 1, rejected: true });
  assert.equal(T.parsePicture('?branches=99').branches, 5);
  assert.equal(T.parsePicture('?depth=7').depth, 2);
  assert.equal(T.pictureHref(''), 'picturetree.html');
  assert.equal(T.pictureHref('img1'), 'picturetree.html?root=img1');
  assert.equal(T.pictureHref('p:ada', { branches: 3, depth: 1, rejected: true }), 'picturetree.html?root=p%3Aada&branches=3&depth=1&rejected=1');
  assert.deepEqual(T.pictureQuery({ root: 'x', branches: 5, depth: 2, rejected: false }), { root: 'x', branches: 5, depth: 2 });
  assert.deepEqual(T.pictureQuery({ root: 'x', branches: 5, depth: 2, rejected: true }), { root: 'x', branches: 5, depth: 2, rejected: 1 });
  const s = T.parsePicture(T.pictureHref('p:ada', { branches: 3, depth: 1 }).replace('picturetree.html', ''));
  assert.deepEqual([s.root, s.branches, s.depth], ['p:ada', 3, 1]);
});

test('family address state and names', () => {
  assert.equal(T.familyHref(''), 'family.html');
  assert.equal(T.familyHref('Ada Lovelace'), 'family.html?root=Ada%20Lovelace');
  assert.deepEqual(T.parseFamily(''), { root: '', depth: 3, show: ['proposed', 'confirmed'] });
  assert.deepEqual(T.parseFamily('?root=Ada&depth=2&show=confirmed,bogus'), { root: 'Ada', depth: 2, show: ['confirmed'] });
  assert.equal(T.parseFamily('?depth=9').depth, 3);
  assert.deepEqual(T.familyQuery({ root: 'Ada', depth: 2, show: ['confirmed', 'proposed'] }), { root: 'Ada', depth: 2, show: 'confirmed,proposed' });
  assert.equal(T.personFromId('p:ada lovelace'), 'ada lovelace');
  assert.equal(T.personFromId('Ada'), 'Ada');
});

const LINK = { a: 'ada', b: 'grace', a_label: 'Ada Lovelace', b_label: 'Grace Hopper', kind: 'parent', status: 'proposed', n_agree: 1, n_disagree: 0, need: 2, mine: 'agree' };

test('relationship sentences and status text say what is known and what is not', () => {
  assert.equal(T.relSentence(LINK), 'Ada Lovelace is a parent of Grace Hopper');
  assert.equal(T.relSentence({ a: 'x', b: 'y', kind: 'spouse' }), 'x is the spouse of y');
  assert.equal(T.relSentence({ a: 'x', b: 'y', kind: 'sibling' }), 'x is a sibling of y');
  assert.equal(T.kindLabel('child'), 'is a child of');
  assert.equal(T.relStatusText(LINK), 'Proposed: 1 reviewer so far. It needs 2 agreeing reviewers to be confirmed.');
  assert.equal(T.relStatusText(Object.assign({}, LINK, { status: 'confirmed', n_agree: 2 })), 'Confirmed: 2 reviewers agree and nobody disagrees');
  assert.match(T.relStatusText(Object.assign({}, LINK, { n_agree: 2, n_disagree: 1 })), /disputed: 2 agree, 1 disagree/);
  assert.match(T.relStatusText(Object.assign({}, LINK, { status: 'rejected', n_agree: 0, n_disagree: 2 })), /Marked wrong by 2 reviewers/);
  assert.equal(T.relChip('proposed'), 'Proposed');
  assert.equal(T.relChip('confirmed'), 'Confirmed');
  assert.equal(T.mineText({ mine: 'none' }), 'You have not answered this.');
  assert.match(T.FAMILY_NOTE, /never worked out from how faces look/);
  assert.equal(T.CONFIRM_MIN, 2);
  assert.equal(T.familySummary({ counts: { people: 7, links: 7, by_status: { confirmed: 4, proposed: 3, rejected: 0 } } }), '7 people, 7 relationships, 4 confirmed, 3 proposed');
});

test('confirmed and proposed lines look different in more than colour', () => {
  const c = T.lineLook('confirmed'), p = T.lineLook('proposed'), r = T.lineLook('rejected');
  assert.equal(c.dash, '');
  assert.ok(p.dash && r.dash && p.dash !== r.dash, 'proposed and wrong are told apart by their dashes');
  assert.ok(c.width > p.width);
  assert.deepEqual([c.cls, p.cls, r.cls], ['fedge confirmed', 'fedge proposed', 'fedge rejected']);
});

test('family layout: generations in rows, spouses and siblings next to each other', () => {
  const people = [{ key: 'faye', generation: 0 }, { key: 'turing', generation: -1 }, { key: 'evan', generation: 1 }, { key: 'lovelace', generation: 1 }, { key: 'otto', generation: 1 }, { key: 'marsh', generation: 0 }];
  const links = [{ kind: 'parent', a: 'turing', b: 'faye' }, { kind: 'parent', a: 'faye', b: 'evan' }, { kind: 'parent', a: 'faye', b: 'otto' }, { kind: 'sibling', a: 'evan', b: 'otto' },
                 { kind: 'spouse', a: 'evan', b: 'lovelace' }, { kind: 'spouse', a: 'faye', b: 'marsh' }];
  const lay = T.familyLayout(people, links);
  assert.deepEqual(lay.gens, [-1, 0, 1]);
  assert.ok(lay.pos.turing.y < lay.pos.faye.y && lay.pos.faye.y < lay.pos.evan.y, 'parents above children');
  assert.equal(lay.pos.faye.y, lay.pos.marsh.y);
  const row = lay.rows[1];
  assert.equal(row.length, 3);
  assert.ok(Math.abs(row.indexOf('evan') - row.indexOf('otto')) === 1, 'siblings are neighbours');
  assert.ok(Math.abs(row.indexOf('evan') - row.indexOf('lovelace')) === 1, 'spouses are neighbours');
  assert.ok(Math.abs(lay.pos.faye.x - lay.pos.marsh.x) === T.SLOT);
  Object.keys(lay.pos).forEach(k => assert.ok(lay.pos[k].x >= 0 && lay.pos[k].x <= lay.width && lay.pos[k].y >= 0 && lay.pos[k].y <= lay.height, k + ' inside the picture'));
  // deterministic
  assert.deepEqual(T.familyLayout(people, links), lay);
  const one = T.familyLayout([{ key: 'a', generation: 0 }], []);
  assert.ok(one.width > 0 && one.height > 0 && one.pos.a);
  assert.deepEqual(T.familyLayout([], []).gens, []);
});

test('edge paths start and end at the circles, never inside them', () => {
  const pa = { x: 100, y: 50 }, pb = { x: 232, y: 50 }, pc = { x: 100, y: 200 };
  const par = T.edgePath('parent', pa, pc, 30);
  assert.match(par.d, /^M100,80 C100,\d+(\.\d+)? 100,\d+(\.\d+)? 100,170$/);
  assert.equal(T.edgePath('spouse', pa, pb, 30).d, 'M130,50 L202,50');
  assert.equal(T.edgePath('spouse', pb, pa, 30).d, 'M202,50 L130,50');
  assert.match(T.edgePath('sibling', pa, pb, 30).d, /^M100,20 C/);
  assert.ok(T.edgePath('parent', pa, pb, 30).my < 50, 'a parent line inside one generation arcs above');
});

test('shortLabel never breaks a short name', () => {
  assert.equal(T.shortLabel('Ada', 20), 'Ada');
  assert.equal(T.shortLabel('A very long name that goes on', 10), 'A very lo…');
});
