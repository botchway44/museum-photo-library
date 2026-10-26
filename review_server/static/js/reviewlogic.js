/* PROVENANCE: verbatim copy of cv_experiments/js/reviewlogic.js (the offline review page's pure logic), made for the web app.
 * Do not edit here. tests/test_web_static.py fails if the body below differs from the original; the only documented
 * difference is this provenance comment. Re-copy after changing the original.
 */
/* Pure logic for the team review page: queue ordering, decisions, undo, export/import (CSV + JSON).
 * No DOM access. Inlined verbatim into var/outputs/review_package/index.html and unit-tested with node.
 * Hash contract (mirrors cv_experiments/review_build.py): hash32 = fmix32(fnv1a32(utf8)); u = hash32/2^32.
 */
(function (root) {
  'use strict';
  var FORMAT = 'museum-review-v1';
  var COLUMNS = ['ts', 'reviewer', 'task', 'item_id', 'decision', 'note', 'face_id', 'corrected_name',
    'extra', 'details_used', 'ref_a', 'ref_b', 'package_id'];
  var TASKS = ['pair', 'label', 'dup', 'alias', 'comment', 'flag'];
  var DECISIONS = {
    pair: ['same', 'different', 'cant_tell', 'skip'],
    label: ['correct', 'wrong', 'unsure', 'skip'],
    dup: ['same_exposure', 'same_sitting', 'different', 'unsure', 'skip'],
    alias: ['same', 'different', 'unsure', 'skip'],
    comment: ['comment'],
    flag: ['flag', 'unflag']
  };
  var MAX_UNDO = 200;

  function utf8Bytes(s) {
    var out = [], i, c;
    s = String(s);
    for (i = 0; i < s.length; i++) {
      c = s.charCodeAt(i);
      if (c >= 0xD800 && c <= 0xDBFF && i + 1 < s.length) {
        var d = s.charCodeAt(i + 1);
        if (d >= 0xDC00 && d <= 0xDFFF) { c = 0x10000 + ((c - 0xD800) << 10) + (d - 0xDC00); i++; }
      }
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xC0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xE0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xF0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return out;
  }
  function fnv1a32(s) {
    var h = 0x811C9DC5 | 0, b = utf8Bytes(s);
    for (var i = 0; i < b.length; i++) { h ^= b[i]; h = Math.imul(h, 0x01000193); }
    return h >>> 0;
  }
  function fmix32(h) {
    h = h >>> 0;
    h ^= h >>> 16; h = Math.imul(h, 0x85EBCA6B);
    h ^= h >>> 13; h = Math.imul(h, 0xC2B2AE35);
    h ^= h >>> 16;
    return h >>> 0;
  }
  function hash32(s) { return fmix32(fnv1a32(s)); }
  function reviewerKey(name) { return String(name || '').trim().toLowerCase().split(/\s+/).filter(Boolean).join(' '); }
  function orderKey(item, rk) { return hash32(item.dbl ? 'dbl|' + item.id : rk + '|' + item.id) / 4294967296; }
  function orderQueue(items, reviewer) {
    var rk = reviewerKey(reviewer);
    return items.map(function (it) { return { it: it, u: orderKey(it, rk) }; }).sort(function (a, b) {
      if (a.u !== b.u) return a.u < b.u ? -1 : 1;
      return a.it.id < b.it.id ? -1 : (a.it.id > b.it.id ? 1 : 0);
    }).map(function (x) { return x.it; });
  }

  function key(task, id) { return task + '|' + id; }
  function newState() { return { v: 1, reviewer: '', decisions: {}, undo: [], detailsSeen: {}, pos: {}, unsaved: 0 }; }
  function validDecision(task, decision) { return !!DECISIONS[task] && DECISIONS[task].indexOf(decision) >= 0; }
  function nowIso() { return new Date().toISOString(); }

  function markDetails(state, task, id) { state.detailsSeen[key(task, id)] = 1; state.unsaved++; }

  // rec: {task,item_id,decision,note,face_id,corrected_name,extra,ref_a,ref_b}
  function setDecision(state, rec, ts, packageId) {
    if (!String(state.reviewer || '').trim()) throw new Error('reviewer name required');
    if (!validDecision(rec.task, rec.decision)) throw new Error('invalid decision ' + rec.task + '/' + rec.decision);
    if (!rec.item_id) throw new Error('item_id required');
    var k = key(rec.task, rec.item_id), prev = state.decisions[k] || null;
    var r = {
      ts: ts || nowIso(), reviewer: String(state.reviewer).trim(), task: rec.task, item_id: String(rec.item_id),
      decision: rec.decision, note: rec.note || '', face_id: rec.face_id || '', corrected_name: rec.corrected_name || '',
      extra: rec.extra || '', details_used: state.detailsSeen[k] ? 1 : 0, ref_a: rec.ref_a || '', ref_b: rec.ref_b || '',
      package_id: packageId || ''
    };
    state.decisions[k] = r;
    state.undo.push({ k: k, prev: prev });
    if (state.undo.length > MAX_UNDO) state.undo.shift();
    state.unsaved++;
    return r;
  }
  // returns the key undone (so the UI can go back to that item) or null
  function undo(state) {
    var u = state.undo.pop();
    if (!u) return null;
    if (u.prev) state.decisions[u.k] = u.prev; else delete state.decisions[u.k];
    state.unsaved++;
    return u.k;
  }

  function records(state) {
    var out = Object.keys(state.decisions).map(function (k) { return state.decisions[k]; });
    out.sort(function (a, b) {
      var ta = TASKS.indexOf(a.task), tb = TASKS.indexOf(b.task);
      if (ta !== tb) return ta - tb;
      return a.item_id < b.item_id ? -1 : (a.item_id > b.item_id ? 1 : 0);
    });
    return out;
  }
  function csvEscape(v) {
    var s = v === undefined || v === null ? '' : String(v);
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function toCsv(recs) {
    var lines = [COLUMNS.join(',')];
    recs.forEach(function (r) { lines.push(COLUMNS.map(function (c) { return csvEscape(r[c]); }).join(',')); });
    return lines.join('\n') + '\n';
  }
  function toJson(state, packageId, exportedAt) {
    return JSON.stringify({
      format: FORMAT, package_id: packageId || '', reviewer: String(state.reviewer || '').trim(),
      exported_at: exportedAt || nowIso(), decisions: records(state),
      details_opened: Object.keys(state.detailsSeen).sort()
    }, null, 1);
  }
  function parseCsv(text) {
    text = String(text).replace(/^﻿/, '');
    var rows = [], row = [], f = '', q = false, i, c;
    for (i = 0; i < text.length; i++) {
      c = text[i];
      if (q) {
        if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c;
      } else if (c === '"') q = true;
      else if (c === ',') { row.push(f); f = ''; }
      else if (c === '\n' || c === '\r') {
        if (c === '\r' && text[i + 1] === '\n') i++;
        row.push(f); f = ''; rows.push(row); row = [];
      } else f += c;
    }
    if (f !== '' || row.length) { row.push(f); rows.push(row); }
    rows = rows.filter(function (r) { return !(r.length === 1 && r[0] === ''); });
    if (!rows.length) return [];
    var head = rows[0];
    return rows.slice(1).map(function (r) {
      var o = {};
      head.forEach(function (h, j) { o[h] = r[j] === undefined ? '' : r[j]; });
      return o;
    });
  }
  function normRecord(o) {
    var r = {};
    COLUMNS.forEach(function (c) { r[c] = o[c] === undefined || o[c] === null ? '' : String(o[c]); });
    r.details_used = r.details_used === '1' || r.details_used === 'true' ? 1 : 0;
    return r;
  }
  // text of an exported JSON or CSV file -> {records, reviewer, package_id, details_opened}
  function parseImport(text) {
    var t = String(text).replace(/^﻿/, '').trim(), recs, meta = { reviewer: '', package_id: '', details_opened: [] };
    if (t.charAt(0) === '{') {
      var j = JSON.parse(t);
      if (j.format !== FORMAT) throw new Error('not a review progress file (format)');
      recs = (j.decisions || []).map(normRecord);
      meta.reviewer = j.reviewer || ''; meta.package_id = j.package_id || ''; meta.details_opened = j.details_opened || [];
    } else {
      var rows = parseCsv(t);
      if (rows.length && !('task' in rows[0] && 'item_id' in rows[0] && 'decision' in rows[0])) throw new Error('not a review progress file (columns)');
      recs = rows.map(normRecord);
      if (recs.length) { meta.reviewer = recs[0].reviewer; meta.package_id = recs[0].package_id; }
    }
    return { records: recs, reviewer: meta.reviewer, package_id: meta.package_id, details_opened: meta.details_opened };
  }
  // Merge imported records into state: the later ts wins per (task,item). Records of other reviewers are
  // skipped unless opts.force. Returns counts.
  function importRecords(state, parsed, opts) {
    opts = opts || {};
    var res = { added: 0, updated: 0, kept: 0, foreign: 0, invalid: 0 };
    var mine = reviewerKey(state.reviewer);
    parsed.records.forEach(function (r) {
      if (!validDecision(r.task, r.decision) || !r.item_id) { res.invalid++; return; }
      if (!opts.force && mine && reviewerKey(r.reviewer) !== mine) { res.foreign++; return; }
      var k = key(r.task, r.item_id), cur = state.decisions[k];
      if (!cur) { state.decisions[k] = r; res.added++; }
      else if (r.ts > cur.ts) { state.decisions[k] = r; res.updated++; }
      else res.kept++;
    });
    (parsed.details_opened || []).forEach(function (k) { state.detailsSeen[k] = 1; });
    state.undo = [];
    state.unsaved++;
    return res;
  }

  function progress(state, task, items) {
    var done = 0;
    items.forEach(function (it) { if (state.decisions[key(task, it.id)]) done++; });
    return { done: done, total: items.length };
  }
  // first index >= from (wrapping) whose item has no decision; -1 if all decided
  function nextUndecided(state, task, queue, from) {
    var n = queue.length;
    for (var s = 0; s < n; s++) {
      var i = (from + s) % n;
      if (!state.decisions[key(task, queue[i].id)]) return i;
    }
    return -1;
  }
  function tally(state, task) {
    var t = {};
    Object.keys(state.decisions).forEach(function (k) {
      var r = state.decisions[k];
      if (r.task === task) t[r.decision] = (t[r.decision] || 0) + 1;
    });
    return t;
  }
  function shouldIgnoreKey(tag) { tag = String(tag || '').toUpperCase(); return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'; }
  function slug(name) { return String(name || 'reviewer').trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'reviewer'; }

  var api = {
    FORMAT: FORMAT, COLUMNS: COLUMNS, TASKS: TASKS, DECISIONS: DECISIONS, MAX_UNDO: MAX_UNDO,
    fnv1a32: fnv1a32, fmix32: fmix32, hash32: hash32, reviewerKey: reviewerKey, orderKey: orderKey, orderQueue: orderQueue,
    key: key, newState: newState, validDecision: validDecision, markDetails: markDetails, setDecision: setDecision,
    undo: undo, records: records, csvEscape: csvEscape, toCsv: toCsv, toJson: toJson, parseCsv: parseCsv,
    parseImport: parseImport, importRecords: importRecords, progress: progress, nextUndecided: nextUndecided,
    tally: tally, shouldIgnoreKey: shouldIgnoreKey, slug: slug
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.ReviewLogic = api;
})(typeof window !== 'undefined' ? window : this);
