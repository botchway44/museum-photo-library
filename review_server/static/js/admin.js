/* Admin page: users, per-user progress, agreement summary, CSV export, package import.
 * Nothing admin-only is rendered unless /api/me says role=admin (the server enforces this independently).
 * Generated initial passwords are shown once in a box and never stored anywhere. All text via textContent. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, WC = window.WebCore, api = window.WebApi.createApi();
  var me = null, users = [], progress = [];

  function findRows(d) {
    if (Array.isArray(d)) return d;
    if (d && typeof d === 'object') {
      var ks = Object.keys(d);
      for (var i = 0; i < ks.length; i++) if (Array.isArray(d[ks[i]])) return d[ks[i]];
    }
    return [];
  }
  function pretty(k) { return String(k).replace(/_/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); }); }
  function cell(v) { return v === null || v === undefined ? '' : (typeof v === 'object' ? JSON.stringify(v) : String(v)); }
  function genericTable(rows, emptyText) {
    if (!rows.length) return el('p', { class: 'help' }, emptyText);
    var cols = [];
    rows.forEach(function (r) { Object.keys(r).forEach(function (k) { if (cols.indexOf(k) < 0) cols.push(k); }); });
    var t = el('table'), h = el('tr');
    cols.forEach(function (c) { h.append(el('th', { scope: 'col' }, pretty(c))); });
    t.append(el('thead')); t.firstChild.append(h);
    var tb = el('tbody');
    rows.forEach(function (r) { var tr = el('tr'); cols.forEach(function (c) { tr.append(el('td', 0, cell(r[c]))); }); tb.append(tr); });
    t.append(tb);
    return t;
  }

  function progressFor(u) {
    var row = progress.filter(function (p) { return String(p.user_id !== undefined ? p.user_id : p.id) === String(u.id) || p.username === u.username; })[0];
    if (!row) return null;
    return row.tasks || row;
  }
  function renderUsers() {
    var box = $('#users'); C.clear(box);
    if (!users.length) { box.append(el('p', { class: 'help' }, 'No users yet.')); return; }
    var t = el('table'), head = el('tr');
    ['Username', 'Name', 'Role', 'Status', 'Last sign-in'].concat(WC.TASKS.map(function (x) { return x.title; })).concat(['Actions']).forEach(function (h) { head.append(el('th', { scope: 'col' }, h)); });
    var th = el('thead'); th.append(head); t.append(th);
    var tb = el('tbody');
    users.forEach(function (u) {
      var tr = el('tr', { 'data-user': u.username });
      tr.append(el('td', 0, u.username), el('td', 0, u.display_name || ''));
      var rc = el('td'); rc.append(el('span', { class: 'pill' + (u.role === 'admin' ? ' admin' : '') }, u.role)); tr.append(rc);
      var sc = el('td');
      sc.append(el('span', { class: 'pill' + (u.disabled ? ' off' : '') }, u.disabled ? 'disabled' : 'active'));
      if (u.must_change) sc.append(document.createTextNode(' '), el('span', { class: 'pill' }, 'must change password'));
      tr.append(sc, el('td', 0, u.last_login_at || 'never'));
      var pg = progressFor(u);
      WC.TASKS.forEach(function (x) { tr.append(el('td', { class: 'prog-' + x.id }, WC.progCell(pg && pg[x.id]))); });
      var ac = el('td');
      var rb = el('button', { type: 'button', class: 'b ghost' }, 'Reset password');
      rb.setAttribute('aria-label', 'Reset password for ' + u.username);
      rb.addEventListener('click', function () { resetPw(u, rb); });
      var db = el('button', { type: 'button', class: 'b ghost' }, u.disabled ? 'Enable' : 'Disable');
      db.setAttribute('aria-label', (u.disabled ? 'Enable ' : 'Disable ') + u.username);
      db.addEventListener('click', function () { toggle(u, db); });
      ac.append(rb, document.createTextNode(' '), db);
      tr.append(ac);
      tb.append(tr);
    });
    t.append(tb); box.append(t);
  }
  function showSecret(title, pw) {
    $('#secret-title').textContent = title;
    $('#secret-value').textContent = pw;
    $('#secret-box').classList.remove('hidden');
    $('#secret-value').focus();
  }
  function hideSecret() { $('#secret-value').textContent = ''; $('#secret-box').classList.add('hidden'); }
  function randomBytes(n) { var a = new Uint8Array(n); window.crypto.getRandomValues(a); return a; }
  function pickPassword(resp, sent) { return (resp && (resp.initial_password || resp.password || resp.new_password)) || sent; }

  // a random password can, rarely, contain a short part of the person's name and be refused by the policy: draw a new one (max 5 tries)
  function withFreshPassword(send) {
    var tries = 0;
    function go() {
      var pw = WC.genPassword(randomBytes);
      return send(pw).then(function (r) { return { resp: r, pw: pw }; }, function (e) { if (e && e.code === 'weak_password' && ++tries < 5) return go(); throw e; });
    }
    return go();
  }

  function resetPw(u, b) {
    if (!window.confirm('Reset the password of ' + u.username + '? They are signed out everywhere and must choose a new password at next sign-in.')) return;
    b.disabled = true;
    withFreshPassword(function (pw) { return api.admin.resetPassword(u.id, { password: pw }); }).then(function (x) {
      var r = x.resp, pw = x.pw;
      b.disabled = false; showSecret('New initial password for ' + u.username + ':', pickPassword(r, pw)); C.setMsg('Password reset for ' + u.username + '.'); refresh();
    }, function (e) { b.disabled = false; C.setMsg('Could not reset: ' + e.message, true); });
  }
  function toggle(u, b) {
    b.disabled = true;
    api.admin.setDisabled(u.id, !u.disabled).then(function () { C.setMsg((u.disabled ? 'Enabled ' : 'Disabled ') + u.username + '.'); return refresh(); },
      function (e) { b.disabled = false; C.setMsg('Could not change: ' + e.message, true); });
  }
  function annCell(p) { return p ? (p.done || 0) + '/' + (p.total || 0) + (p.skipped ? ' (' + p.skipped + ' skipped)' : '') : '0/0'; }
  function renderAnnotate(j) {
    var box = $('#ann-progress'); C.clear(box);
    if (!j || !j.available) { box.append(el('p', { class: 'help' }, 'The active package has no face-labelling task.')); $('#btn-ann-combined').disabled = true; $('#btn-ann-combined-raw').disabled = true; return; }
    $('#btn-ann-combined').disabled = false; $('#btn-ann-combined-raw').disabled = false;
    $('#btn-ann-sug').disabled = !j.suggestions; $('#btn-ann-sug-raw').disabled = !j.suggestions;
    var t = el('table'), head = el('tr'), th = el('thead');
    var hdr = ['Username', 'Blind images done', 'Assisted images done', 'Unlocked blind images', 'Last change', 'Download'];
    if (j.n_groups) hdr.splice(3, 0, 'Groups set images done');
    hdr.forEach(function (h) { head.append(el('th', { scope: 'col' }, h)); });
    th.append(head); t.append(th);
    var tb = el('tbody');
    (j.users || []).forEach(function (u) {
      var tr = el('tr', { 'data-user': u.username });
      tr.append(el('td', 0, u.username), el('td', { class: 'ann-blind' }, annCell(u.blind)), el('td', { class: 'ann-assisted' }, annCell(u.assisted)),
        el('td', { class: 'ann-unlocked' }, String(u.unlocked || 0)), el('td', 0, u.last_update || 'never'));
      if (j.n_groups) tr.insertBefore(el('td', { class: 'ann-groups' }, annCell(u.groups)), tr.children[3]);
      var ac = el('td');
      var kinds = [['blind', 'blind', 'pilot'], ['assisted', 'assisted', 'pilot']];
      if (j.n_groups) kinds.push(['groups', 'assisted', 'groups']);
      kinds.forEach(function (kd) {
        var label = kd[0], mode = kd[1], set = kd[2];
        [true, false].forEach(function (safe) {
          var b = el('button', { type: 'button', class: 'b ghost ann-dl-' + (safe ? '' : 'raw-') + label }, label + (safe ? ' (Excel safe)' : ' raw'));
          b.setAttribute('aria-label', 'Download ' + label + ' annotations of ' + u.username + (safe ? ' for Excel (safe)' : ' as raw CSV for scripts'));
          b.addEventListener('click', function () {
            api.admin.annotateExport(u.username, mode, safe, set).then(function (t2) { download('face_annotations_' + u.username + '_' + label + (safe ? '_excel_safe' : '') + '.csv', t2); C.setMsg('Exported ' + label + ' annotations of ' + u.username + '.'); },
              function (e) { C.setMsg('Export failed: ' + e.message, true); });
          });
          ac.append(b, document.createTextNode(' '));
        });
      });
      tr.append(ac); tb.append(tr);
    });
    t.append(tb); box.append(t);
  }
  function refresh() {
    api.admin.annotateProgress().then(renderAnnotate, function () { var b = $('#ann-progress'); C.clear(b); b.append(el('p', { class: 'err' }, 'Face labelling progress could not be loaded.')); });
    return Promise.all([api.admin.users(), api.admin.progress().catch(function () { return null; }), api.admin.agreement().catch(function () { return null; })]).then(function (r) {
      users = findRows(r[0]); progress = r[1] ? findRows(r[1]) : []; renderUsers();
      var ag = $('#agreement'); C.clear(ag);
      ag.append(r[2] ? genericTable(findRows(r[2]), 'Not enough overlapping answers yet to compare reviewers.') : el('p', { class: 'err' }, 'Agreement could not be loaded.'));
    });
  }
  function download(name, text) {
    var a = el('a', { download: name });
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' }));
    document.body.append(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  function stamp() { var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()); }

  var ps = null;
  function renderPhotoSearch(v) {
    ps = v;
    var box = $('#ps-state'); C.clear(box);
    function stat(value, label, id) { var d = el('div', { class: 'stat', id: id }); d.append(el('b', 0, value), el('span', 0, label)); return d; }
    box.append(stat(v.env_flag ? 'set' : 'not set', 'server setting REVIEW_PHOTO_SEARCH=1', 'ps-env'),
               stat(v.enabled ? 'on' : 'off', 'switch on this page', 'ps-switch'),
               stat(v.effective ? 'ON for reviewers' : 'OFF (not found)', 'result', 'ps-effective'),
               stat(v.engine && v.engine.available ? 'installed' : 'missing', 'face model on the server' + (v.engine && !v.engine.available && v.engine.reason ? ': ' + v.engine.reason : ''), 'ps-engine'),
               stat(v.gallery && v.gallery.available ? String(v.gallery.faces) : 'none', 'faces in the gallery' + (v.gallery && !v.gallery.available && v.gallery.reason ? ': ' + v.gallery.reason : ''), 'ps-gallery'));
    var b = $('#ps-toggle');
    b.textContent = v.enabled ? 'Switch off' : 'Switch on';
    b.disabled = !v.enabled && !v.env_flag;
    b.setAttribute('title', !v.enabled && !v.env_flag ? 'The server setting REVIEW_PHOTO_SEARCH=1 is not set.' : '');
  }
  function wirePhotoSearch() {
    function apply(want) {
      var b = $('#ps-toggle'); b.disabled = true;
      api.admin.setPhotoSearch(want).then(function (v) { renderPhotoSearch(v); C.setMsg('Photo search is now ' + (v.enabled ? 'on' : 'off') + '.'); },
        function (e) { b.disabled = false; C.setMsg('Could not change it: ' + e.message, true); });
    }
    $('#ps-toggle').addEventListener('click', function () {
      if (!ps) return;
      if (ps.enabled) { apply(false); return; }
      var nav = window.AppNav;
      if (!nav || !nav.openDialog) { apply(true); return; }
      nav.openDialog('ps-confirm-title', function (box) {
        box.append(el('h2', { id: 'ps-confirm-title' }, 'Switch on photo search?'),
                   el('p', 0, 'Only do this if the museum has approved it. Reviewers will be able to upload photographs. They are looked at in memory and are not kept.'));
        var row = el('div', { class: 'row' });
        var yes = el('button', { type: 'button', class: 'b primary', id: 'ps-confirm-yes' }, 'Switch on'), no = el('button', { type: 'button', class: 'b ghost', id: 'ps-confirm-no' }, 'Cancel');
        yes.addEventListener('click', function () { nav.closeDialog(); apply(true); });
        no.addEventListener('click', function () { nav.closeDialog(); });
        row.append(no, yes); box.append(row);
      });
    });
    api.admin.photoSearchSettings().then(renderPhotoSearch, function () { C.setMsg('Photo search settings could not be loaded.', true); });
  }
  function init() {
    C.watchOnline();
    api.me().then(function (m) {
      me = m;
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/admin.html')); return; }
      $('#who').textContent = 'Signed in as ' + (m.user.display_name || m.user.username);
      if (m.user.role !== 'admin') { $('#denied').classList.remove('hidden'); return; }
      $('#admin-content').classList.remove('hidden');
      wire();
      wirePhotoSearch();
      return refresh();
    }).catch(function (e) { if (e && e.status !== 401) C.setMsg('Could not load: ' + e.message, true); });
    window.__admin = { users: function () { return users; } };
  }
  function wire() {
    $('#new-user').addEventListener('submit', function (ev) {
      ev.preventDefault();
      var name = $('#nu-username').value.trim(), disp = $('#nu-display').value.trim(), role = $('#nu-role').value;
      name = name.toLowerCase();
      if (!/^[a-z0-9._-]{3,32}$/.test(name)) { C.setMsg('Username: 3 to 32 letters, digits, dot, dash or underscore.', true); $('#nu-username').focus(); return; }
      var b = $('#nu-submit'); b.disabled = true;
      withFreshPassword(function (pw) { return api.admin.createUser({ username: name, display_name: disp || name, role: role, password: pw }); }).then(function (x) {
        var r = x.resp, pw = x.pw;
        b.disabled = false; $('#nu-username').value = ''; $('#nu-display').value = '';
        showSecret('Initial password for ' + name + ':', pickPassword(r, pw)); C.setMsg('Created ' + name + '.'); return refresh();
      }, function (e) { b.disabled = false; C.setMsg('Could not create the user: ' + e.message, true); });
    });
    $('#secret-close').addEventListener('click', hideSecret);
    $('#secret-copy').addEventListener('click', function () {
      var t = $('#secret-value').textContent;
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(t).then(function () { C.setMsg('Copied.'); }, function () { C.setMsg('Select the password and copy it by hand.', true); });
      else C.setMsg('Select the password and copy it by hand.', true);
    });
    [[true, '#btn-ann-combined'], [false, '#btn-ann-combined-raw']].forEach(function (x) {
      $(x[1]).addEventListener('click', function () {
        api.admin.annotateExportCombined(x[0]).then(function (t) { download('face_annotations_combined_' + stamp() + (x[0] ? '_excel_safe' : '') + '.csv', t); C.setMsg('Exported.'); },
          function (e) { C.setMsg('Export failed: ' + e.message, true); });
      });
    });
    [[true, '#btn-ann-sug'], [false, '#btn-ann-sug-raw']].forEach(function (x) {
      $(x[1]).addEventListener('click', function () {
        api.admin.annotateSuggestions(x[0]).then(function (t) { download('suggestion_answers_' + stamp() + (x[0] ? '_excel_safe' : '') + '.csv', t); C.setMsg('Exported.'); },
          function (e) { C.setMsg('Export failed: ' + e.message, true); });
      });
    });
    [[true, '#btn-export'], [false, '#btn-export-raw']].forEach(function (x) {
      $(x[1]).addEventListener('click', function () {
        api.admin.exportCsv(x[0]).then(function (t) { download('review_decisions_' + stamp() + (x[0] ? '_excel_safe' : '') + '.csv', t); C.setMsg('Exported.'); },
          function (e) { C.setMsg('Export failed: ' + e.message, true); });
      });
    });
    $('#pkg-form').addEventListener('submit', function (ev) {
      ev.preventDefault();
      var f = $('#pkg-file').files[0], out = $('#pkg-result');
      out.textContent = '';
      if (!f) { out.textContent = 'Choose the package zip first.'; return; }
      var b = $('#pkg-submit'); b.disabled = true; out.className = ''; out.textContent = 'Uploading...';
      api.admin.importPackage(f, $('#pkg-force').checked).then(function (r) {
        b.disabled = false; out.className = 'msg'; out.textContent = 'Imported package ' + (r && r.package_id ? r.package_id : '') + '.'; $('#pkg-file').value = '';
      }, function (e) { b.disabled = false; out.className = 'err'; out.textContent = 'Import failed: ' + e.message; });
    });
  }
  init();
})();
