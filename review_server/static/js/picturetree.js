/* Picture tree ("looks closer to"): choose a photograph or a person as the root; the branches are the photographs or people the computer finds closest
 * (from the same neighbours table as Browse and the graph), strongest first, up to two levels. Every branch says "looks closer to <the one above> (0.52)":
 * a proposal, never "is". Reviewers' answers show as a small tag (confirmed / proposed). Names are provisional, shown with thumbnails. A click or Enter
 * opens the preview popup ("Open full page", "Make this the root of the tree"). The tree follows the WAI-ARIA tree pattern like the hierarchy page.
 * Text only through textContent (common.js). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, T = window.TreeLogic, X = window.Explore, api = window.WebApi.createApi();
  var state = T.parsePicture(location.search);
  var mode = /^p:/i.test(state.root) || !state.root ? 'person' : 'photo';
  var data = null, rootNode = null, byKey = {}, rows = [], selKey = '', focusKey = '', ready = false, token = 0, typed = '', typedTimer = 0, searchToken = 0, searchTimer = 0;
  var refs = {};
  var namesLoader = window.NameCombo.loader(function () { return api.names(); });
  C.watchOnline();

  function here() { return T.pictureHref(state.root, state); }
  function isOpen(n) { return !!n.open; }

  // ---------------------------------------------------------------- the tree
  function wrap(n, parent) {
    n.data = n; n.parent = parent || null; n.key = n.id; n.open = !!(n.children && n.children.length); n.leaf = !(n.children && n.children.length);
    byKey[n.key] = n;
    (n.children || []).forEach(function (c) { wrap(c, n); });
    return n;
  }
  function statusTag(st) { return st === 'confirmed' ? 'Confirmed by reviewers' : st === 'rejected' ? 'Marked different by reviewers' : 'Proposed'; }
  function rowEl(r, tabKey) {
    var n = r.node;
    var row = el('div', { class: 'trow ptrow lv' + Math.min(r.level, 4) + (n.key === selKey ? ' sel' : '') + (n.center ? ' root' : ''), role: 'treeitem', 'data-key': n.key, 'aria-level': String(r.level),
                          'aria-posinset': String(r.pos), 'aria-setsize': String(r.size), 'aria-selected': n.key === selKey ? 'true' : 'false', tabindex: n.key === tabKey ? '0' : '-1' });
    var ex = T.expandable(n), tw = el('span', { class: 'twisty', 'aria-hidden': 'true' });
    if (ex) { row.setAttribute('aria-expanded', n.open ? 'true' : 'false'); tw.textContent = n.open ? '▾' : '▸'; tw.classList.add('on'); }
    row.append(tw, X.thumb(n, 'tthumb big'));
    var main = el('span', { class: 'tmain' });
    var nm = el('span', { class: 'tlabel' + (n.named ? '' : ' none') }, n.label || E.NO_NAME);
    main.append(nm);
    var sub = [];
    if (n.kind === 'person') sub.push(n.count + (n.count === 1 ? ' photograph' : ' photographs'));
    else if (n.album) sub.push(n.album);
    if (n.named) sub.push(T.NAME_NOTE);
    if (sub.length) main.append(el('span', { class: 'tmeta' }, sub.join(' · ')));
    if (n.link) {
      var ln = el('span', { class: 'tcloser' }, T.closerLine(n.parent ? n.parent.label || E.NO_NAME : '', n.link.score));
      ln.setAttribute('title', E.SIMILARITY_HELP);
      main.append(ln);
    } else main.append(el('span', { class: 'tcloser root' }, 'Start of the tree'));
    row.append(main);
    if (n.link) row.append(el('span', { class: 'chip ' + n.link.status }, statusTag(n.link.status)));
    row.setAttribute('aria-label', (n.kind === 'person' ? 'Person ' : 'Photograph ') + (n.label || E.NO_NAME) + (n.named ? ' (' + T.NAME_NOTE + ')' : '') +
                     (n.link ? ', ' + T.closerLine(n.parent ? n.parent.label || E.NO_NAME : '', n.link.score) + '. ' + T.closerStatus(n.link.status) : ', the root of the tree'));
    return row;
  }
  function render() {
    var had = refs.tree.contains(document.activeElement);
    rows = rootNode ? T.flatten([rootNode], isOpen) : [];
    var tabKey = focusKey && rows.some(function (r) { return r.node.key === focusKey; }) ? focusKey : (rows[0] && rows[0].node.key);
    C.clear(refs.tree);
    rows.forEach(function (r) { refs.tree.append(rowEl(r, tabKey)); });
    if (had && tabKey) { var f = rowByKey(tabKey); if (f) f.focus(); }
  }
  function rowByKey(k) { return refs.tree.querySelector('[data-key="' + String(k).replace(/["\\]/g, '\\$&') + '"]'); }
  function indexOf(k) { for (var i = 0; i < rows.length; i++) if (rows[i].node.key === k) return i; return -1; }
  function focusRow(i) {
    var r = rows[i]; if (!r) return;
    focusKey = selKey = r.node.key;
    Array.prototype.forEach.call(refs.tree.children, function (e) { var on = e.getAttribute('data-key') === focusKey; e.setAttribute('tabindex', on ? '0' : '-1'); e.classList.toggle('sel', on); e.setAttribute('aria-selected', on ? 'true' : 'false'); });
    var e = rowByKey(focusKey); if (e) { e.focus(); e.scrollIntoView({ block: 'nearest' }); }
  }
  function setOpen(n, open) { n.open = open; focusKey = n.key; render(); }
  function onKey(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var row = ev.target.closest && ev.target.closest('.trow');
    if (!row) return;
    var i = indexOf(row.getAttribute('data-key'));
    if (i < 0) return;
    var act = T.keyNav(rows, i, ev.key, isOpen), n = rows[i].node;
    if (act) {
      ev.preventDefault();
      if (act.type === 'focus') focusRow(act.index);
      else if (act.type === 'expand') setOpen(n, true);
      else if (act.type === 'collapse') setOpen(n, false);
      else if (act.type === 'activate') openNode(n);
      return;
    }
    if (ev.key.length === 1 && /\S/.test(ev.key)) {
      typed += ev.key.toLowerCase(); clearTimeout(typedTimer); typedTimer = setTimeout(function () { typed = ''; }, 650);
      var j = T.typeahead(rows, i, typed);
      if (j >= 0) { ev.preventDefault(); focusRow(j); }
    }
  }
  function onClick(ev) {
    var row = ev.target.closest && ev.target.closest('.trow');
    if (!row) return;
    var n = byKey[row.getAttribute('data-key')];
    if (!n) return;
    focusKey = selKey = n.key;
    if (ev.target.closest('.twisty.on')) { setOpen(n, !n.open); var r2 = rowByKey(n.key); if (r2) r2.focus(); return; }
    row.focus();
    openNode(n);
  }

  // ---------------------------------------------------------------- popups
  function specOf(n) {
    var link = n.link ? { score: n.link.score, answer: n.link.status === 'confirmed' ? 'same' : n.link.status === 'rejected' ? 'different' : 'none' } : {};
    if (n.kind === 'photo') return Object.assign({ kind: 'photo', id: n.id, name: n.named ? n.label : '', file: n.file, album: n.album, thumb: n.thumb }, link);
    return { kind: 'group', id: n.id, groupKind: 'person', label: n.label, count: n.count, albums: n.albums, thumb: n.thumb };
  }
  function openNode(n) {
    var row = rowByKey(n.key); if (row) row.focus();
    var spec = specOf(n);
    var opts = { back: here(), hasSimilar: !data || data.available !== false, onCentre: n.center ? null : function (id) { setRoot(id); }, centreLabel: 'Make this the root of the tree' };
    X.openPreview(spec, opts);
  }

  // ---------------------------------------------------------------- loading
  function setRoot(id, noPush) {
    state.root = id || '';
    mode = /^p:/i.test(state.root) ? 'person' : (state.root ? 'photo' : mode);
    if (!noPush) { try { history.pushState(null, '', here()); } catch (e) { /* ignore */ } }
    load();
  }
  function load() {
    syncControls();
    var my = ++token;
    if (!state.root) { data = null; rootNode = null; byKey = {}; render(); drawMessage(); refs.sum.textContent = ''; return; }
    refs.sum.textContent = 'Loading...';
    api.tree.similar(T.pictureQuery(state)).then(function (j) {
      if (my !== token) return;
      data = j; byKey = {}; rootNode = wrap(j.root, null); focusKey = selKey = rootNode.key;
      render(); drawMessage(); status();
    }, function (e) {
      if (my !== token) return;
      if (e && e.status === 401) return;
      data = null; rootNode = null; byKey = {}; render();
      refs.sum.textContent = '';
      refs.msg.textContent = e && e.status === 404 ? 'That photograph or person is not available. Choose another one above.' : 'Could not load the tree: ' + (e && e.message ? e.message : 'unknown error');
      refs.msg.classList.remove('hidden');
    });
  }
  function status() {
    var top = rootNode.children.length, below = rootNode.children.reduce(function (a, c) { return a + c.children.length; }, 0);
    refs.sum.textContent = top ? top + (top === 1 ? ' branch' : ' branches') + (state.depth === 2 ? ', ' + below + ' more below them' : '') + ' · ' + data.count + ' in all' : '';
    refs.rootline.textContent = 'Root: ' + (rootNode.label || E.NO_NAME) + (rootNode.named ? ' (' + T.NAME_NOTE + ')' : '');
    document.title = 'Picture tree: ' + (rootNode.label || 'photograph') + ' - Museum photo review';
  }
  function drawMessage() {
    var m = '';
    if (!state.root) m = 'Choose a person or a photograph above to start. The tree then shows which photographs or people the computer finds closest, with every branch marked as a proposal.';
    else if (data && data.available === false) m = 'This package has no “looks like” links yet, so there is nothing to draw. Ask your project lead for a package built with neighbours.';
    else if (data && !rootNode.children.length) m = 'No similar faces were found for this ' + (rootNode.kind === 'person' ? 'person' : 'photograph') + ' at the chosen settings.';
    refs.msg.textContent = m; refs.msg.classList.toggle('hidden', !m);
  }

  // ---------------------------------------------------------------- the bar: who is the root
  function syncControls() {
    refs.tabPerson.classList.toggle('on', mode === 'person'); refs.tabPerson.setAttribute('aria-pressed', mode === 'person' ? 'true' : 'false');
    refs.tabPhoto.classList.toggle('on', mode === 'photo'); refs.tabPhoto.setAttribute('aria-pressed', mode === 'photo' ? 'true' : 'false');
    refs.personBox.classList.toggle('hidden', mode !== 'person'); refs.photoBox.classList.toggle('hidden', mode !== 'photo');
    refs.branches.value = String(state.branches); refs.depth.value = String(state.depth); refs.rej.checked = !!state.rejected;
  }
  function setMode(m) { mode = m; syncControls(); (m === 'person' ? refs.person : refs.photo).focus(); closeResults(); }
  function closeResults() { refs.results.classList.add('hidden'); C.clear(refs.results); refs.photo.setAttribute('aria-expanded', 'false'); }
  function searchPhotos() {
    var q = refs.photo.value.trim(), my = ++searchToken;
    if (!q) { closeResults(); return; }
    api.explore.browse({ q: q, limit: 8 }).then(function (j) {
      if (my !== searchToken) return;
      C.clear(refs.results);
      if (!j.items.length) { refs.results.append(el('p', { class: 'help pickempty' }, 'No photograph matches.')); }
      j.items.forEach(function (it) {
        var b = el('button', { type: 'button', class: 'pickitem', 'data-id': it.id });
        b.append(X.thumb(it, 'pickimg'));
        var t = el('span', { class: 'pickt' });
        t.append(el('span', { class: 'xname' + (it.name ? '' : ' none') }, it.name || it.file), el('span', { class: 'xmeta' }, [it.name ? T.NAME_NOTE : '', it.album].filter(Boolean).join(' · ')));
        b.append(t);
        b.addEventListener('click', function () { closeResults(); refs.photo.value = ''; setRoot(it.id); });
        refs.results.append(b);
      });
      refs.results.classList.remove('hidden'); refs.photo.setAttribute('aria-expanded', 'true');
    }, function () { /* the box simply stays empty */ });
  }
  function buildShell() {
    var main = $('#main');
    C.clear(main);
    var bar = el('div', { class: 'xbar pbar', role: 'group', 'aria-label': 'Choose the root of the tree' });
    var tabs = el('div', { class: 'xtabs', role: 'group', 'aria-label': 'Start from' });
    var tp = el('button', { type: 'button', class: 'xtab', id: 'pt-mode-person', 'aria-pressed': 'false' }, 'A person'), th = el('button', { type: 'button', class: 'xtab', id: 'pt-mode-photo', 'aria-pressed': 'false' }, 'A photograph');
    tp.addEventListener('click', function () { setMode('person'); }); th.addEventListener('click', function () { setMode('photo'); });
    tabs.append(tp, th);
    var pBox = el('span', { class: 'pickbox', id: 'pt-person-box' }), person = el('input', { id: 'pt-person', type: 'text', maxlength: '200', 'aria-label': 'Name of the person', placeholder: 'Type a name or choose one' });
    var pb = el('span', { class: 'pickfield' }); pb.append(person); pBox.append(pb);
    var go = el('button', { type: 'button', class: 'b tb', id: 'pt-go' }, 'Show tree');
    function submitPerson() { var t = window.NameCombo.tidy(person.value); if (t) setRoot('p:' + t); }
    go.addEventListener('click', submitPerson);
    person.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); submitPerson(); } });
    pBox.append(go);
    var phBox = el('span', { class: 'pickbox hidden', id: 'pt-photo-box' }), photo = el('input', { id: 'pt-photo', type: 'search', 'aria-label': 'Search for a photograph by name, file or album', placeholder: 'Search by name, file or album', autocomplete: 'off', 'aria-expanded': 'false' });
    var results = el('div', { class: 'pickresults hidden', id: 'pt-results', role: 'group', 'aria-label': 'Matching photographs' });
    photo.addEventListener('input', function () { clearTimeout(searchTimer); searchTimer = setTimeout(searchPhotos, 250); });
    photo.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && !results.classList.contains('hidden')) { ev.stopPropagation(); closeResults(); }
      if (ev.key === 'ArrowDown') { var f = results.querySelector('.pickitem'); if (f) { ev.preventDefault(); f.focus(); } }
    });
    results.addEventListener('keydown', function (ev) {
      var items = Array.prototype.slice.call(results.querySelectorAll('.pickitem')), i = items.indexOf(document.activeElement);
      if (ev.key === 'ArrowDown' && i < items.length - 1) { ev.preventDefault(); items[i + 1].focus(); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); if (i > 0) items[i - 1].focus(); else photo.focus(); }
      else if (ev.key === 'Escape') { ev.stopPropagation(); closeResults(); photo.focus(); }
    });
    document.addEventListener('mousedown', function (ev) { if (!phBox.contains(ev.target)) closeResults(); });
    phBox.append(photo, results);
    var br = el('select', { id: 'pt-branches', 'aria-label': 'How many branches' });
    [3, 5, 8].forEach(function (n) { br.append(el('option', { value: String(n) }, n + ' branches')); });
    br.addEventListener('change', function () { state.branches = Number(br.value); pushLoad(); });
    var dp = el('select', { id: 'pt-depth', 'aria-label': 'How many levels' });
    dp.append(el('option', { value: '1' }, '1 level'), el('option', { value: '2' }, '2 levels'));
    dp.addEventListener('change', function () { state.depth = Number(dp.value) === 1 ? 1 : 2; pushLoad(); });
    var lr = el('label', { class: 'xcheck', for: 'pt-rej' }), rej = el('input', { type: 'checkbox', id: 'pt-rej' });
    rej.addEventListener('change', function () { state.rejected = rej.checked; pushLoad(); });
    lr.append(rej, document.createTextNode(' Include pairs reviewers marked different'));
    bar.append(tabs, pBox, phBox, br, dp, lr);
    var line = el('p', { class: 'gline', id: 'ptline' }, T.CLOSER_NOTE);
    var stage = el('div', { class: 'ptstage' });
    var rootline = el('p', { class: 'ptroot', id: 'pt-rootline', 'aria-live': 'polite' }, '');
    var tree = el('div', { class: 'tpane ptpane', id: 'pttree', role: 'tree', 'aria-label': 'Photographs or people that look closer, strongest first' });
    tree.addEventListener('keydown', onKey); tree.addEventListener('click', onClick);
    var msg = el('p', { class: 'gmsg ptmsg hidden', id: 'ptmsg', role: 'status' });
    stage.append(rootline, tree, msg);
    var ctl = el('div', { class: 'ctl' });
    var sum = el('span', { class: 'pos', id: 'ptsum', 'aria-live': 'polite' }, '');
    ctl.append(X.toolbar([el('a', { class: 'b ghost tb', id: 'btn-back', href: 'browse.html' }, '← Browse')], [sum], [X.keysButton()]));
    main.append(bar, line, stage, ctl);
    Object.assign(refs, { tabPerson: tp, tabPhoto: th, personBox: pBox, photoBox: phBox, person: person, photo: photo, results: results, branches: br, depth: dp, rej: rej, tree: tree, msg: msg, sum: sum, rootline: rootline });
    window.NameCombo.attach(person, { load: namesLoader, onPick: function () { submitPerson(); } });
  }
  function pushLoad() { try { history.replaceState(null, '', here()); } catch (e) { /* ignore */ } load(); }

  function shortcuts() {
    return [{ h: 'The tree', rows: [['↑ / ↓', 'Previous or next row'], ['→ / ←', 'Open or close a branch'], ['Home / End', 'First or last row'], ['Enter', 'Preview the photograph or person'], ['A letter', 'Jump to the next row that starts with it']] }];
  }
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);
  window.addEventListener('popstate', function () { state = T.parsePicture(location.search); mode = /^p:/i.test(state.root) || !state.root ? 'person' : 'photo'; load(); });

  function start() {
    buildShell(); syncControls();
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/picturetree.html')); return null; }
      ready = true; load();
      if (!state.root) refs.person.focus();
    }, function (e) { if (!(e && e.status === 401)) refs.sum.textContent = 'Could not load: ' + e.message; });
  }
  window.__ptree = { ready: function () { return ready && token > 0; }, state: function () { return state; }, data: function () { return data; }, rows: function () { return rows.map(function (r) { return r.node.key; }); }, root: setRoot };
  start();
})();
