/* Team page (administrators): per-reviewer progress, agreement, control-item results, export buttons.
 * Data: GET /api/admin/team = counts and usernames only. Nothing from a photograph, note or typed name. All text via textContent. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, L = window.AppLogic, WC = window.WebCore, api = window.WebApi.createApi();
  var data = null;
  C.watchOnline();

  function td(text, cls) { return el('td', cls ? { class: cls } : 0, text); }
  function th(text, cls) { var h = el('th', { scope: 'col', class: cls || '' }, text); return h; }
  function table(headers, rows, cls) {
    var t = el('table', { class: 'teamtable ' + (cls || '') }), hr = el('tr'), body = el('tbody');
    headers.forEach(function (h) { hr.append(typeof h === 'string' ? th(h) : th(h[0], h[1])); });
    var hd = el('thead'); hd.append(hr); t.append(hd);
    rows.forEach(function (r) { body.append(r); });
    t.append(body);
    return t;
  }
  function pctText(v) { return v === null || v === undefined ? 'n/a' : (Math.round(v * 10) / 10) + '%'; }
  function stat(value, label, id) { var d = el('div', { class: 'stat', id: id || '' }); d.append(el('b', 0, String(value)), el('span', 0, label)); return d; }
  function bar(p) { var b = el('span', { class: 'minibar' }), i = el('i'); i.style.width = p + '%'; b.append(i); return b; }

  function renderOverview() {
    var box = $('#overview'); C.clear(box);
    var users = data.users, active = users.filter(function (u) { return u.last_active_at; }).length;
    var total = 0;
    L.TASK_INFO.forEach(function (t) { total += (data.tasks[t.id] || {}).answers || 0; });
    box.append(stat(users.filter(function (u) { return !u.disabled; }).length, 'active accounts', 'st-accounts'), stat(active, 'people who have answered something', 'st-active'), stat(total, 'answers in the four review tasks', 'st-answers'));
    L.TASK_INFO.forEach(function (t) {
      var d = data.tasks[t.id] || { answers: 0, reviewers: 0, total: 0 };
      box.append(stat(d.answers, t.title + ' – answers by ' + d.reviewers + (d.reviewers === 1 ? ' person' : ' people') + ' (' + d.total + ' items)', 'st-' + t.id));
    });
  }

  function renderCoverage() {
    var box = $('#coverage'); C.clear(box);
    var cov = data.coverage || {}, rows = [];
    L.TASK_INFO.forEach(function (t) {
      var c = cov[t.id] || { total: 0, zero: 0, one: 0, two_plus: 0 };
      var tr = el('tr', { 'data-task': t.id });
      tr.append(td(t.title), td(String(c.total), 'num'), td(String(c.zero), 'num cov0'), td(String(c.one), 'num cov1'), td(String(c.two_plus), 'num cov2'), td(c.total ? L.percent(c.two_plus, c.total) + '%' : 'n/a', 'num'));
      rows.push(tr);
    });
    box.append(table(['Task', ['Items', 'num'], ['No answers', 'num'], ['One person', 'num'], ['Two or more people', 'num'], ['Share with two or more', 'num']], rows, 'coverage-table'));
  }

  function progressCell(p, kind) {
    var c = td('', 'num');
    var pr = L.taskProgress(p);
    if (!pr.total) { c.textContent = 'n/a'; return c; }
    c.append(document.createTextNode(pr.answered + ' / ' + pr.total + (pr.notSure ? ' (' + Math.round(100 * pr.notSure / Math.max(1, pr.answered)) + '% not sure)' : '')), bar(pr.pct));
    c.setAttribute('data-' + kind, String(pr.answered));
    return c;
  }
  function renderProgress() {
    var box = $('#progress'); C.clear(box);
    var heads = ['Reviewer', 'Role', 'Last active'].concat(L.TASK_INFO.map(function (t) { return [t.title, 'num']; }));
    if (data.annotate) heads.push(['Face labelling images', 'num']);
    var now = Date.now(), rows = data.users.map(function (u) {
      var tr = el('tr', { 'data-user': u.username });
      var name = td(u.username); if (u.display_name && u.display_name !== u.username) name.append(document.createTextNode(' (' + u.display_name + ')'));
      if (u.disabled) name.append(document.createTextNode(' '), el('span', { class: 'pill off' }, 'disabled'));
      tr.append(name, td(u.role));
      var last = td(L.ago(u.last_active_at, now)); if (u.last_active_at) last.setAttribute('title', u.last_active_at);
      last.className = 'lastactive'; tr.append(last);
      L.TASK_INFO.forEach(function (t) { var c = progressCell(u.tasks[t.id], 'answered'); c.classList.add('task-' + t.id); tr.append(c); });
      if (data.annotate) {
        var done = 0, total = 0;
        (u.annotate || []).forEach(function (s) { done += s.complete; total += s.total; });
        var c = progressCell({ total: total, done: done, skipped: 0 }, 'answered'); c.classList.add('task-annotate'); tr.append(c);
      }
      return tr;
    });
    box.append(rows.length ? table(heads, rows) : el('p', { class: 'help' }, 'No accounts yet.'));
  }

  function renderAgreement() {
    var sh = $('#shared'); C.clear(sh);
    L.TASK_INFO.forEach(function (t) { var d = data.tasks[t.id] || {}; sh.append(stat(d.shared_items || 0, t.title + ' – items answered by two or more people', 'sh-' + t.id)); });
    var box = $('#agreement'); C.clear(box);
    var rows = (data.agreement || []).filter(function (r) { return r.n_overlap > 0; });
    if (!rows.length) { box.append(el('p', { class: 'help', id: 'agree-none' }, 'Nobody has answered the same item as someone else yet, so there is nothing to compare. Agreement appears here once two reviewers have both answered some of the same items.')); return; }
    var names = { all: 'All tasks together' };
    L.TASK_INFO.forEach(function (t) { names[t.id] = t.title; });
    var trs = rows.map(function (r) {
      var tr = el('tr');
      tr.append(td(r.reviewer_a + ' and ' + r.reviewer_b), td(names[r.task] || r.task), td(String(r.n_overlap), 'num'), td(String(r.n_agree), 'num'),
        td(pctText(r.pct_agreement), 'num'), td(r.kappa === null || r.kappa === undefined ? (r.n_overlap < 10 ? 'too few items' : (r.note || 'n/a')) : String(r.kappa), 'num'));
      if (r.n_overlap < 10) tr.className = 'low';
      return tr;
    });
    box.append(table(['Reviewers', 'Task', ['Items both answered', 'num'], ['Same answer', 'num'], ['Per cent the same', 'num'], ['Kappa', 'num']], trs, 'agreement-table'));
  }

  function renderControls() {
    var box = $('#controls'); C.clear(box);
    var ctl = data.controls || {}, per = ctl.per_reviewer || {}, names = Object.keys(per).sort();
    if (!data.annotate || !names.length) { box.append(el('p', { class: 'help', id: 'ctl-none' }, data.annotate ? 'Nobody has answered a “looks like” suggestion yet.' : 'This package has no face-labelling task.')); return; }
    function row(name, d) {
      var tr = el('tr', { 'data-user': name });
      tr.append(td(name), td(String(d.control_n), 'num'), td(String(d.control_accepted), 'num'), td(pctText(d.control_rate), 'num' + (d.control_n < 10 ? ' low' : '')),
        td(String(d.regular_n), 'num'), td(String(d.regular_accepted), 'num'), td(pctText(d.regular_rate), 'num'));
      return tr;
    }
    var rows = names.map(function (n) { return row(n, per[n]); });
    if (ctl.overall) { var all = row('Everyone', ctl.overall); all.setAttribute('data-user', '*'); rows.push(all); }
    box.append(table(['Reviewer', ['Control faces answered', 'num'], ['Accepted', 'num'], ['Accept rate', 'num'], ['Ordinary faces answered', 'num'], ['Accepted', 'num'], ['Accept rate', 'num']], rows, 'controls-table'));
    box.append(el('p', { class: 'help' }, 'Rates marked in colour rest on fewer than 10 control faces: only a hint.'));
  }

  function download(name, text) {
    var a = el('a', { download: name });
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' }));
    document.body.append(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  function stamp() { var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()); }
  function wire() {
    function go(btn, fn, name) {
      btn.addEventListener('click', function () { fn().then(function (t) { download(name + '_' + stamp() + '.csv', t); C.setMsg('Exported.'); }, function (e) { C.setMsg('Export failed: ' + e.message, true); }); });
    }
    go($('#btn-export'), function () { return api.admin.exportCsv(true); }, 'review_decisions_excel_safe');
    go($('#btn-export-raw'), function () { return api.admin.exportCsv(false); }, 'review_decisions');
    go($('#btn-sug'), function () { return api.admin.annotateSuggestions(true); }, 'suggestion_answers_excel_safe');
    go($('#btn-rel'), function () { return api.admin.relationshipsCsv(); }, 'family_relationships_excel_safe');
    go($('#btn-comb'), function () { return api.admin.annotateExportCombined(true); }, 'face_annotations_combined_excel_safe');
    var on = !!data.annotate;
    $('#btn-sug').disabled = !on; $('#btn-comb').disabled = !on;
  }

  function init() {
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/team.html')); return null; }
      if (m.user.role !== 'admin') { $('#denied').classList.remove('hidden'); return null; }
      return api.admin.team().then(function (d) {
        data = d;
        $('#team-content').classList.remove('hidden');
        renderOverview(); renderCoverage(); renderProgress(); renderAgreement(); renderControls(); wire();
      });
    }).catch(function (e) { if (e && e.status !== 401) C.setMsg('Could not load the team page: ' + e.message, true); });
    window.__team = { data: function () { return data; } };
  }
  init();
})();
