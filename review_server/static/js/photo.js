/* Photo page: one photograph with its face boxes on the left; on the right its name (marked provisional), one face at a time with the
 * photographs it looks like (a small picture, the name and "looks similar (0.24)" on each card). Nothing scrolls: the face stepper replaces a long list.
 * A card opens the preview popup; "Flag / comment" and "More like this" are popups too. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, X = window.Explore, L = window.AppLogic, api = window.WebApi.createApi();
  var qs = new URLSearchParams(location.search);
  var id = (qs.get('id') || '').slice(0, 100), back = E.safeBack(qs.get('back'));
  var ph = null, face = 0, fits = [], wrapEl = null, ready = false, error = '', msgTimer = null;
  C.watchOnline();

  function faces() { return ph ? ph.faces : []; }
  function curFace() { return faces()[face] || null; }

  // ---------------------------------------------------------------- the picture, sized to the room it has
  function layout() {
    fits.forEach(function (f) {
      if (!f.box.isConnected) return;
      var d = L.fitInside(f.box.clientWidth, f.box.clientHeight, f.aspect);
      f.target.style.width = d.w + 'px'; f.target.style.height = d.h + 'px';
    });
  }
  function pictureCell() {
    var cell = el('div', { class: 'cell' }), pb = el('div', { class: 'pbox' });
    var w = el('div', { class: 'wrap' }), inner = el('div', { class: 'zoominner' });
    var img = el('img', { src: ph.thumb, alt: 'The photograph' + (ph.name ? ' named ' + ph.name : '') });
    img.addEventListener('error', function () { img.alt = '(photograph not available)'; });
    inner.append(img);
    w.append(inner);
    if (window.Viewer) window.Viewer.attach(w, inner, { label: 'photograph' });
    faces().forEach(function (f, k) {
      var b = el('div', { class: 'box pick' + (k === face ? ' hl' : ''), role: 'button', tabindex: '0', 'aria-label': 'Face ' + (k + 1) + (k === face ? ' (selected)' : ''), 'aria-pressed': k === face ? 'true' : 'false', 'data-face': f.id });
      b.style.left = f.x + '%'; b.style.top = f.y + '%'; b.style.width = f.w + '%'; b.style.height = f.h + '%';
      b.append(el('span', 0, String(k + 1)));
      b.addEventListener('click', function (ev) { ev.stopPropagation(); selectFace(k, true); });
      b.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); selectFace(k, true); } });
      inner.append(b);
    });
    pb.append(w);
    cell.append(pb);
    fits.push({ box: pb, target: w, aspect: ph.w && ph.h ? ph.w / ph.h : 4 / 3 });
    wrapEl = w;
    return cell;
  }

  // ---------------------------------------------------------------- the right column
  function openCard(s) {
    var spec = Object.assign({ kind: 'photo' }, s.image, { score: s.score });
    X.openPreview(spec, { back: location.pathname.replace(/^.*\//, '') + location.search, hasSimilar: ph.has_similar });
  }
  function suggestionCard(s) {
    var c = el('button', { type: 'button', class: 'sugcard', 'data-id': s.image.id });
    c.append(X.thumb(s.image, 'sugimg'));
    var t = el('span', { class: 'sugtext' });
    t.append(el('span', { class: 'xname' + (s.person ? '' : ' none') }, s.person || E.displayName(s.image)), X.scoreLine(s.score));
    var sub = [];
    if (s.image.album) sub.push(s.image.album);
    t.append(el('span', { class: 'xmeta' }, sub.join(' · ') || 'from another photograph'));
    c.append(t);
    c.setAttribute('aria-label', (s.person || E.displayName(s.image)) + ', ' + E.scoreText(s.score) + '. Preview the matching photograph.');
    c.addEventListener('click', function () { c.focus(); openCard(s); });
    return c;
  }
  function side() {
    var a = el('aside', { class: 'side wide photoside', 'aria-label': 'About this photograph' });
    a.append(el('h2', { class: 'ptitle', id: 'ptitle' }, ph.name || ph.file));
    if (ph.name) a.append(el('p', { class: 'pnote', id: 'pnote' }, E.NAME_NOTE + ': ' + ph.name));
    else a.append(el('p', { class: 'pnote', id: 'pnote' }, 'The file name does not give a name for this photograph.'));
    a.append(el('p', { class: 'pmeta' }, [ph.file, ph.album ? 'Album folder: ' + ph.album : 'No album folder'].join(' · ')));
    var n = faces().length;
    if (!n) { a.append(el('p', { class: 'pnone' }, 'No faces were detected in this photograph, so there is nothing to compare.')); return a; }
    var step = el('div', { class: 'facestep', role: 'group', 'aria-label': 'Choose a face' });
    var prev = el('button', { type: 'button', class: 'b ghost tb', id: 'face-prev', 'aria-label': 'Previous face' }, '‹'), next = el('button', { type: 'button', class: 'b ghost tb', id: 'face-next', 'aria-label': 'Next face' }, '›');
    prev.addEventListener('click', function () { selectFace(E.faceStep(face, -1, n)); });
    next.addEventListener('click', function () { selectFace(E.faceStep(face, 1, n)); });
    prev.disabled = next.disabled = n < 2;
    step.append(prev, el('span', { class: 'facelabel', id: 'face-label', 'aria-live': 'polite' }, 'Face ' + (face + 1) + ' of ' + n), next);
    a.append(step);
    var f = curFace(), sugs = f.suggestions || [];
    a.append(el('h3', { class: 'sugtitle' }, sugs.length ? 'This face looks like' : 'No suggestions for this face'));
    if (sugs.length) {
      var g = el('div', { class: 'sugcards', id: 'sugcards' });
      sugs.slice(0, 6).forEach(function (s) { g.append(suggestionCard(s)); });
      a.append(g);
      a.append(el('p', { class: 'help sughelp' }, 'Suggestions only. ' + E.SIMILARITY_HELP));
    } else a.append(el('p', { class: 'help' }, 'The computer found no other photograph with a face that looks close enough to suggest a name. “More like this” may still show similar faces.'));
    return a;
  }

  // ---------------------------------------------------------------- the control bar (same bar as the task pages)
  function controlBar() {
    var ctl = el('div', { class: 'ctl' }), row = el('div', { class: 'row answers', role: 'group', 'aria-label': 'What to do with this photograph', 'data-n': '3' });
    var sim = X.btn('More like this', 'btn-similar', 'primary', function () { sim.focus(); X.openSimilar(Object.assign({ kind: 'photo' }, ph), { back: here(), hasSimilar: true }); });
    if (!ph.has_similar || !ph.n_similar) { sim.disabled = true; sim.setAttribute('title', ph.has_similar ? 'No similar photographs were found for this one' : 'This package has no “looks like” links'); }
    var flag = X.btn(ph.mine && ph.mine.flag ? 'Flag / comment (flagged)' : (ph.mine ? 'Flag / comment (noted)' : 'Flag / comment'), 'btn-flag-open', '', function () { flag.focus(); openFlag(); });
    var graph = X.link('Show in the graph', E.graphHref(ph.id), '', 'btn-graph');
    row.append(sim, flag, graph);
    var posText = (ph.mine && (ph.mine.comment || ph.mine.flag)) ? 'You have written a note on this photograph' : 'No note on this photograph yet';
    var pos = el('span', { class: 'pos', id: 'pos' }, posText);
    var backLink = el('a', { class: 'b ghost tb', id: 'btn-back', href: back }, '← Back');
    ctl.append(row, X.toolbar([backLink], [pos], [X.keysButton()]));
    return ctl;
  }
  function here() { return location.pathname.replace(/^.*\//, '') + location.search; }
  function openFlag() {
    X.openFlag(ph, { onSaved: function (mine, text) { setMsg(text); render(); } });
  }
  function setMsg(t) { C.setMsg(t); clearTimeout(msgTimer); msgTimer = setTimeout(function () { C.setMsg(''); }, 4000); }

  // ---------------------------------------------------------------- rendering
  var refocusBox = false;
  function selectFace(k, fromBox) { face = k; refocusBox = !!fromBox; render(); }
  function render() {
    var main = $('#main');
    var keep = document.activeElement && document.activeElement.id;
    C.clear(main); fits = [];
    if (error) { main.append(el('p', { class: 'err', role: 'alert' }, error), el('a', { class: 'b', href: back }, 'Back to Browse')); return; }
    if (!ph) { main.append(el('p', { class: 'loading' }, 'Loading...')); return; }
    var st = el('div', { class: 'stage single' });
    st.append(pictureCell(), side());
    main.append(st, controlBar());
    document.title = (ph.name || ph.file) + ' - Museum photo review';
    layout();
    if (refocusBox) { var sel = document.querySelector('.box[data-face="' + (curFace() ? curFace().id : '') + '"]'); if (sel) sel.focus(); refocusBox = false; }
    else if (keep && /^(face-prev|face-next)$/.test(keep) && $('#' + keep) && !$('#' + keep).disabled) $('#' + keep).focus();
  }

  function shortcuts() {
    return [{ h: 'This photograph', rows: [['[ / ]', 'Previous or next face'], ['M', 'More like this'], ['F', 'Flag or comment'], ['Esc', 'Close a popup']] },
            { h: 'The picture', rows: [['+ / -', 'Zoom in or out'], ['0', 'Show the whole picture again'], ['Ctrl / Cmd + scroll', 'Zoom at the pointer'], ['Drag', 'Move a zoomed picture']] }];
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey || document.querySelector('.overlay') || !ph) return;
    var tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    var k = ev.key, n = faces().length;
    if (k === '[' && n > 1) { selectFace(E.faceStep(face, -1, n)); ev.preventDefault(); }
    else if (k === ']' && n > 1) { selectFace(E.faceStep(face, 1, n)); ev.preventDefault(); }
    else if ((k === 'm' || k === 'M') && $('#btn-similar') && !$('#btn-similar').disabled) { $('#btn-similar').click(); ev.preventDefault(); }
    else if (k === 'f' || k === 'F') { var b = $('#btn-flag-open'); if (b) { b.click(); ev.preventDefault(); } }
  });
  window.addEventListener('resize', layout);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(layout).observe($('#main'));
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);

  function start() {
    render();
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(id)) { error = 'No photograph was chosen.'; render(); return; }
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/photo.html?id=' + id)); return null; }
      return api.explore.photo(id);
    }).then(function (j) {
      if (!j) return;
      ph = j; ready = true; render();
    }, function (e) { if (e && e.status === 401) return; error = e && e.status === 404 ? 'That photograph is not available.' : 'Could not load the photograph: ' + (e && e.message ? e.message : 'unknown error'); render(); });
  }
  window.__photo = { photo: function () { return ph; }, face: function () { return face; }, ready: function () { return ready; } };
  start();
})();
