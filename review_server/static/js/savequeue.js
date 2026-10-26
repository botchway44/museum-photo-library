/* Save queue: optimistic saving with retry/backoff so a dropped connection does not lose answers.
 * Entries are coalesced per key ("task|item"): only the latest intent for an item is sent.
 * Pending entries live in memory and are mirrored to sessionStorage (in try/catch; never localStorage) so a reload
 * of the tab, or a sign-in after the session expired, can still deliver them. No passwords or CSRF tokens are stored.
 * Timers, storage and the api are injected for tests.
 */
(function (root) {
  'use strict';
  var STORE_KEY = 'museum-review-pending-v1';
  var DEFAULT_BACKOFF = [1000, 2000, 4000, 8000, 15000, 30000];

  function createSaveQueue(opts) {
    var STORE = opts.storeKey || STORE_KEY;  // the face-labelling page keeps its own pending list
    var api = opts.api, storage = opts.storage === undefined ? (typeof sessionStorage !== 'undefined' ? sessionStorage : null) : opts.storage;
    var setT = opts.setTimeout || setTimeout, clearT = opts.clearTimeout || clearTimeout, now = opts.now || Date.now;
    var backoff = opts.backoff || DEFAULT_BACKOFF, userId = String(opts.userId || '');
    var onChange = opts.onChange || function () {};
    var items = {}, order = [], failed = [], inflight = null, timer = null, attempts = 0, version = 0;
    var paused = '', nextRetryAt = 0, lastError = '', online = true, savedCount = 0, netdown = false;

    function persist() {
      if (!storage) return;
      try {
        if (!order.length) { storage.removeItem(STORE); return; }
        storage.setItem(STORE, JSON.stringify({ user: userId, items: order.map(function (k) { var e = items[k]; return { key: e.key, op: e.op, task: e.task, id: e.id, body: e.body }; }) }));
      } catch (e) { /* storage unavailable: memory only */ }
    }
    function status() {
      var pending = order.length;
      var s = 'idle';
      if (failed.length) s = 'failed';
      else if (paused) s = 'paused';
      else if (pending && nextRetryAt) s = 'retrying';
      else if (pending) s = 'saving';
      return { state: s, pending: pending, failed: failed.slice(), nextRetryAt: nextRetryAt, lastError: lastError, netdown: netdown, online: online, saved: savedCount, paused: paused };
    }
    function notify() { onChange(status()); }

    function enqueue(e) {
      // e: {op:'put'|'delete'|'comment', task, id, body}
      var key = e.key || (e.task + '|' + e.id);
      version++;
      var entry = { key: key, op: e.op, task: e.task, id: e.id, body: e.body, version: version };
      if (!items[key]) order.push(key);
      items[key] = entry;
      failed = failed.filter(function (f) { return f.key !== key; });
      persist(); notify();
      if (!inflight && !paused) schedule(0);
    }
    function restore() {
      if (!storage) return 0;
      var n = 0;
      try {
        var raw = storage.getItem(STORE);
        if (!raw) return 0;
        var j = JSON.parse(raw);
        if (!j || String(j.user) !== userId || !Array.isArray(j.items)) return 0;
        j.items.forEach(function (e) {
          if (!e || !e.key || items[e.key]) return;
          version++; items[e.key] = { key: e.key, op: e.op, task: e.task, id: e.id, body: e.body, version: version }; order.push(e.key); n++;
        });
      } catch (e) { return 0; }
      if (n) { persist(); notify(); schedule(0); }
      return n;
    }
    function schedule(ms) {
      if (timer) { clearT(timer); timer = null; }
      nextRetryAt = ms > 0 ? now() + ms : 0;
      timer = setT(function () { timer = null; nextRetryAt = 0; pump(); }, ms);
    }
    function sendOne(entry) {
      if (entry.op === 'delete') return api.deleteDecision(entry.task, entry.id);
      if (entry.op === 'comment') return api.putComment(entry.id, entry.body);
      return api.putDecision(entry.task, entry.id, entry.body);
    }
    function done(key, ver) {
      var cur = items[key];
      if (cur && cur.version === ver) {
        delete items[key]; order.splice(order.indexOf(key), 1);
      }
      savedCount++; attempts = 0; lastError = ''; nextRetryAt = 0; netdown = false;
    }
    function pump() {
      if (inflight || paused || !order.length) { notify(); return; }
      var key = order[0], entry = items[key], ver = entry.version;
      inflight = key; notify();
      var p;
      try { p = sendOne(entry); } catch (e) { p = Promise.reject(e); }
      p.then(function () {
        inflight = null; done(key, ver); persist(); notify(); pump();
      }, function (err) {
        inflight = null;
        var st = err && err.status;
        if (st === 404 && entry.op === 'delete') { done(key, ver); persist(); notify(); pump(); return; }
        if (st === 401) { paused = 'auth'; lastError = 'Session ended'; persist(); notify(); return; }
        if (st === 400 || st === 403 || st === 404 || st === 409 || st === 413 || st === 422) {
          // the server refused this answer; retrying cannot help. Keep it visible, move on.
          var cur = items[key];
          if (cur && cur.version === ver) { delete items[key]; order.splice(order.indexOf(key), 1); }
          failed.push({ key: key, status: st, message: err.message || 'Not saved' });
          lastError = err.message || 'Not saved'; attempts = 0;
          persist(); notify(); pump(); return;
        }
        var wait;
        if (st === 429 && err.retryAfter) wait = err.retryAfter * 1000;
        else wait = backoff[Math.min(attempts, backoff.length - 1)];
        attempts++; netdown = st === 0; lastError = err && err.message ? err.message : 'Cannot reach the server.';
        schedule(wait); notify();
      });
    }
    function setOnline(v) {
      online = !!v; notify();
      if (online && order.length && !inflight && !paused) schedule(0);   // retry right away when the network is back
    }
    function resume() { paused = ''; attempts = 0; notify(); if (order.length && !inflight) schedule(0); }
    function clearFailed() { failed = []; notify(); }

    return { enqueue: enqueue, restore: restore, status: status, setOnline: setOnline, resume: resume, clearFailed: clearFailed, flush: function () { if (!inflight && !paused && order.length) schedule(0); }, pendingKeys: function () { return order.slice(); }, pending: function () { return order.map(function (k) { var e = items[k]; return { key: e.key, op: e.op, task: e.task, id: e.id, body: e.body }; }); } };
  }

  var exp = { createSaveQueue: createSaveQueue, STORE_KEY: STORE_KEY, DEFAULT_BACKOFF: DEFAULT_BACKOFF };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.SaveQueue = exp;
})(typeof window !== 'undefined' ? window : this);
