/* Browse: photographs by name, album folder or kind; the list of names; the album folders ("family folders", context only).
 * One screen: a slim bar on top, a thumbnail grid that fills the window and scrolls inside itself, one bar at the bottom.
 * A click opens the preview popup (Open full page / See more like this); nothing leaves the page until the person chooses. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, X = window.Explore, api = window.WebApi.createApi();
  var PAGE = 90;
  var state = E.parseBrowse(location.search);
  var items = [], total = 0, loading = false, albums = [], cats = [], hasSimilar = true, token = 0, folders = null, ready = false, error = '';
  var CAT_LABEL = { identified: 'A name in the file name', unidentified: 'No name in the file name', album: 'From an album page' };
  var VIEW_LABEL = { photos: 'Photographs', people: 'Names', folders: 'Album folders' };
  var refs = {};
  C.watchOnline();

  function syncUrl() { try { history.replaceState(null, '', E.browseHref(state)); } catch (e) { /* ignore */ } }
  function here() { return E.browseHref(state); }

  // ---------------------------------------------------------------- the bar
  function buildShell() {
    var main = $('#main');
    C.clear(main);
    var bar = el('div', { class: 'xbar', role: 'search', 'aria-label': 'Find photographs' });
    var tabs = el('div', { class: 'xtabs', role: 'group', 'aria-label': 'What to list' });
    E.VIEWS.forEach(function (v) {
      var b = el('button', { type: 'button', class: 'xtab', id: 'view-' + v, 'aria-pressed': 'false' }, VIEW_LABEL[v]);
      b.addEventListener('click', function () { setView(v); });
      tabs.append(b); refs['tab_' + v] = b;
    });
    var q = el('input', { id: 'q', type: 'search', placeholder: 'Search by name, file or album', 'aria-label': 'Search by name, file name or album folder', autocomplete: 'off' });
    q.value = state.q;
    var timer = null;
    q.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(function () { state.q = q.value.trim(); reload(); }, 250); });
    q.addEventListener('keydown', function (ev) { if (ev.key === 'Escape' && q.value) { q.value = ''; state.q = ''; reload(); ev.stopPropagation(); } if (ev.key === 'ArrowDown') { var c = firstCard(); if (c) { c.focus(); ev.preventDefault(); } } });
    var fa = el('select', { id: 'f-album', 'aria-label': 'Album folder' });
    var fc = el('select', { id: 'f-cat', 'aria-label': 'Kind of photograph' });
    var lh = el('label', { class: 'xcheck', for: 'f-has' });
    var fh = el('input', { type: 'checkbox', id: 'f-has' });
    lh.append(fh, document.createTextNode(' Only with suggestions'));
    fa.addEventListener('change', function () { state.album = fa.value; reload(); });
    fc.addEventListener('change', function () { state.cat = fc.value; reload(); });
    fh.addEventListener('change', function () { state.has = fh.checked; reload(); });
    var chip = el('span', { class: 'xchip hidden', id: 'chip-person' });
    var clear = el('button', { type: 'button', class: 'b ghost tb', id: 'btn-clear' }, 'Clear');
    clear.addEventListener('click', function () { state.q = ''; state.album = ''; state.cat = ''; state.person = ''; state.has = false; syncControls(); reload(); });
    bar.append(tabs, q, fa, fc, lh, chip, clear);
    var grid = el('div', { class: 'xgrid', id: 'xgrid', role: 'group', 'aria-label': 'Photographs' });
    grid.addEventListener('scroll', function () { if (grid.scrollTop + grid.clientHeight > grid.scrollHeight - 320) loadMore(); });
    grid.addEventListener('keydown', onGridKey);
    var ctl = el('div', { class: 'ctl' });
    var count = el('span', { class: 'pos', id: 'count', 'aria-live': 'polite' }, 'Loading...');
    var more = X.tbtn('Show more', 'btn-more', function () { loadMore(true); });
    more.classList.add('hidden');
    ctl.append(X.toolbar([el('span', { class: 'xhint' }, 'Click a photograph to preview it')], [count], [more, X.keysButton()]),
               el('p', { class: 'ctlhint' }, 'Names come from file names and are provisional. Similarity numbers are the computer’s suggestions, not identities.'));
    main.append(bar, grid, ctl);
    Object.assign(refs, { q: q, fa: fa, fc: fc, fh: fh, lh: lh, chip: chip, clear: clear, grid: grid, count: count, more: more });
  }
  function fillSelect(sel, first, list, labelOf) {
    C.clear(sel);
    sel.append(el('option', { value: '' }, first));
    list.forEach(function (o) { sel.append(el('option', { value: o.name }, labelOf(o))); });
  }
  function syncControls() {
    E.VIEWS.forEach(function (v) { refs['tab_' + v].setAttribute('aria-pressed', state.view === v ? 'true' : 'false'); refs['tab_' + v].classList.toggle('on', state.view === v); });
    refs.q.value = state.q;
    refs.fa.value = state.album; refs.fc.value = state.cat; refs.fh.checked = state.has;
    var photos = state.view === 'photos';
    [refs.fa, refs.fc, refs.lh].forEach(function (x) { x.classList.toggle('hidden', !photos); });
    refs.q.placeholder = state.view === 'photos' ? 'Search by name, file or album' : state.view === 'people' ? 'Search the names' : 'Search the album folders';
    C.clear(refs.chip);
    if (state.person && photos) {
      refs.chip.classList.remove('hidden');
      var x = el('button', { type: 'button', class: 'xchipx', id: 'chip-clear', 'aria-label': 'Show every name again' }, '×');
      x.addEventListener('click', function () { state.person = ''; reload(); });
      refs.chip.append(document.createTextNode('Name: ' + state.person + ' '), x);
    } else refs.chip.classList.add('hidden');
    var any = state.q || state.album || state.cat || state.person || state.has;
    refs.clear.classList.toggle('hidden', !any);
  }
  function setView(v) {
    if (state.view === v) return;
    state.view = v; state.person = v === 'photos' ? state.person : '';
    reload();
  }

  // ---------------------------------------------------------------- the grid
  function cards() { return Array.prototype.slice.call(refs.grid.querySelectorAll('.xcard')); }
  function firstCard() { return refs.grid.querySelector('.xcard'); }
  function columns() {
    var cs = cards(); if (!cs.length) return 1;
    var top = cs[0].offsetTop, n = 0;
    for (var i = 0; i < cs.length && cs[i].offsetTop === top; i++) n++;
    return Math.max(1, n);
  }
  function rove(target) { cards().forEach(function (c) { c.setAttribute('tabindex', c === target ? '0' : '-1'); }); }
  function onGridKey(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var c = ev.target.closest && ev.target.closest('.xcard');
    if (!c) return;
    var cs = cards(), i = cs.indexOf(c), j = E.gridMove(i, ev.key, columns(), cs.length);
    if (j !== i && j >= 0) { ev.preventDefault(); cs[j].focus(); rove(cs[j]); cs[j].scrollIntoView({ block: 'nearest' }); if (j >= cs.length - 3) loadMore(); }
  }
  function addCard(node, first) {
    node.setAttribute('tabindex', first ? '0' : '-1');
    node.addEventListener('focus', function () { rove(node); });
    refs.grid.append(node);
  }
  function photoCard(it, first) {
    var c = el('button', { type: 'button', class: 'xcard', 'data-id': it.id });
    c.append(X.thumb(it, 'xthumb'));
    var t = el('span', { class: 'xlabel' });
    t.append(el('span', { class: 'xname' + (it.name ? '' : ' none') }, it.name || it.file));
    var meta = [];
    if (it.album) meta.push(it.album);
    meta.push(it.n_faces + (it.n_faces === 1 ? ' face' : ' faces'));
    if (it.has_suggestions) meta.push('suggestions');
    t.append(el('span', { class: 'xmeta' }, meta.join(' · ')));
    c.append(t);
    c.setAttribute('aria-label', (it.name ? it.name + ' (' + E.NAME_NOTE + ')' : it.file) + (it.album ? ', album folder ' + it.album : '') + ', ' + it.n_faces + ' faces');
    c.addEventListener('click', function () { c.focus(); X.openPreview(Object.assign({ kind: 'photo' }, it), { back: here(), hasSimilar: hasSimilar }); });
    addCard(c, first);
  }
  function personCard(p, first) {
    var c = el('button', { type: 'button', class: 'xcard person', 'data-key': p.key });
    c.append(X.thumb(p, 'xthumb'));
    var t = el('span', { class: 'xlabel' });
    t.append(el('span', { class: 'xname' }, p.name), el('span', { class: 'xmeta' }, p.count + (p.count === 1 ? ' photograph' : ' photographs')));
    c.append(t);
    c.setAttribute('aria-label', p.name + ' (' + E.NAME_NOTE + '), ' + p.count + ' photographs');
    c.addEventListener('click', function () { state.view = 'photos'; state.person = p.key; state.q = ''; reload(); });
    addCard(c, first);
  }
  function folderCard(f, first) {
    var c = el('button', { type: 'button', class: 'xcard folder', 'data-album': f.name });
    c.append(X.thumb(f, 'xthumb'));
    var t = el('span', { class: 'xlabel' });
    t.append(el('span', { class: 'xname' }, f.name), el('span', { class: 'xmeta' }, f.count + ' photographs · ' + f.n_people + (f.n_people === 1 ? ' name' : ' names')));
    c.append(t);
    c.addEventListener('click', function () { c.focus(); openFolder(f); });
    addCard(c, first);
  }
  function openFolder(f) {
    if (!window.AppNav) return;
    window.AppNav.openDialog('fo-title', function (box) {
      box.classList.add('preview');
      box.append(el('h2', { id: 'fo-title' }, 'Album folder: ' + f.name));
      box.append(el('p', { class: 'pvnote' }, f.count + ' photographs. ' + E.FOLDER_NOTE));
      var list = el('ul', { class: 'folderpeople', id: 'fo-people' });
      if (!f.people.length) list.append(el('li', 0, 'None of the photographs in this folder has a name in its file name.'));
      f.people.forEach(function (p) {
        var li = el('li'), a = el('a', { href: E.browseHref({ view: 'photos', person: p.key }) }, p.name);
        li.append(a, el('span', { class: 'xmeta' }, ' ' + p.count + (p.count === 1 ? ' photograph' : ' photographs') + ' · ' + E.NAME_NOTE));
        list.append(li);
      });
      box.append(el('p', { class: 'lbl' }, 'Names that appear in this folder' + (f.people_truncated ? ' (the first 60)' : '')), list);
      var row = el('div', { class: 'row pvbuttons' });
      row.append(el('a', { class: 'b primary', id: 'fo-show', href: E.browseHref({ view: 'photos', album: f.name }) }, 'Show the photographs'));
      row.append(el('a', { class: 'b', id: 'fo-graph', href: E.graphHref('a:' + f.name) }, 'Show in the graph'));
      var close = el('button', { type: 'button', class: 'b ghost', id: 'fo-close' }, 'Close');
      close.addEventListener('click', function () { window.AppNav.closeDialog(); });
      row.append(close);
      box.append(row);
    });
  }

  // ---------------------------------------------------------------- loading
  function setCount() {
    var n = items.length, t;
    if (error) t = error;
    else if (loading && !n) t = 'Loading...';
    else if (state.view === 'folders') t = total + (total === 1 ? ' album folder' : ' album folders');
    else {
      var noun = state.view === 'people' ? (total === 1 ? ' name' : ' names') : (total === 1 ? ' photograph' : ' photographs');
      t = n < total ? 'Showing ' + n + ' of ' + total + noun : total + noun;
    }
    refs.count.textContent = t;
    refs.more.classList.toggle('hidden', !(n < total) || state.view === 'folders');
  }
  function fetchPage(offset) {
    var q = E.browseQuery(state, offset, PAGE);
    if (state.view === 'people') return api.explore.people({ q: state.q, offset: offset, limit: PAGE });
    return api.explore.browse(q);
  }
  function reload() {
    syncControls(); syncUrl();
    var my = ++token;
    items = []; total = 0; error = ''; C.clear(refs.grid); refs.grid.scrollTop = 0;
    if (state.view === 'folders') { loadFolders(my); return; }
    loading = true; setCount();
    fetchPage(0).then(function (j) {
      if (my !== token) return;
      loading = false; total = j.total; items = j.items;
      if (state.view === 'photos') { hasSimilar = j.has_similar !== false; if (!albums.length && j.albums) { albums = j.albums; cats = j.cats || []; fillFilters(); } }
      draw(); fitMore();
    }, function (e) { if (my !== token) return; loading = false; error = 'Could not load: ' + e.message; setCount(); });
  }
  function loadFolders(my) {
    loading = true; setCount();
    var go = function (j) {
      if (my !== token) return;
      loading = false; folders = j.items; folders.note = j.note;
      var toks = state.q.toLowerCase().split(/\s+/).filter(Boolean);
      items = folders.filter(function (f) { return toks.every(function (t) { return f.name.toLowerCase().indexOf(t) >= 0 || f.people.some(function (p) { return p.name.toLowerCase().indexOf(t) >= 0; }); }); });
      total = items.length;
      draw();
    };
    if (folders) go({ items: folders, note: folders.note }); else api.explore.albums().then(go, function (e) { if (my === token) { loading = false; error = 'Could not load: ' + e.message; setCount(); } });
  }
  function draw() {
    C.clear(refs.grid);
    if (!items.length) {
      refs.grid.append(el('p', { class: 'xempty' }, state.view === 'folders' ? 'No album folder matches.' : 'Nothing matches. Try fewer words, or press Clear.'));
      setCount(); return;
    }
    if (state.view === 'folders') refs.grid.append(el('p', { class: 'xcontext', role: 'note' }, E.FOLDER_NOTE));
    items.forEach(function (it, i) { (state.view === 'people' ? personCard : state.view === 'folders' ? folderCard : photoCard)(it, i === 0); });
    setCount();
  }
  function loadMore(focusNew) {
    if (loading || items.length >= total || state.view === 'folders') return;
    loading = true;
    var my = token, start = items.length;
    fetchPage(start).then(function (j) {
      if (my !== token) return;
      loading = false; total = j.total;
      j.items.forEach(function (it) { items.push(it); (state.view === 'people' ? personCard : photoCard)(it, false); });
      setCount();
      if (focusNew) { var cs = cards(); if (cs[start]) { cs[start].focus(); cs[start].scrollIntoView({ block: 'nearest' }); } }
      fitMore();
    }, function (e) { loading = false; error = 'Could not load more: ' + e.message; setCount(); });
  }
  // a very tall window can show every card without scrolling: then more must be fetched without a scroll event
  function fitMore() { if (refs.grid.scrollHeight <= refs.grid.clientHeight + 8 && items.length < total) setTimeout(loadMore, 0); }
  function fillFilters() {
    fillSelect(refs.fa, 'All album folders', albums, function (a) { return a.name + ' (' + a.count + ')'; });
    fillSelect(refs.fc, 'All kinds', cats, function (c) { return (CAT_LABEL[c.name] || c.name) + ' (' + c.count + ')'; });
    refs.fa.value = state.album; refs.fc.value = state.cat;
  }

  // ---------------------------------------------------------------- keys
  function shortcuts() {
    return [{ h: 'Browse', rows: [['/', 'Jump to the search box'], ['← ↑ → ↓', 'Move between photographs'], ['Enter', 'Preview the photograph'], ['Esc', 'Close the preview']] }];
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== '/' || ev.ctrlKey || ev.metaKey || ev.altKey || document.querySelector('.overlay')) return;
    var tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    ev.preventDefault(); if (refs.q) refs.q.focus();
  });
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);

  function start() {
    buildShell(); syncControls();
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/browse.html')); return; }
      ready = true; reload();
    }, function (e) { if (!(e && e.status === 401)) { error = 'Could not load: ' + e.message; setCount(); } });
  }
  window.__browse = { state: function () { return state; }, items: function () { return items; }, total: function () { return total; }, ready: function () { return ready && !loading; } };
  start();
})();
