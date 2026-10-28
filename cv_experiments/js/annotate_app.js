/* Annotation page UI (task B2). Plain JS, no network. Uses AnnMath for ALL box maths / CSV / state transitions.
 * Two modes share this file: 'assisted' (model boxes shown) and 'blind' (no model boxes at all).
 */
(function () {
  'use strict';
  var M = window.AnnMath;
  var DATA = JSON.parse(document.getElementById('pilot-data').textContent);
  var MODE = DATA.mode || 'assisted';
  var IMAGES = DATA.images, BYID = {};
  IMAGES.forEach(function (m) { BYID[m.id] = m; });
  // storage key binds the mode and the detection box set shown: a different mode or different boxes = different state
  var KEY = 'faceAnnotate.v2.' + MODE + '.' + DATA.page_id + '.' + String(DATA.box_set_hash || 'nohash').slice(0, 16);
  var REV_KEY = 'faceAnnotate.reviewer';
  var COLORS = ['#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#008080', '#9a6324', '#800000',
    '#808000', '#000075', '#f032e6', '#469990'];
  var NS = 'http://www.w3.org/2000/svg';

  var state = M.newState(), history = M.newHistory(), storageOK = true, dirtySinceExport = false;
  // export bookkeeping: time of the last export and the number of edits made since (persisted so a reload does not hide unexported work)
  var EXP_KEY = KEY + '.export', lastExportAt = '', changes = 0;
  var order = [], cur = 0, sel = null, hoverI = null, drag = null, filter = 'all';
  var vs = null, vsId = null, cw = 0, ch = 0, spaceDown = false, handMode = false;
  var fieldUndoKey = null, pendingDelete = null, pendingMerge = null;
  var $ = function (id) { return document.getElementById(id); };
  function nowIso() { return new Date().toISOString(); }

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
    if (raw) { try { var s = JSON.parse(raw); if (s && s.images) { state = s; if (!state.unlocked) state.unlocked = {}; } } catch (e) { /* ignore */ } }
    state.reviewer = state.reviewer || lsGet(REV_KEY) || '';
    $('reviewer').value = state.reviewer;
  }
  function loadExportMeta() {
    var raw = lsGet(EXP_KEY);
    if (!raw) return;
    try { var j = JSON.parse(raw); lastExportAt = typeof j.at === 'string' ? j.at : ''; changes = Math.max(0, parseInt(j.changes, 10) || 0); } catch (e) { /* ignore */ }
  }
  function saveExportMeta() { lsSet(EXP_KEY, JSON.stringify({ at: lastExportAt, changes: changes })); }
  // every edit counts once; the count (and so the banner and the leave-page warning) only returns to 0 when a CSV is exported
  function bump() { changes++; dirtySinceExport = true; saveExportMeta(); renderBanner(); }
  function renderBanner() {
    var v = M.bannerView(M.guardSummary(state, IMAGES), { at: lastExportAt, changes: changes }, Date.now()), b = $('guard-banner');
    b.textContent = v.text; b.className = v.level;
  }
  var toastTimer = null;
  function toast(msg, ms) {
    var t = $('toast'); t.textContent = msg; t.className = 'show';
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.className = ''; }, ms || 1800);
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
    sel = null; hoverI = null; fieldUndoKey = null; pendingDelete = null; render();
  }
  function gotoId(id) {
    if (!order.some(function (m) { return m.id === id; })) { filter = 'all'; $('filter').value = 'all'; }
    rebuildOrder(id); sel = null; hoverI = null; render();
  }
  function curImg() { return M.getImage(state, meta()); }
  function locked() { return !!meta() && M.isLocked(state, meta()); }
  function opts() { return { history: history, now: nowIso(), reviewer: $('reviewer').value.trim() }; }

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
  function params() {
    var m = meta();
    if (!vs || vsId !== m.id) { vs = M.newView(m); vsId = m.id; }
    return M.viewParams(m, vs, cw, ch);
  }

  function render() {
    var m = meta();
    if (!m) { $('lock-note').hidden = false; $('lock-note').textContent = 'No images match this filter.'; return; }
    renderInfo(); // fill the info line BEFORE measuring the container so the first measurement is the final one
    var img = curImg(), area = $('stage');
    cw = area.clientWidth; ch = area.clientHeight;
    var vp = params(), s = vp.s, pan = vp.pan, isLocked = M.isLocked(state, m);
    var im = $('pic');
    if (im.getAttribute('data-id') !== m.id) { im.setAttribute('data-id', m.id); im.src = m.src; }
    im.style.width = m.dw + 'px'; im.style.height = m.dh + 'px';
    // scale each axis separately so the displayed image is exactly original-size * s (the display copy's width and
    // height are rounded independently, so one shared factor would drift by up to half a display pixel vertically)
    im.style.transform = 'translate(' + pan.x + 'px,' + pan.y + 'px) scale(' + (s * m.w / m.dw) + ',' + (s * m.h / m.dh) + ')';
    im.style.opacity = isLocked ? 0.25 : 1;
    $('lock-note').hidden = !isLocked;
    $('lock-note').textContent = 'Annotate this image in the blind page first (blind.html), export its CSV, then import that CSV here to unlock it.';
    var svg = $('overlay');
    svg.setAttribute('width', cw); svg.setAttribute('height', ch);
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    if (!isLocked) {
      img.faces.forEach(function (f, i) {
        var b = M.toScreen(f, s, pan), col = colorOf(i);
        var g = svgEl('g', { 'data-i': i });
        var dash = f.status === 'rejected' ? '6,4' : f.status === 'unassessable' ? '2,3' : '';
        var op = f.status === 'rejected' ? 0.45 : 1;
        g.appendChild(svgEl('rect', { x: b.x, y: b.y, width: b.w, height: b.h, fill: col, 'fill-opacity': i === sel ? 0.18 : 0.04,
          stroke: col, 'stroke-width': i === sel ? 3 : 2, 'stroke-dasharray': dash, opacity: op }));
        var sc = modelScore(f);
        var label = (i + 1) + (sc !== null ? ' ' + sc.toFixed(2) : f.source === 'manual' ? ' manual' : '') +
          (f.source === 'model' && M.isEdited(f, m) ? ' (edited)' : '') +
          (f.status === 'accepted' ? ' ✓' : f.status === 'rejected' ? ' ✗' : f.status === 'unassessable' ? ' ?' : '');
        var ty = b.y > 16 ? b.y - 4 : b.y + b.h + 13;
        var bg = svgEl('rect', { x: b.x, y: ty - 12, width: label.length * 7.2 + 6, height: 15, fill: col, opacity: op });
        var tx = svgEl('text', { x: b.x + 3, y: ty, fill: '#fff', 'font-size': 12, 'font-family': 'monospace' });
        tx.textContent = label;
        g.appendChild(bg); g.appendChild(tx);
        if (i === sel || (i === hoverI && M.isSmall(b))) {
          M.handlePositions(b).forEach(function (h) {
            g.appendChild(svgEl('rect', { x: h.x - 4, y: h.y - 4, width: 8, height: 8, fill: '#fff', stroke: col,
              'data-handle': h.name, opacity: i === sel ? 1 : 0.6 }));
          });
        }
        svg.appendChild(g);
      });
      if (drag && drag.kind === 'new') {
        var nb = M.toScreen(drag.box, s, pan);
        svg.appendChild(svgEl('rect', { x: nb.x, y: nb.y, width: nb.w, height: nb.h, fill: 'none', stroke: '#000', 'stroke-dasharray': '4,3', 'stroke-width': 2 }));
      }
    }
    renderPanel(); renderProgress(); renderList(); renderBanner();
  }
  function renderInfo() {
    var m = meta(), img = curImg();
    $('info').textContent = m.id + '  |  ' + m.category + (m.album ? ' / ' + m.album : '') + '  |  ' + m.w + 'x' + m.h +
      ' px original (display scale ' + m.scale.toFixed(3) + ')' +
      (MODE === 'assisted' && !M.isLocked(state, m) ? '  |  ' + m.faces.length + ' model box(es)' : '') +
      '  |  zoom ' + (vs && vsId === m.id ? vs.zoom.toFixed(2) : '1.00') + 'x';
    $('decision').textContent = 'Image: ' + (img.decision || 'not finished') + (img.decision === 'skip' && img.skip_reason ? ' (' + img.skip_reason + ')' : '');
    $('decision').className = img.decision || '';
    $('pos').textContent = (cur + 1) + ' / ' + order.length;
    $('skip-reason').value = img.decision === 'skip' ? (img.skip_reason || '') : $('skip-reason').value;
  }
  function renderProgress() {
    var p = M.progress(state, IMAGES), t = 'Done ' + p.done + ' / ' + p.total + (p.skip ? ' (skipped ' + p.skip + ')' : '') +
      (p.locked ? ' [' + p.locked + ' locked: blind first]' : '');
    if (MODE === 'assisted') {
      var a = M.acceptStats(state, IMAGES);
      t += '  | accepted unedited ' + a.accepted_unedited + '/' + a.accepted;
    }
    $('progress').textContent = t;
  }
  function renderList() {
    var img = curImg(), ul = $('facelist');
    ul.innerHTML = '';
    if (locked()) { $('pending').textContent = ''; return; }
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
    var img = curImg(), f = sel !== null && !locked() ? img.faces[sel] : null;
    $('panel').hidden = !f;
    if (!f) return;
    $('f-title').textContent = 'Face ' + (sel + 1) + ' (' + f.face_id + ')';
    $('f-box').textContent = 'x ' + f.x + '  y ' + f.y + '  w ' + f.w + '  h ' + f.h + ' (original px)';
    if (document.activeElement !== $('f-name')) $('f-name').value = f.person_name;
    $('f-cert').value = f.certainty;
    if (document.activeElement !== $('f-evid')) $('f-evid').value = f.evidence;
    $('f-del').hidden = f.source !== 'manual';
    $('f-reset').hidden = !(f.source === 'model' && M.isEdited(f, meta()));
  }

  // ---- actions (state transitions live in AnnMath; the UI only reports the result) ----
  function touch() { bump(); save(false); }
  function result(r) { if (!r.ok) toast(r.msg, 2600); else touch(); render(); return r.ok; }
  function setStatus(st) {
    if (sel === null || locked()) return;
    result(M.setFaceStatus(state, meta(), sel, st, opts()));
  }
  function decide(d) {
    var o = opts(); o.reason = $('skip-reason').value;
    if (result(M.setDecision(state, meta(), d, o)) && d === 'skip' && !curImg().skip_reason) {
      toast('Skipped. Choose a skip reason in the side panel (hard / ambiguous / no-faces-visible / other)', 3500);
    }
  }
  function deleteSel() {
    if (sel === null || locked()) return;
    var f = curImg().faces[sel];
    if (!f) return;
    if (f.source !== 'manual') { toast('Model boxes cannot be deleted: reject them'); return; }
    var key = meta().id + '|' + f.face_id;
    if (pendingDelete && pendingDelete.key === key && Date.now() - pendingDelete.t < 3000) {
      pendingDelete = null;
      if (result(M.deleteManual(state, meta(), sel, opts()))) { sel = null; render(); toast('Deleted. Ctrl/Cmd-Z undoes.'); }
    } else {
      pendingDelete = { key: key, t: Date.now() };
      toast('Press Del again within 3 s to delete this manual box (Ctrl/Cmd-Z undoes)', 3200);
    }
  }
  function resetSel() {
    if (sel === null || locked()) return;
    result(M.resetBox(state, meta(), sel, opts()));
  }
  function undoLast() {
    var id = M.undo(history, state);
    if (id === null) { toast('Nothing to undo'); return; }
    bump(); save(false); gotoId(id); toast('Undone');
  }
  function fieldEdit(which) {
    if (sel === null || locked()) return;
    var f = curImg().faces[sel], key = meta().id + '|' + f.face_id + '|' + which;
    if (fieldUndoKey !== key) { M.pushUndo(history, state, meta().id); fieldUndoKey = key; }
    f.person_name = $('f-name').value; f.certainty = $('f-cert').value; f.evidence = $('f-evid').value;
    f.reviewer = $('reviewer').value.trim(); curImg().updated_at = nowIso(); touch(); renderList();
  }

  // ---- zoom / pan ----
  function zoomBy(factor, pt) {
    var m = meta(); if (!m) return;
    params();
    vs = M.zoomAt(m, vs, factor, pt || { x: cw / 2, y: ch / 2 }, cw, ch);
    render();
  }
  function zoomReset() { var m = meta(); if (!m) return; vs = M.newView(m); vsId = m.id; render(); }

  // ---- pointer interaction (all box edits in original px via AnnMath) ----
  function ptScreen(e) {
    var r = $('overlay').getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  var CURSORS = { nw: 'nwse-resize', se: 'nwse-resize', ne: 'nesw-resize', sw: 'nesw-resize', n: 'ns-resize', s: 'ns-resize', e: 'ew-resize', w: 'ew-resize', move: 'move' };
  function onDown(e) {
    if (!meta() || locked()) return;
    var pt = ptScreen(e);
    if (e.button === 1 || (e.button === 0 && (spaceDown || handMode || e.shiftKey))) {
      drag = { kind: 'pan', last: pt }; $('overlay').style.cursor = 'grabbing'; e.preventDefault(); return;
    }
    if (e.button !== 0) return;
    var m = meta(), img = curImg(), vp = params(), pk = M.pickBox(img.faces, sel, pt, vp.s, vp.pan, 7);
    if (pk) {
      sel = pk.i;
      var f = img.faces[sel];
      drag = { kind: pk.hit === 'move' ? 'move' : 'resize', handle: pk.hit, start: M.toOriginal(pt, vp.s, vp.pan),
        orig: { x: f.x, y: f.y, w: f.w, h: f.h }, moved: false, undone: false };
    } else {
      sel = null;
      var o = M.toOriginal(pt, vp.s, vp.pan);
      drag = { kind: 'new', start: o, startScreen: pt, box: { x: o.x, y: o.y, w: 0, h: 0 }, far: false };
    }
    e.preventDefault(); render();
  }
  function onMove(e) {
    var m = meta();
    if (!m) return;
    var pt = ptScreen(e), vp;
    if (!drag) {
      if (locked()) { $('overlay').style.cursor = 'not-allowed'; return; }
      vp = params();
      var pk = M.pickBox(curImg().faces, sel, pt, vp.s, vp.pan, 7);
      $('overlay').style.cursor = (spaceDown || handMode) ? 'grab' : pk ? CURSORS[pk.hit] : 'crosshair';
      var hi = pk ? pk.i : null;
      if (hi !== hoverI) { hoverI = hi; render(); }
      return;
    }
    if (drag.kind === 'pan') {
      vs = M.panBy(m, vs, pt.x - drag.last.x, pt.y - drag.last.y, cw, ch); drag.last = pt; render(); return;
    }
    vp = params();
    var o = M.toOriginal(pt, vp.s, vp.pan), img = curImg();
    if (drag.kind === 'new') {
      if (Math.abs(pt.x - drag.startScreen.x) + Math.abs(pt.y - drag.startScreen.y) >= 3) drag.far = true;
      drag.box = M.rectFromPoints(drag.start, o, m.w, m.h);
    } else {
      var f = img.faces[sel], nb;
      if (!drag.undone) { M.pushUndo(history, state, m.id); drag.undone = true; }
      if (drag.kind === 'move') nb = M.moveBox(drag.orig, o.x - drag.start.x, o.y - drag.start.y, m.w, m.h);
      else nb = M.resizeBoxGrab(drag.orig, drag.handle, drag.start, o, m.w, m.h);
      f.x = nb.x; f.y = nb.y; f.w = nb.w; f.h = nb.h; drag.moved = true;
    }
    render();
  }
  function onUp() {
    if (!drag) return;
    var d = drag; drag = null;
    if (d.kind === 'pan') { $('overlay').style.cursor = (spaceDown || handMode) ? 'grab' : 'crosshair'; render(); return; }
    if (d.kind === 'new') {
      if (d.far) {
        if (M.validBox(d.box)) {
          M.pushUndo(history, state, meta().id);
          M.addManual(state, meta(), d.box, $('reviewer').value.trim(), nowIso());
          sel = curImg().faces.length - 1; touch();
        } else {
          // never drop a tiny box silently: say why and how to fix it
          toast('Box too small to keep (' + d.box.w + ' x ' + d.box.h + ' original px; minimum ' + M.MIN_SIZE +
            ' px each side). Zoom in (wheel or +) and draw it again.', 4500);
        }
      }
    } else if (d.moved) {
      var f = curImg().faces[sel];
      if (!M.validBox(f)) {
        f.x = d.orig.x; f.y = d.orig.y; f.w = d.orig.w; f.h = d.orig.h; toast('Box too small: reverted. Zoom in to resize precisely.', 3000);
      }
      f.reviewer = $('reviewer').value.trim(); curImg().updated_at = nowIso(); touch();
    }
    render();
  }
  function onWheel(e) {
    if (!meta()) return;
    e.preventDefault();
    var dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
    zoomBy(Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0015)), ptScreen(e));
  }

  // ---- keyboard ----
  function typing(e) {
    var a = document.activeElement;
    return M.shouldIgnoreKey(e.target && e.target.tagName, e.target && e.target.isContentEditable) ||
      M.shouldIgnoreKey(a && a.tagName, a && a.isContentEditable);
  }
  document.addEventListener('keydown', function (e) {
    if ($('merge') && !$('merge').hidden) { if (e.key === 'Escape') closeMerge(); return; }
    if (!$('guard').hidden) { if (e.key === 'Escape') closeGuard(); return; }
    if (e.key === 'Escape') { if (document.activeElement) document.activeElement.blur(); sel = null; pendingDelete = null; render(); return; }
    if (typing(e)) return;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'z' || e.key === 'Z') && !e.shiftKey) { undoLast(); e.preventDefault(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var k = e.key;
    if (k === ' ') { spaceDown = true; $('overlay').style.cursor = 'grab'; e.preventDefault(); return; }
    if (k === 'ArrowRight' || k === ']') go(1);
    else if (k === 'ArrowLeft' || k === '[') go(-1);
    else if (k === 'a') setStatus('accepted');
    else if (k === 'r') setStatus('rejected');
    else if (k === 'u') setStatus('unassessable');
    else if (k === 'x') resetSel();
    else if (k === 'n') { $('hint').textContent = 'Drag on the image to draw a new box'; sel = null; render(); }
    else if (k === 's') save(true);
    else if (k === 'd') decide('done');
    else if (k === 'o') decide('');
    else if (k === 'k') decide('skip');
    else if (k === '+' || k === '=') zoomBy(1.5);
    else if (k === '-' || k === '_') zoomBy(1 / 1.5);
    else if (k === '0') zoomReset();
    else if (k === 'h') { handMode = !handMode; toast(handMode ? 'Hand mode on: drag pans (h to leave)' : 'Hand mode off'); }
    else if (k === 'Tab') { var n = curImg().faces.length; if (n && !locked()) { sel = sel === null ? 0 : (sel + (e.shiftKey ? n - 1 : 1)) % n; render(); } }
    else if (k === 'Delete' || k === 'Backspace') deleteSel();
    else if (/^[1-9]$/.test(k)) { var i = parseInt(k, 10) - 1; if (i < curImg().faces.length && !locked()) { sel = i; render(); } }
    else if (k === 'f') { if (sel !== null && !locked()) $('f-name').focus(); }
    else return;
    e.preventDefault();
  });
  document.addEventListener('keyup', function (e) { if (e.key === ' ') { spaceDown = false; $('overlay').style.cursor = 'crosshair'; } });

  // ---- export / import ----
  function headerPairs() {
    return [['annotation_csv_version', M.CSV_VERSION], ['mode', MODE], ['page_id', DATA.page_id],
      ['box_set_sha256', DATA.box_set_hash || ''], ['policy_sha256', DATA.policy_sha256 || 'missing'], ['exported_at', nowIso()]];
  }
  function exportText() { return M.encodeCsv(state, IMAGES, headerPairs()); }
  function exportCsv() {
    save(false);
    if (!$('reviewer').value.trim()) { toast('Enter a reviewer name first'); $('reviewer').focus(); return; }
    var g = M.guardSummary(state, IMAGES);
    if (g.notFinished) { showGuard(); return; }   // never exports silently while images have no decision: the user chooses
    doExport();
  }
  function doExport() {
    var text = exportText();
    var blob = new Blob([text], { type: 'text/csv' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = MODE === 'blind' ? 'face_annotations_blind.csv' : 'face_annotations.csv';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    dirtySinceExport = false; changes = 0; lastExportAt = nowIso(); saveExportMeta(); renderBanner();
    var unreasoned = IMAGES.filter(function (m) { var i = state.images[m.id]; return i && i.decision === 'skip' && !i.skip_reason; }).length;
    var left = M.guardSummary(state, IMAGES).notFinished;
    toast('Exported ' + a.download + (left ? ' (' + left + ' image(s) still not marked done or skipped)' : '') +
      (unreasoned ? ' (' + unreasoned + ' skipped image(s) have no skip reason)' : '') +
      (DATA.policy_sha256 ? '' : ' (policy file was missing at build time)'), 3500);
  }
  // ---- export guard dialog: counts, then the user decides (nothing is changed without a click) ----
  function showGuard() {
    var g = M.guardSummary(state, IMAGES), lines = [];
    lines.push(g.notFinished + ' of ' + g.total + ' images are not marked done or skipped. The scorer only counts images marked done.');
    if (g.withBoxes.length) lines.push('  ' + g.withBoxes.length + ' have boxes and nothing pending: can be marked done.');
    if (g.noBoxes.length) lines.push('  ' + g.noBoxes.length + ' were opened but have no face boxes: choose "done, no faces" (the image really has no faces) or "skip: no-faces-visible" (you could not tell).');
    if (g.unresolved.length) lines.push('  ' + g.unresolved.length + ' still have model boxes pending (accept / reject / unassessable them first).');
    if (g.unvisited.length) lines.push('  ' + g.unvisited.length + ' were never opened.');
    $('guard-title').textContent = 'Some images have no decision';
    $('guard-body').textContent = lines.join('\n');
    $('g-boxes').hidden = !g.withBoxes.length; $('g-boxes').textContent = 'Mark all images with boxes as done (' + g.withBoxes.length + ')';
    $('g-nobox-done').hidden = !g.noBoxes.length; $('g-nobox-done').textContent = 'No-box images: done, no faces (' + g.noBoxes.length + ')';
    $('g-nobox-skip').hidden = !g.noBoxes.length; $('g-nobox-skip').textContent = 'No-box images: skip, no-faces-visible (' + g.noBoxes.length + ')';
    $('g-any').textContent = g.notFinished ? 'Export anyway' : 'Export';
    $('guard').hidden = false;
  }
  function closeGuard() { $('guard').hidden = true; }
  function guardChoice(kind) {
    var r = M.applyGuardChoice(state, IMAGES, kind, nowIso(), $('reviewer').value.trim());
    if (!r.ok) { toast(r.msg); return; }
    if (r.changed) { history = M.newHistory(); bump(); save(false); render(); toast(r.changed + ' image(s) updated'); }
    showGuard();   // stay open: the user may choose again, then export or cancel
  }
  var PAGE = { mode: MODE, box_set_hash: DATA.box_set_hash || '', blind_box_set_hash: DATA.blind_box_set_hash || '' };
  function importText(text) {
    var doc = M.decodeCsv(text, IMAGES, M.newState());
    var chk = M.checkCompat(doc.meta, PAGE);
    if (!chk.ok) { showMerge({ title: 'Import refused', body: chk.msg, refuse: true }); return { refused: true, msg: chk.msg }; }
    var lines = [].concat(chk.warnings, doc.warnings.slice(0, 5));
    if (chk.kind === 'unlock_blind') {
      var want = IMAGES.filter(function (m) { var r = doc.state.images[m.id]; return m.blind && r && (r.decision === 'done' || r.decision === 'skip') && !(state.unlocked && state.unlocked[m.id]); });
      pendingMerge = { kind: 'unlock', doc: doc };
      showMerge({ title: 'Blind CSV import', body: 'This is a BLIND-page export. It will unlock ' + want.length + ' image(s) here for assisted review. ' +
        'Your assisted annotations are not touched.\n' + lines.join('\n') });
      return { kind: 'unlock_blind', unlock: want.map(function (m) { return m.id; }) };
    }
    var plan = M.planMerge(state, doc.state), c = plan.counts;
    var text2 = 'Images in file: ' + plan.items.length + '\n' +
      '  new to this browser: ' + c.new + '\n  identical: ' + c.same + '\n' +
      '  file is NEWER (default: take file): ' + c.file_newer + '\n  local is NEWER (default: keep local): ' + c.local_newer + '\n' +
      '  differ, same/unknown timestamp (default: keep local): ' + c.tie + '\n';
    var changed = plan.items.filter(function (it) { return it.status !== 'same'; }).slice(0, 12);
    if (changed.length) text2 += '\nFirst changes (id: status; local ts | file ts):\n' + changed.map(function (it) {
      return '  ' + it.id.slice(0, 8) + ': ' + it.status + '; ' + (it.local_ts || '-') + ' | ' + (it.file_ts || '-');
    }).join('\n') + '\n';
    if (plan.reviewer.note) text2 += '\n' + plan.reviewer.note + '\n';
    if (lines.length) text2 += '\n' + lines.join('\n') + '\n';
    pendingMerge = { kind: 'merge', doc: doc, plan: plan };
    showMerge({ title: 'Import CSV: review before merging', body: text2, merge: true });
    return { kind: 'merge', plan: plan };
  }
  function showMerge(o) {
    $('merge-title').textContent = o.title; $('merge-body').textContent = o.body;
    $('merge-apply').hidden = !!o.refuse; $('merge-file').hidden = !o.merge; $('merge-cancel').textContent = o.refuse ? 'Close' : 'Cancel';
    $('merge-apply').textContent = o.merge ? 'Apply (keep newer per image)' : 'Apply';
    $('merge').hidden = false;
  }
  function closeMerge() { $('merge').hidden = true; pendingMerge = null; }
  function applyMerge(allFromFile) {
    var pm = pendingMerge; if (!pm) return;
    if (pm.kind === 'unlock') {
      var ids = M.unlockFromBlind(state, pm.doc.state, IMAGES);
      toast('Unlocked ' + ids.length + ' blind-subset image(s)');
    } else {
      var picks = {};
      if (allFromFile) pm.plan.items.forEach(function (it) { picks[it.id] = 'file'; });
      M.applyMerge(state, pm.doc.state, pm.plan, picks);
      $('reviewer').value = state.reviewer;
      toast('Imported (' + (allFromFile ? 'file wins' : 'newer wins') + ')');
    }
    history = M.newHistory(); // snapshots predate the merge
    closeMerge(); touch(); rebuildOrder(meta() ? meta().id : null); sel = null; render();
  }
  function importCsv(file) {
    var rd = new FileReader();
    rd.onload = function () {
      try { importText(String(rd.result)); } catch (err) { toast('Import failed: ' + err.message, 3000); }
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
  $('b-done').onclick = function () { decide('done'); };
  $('b-reopen').onclick = function () { decide(''); };
  $('b-skip').onclick = function () { decide('skip'); };
  $('b-undo').onclick = undoLast;
  $('b-zin').onclick = function () { zoomBy(1.5); }; $('b-zout').onclick = function () { zoomBy(1 / 1.5); }; $('b-zreset').onclick = zoomReset;
  $('f-del').onclick = deleteSel; $('f-reset').onclick = resetSel;
  $('b-save').onclick = function () { save(true); };
  $('b-export').onclick = exportCsv;
  $('g-boxes').onclick = function () { guardChoice('boxes-done'); };
  $('g-nobox-done').onclick = function () { guardChoice('nobox-done'); };
  $('g-nobox-skip').onclick = function () { guardChoice('nobox-skip'); };
  $('g-any').onclick = function () { closeGuard(); doExport(); };
  $('g-cancel').onclick = closeGuard;
  $('b-import').onclick = function () { $('importfile').click(); };
  $('importfile').onchange = function (e) { if (e.target.files[0]) importCsv(e.target.files[0]); e.target.value = ''; };
  $('merge-apply').onclick = function () { applyMerge(false); };
  $('merge-file').onclick = function () { applyMerge(true); };
  $('merge-cancel').onclick = closeMerge;
  $('f-name').addEventListener('input', function () { fieldEdit('name'); });
  $('f-evid').addEventListener('input', function () { fieldEdit('evid'); });
  $('f-cert').addEventListener('change', function () { fieldEdit('cert'); });
  ['f-name', 'f-evid', 'f-cert'].forEach(function (id) { $(id).addEventListener('blur', function () { fieldUndoKey = null; }); });
  $('skip-reason').addEventListener('change', function (e) {
    if (curImg().decision === 'skip') result(M.setSkipReason(state, meta(), e.target.value, opts()));
  });
  $('reviewer').addEventListener('change', function () { save(false); });
  $('filter').onchange = function (e) { filter = e.target.value; rebuildOrder(meta() ? meta().id : null); sel = null; render(); };
  // selects give focus back to the page after a choice so shortcut keys keep working
  ['filter', 'f-cert', 'skip-reason'].forEach(function (id) { $(id).addEventListener('change', function (e) { e.target.blur(); }); });
  var ov = $('overlay');
  ov.addEventListener('mousedown', onDown);
  ov.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  $('stage').addEventListener('wheel', onWheel, { passive: false });
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
  window.addEventListener('resize', function () { if (meta()) render(); });
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(function () { if (meta() && ($('stage').clientWidth !== cw || $('stage').clientHeight !== ch)) render(); }).observe($('stage'));
  window.addEventListener('beforeunload', function (e) { if (changes > 0 || (!storageOK && dirtySinceExport)) { e.preventDefault(); e.returnValue = ''; } });

  // ---- mode banner + policy reminder ----
  document.title = MODE === 'blind' ? 'Face annotation: BLIND (no model boxes)' : 'Face annotation pilot (assisted)';
  $('modebar').textContent = MODE === 'blind'
    ? 'BLIND MODE: no model boxes. Draw every face you can see (policy below).'
    : 'ASSISTED MODE: model boxes shown. Images of the blind subset stay locked until you import the blind CSV.';
  $('modebar').className = MODE;
  $('policy').textContent = 'Policy: ' + (DATA.policy_line || '') + (DATA.policy_sha256 ? '  [policy ' + DATA.policy_sha256.slice(0, 8) + ']' : '  [POLICY FILE MISSING]');
  var skipSel = $('skip-reason');
  M.SKIP_REASONS.forEach(function (r) { var o = document.createElement('option'); o.value = r; o.textContent = r; skipSel.appendChild(o); });

  load();
  loadExportMeta();
  order = IMAGES.slice(); cur = 0;
  var first = IMAGES.findIndex(function (m) { return !M.isLocked(state, m) && !(state.images[m.id] && state.images[m.id].decision); });
  if (first > 0) cur = first;
  var hm = /img=([0-9a-f]+)/.exec(window.location.hash || '');
  if (hm) { var hi = IMAGES.findIndex(function (m) { return m.id === hm[1]; }); if (hi >= 0) cur = hi; }
  $('storage-warn').hidden = true;
  if (!lsSet(KEY + '.probe', '1')) { storageOK = false; $('storage-warn').hidden = false; }
  render();
  window.__annotate = { state: function () { return state; }, count: function () { return IMAGES.length; }, mode: MODE, key: KEY,
    view: function () { return { vs: vs, cw: cw, ch: ch, vp: meta() ? params() : null }; },
    exportText: exportText, importText: importText, guard: function () { return M.guardSummary(state, IMAGES); },
    changes: function () { return changes; }, bannerText: function () { return $('guard-banner').textContent; }, history: function () { return history; },
    current: function () { return meta() ? meta().id : null; } };
})();
