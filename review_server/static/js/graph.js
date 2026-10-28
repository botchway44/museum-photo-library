/* Graph page: a map of which photographs (or people and album folders) the computer finds similar. Every line is a PROPOSAL; dashed grey = the
 * computer's suggestion, solid green = confirmed by reviewers, red dotted = reviewers say different people. Layout and zoom maths are in
 * graphlogic.js (unit-tested); the picture is plain SVG so nodes can be focused with the keyboard. Strict CSP: no inline styles or scripts,
 * line and node looks come from CSS classes (css/app.css) and SVG attributes. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, G = window.GraphLogic, X = window.Explore, api = window.WebApi.createApi();
  var NS = 'http://www.w3.org/2000/svg';
  var state = E.parseGraph(location.search);
  var data = null, lay = null, view = G.view0(), els = { nodes: {}, edges: [] }, nodeInfo = {}, albums = [], token = 0, ready = false, error = '', anim = 0, fitNext = true, hasData = false;
  var refs = {};
  C.watchOnline();

  function svg(tag, attrs) {
    var e = document.createElementNS(NS, tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { if (attrs[k] !== undefined && attrs[k] !== null && attrs[k] !== false) e.setAttribute(k, String(attrs[k])); });
    return e;
  }
  function here() { return E.graphHref(state.center, state); }
  function labelOf(id) { var n = nodeInfo[id]; return n ? n.label || E.NO_NAME : id; }

  // ---------------------------------------------------------------- the shell
  function buildShell() {
    var main = $('#main');
    C.clear(main);
    var bar = el('div', { class: 'xbar gbar', role: 'group', 'aria-label': 'Graph options' });
    var cen = el('span', { class: 'gcentre' });
    cen.append(el('span', { class: 'lbl' }, 'Centred on'), el('b', { id: 'gcentre-label' }, 'Overview'));
    var ov = el('button', { type: 'button', class: 'b ghost tb', id: 'btn-overview' }, 'Overview');
    ov.addEventListener('click', function () { setCenter(''); });
    var fa = el('select', { id: 'g-album', 'aria-label': 'Album folder' });
    fa.addEventListener('change', function () { state.album = fa.value; reload(); });
    var min = el('input', { type: 'range', id: 'g-min', min: '0', max: '0.9', step: '0.05', 'aria-label': 'Minimum similarity' });
    var minv = el('output', { id: 'g-min-val', for: 'g-min' });
    min.addEventListener('input', function () { minv.textContent = Number(min.value).toFixed(2); });
    min.addEventListener('change', function () { state.min = Number(min.value); reload(); });
    var depth = el('select', { id: 'g-depth', 'aria-label': 'How many steps from the centre' });
    depth.append(el('option', { value: '1' }, '1 step'), el('option', { value: '2' }, '2 steps'));
    depth.addEventListener('change', function () { state.depth = Number(depth.value) === 2 ? 2 : 1; reload(); });
    var shows = el('span', { class: 'gshow', role: 'group', 'aria-label': 'Which lines to show' });
    [['proposed', 'Proposed'], ['confirmed', 'Confirmed'], ['rejected', 'Different']].forEach(function (s) {
      var l = el('label', { class: 'xcheck', for: 'g-show-' + s[0] }), c = el('input', { type: 'checkbox', id: 'g-show-' + s[0] });
      c.addEventListener('change', function () {
        var on = ['proposed', 'confirmed', 'rejected'].filter(function (k) { var b = $('#g-show-' + k); return b && b.checked; });
        if (!on.length) { c.checked = true; return; }          // at least one kind of line must stay on
        state.show = on; reload();
      });
      l.append(c, document.createTextNode(' ' + s[1]));
      shows.append(l);
      refs['show_' + s[0]] = c;
    });
    var lab = function (t, f) { return el('label', { class: 'lbl glab', for: f }, t); };
    bar.append(cen, ov, lab('Album folder', 'g-album'), fa, lab('Minimum similarity', 'g-min'), min, minv, lab('Steps', 'g-depth'), depth, shows);
    var line = el('p', { class: 'gline', id: 'gline' }, E.GRAPH_LINE);
    var stage = el('div', { class: 'gstage', id: 'gstage' });
    var s = svg('svg', { id: 'gsvg', class: 'gsvg', role: 'group', 'aria-label': 'Graph of similar faces. Lines are suggestions, not identities. Tab moves between nodes; arrow keys move the picture; plus and minus zoom.', tabindex: '0' });
    var defs = svg('defs');
    [['clip-n', 'circle', { r: G.R_NODE }], ['clip-c', 'circle', { r: G.R_CENTER }], ['clip-g', 'circle', { r: G.R_GROUP }], ['clip-a', 'rect', { x: -G.R_GROUP, y: -G.R_GROUP, width: 2 * G.R_GROUP, height: 2 * G.R_GROUP, rx: 7 }]].forEach(function (c) {
      var cp = svg('clipPath', { id: c[0] });
      cp.append(svg(c[1], c[2]));
      defs.append(cp);
    });
    var gview = svg('g', { id: 'gview' }), ge = svg('g', { class: 'gedges' }), gn = svg('g', { class: 'gnodes' });
    gview.append(ge, gn);
    s.append(defs, gview);
    var trunc = el('p', { class: 'gtrunc hidden', id: 'gtrunc', role: 'status' });
    var msg = el('p', { class: 'gmsg hidden', id: 'gmsg', role: 'status' });
    var leg = el('details', { class: 'glegend', id: 'glegend' });
    if (window.innerWidth >= 1200 && window.innerHeight >= 700) leg.setAttribute('open', '');
    leg.append(el('summary', 0, 'Legend'));
    var ul = el('ul', { class: 'gleglist' });
    G.LEGEND.forEach(function (l) {
      var li = el('li'), sw = svg('svg', { class: 'gsample', width: 34, height: 10, 'aria-hidden': 'true', focusable: 'false' });
      if (l.key === 'width') { sw.append(svg('line', { x1: 2, y1: 5, x2: 32, y2: 5, class: 'gedge proposed', 'stroke-width': 5 })); }
      else sw.append(svg('line', { x1: 2, y1: 5, x2: 32, y2: 5, class: 'gedge ' + l.key, 'stroke-width': 3, 'stroke-dasharray': G.edgeStyle({ status: l.key }).dash || null }));
      li.append(sw, el('span', 0, l.text));
      ul.append(li);
    });
    ['Round picture: one photograph.', 'Round picture with a number: a person (name from file names, provisional) and how many photographs.', 'Square picture: an album folder (context only).'].forEach(function (t) { ul.append(el('li', 0, t)); });
    leg.append(ul);
    stage.append(s, trunc, msg, leg);

    var ctl = el('div', { class: 'ctl' }), row = el('div', { class: 'row answers', role: 'group', 'aria-label': 'Move and zoom the graph', 'data-n': '4' });
    row.append(X.btn('Zoom in', 'btn-zin', '', function () { zoomBy(1.4); }, '+'), X.btn('Zoom out', 'btn-zout', '', function () { zoomBy(1 / 1.4); }, '-'),
               X.btn('Fit', 'btn-fit', 'primary', fit, '0'), X.btn('Reset', 'btn-reset', '', reset));
    var sum = el('span', { class: 'pos', id: 'gsummary', 'aria-live': 'polite' }, 'Loading...');
    var back = el('a', { class: 'b ghost tb', id: 'btn-back', href: 'browse.html' }, '← Browse');
    ctl.append(row, X.toolbar([back], [sum], [X.keysButton()]));
    main.append(bar, line, stage, ctl);
    Object.assign(refs, { fa: fa, min: min, minv: minv, depth: depth, svg: s, gview: gview, ge: ge, gn: gn, trunc: trunc, msg: msg, sum: sum, cen: $('#gcentre-label'), ov: ov, stage: stage });
    wire(s);
  }
  function syncControls() {
    refs.min.value = String(state.min); refs.minv.textContent = state.min.toFixed(2);
    refs.depth.value = String(state.depth);
    ['proposed', 'confirmed', 'rejected'].forEach(function (k) { refs['show_' + k].checked = state.show.indexOf(k) >= 0; });
    if (refs.fa.options.length > 1) refs.fa.value = state.album;
    refs.ov.classList.toggle('hidden', !state.center);
    refs.cen.textContent = !state.center ? 'Overview' : (nodeInfo[state.center] ? nodeInfo[state.center].label : state.center.replace(/^[pa]:/, ''));
  }
  function fillAlbums() {
    C.clear(refs.fa);
    refs.fa.append(el('option', { value: '' }, 'All album folders'));
    albums.forEach(function (a) { refs.fa.append(el('option', { value: a.name }, a.name + ' (' + a.count + ')')); });
    refs.fa.value = state.album;
  }

  // ---------------------------------------------------------------- loading and drawing
  function setCenter(id, noPush) {
    state.center = id || '';
    if (!noPush) { try { history.pushState(null, '', here()); } catch (e) { /* ignore */ } }
    fitNext = true; lay = null;
    reload(true);
  }
  function reload(keepUrl) {
    syncControls();
    if (!keepUrl) { try { history.replaceState(null, '', here()); } catch (e) { /* ignore */ } }
    var my = ++token;
    refs.sum.textContent = 'Loading...';
    api.explore.graph(E.graphQuery(state)).then(function (j) {
      if (my !== token) return;
      data = j; hasData = true; error = '';
      nodeInfo = {}; j.nodes.forEach(function (n) { nodeInfo[n.id] = n; });
      draw();
    }, function (e) {
      if (my !== token) return;
      if (e && e.status === 404 && state.center) { state.center = ''; fitNext = true; lay = null; C.setMsg('That photograph or group is not available any more. Showing the overview.', true); reload(); return; }
      if (e && e.status === 401) return;
      error = 'Could not load the graph: ' + (e && e.message ? e.message : 'unknown error');
      refs.sum.textContent = error;
    });
  }
  function nodeClass(n) { return 'gnode ' + n.kind + (n.center ? ' center' : ''); }
  function clipOf(n) { return n.center ? 'clip-c' : n.kind === 'album' ? 'clip-a' : n.kind === 'person' ? 'clip-g' : 'clip-n'; }
  function draw() {
    var prev = lay ? G.positions(lay) : {};
    C.clear(refs.ge); C.clear(refs.gn);
    els = { nodes: {}, edges: [] };
    lay = G.setRadii(G.init(data.nodes, data.edges, { prev: prev }), data.nodes);
    G.run(lay, 450);                             // settled before the first picture: the same graph always looks the same
    data.edges.slice().reverse().forEach(function (e) {       // weakest first: reviewers' answers are drawn last, on top
      var st = G.edgeStyle(e), g = svg('g', { class: 'gedgeg', 'data-a': e.a, 'data-b': e.b });
      var vis = svg('line', { class: st.cls, 'stroke-width': st.width, 'stroke-dasharray': st.dash || null, 'stroke-opacity': st.opacity, 'vector-effect': 'non-scaling-stroke' });
      var hit = svg('line', { class: 'gedge-hit', 'stroke-width': 12, 'vector-effect': 'non-scaling-stroke' });
      var t = svg('title'); t.textContent = G.edgeLabel(e, labelOf);
      hit.append(t);
      g.append(vis, hit);
      refs.ge.append(g);
      els.edges.push({ e: e, vis: vis, hit: hit, g: g });
    });
    data.nodes.forEach(function (n) {
      var g = svg('g', { class: nodeClass(n), tabindex: '0', role: 'button', 'data-id': n.id });
      var r = G.radius(n);
      g.setAttribute('aria-label', (n.kind === 'photo' ? 'Photograph ' : n.kind === 'person' ? 'Person ' : 'Album folder ') + (n.label || E.NO_NAME) + (n.name_note ? ' (' + n.name_note + ')' : '') + (n.count ? ', ' + n.count + ' photographs' : '') + '. Enter previews it; Shift and Enter centres the graph on it.');
      g.append(svg(n.kind === 'album' ? 'rect' : 'circle', n.kind === 'album' ? { class: 'gfill', x: -r, y: -r, width: 2 * r, height: 2 * r, rx: 7 } : { class: 'gfill', r: r }));
      g.append(svg('image', { href: n.thumb, x: -r, y: -r, width: 2 * r, height: 2 * r, preserveAspectRatio: 'xMidYMid slice', 'clip-path': 'url(#' + clipOf(n) + ')' }));
      g.append(svg(n.kind === 'album' ? 'rect' : 'circle', n.kind === 'album' ? { class: 'gring', x: -r, y: -r, width: 2 * r, height: 2 * r, rx: 7 } : { class: 'gring', r: r }));
      if (n.count && n.kind !== 'photo') {
        var b = svg('g', { class: 'gbadge' });
        b.append(svg('circle', { cx: r - 3, cy: -r + 3, r: 10 }));
        var bt = svg('text', { x: r - 3, y: -r + 7, 'text-anchor': 'middle' }); bt.textContent = n.count > 99 ? '99+' : String(n.count);
        b.append(bt); g.append(b);
      }
      var tx = svg('text', { class: 'glabel', y: r + 14, 'text-anchor': 'middle' }); tx.textContent = G.shortLabel(n.label || E.NO_NAME, n.center ? 30 : 22);
      g.append(tx);
      var ti = svg('title'); ti.textContent = (n.label || E.NO_NAME) + (n.name_note ? ' - ' + n.name_note : '');
      g.append(ti);
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); if (ev.shiftKey) setCenter(n.id); else openNode(n.id); }
      });
      g.addEventListener('mouseover', function () { highlight(n.id); });
      g.addEventListener('mouseout', function () { highlight(null); });
      g.addEventListener('focus', function () { highlight(n.id); });
      g.addEventListener('blur', function () { highlight(null); });
      refs.gn.append(g);
      els.nodes[n.id] = g;
    });
    place();
    if (fitNext || !hasFit) { fit(); fitNext = false; }
    else apply(view);
    labels();
    status();
  }
  var hasFit = false;
  function place() {
    data.nodes.forEach(function (n) { var p = lay.pos[n.id]; els.nodes[n.id].setAttribute('transform', 'translate(' + p.x.toFixed(1) + ',' + p.y.toFixed(1) + ')'); });
    els.edges.forEach(function (x) {
      var a = lay.pos[x.e.a], b = lay.pos[x.e.b];
      [x.vis, x.hit].forEach(function (l) { l.setAttribute('x1', a.x.toFixed(1)); l.setAttribute('y1', a.y.toFixed(1)); l.setAttribute('x2', b.x.toFixed(1)); l.setAttribute('y2', b.y.toFixed(1)); });
    });
  }
  function status() {
    var cnt = data.counts || { nodes: 0, edges: 0 };
    refs.sum.textContent = E.graphSummary(data);
    var t = E.truncationText(data);
    refs.trunc.textContent = t; refs.trunc.classList.toggle('hidden', !t);
    var empty = !data.edges.length;
    refs.msg.textContent = empty ? E.emptyGraphText(data) : '';
    refs.msg.classList.toggle('hidden', !empty);
    syncControls();
    C.setMsg('');
    $('#gline').textContent = E.GRAPH_LINE;
    window.__graph.last = { nodes: cnt.nodes, edges: cnt.edges };
  }
  function labels() { refs.svg.classList.toggle('labels', !!data && (data.nodes.length <= 30 || view.k >= 1.4)); }

  function highlight(id) {
    var svgEl = refs.svg;
    Array.prototype.forEach.call(refs.gn.children, function (g) { g.classList.remove('nb'); });
    els.edges.forEach(function (x) { x.g.classList.remove('on'); });
    if (!id) { svgEl.classList.remove('hl'); return; }
    var nb = G.neighbours(data.edges, id);
    svgEl.classList.add('hl');
    if (els.nodes[id]) els.nodes[id].classList.add('nb');
    Object.keys(nb).forEach(function (k) { if (els.nodes[k]) els.nodes[k].classList.add('nb'); });
    els.edges.forEach(function (x) { if (x.e.a === id || x.e.b === id) x.g.classList.add('on'); });
  }

  // ---------------------------------------------------------------- the popups
  function previewSpec(n) {
    if (n.kind === 'photo') return { kind: 'photo', id: n.id, name: n.named ? n.label : '', file: n.file, album: n.album, thumb: n.thumb };
    return { kind: 'group', id: n.id, groupKind: n.kind, label: n.label, count: n.count, albums: n.albums, thumb: n.thumb };
  }
  function popOpts() { return { onCentre: function (id) { setCenter(id); }, back: here(), hasSimilar: !data || data.available !== false }; }
  function openNode(id) { var n = nodeInfo[id]; if (n) { if (els.nodes[id]) els.nodes[id].focus(); X.openPreview(previewSpec(n), popOpts()); } }
  function openEdge(e) { var a = nodeInfo[e.a], b = nodeInfo[e.b]; if (a && b) { if (refs.svg.focus) refs.svg.focus(); X.openEdge(e, a, b, popOpts()); } }

  // ---------------------------------------------------------------- zoom, pan, drag
  function size() { return { w: refs.svg.clientWidth || 1, h: refs.svg.clientHeight || 1 }; }
  function apply(v) {
    view = v;
    refs.gview.setAttribute('transform', 'translate(' + v.x.toFixed(2) + ',' + v.y.toFixed(2) + ') scale(' + v.k.toFixed(4) + ')');
    refs.svg.setAttribute('data-zoom', v.k.toFixed(2));
    labels();
  }
  function fit() { if (!lay) return; var z = size(); apply(G.fit(G.bounds(lay), z.w, z.h, 28)); hasFit = true; }
  function zoomBy(f, sx, sy) { var z = size(); apply(G.zoomAt(view, view.k * f, sx === undefined ? z.w / 2 : sx, sy === undefined ? z.h / 2 : sy)); }
  function reset() {
    state.min = E.GRAPH_DEFAULTS.min; state.depth = E.GRAPH_DEFAULTS.depth; state.album = ''; state.show = E.GRAPH_DEFAULTS.show.slice();
    lay = null; fitNext = true; hasFit = false;
    reload();
  }
  function localPoint(ev) { var r = refs.svg.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }
  function nodeOf(t) { var g = t && t.closest ? t.closest('.gnode') : null; return g ? g.getAttribute('data-id') : null; }
  function edgeOf(t) { var g = t && t.closest ? t.closest('.gedgeg') : null; return g ? { a: g.getAttribute('data-a'), b: g.getAttribute('data-b') } : null; }

  var pointers = {}, down = null, lastTap = null, tapTimer = null, pinch0 = 0;
  function wire(s) {
    s.addEventListener('wheel', function (ev) {
      ev.preventDefault();
      var p = localPoint(ev), z = size();
      apply(G.zoomAt(view, view.k * G.wheelFactor(ev.deltaY), p.x, p.y));
      void z;
    }, { passive: false });
    s.addEventListener('pointerdown', function (ev) {
      if (ev.button !== undefined && ev.button > 0) return;
      var p = localPoint(ev);
      pointers[ev.pointerId] = p;
      var ids = Object.keys(pointers);
      if (ids.length === 2) { down = null; pinch0 = dist(); return; }
      down = { x: p.x, y: p.y, node: nodeOf(ev.target), edge: edgeOf(ev.target), moved: false, view: view, start: { x: p.x, y: p.y } };
      if (down.node && lay.pos[down.node]) { var w = G.toWorld(view, p.x, p.y), q = lay.pos[down.node]; down.off = { x: q.x - w.x, y: q.y - w.y }; }
      try { s.setPointerCapture(ev.pointerId); } catch (e) { /* not capturable */ }
    });
    s.addEventListener('pointermove', function (ev) {
      if (!pointers[ev.pointerId]) return;
      var p = localPoint(ev), ids = Object.keys(pointers);
      pointers[ev.pointerId] = p;
      if (ids.length >= 2 && pinch0 > 0) { var d = dist(), m = mid(); apply(G.zoomAt(view, view.k * d / pinch0, m.x, m.y)); pinch0 = d; if (down) down.moved = true; return; }
      if (!down) return;
      if (!down.moved && Math.hypot(p.x - down.start.x, p.y - down.start.y) > 4) down.moved = true;
      if (!down.moved) return;
      if (down.node && down.off) {                       // dragging a node: it stays where it is put, the others settle around it
        var w = G.toWorld(view, p.x, p.y), q = lay.pos[down.node];
        q.x = w.x + down.off.x; q.y = w.y + down.off.y; q.vx = q.vy = 0; q.fixed = true;
        G.reheat(lay, 0.35); animate();
      } else {
        apply(G.panBy(view, p.x - down.x, p.y - down.y)); down.x = p.x; down.y = p.y;
      }
    });
    function up(ev) {
      var wasDown = down; delete pointers[ev.pointerId];
      if (Object.keys(pointers).length < 2) pinch0 = 0;
      if (Object.keys(pointers).length) return;
      down = null;
      if (!wasDown || wasDown.moved) return;
      if (wasDown.node) tapNode(wasDown.node);
      else if (wasDown.edge) { var e = els.edges.filter(function (x) { return x.e.a === wasDown.edge.a && x.e.b === wasDown.edge.b; })[0]; if (e) openEdge(e.e); }
    }
    s.addEventListener('pointerup', up);
    s.addEventListener('pointercancel', function (ev) { delete pointers[ev.pointerId]; down = null; pinch0 = 0; });
    s.addEventListener('keydown', function (ev) {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      var k = ev.key, step = 60;
      if (k === 'ArrowLeft') apply(G.panBy(view, step, 0));
      else if (k === 'ArrowRight') apply(G.panBy(view, -step, 0));
      else if (k === 'ArrowUp') apply(G.panBy(view, 0, step));
      else if (k === 'ArrowDown') apply(G.panBy(view, 0, -step));
      else if (k === '+' || k === '=') zoomBy(1.25);
      else if (k === '-' || k === '_') zoomBy(1 / 1.25);
      else if (k === '0' || k === 'f' || k === 'F') fit();
      else return;
      ev.preventDefault();
    });
  }
  function dist() { var k = Object.keys(pointers), a = pointers[k[0]], b = pointers[k[1]]; return Math.hypot(a.x - b.x, a.y - b.y) || 1; }
  function mid() { var k = Object.keys(pointers), a = pointers[k[0]], b = pointers[k[1]]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }; }
  // one tap previews, two quick taps on the same node centre the graph there (the preview waits a moment so a double tap does not open and close it)
  function tapNode(id) {
    var now = Date.now();
    if (lastTap && lastTap.id === id && now - lastTap.t < 380) { clearTimeout(tapTimer); lastTap = null; setCenter(id); return; }
    lastTap = { id: id, t: now };
    clearTimeout(tapTimer);
    tapTimer = setTimeout(function () { lastTap = null; openNode(id); }, 390);
  }
  function animate() {
    if (anim) return;
    anim = requestAnimationFrame(function frame() {
      G.run(lay, 3); place();
      if (!G.settled(lay) && lay) anim = requestAnimationFrame(frame); else anim = 0;
    });
  }

  function shortcuts() {
    return [{ h: 'The graph', rows: [['Tab', 'Move between the nodes'], ['Enter', 'Preview the node'], ['Shift + Enter', 'Centre the graph on the node'], ['Arrow keys', 'Move the picture'], ['+ / -', 'Zoom in or out'], ['0 or F', 'Fit the whole graph in the window']] },
            { h: 'With the mouse', rows: [['Click a node', 'Preview it'], ['Double-click a node', 'Centre the graph on it'], ['Click a line', 'See both ends and what reviewers said'], ['Drag a node', 'Move it'], ['Drag the background', 'Move the picture'], ['Scroll', 'Zoom']] }];
  }
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);
  window.addEventListener('popstate', function () { state = E.parseGraph(location.search); fitNext = true; lay = null; reload(true); });
  window.addEventListener('resize', function () { if (lay && refs.svg) fit(); });

  function start() {
    buildShell(); syncControls();
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/graph.html')); return null; }
      return api.explore.browse({ limit: 1 }).then(function (j) { albums = j.albums || []; fillAlbums(); }, function () {});
    }).then(function () { ready = true; reload(); }, function (e) { if (!(e && e.status === 401)) refs.sum.textContent = 'Could not load the graph: ' + e.message; });
  }
  window.__graph = {
    state: function () { return state; }, data: function () { return data; }, ready: function () { return ready && !!data && token > 0; }, view: function () { return view; },
    positions: function () { return lay ? G.positions(lay) : {}; }, centre: function (id) { setCenter(id); }, fit: fit, nodeIds: function () { return data ? data.nodes.map(function (n) { return n.id; }) : []; },
    screenOf: function (id) { var p = lay && lay.pos[id]; if (!p) return null; var s = G.toScreen(view, p.x, p.y), r = refs.svg.getBoundingClientRect(); return { x: r.left + s.x, y: r.top + s.y }; }
  };
  start();
})();
