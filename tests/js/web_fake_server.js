/* Fake API server for the web frontend tests. Implements docs/WEBAPP_PLAN.md (HTTP API v1) with in-memory synthetic data
 * and serves review_server/static with the strict CSP the real server must send. Nothing here is real data.
 * Test hooks (not part of the contract): POST /__test/fail {n, mode:'drop'|status}, GET /__test/state, POST /__test/reset.
 * usage: node tests/js/web_fake_server.js [port]   (prints "LISTENING <port>")
 */
'use strict';
const http = require('http'), fs = require('fs'), path = require('path'), crypto = require('crypto'), zlib = require('zlib');
const STATIC = path.resolve(__dirname, '..', '..', 'review_server', 'static');
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'";
const HOSTILE = '<img src=x onerror="window.__xss=1">';
const DECISIONS = {
  pair: ['same', 'different', 'cant_tell', 'skip'], label: ['correct', 'wrong', 'unsure', 'skip'],
  dup: ['same_exposure', 'same_sitting', 'different', 'unsure', 'skip'], alias: ['same', 'different', 'unsure', 'skip']
};
const TASKS = Object.keys(DECISIONS);

function png() {   // 8x8 grey PNG
  const crcT = []; for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; crcT[n] = c >>> 0; }
  const crc = b => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([l, td, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(8, 0); ihdr.writeUInt32BE(8, 4); ihdr[8] = 8; ihdr[9] = 0;
  const raw = Buffer.alloc(8 * 9, 150); for (let r = 0; r < 8; r++) raw[r * 9] = 0;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
const PNG = png();

function makeData() {
  const faces = (n, p) => Array.from({ length: n }, (_, k) => ({ id: p + '_f' + k, x: 10 + 30 * k, y: 20, w: 20, h: 30, score: 0.9 }));
  const img = (id, file, nf, extra) => Object.assign({ id, file, cat: 'portrait', lead: '', w: 800, h: 600, faces: faces(nf, id), chain: [] }, extra || {});
  const images = [
    img('imgA', 'a.jpg', 1, { lead: 'Alice Anders' }), img('imgB', 'b.jpg', 3, { lead: 'Group of three' }),
    img('imgC', 'c.jpg', 1), img('imgD', 'd.jpg', 2, { file: HOSTILE + '.jpg', lead: HOSTILE }), img('imgE', 'e.jpg', 0), img('imgF', 'f.jpg', 1)
  ];
  images[0].faces[0].sug = [{ name: 'Bob <b>Brown</b>', score: 0.31, img: 'imgC' }];
  images[0].chain = [{ img: 'imgC', hop: 1, score: 0.4, via: '', weak: false }];
  const pair = [];
  for (let i = 1; i <= 6; i++) pair.push({ id: 'P' + i, fa: 'imgA_f0', fb: 'imgC_f0', ia: 'imgA', ib: 'imgC', dbl: i % 2, _d: { score: 0.2 + i / 100, prov: 'sug_top', rank: 1, bin: '0.20-0.25' } });
  const label = [
    { id: 'imgA', name: 'Alice Anders', key: 'alice anders', kind: 'single', unc: false, nf: 1, images: ['imgA'] },
    { id: 'imgB', name: 'Group Three', key: 'group three', kind: 'single', unc: false, nf: 3, images: ['imgB'] },
    { id: 'imgD', name: HOSTILE, key: 'x', kind: 'single', unc: true, nf: 2, images: ['imgD'] },
    { id: 'imgF', name: 'Fay Fox', key: 'fay fox', kind: 'single', unc: false, nf: 1, images: ['imgF'] }
  ];
  const dup = [1, 2, 3].map(i => ({ id: 'D' + i, a: 'imgA', b: 'imgC', images: ['imgA', 'imgC'], _d: { src: 'dup_candidate:x', score: 0.9 } }));
  const alias = [1, 2].map(i => ({ id: 'A' + i, a: 'ka' + i, b: 'kb' + i, na: 'Alice ' + i, nb: HOSTILE, ia: ['imgA'], ib: ['imgC'], images: ['imgA', 'imgC'] }));
  return { images, items: { pair, label, dup, alias } };
}

function start(port, opts) {
  opts = opts || {};
  const D = makeData(), IMG = {}; D.images.forEach(i => IMG[i.id] = i);
  const users = [], sessions = {}, decisions = {}, comments = {}, failures = [], attempts = {}, prefs = {}, whyHidden = {};
  let seq = 0, hasPackage = true, log = [];
  function addUser(username, display, role, pw, must) { const u = { id: ++seq, username, display_name: display, role, password: pw, must_change: !!must, disabled: false, created_at: new Date().toISOString(), last_login_at: null }; users.push(u); return u; }
  function seed() {
    users.length = 0; seq = 0;
    addUser('admin', 'Admin <b>Boss</b>', 'admin', 'Admin-password-123', false);
    addUser('rev1', 'Reviewer One', 'reviewer', 'Initial-pass-1234', true);
    addUser('rev2', 'Reviewer Two', 'reviewer', 'Second-pass-12345', false);
    addUser(HOSTILE, '<script>window.__xss=2</script>', 'reviewer', 'Hostile-pass-12345', false);
    Object.keys(decisions).forEach(k => delete decisions[k]); Object.keys(comments).forEach(k => delete comments[k]); failures.length = 0; log = []; hasPackage = true;
    Object.keys(prefs).forEach(k => delete prefs[k]); Object.keys(whyHidden).forEach(k => delete whyHidden[k]); Object.keys(sessions).forEach(k => delete sessions[k]); Object.keys(attempts).forEach(k => delete attempts[k]);
  }
  seed();

  function itemPayload(task, it, withDetails) {
    const o = {}; Object.keys(it).forEach(k => { if (k[0] !== '_' && k !== 'images') o[k] = it[k]; });
    if (withDetails) Object.assign(o, it._d || {});
    return { task, item: o };
  }

  function send(res, status, body, extra) {
    const b = typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body);
    res.writeHead(status, Object.assign({ 'Content-Type': 'application/json', 'Content-Security-Policy': CSP, 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY', 'Cache-Control': 'no-store' }, extra || {}));
    res.end(b);
  }
  const err = (res, st, code, msg, extra) => send(res, st, { error: { code, message: msg } }, extra);
  function parseCookies(req) { const o = {}; (req.headers.cookie || '').split(';').forEach(p => { const i = p.indexOf('='); if (i > 0) o[p.slice(0, i).trim()] = p.slice(i + 1).trim(); }); return o; }
  function body(req) { return new Promise(r => { const c = []; req.on('data', d => c.push(d)); req.on('end', () => r(Buffer.concat(c))); }); }
  function ordered(task, u) {
    const ids = D.items[task].map(i => i.id);
    return ids.slice().sort((a, b) => { const ha = crypto.createHash('md5').update(u.username + a).digest('hex'), hb = crypto.createHash('md5').update(u.username + b).digest('hex'); return ha < hb ? -1 : 1; });
  }
  function mine(u) { const o = {}; Object.keys(decisions).forEach(k => { const [uid, task, id] = k.split('|'); if (+uid === u.id) { (o[task] = o[task] || {})[id] = decisions[k]; } }); return o; }
  function progressOf(u) {
    const m = mine(u), out = {};
    TASKS.forEach(t => { const d = m[t] || {}; out[t] = { total: D.items[t].length, done: Object.keys(d).length, skipped: Object.values(d).filter(x => x.decision === 'skip').length }; });
    return out;
  }
  function csvEsc(v) { const s = v === undefined || v === null ? '' : String(v); return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; }

  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://x'), p = url.pathname, m = req.method;
    log.push(m + ' ' + p);
    try {
      // ---- test hooks
      if (p === '/__test/fail' && m === 'POST') { const j = JSON.parse((await body(req)).toString() || '{}'); failures.push({ n: j.n || 1, mode: j.mode || 'drop', match: j.match || 'PUT /api/decisions' }); return send(res, 200, { ok: true }); }
      if (p === '/__test/state') return send(res, 200, { decisions: Object.keys(decisions).map(k => Object.assign({ key: k }, decisions[k])), comments, log, users: users.map(u => ({ id: u.id, username: u.username, must_change: u.must_change, disabled: u.disabled, role: u.role })) });
      if (p === '/__test/reset' && m === 'POST') { seed(); return send(res, 200, { ok: true }); }
      if (p === '/healthz') return send(res, 200, { ok: true });
      // ---- static
      if (!p.startsWith('/api/') && !p.startsWith('/media/')) {
        let f = p === '/' ? '/index.html' : p; f = path.normalize(f).replace(/^(\.\.[/\\])+/, '');
        const full = path.join(STATIC, f);
        if (!full.startsWith(STATIC) || !fs.existsSync(full) || fs.statSync(full).isDirectory()) return send(res, 404, 'not found', { 'Content-Type': 'text/plain' });
        const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8' };
        return send(res, 200, fs.readFileSync(full), { 'Content-Type': types[path.extname(full)] || 'application/octet-stream' });
      }
      // ---- login (no session)
      if (p === '/api/login' && m === 'POST') {
        const j = JSON.parse((await body(req)).toString() || '{}'), name = String(j.username || '');
        const a = attempts[name] || { fails: 0, until: 0 };
        if (Date.now() < a.until) return err(res, 429, 'rate_limited', 'Too many attempts.', { 'Retry-After': String(Math.ceil((a.until - Date.now()) / 1000)) });
        const u = users.find(x => x.username === name);
        if (!u || u.disabled || u.password !== j.password) { a.fails++; if (a.fails >= 5) { a.until = Date.now() + 30000; a.fails = 0; } attempts[name] = a; return err(res, 401, 'invalid_credentials', 'Invalid username or password.'); }
        attempts[name] = { fails: 0, until: 0 };
        const tok = crypto.randomBytes(24).toString('hex'), csrf = crypto.randomBytes(16).toString('hex');
        sessions[tok] = { uid: u.id, csrf }; u.last_login_at = new Date().toISOString();
        return send(res, 200, { user: pub(u), csrf, must_change: u.must_change }, { 'Set-Cookie': 'sid=' + tok + '; HttpOnly; SameSite=Strict; Path=/' });
      }
      // ---- everything else needs a session
      const ses = sessions[parseCookies(req).sid];
      const user = ses && users.find(x => x.id === ses.uid && !x.disabled);
      if (!user) return err(res, 401, 'unauthenticated', 'Authentication required.');
      const writes = m !== 'GET' && m !== 'HEAD';
      if (writes && p !== '/api/logout' && req.headers['x-csrf-token'] !== ses.csrf) return err(res, 403, 'csrf_failed', 'Missing or invalid CSRF token.');
      if (p === '/api/logout' && m === 'POST') { delete sessions[parseCookies(req).sid]; return send(res, 200, { ok: true }, { 'Set-Cookie': 'sid=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/' }); }
      if (p === '/api/me' && m === 'GET') return send(res, 200, { user: pub(user), csrf: ses.csrf, must_change: user.must_change, package_id: hasPackage ? 'PKG1' : '' });
      if (p === '/api/me/password' && m === 'POST') {
        const j = JSON.parse((await body(req)).toString() || '{}');
        if (j.old !== user.password) return err(res, 403, 'invalid_credentials', 'Current password is incorrect.');
        if (typeof j.new !== 'string' || j.new.length < 12) return err(res, 422, 'weak_password', 'The new password must have at least 12 characters.');
        user.password = j.new; user.must_change = false;
        Object.keys(sessions).forEach(k => { if (sessions[k].uid === user.id && sessions[k] !== ses) delete sessions[k]; });
        return send(res, 200, { ok: true });
      }
      if (user.must_change) return err(res, 403, 'password_change_required', 'You must change your password first.');
      if (p === '/api/package') return send(res, 200, { package_id: 'PKG1', counts: { pair: 6, label: 4, dup: 3, alias: 2, image: 6 }, params: { dbl_frac: 0.25 } });
      if (p === '/api/progress') return send(res, 200, { package_id: 'PKG1', tasks: progressOf(user), comments: 0, flags: 0 });
      if (p === '/api/overview' && m === 'GET') {   // own progress, like routes_home.overview
        const mineD = mine(user), t = {}; let last = null, lastAt = '';
        TASKS.forEach(k => {
          const d = mineD[k] || {}, skipped = Object.values(d).filter(x => x.decision === 'skip').length, total = D.items[k].length;
          Object.values(d).forEach(x => { if (x.updated_at > lastAt) { lastAt = x.updated_at; last = k; } });
          t[k] = { total, done: Object.keys(d).length - skipped, skipped, answered: Object.keys(d).length, remaining: total - Object.keys(d).length, next_item_id: ordered(k, user).find(id => !d[id]) || null };
        });
        return send(res, 200, { package_id: 'PKG1', contact: '', prefs: { intro_done: !!prefs[user.id], why_hidden: whyHidden[user.id] || [] }, pace: { default_sec: 25, break_sec: 180, min_samples: 4, all: { n: 0, median_sec: null }, tasks: {} }, last_task: last, last_active_at: lastAt || null, tasks: t, comments: 0, flags: 0, annotate: null });
      }
      if (p === '/api/me/prefs' && m === 'GET') return send(res, 200, { prefs: { intro_done: !!prefs[user.id], why_hidden: whyHidden[user.id] || [] } });
      if (p === '/api/me/prefs' && m === 'PUT') {
        const j = JSON.parse((await body(req)).toString() || '{}');
        if (j.intro_done !== undefined) prefs[user.id] = !!j.intro_done;
        if (Array.isArray(j.why_hidden)) whyHidden[user.id] = j.why_hidden.slice(0, 6);
        return send(res, 200, { prefs: { intro_done: !!prefs[user.id], why_hidden: whyHidden[user.id] || [] } });
      }
      let mm;
      if ((mm = p.match(/^\/api\/tasks\/([a-z]+)\/queue$/))) {
        if (!D.items[mm[1]]) return err(res, 404, 'not_found', 'No such task.');
        return send(res, 200, { item_ids: ordered(mm[1], user), decisions: mine(user)[mm[1]] || {} });
      }
      if ((mm = p.match(/^\/api\/tasks\/([a-z]+)\/items\/([^/]+)$/))) {
        const it = D.items[mm[1]] && D.items[mm[1]].find(x => x.id === decodeURIComponent(mm[2]));
        if (!it) return err(res, 404, 'not_found', 'No such item.');
        if (url.searchParams.get('details') === '1') log.push('DETAILS ' + user.username + ' ' + mm[1] + ' ' + it.id);
        return send(res, 200, itemPayload(mm[1], it, url.searchParams.get('details') === '1'));
      }
      if ((mm = p.match(/^\/api\/decisions\/([a-z]+)\/([^/]+)$/))) {
        const task = mm[1], id = decodeURIComponent(mm[2]);
        const f = failures.find(x => x.n > 0 && (m + ' /api/decisions') === x.match);
        if (f) { f.n--; if (f.mode === 'drop') { req.socket.destroy(); return; } return err(res, +f.mode, 'injected', 'Injected failure ' + f.mode); }
        if (!DECISIONS[task] || !D.items[task].find(x => x.id === id)) return err(res, 404, 'not_found', 'No such item.');
        const key = user.id + '|' + task + '|' + id;
        if (m === 'PUT') {
          const j = JSON.parse((await body(req)).toString() || '{}');
          if (!DECISIONS[task].includes(j.decision)) return err(res, 422, 'invalid_decision', 'That answer is not allowed for this task.');
          if (typeof j.note === 'string' && j.note.length > 2000) return err(res, 422, 'note_too_long', 'The note is too long.');
          const rec = { decision: j.decision, note: j.note || '', details_used: !!j.details_used, face_id: j.face_id || '', corrected_name: j.corrected_name || '', client_ts: j.client_ts || '', updated_at: new Date().toISOString() };
          decisions[key] = rec; return send(res, 200, rec);
        }
        if (m === 'DELETE') { const had = !!decisions[key]; delete decisions[key]; return send(res, 200, { ok: true, removed: had }); }
      }
      if (p === '/api/comments' && m === 'GET') { const o = {}; Object.keys(comments).forEach(k => { const [uid, id] = k.split('|'); if (+uid === user.id) o[id] = comments[k]; }); return send(res, 200, { comments: o }); }
      if ((mm = p.match(/^\/api\/comments\/([^/]+)$/)) && m === 'PUT') {
        const j = JSON.parse((await body(req)).toString() || '{}'), id = decodeURIComponent(mm[1]);
        if (!IMG[id]) return err(res, 404, 'not_found', 'No such photo.');
        comments[user.id + '|' + id] = { comment: String(j.comment || '').slice(0, 2000), flag: !!j.flag, flag_note: j.flag_note || '', flag_extra: j.flag_extra || '' };
        return send(res, 200, comments[user.id + '|' + id]);
      }
      if ((mm = p.match(/^\/api\/browse\/images\/([^/]+)$/))) {
        const im = IMG[decodeURIComponent(mm[1])]; if (!im) return err(res, 404, 'not_found', 'Not found.');
        return send(res, 200, { image: im });
      }
      // Browse / Photo page (the new pages): the shapes of review_server/routes_explore.py, without neighbours
      if (p === '/api/browse') {
        const q = (url.searchParams.get('q') || '').toLowerCase(), lim = +url.searchParams.get('limit') || 60;
        const l = D.images.filter(i => !q || (i.file + ' ' + i.lead).toLowerCase().includes(q));
        return send(res, 200, { total: l.length, offset: 0, limit: lim, has_similar: false, name_note: 'file name says (provisional)', albums: [], cats: [],
          items: l.slice(0, lim).map(i => ({ id: i.id, name: i.lead || '', name_note: i.lead ? 'file name says (provisional)' : '', file: i.file, album: i.album || '', thumb: '/media/thumb/' + i.id, cat: i.cat, n_faces: i.faces.length, has_suggestions: false })) });
      }
      if ((mm = p.match(/^\/api\/photo\/([^/]+)$/))) {
        const im = IMG[decodeURIComponent(mm[1])]; if (!im) return err(res, 404, 'not_found', 'Not found.');
        const c = comments[user.id + '|' + im.id];
        return send(res, 200, { id: im.id, name: im.lead || '', name_note: im.lead ? 'file name says (provisional)' : '', file: im.file, album: im.album || '', cat: im.cat, w: im.w, h: im.h, thumb: '/media/thumb/' + im.id,
          faces: im.faces.map(f => ({ id: f.id, x: f.x, y: f.y, w: f.w, h: f.h, detector_score: f.score, suggestions: [], n_similar: 0 })), n_similar: 0, has_similar: false, mine: c || null, similarity_note: 'x' });
      }
      if (p === '/api/browse/images') {
        const q = (url.searchParams.get('q') || '').toLowerCase(), lim = +url.searchParams.get('limit') || 60;
        const l = D.images.filter(i => !q || (i.file + ' ' + i.lead).toLowerCase().includes(q));
        return send(res, 200, { total: l.length, offset: 0, items: l.slice(0, lim).map(i => ({ id: i.id, file: i.file, cat: i.cat, lead: i.lead, w: i.w, h: i.h, n_faces: i.faces.length })) });
      }
      if ((mm = p.match(/^\/media\/(thumb|crop)\/([^/]+)$/))) {
        const key = decodeURIComponent(mm[2]);
        if (!(IMG[key] || /_f\d+$/.test(key))) return err(res, 404, 'not_found', 'No such image.');
        return send(res, 200, PNG, { 'Content-Type': 'image/png', 'Cache-Control': 'private, no-store' });
      }
      // ---- admin
      if (p.startsWith('/api/admin/')) {
        if (user.role !== 'admin') return err(res, 403, 'forbidden', 'Administrators only.');
        if (p === '/api/admin/users' && m === 'GET') return send(res, 200, { users: users.map(u => Object.assign(pub(u), { disabled: u.disabled, must_change: u.must_change, last_login_at: u.last_login_at, created_at: u.created_at, n_decisions: Object.keys(decisions).filter(k => k.startsWith(u.id + '|')).length })) });
        if (p === '/api/admin/users' && m === 'POST') {
          const j = JSON.parse((await body(req)).toString() || '{}');
          if (!/^[a-z0-9._-]{3,32}$/.test(j.username || '')) return err(res, 422, 'invalid_username', 'Username must be 3-32 characters: a-z, 0-9, dot, dash, underscore.');
          if (users.find(x => x.username === j.username)) return err(res, 409, 'username_taken', 'That username already exists.');
          const pw = j.password || crypto.randomBytes(12).toString('base64url');
          const u = addUser(j.username, j.display_name || j.username, j.role === 'admin' ? 'admin' : 'reviewer', pw, true);
          const out = Object.assign(pub(u), { must_change: true, disabled: false }); if (!j.password) out.initial_password = pw; return send(res, 200, out);
        }
        if ((mm = p.match(/^\/api\/admin\/users\/(\d+)\/reset-password$/)) && m === 'POST') {
          const u = users.find(x => x.id === +mm[1]); if (!u) return err(res, 404, 'not_found', 'No such user.');
          const j = JSON.parse((await body(req)).toString() || '{}'), pw = j.password || crypto.randomBytes(12).toString('base64url');
          u.password = pw; u.must_change = true; Object.keys(sessions).forEach(k => { if (sessions[k].uid === u.id) delete sessions[k]; });
          const o2 = { ok: true, user_id: u.id, must_change: true }; if (!j.password) o2.initial_password = pw; return send(res, 200, o2);
        }
        if ((mm = p.match(/^\/api\/admin\/users\/(\d+)\/disable$/)) && m === 'POST') {
          const u = users.find(x => x.id === +mm[1]); if (!u) return err(res, 404, 'not_found', 'No such user.');
          const j = JSON.parse((await body(req)).toString() || '{}'); u.disabled = j.disabled !== false;
          if (u.disabled) Object.keys(sessions).forEach(k => { if (sessions[k].uid === u.id) delete sessions[k]; });
          return send(res, 200, { ok: true, disabled: u.disabled });
        }
        if (p === '/api/admin/progress') return send(res, 200, { package_id: 'PKG1', totals: {}, users: users.map(u => ({ id: u.id, username: u.username, display_name: u.display_name, tasks: progressOf(u) })) });
        if (p === '/api/admin/agreement') return send(res, 200, { agreement: [{ reviewer_a: 'rev1', reviewer_b: 'rev2', task: 'pair', n_overlap: 4, n_agree: 3, pct_agreement: 75, kappa: null, note: 'too few' }, { reviewer_a: HOSTILE, reviewer_b: 'rev2', task: 'all', n_overlap: 0, n_agree: 0, pct_agreement: null, kappa: null, note: '' }], status_counts: {}, n_records: 0 });
        if (p === '/api/admin/export.csv') {
          const cols = ['ts', 'reviewer', 'task', 'item_id', 'decision', 'note', 'face_id', 'corrected_name', 'extra', 'details_used', 'ref_a', 'ref_b', 'package_id'];
          const rows = Object.keys(decisions).map(k => { const [uid, task, id] = k.split('|'), d = decisions[k], u = users.find(x => x.id === +uid); return [d.client_ts, u ? u.username : '', task, id, d.decision, d.note, d.face_id, d.corrected_name, '', d.details_used ? 1 : 0, '', '', 'PKG1']; });
          return send(res, 200, [cols.join(',')].concat(rows.map(r => r.map(csvEsc).join(','))).join('\n') + '\n', { 'Content-Type': 'text/csv; charset=utf-8', 'Content-Disposition': 'attachment; filename="review_decisions.csv"' });
        }
        if (p === '/api/admin/package' && m === 'POST') {
          await body(req);
          if (Object.keys(decisions).length && url.searchParams.get('force') !== '1') return err(res, 409, 'has_decisions', 'The current package already has decisions. Tick "Replace" to force.');
          return send(res, 200, { package_id: 'PKG2' });
        }
      }
      return err(res, 404, 'not_found', 'Not found.');
    } catch (e) { return err(res, 500, 'server_error', 'Server error.'); }
  });
  function pub(u) { return { id: u.id, username: u.username, display_name: u.display_name, role: u.role }; }
  return new Promise(r => server.listen(port || 0, '127.0.0.1', () => r({ server, port: server.address().port, close: () => new Promise(c => { server.closeAllConnections && server.closeAllConnections(); server.close(c); }) })));
}
module.exports = { start, CSP, HOSTILE };
if (require.main === module) start(+process.argv[2] || 0).then(s => console.log('LISTENING ' + s.port));
