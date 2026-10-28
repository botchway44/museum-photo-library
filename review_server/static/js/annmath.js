/* PROVENANCE: verbatim copy of cv_experiments/js/annmath.js (the local annotation tool's pure box maths, CSV and state logic), made for the web app.
 * Do not edit here. tests/test_web_annotate_static.py fails if the body below differs from the original; the only documented
 * difference is this provenance comment. Re-copy after changing the original.
 */
/* Pure logic for the annotation page (task B2): box maths, CSV encode/decode, state helpers.
 * No DOM access. Embedded verbatim in var/outputs/annotate/index.html and unit-tested with node.
 * All stored boxes are in ORIGINAL EXIF-oriented pixels {x,y,w,h}. Display conversion happens only
 * through toScreen/toOriginal using one view scale s = (display-copy scale) * (fit-to-screen factor).
 */
(function (root) {
  'use strict';
  var FIELDS = ['image_id', 'face_id', 'x', 'y', 'w', 'h', 'source', 'model_face_id', 'status',
    'person_name', 'certainty', 'evidence', 'reviewer', 'image_decision', 'edited', 'skip_reason', 'updated_at'];
  var REQUIRED_FIELDS = FIELDS.slice(0, 14); // CSVs written before schema v2 lack the last three columns
  var SKIP_REASONS = ['hard', 'ambiguous', 'no-faces-visible', 'other'];
  var CSV_VERSION = 2;
  var MIN_SIZE = 2; // original pixels
  var MAX_UNDO = 50;
  var SMALL_PX = 30;      // a box smaller than this on screen (either side) gets outside corner handles
  var HANDLE_OUT = 12;    // outside handle offset (screen px)
  var MIN_HIT = 14;       // minimum screen size of a box's grab area
  var MIN_ZOOM = 1, MAX_ZOOM = 40;

  function round2(v) { return Math.round(v * 100) / 100; }
  function clamp(v, lo, hi) { return Math.min(Math.max(v, lo), hi); }

  // screen px per original px
  function viewScale(displayScale, fit) { return displayScale * fit; }
  // factor that fits a displayW x displayH image into availW x availH (no upscale beyond 2x)
  function fitFactor(displayW, displayH, availW, availH) {
    return Math.min(2, availW / displayW, availH / displayH);
  }
  // THE conversion pair (every screen<->original conversion in the page goes through these two).
  // pan = screen position of the original-pixel origin (default 0,0).
  function toScreen(b, s, pan) {
    var px = pan ? pan.x : 0, py = pan ? pan.y : 0;
    return { x: b.x * s + px, y: b.y * s + py, w: b.w * s, h: b.h * s };
  }
  function toOriginal(p, s, pan) {
    var px = pan ? pan.x : 0, py = pan ? pan.y : 0;
    return { x: (p.x - px) / s, y: (p.y - py) / s };
  }

  // ---------- zoom / pan view ----------
  // vs = {zoom, cx, cy}: zoom (1 = fit to the container) and the ORIGINAL-pixel point shown at the container centre.
  function newView(meta) { return { zoom: 1, cx: meta.w / 2, cy: meta.h / 2 }; }
  function viewParams(meta, vs, cw, ch) {
    var fit = fitFactor(meta.dw, meta.dh, cw - 8, ch - 8);
    if (!(fit > 0)) fit = 1;
    var s = viewScale(meta.scale, fit) * vs.zoom;
    return { s: s, fit: fit, pan: { x: cw / 2 - vs.cx * s, y: ch / 2 - vs.cy * s } };
  }
  function clampView(meta, vs) {
    var z = clamp(vs.zoom, MIN_ZOOM, MAX_ZOOM);
    if (z <= MIN_ZOOM) return { zoom: MIN_ZOOM, cx: meta.w / 2, cy: meta.h / 2 };
    return { zoom: z, cx: clamp(vs.cx, 0, meta.w), cy: clamp(vs.cy, 0, meta.h) };
  }
  // multiply zoom by `factor` keeping the original point under screen point pt fixed
  function zoomAt(meta, vs, factor, pt, cw, ch) {
    var vp = viewParams(meta, vs, cw, ch), o = toOriginal(pt, vp.s, vp.pan);
    var z = clamp(vs.zoom * factor, MIN_ZOOM, MAX_ZOOM);
    var s2 = viewParams(meta, { zoom: z, cx: vs.cx, cy: vs.cy }, cw, ch).s;
    return clampView(meta, { zoom: z, cx: o.x - (pt.x - cw / 2) / s2, cy: o.y - (pt.y - ch / 2) / s2 });
  }
  function panBy(meta, vs, dxScreen, dyScreen, cw, ch) {
    var s = viewParams(meta, vs, cw, ch).s;
    return clampView(meta, { zoom: vs.zoom, cx: vs.cx - dxScreen / s, cy: vs.cy - dyScreen / s });
  }

  function clampBox(b, W, H) {
    var w = clamp(b.w, 0, W), h = clamp(b.h, 0, H);
    return { x: round2(clamp(b.x, 0, W - w)), y: round2(clamp(b.y, 0, H - h)), w: round2(w), h: round2(h) };
  }
  // normalised box from two corner points (original px), clamped to the image
  function rectFromPoints(p0, p1, W, H) {
    var x0 = clamp(Math.min(p0.x, p1.x), 0, W), x1 = clamp(Math.max(p0.x, p1.x), 0, W);
    var y0 = clamp(Math.min(p0.y, p1.y), 0, H), y1 = clamp(Math.max(p0.y, p1.y), 0, H);
    return { x: round2(x0), y: round2(y0), w: round2(x1 - x0), h: round2(y1 - y0) };
  }
  function moveBox(b, dx, dy, W, H) {
    return clampBox({ x: b.x + dx, y: b.y + dy, w: b.w, h: b.h }, W, H);
  }
  // resize by dragging `handle` ('n','s','e','w','ne','nw','se','sw') to pointer (px,py) in original px
  function resizeBox(b, handle, px, py, W, H) {
    var l = b.x, t = b.y, r = b.x + b.w, bt = b.y + b.h;
    if (handle.indexOf('w') >= 0) l = clamp(px, 0, W);
    if (handle.indexOf('e') >= 0) r = clamp(px, 0, W);
    if (handle.indexOf('n') >= 0) t = clamp(py, 0, H);
    if (handle.indexOf('s') >= 0) bt = clamp(py, 0, H);
    return rectFromPoints({ x: l, y: t }, { x: r, y: bt }, W, H);
  }
  // resize relative to where the handle was grabbed: the dragged edge keeps its offset from the pointer, so grabbing
  // an outside handle of a small box does not make the box jump by the handle offset
  function resizeBoxGrab(b, handle, start, p, W, H) {
    var ex = handle.indexOf('w') >= 0 ? b.x : handle.indexOf('e') >= 0 ? b.x + b.w : null;
    var ey = handle.indexOf('n') >= 0 ? b.y : handle.indexOf('s') >= 0 ? b.y + b.h : null;
    return resizeBox(b, handle, p.x + (ex === null ? 0 : ex - start.x), p.y + (ey === null ? 0 : ey - start.y), W, H);
  }
  var HANDLES = { nw: [0, 0], n: [0.5, 0], ne: [1, 0], e: [1, 0.5], se: [1, 1], s: [0.5, 1], sw: [0, 1], w: [0, 0.5] };
  var OUTSIDE = { nw: [-1, -1], ne: [1, -1], se: [1, 1], sw: [-1, 1] };
  function isSmall(sb) { return sb.w < SMALL_PX || sb.h < SMALL_PX; }
  // handle centres in screen px for a screen box sb. Small boxes: 4 handles OUTSIDE the corners so the
  // box interior stays free for moving; larger boxes: 8 handles on the edges.
  function handlePositions(sb) {
    var out = [], n;
    if (isSmall(sb)) {
      for (n in OUTSIDE) out.push({ name: n, x: sb.x + (OUTSIDE[n][0] > 0 ? sb.w : 0) + OUTSIDE[n][0] * HANDLE_OUT,
        y: sb.y + (OUTSIDE[n][1] > 0 ? sb.h : 0) + OUTSIDE[n][1] * HANDLE_OUT });
    } else {
      for (n in HANDLES) out.push({ name: n, x: sb.x + sb.w * HANDLES[n][0], y: sb.y + sb.h * HANDLES[n][1] });
    }
    return out;
  }
  // grab rectangle of a box body: at least MIN_HIT x MIN_HIT screen px, centred on the box
  function bodyRect(sb) {
    var w = Math.max(sb.w, MIN_HIT), h = Math.max(sb.h, MIN_HIT);
    return { x: sb.x + sb.w / 2 - w / 2, y: sb.y + sb.h / 2 - h / 2, w: w, h: h };
  }
  // what is under screen point pt for box b (original px)? -> handle name | 'move' | null. tol > 0 tests handles.
  function hitTest(b, pt, s, tol, pan) {
    var sb = toScreen(b, s, pan), i, hs;
    if (tol > 0) {
      hs = handlePositions(sb);
      for (i = 0; i < hs.length; i++) {
        if (Math.abs(pt.x - hs[i].x) <= tol && Math.abs(pt.y - hs[i].y) <= tol) return hs[i].name;
      }
    }
    var r = bodyRect(sb);
    if (pt.x >= r.x && pt.x <= r.x + r.w && pt.y >= r.y && pt.y <= r.y + r.h) return 'move';
    return null;
  }
  // choose the target under pt: the selected box's handles first, then the SMALLEST body hit (so a tiny box
  // inside a larger one stays reachable); ties go to the later (drawn on top) box.
  function pickBox(faces, sel, pt, s, pan, tol) {
    var i, best = null, bestArea = Infinity;
    if (sel !== null && sel !== undefined && faces[sel]) {
      var h = hitTest(faces[sel], pt, s, tol === undefined ? 7 : tol, pan);
      if (h) return { i: sel, hit: h };
    }
    for (i = 0; i < faces.length; i++) {
      if (hitTest(faces[i], pt, s, 0, pan) === 'move') {
        var a = faces[i].w * faces[i].h;
        if (a <= bestArea) { bestArea = a; best = i; }
      }
    }
    return best === null ? null : { i: best, hit: 'move' };
  }
  function validBox(b) { return b.w >= MIN_SIZE && b.h >= MIN_SIZE; }
  function iou(a, b) {
    var x0 = Math.max(a.x, b.x), y0 = Math.max(a.y, b.y);
    var x1 = Math.min(a.x + a.w, b.x + b.w), y1 = Math.min(a.y + a.h, b.y + b.h);
    var inter = Math.max(0, x1 - x0) * Math.max(0, y1 - y0);
    var u = a.w * a.h + b.w * b.h - inter;
    return u > 0 ? inter / u : 0;
  }

  // ---------- CSV (RFC 4180) ----------
  function csvCell(v) {
    var s = v === null || v === undefined ? '' : String(v);
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  // Leading '# key=value' lines carry export metadata (mode, box-set fingerprint, policy hash). Returns {meta, text}.
  function splitHeader(text) {
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    var meta = {}, pos = 0, nl, line, eq;
    while (text.charAt(pos) === '#') {
      nl = text.indexOf('\n', pos);
      line = (nl < 0 ? text.slice(pos) : text.slice(pos, nl)).replace(/\r$/, '');
      eq = line.indexOf('=');
      if (eq > 0) meta[line.slice(1, eq).trim()] = line.slice(eq + 1).trim();
      pos = nl < 0 ? text.length : nl + 1;
    }
    return { meta: meta, text: text.slice(pos) };
  }
  function parseCsv(text) {
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    var rows = [], row = [], cell = '', q = false, i, c;
    for (i = 0; i < text.length; i++) {
      c = text[i];
      if (q) {
        if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; }
        else cell += c;
      } else if (c === '"') q = true;
      else if (c === ',') { row.push(cell); cell = ''; }
      else if (c === '\n' || c === '\r') {
        if (c === '\r' && text[i + 1] === '\n') i++;
        row.push(cell); cell = '';
        if (!(row.length === 1 && row[0] === '')) rows.push(row);
        row = [];
      } else cell += c;
    }
    if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
    return rows;
  }

  // ---------- state ----------
  // state = {version, reviewer, unlocked:{id:true}, images: {image_id: {decision:'', skip_reason:'', updated_at:'', faces:[face]}}}
  // face = {face_id, source:'model'|'manual', model_face_id, status:'pending'|'accepted'|'rejected'|'unassessable',
  //         x,y,w,h, person_name, certainty, evidence, reviewer}
  function newState() { return { version: 2, reviewer: '', unlocked: {}, images: {} }; }
  function modelFaces(meta) {
    return meta.faces.map(function (f) {
      return { face_id: f.id, source: 'model', model_face_id: f.id, status: 'pending',
        x: round2(f.box[0]), y: round2(f.box[1]), w: round2(f.box[2]), h: round2(f.box[3]),
        person_name: '', certainty: '', evidence: '', reviewer: '' };
    });
  }
  function getImage(state, meta) {
    if (!state.images[meta.id]) state.images[meta.id] = { decision: '', skip_reason: '', updated_at: '', faces: modelFaces(meta) };
    return state.images[meta.id];
  }
  // images flagged blind:true (assisted page only) stay locked until the blind CSV is imported
  function isLocked(state, meta) { return !!meta.blind && !(state.unlocked && state.unlocked[meta.id]); }
  function modelBox(meta, face) {
    var m = face.model_face_id && meta.faces.filter(function (f) { return f.id === face.model_face_id; })[0];
    return m ? { x: round2(m.box[0]), y: round2(m.box[1]), w: round2(m.box[2]), h: round2(m.box[3]) } : null;
  }
  // edited flag for the CSV: manual boxes are the user's own (1); a model box is edited iff its geometry differs
  function isEdited(face, meta) {
    if (face.source !== 'model') return 1;
    var mb = modelBox(meta, face);
    if (!mb) return 1;
    return (Math.abs(mb.x - face.x) > 0.004 || Math.abs(mb.y - face.y) > 0.004 ||
      Math.abs(mb.w - face.w) > 0.004 || Math.abs(mb.h - face.h) > 0.004) ? 1 : 0;
  }
  function nextManualId(imageId, faces) {
    var max = 0;
    faces.forEach(function (f) {
      var m = /_m(\d+)$/.exec(f.face_id);
      if (f.source === 'manual' && m) max = Math.max(max, parseInt(m[1], 10));
    });
    return imageId + '_m' + (max + 1);
  }
  function stamp(img, now) { if (now) img.updated_at = now; }
  function addManual(state, meta, box, reviewer, now) {
    var im = getImage(state, meta);
    var f = { face_id: nextManualId(meta.id, im.faces), source: 'manual', model_face_id: '', status: 'accepted',
      x: box.x, y: box.y, w: box.w, h: box.h, person_name: '', certainty: '', evidence: '', reviewer: reviewer || '' };
    im.faces.push(f);
    stamp(im, now);
    return f;
  }
  function isTouched(img, meta) {
    if (!img) return false;
    if (img.decision) return true;
    return img.faces.some(function (f) { return f.source === 'manual' || f.status !== 'pending'; });
  }
  function pendingCount(img) {
    return img.faces.filter(function (f) { return f.status === 'pending'; }).length;
  }

  // ---------- undo history (per page, 50 steps; snapshots of one image record) ----------
  function newHistory() { return { stack: [] }; }
  function pushUndo(h, state, imageId) {
    if (!h) return;
    var img = state.images[imageId];
    h.stack.push({ id: imageId, snap: img ? JSON.stringify(img) : null });
    if (h.stack.length > MAX_UNDO) h.stack.shift();
  }
  // returns the image id that was restored, or null when nothing to undo
  function undo(h, state) {
    var e = h && h.stack.pop();
    if (!e) return null;
    if (e.snap === null) delete state.images[e.id]; else state.images[e.id] = JSON.parse(e.snap);
    return e.id;
  }

  // ---------- state transitions (pure; opts = {history, now, reviewer}) ----------
  function fail(msg) { return { ok: false, msg: msg }; }
  function setFaceStatus(state, meta, idx, status, opts) {
    opts = opts || {};
    if (isLocked(state, meta)) return fail('Annotate this image in the blind page first');
    var img = getImage(state, meta), f = img.faces[idx];
    if (!f) return fail('No box selected');
    if (['accepted', 'rejected', 'unassessable'].indexOf(status) < 0) return fail('bad status');
    pushUndo(opts.history, state, meta.id);
    f.status = status; f.reviewer = opts.reviewer || f.reviewer || ''; stamp(img, opts.now);
    return { ok: true };
  }
  // decision: 'done' (never a toggle; needs no pending model boxes), 'skip' (with an optional reason), '' (re-open)
  function setDecision(state, meta, decision, opts) {
    opts = opts || {};
    if (isLocked(state, meta)) return fail('Annotate this image in the blind page first');
    var img = getImage(state, meta);
    if (decision === 'done' && pendingCount(img)) return fail('Resolve pending model boxes first (accept/reject/unassessable)');
    if (decision !== 'done' && decision !== 'skip' && decision !== '') return fail('bad decision');
    pushUndo(opts.history, state, meta.id);
    img.decision = decision;
    if (decision === 'skip') img.skip_reason = SKIP_REASONS.indexOf(opts.reason) >= 0 ? opts.reason : (img.skip_reason || '');
    else img.skip_reason = '';
    stamp(img, opts.now);
    return { ok: true };
  }
  function setSkipReason(state, meta, reason, opts) {
    opts = opts || {};
    if (reason !== '' && SKIP_REASONS.indexOf(reason) < 0) return fail('bad skip reason');
    var img = getImage(state, meta);
    if (img.decision !== 'skip') return fail('Image is not marked skipped');
    pushUndo(opts.history, state, meta.id);
    img.skip_reason = reason; stamp(img, opts.now);
    return { ok: true };
  }
  function deleteManual(state, meta, idx, opts) {
    opts = opts || {};
    if (isLocked(state, meta)) return fail('Annotate this image in the blind page first');
    var img = getImage(state, meta), f = img.faces[idx];
    if (!f) return fail('No box selected');
    if (f.source !== 'manual') return fail('Model boxes cannot be deleted: reject them');
    pushUndo(opts.history, state, meta.id);
    img.faces.splice(idx, 1); stamp(img, opts.now);
    return { ok: true };
  }
  // restore a moved/resized model box to the detector's geometry
  function resetBox(state, meta, idx, opts) {
    opts = opts || {};
    var img = getImage(state, meta), f = img.faces[idx];
    if (!f) return fail('No box selected');
    var mb = f.source === 'model' ? modelBox(meta, f) : null;
    if (!mb) return fail('Only model boxes can be reset');
    if (!isEdited(f, meta)) return fail('Box is already the model box');
    pushUndo(opts.history, state, meta.id);
    f.x = mb.x; f.y = mb.y; f.w = mb.w; f.h = mb.h; stamp(img, opts.now);
    return { ok: true };
  }
  // keys must not fire while the user is typing in / operating a form control
  function shouldIgnoreKey(tagName, isContentEditable) {
    var t = String(tagName || '').toUpperCase();
    return t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT' || !!isContentEditable;
  }

  function matchesFilter(state, meta, filter) {
    var img = state.images[meta.id], d = img ? img.decision : '';
    if (filter === 'unannotated') return !d;
    if (filter === 'done') return d === 'done';
    if (filter === 'skip') return d === 'skip';
    return true;
  }
  function progress(state, metas) {
    var done = 0, skip = 0, locked = 0;
    metas.forEach(function (m) {
      var img = state.images[m.id];
      if (isLocked(state, m)) locked++;
      if (img && img.decision === 'done') done++;
      else if (img && img.decision === 'skip') skip++;
    });
    return { done: done, skip: skip, locked: locked, total: metas.length };
  }
  // anchoring visibility: model boxes accepted and left exactly as the detector drew them
  function acceptStats(state, metas) {
    var acc = 0, unedited = 0, rej = 0;
    metas.forEach(function (m) {
      var img = state.images[m.id];
      if (!img) return;
      img.faces.forEach(function (f) {
        if (f.source !== 'model') return;
        if (f.status === 'accepted') { acc++; if (!isEdited(f, m)) unedited++; }
        else if (f.status === 'rejected') rej++;
      });
    });
    return { accepted: acc, accepted_unedited: unedited, rejected: rej };
  }

  // ---------- CSV export / import ----------
  // metaPairs: array of [key, value] written as leading '# key=value' lines
  function encodeCsv(state, metas, metaPairs) {
    var lines = [];
    (metaPairs || []).forEach(function (kv) { lines.push('# ' + kv[0] + '=' + String(kv[1]).replace(/[\r\n]+/g, ' ')); });
    lines.push(FIELDS.join(','));
    metas.forEach(function (meta) {
      var img = state.images[meta.id];
      if (!isTouched(img, meta)) return;
      var rows = img.faces.length ? img.faces : [null], tail = [img.decision, null, img.skip_reason || '', img.updated_at || ''];
      rows.forEach(function (f) {
        var vals;
        if (f) {
          vals = [meta.id, f.face_id, round2(f.x), round2(f.y), round2(f.w), round2(f.h), f.source, f.model_face_id,
            f.status === 'pending' ? '' : f.status, f.person_name, f.certainty, f.evidence,
            f.reviewer || state.reviewer, tail[0], isEdited(f, meta), tail[2], tail[3]];
        } else {
          vals = [meta.id, '', '', '', '', '', '', '', '', '', '', '', state.reviewer, tail[0], '', tail[2], tail[3]];
        }
        lines.push(vals.map(csvCell).join(','));
      });
    });
    return lines.join('\r\n') + '\r\n';
  }

  // Returns {state, warnings, meta}. Images in the CSV replace the state of those images in baseState; others are
  // untouched (pass newState() for a clean load). Model faces missing from the CSV come back as pending.
  // Columns edited/skip_reason/updated_at are optional (CSV schema v1 files).
  function decodeCsv(text, metas, baseState) {
    var hd = splitHeader(text), rows = parseCsv(hd.text), warnings = [];
    if (!rows.length) throw new Error('empty CSV');
    var head = rows[0].map(function (h) { return h.trim(); }), col = {};
    FIELDS.forEach(function (f) {
      col[f] = head.indexOf(f);
      if (col[f] < 0 && REQUIRED_FIELDS.indexOf(f) >= 0) throw new Error('CSV is missing column: ' + f);
    });
    var byId = {};
    metas.forEach(function (m) { byId[m.id] = m; });
    var state = baseState || newState(), seen = {}, reviewers = {};
    rows.slice(1).forEach(function (r, n) {
      var g = function (k) { return (col[k] < 0 || r[col[k]] === undefined ? '' : r[col[k]]); };
      var id = g('image_id');
      if (!byId[id]) { warnings.push('row ' + (n + 2) + ': unknown image_id ' + id); return; }
      if (!seen[id]) { seen[id] = { decision: '', skip_reason: '', updated_at: '', faces: [] }; }
      var rec = seen[id];
      if (g('image_decision')) rec.decision = g('image_decision').trim().toLowerCase();
      if (g('skip_reason')) rec.skip_reason = g('skip_reason').trim().toLowerCase();
      if (g('updated_at')) rec.updated_at = g('updated_at').trim();
      if (g('reviewer')) reviewers[g('reviewer')] = (reviewers[g('reviewer')] || 0) + 1;
      if (!g('face_id')) return; // image-level row
      var st = g('status').trim().toLowerCase();
      rec.faces.push({ face_id: g('face_id'), source: (g('source') || 'manual').trim().toLowerCase(), model_face_id: g('model_face_id'),
        status: st || (g('source') === 'model' ? 'pending' : 'accepted'),
        x: round2(parseFloat(g('x'))), y: round2(parseFloat(g('y'))), w: round2(parseFloat(g('w'))), h: round2(parseFloat(g('h'))),
        person_name: g('person_name'), certainty: g('certainty'), evidence: g('evidence'), reviewer: g('reviewer') });
    });
    Object.keys(seen).forEach(function (id) {
      var rec = seen[id], have = {};
      rec.faces.forEach(function (f) { if (f.model_face_id) have[f.model_face_id] = true; });
      modelFaces(byId[id]).forEach(function (f, i) { if (!have[f.face_id]) rec.faces.splice(i, 0, f); });
      // model faces first in detection order, then manual faces in file order
      var model = rec.faces.filter(function (f) { return f.source === 'model'; });
      var order = {};
      byId[id].faces.forEach(function (f, i) { order[f.id] = i; });
      model.sort(function (a, b) { return (order[a.model_face_id] || 0) - (order[b.model_face_id] || 0); });
      rec.faces = model.concat(rec.faces.filter(function (f) { return f.source !== 'model'; }));
      state.images[id] = rec;
    });
    var top = Object.keys(reviewers).sort(function (a, b) { return reviewers[b] - reviewers[a]; })[0];
    if (top) state.reviewer = top;
    return { state: state, warnings: warnings, meta: hd.meta };
  }

  // ---------- import safety ----------
  // page = {mode, box_set_hash, blind_box_set_hash}. -> {ok, kind:'merge'|'unlock_blind', msg, warnings[]}
  function checkCompat(csvMeta, page) {
    var warnings = [];
    if (!csvMeta || !csvMeta.mode) {
      warnings.push('CSV has no export header (mode / box-set fingerprint): cannot verify it belongs to this page.');
      return { ok: true, kind: 'merge', msg: '', warnings: warnings };
    }
    if (csvMeta.mode === 'blind' && page.mode === 'assisted') {
      if (page.blind_box_set_hash && csvMeta.box_set_sha256 && csvMeta.box_set_sha256 !== page.blind_box_set_hash) {
        return { ok: false, kind: 'unlock_blind', msg: 'Blind CSV was exported from a different blind subset; refusing.', warnings: warnings };
      }
      return { ok: true, kind: 'unlock_blind', msg: '', warnings: warnings };
    }
    if (csvMeta.mode !== page.mode) {
      return { ok: false, kind: 'merge', msg: 'This CSV was exported from the ' + csvMeta.mode + ' page, not the ' + page.mode + ' page; refusing.', warnings: warnings };
    }
    if (csvMeta.box_set_sha256 && page.box_set_hash && csvMeta.box_set_sha256 !== page.box_set_hash) {
      return { ok: false, kind: 'merge', msg: 'CSV was made against a different set of detection boxes (stale page or changed detections); refusing.', warnings: warnings };
    }
    if (!csvMeta.box_set_sha256) warnings.push('CSV header has no box-set fingerprint.');
    return { ok: true, kind: 'merge', msg: '', warnings: warnings };
  }
  function tsValue(t) { var v = Date.parse(t || ''); return isNaN(v) ? null : v; }
  function sig(rec) {
    return JSON.stringify([rec.decision || '', rec.skip_reason || '', rec.faces.map(function (f) {
      return [f.face_id, f.source, f.model_face_id, f.status, round2(f.x), round2(f.y), round2(f.w), round2(f.h),
        f.person_name, f.certainty, f.evidence];
    })]);
  }
  // Compare an incoming (decoded CSV) state with the local state. Default = keep the newer record per image.
  function planMerge(local, incoming) {
    var items = [], counts = { new: 0, same: 0, file_newer: 0, local_newer: 0, tie: 0 };
    Object.keys(incoming.images).sort().forEach(function (id) {
      var inc = incoming.images[id], loc = local.images[id], status, pick;
      if (!loc || !(loc.decision || loc.faces.some(function (f) { return f.source === 'manual' || f.status !== 'pending'; }))) {
        status = 'new'; pick = 'file';
      } else if (sig(loc) === sig(inc)) { status = 'same'; pick = 'local'; }
      else {
        var lt = tsValue(loc.updated_at), it = tsValue(inc.updated_at);
        if (it !== null && (lt === null || it > lt)) { status = 'file_newer'; pick = 'file'; }
        else if (lt !== null && (it === null || lt > it)) { status = 'local_newer'; pick = 'local'; }
        else { status = 'tie'; pick = 'local'; }
      }
      counts[status]++;
      items.push({ id: id, status: status, pick: pick, local_ts: loc ? loc.updated_at || '' : '', file_ts: inc.updated_at || '' });
    });
    var lr = (local.reviewer || '').trim(), fr = (incoming.reviewer || '').trim(), rev;
    if (fr && lr && fr !== lr) rev = { action: 'keep_local', local: lr, file: fr, note: 'Reviewer differs (local "' + lr + '", file "' + fr + '"): keeping local; not overwritten.' };
    else if (fr && !lr) rev = { action: 'adopt_file', local: lr, file: fr, note: 'Local reviewer is empty: will use "' + fr + '" from the file.' };
    else rev = { action: 'none', local: lr, file: fr, note: '' };
    return { items: items, counts: counts, reviewer: rev };
  }
  // picks: {id: 'file'|'local'} overrides plan defaults. Mutates and returns local.
  function applyMerge(local, incoming, plan, picks) {
    picks = picks || {};
    plan.items.forEach(function (it) {
      var p = picks[it.id] || it.pick;
      if (p === 'file') local.images[it.id] = JSON.parse(JSON.stringify(incoming.images[it.id]));
    });
    if (plan.reviewer.action === 'adopt_file') local.reviewer = plan.reviewer.file;
    return local;
  }
  // blind CSV imported into the assisted page: unlock the blind-subset images the user finished (done/skip)
  function unlockFromBlind(state, blindIncoming, metas) {
    var ids = [];
    if (!state.unlocked) state.unlocked = {};
    metas.forEach(function (m) {
      var rec = blindIncoming.images[m.id];
      if (m.blind && rec && (rec.decision === 'done' || rec.decision === 'skip') && !state.unlocked[m.id]) {
        state.unlocked[m.id] = true; ids.push(m.id);
      }
    });
    return ids;
  }

  // ---------- export guard (local page): which images have no final decision, and why ----------
  // Buckets for every UNLOCKED image that is not done/skipped (locked blind-subset images cannot be finished here and are only counted):
  //   unvisited  never opened (no record in state): never changed by a bulk action
  //   unresolved model boxes still pending (cannot be marked done until accepted/rejected/unassessable)
  //   withBoxes  opened, nothing pending, at least one real box (manual, accepted or unassessable): can be marked done
  //   noBoxes    opened, nothing pending, no real box (none drawn, or every model box rejected): needs an explicit choice
  //              between 'done, no faces' and 'skip: no-faces-visible'
  function guardSummary(state, metas) {
    var s = { total: 0, locked: 0, finished: 0, notFinished: 0, unvisited: [], unresolved: [], withBoxes: [], noBoxes: [] };
    metas.forEach(function (m) {
      if (isLocked(state, m)) { s.locked++; return; }
      s.total++;
      var img = state.images[m.id];
      if (img && (img.decision === 'done' || img.decision === 'skip')) { s.finished++; return; }
      s.notFinished++;
      if (!img) { s.unvisited.push(m.id); return; }
      if (pendingCount(img)) { s.unresolved.push(m.id); return; }
      var real = img.faces.some(function (f) { return f.source === 'manual' || f.status === 'accepted' || f.status === 'unassessable'; });
      (real ? s.withBoxes : s.noBoxes).push(m.id);
    });
    return s;
  }
  // kind: 'boxes-done' (withBoxes -> done) | 'nobox-done' (noBoxes -> done, no faces) | 'nobox-skip' (noBoxes -> skip, no-faces-visible).
  // Only the images of that bucket are touched, one setDecision each (no undo snapshots: a bulk action must not flush the 50-step history).
  function applyGuardChoice(state, metas, kind, now, reviewer) {
    var s = guardSummary(state, metas), ids = kind === 'boxes-done' ? s.withBoxes : (kind === 'nobox-done' || kind === 'nobox-skip') ? s.noBoxes : null;
    if (!ids) return { ok: false, changed: 0, msg: 'bad choice' };
    var dec = kind === 'nobox-skip' ? 'skip' : 'done', n = 0;
    metas.forEach(function (m) {
      if (ids.indexOf(m.id) < 0) return;
      var r = setDecision(state, m, dec, { now: now, reviewer: reviewer, reason: dec === 'skip' ? 'no-faces-visible' : '' });
      if (r.ok) n++;
    });
    return { ok: true, changed: n };
  }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  // banner lines. exp = {at: ISO string or '', changes: count of edits since that export (or since the page was opened)}
  function bannerView(sum, exp, nowMs) {
    var lines = [], level = 'ok';
    lines.push(sum.notFinished + ' of ' + sum.total + ' images not marked done or skipped' + (sum.locked ? ' (' + sum.locked + ' locked blind-subset images not counted)' : ''));
    var last = exp && exp.at ? new Date(exp.at) : null, ch = (exp && exp.changes) || 0;
    if (last && !isNaN(last.getTime())) lines.push('Last exported: ' + pad2(last.getHours()) + ':' + pad2(last.getMinutes()) + ', ' + ch + ' change' + (ch === 1 ? '' : 's') + ' since export');
    else lines.push('Last exported: never' + (ch ? ', ' + ch + ' change' + (ch === 1 ? '' : 's') + ' not exported' : ''));
    if (sum.notFinished) level = 'warn';
    if (ch > 0) level = ch >= 20 || !(last && !isNaN(last.getTime())) ? 'alert' : 'warn';
    return { lines: lines, level: level, text: lines.join('  |  ') };
  }

  var api = { FIELDS: FIELDS, REQUIRED_FIELDS: REQUIRED_FIELDS, SKIP_REASONS: SKIP_REASONS, CSV_VERSION: CSV_VERSION,
    MIN_SIZE: MIN_SIZE, MAX_UNDO: MAX_UNDO, SMALL_PX: SMALL_PX, MIN_ZOOM: MIN_ZOOM, MAX_ZOOM: MAX_ZOOM,
    round2: round2, clamp: clamp, viewScale: viewScale,
    fitFactor: fitFactor, toScreen: toScreen, toOriginal: toOriginal, newView: newView, viewParams: viewParams,
    clampView: clampView, zoomAt: zoomAt, panBy: panBy, clampBox: clampBox,
    rectFromPoints: rectFromPoints, moveBox: moveBox, resizeBox: resizeBox, resizeBoxGrab: resizeBoxGrab, hitTest: hitTest, pickBox: pickBox,
    handlePositions: handlePositions, isSmall: isSmall, bodyRect: bodyRect, validBox: validBox,
    iou: iou, parseCsv: parseCsv, splitHeader: splitHeader, encodeCsv: encodeCsv, decodeCsv: decodeCsv, newState: newState,
    getImage: getImage, addManual: addManual, isTouched: isTouched, pendingCount: pendingCount, isLocked: isLocked,
    isEdited: isEdited, modelBox: modelBox, newHistory: newHistory, pushUndo: pushUndo, undo: undo,
    setFaceStatus: setFaceStatus, setDecision: setDecision, setSkipReason: setSkipReason, deleteManual: deleteManual,
    resetBox: resetBox, shouldIgnoreKey: shouldIgnoreKey, matchesFilter: matchesFilter, progress: progress,
    acceptStats: acceptStats, modelFaces: modelFaces, checkCompat: checkCompat, planMerge: planMerge,
    applyMerge: applyMerge, unlockFromBlind: unlockFromBlind,
    guardSummary: guardSummary, applyGuardChoice: applyGuardChoice, bannerView: bannerView };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.AnnMath = api;
})(typeof window !== 'undefined' ? window : this);
