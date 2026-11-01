// Unit tests of review_server/static/js/explorelogic.js: wording, the "more like this" chain, Browse/Graph URLs, keyboard moves, flag reasons.
const test = require('node:test');
const assert = require('node:assert/strict');
const E = require('../../review_server/static/js/explorelogic.js');

test('similarity is always worded as looks-similar, never as probability or identity', () => {
  assert.equal(E.scoreText(0.2434), 'looks similar (0.24)');
  assert.equal(E.scoreText('0.8'), 'looks similar (0.80)');
  assert.equal(E.scoreText(undefined), 'looks similar (0.00)');
  assert.match(E.SIMILARITY_HELP, /not a probability/);
  assert.match(E.GRAPH_LINE, /suggestions that two faces look similar/);
  assert.match(E.GRAPH_LINE, /not confirmed identities/);
  assert.match(E.FOLDER_NOTE, /context only/);
  for (const t of [E.scoreText(0.5), E.GRAPH_LINE]) assert.doesNotMatch(t, /\d ?%|is the same person|are the same person/);
});

test('names: provisional label and the no-name text', () => {
  assert.equal(E.NAME_NOTE, 'file name says (provisional)');
  assert.equal(E.displayName({ name: 'Ada Lovelace' }), 'Ada Lovelace');
  assert.equal(E.displayName({ name: '' }), '(no name in the file name)');
  assert.equal(E.titleOf({ name: '', file: 'x.jpg' }), 'x.jpg');
  assert.equal(E.titleOf({ name: 'Ada', file: 'x.jpg' }), 'Ada');
  assert.equal(E.titleOf(null), '(no name in the file name)');
});

test('answers and line status in plain words', () => {
  assert.equal(E.answerText('none', 'none'), 'No agreed reviewer answer yet.');
  assert.equal(E.answerText('same', 'none'), 'Reviewers agree: same person.');
  assert.equal(E.answerText('different', 'same'), 'Reviewers agree: different people. You said: same person.');
  assert.equal(E.answerText('none', 'unsure'), 'No agreed reviewer answer yet. You were not sure.');
  assert.match(E.statusText('proposed'), /Proposed by the computer/);
  assert.match(E.statusText('confirmed'), /Confirmed by reviewers/);
  assert.match(E.statusText('rejected'), /different people/);
  assert.match(E.statusText('???'), /Proposed/);
});

test('the more-like-this chain: grows, cuts back when you return to a photo, never gets long', () => {
  let c = E.chainPush([], { id: 'a', label: 'A' });
  c = E.chainPush(c, { id: 'b', label: 'B' });
  c = E.chainPush(c, { id: 'c', label: 'C' });
  assert.deepEqual(c.map(x => x.id), ['a', 'b', 'c']);
  assert.deepEqual(E.chainPush(c, { id: 'b' }).map(x => x.id), ['a', 'b'], 'going back to B drops C');
  assert.deepEqual(E.chainPush(c, { id: 'c' }).map(x => x.id), ['a', 'b', 'c'], 'same photo again changes nothing');
  assert.deepEqual(E.chainTrim(c, 0).map(x => x.id), ['a']);
  assert.deepEqual(E.chainTrim(c, 99).map(x => x.id), ['a', 'b', 'c']);
  let long = [];
  for (let i = 0; i < 30; i++) long = E.chainPush(long, { id: 'p' + i });
  assert.equal(long.length, E.CHAIN_MAX);
  assert.equal(long[0].id, 'p0', 'where you started stays');
  assert.equal(long[long.length - 1].id, 'p29');
  assert.equal(E.chainPush(null, { id: 'z' })[0].label, 'z');
});

test('Browse state round-trips through the address and is clamped', () => {
  const s = E.parseBrowse('?view=people&q=ada&album=Album%20A&cat=album&person=ada%20lovelace&has=1');
  assert.deepEqual(s, { view: 'people', q: 'ada', album: 'Album A', cat: 'album', person: 'ada lovelace', has: true });
  assert.deepEqual(E.parseBrowse(''), { view: 'photos', q: '', album: '', cat: '', person: '', has: false });
  assert.equal(E.parseBrowse('?view=evil').view, 'photos');
  assert.equal(E.parseBrowse('?q=' + 'x'.repeat(500)).q.length, 100);
  assert.deepEqual(E.parseBrowse(E.browseHref(s).replace('browse.html', '')), s);
  assert.equal(E.browseHref({ view: 'photos', q: '', album: '', cat: '', person: '', has: false }), 'browse.html');
  assert.deepEqual(E.browseQuery(s, 60, 60), { q: 'ada', album: 'Album A', cat: 'album', person: 'ada lovelace', has_suggestions: 1, offset: 60, limit: 60 });
  assert.deepEqual(E.browseQuery({ view: 'photos' }, 0, 90), { limit: 90 });
});

test('photo and graph links; back targets are only this site’s Browse or Graph', () => {
  assert.equal(E.photoHref('abc'), 'photo.html?id=abc');
  assert.equal(E.photoHref('a b', 'browse.html?q=x'), 'photo.html?id=a%20b&back=browse.html%3Fq%3Dx');
  assert.equal(E.safeBack('browse.html?q=ada&view=people'), 'browse.html?q=ada&view=people');
  assert.equal(E.safeBack('graph.html?center=p%3Aada'), 'graph.html?center=p%3Aada');
  assert.equal(E.safeBack('hierarchy.html'), 'hierarchy.html');
  assert.equal(E.safeBack('picturetree.html?root=img1&depth=1'), 'picturetree.html?root=img1&depth=1');
  assert.equal(E.safeBack('family.html?root=Ada%20Lovelace'), 'family.html?root=Ada%20Lovelace');
  assert.equal(E.safeBack('family.html?root=<x>'), 'browse.html');
  for (const bad of ['http://evil.example/', '//evil', 'javascript:alert(1)', 'review.html', '', null, 'browse.html#x', 'browse.html?<script>']) assert.equal(E.safeBack(bad), 'browse.html', String(bad));
  assert.equal(E.graphHref(''), 'graph.html');
  assert.equal(E.graphHref('img1'), 'graph.html?center=img1');
  assert.equal(E.graphHref('p:ada', { depth: 2, album: 'A', min: 0.4, show: ['confirmed'] }), 'graph.html?center=p%3Aada&depth=2&album=A&min=0.4&show=confirmed');
  const g = E.parseGraph('?center=p%3Aada&depth=2&album=A&min=0.4&show=confirmed,evil');
  assert.deepEqual(g, { center: 'p:ada', depth: 2, min: 0.4, album: 'A', show: ['confirmed'] });
  assert.deepEqual(E.parseGraph(''), { center: '', depth: 1, min: 0.3, album: '', show: ['proposed', 'confirmed', 'rejected'] });
  assert.equal(E.parseGraph('?depth=9').depth, 1);
  assert.equal(E.parseGraph('?min=abc').min, 0.3);
  assert.equal(E.parseGraph('?min=7').min, 0.95);
  assert.deepEqual(E.parseGraph(E.graphHref('x', g).replace('graph.html', '')), Object.assign({}, g, { center: 'x' }));
  assert.deepEqual(E.graphQuery(E.parseGraph('?center=img1&album=A')), { depth: 1, min_score: 0.3, show: 'proposed,confirmed,rejected', center: 'img1', album: 'A' });
  assert.equal(E.isGroupId('p:ada'), true);
  assert.equal(E.isGroupId('a:Album'), true);
  assert.equal(E.isGroupId('0e8b340a95a1820e'), false);
});

test('keyboard moves through a grid and through faces', () => {
  assert.equal(E.gridMove(0, 'ArrowRight', 4, 10), 1);
  assert.equal(E.gridMove(0, 'ArrowLeft', 4, 10), 0);
  assert.equal(E.gridMove(1, 'ArrowDown', 4, 10), 5);
  assert.equal(E.gridMove(8, 'ArrowDown', 4, 10), 9, 'stops at the last one');
  assert.equal(E.gridMove(5, 'ArrowUp', 4, 10), 1);
  assert.equal(E.gridMove(2, 'ArrowUp', 4, 10), 0);
  assert.equal(E.gridMove(5, 'Home', 4, 10), 0);
  assert.equal(E.gridMove(5, 'End', 4, 10), 9);
  assert.equal(E.gridMove(5, 'x', 4, 10), 5);
  assert.equal(E.gridMove(0, 'ArrowRight', 4, 0), -1);
  assert.equal(E.faceStep(0, -1, 3), 2);
  assert.equal(E.faceStep(2, 1, 3), 0);
  assert.equal(E.faceStep(0, 1, 0), 0);
});

test('flag reasons and the comment body', () => {
  assert.deepEqual(E.REASONS.map(r => r.value), ['wrong_name', 'not_a_face', 'duplicate', 'other']);
  assert.equal(E.reasonLabel('wrong_name'), 'The name is wrong');
  assert.match(E.reasonLabel('missing_face'), /older flag/);
  assert.equal(E.reasonLabel('nonsense'), 'Something else');
  assert.equal(E.reasonOptions('wrong_name').length, 4);
  assert.deepEqual(E.reasonOptions('wrong_box').map(r => r.value), ['wrong_name', 'not_a_face', 'duplicate', 'other', 'wrong_box']);
  assert.deepEqual(E.flagBody('hi', true, 'duplicate', 'same as X'), { comment: 'hi', flag: true, flag_note: 'same as X', flag_extra: 'duplicate' });
  assert.deepEqual(E.flagBody('hi', false, 'duplicate', 'same as X'), { comment: 'hi', flag: false, flag_note: '', flag_extra: '' });
  assert.equal(E.flagBody('', true, '', '').flag_extra, 'other');
  assert.equal(E.flagBody('x'.repeat(3000), false).comment.length, 2000);
  assert.equal(E.flagBody('', true, 'other', 'y'.repeat(2000)).flag_note.length, 1000);
});

test('graph messages: truncation, summary and the empty states', () => {
  assert.equal(E.truncationText({ truncated: false }), '');
  const g = { truncated: true, omitted_nodes: 40, counts: { nodes: 150, edges: 400, by_status: { confirmed: 2, rejected: 1, proposed: 397 } }, level: 'photo' };
  assert.match(E.truncationText(g), /Showing the 150 strongest \(40 more were left out\)/);
  assert.match(E.truncationText(g), /Raise the minimum similarity/);
  assert.equal(E.graphSummary(g), '150 photographs, 400 lines, 2 confirmed, 1 marked different');
  assert.equal(E.graphSummary({ level: 'group', counts: { nodes: 3, edges: 1, by_status: {} } }), '3 people and folders, 1 line');
  assert.equal(E.graphSummary(null), '');
  assert.match(E.emptyGraphText({ available: false }), /no .*links/);
  assert.match(E.emptyGraphText({ available: true }), /Lower it/);
});
