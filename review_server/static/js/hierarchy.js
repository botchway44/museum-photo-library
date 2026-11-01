/* Hierarchy page: Collection > album folder > person (by file name) > photograph > face, as a collapsible tree on the left and a preview on the right.
 * Children are fetched one level at a time (GET /api/hierarchy); every level shows counts. The tree follows the WAI-ARIA tree pattern (one tab stop,
 * arrow keys, Home/End, type a letter). Enter opens the preview as a popup, which has "Open full page" like everywhere else. Names are provisional
 * (from file names); folders and names are context only. Where the tree was left is remembered for this tab (sessionStorage) so Back from a photograph
 * returns to the same place. Text only through textContent (common.js). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, T = window.TreeLogic, X = window.Explore, api = window.WebApi.createApi();
  var STORE = 'museum-hierarchy-v1', BACK = 'hierarchy.html';
  var rootNode = null, byKey = {}, openOrder = [], selKey = '', focusKey = '', rows = [], ready = false, error = '', typed = '', typedTimer = 0, panelTimer = 0, token = 0;
  var refs = {};
  C.watchOnline();

  // ---------------------------------------------------------------- nodes
  // a node IS its server data plus tree state (so TreeLogic reads kind, counts and children straight from it); node.data points at itself
  function wrap(data, parent) {
    var n = data;
    n.data = n; n.parent = parent || null; n.children = null; n.open = false; n.loading = false; n.total = 0;
    byKey[n.key] = n;
    return n;
  }
  function isOpen(n) { return !!n.open; }
  function expandableNode(n) { return n.kind === 'more' ? false : T.expandable(n); }
  function remember() {
    try { sessionStorage.setItem(STORE, JSON.stringify({ open: openOrder.filter(function (k) { return byKey[k] && byKey[k].open; }), sel: selKey })); } catch (e) { /* private mode */ }
  }
  function recalled() { try { var j = JSON.parse(sessionStorage.getItem(STORE) || 'null'); return j && typeof j === 'object' ? j : null; } catch (e) { return null; } }

  function loadChildren(n, more) {
    if (n.loading) return Promise.resolve();
    n.loading = true;
    var my = token, q = Object.assign({}, n.data.query || { level: 'root' }, { offset: more ? n.children.length : 0, limit: 200 });
    return api.tree.hierarchy(q).then(function (j) {
      n.loading = false;
      if (my !== token) return;
      if (n.data.kind === 'root') Object.assign(n.data, j.node);
      n.total = j.total;
      var kids = j.children.map(function (c) { return wrap(c, n); });
      n.children = more ? n.children.concat(kids) : kids;
    }, function (e) {
      n.loading = false;
      if (e && e.status === 404) { C.setMsg('That part of the collection is not available any more.', true); n.children = n.children || []; return; }
      if (e && e.status === 401) return;
      C.setMsg('Could not load: ' + (e && e.message ? e.message : 'unknown error'), true);
    });
  }
  function setOpen(n, open) {
    if (!expandableNode(n)) return Promise.resolve();
    if (open && n.children === null) {
      n.open = true; render();
      return loadChildren(n).then(function () { if (openOrder.indexOf(n.key) < 0) openOrder.push(n.key); remember(); render(); });
    }
    n.open = open;
    if (open && openOrder.indexOf(n.key) < 0) openOrder.push(n.key);
    remember(); render();
    return Promise.resolve();
  }

  // ---------------------------------------------------------------- the tree
  function visibleRows() {
    var list = T.flatten([rootNode], function (n) { return n.open; });
    var out = [];
    list.forEach(function (r) {
      out.push(r);
      var n = r.node;
      if (n.open && n.children && n.total > n.children.length) {
        var more = { kind: 'more', key: 'more:' + n.key, label: 'Show ' + Math.min(200, n.total - n.children.length) + ' more of ' + (n.total - n.children.length) + ' …', parent: n, children: null, open: false, more: true, leaf: true };
        more.data = more;
        out.push({ node: more, level: r.level + 1, parent: n, pos: r.size + 1, size: r.size + 1 });
      }
    });
    return out;
  }
  function rowEl(r, tabKey) {
    var n = r.node, d = n.data;
    var row = el('div', { class: 'trow lv' + Math.min(r.level, 6) + ' k-' + d.kind + (n.key === selKey ? ' sel' : ''), role: 'treeitem', 'data-key': n.key, 'aria-level': String(r.level),
                          'aria-selected': n.key === selKey ? 'true' : 'false', tabindex: n.key === tabKey ? '0' : '-1' });
    if (n.more) {
      row.append(el('span', { class: 'twisty' }), el('span', { class: 'tlabel more' }, d.label));
      row.setAttribute('aria-label', d.label);
      return row;
    }
    row.setAttribute('aria-posinset', String(r.pos)); row.setAttribute('aria-setsize', String(r.size));
    var tw = el('span', { class: 'twisty', 'aria-hidden': 'true' });
    if (expandableNode(n)) { row.setAttribute('aria-expanded', n.open ? 'true' : 'false'); tw.textContent = n.open ? '▾' : '▸'; tw.classList.add('on'); }
    row.append(tw);
    if (d.thumb && d.kind !== 'face' && d.kind !== 'root') row.append(X.thumb(d, 'tthumb'));
    else if (d.kind === 'face') row.append(el('span', { class: 'tface', 'aria-hidden': 'true' }, String(d.index)));
    var lab = el('span', { class: 'tlabel' + (d.kind === 'unnamed' || (d.kind === 'photo' && !d.name) ? ' none' : '') }, T.labelOf(d));
    row.append(lab);
    var c = d.kind === 'face' ? (d.n_similar ? d.n_similar + ' similar' : '') : T.countsText(d);
    if (c) row.append(el('span', { class: 'tcount' }, c));
    if (n.loading) row.append(el('span', { class: 'tcount' }, 'Loading...'));
    row.setAttribute('aria-label', T.rowLabel(d));
    return row;
  }
  function render() {
    var had = refs.tree.contains(document.activeElement) || !!refs.refocus;
    rows = visibleRows();
    var tabKey = focusKey && rows.some(function (r) { return r.node.key === focusKey; }) ? focusKey : (selKey && rows.some(function (r) { return r.node.key === selKey; }) ? selKey : rows[0] && rows[0].node.key);
    C.clear(refs.tree);
    rows.forEach(function (r) { refs.tree.append(rowEl(r, tabKey)); });
    refs.count.textContent = T.countsText(rootNode.data);
    if (had && tabKey) { var f = rowByKey(tabKey); if (f) f.focus(); }
    refs.refocus = '';
  }
  function rowByKey(k) { return refs.tree.querySelector('[data-key="' + String(k).replace(/["\\]/g, '\\$&') + '"]'); }
  function indexOf(key) { for (var i = 0; i < rows.length; i++) if (rows[i].node.key === key) return i; return -1; }
  function focusRow(i) {
    var r = rows[i]; if (!r) return;
    focusKey = r.node.key;
    Array.prototype.forEach.call(refs.tree.children, function (e) { e.setAttribute('tabindex', e.getAttribute('data-key') === focusKey ? '0' : '-1'); });
    var e = rowByKey(focusKey); if (e) { e.focus(); e.scrollIntoView({ block: 'nearest' }); }
    if (!r.node.more) select(r.node, true);
  }
  function select(n, soft) {
    if (n.more) return;
    selKey = n.key; focusKey = n.key;
    Array.prototype.forEach.call(refs.tree.children, function (e) { var on = e.getAttribute('data-key') === selKey; e.classList.toggle('sel', on); e.setAttribute('aria-selected', on ? 'true' : 'false'); });
    refs.path.textContent = pathText(n);
    clearTimeout(panelTimer);
    panelTimer = setTimeout(function () { drawPanel(n); }, soft ? 90 : 0);
    remember();
  }
  function pathText(n) {
    var p = [], x = n;
    while (x) { p.unshift(x.data.kind === 'root' ? 'Collection' : T.shortLabel(T.labelOf(x.data), 28)); x = x.parent; }
    return p.join(' › ');
  }
  function activate(n) {
    if (n.more) {
      var p = n.parent, first = p.children.length;
      loadChildren(p, true).then(function () { if (p.children[first]) focusKey = p.children[first].key; refs.refocus = 'x'; render(); });
      return;
    }
    select(n); preview(n);
  }
  function onKey(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var row = ev.target.closest && ev.target.closest('.trow');
    if (!row) return;
    var i = indexOf(row.getAttribute('data-key'));
    if (i < 0) return;
    var act = T.keyNav(rows, i, ev.key, isOpen);
    if (act) {
      ev.preventDefault();
      var n = rows[i].node;
      if (act.type === 'focus') focusRow(act.index);
      else if (act.type === 'expand') { focusKey = n.key; setOpen(n, true); }
      else if (act.type === 'collapse') { focusKey = n.key; setOpen(n, false); }
      else if (act.type === 'activate') activate(n);
      return;
    }
    if (ev.key.length === 1 && ev.key !== ' ' && /\S/.test(ev.key)) {      // type a letter: the next row that starts with it
      typed += ev.key.toLowerCase(); clearTimeout(typedTimer); typedTimer = setTimeout(function () { typed = ''; }, 650);
      var j = T.typeahead(rows, i, typed);
      if (j >= 0) { ev.preventDefault(); focusRow(j); }
    }
  }
  function onClick(ev) {
    var row = ev.target.closest && ev.target.closest('.trow');
    if (!row) return;
    var k = row.getAttribute('data-key'), n = byKey[k] || (k.indexOf('more:') === 0 ? { more: true, parent: byKey[k.slice(5)], key: k } : null);
    if (!n) return;
    if (n.more) { activate(n); return; }
    var tw = ev.target.closest('.twisty.on');
    focusKey = n.key; row.focus();
    select(n);
    if (tw) setOpen(n, !n.open);
  }
  function onDbl(ev) {
    var row = ev.target.closest && ev.target.closest('.trow'); if (!row) return;
    var n = byKey[row.getAttribute('data-key')];
    if (n && expandableNode(n)) setOpen(n, !n.open);
  }

  // ---------------------------------------------------------------- the preview panel (and the same content in a popup)
  function photoSpec(d) { return { kind: 'photo', id: d.kind === 'face' ? d.image : d.id, name: d.name || '', file: d.file || '', album: d.album || '', thumb: d.thumb }; }
  function photoOfFace(n) { return n.parent && n.parent.data.kind === 'photo' ? n.parent.data : null; }
  function openPhotoPopup(spec) { X.openPreview(spec, { href: E.photoHref(spec.id, BACK), back: BACK, hasSimilar: true }); }

  function actions(n, inDialog) {
    var d = n.data, row = el('div', { class: 'row pvbuttons hpbuttons' });
    var near = function (b) { return b; };
    if (d.kind === 'photo' || d.kind === 'face') {
      var spec = photoSpec(d.kind === 'face' ? photoOfFace(n) || d : d);
      row.append(X.link('Open full page', E.photoHref(spec.id, BACK), 'primary', inDialog ? 'hd-open' : 'hp-open'));
      if (!inDialog) row.append(near(X.btn('Preview in a window', 'hp-preview', '', function () { preview(n); })));
      row.append(X.link('Picture tree from here', T.pictureHref(spec.id), '', inDialog ? 'hd-tree' : 'hp-tree'));
    } else if (d.kind === 'person' || d.kind === 'unnamed' || d.kind === 'folder' || d.kind === 'nofolder') {
      var q = { view: 'photos' };
      if (d.album) q.album = d.album;
      if (d.kind === 'person') q.person = d.person;
      if (d.kind !== 'unnamed' || d.album) row.append(X.link('Show in Browse', E.browseHref(q), 'primary', inDialog ? 'hd-browse' : 'hp-browse'));
      if (!inDialog) row.append(X.btn('Preview in a window', 'hp-preview', '', function () { preview(n); }));
      if (d.kind === 'person') {
        row.append(X.link('Picture tree from here', T.pictureHref('p:' + d.person), '', inDialog ? 'hd-tree' : 'hp-tree'));
        row.append(X.link('Family tree', T.familyHref(d.label), '', inDialog ? 'hd-family' : 'hp-family'));
        if (window.RelForm) row.append(X.btn('Propose a relationship', inDialog ? 'hd-rel' : 'hp-rel', '', function () { if (inDialog) window.AppNav.closeDialog(); window.RelForm.open({ a: d.label }); }));
      }
    }
    return row;
  }
  function detail(n, box, inDialog) {
    var d = n.data;
    var head = el('h2', { class: 'hptitle', id: inDialog ? 'pv-title' : 'hp-title' }, d.kind === 'root' ? 'The whole collection' : T.labelOf(d));
    box.append(el('p', { class: 'hpkind' }, T.kindWord(d)), head);
    if (d.name_note && d.kind !== 'photo') box.append(el('p', { class: 'pvnote' }, T.NAME_NOTE));
    if (d.kind === 'photo') box.append(el('p', { class: 'pvnote' }, d.name ? T.NAME_NOTE + ': ' + d.name : 'The file name does not give a name for this photograph.'));
    var c = d.kind === 'face' ? (d.n_similar ? 'The computer found ' + d.n_similar + ' similar face' + (d.n_similar === 1 ? '' : 's') + ' in other photographs.' : 'No similar faces were found for this face.') : T.countsText(d);
    if (c) box.append(el('p', { class: 'hpcounts', id: 'hp-counts' }, c));
    if (d.kind === 'photo' || d.kind === 'face') {
      var ph = d.kind === 'face' ? photoOfFace(n) : d;
      if (ph && ph.file) box.append(el('p', { class: 'pvfile' }, 'File: ' + ph.file));
      if (ph) box.append(el('p', { class: 'pvalbum' }, ph.album ? 'Album folder: ' + ph.album : 'No album folder.'));
      var pic = el('div', { class: 'hpic' }), wrapEl = el('div', { class: 'hpicwrap' });
      wrapEl.append(X.thumb(d, 'hpimg'));
      if (d.kind === 'face' && d.box) {
        var b = el('div', { class: 'fbox', 'aria-hidden': 'true' });
        b.style.left = d.box.x + '%'; b.style.top = d.box.y + '%'; b.style.width = d.box.w + '%'; b.style.height = d.box.h + '%';
        wrapEl.append(b);
      }
      pic.append(wrapEl);
      box.append(pic);
    } else if (d.kind === 'root') {
      box.append(el('p', { class: 'help' }, 'Open an album folder to see the names in it, a name to see its photographs, a photograph to see its faces. ' + T.HIER_NOTE));
    } else if (d.sample && d.sample.length) {
      var grid = el('div', { class: 'pvgrid hpgrid', id: 'hp-grid' });
      d.sample.forEach(function (s) {
        var b = el('button', { type: 'button', class: 'pvmini linkcard', title: 'Preview the photograph' });
        b.append(X.thumb(s, 'pvminiimg'), el('span', { class: 'pvmininame' }, s.name || s.file));
        b.addEventListener('click', function () { openPhotoPopup(Object.assign({ kind: 'photo' }, s)); });
        grid.append(b);
      });
      box.append(grid);
      var total = d.count_photos || d.sample.length;
      if (total > d.sample.length) box.append(el('p', { class: 'help' }, 'Showing ' + d.sample.length + ' of ' + total + ' photographs. Open the node in the tree to see all of them.'));
    }
    if (d.kind === 'person' && d.album === '') box.append(el('p', { class: 'help' }, 'These photographs are not in an album folder.'));
    if (d.kind === 'folder' || d.kind === 'nofolder') box.append(el('p', { class: 'help' }, E.FOLDER_NOTE));
    if (d.kind === 'person') box.append(el('p', { class: 'help' }, 'One name from file names can be written in several ways, so the same real person may appear more than once.'));
    box.append(actions(n, inDialog));
  }
  function drawPanel(n) {
    if (!refs.panel) return;
    C.clear(refs.panel);
    detail(n, refs.panel, false);
  }
  function preview(n) {
    var d = n.data;
    if (d.kind === 'photo') { openPhotoPopup(photoSpec(d)); return; }
    if (d.kind === 'face') { var ph = photoOfFace(n); if (ph) openPhotoPopup(photoSpec(ph)); return; }
    if (!window.AppNav) return;
    window.AppNav.openDialog('pv-title', function (box) {
      box.classList.add('preview');
      detail(n, box, true);
      var close = el('button', { type: 'button', class: 'b ghost', id: 'hd-close' }, 'Close');
      close.addEventListener('click', function () { window.AppNav.closeDialog(); });
      box.querySelector('.hpbuttons').append(close);
    });
  }

  // ---------------------------------------------------------------- shell, start
  function buildShell() {
    var main = $('#main');
    C.clear(main);
    var bar = el('div', { class: 'xbar hbar', role: 'group', 'aria-label': 'The collection hierarchy' });
    bar.append(el('b', { class: 'hbtitle' }, 'Collection hierarchy'), el('span', { class: 'hbcount', id: 'hcount', 'aria-live': 'polite' }, 'Loading...'));
    var line = el('p', { class: 'gline', id: 'hline' }, T.HIER_NOTE);
    var stage = el('div', { class: 'stage hstage' });
    var tree = el('div', { class: 'tpane', id: 'htree', role: 'tree', 'aria-label': 'Collection, album folders, people, photographs and faces' });
    tree.addEventListener('keydown', onKey); tree.addEventListener('click', onClick); tree.addEventListener('dblclick', onDbl);
    var panel = el('aside', { class: 'side wide hpanel', id: 'hpanel', 'aria-label': 'Preview of the selected item', 'aria-live': 'polite' });
    stage.append(tree, panel);
    var ctl = el('div', { class: 'ctl' });
    var collapse = X.tbtn('Collapse all', 'btn-collapse', function () { collapseAll(); });
    var back = el('a', { class: 'b ghost tb', id: 'btn-back', href: 'browse.html' }, '← Browse');
    var path = el('span', { class: 'pos', id: 'hpath' }, '');
    ctl.append(X.toolbar([back, collapse], [path], [X.keysButton()]));
    main.append(bar, line, stage, ctl);
    Object.assign(refs, { tree: tree, panel: panel, count: $('#hcount'), path: path });
  }
  function collapseAll() {
    Object.keys(byKey).forEach(function (k) { if (byKey[k] !== rootNode) byKey[k].open = false; });
    rootNode.open = true; openOrder = ['root'];
    selKey = 'root'; focusKey = 'root';
    remember(); render(); select(rootNode);
    var r = rowByKey('root'); if (r) r.focus();
  }
  function shortcuts() {
    return [{ h: 'The tree', rows: [['↑ / ↓', 'Previous or next item'], ['→', 'Open the item, then move into it'], ['←', 'Close the item, then move to its parent'], ['Home / End', 'First or last item'],
                                      ['Enter', 'Preview the item in a window'], ['A letter', 'Jump to the next item that starts with it']] }];
  }
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);

  function restore() {
    var mem = recalled(), seq = Promise.resolve();
    ((mem && mem.open) || []).forEach(function (k) {
      if (k === 'root') return;
      seq = seq.then(function () { var n = byKey[k]; if (n && expandableNode(n) && n.children === null) { n.open = true; if (openOrder.indexOf(k) < 0) openOrder.push(k); return loadChildren(n); } if (n) { n.open = true; if (openOrder.indexOf(k) < 0) openOrder.push(k); } });
    });
    return seq.then(function () {
      render();
      var n = mem && mem.sel && byKey[mem.sel] ? byKey[mem.sel] : rootNode;
      select(n);
      var r = rowByKey(n.key); if (r) r.scrollIntoView({ block: 'center' });
    });
  }
  function start() {
    buildShell();
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/hierarchy.html')); return null; }
      rootNode = wrap({ kind: 'root', key: 'root', label: 'Collection', query: { level: 'root' }, count_folders: 0, count_people: 0, count_photos: 0, count_faces: 0 });
      rootNode.open = true; openOrder = ['root'];
      return loadChildren(rootNode).then(function () { render(); return restore(); });
    }).then(function () { ready = true; }, function (e) { if (!(e && e.status === 401)) { refs.count.textContent = 'Could not load: ' + (e && e.message ? e.message : 'unknown error'); } });
  }
  window.__hier = { ready: function () { return ready; }, rows: function () { return rows.map(function (r) { return r.node.key; }); }, selected: function () { return selKey; }, root: function () { return rootNode && rootNode.data; } };
  start();
})();
