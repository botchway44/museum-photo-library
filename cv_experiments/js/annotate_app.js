/* Annotation page UI (task B2). Plain JS, no network. Uses AnnMath for all box maths/CSV/state. */
(function () {
  'use strict';
  var M = window.AnnMath;
  var DATA = JSON.parse(document.getElementById('pilot-data').textContent);
  var IMAGES = DATA.images, BYID = {};
  IMAGES.forEach(function (m) { BYID[m.id] = m; });
  var KEY = 'faceAnnotate.v1.' + DATA.page_id, REV_KEY = 'faceAnnotate.reviewer';
  var COLORS = ['#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#008080', '#9a6324', '#800000',
    '#808000', '#000075', '#f032e6', '#469990'];
  var NS = 'http://www.w3.org/2000/svg';

  var state = M.newState(), storageOK = true, dirtySinceExport = false;
  var order = [], cur = 0, sel = null, fit = 1, drag = null, filter = 'all';
  var $ = function (id) { return document.getElementById(id); };

  // ---- persistence (localStorage may throw: private mode, file:// restrictions) ----
  function lsGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { window.localStorage.setItem(k, v); return true; } catch (e) { return false; } }
  function save(flash) {
    state.reviewer = $('reviewer').value.trim();
    storageOK = lsSet(KEY, JSON.stringify(state)) && lsSet(REV_KEY, state.reviewer);
    $('storage-warn').hidden = storageOK;
    if (flash) toast(storageOK ? 'Saved to this browser' : 'Browser storage unavailable: use Export CSV');
  }
  function load() {
    var raw = lsGet(KEY);
    if (raw) { try { var s = JSON.parse(raw); if (s && s.images) state = s; } catch (e) { /* ignore */ } }
    state.reviewer = state.reviewer || lsGet(REV_KEY) || '';
    $('reviewer').value = state.reviewer;
  }
  function toast(msg) {
    var t = $('toast'); t.textContent = msg; t.className = 'show';
    setTimeout(function () { t.className = ''; }, 1600);
  }

  // ---- navigation ----
  function rebuildOrder(keepId) {
    order = IMAGES.filter(function (m) { return M.matchesFilter(state, m, filter) || m.id === keepId; });
    cur = Math.max(0, order.findIndex(function (m) { return m.id === keepId; }));
  }
  function meta() { return order[cur]; }
  function go(delta) {
    if (!order.length) return;
    var keep = meta() ? meta().id : null;
    rebuildOrder(keep);
    cur = Math.min(Math.max(cur + delta, 0), order.length - 1);
    sel = null; render();
  }
  function curImg() { return M.getImage(state, meta()); }

  // ---- rendering ----
  function colorOf(i) { return COLORS[i % COLORS.length]; }
  function svgEl(name, attrs) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function modelScore(face) {
    var m = face.model_face_id && meta().faces.filter(function (f) { return f.id === face.model_face_id; })[0];
    return m ? m.score : null;
  }
  function viewS() { return M.viewScale(meta().scale, fit); }

  function render() {
    var m = meta();
    if (!m) { $('stage').textContent = 'No images match this filter.'; return; }
    var img = curImg();
    var wrap = $('stage'), area = $('viewer');
    fit = M.fitFactor(m.dw, m.dh, area.clientWidth - 8, area.clientHeight - 8);
    if (!(fit > 0)) fit = 1;
    var sw = Math.round(m.dw * fit), sh = Math.round(m.dh * fit);
    wrap.style.width = sw + 'px'; wrap.style.height = sh + 'px';
    var im = $('pic');
    if (im.getAttribute('data-id') !== m.id) { im.setAttribute('data-id', m.id); im.src = m.src; }
    im.style.width = sw + 'px'; im.style.height = sh + 'px';
    var svg = $('overlay');
    svg.setAttribute('width', sw); svg.setAttribute('height', sh);
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var s = viewS();
    img.faces.forEach(function (f, i) {
      var b = M.toScreen(f, s), col = colorOf(i);
      var g = svgEl('g', { 'data-i': i });
      var dash = f.status === 'rejected' ? '6,4' : f.status === 'unassessable' ? '2,3' : '';
      var op = f.status === 'rejected' ? 0.45 : 1;
      g.appendChild(svgEl('rect', { x: b.x, y: b.y, width: b.w, height: b.h, fill: col, 'fill-opacity': i === sel ? 0.18 : 0.04,
        stroke: col, 'stroke-width': i === sel ? 3 : 2, 'stroke-dasharray': dash, opacity: op }));
      var sc = modelScore(f);
      var label = (i + 1) + (sc !== null ? ' ' + sc.toFixed(2) : ' manual') +
        (f.status === 'accepted' ? ' ✓' : f.status === 'rejected' ? ' ✗' : f.status === 'unassessable' ? ' ?' : '');
      var ty = b.y > 16 ? b.y - 4 : b.y + b.h + 13;
      var bg = svgEl('rect', { x: b.x, y: ty - 12, width: label.length * 7.2 + 6, height: 15, fill: col, opacity: op });
      var tx = svgEl('text', { x: b.x + 3, y: ty, fill: '#fff', 'font-size': 12, 'font-family': 'monospace' });
      tx.textContent = label;
      g.appendChild(bg); g.appendChild(tx);
      if (i === sel) {
        [[0, 0], [0.5, 0], [1, 0], [1, 0.5], [1, 1], [0.5, 1], [0, 1], [0, 0.5]].forEach(function (p) {
          g.appendChild(svgEl('rect', { x: b.x + b.w * p[0] - 4, y: b.y + b.h * p[1] - 4, width: 8, height: 8, fill: '#fff', stroke: col }));
        });
      }
      svg.appendChild(g);
    });
    if (drag && drag.kind === 'new') {
      var nb = M.toScreen(drag.box, s);
      svg.appendChild(svgEl('rect', { x: nb.x, y: nb.y, width: nb.w, height: nb.h, fill: 'none', stroke: '#000', 'stroke-dasharray': '4,3', 'stroke-width': 2 }));
    }
    renderInfo(); renderPanel(); renderProgress(); renderList();
  }
  function renderInfo() {
    var m = meta(), img = curImg();
    $('info').textContent = m.id + '  |  ' + m.category + (m.album ? ' / ' + m.album : '') + '  |  ' + m.w + 'x' + m.h +
      ' px original (display scale ' + m.scale.toFixed(3) + ')  |  ' + m.faces.length + ' model box(es)';
    $('decision').textContent = 'Image: ' + (img.decision || 'not finished');
    $('decision').className = img.decision || '';
    $('pos').textContent = (cur + 1) + ' / ' + order.length;
  }
  function renderProgress() {
    var p = M.progress(state, IMAGES);
    $('progress').textContent = 'Done ' + p.done + ' / ' + p.total + (p.skip ? ' (skipped ' + p.skip + ')' : '');
  }
  function renderList() {
    var img = curImg(), ul = $('facelist');
    ul.innerHTML = '';
    img.faces.forEach(function (f, i) {
      var li = document.createElement('li');
      li.style.borderLeftColor = colorOf(i);
      li.className = (i === sel ? 'sel ' : '') + f.status;
      li.textContent = (i + 1) + '. ' + f.source + ' ' + f.status + (f.person_name ? ' - ' + f.person_name : '');
      li.onclick = function () { sel = i; render(); };
      ul.appendChild(li);
    });
    $('pending').textContent = M.pendingCount(img) ? M.pendingCount(img) + ' model box(es) still pending' : '';
  }
  function renderPanel() {
    var img = curImg(), f = sel !== null ? img.faces[sel] : null;
    $('panel').hidden = !f;
    if (!f) return;
    $('f-title').textContent = 'Face ' + (sel + 1) + ' (' + f.face_id + ')';
    $('f-box').textContent = 'x ' + f.x + '  y ' + f.y + '  w ' + f.w + '  h ' + f.h + ' (original px)';
    $('f-name').value = f.person_name; $('f-cert').value = f.certainty; $('f-evid').value = f.evidence;
    $('f-del').hidden = f.source !== 'manual';
  }

  // ---- actions ----
  function touch() { dirtySinceExport = true; save(false); }
  function setStatus(st) {
    if (sel === null) return;
    var f = curImg().faces[sel]; f.status = st; f.reviewer = $('reviewer').value.trim(); touch(); render();
  }
  function setDecision(d) {
    var img = curImg();
    if (d === 'done' && M.pendingCount(img)) {
      toast('Resolve pending model boxes first (accept/reject/unassessable)'); return;
    }
    img.decision = img.decision === d ? '' : d; touch(); render();
  }
  function deleteSel() {
    if (sel === null) return;
    var img = curImg();
    if (img.faces[sel].source !== 'manual') { toast('Model boxes cannot be deleted: reject them'); return; }
    img.faces.splice(sel, 1); sel = null; touch(); render();
  }
  function fieldEdit() {
    if (sel === null) return;
    var f = curImg().faces[sel];
    f.person_name = $('f-name').value; f.certainty = $('f-cert').value; f.evidence = $('f-evid').value;
    f.reviewer = $('reviewer').value.trim(); touch(); renderList();
  }

  // ---- pointer interaction (all box edits in original px via AnnMath) ----
  function ptScreen(e) {
    var r = $('overlay').getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function pickBox(pt) {
    var img = curImg(), s = viewS();
    if (sel !== null) {
      var h = M.hitTest(img.faces[sel], pt, s, 7);
      if (h) return { i: sel, hit: h };
    }
    for (var i = img.faces.length - 1; i >= 0; i--) {
      var hh = M.hitTest(img.faces[i], pt, s, 0);
      if (hh) return { i: i, hit: 'move' };
    }
    return null;
  }
  var CURSORS = { nw: 'nwse-resize', se: 'nwse-resize', ne: 'nesw-resize', sw: 'nesw-resize', n: 'ns-resize', s: 'ns-resize', e: 'ew-resize', w: 'ew-resize', move: 'move' };
  function onDown(e) {
    if (e.button !== 0 || !meta()) return;
    var m = meta(), img = curImg(), pt = ptScreen(e), s = viewS(), pk = pickBox(pt);
    if (pk) {
      sel = pk.i;
      var f = img.faces[sel];
      drag = { kind: pk.hit === 'move' ? 'move' : 'resize', handle: pk.hit, start: M.toOriginal(pt, s),
        orig: { x: f.x, y: f.y, w: f.w, h: f.h }, moved: false };
    } else {
      sel = null;
      var o = M.toOriginal(pt, s);
      drag = { kind: 'new', start: o, box: { x: o.x, y: o.y, w: 0, h: 0 } };
    }
    e.preventDefault(); render();
  }
  function onMove(e) {
    var m = meta();
    if (!drag) {
      if (m) { var p = ptScreen(e), pk = pickBox(p); $('overlay').style.cursor = pk ? CURSORS[pk.hit] : 'crosshair'; }
      return;
    }
    var s = viewS(), o = M.toOriginal(ptScreen(e), s), img = curImg();
    if (drag.kind === 'new') {
      drag.box = M.rectFromPoints(drag.start, o, m.w, m.h);
    } else {
      var f = img.faces[sel], nb;
      if (drag.kind === 'move') nb = M.moveBox(drag.orig, o.x - drag.start.x, o.y - drag.start.y, m.w, m.h);
      else nb = M.resizeBox(drag.orig, drag.handle, o.x, o.y, m.w, m.h);
      f.x = nb.x; f.y = nb.y; f.w = nb.w; f.h = nb.h; drag.moved = true;
    }
    render();
  }
  function onUp() {
    if (!drag) return;
    var d = drag; drag = null;
    if (d.kind === 'new') {
      if (M.validBox(d.box) && d.box.w * viewS() >= 5 && d.box.h * viewS() >= 5) {
        M.addManual(state, meta(), d.box, $('reviewer').value.trim());
        sel = curImg().faces.length - 1; touch();
      }
    } else if (d.moved) {
      var f = curImg().faces[sel];
      if (!M.validBox(f)) { f.x = d.orig.x; f.y = d.orig.y; f.w = d.orig.w; f.h = d.orig.h; toast('Box too small: reverted'); }
      f.reviewer = $('reviewer').value.trim(); touch();
    }
    render();
  }

  // ---- keyboard ----
  function typing(e) { var t = e.target.tagName; return t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT'; }
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { if (document.activeElement) document.activeElement.blur(); sel = null; render(); return; }
    if (typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
    var k = e.key;
    if (k === 'ArrowRight' || k === ']') go(1);
    else if (k === 'ArrowLeft' || k === '[') go(-1);
    else if (k === 'a') setStatus('accepted');
    else if (k === 'r') setStatus('rejected');
    else if (k === 'u') setStatus('unassessable');
    else if (k === 'n') { $('hint').textContent = 'Drag on the image to draw a new box'; sel = null; render(); }
    else if (k === 's') save(true);
    else if (k === 'd') setDecision('done');
    else if (k === 'k') setDecision('skip');
    else if (k === 'Tab') { var n = curImg().faces.length; if (n) { sel = sel === null ? 0 : (sel + (e.shiftKey ? n - 1 : 1)) % n; render(); } }
    else if (k === 'Delete' || k === 'Backspace') deleteSel();
    else if (/^[1-9]$/.test(k)) { var i = parseInt(k, 10) - 1; if (i < curImg().faces.length) { sel = i; render(); } }
    else if (k === 'f') { $('f-name').focus(); }
    else return;
    e.preventDefault();
  });

  // ---- export / import ----
  function exportCsv() {
    save(false);
    if (!$('reviewer').value.trim()) { toast('Enter a reviewer name first'); $('reviewer').focus(); return; }
    var text = M.encodeCsv(state, IMAGES);
    var blob = new Blob([text], { type: 'text/csv' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'face_annotations.csv';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    dirtySinceExport = false; toast('Exported face_annotations.csv');
  }
  function importCsv(file) {
    var rd = new FileReader();
    rd.onload = function () {
      try {
        var res = M.decodeCsv(String(rd.result), IMAGES, state);
        state = res.state; $('reviewer').value = state.reviewer; save(false);
        toast('Imported' + (res.warnings.length ? ' with ' + res.warnings.length + ' warning(s): ' + res.warnings[0] : ''));
        rebuildOrder(meta() ? meta().id : null); sel = null; render();
      } catch (err) { toast('Import failed: ' + err.message); }
    };
    rd.readAsText(file);
  }

  // ---- autocomplete from known leads ----
  var dl = $('names');
  (DATA.names || []).forEach(function (n) { var o = document.createElement('option'); o.value = n; dl.appendChild(o); });

  // ---- wiring ----
  $('prev').onclick = function () { go(-1); }; $('next').onclick = function () { go(1); };
  $('b-accept').onclick = function () { setStatus('accepted'); };
  $('b-reject').onclick = function () { setStatus('rejected'); };
  $('b-unass').onclick = function () { setStatus('unassessable'); };
  $('b-new').onclick = function () { toast('Drag on the image to draw a new box'); };
  $('b-done').onclick = function () { setDecision('done'); };
  $('b-skip').onclick = function () { setDecision('skip'); };
  $('f-del').onclick = deleteSel;
  $('b-save').onclick = function () { save(true); };
  $('b-export').onclick = exportCsv;
  $('b-import').onclick = function () { $('importfile').click(); };
  $('importfile').onchange = function (e) { if (e.target.files[0]) importCsv(e.target.files[0]); e.target.value = ''; };
  ['f-name', 'f-cert', 'f-evid'].forEach(function (id) { $(id).addEventListener('input', fieldEdit); });
  $('reviewer').addEventListener('change', function () { save(false); });
  $('filter').onchange = function (e) { filter = e.target.value; rebuildOrder(meta() ? meta().id : null); if (!order.some(function (m) { return M.matchesFilter(state, m, filter); })) { /* keep current */ } sel = null; render(); };
  var ov = $('overlay');
  ov.addEventListener('mousedown', onDown);
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
  window.addEventListener('resize', function () { if (meta()) render(); });
  window.addEventListener('beforeunload', function (e) { if (!storageOK && dirtySinceExport) { e.preventDefault(); e.returnValue = ''; } });

  load();
  order = IMAGES.slice(); cur = 0;
  var first = IMAGES.findIndex(function (m) { return !(state.images[m.id] && state.images[m.id].decision); });
  if (first > 0) cur = first;
  var hm = /img=([0-9a-f]+)/.exec(window.location.hash || '');
  if (hm) { var hi = IMAGES.findIndex(function (m) { return m.id === hm[1]; }); if (hi >= 0) cur = hi; }
  $('storage-warn').hidden = true;
  if (!lsSet(KEY + '.probe', '1')) { storageOK = false; $('storage-warn').hidden = false; }
  render();
  window.__annotate = { state: function () { return state; }, count: function () { return IMAGES.length; } };
})();
