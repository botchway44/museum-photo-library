/* API client for the review web app (docs/WEBAPP_PLAN.md, HTTP API v1).
 * - every request sends the session cookie (credentials) and, for state-changing methods, X-CSRF-Token
 * - the CSRF token comes from GET /api/me and is kept in memory only (never localStorage, never the URL)
 * - 401 -> redirect to login.html?next=<current path> (open-redirect safe), 403 -> one CSRF refresh then a clear error,
 *   429 -> ApiError with retryAfter seconds, 422 -> ApiError with the server's message
 * Pure of the DOM: fetch, location and timers are injected so node tests can drive it.
 */
(function (root) {
  'use strict';

  function ApiError(status, code, message, extra) {
    var e = new Error(message || 'Request failed');
    e.name = 'ApiError';
    e.status = status;
    e.code = code || '';
    e.retryAfter = extra && extra.retryAfter ? extra.retryAfter : 0;
    e.detail = extra && extra.detail ? extra.detail : null;
    return e;
  }

  // A "next" target is only ever a same-site absolute path such as /review.html?x=1.
  function safeNext(v, fallback) {
    fallback = fallback || 'home.html';
    if (typeof v !== 'string' || v.length > 300) return fallback;
    if (v.charAt(0) !== '/') return fallback;
    if (v.charAt(1) === '/' || v.charAt(1) === '\\') return fallback;
    if (/[\u0000-\u001f\u007f\\]/.test(v)) return fallback;
    if (/^\/(login|index)(\.html)?(\?|$)/.test(v) || v === '/') return fallback;
    return v;
  }

  function retrySeconds(headers, body) {
    var h = headers && headers.get ? headers.get('Retry-After') : null;
    var n = h ? parseInt(h, 10) : NaN;
    if (!isFinite(n) && body && body.error && body.error.retry_after) n = parseInt(body.error.retry_after, 10);
    return isFinite(n) && n > 0 ? n : 0;
  }

  function messageFromBody(body, status) {
    if (body && body.error && typeof body.error.message === 'string') return body.error.message;
    if (body && typeof body.detail === 'string') return body.detail;           // framework default shape
    if (body && Array.isArray(body.detail) && body.detail[0] && body.detail[0].msg) return String(body.detail[0].msg);
    if (status === 401) return 'You are not signed in.';
    if (status === 403) return 'You are not allowed to do that.';
    if (status === 404) return 'Not found.';
    if (status === 422) return 'That value was not accepted.';
    if (status === 429) return 'Too many attempts.';
    return 'The server reported an error (' + status + ').';
  }

  function formatWait(seconds) {
    seconds = Math.max(1, Math.round(seconds));
    if (seconds < 90) return seconds + ' second' + (seconds === 1 ? '' : 's');
    var m = Math.ceil(seconds / 60);
    return m + ' minute' + (m === 1 ? '' : 's');
  }

  function createApi(opts) {
    opts = opts || {};
    var fetchFn = opts.fetch || (typeof fetch !== 'undefined' ? fetch.bind(root) : null);
    var loc = opts.location || (typeof location !== 'undefined' ? location : null);
    var csrf = null, me = null;
    var CHANGE_CODES = { must_change: 1, password_change_required: 1, must_change_password: 1 };

    function goLogin() {
      if (opts.onUnauthorized) { opts.onUnauthorized(); return; }
      if (!loc) return;
      var here = safeNext((loc.pathname || '') + (loc.search || ''), '');
      loc.assign('login.html' + (here ? '?next=' + encodeURIComponent(here) : ''));
    }
    function goPassword() {
      if (!loc) return;
      var here = safeNext((loc.pathname || '') + (loc.search || ''), '');
      loc.assign('password.html' + (here ? '?next=' + encodeURIComponent(here) : ''));
    }

    // opts2: {body, form, noRedirect, raw, _retried}
    function request(method, path, o) {
      o = o || {};
      var headers = { 'Accept': o.raw ? '*/*' : 'application/json' };
      var init = { method: method, credentials: 'same-origin', headers: headers, cache: 'no-store' };
      var state = method !== 'GET' && method !== 'HEAD';
      var pre = Promise.resolve();
      if (state && !csrf && !o.noCsrf) pre = loadMe(true).catch(function () {});
      return pre.then(function () {
        if (state && csrf) headers['X-CSRF-Token'] = csrf;
        if (o.form) init.body = o.form;
        else if (o.rawBody) { headers['Content-Type'] = o.contentType || 'application/octet-stream'; init.body = o.body; }
        else if (o.body !== undefined) { headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(o.body); }
        return fetchFn(path, init);
      }, null).then(function (res) {
        return handle(res, method, path, o);
      }, function (err) {
        if (err && err.name === 'ApiError') throw err;
        throw ApiError(0, 'network', 'Cannot reach the server.');
      });
    }

    function handle(res, method, path, o) {
      var st = res.status;
      if (st >= 200 && st < 300) {
        if (o.raw) return res;
        if (st === 204) return null;
        return res.text().then(function (t) { return t ? JSON.parse(t) : null; });
      }
      return res.text().then(function (t) {
        var body = null;
        try { body = t ? JSON.parse(t) : null; } catch (e) { body = null; }
        var code = body && body.error && body.error.code || '';
        var msg = messageFromBody(body, st);
        if (st === 401 && !o.noRedirect) { csrf = null; me = null; goLogin(); throw ApiError(401, code || 'unauthorized', msg); }
        if (st === 403 && CHANGE_CODES[code] && !o.noRedirect) { goPassword(); throw ApiError(403, code, msg); }
        if (st === 403 && method !== 'GET' && !o._retried && !o.noCsrf) {
          // the CSRF token may be stale (session rotated): fetch a fresh one once and retry
          var old = csrf;
          return loadMe(true).then(function () {
            if (csrf && csrf !== old) { var o2 = {}; for (var k in o) o2[k] = o[k]; o2._retried = true; return request(method, path, o2); }
            throw ApiError(403, code || 'forbidden', msg);
          }, function () { throw ApiError(403, code || 'forbidden', msg); });
        }
        var ra = st === 429 ? retrySeconds(res.headers, body) : 0;
        if (st === 429) msg = 'Too many attempts. Try again in ' + (ra ? formatWait(ra) : 'a few minutes') + '.';
        throw ApiError(st, code, msg, { retryAfter: ra, detail: body });
      });
    }

    function loadMe(force, noRedirect) {
      if (me && !force) return Promise.resolve(me);
      return request('GET', '/api/me', { noRedirect: !!noRedirect, noCsrf: true }).then(function (j) {
        me = j; csrf = j && j.csrf ? j.csrf : null;
        return j;
      });
    }
    function q(params) {
      var parts = [];
      Object.keys(params || {}).forEach(function (k) {
        if (params[k] !== undefined && params[k] !== null && params[k] !== '') parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(params[k]));
      });
      return parts.length ? '?' + parts.join('&') : '';
    }
    var enc = encodeURIComponent;

    var api = {
      request: request,
      csrf: function () { return csrf; },
      me: function (force) { return loadMe(force); },
      meQuiet: function () { return loadMe(true, true); },     // no redirect on 401 (login page)
      login: function (username, password) {
        return request('POST', '/api/login', { body: { username: username, password: password }, noRedirect: true, noCsrf: true }).then(function (j) {
          if (j && j.csrf) csrf = j.csrf;
          me = null;
          return j;
        });
      },
      logout: function () { return request('POST', '/api/logout', { noRedirect: true }).then(function (r) { csrf = null; me = null; return r; }, function (e) { csrf = null; me = null; if (e.status === 401) return null; throw e; }); },
      changePassword: function (oldPw, newPw) { return request('POST', '/api/me/password', { body: { old: oldPw, 'new': newPw } }).then(function (r) { return loadMe(true).then(function () { return r; }, function () { return r; }); }); },
      packageInfo: function () { return request('GET', '/api/package'); },
      progress: function () { return request('GET', '/api/progress'); },
      names: function () { return request('GET', '/api/names'); },
      overview: function () { return request('GET', '/api/overview'); },
      prefs: function () { return request('GET', '/api/me/prefs'); },
      setPrefs: function (body) { return request('PUT', '/api/me/prefs', { body: body }); },
      queue: function (task) { return request('GET', '/api/tasks/' + enc(task) + '/queue'); },
      item: function (task, id, details) { return request('GET', '/api/tasks/' + enc(task) + '/items/' + enc(id) + (details ? '?details=1' : '')).then(function (j) { return j && j.item ? j.item : j; }); },
      putDecision: function (task, id, body) { return request('PUT', '/api/decisions/' + enc(task) + '/' + enc(id), { body: body }); },
      deleteDecision: function (task, id) { return request('DELETE', '/api/decisions/' + enc(task) + '/' + enc(id)); },
      comments: function () { return request('GET', '/api/comments'); },
      putComment: function (imageId, body) { return request('PUT', '/api/comments/' + enc(imageId), { body: body }); },
      browse: function (params) { return request('GET', '/api/browse/images' + q(params)); },
      explore: {
        browse: function (params) { return request('GET', '/api/browse' + q(params)); },
        people: function (params) { return request('GET', '/api/browse/people' + q(params)); },
        albums: function () { return request('GET', '/api/browse/albums'); },
        photo: function (id) { return request('GET', '/api/photo/' + enc(id)); },
        similar: function (id, params) { return request('GET', '/api/photo/' + enc(id) + '/similar' + q(params)); },
        graph: function (params) { return request('GET', '/api/graph' + q(params)); }
      },
      tree: {
        hierarchy: function (params) { return request('GET', '/api/hierarchy' + q(params)); },
        similar: function (params) { return request('GET', '/api/tree/similar' + q(params)); },
        family: function (params) { return request('GET', '/api/tree/family' + q(params)); },
        people: function () { return request('GET', '/api/relationships/people'); },
        propose: function (body) { return request('POST', '/api/relationships', { body: body }); },
        remove: function (id) { return request('DELETE', '/api/relationships/' + enc(id)); }
      },
      browseImage: function (id) { return request('GET', '/api/browse/images/' + enc(id)).then(function (j) { return j && j.image ? j.image : j; }); },
      annotate: {
        images: function (set) { return request('GET', '/api/annotate/images' + (set ? '?set=' + enc(set) : '')); },
        image: function (id, mode) { return request('GET', '/api/annotate/images/' + enc(id) + (mode ? '?mode=' + enc(mode) : '')); },
        save: function (id, body) { return request('PUT', '/api/annotate/images/' + enc(id), { body: body }); },
        unlock: function (id) { return request('POST', '/api/annotate/images/' + enc(id) + '/unlock', { body: {} }); }
      },
      photoSearchStatus: function () { return request('GET', '/api/photo-search'); },
      photoSearch: function (file) { return request('POST', '/api/photo-search', { body: file, rawBody: true, contentType: file && file.type && /^image\//.test(file.type) ? file.type : 'application/octet-stream' }); },
      admin: {
        annotateProgress: function () { return request('GET', '/api/admin/annotate/progress'); },
        annotateExport: function (user, mode, safe, set) { return request('GET', '/api/admin/annotate/export.csv' + q({ user: user, mode: mode, safe: safe ? 1 : '', set: set || '' }), { raw: true }).then(function (r) { return r.text(); }); },
        annotateSuggestions: function (safe) { return request('GET', '/api/admin/annotate/suggestions.csv' + q({ safe: safe ? 1 : '' }), { raw: true }).then(function (r) { return r.text(); }); },
        annotateExportCombined: function (safe) { return request('GET', '/api/admin/annotate/export-combined.csv' + q({ safe: safe ? 1 : '' }), { raw: true }).then(function (r) { return r.text(); }); },
        users: function () { return request('GET', '/api/admin/users'); },
        createUser: function (body) { return request('POST', '/api/admin/users', { body: body }); },
        resetPassword: function (id, body) { return request('POST', '/api/admin/users/' + enc(id) + '/reset-password', { body: body || {} }); },
        setDisabled: function (id, disabled) { return request('POST', '/api/admin/users/' + enc(id) + '/disable', { body: { disabled: !!disabled } }); },
        progress: function () { return request('GET', '/api/admin/progress'); },
        agreement: function () { return request('GET', '/api/admin/agreement'); },
        team: function () { return request('GET', '/api/admin/team'); },
        relationshipsCsv: function () { return request('GET', '/api/admin/relationships.csv', { raw: true }).then(function (r) { return r.text(); }); },
        photoSearchSettings: function () { return request('GET', '/api/admin/photo-search'); },
        setPhotoSearch: function (enabled) { return request('PUT', '/api/admin/photo-search', { body: { enabled: !!enabled } }); },
        exportCsv: function (safe) { return request('GET', '/api/admin/export.csv' + q({ safe: safe ? 1 : '' }), { raw: true }).then(function (r) { return r.text(); }); },
        importPackage: function (file, force) { var f = new FormData(); f.append('file', file); return request('POST', '/api/admin/package' + (force ? '?force=1' : ''), { form: f }); }
      }
    };
    return api;
  }

  var exp = { createApi: createApi, ApiError: ApiError, safeNext: safeNext, formatWait: formatWait, messageFromBody: messageFromBody };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.WebApi = exp;
})(typeof window !== 'undefined' ? window : this);
