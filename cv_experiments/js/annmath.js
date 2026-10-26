/* Pure logic for the annotation page (task B2): box maths, CSV encode/decode, state helpers.
 * No DOM access. Embedded verbatim in var/outputs/annotate/index.html and unit-tested with node.
 * All stored boxes are in ORIGINAL EXIF-oriented pixels {x,y,w,h}. Display conversion happens only
 * through toScreen/toOriginal using one view scale s = (display-copy scale) * (fit-to-screen factor).
 */
(function (root) {
  'use strict';
  var FIELDS = ['image_id', 'face_id', 'x', 'y', 'w', 'h', 'source', 'model_face_id', 'status',
    'person_name', 'certainty', 'evidence', 'reviewer', 'image_decision'];
  var MIN_SIZE = 2; // original pixels

  function round2(v) { return Math.round(v * 100) / 100; }
  function clamp(v, lo, hi) { return Math.min(Math.max(v, lo), hi); }

  // screen px per original px
  function viewScale(displayScale, fit) { return displayScale * fit; }
  // factor that fits a displayW x displayH image into availW x availH (no upscale beyond 2x)
  function fitFactor(displayW, displayH, availW, availH) {
    return Math.min(2, availW / displayW, availH / displayH);
  }
  function toScreen(b, s) { return { x: b.x * s, y: b.y * s, w: b.w * s, h: b.h * s }; }
  function toOriginal(p, s) { return { x: p.x / s, y: p.y / s }; }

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
  var HANDLES = { nw: [0, 0], n: [0.5, 0], ne: [1, 0], e: [1, 0.5], se: [1, 1], s: [0.5, 1], sw: [0, 1], w: [0, 0.5] };
  // what is under screen point pt (screen px) for box b (original px)? -> handle name | 'move' | null
  function hitTest(b, pt, s, tol) {
    var sb = toScreen(b, s), name;
    for (name in HANDLES) {
      var hx = sb.x + sb.w * HANDLES[name][0], hy = sb.y + sb.h * HANDLES[name][1];
      if (Math.abs(pt.x - hx) <= tol && Math.abs(pt.y - hy) <= tol) return name;
    }
    if (pt.x >= sb.x && pt.x <= sb.x + sb.w && pt.y >= sb.y && pt.y <= sb.y + sb.h) return 'move';
    return null;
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
  // state = {version, reviewer, images: {image_id: {decision:'', faces:[face]}}}
  // face = {face_id, source:'model'|'manual', model_face_id, status:'pending'|'accepted'|'rejected'|'unassessable',
  //         x,y,w,h, person_name, certainty, evidence, reviewer}
  function newState() { return { version: 1, reviewer: '', images: {} }; }
  function modelFaces(meta) {
    return meta.faces.map(function (f) {
      return { face_id: f.id, source: 'model', model_face_id: f.id, status: 'pending',
        x: round2(f.box[0]), y: round2(f.box[1]), w: round2(f.box[2]), h: round2(f.box[3]),
        person_name: '', certainty: '', evidence: '', reviewer: '' };
    });
  }
  function getImage(state, meta) {
    if (!state.images[meta.id]) state.images[meta.id] = { decision: '', faces: modelFaces(meta) };
    return state.images[meta.id];
  }
  function nextManualId(imageId, faces) {
    var max = 0;
    faces.forEach(function (f) {
      var m = /_m(\d+)$/.exec(f.face_id);
      if (f.source === 'manual' && m) max = Math.max(max, parseInt(m[1], 10));
    });
    return imageId + '_m' + (max + 1);
  }
  function addManual(state, meta, box, reviewer) {
    var im = getImage(state, meta);
    var f = { face_id: nextManualId(meta.id, im.faces), source: 'manual', model_face_id: '', status: 'accepted',
      x: box.x, y: box.y, w: box.w, h: box.h, person_name: '', certainty: '', evidence: '', reviewer: reviewer || '' };
    im.faces.push(f);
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
  // 'unannotated' = no image decision yet
  function matchesFilter(state, meta, filter) {
    var img = state.images[meta.id], d = img ? img.decision : '';
    if (filter === 'unannotated') return !d;
    if (filter === 'done') return d === 'done';
    if (filter === 'skip') return d === 'skip';
    return true;
  }
  function progress(state, metas) {
    var done = 0, skip = 0;
    metas.forEach(function (m) {
      var img = state.images[m.id];
      if (img && img.decision === 'done') done++;
      else if (img && img.decision === 'skip') skip++;
    });
    return { done: done, skip: skip, total: metas.length };
  }

  function encodeCsv(state, metas) {
    var lines = [FIELDS.join(',')];
    metas.forEach(function (meta) {
      var img = state.images[meta.id];
      if (!isTouched(img, meta)) return;
      var rows = img.faces.length ? img.faces : [null];
      rows.forEach(function (f) {
        var vals;
        if (f) {
          vals = [meta.id, f.face_id, round2(f.x), round2(f.y), round2(f.w), round2(f.h), f.source, f.model_face_id,
            f.status === 'pending' ? '' : f.status, f.person_name, f.certainty, f.evidence,
            f.reviewer || state.reviewer, img.decision];
        } else {
          vals = [meta.id, '', '', '', '', '', '', '', '', '', '', '', state.reviewer, img.decision];
        }
        lines.push(vals.map(csvCell).join(','));
      });
    });
    return lines.join('\r\n') + '\r\n';
  }

  // Returns {state, warnings}. Images in the CSV replace the state of those images; others are untouched
  // (pass newState() for a clean load). Model faces missing from the CSV come back as pending.
  function decodeCsv(text, metas, baseState) {
    var rows = parseCsv(text), warnings = [];
    if (!rows.length) throw new Error('empty CSV');
    var head = rows[0].map(function (h) { return h.trim(); }), col = {};
    FIELDS.forEach(function (f) {
      col[f] = head.indexOf(f);
      if (col[f] < 0) throw new Error('CSV is missing column: ' + f);
    });
    var byId = {};
    metas.forEach(function (m) { byId[m.id] = m; });
    var state = baseState || newState(), seen = {}, reviewers = {};
    rows.slice(1).forEach(function (r, n) {
      var g = function (k) { return (r[col[k]] === undefined ? '' : r[col[k]]); };
      var id = g('image_id');
      if (!byId[id]) { warnings.push('row ' + (n + 2) + ': unknown image_id ' + id); return; }
      if (!seen[id]) { seen[id] = { decision: '', faces: [] }; }
      var rec = seen[id];
      if (g('image_decision')) rec.decision = g('image_decision');
      if (g('reviewer')) reviewers[g('reviewer')] = (reviewers[g('reviewer')] || 0) + 1;
      if (!g('face_id')) return; // image-level row
      var st = g('status');
      rec.faces.push({ face_id: g('face_id'), source: g('source') || 'manual', model_face_id: g('model_face_id'),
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
    return { state: state, warnings: warnings };
  }

  var api = { FIELDS: FIELDS, MIN_SIZE: MIN_SIZE, round2: round2, clamp: clamp, viewScale: viewScale,
    fitFactor: fitFactor, toScreen: toScreen, toOriginal: toOriginal, clampBox: clampBox,
    rectFromPoints: rectFromPoints, moveBox: moveBox, resizeBox: resizeBox, hitTest: hitTest, validBox: validBox,
    iou: iou, parseCsv: parseCsv, encodeCsv: encodeCsv, decodeCsv: decodeCsv, newState: newState,
    getImage: getImage, addManual: addManual, isTouched: isTouched, pendingCount: pendingCount,
    matchesFilter: matchesFilter, progress: progress, modelFaces: modelFaces };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.AnnMath = api;
})(typeof window !== 'undefined' ? window : this);
