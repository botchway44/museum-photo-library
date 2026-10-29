'use strict';
// node --test tests/js/namematch.test.js : typeahead matching and ranking, 'new name' status and near-match hint (review_server/static/js/namematch.js)
const test = require('node:test'), assert = require('node:assert');
const path = require('path');
const NM = require(path.resolve(__dirname, '..', '..', 'review_server', 'static', 'js', 'namematch.js'));

const NAMES = [
  { name: 'Mary Coleman', count: 3 }, { name: 'Marian Coleman', count: 1 }, { name: 'Grace Thompson', count: 5 }, { name: 'Gracie Thompson', count: 2 },
  { name: 'Zoe Marsh', count: 4 }, { name: 'Anna Maryland', count: 9 }, { name: "Jean O'Neil", count: 2 }, { name: 'Zoë Brown', count: 1 }, { name: 'Smith-Jones, Alice', count: 1 },
];
const E = NM.prepare(NAMES);
const names = r => r.map(x => x.name);

test('fold ignores case, accents, punctuation and spacing', () => {
  assert.equal(NM.fold('  Zoë   O’Neil-Smith '), 'zoe oneil smith');
  assert.equal(NM.fold('MARY, COLEMAN.'), 'mary coleman');
  assert.equal(NM.fold(''), '');
  assert.equal(NM.fold(null), '');
});

test('tidy only normalises whitespace and keeps the spelling as typed', () => {
  assert.equal(NM.tidy('  mary   COLEMAN \t'), 'mary COLEMAN');
  assert.equal(NM.tidy("O’Neil"), "O’Neil");
  assert.equal(NM.tidy(''), '');
});

test('ranking: prefix matches first, then word-start matches', () => {
  const r = NM.rank(E, 'mary', 0);
  // 'Mary Coleman' starts with it (kind 0); 'Anna Maryland' has a word that starts with it (kind 1) even though it has more photographs
  assert.deepEqual(r.map(x => [x.name, x.kind, x.count]), [['Mary Coleman', 0, 3], ['Anna Maryland', 1, 9]]);
});

test('ranking: "ma" gives prefix, then word-start; inside-a-word matches come last', () => {
  const r = NM.rank(E, 'ma', 0);
  assert.deepEqual(r.map(x => [x.name, x.kind]), [
    ['Mary Coleman', 0], ['Marian Coleman', 0],            // the name starts with "ma": Mary (3 photographs) before Marian (1)
    ['Anna Maryland', 1], ['Zoe Marsh', 1],                // a word starts with "ma": 9 photographs before 4
  ]);
  assert.deepEqual(NM.rank(E, 'rac', 0).map(x => [x.name, x.kind]), [['Grace Thompson', 2], ['Gracie Thompson', 2]]);   // inside a word only
});

test('ranking: multi-word queries match words in any order; ties by photographs then alphabet', () => {
  assert.deepEqual(names(NM.rank(E, 'coleman mary', 0)), ['Mary Coleman']);
  assert.deepEqual(names(NM.rank(E, 'thompson', 0)), ['Grace Thompson', 'Gracie Thompson']);     // same kind, 5 > 2
  const tie = NM.prepare([{ name: 'Bea Ford', count: 2 }, { name: 'Abe Ford', count: 2 }, { name: 'Cy Ford', count: 2 }]);
  assert.deepEqual(names(NM.rank(tie, 'ford', 0)), ['Abe Ford', 'Bea Ford', 'Cy Ford']);          // equal kind and count: alphabetical
});

test('accents, case and punctuation do not matter in the query or the list', () => {
  assert.deepEqual(names(NM.rank(E, 'ZOE', 0)), ['Zoe Marsh', 'Zoë Brown']);                     // prefix, 4 photographs before 1
  assert.deepEqual(names(NM.rank(E, 'zoë b', 0)), ['Zoë Brown']);
  assert.deepEqual(names(NM.rank(E, 'oneil', 0)), ["Jean O'Neil"]);
  assert.deepEqual(names(NM.rank(E, "o'neil", 0)), ["Jean O'Neil"]);
  assert.deepEqual(names(NM.rank(E, 'smith jones', 0)), ['Smith-Jones, Alice']);
});

test('empty query lists everything, most photographs first; limit and total', () => {
  const r = NM.rank(E, '', 0);
  assert.equal(r.length, NAMES.length);
  assert.deepEqual(r.slice(0, 3).map(x => x.count), [9, 5, 4]);
  const r8 = NM.rank(E, '', 3);
  assert.equal(r8.length, 3); assert.equal(r8.total, NAMES.length);
  assert.deepEqual(names(NM.rank(E, '   ', 0)).length, NAMES.length);
  assert.equal(NM.rank([], 'x', 8).length, 0);
  assert.equal(NM.rank(E, 'qqq', 8).length, 0);
});

test('rank does not mutate the list and gives the same answer twice', () => {
  const before = JSON.stringify(E);
  assert.deepEqual(names(NM.rank(E, 'gra', 8)), names(NM.rank(E, 'gra', 8)));
  assert.equal(JSON.stringify(E), before);
});

test('status: known, new, empty; the typed spelling is never changed', () => {
  assert.deepEqual(NM.status(E, '   '), { state: 'empty', hint: null });
  assert.deepEqual(NM.status(E, '  Mary   Coleman '), { state: 'known', hint: null });
  assert.equal(NM.status(E, 'Quentin Quarles').state, 'new');
  assert.equal(NM.status(E, 'Quentin Quarles').hint, null);
});

test('status: near matches give a hint, never an automatic change', () => {
  assert.deepEqual(NM.status(E, 'Gracy Thompson').hint, { name: 'Grace Thompson', count: 5 });  // one edit from both Grace and Gracie: the one with more photographs
  assert.deepEqual(NM.status(E, 'mary coleman'), { state: 'new', hint: { name: 'Mary Coleman', count: 3 } });  // case differs: a hint, not "in the list"
  assert.equal(NM.status(E, 'Mrs Grace Thompson').hint.name, 'Grace Thompson');                 // a title is ignored
  assert.equal(NM.status(E, 'Zoe Brown').hint.name, 'Zoë Brown');                         // accents
  assert.equal(NM.status(E, 'Gracie Thompsen').hint.name, 'Gracie Thompson');
  assert.equal(NM.status(E, 'Marie Coleman').state, 'new');
});

test('near match: nickname, initial, missing middle name, suffix and surname rules', () => {
  const S = (a, b) => NM.nearScore(a, b);
  assert.equal(S('Wm Symonds', 'William Symonds') !== null, true);
  assert.equal(S('Will Hackett', 'William Hackett') !== null, true);
  assert.equal(S('M. Coleman', 'Mary Coleman') !== null, true);
  assert.equal(S('Mary Ann Coleman', 'Mary Coleman') !== null, true);
  assert.equal(S('Mary Coleman', 'Mary Coleman'), 0);
  assert.equal(S('John Smith Jr', 'John Smith Sr'), null);
  assert.equal(S('Mary Coleman', 'Mary Thompson'), null);                 // different surname
  assert.equal(S('Mary', 'Mary Coleman'), null);                          // one word only
  assert.equal(S('Mary Coleman', 'Peter Coleman'), null);                 // different given name
  assert.equal(S('Edward Gray', 'Edwin Gray'), null);                     // 4-letter names are not fuzzy-matched
});

test('loader asks once per page, gives the names, and retries after a failure', async () => {
  const CB = require(path.resolve(__dirname, '..', '..', 'review_server', 'static', 'js', 'combobox.js'));
  let calls = 0;
  const load = CB.loader(async () => { calls++; return { names: [{ name: 'A B', count: 1 }] }; });
  assert.deepEqual(await load(), [{ name: 'A B', count: 1 }]);
  await load(); await load();
  assert.equal(calls, 1);
  let n = 0;
  const flaky = CB.loader(async () => { if (n++ === 0) throw new Error('offline'); return { names: [{ name: 'C D', count: 2 }] }; });
  assert.equal(await flaky(), null);                         // failure: the list is simply absent, typing still works
  assert.deepEqual(await flaky(), [{ name: 'C D', count: 2 }]);   // next open asks again
  assert.equal(CB.tidy('  a   b '), 'a b');
});
