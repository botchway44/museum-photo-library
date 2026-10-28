/* Pure logic of the Graph page (no DOM, no network): a small deterministic force layout, zoom and pan maths, line styles. Unit-tested in
 * tests/js/graphlogic.test.js. Nodes are {id, depth?, center?, kind?}; edges are {a, b, score, status}. Positions are in "world" units; the page
 * draws world point (x, y) at screen point (x * k + vx, y * k + vy). Nothing here is random: the start positions come from a hash of the node id,
 * so the same graph always settles into the same picture. */
(function (root) {
  'use strict';
  var R_NODE = 22, R_CENTER = 30, R_GROUP = 26, MIN_K = 0.15, MAX_K = 4, REP = 9000, SPRING = 0.12;

  function num(v) { v = Number(v); return isFinite(v) ? v : 0; }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function hash(s) {                       // FNV-1a, 32 bit
    var h = 0x811c9dc5;
    for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = (h * 0x01000193) >>> 0; }
    return h >>> 0;
  }
  function radius(n) { return n && n.center ? R_CENTER : (n && n.kind && n.kind !== 'photo' ? R_GROUP : R_NODE); }

  // a line is shorter the more similar its two faces look; a stronger line pulls its two ends closer
  function restLength(score) { return 175 - 115 * clamp((num(score) - 0.15) / 0.65, 0, 1); }

  // ---------------------------------------------------------------- layout
  // opts.prev = {id: {x, y}} from the last picture: nodes that were already there start where they were (the picture does not jump when a filter changes)
  function init(nodes, edges, opts) {
    opts = opts || {};
    var prev = opts.prev || {}, pos = {}, ids = [];
    var sorted = nodes.slice().sort(function (a, b) { return (num(a.depth) - num(b.depth)) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0); });
    var byDepth = {};
    sorted.forEach(function (n) { (byDepth[num(n.depth)] = byDepth[num(n.depth)] || []).push(n); });
    sorted.forEach(function (n) {
      var d = num(n.depth), ring = byDepth[d], i = ring.indexOf(n), h = hash(n.id);
      var p;
      if (prev[n.id]) p = { x: prev[n.id].x, y: prev[n.id].y };
      else if (n.center) p = { x: 0, y: 0 };
      else {
        var r = d === 0 ? 40 + 8 * Math.sqrt(i + 1) : 120 * d + 12 * Math.sqrt(ring.length);
        var a = (i * 2.399963229728653) + (h % 628) / 100;      // golden angle, plus a small push from the id
        p = { x: Math.cos(a) * r, y: Math.sin(a) * r };
      }
      pos[n.id] = { x: p.x, y: p.y, vx: 0, vy: 0, fixed: !!(n.center && !prev[n.id] && sorted.length > 1) };
      ids.push(n.id);
    });
    var known = {}, links = [], deg = {};
    ids.forEach(function (i) { known[i] = 1; deg[i] = 0; });
    edges.forEach(function (e) { if (known[e.a] && known[e.b] && e.a !== e.b) { deg[e.a]++; deg[e.b]++; } });
    // a node with many lines is pulled by each of them less, so a crowded graph spreads out instead of collapsing into a ball
    edges.forEach(function (e) { if (known[e.a] && known[e.b] && e.a !== e.b) links.push({ a: e.a, b: e.b, len: restLength(e.score), w: (0.5 + 0.5 * clamp(num(e.score), 0, 1)) / Math.sqrt(Math.min(deg[e.a], deg[e.b])) }); });
    return { pos: pos, ids: ids, links: links, alpha: 1, radius: {}, steps: 0 };
  }
  function setRadii(state, nodes) { nodes.forEach(function (n) { state.radius[n.id] = radius(n); }); return state; }

  function step(state) {
    var ids = state.ids, n = ids.length, i, j, a, b, dx, dy, d2, d, f, rA, rB, min;
    if (n < 2) { state.alpha *= 0.9; return state; }
    var al = state.alpha;
    for (i = 0; i < n; i++) {
      a = state.pos[ids[i]];
      for (j = i + 1; j < n; j++) {
        b = state.pos[ids[j]];
        dx = a.x - b.x; dy = a.y - b.y; d2 = dx * dx + dy * dy;
        if (d2 > 360000) continue;                           // farther than 600: no push
        if (d2 < 0.01) { dx = ((hash(ids[i] + ids[j]) % 100) - 50) / 50; dy = 0.5; d2 = dx * dx + dy * dy; }
        d = Math.sqrt(d2);
        f = REP / d2;                                        // repulsion
        rA = state.radius[ids[i]] || R_NODE; rB = state.radius[ids[j]] || R_NODE; min = rA + rB + 14;
        if (d < min) f += (min - d) * 0.9;                   // never overlap
        f *= al > 0.3 ? 1 : 0.3 + al;
        dx /= d; dy /= d;
        a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
      }
    }
    state.links.forEach(function (l) {
      a = state.pos[l.a]; b = state.pos[l.b];
      dx = b.x - a.x; dy = b.y - a.y; d = Math.sqrt(dx * dx + dy * dy) || 0.01;
      f = (d - l.len) * SPRING * l.w * al;
      dx /= d; dy /= d;
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    });
    for (i = 0; i < n; i++) {
      a = state.pos[ids[i]];
      if (a.fixed) { a.vx = a.vy = 0; continue; }
      a.vx -= a.x * 0.012 * al; a.vy -= a.y * 0.012 * al;      // gentle pull to the middle
      a.vx *= 0.62; a.vy *= 0.62;
      var sp = Math.sqrt(a.vx * a.vx + a.vy * a.vy);
      if (sp > 40) { a.vx *= 40 / sp; a.vy *= 40 / sp; }
      a.x += a.vx; a.y += a.vy;
    }
    state.alpha = Math.max(0, al * 0.985);
    state.steps++;
    return state;
  }
  function run(state, iterations) {
    for (var i = 0; i < iterations && !settled(state); i++) step(state);
    return state;
  }
  function settled(state) { return state.alpha < 0.03; }
  function reheat(state, alpha) { state.alpha = Math.max(state.alpha, alpha === undefined ? 0.5 : alpha); return state; }
  function positions(state) { var o = {}; state.ids.forEach(function (i) { o[i] = { x: state.pos[i].x, y: state.pos[i].y }; }); return o; }
  function bounds(state) {
    var minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    state.ids.forEach(function (i) {
      var p = state.pos[i], r = (state.radius[i] || R_NODE) + 18;
      minx = Math.min(minx, p.x - r); maxx = Math.max(maxx, p.x + r); miny = Math.min(miny, p.y - r); maxy = Math.max(maxy, p.y + r + 14);
    });
    if (!state.ids.length) return { x: -100, y: -100, w: 200, h: 200 };
    return { x: minx, y: miny, w: maxx - minx, h: maxy - miny };
  }
  function minDistance(state) {
    var m = Infinity;
    for (var i = 0; i < state.ids.length; i++) for (var j = i + 1; j < state.ids.length; j++) {
      var a = state.pos[state.ids[i]], b = state.pos[state.ids[j]];
      m = Math.min(m, Math.hypot(a.x - b.x, a.y - b.y));
    }
    return m;
  }

  // ---------------------------------------------------------------- zoom and pan
  function view0() { return { k: 1, x: 0, y: 0 }; }
  function fit(b, W, H, pad) {
    pad = pad === undefined ? 24 : pad;
    W = Math.max(1, num(W) - 2 * pad); H = Math.max(1, num(H) - 2 * pad);
    var k = clamp(Math.min(W / Math.max(1, b.w), H / Math.max(1, b.h)), MIN_K, 1.6);
    return { k: k, x: pad + (W - b.w * k) / 2 - b.x * k, y: pad + (H - b.h * k) / 2 - b.y * k };
  }
  function zoomAt(v, k2, sx, sy) {
    k2 = clamp(k2, MIN_K, MAX_K);
    var wx = (sx - v.x) / v.k, wy = (sy - v.y) / v.k;
    return { k: k2, x: sx - wx * k2, y: sy - wy * k2 };
  }
  function panBy(v, dx, dy) { return { k: v.k, x: v.x + dx, y: v.y + dy }; }
  function toWorld(v, sx, sy) { return { x: (sx - v.x) / v.k, y: (sy - v.y) / v.k }; }
  function toScreen(v, x, y) { return { x: x * v.k + v.x, y: y * v.k + v.y }; }
  function wheelFactor(deltaY) { return Math.exp(-clamp(num(deltaY), -400, 400) * 0.0016); }

  // ---------------------------------------------------------------- how a line and a label look
  function edgeWidth(score) { return Math.round((1 + 5 * clamp((num(score) - 0.2) / 0.6, 0, 1)) * 10) / 10; }
  var DASH = { proposed: '7 5', confirmed: '', rejected: '1.5 5' };
  function edgeStyle(e) {
    var st = e && (e.status === 'confirmed' || e.status === 'rejected') ? e.status : 'proposed';
    // a weak suggestion is also fainter, so a crowded graph shows its strong lines first; confirmed and rejected lines are always fully drawn
    var op = st === 'proposed' ? Math.round((0.3 + 0.55 * clamp((num(e && e.score) - 0.2) / 0.5, 0, 1)) * 100) / 100 : 1;
    return { width: edgeWidth(e && e.score), dash: DASH[st], cls: 'gedge ' + st, status: st, opacity: op };
  }
  function shortLabel(text, max) {
    text = String(text || '').replace(/\s+/g, ' ').trim();
    max = max || 22;
    return text.length > max ? text.slice(0, max - 1).replace(/\s+\S*$/, function (m) { return m.length > 8 ? '' : m; }).trim() + '…' : text;
  }
  function neighbours(edges, id) {
    var out = {};
    edges.forEach(function (e) { if (e.a === id) out[e.b] = 1; else if (e.b === id) out[e.a] = 1; });
    return out;
  }
  // an edge's accessible description: both labels, the score, the status
  function edgeLabel(e, labelOf) {
    var st = e.status === 'confirmed' ? 'confirmed by reviewers' : e.status === 'rejected' ? 'reviewers say different people' : 'proposed by the computer';
    return 'Line between ' + labelOf(e.a) + ' and ' + labelOf(e.b) + ': looks similar (' + num(e.score).toFixed(2) + '), ' + st;
  }
  var LEGEND = [
    { key: 'proposed', text: 'Dashed grey: the computer’s suggestion (not checked)' },
    { key: 'confirmed', text: 'Solid green: confirmed by reviewers' },
    { key: 'rejected', text: 'Red dotted: reviewers say different people' },
    { key: 'width', text: 'Thicker line: faces look more alike' }
  ];

  var exp = { R_NODE: R_NODE, R_CENTER: R_CENTER, R_GROUP: R_GROUP, MIN_K: MIN_K, MAX_K: MAX_K, hash: hash, radius: radius, restLength: restLength, init: init, setRadii: setRadii,
              step: step, run: run, settled: settled, reheat: reheat, positions: positions, bounds: bounds, minDistance: minDistance, view0: view0, fit: fit, zoomAt: zoomAt,
              panBy: panBy, toWorld: toWorld, toScreen: toScreen, wheelFactor: wheelFactor, edgeWidth: edgeWidth, edgeStyle: edgeStyle, shortLabel: shortLabel,
              neighbours: neighbours, edgeLabel: edgeLabel, LEGEND: LEGEND };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.GraphLogic = exp;
})(typeof window !== 'undefined' ? window : this);
