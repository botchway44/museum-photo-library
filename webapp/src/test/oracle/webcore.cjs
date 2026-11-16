/* Pure UI-state helpers for the web pages (no DOM): task table, mapping server records to/from the logic module's
 * records, save-indicator text, media URLs, initial-password generator. Unit-tested in tests/js/web_core.test.js. */
(function (root) {
  'use strict';
  var TASKS = [
    { id: 'pair', title: 'Same person?' },
    { id: 'label', title: 'Name read from the photo' },
    { id: 'dup', title: 'Same photograph?' },
    { id: 'alias', title: 'Same name?' }
  ];
  function taskIds() { return TASKS.map(function (t) { return t.id; }); }

  // server decision {decision,note,details_used,face_id,corrected_name,client_ts,...} -> record used by ReviewLogic
  function fromServer(task, itemId, d, reviewer) {
    d = d || {};
    return {
      ts: String(d.client_ts || d.updated_at || ''), reviewer: reviewer || '', task: task, item_id: String(itemId),
      decision: String(d.decision || ''), note: d.note || '', face_id: d.face_id || '', corrected_name: d.corrected_name || '',
      extra: '', details_used: d.details_used ? 1 : 0, ref_a: '', ref_b: '', package_id: ''
    };
  }
  // record -> body of PUT /api/decisions/{task}/{item}
  function toBody(rec, ts) {
    var b = { decision: rec.decision, note: rec.note || '', details_used: rec.details_used ? true : false, client_ts: ts || rec.ts || new Date().toISOString() };
    if (rec.face_id) b.face_id = rec.face_id;
    if (rec.corrected_name) b.corrected_name = rec.corrected_name;
    return b;
  }
  function validTask(id) { return taskIds().indexOf(id) >= 0; }

  function mediaUrl(kind, key) { return '/media/' + encodeURIComponent(kind) + '/' + encodeURIComponent(String(key)); }

  // save indicator: {cls, text} from SaveQueue status and navigator.onLine
  function saveView(st, onlineNow, nowMs) {
    if (st.state === 'failed') return { cls: 'failed', text: 'Not saved: ' + (st.failed[0] && st.failed[0].message || 'the server refused an answer') };
    if (st.state === 'paused') return { cls: 'failed', text: st.pending + ' answer' + (st.pending === 1 ? '' : 's') + ' waiting: sign in again to save' };
    if (!onlineNow || st.state === 'retrying') {
      var s = '';
      if (st.nextRetryAt && nowMs) { var sec = Math.max(0, Math.ceil((st.nextRetryAt - nowMs) / 1000)); s = sec ? ' Retrying in ' + sec + ' s.' : ' Retrying now.'; }
      return { cls: 'retrying', text: 'Not saved yet (' + st.pending + ' waiting).' + s };
    }
    if (st.state === 'saving') return { cls: 'saving', text: 'Saving...' };
    return { cls: 'saved', text: 'All answers saved' };
  }

  // initial password: 20 chars from an unambiguous alphabet; rnd(n) returns n random bytes (Uint8Array). Rejection sampling, no modulo bias.
  var ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';
  function genPassword(rnd, len) {
    len = len || 20;
    var out = '', lim = 256 - (256 % ALPHABET.length);
    while (out.length < len) {
      var b = rnd(32);
      for (var i = 0; i < b.length && out.length < len; i++) if (b[i] < lim) out += ALPHABET.charAt(b[i] % ALPHABET.length);
    }
    return out;
  }

  // progress cell text for the admin table: tolerant of {done,total,skipped}
  function progCell(p) {
    if (!p) return '0/0';
    return (p.done || 0) + '/' + (p.total || 0) + (p.skipped ? ' (' + p.skipped + ' skipped)' : '');
  }
  function fmtPct(v) { return v === null || v === undefined || v === '' || isNaN(Number(v)) ? 'n/a' : (Math.round(Number(v) * 10) / 10) + '%'; }

  var exp = { TASKS: TASKS, taskIds: taskIds, fromServer: fromServer, toBody: toBody, validTask: validTask, mediaUrl: mediaUrl, saveView: saveView, genPassword: genPassword, ALPHABET: ALPHABET, progCell: progCell, fmtPct: fmtPct };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.WebCore = exp;
})(typeof window !== 'undefined' ? window : this);
