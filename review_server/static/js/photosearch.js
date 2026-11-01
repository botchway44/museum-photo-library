/* Find faces from a photo: a reviewer picks ONE photograph, the server looks for the faces of the collection that look closest to each face in it
 * and returns proposals ("looks closer to"), never an identity. The photograph is sent once, as the raw body of one POST; it is not stored by the
 * server and not by this page (no browser storage, no URL). The preview is drawn on a canvas from a data: URL that lives only in
 * this page; "Clear" (or leaving) drops it. The feature is off by default: while off the server answers 404 and this page says so.
 * Text only through textContent (common.js). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, P = window.PhotoSearchLogic, X = window.Explore, api = window.WebApi.createApi();
  var refs = {}, status = null, file = null, img = null, result = null, face = 1, busy = false, ready = false, token = 0;
  var PREVIEW_MAX = 900;
  C.watchOnline();

  function say(text, bad) { refs.sum.textContent = text || ''; refs.sum.classList.toggle('bad', !!bad); }

  // ---------------------------------------------------------------- the picture (canvas, nothing is kept elsewhere)
  function drawPicture() {
    var cv = refs.canvas, ctx = cv.getContext('2d');
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (!img) { cv.classList.add('hidden'); refs.hint.classList.remove('hidden'); return; }
    var sz = P.previewSize(img.naturalWidth || img.width, img.naturalHeight || img.height, PREVIEW_MAX);
    cv.width = sz.w; cv.height = sz.h;
    ctx.drawImage(img, 0, 0, sz.w, sz.h);
    cv.classList.remove('hidden'); refs.hint.classList.add('hidden');
    if (result) result.faces.forEach(function (f) {
      var r = P.boxRect(f.box, sz.w, sz.h); if (!r) return;
      var on = f.index === face, lw = Math.max(2, Math.round(Math.max(sz.w, sz.h) / (on ? 160 : 300)));
      ctx.lineWidth = lw; ctx.strokeStyle = on ? '#ffd60a' : 'rgba(255,255,255,0.85)'; ctx.strokeRect(r.x, r.y, r.w, r.h);
      var fs = Math.max(14, Math.round(sz.h / 24)); ctx.font = '700 ' + fs + 'px system-ui, sans-serif'; ctx.textBaseline = 'top';
      var tw = ctx.measureText(String(f.index)).width + 10;
      ctx.fillStyle = on ? '#ffd60a' : '#ffffff'; ctx.fillRect(r.x, r.y, tw, fs + 6);
      ctx.fillStyle = '#000'; ctx.fillText(String(f.index), r.x + 5, r.y + 3);
    });
    cv.setAttribute('aria-label', result ? 'Your photograph with ' + result.faces.length + (result.faces.length === 1 ? ' face' : ' faces') + ' marked' : 'Preview of your photograph');
  }

  function choose(f) {
    var problem = P.fileProblem(f, status && status.limits);
    result = null; face = 1; renderResults();
    if (problem) { file = null; img = null; drawPicture(); refs.go.disabled = true; refs.clear.disabled = true; say(problem, true); return; }
    var my = ++token;
    file = f; refs.go.disabled = true; refs.clear.disabled = false; say('Reading the photograph...');
    var fr = new FileReader();
    fr.onload = function () {
      if (my !== token) return;
      var im = new Image();
      im.onload = function () { if (my !== token) return; img = im; drawPicture(); refs.go.disabled = busy || !ready; say(ready ? 'Ready. Press “Look for similar faces”.' : ''); };
      im.onerror = function () { if (my !== token) return; img = null; file = null; drawPicture(); refs.clear.disabled = true; say('That file could not be shown as a picture. Use a JPEG, PNG or WebP photograph.', true); };
      im.src = String(fr.result);
    };
    fr.onerror = function () { if (my === token) say('That file could not be read.', true); };
    fr.readAsDataURL(f);
  }

  function clear() {
    token++; file = null; img = null; result = null; face = 1; refs.file.value = '';
    refs.go.disabled = true; refs.clear.disabled = true; drawPicture(); renderResults(); say('Cleared. Nothing was kept.');
  }

  // ---------------------------------------------------------------- results
  function renderResults() {
    var box = refs.list, tabs = refs.tabs;
    C.clear(box); C.clear(tabs);
    if (!result) { tabs.classList.add('hidden'); box.append(el('p', { class: 'help pshelp' }, 'Results appear here. Each face found in your photograph gets its own list of the faces in the collection that look closest to it, strongest first.')); return; }
    if (!result.faces.length) { tabs.classList.add('hidden'); box.append(el('p', { class: 'help pshelp', id: 'ps-none' }, P.summary(result) + ' Try a photograph where a face is larger or clearer.')); return; }
    tabs.classList.toggle('hidden', result.faces.length < 2);
    result.faces.forEach(function (f) {
      var b = el('button', { type: 'button', class: 'xtab' + (f.index === face ? ' on' : ''), 'data-face': String(f.index), 'aria-pressed': f.index === face ? 'true' : 'false' }, 'Face ' + f.index);
      b.addEventListener('click', function () { face = f.index; renderResults(); drawPicture(); });
      tabs.append(b);
    });
    var f = result.faces.filter(function (x) { return x.index === face; })[0] || result.faces[0];
    box.append(el('h2', { class: 'pshead' }, 'Faces that look closer to ' + P.faceLabel(f.index).toLowerCase()));
    if (!f.matches.length) { box.append(el('p', { class: 'help pshelp' }, 'The collection has no faces to compare with.')); return; }
    f.matches.forEach(function (m, n) {
      var im = m.image, named = !!im.name;
      var row = el('button', { type: 'button', class: 'trow psrow', 'data-image': im.id, 'data-rank': String(n + 1) });
      row.append(X.thumb(im, 'tthumb big'));
      var main = el('span', { class: 'tmain' });
      main.append(el('span', { class: 'tlabel' + (named ? '' : ' none') }, named ? im.name : E.NO_NAME));
      var sub = [];
      if (named) sub.push(E.NAME_NOTE);
      if (im.album) sub.push(im.album);
      if (sub.length) main.append(el('span', { class: 'tmeta' }, sub.join(' · ')));
      var cl = el('span', { class: 'tcloser' }, P.closerLine(f.index, m.score));
      cl.setAttribute('title', E.SIMILARITY_HELP);
      main.append(cl);
      row.append(main, el('span', { class: 'chip proposed' }, 'Proposed'));
      row.setAttribute('aria-label', P.rowLabel(m, f.index));
      row.addEventListener('click', function () {
        X.openPreview({ kind: 'photo', id: im.id, name: im.name, file: im.file, album: im.album, thumb: im.thumb, score: m.score }, { hasSimilar: true });
      });
      box.append(row);
    });
    box.append(el('p', { class: 'help pshelp' }, (result.note || '') + ' ' + E.SIMILARITY_HELP));
  }

  function search() {
    if (busy || !file || !ready) return;
    var problem = P.fileProblem(file, status && status.limits);
    if (problem) { say(problem, true); return; }
    busy = true; refs.go.disabled = true; refs.choose.disabled = true; say('Searching... this can take a few seconds.');
    api.photoSearch(file).then(function (j) {
      busy = false; refs.choose.disabled = false; refs.go.disabled = false;
      result = j; face = j.faces.length ? j.faces[0].index : 1;
      renderResults(); drawPicture(); say(P.summary(j));
    }, function (e) {
      busy = false; refs.choose.disabled = false; refs.go.disabled = !file;
      if (e && e.status === 401) return;
      if (e && e.status === 404) { ready = false; showOff(); return; }
      say(P.errorText(e), true);
    });
  }

  // ---------------------------------------------------------------- page shell
  function buildShell() {
    var main = $('#main'); C.clear(main);
    var bar = el('div', { class: 'xbar psbar', role: 'group', 'aria-label': 'Choose a photograph' });
    var input = el('input', { type: 'file', id: 'ps-file', accept: 'image/jpeg,image/png,image/webp', class: 'hidden', 'aria-label': 'Choose a photograph to search with' });
    var choose = el('button', { type: 'button', class: 'b tb', id: 'ps-choose' }, 'Choose a photograph...');
    var go = el('button', { type: 'button', class: 'b good tb', id: 'ps-go', disabled: true }, 'Look for similar faces');
    var clr = el('button', { type: 'button', class: 'b ghost tb', id: 'ps-clear', disabled: true }, 'Clear');
    choose.addEventListener('click', function () { input.click(); });
    input.addEventListener('change', function () { if (input.files && input.files[0]) choose2(input.files[0]); });
    go.addEventListener('click', search); clr.addEventListener('click', clear);
    var tabs = el('div', { class: 'xtabs hidden', id: 'ps-tabs', role: 'group', 'aria-label': 'Which face of your photograph' });
    bar.append(input, choose, go, clr, tabs);
    var notice = el('p', { class: 'psnotice', id: 'ps-notice', role: 'note' });
    notice.append(el('strong', 0, 'Please read: '), document.createTextNode(P.NOTICE));
    var stage = el('div', { class: 'psstage' });
    var pic = el('div', { class: 'pspic', id: 'ps-pic' });
    var hint = el('p', { class: 'pshint', id: 'ps-hint' }, 'Drop a photograph here, or press “Choose a photograph...”. JPEG, PNG or WebP, one photograph at a time.');
    var cv = el('canvas', { id: 'ps-canvas', class: 'pscanvas hidden', role: 'img' });
    pic.append(hint, cv);
    ['dragenter', 'dragover'].forEach(function (t) { pic.addEventListener(t, function (ev) { ev.preventDefault(); pic.classList.add('drag'); }); });
    ['dragleave', 'drop'].forEach(function (t) { pic.addEventListener(t, function (ev) { ev.preventDefault(); pic.classList.remove('drag'); }); });
    pic.addEventListener('drop', function (ev) { var f = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0]; if (f && !busy) choose2(f); });
    var list = el('div', { class: 'tpane pslist', id: 'ps-list', 'aria-live': 'polite' });
    stage.append(pic, list);
    var ctl = el('div', { class: 'ctl' });
    var sum = el('span', { class: 'pos', id: 'ps-sum', 'aria-live': 'polite' }, '');
    ctl.append(X.toolbar([el('a', { class: 'b ghost tb', id: 'btn-back', href: 'browse.html' }, '← Browse')], [sum], [X.keysButton()]));
    main.append(bar, notice, stage, ctl);
    Object.assign(refs, { file: input, choose: choose, go: go, clear: clr, tabs: tabs, canvas: cv, hint: hint, list: list, sum: sum, pic: pic, notice: notice, bar: bar, stage: stage });
    renderResults();
  }
  function choose2(f) { if (!busy) choose(f); }

  function showOff() {
    refs.bar.classList.add('hidden'); refs.stage.classList.add('hidden');
    refs.notice.classList.add('hidden');
    var box = el('div', { class: 'gmsg psoff', id: 'ps-off', role: 'status' });
    box.append(el('p', 0, 'This feature is switched off.'), el('p', { class: 'help' }, 'The project lead can switch it on after the museum has approved it. Nothing has been uploaded.'));
    $('#main').insertBefore(box, $('#main').firstChild);
    say('');
  }

  function shortcuts() {
    return [{ h: 'Find faces from a photo', rows: [['Tab', 'Move between the buttons and the results'], ['Enter', 'Open a result in a window']] }];
  }
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);

  function start() {
    buildShell();
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/photosearch.html')); return null; }
      return api.photoSearchStatus().then(function (s) {
        status = s; ready = !!s.ready;
        if (s.notice) refs.notice.lastChild.textContent = s.notice;
        if (!ready) { refs.choose.disabled = true; say(s.reason || 'The face search is not ready on this server yet.', true); }
        else say('Choose one photograph to begin.');
      }, function (e) {
        if (e && e.status === 404) showOff(); else if (!(e && e.status === 401)) say(P.errorText(e), true);
      });
    }, function (e) { if (!(e && e.status === 401)) say('Could not load: ' + e.message, true); });
  }
  window.__psearch = { ready: function () { return !!status; }, result: function () { return result; }, hasPicture: function () { return !!img; }, choose: choose, search: search, clear: clear, face: function () { return face; } };
  window.addEventListener('pagehide', function () { img = null; file = null; result = null; });
  start();
})();
