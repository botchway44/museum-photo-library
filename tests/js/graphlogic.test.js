// Unit tests of review_server/static/js/graphlogic.js: deterministic force layout, zoom/pan maths, line styles. Synthetic graphs only.
const test = require('node:test');
const assert = require('node:assert/strict');
const G = require('../../review_server/static/js/graphlogic.js');

function ring(n, score) {
  const nodes = [{ id: 'c', depth: 0, center: true }], edges = [];
  for (let i = 0; i < n; i++) { nodes.push({ id: 'n' + i, depth: 1 }); edges.push({ a: 'c', b: 'n' + i, score: score === undefined ? 0.5 : score, status: 'proposed' }); }
  return { nodes, edges };
}
function settle(g, prev) {
  const s = G.setRadii(G.init(g.nodes, g.edges, { prev }), g.nodes);
  G.run(s, 600);
  return s;
}

test('layout is deterministic: same graph, same picture, whatever the input order', () => {
  const g = ring(20);
  const a = G.positions(settle(g)), b = G.positions(settle({ nodes: g.nodes.slice().reverse(), edges: g.edges.slice().reverse() }));
  for (const id of Object.keys(a)) {
    assert.ok(Math.abs(a[id].x - b[id].x) < 1e-6 && Math.abs(a[id].y - b[id].y) < 1e-6, id);
  }
});

test('layout settles, keeps the centre in the middle and nodes apart', () => {
  const s = settle(ring(30));
  assert.ok(G.settled(s), 'cooled down');
  assert.deepEqual([s.pos.c.x, s.pos.c.y], [0, 0], 'the centre stays where it was put');
  const minAllowed = 2 * G.R_NODE;
  assert.ok(G.minDistance(s) > minAllowed, 'no two circles overlap: ' + G.minDistance(s));
  const b = G.bounds(s);
  assert.ok(b.w > 100 && b.w < 2500 && b.h > 100 && b.h < 2500, JSON.stringify(b));
});

test('a stronger line pulls its two ends closer', () => {
  const nodes = [{ id: 'c', depth: 0, center: true }, { id: 'strong', depth: 1 }, { id: 'weak', depth: 1 }];
  const edges = [{ a: 'c', b: 'strong', score: 0.85, status: 'proposed' }, { a: 'c', b: 'weak', score: 0.25, status: 'proposed' }];
  const s = settle({ nodes, edges });
  const d = id => Math.hypot(s.pos[id].x, s.pos[id].y);
  assert.ok(d('strong') < d('weak'), d('strong') + ' < ' + d('weak'));
  assert.ok(G.restLength(0.9) < G.restLength(0.3));
});

test('150 nodes and 600 lines settle quickly and without NaN', () => {
  const nodes = [{ id: 'c', depth: 0, center: true }], edges = [];
  for (let i = 0; i < 149; i++) nodes.push({ id: 'n' + i, depth: 1 + (i % 2) });
  for (let i = 0; i < 600; i++) edges.push({ a: nodes[i % 150].id, b: nodes[(i * 7 + 1) % 150].id, score: 0.3 + (i % 50) / 100, status: 'proposed' });
  const t0 = Date.now();
  const s = settle({ nodes, edges });
  assert.ok(Date.now() - t0 < 3000, 'took ' + (Date.now() - t0) + ' ms');
  for (const id of s.ids) assert.ok(isFinite(s.pos[id].x) && isFinite(s.pos[id].y), id);
});

test('edge cases: nothing, one node, lines to unknown nodes, a line from a node to itself, identical start positions', () => {
  const s0 = settle({ nodes: [], edges: [] });
  assert.deepEqual(G.bounds(s0), { x: -100, y: -100, w: 200, h: 200 });
  const s1 = settle({ nodes: [{ id: 'x', depth: 0, center: true }], edges: [] });
  assert.deepEqual([s1.pos.x.x, s1.pos.x.y], [0, 0]);
  const s2 = settle({ nodes: [{ id: 'a', depth: 0 }, { id: 'b', depth: 0 }], edges: [{ a: 'a', b: 'zz', score: 0.5 }, { a: 'a', b: 'a', score: 0.5 }, { a: 'a', b: 'b', score: 0.5 }] });
  assert.equal(s2.links.length, 1);
  const st = G.init([{ id: 'a', depth: 0 }, { id: 'b', depth: 0 }], [], { prev: { a: { x: 5, y: 5 }, b: { x: 5, y: 5 } } });
  G.run(st, 50);
  assert.ok(G.minDistance(st) > 0, 'nodes on the same spot are pushed apart');
});

test('nodes that were already drawn keep their place when the graph changes', () => {
  const g = ring(8);
  const first = G.positions(settle(g));
  const g2 = { nodes: g.nodes.concat([{ id: 'extra', depth: 1 }]), edges: g.edges.concat([{ a: 'c', b: 'extra', score: 0.4, status: 'proposed' }]) };
  const st = G.init(g2.nodes, g2.edges, { prev: first });
  for (const id of Object.keys(first)) assert.deepEqual([st.pos[id].x, st.pos[id].y], [first[id].x, first[id].y]);
  assert.equal(st.pos.c.fixed, false, 'a centre that already has a place is not pinned again');
});

test('fit puts the whole picture inside the window; zoom keeps the point under the pointer still', () => {
  const b = { x: -400, y: -300, w: 800, h: 600 };
  const v = G.fit(b, 1000, 500, 20);
  const tl = G.toScreen(v, b.x, b.y), br = G.toScreen(v, b.x + b.w, b.y + b.h);
  assert.ok(tl.x >= 19 && tl.y >= 19 && br.x <= 981 && br.y <= 481, JSON.stringify([tl, br]));
  const z = G.zoomAt(v, v.k * 2, 300, 200);
  const before = G.toWorld(v, 300, 200), after = G.toWorld(z, 300, 200);
  assert.ok(Math.abs(before.x - after.x) < 1e-9 && Math.abs(before.y - after.y) < 1e-9);
  assert.equal(G.zoomAt(v, 100, 0, 0).k, G.MAX_K);
  assert.equal(G.zoomAt(v, 0.0001, 0, 0).k, G.MIN_K);
  assert.deepEqual(G.panBy({ k: 2, x: 5, y: 6 }, 10, -4), { k: 2, x: 15, y: 2 });
  assert.ok(G.fit({ x: 0, y: 0, w: 10, h: 10 }, 800, 600).k <= 1.6, 'a tiny graph is not blown up');
  assert.deepEqual(G.fit({ x: 0, y: 0, w: 0, h: 0 }, 0, 0).k > 0, true);
  assert.ok(G.wheelFactor(-100) > 1 && G.wheelFactor(100) < 1 && G.wheelFactor(1e9) > 0);
});

test('line style: thickness follows similarity; dashed = proposed, solid = confirmed, dotted = rejected', () => {
  assert.ok(G.edgeWidth(0.8) > G.edgeWidth(0.4) && G.edgeWidth(0.4) > G.edgeWidth(0.2));
  assert.equal(G.edgeWidth(0.1), 1);
  assert.equal(G.edgeWidth(5), 6);
  assert.equal(G.edgeStyle({ score: 0.5, status: 'proposed' }).dash, '7 5');
  assert.equal(G.edgeStyle({ score: 0.5, status: 'confirmed' }).dash, '');
  assert.equal(G.edgeStyle({ score: 0.5, status: 'rejected' }).dash, '1.5 5');
  assert.equal(G.edgeStyle({ score: 0.5, status: 'whatever' }).status, 'proposed');
  assert.ok(G.edgeStyle({ score: 0.7, status: 'proposed' }).opacity > G.edgeStyle({ score: 0.3, status: 'proposed' }).opacity, 'weak suggestions are fainter');
  assert.ok(G.edgeStyle({ score: 0.2, status: 'proposed' }).opacity >= 0.3 && G.edgeStyle({ score: 0.99, status: 'proposed' }).opacity <= 0.85);
  assert.equal(G.edgeStyle({ score: 0.2, status: 'confirmed' }).opacity, 1);
  assert.equal(G.edgeStyle({ score: 0.2, status: 'rejected' }).opacity, 1);
  assert.equal(G.edgeStyle({ score: 0.5, status: 'confirmed' }).cls, 'gedge confirmed');
  assert.equal(G.LEGEND.length, 4);
  assert.ok(G.LEGEND.every(l => !/same person|identity/i.test(l.text) || /reviewers/.test(l.text)), 'only reviewers confirm anything');
});

test('labels are short, neighbours and accessible line text work', () => {
  assert.equal(G.shortLabel('Ada Lovelace'), 'Ada Lovelace');
  assert.ok(G.shortLabel('A very long name from a file name that goes on and on', 22).length <= 22);
  assert.ok(G.shortLabel('A very long name from a file name that goes on and on', 22).endsWith('…'));
  assert.equal(G.shortLabel(null), '');
  assert.deepEqual(Object.keys(G.neighbours([{ a: 'x', b: 'y' }, { a: 'z', b: 'x' }, { a: 'y', b: 'z' }], 'x')).sort(), ['y', 'z']);
  const t = G.edgeLabel({ a: 'a', b: 'b', score: 0.456, status: 'confirmed' }, id => id.toUpperCase());
  assert.match(t, /A and B/);
  assert.match(t, /0\.46/);
  assert.match(t, /confirmed by reviewers/);
});

test('radius: the centre is the biggest, groups are a bit bigger than photographs', () => {
  assert.ok(G.radius({ center: true }) > G.radius({ kind: 'person' }) && G.radius({ kind: 'person' }) > G.radius({ kind: 'photo' }));
});
