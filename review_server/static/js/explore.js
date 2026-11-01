/* Shared pieces of Browse, the Photo page and the Graph: the preview popup, the "more like this" chain, the flag / comment popup, the
 * bottom control bar. Every popup is the app's one dialog (AppNav.openDialog: focus trap, Esc closes, focus returns to what opened it).
 * Text only through textContent (common.js). All wording about similarity comes from explorelogic.js: a link is a proposal, never an identity. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, api = window.WebApi.createApi();
  var drafts = {};          // flag / comment text kept if a popup is closed by accident (per photograph, this page only)

  function nav() { return window.AppNav; }
  function btn(label, id, cls, fn, hint) {
    var b = el('button', { id: id, type: 'button', class: 'b ' + (cls || '') });
    b.append(document.createTextNode(label));
    if (hint) b.append(el('kbd', 0, hint));
    if (fn) b.addEventListener('click', fn);
    return b;
  }
  function link(label, href, cls, id) { return el('a', { class: 'b ' + (cls || ''), href: href, id: id }, label); }
  function thumb(summary, cls) {
    var img = el('img', { src: summary.thumb, alt: '', loading: 'lazy', class: cls || 'xthumb' });
    img.addEventListener('error', function () { img.classList.add('missing'); });
    return img;
  }
  function closeDialog() { if (nav()) nav().closeDialog(); }

  // ---------------------------------------------------------------- the similarity line (card text + one-line explanation)
  function scoreLine(score, withHelp) {
    var s = el('span', { class: 'xscore' }, E.scoreText(score));
    if (withHelp !== false) { s.setAttribute('title', E.SIMILARITY_HELP); s.setAttribute('aria-label', E.scoreText(score) + '. ' + E.SIMILARITY_HELP); }
    return s;
  }
  function nameLines(it) {
    var d = el('div', { class: 'xnames' });
    d.append(el('span', { class: 'xname' + (it.name ? '' : ' none') }, E.displayName(it)));
    if (it.name) d.append(el('span', { class: 'xnote' }, E.NAME_NOTE));
    return d;
  }

  // ---------------------------------------------------------------- bottom control bar (the same classes the task pages use)
  function tbtn(label, id, fn, hint) { var b = btn(label, id, 'ghost tb', fn, hint); return b; }
  function toolbar(left, mid, right) {
    var t = el('div', { class: 'toolbar' }), l = el('div', { class: 'tbl' }), m = el('div', { class: 'tbm' }), r = el('div', { class: 'tbr' });
    (left || []).forEach(function (x) { l.append(x); });
    (mid || []).forEach(function (x) { m.append(x); });
    (right || []).forEach(function (x) { r.append(x); });
    t.append(l, m, r);
    return t;
  }
  function keysButton() {
    var b = btn('?', 'btn-keys', 'ghost tb', function () { if (nav()) nav().openShortcuts(); });
    b.setAttribute('aria-label', 'Keyboard shortcuts');
    b.setAttribute('title', 'Keyboard shortcuts (?)');
    return b;
  }

  // ---------------------------------------------------------------- preview popup
  // spec = {kind: 'photo'|'group', id, title/name, file, album, thumb, score?, answer?, mine?, status?, count?, albums?, groupKind?}
  // opts = {href: where "Open full page" goes, hasSimilar, onCentre(id) (graph page), back (address to come back to), onClose}
  function openPreview(spec, opts) {
    opts = opts || {};
    if (!nav()) return;
    if (spec.kind === 'group') return openGroup(spec, opts);
    nav().openDialog('pv-title', function (box) {
      box.classList.add('preview');
      var wrap = el('div', { class: 'pvbody' });
      var pic = el('div', { class: 'pvpic' });
      pic.append(thumb(spec, 'pvimg'));
      var txt = el('div', { class: 'pvtext' });
      txt.append(el('h2', { id: 'pv-title' }, E.titleOf(spec)));
      if (spec.name) txt.append(el('p', { class: 'pvnote' }, E.NAME_NOTE + ': ' + spec.name));
      else txt.append(el('p', { class: 'pvnote' }, 'The file name does not give a name for this photograph.'));
      if (spec.file) txt.append(el('p', { class: 'pvfile' }, 'File: ' + spec.file));
      txt.append(el('p', { class: 'pvalbum' }, spec.album ? 'Album folder: ' + spec.album : 'No album folder.'));
      if (spec.score !== undefined && spec.score !== null) {
        var sc = el('p', { class: 'pvscore' });
        sc.append(scoreLine(spec.score, false));
        txt.append(sc, el('p', { class: 'help pvhelp' }, E.SIMILARITY_HELP));
        if (spec.answer !== undefined) txt.append(el('p', { class: 'pvanswer' }, E.answerText(spec.answer, spec.mine)));
      }
      if (spec.status) txt.append(el('p', { class: 'pvanswer' }, E.statusText(spec.status)));
      wrap.append(pic, txt);
      box.append(wrap);
      var row = el('div', { class: 'row pvbuttons' });
      row.append(link('Open full page', opts.href || E.photoHref(spec.id, opts.back), 'primary', 'pv-open'));
      if (opts.hasSimilar !== false) row.append(btn('See more like this', 'pv-similar', '', function () { openSimilar(spec, opts); }));
      if (opts.onCentre) row.append(btn(opts.centreLabel || 'Centre the graph here', 'pv-centre', '', function () { closeDialog(); opts.onCentre(spec.id); }));
      else row.append(link('Show in the graph', E.graphHref(spec.id), '', 'pv-graph'));
      row.append(btn('Close', 'pv-close', 'ghost', closeDialog));
      box.append(row);
    }, opts.onClose);
  }

  // a person (by file name) or an album folder in the graph: the photographs in it, as a small grid
  function openGroup(spec, opts) {
    nav().openDialog('pv-title', function (box) {
      box.classList.add('preview');
      var isPerson = spec.groupKind === 'person';
      box.append(el('h2', { id: 'pv-title' }, spec.label || spec.title || E.NO_NAME));
      box.append(el('p', { class: 'pvnote' }, isPerson ? E.NAME_NOTE + ': this is every photograph whose file name gives this name (' + spec.count + ').'
                                                       : 'Album folder with ' + spec.count + ' photograph' + (spec.count === 1 ? '' : 's') + ' (context only).'));
      if (spec.albums && spec.albums.length) box.append(el('p', { class: 'pvalbum' }, 'Album folder' + (spec.albums.length === 1 ? '' : 's') + ': ' + spec.albums.join(', ')));
      var grid = el('div', { class: 'pvgrid', id: 'pv-grid' }), msg = el('p', { class: 'help', 'aria-live': 'polite' }, 'Loading photographs...');
      box.append(msg, grid);
      var key = String(spec.id).slice(2);
      var q = isPerson ? { person: key, limit: 12 } : { album: key, limit: 12 };
      api.explore.browse(q).then(function (j) {
        msg.textContent = j.total > j.items.length ? 'Showing ' + j.items.length + ' of ' + j.total + ' photographs.' : '';
        j.items.forEach(function (it) {
          var a = el('a', { class: 'pvmini', href: E.photoHref(it.id, opts.back), title: 'Open the photograph' });
          a.append(thumb(it, 'pvminiimg'), el('span', { class: 'pvmininame' }, it.name || it.file));
          grid.append(a);
        });
      }, function (e) { msg.textContent = 'Could not load the photographs: ' + e.message; });
      var row = el('div', { class: 'row pvbuttons' });
      if (opts.onCentre) row.append(btn(opts.centreLabel || 'Centre the graph here', 'pv-centre', 'primary', function () { closeDialog(); opts.onCentre(spec.id); }));
      else row.append(link('Show in the graph', E.graphHref(spec.id), 'primary', 'pv-graph'));
      row.append(link('Browse these photographs', E.browseHref(isPerson ? { view: 'photos', person: key } : { view: 'photos', album: key }), '', 'pv-browse'));
      if (isPerson && window.TreeLogic) {          // trees of this person (the family tree shows only what reviewers entered)
        row.append(link('Picture tree', window.TreeLogic.pictureHref(spec.id), '', 'pv-ptree'));
        row.append(link('Family tree', window.TreeLogic.familyHref(spec.label || key), '', 'pv-family'));
        if (window.RelForm) row.append(btn('Propose a relationship', 'pv-rel', '', function () { closeDialog(); window.RelForm.open({ a: spec.label || '' }); }));
      }
      row.append(btn('Close', 'pv-close', 'ghost', closeDialog));
      box.append(row);
    }, opts.onClose);
  }

  // a line of the graph: both ends, the score, what reviewers said
  function openEdge(edge, a, b, opts) {
    opts = opts || {};
    if (!nav()) return;
    nav().openDialog('pv-title', function (box) {
      box.classList.add('preview');
      box.append(el('h2', { id: 'pv-title' }, 'A line between two ' + (a.kind === 'photo' ? 'photographs' : 'groups')));
      var pair = el('div', { class: 'pvpair' });
      [a, b].forEach(function (n) {
        var f = el('figure', { class: 'pvside' });
        f.append(thumb(n, 'pvimg small'), el('figcaption', 0, n.label || E.NO_NAME));
        pair.append(f);
      });
      box.append(pair);
      var p = el('p', { class: 'pvscore' });
      p.append(scoreLine(edge.score, false));
      box.append(p, el('p', { class: 'help' }, E.SIMILARITY_HELP), el('p', { class: 'pvanswer' }, E.statusText(edge.status)));
      if (edge.n > 1) box.append(el('p', { class: 'help' }, edge.n + ' pairs of faces between these two give lines; the strongest one is shown.'));
      var row = el('div', { class: 'row pvbuttons' });
      if (opts.onCentre) {
        row.append(btn('Centre on the first', 'pv-centre-a', 'primary', function () { closeDialog(); opts.onCentre(a.id); }));
        row.append(btn('Centre on the second', 'pv-centre-b', '', function () { closeDialog(); opts.onCentre(b.id); }));
      }
      row.append(btn('Close', 'pv-close', 'ghost', closeDialog));
      box.append(row);
    }, opts.onClose);
  }

  // ---------------------------------------------------------------- "more like this": a chain of popups in one dialog, with a breadcrumb
  function openSimilar(start, opts) {
    opts = opts || {};
    if (!nav()) return;
    var chain = E.chainPush([], { id: start.id, label: E.titleOf(start) });
    chain[0].spec = start;
    var cur = start, box0 = null, token = 0;
    function draw() {
      var box = box0, my = ++token;
      C.clear(box);
      box.append(el('h2', { id: 'sim-title' }, 'More like this'));
      var crumbs = el('nav', { class: 'crumbs', 'aria-label': 'Path of photographs you followed' }), ol = el('ol');
      chain.forEach(function (c, i) {
        var li = el('li');
        if (i === chain.length - 1) li.append(el('span', { class: 'crumbhere', 'aria-current': 'step' }, c.label));
        else { var b = el('button', { type: 'button', class: 'linkbtn crumb' }, c.label); b.addEventListener('click', function () { chain = E.chainTrim(chain, i); cur = chain[chain.length - 1].spec || cur; draw(); }); li.append(b); }
        ol.append(li);
      });
      crumbs.append(ol);
      box.append(crumbs);
      var head = el('div', { class: 'simhead' });
      head.append(thumb(cur, 'simheadimg'));
      var ht = el('div', { class: 'simheadtext' });
      ht.append(nameLines(cur));
      ht.append(el('span', { class: 'xnote' }, cur.album ? 'Album folder: ' + cur.album : 'No album folder'));
      head.append(ht);
      box.append(head);
      var list = el('div', { class: 'simgrid', id: 'sim-grid' }), msg = el('p', { class: 'help', role: 'status', 'aria-live': 'polite' }, 'Looking for similar faces...');
      box.append(msg, list);
      api.explore.similar(cur.id, { limit: 12 }).then(function (j) {
        if (my !== token) return;
        if (!j.available) { msg.textContent = 'This package has no “looks like” links.'; return; }
        if (!j.items.length) { msg.textContent = 'No similar faces were found for this photograph.'; return; }
        msg.textContent = 'These are proposals: faces in other photographs that look similar to a face here, strongest first. ' + E.SIMILARITY_HELP;
        j.items.forEach(function (it) {
          var c = el('button', { type: 'button', class: 'simcard', 'data-id': it.image.id });
          c.append(thumb(it.image, 'simimg'));
          var t = el('span', { class: 'simtext' });
          t.append(nameLines(it.image), scoreLine(it.score), el('span', { class: 'xnote' }, E.answerText(it.answer, it.mine)));
          c.append(t);
          c.addEventListener('click', function () {
            var spec = Object.assign({ kind: 'photo' }, it.image, { score: it.score, answer: it.answer, mine: it.mine });
            chain = E.chainPush(chain, { id: spec.id, label: E.titleOf(spec) });
            chain[chain.length - 1].spec = spec;
            cur = spec;
            draw();
            var h = box.querySelector('h2'); if (h) { h.setAttribute('tabindex', '-1'); h.focus(); }
          });
          list.append(c);
        });
      }, function (e) { if (my === token) msg.textContent = 'Could not load similar faces: ' + e.message; });
      var row = el('div', { class: 'row pvbuttons' });
      row.append(link('Open full page', E.photoHref(cur.id, opts.back), 'primary', 'sim-open'));
      if (opts.onCentre) row.append(btn('Centre the graph here', 'sim-centre', '', function () { closeDialog(); opts.onCentre(cur.id); }));
      else row.append(link('Show in the graph', E.graphHref(cur.id), '', 'sim-graph'));
      row.append(btn('Close', 'sim-close', 'ghost', closeDialog));
      box.append(row);
      if (my > 1) { var h = box.querySelector('h2'); if (h) { h.setAttribute('tabindex', '-1'); h.focus(); } }   // a step was taken: focus stays in the window
    }
    nav().openDialog('sim-title', function (box) { box.classList.add('preview', 'similar'); box0 = box; draw(); }, opts.onClose);
  }

  // ---------------------------------------------------------------- flag / comment popup (the existing comment API: PUT /api/comments/{image})
  function openFlag(photo, opts) {
    opts = opts || {};
    if (!nav()) return;
    var cm = photo.mine || {}, dft = drafts[photo.id] || { c: cm.comment || '', t: cm.flag ? cm.flag_extra || 'other' : 'wrong_name', n: cm.flag ? (cm.flag_note || '') : '' }, refs = {};
    nav().openDialog('cm-title', function (box) {
      box.append(el('h2', { id: 'cm-title' }, 'Flag a problem or leave a comment'));
      box.append(el('p', { class: 'help' }, photo.name ? E.NAME_NOTE + ': ' + photo.name : (photo.file || E.NO_NAME)));
      var fs = el('select', { id: 'flagtype' });
      E.reasonOptions(dft.t).forEach(function (o) { fs.append(el('option', { value: o.value }, o.label)); });
      fs.value = dft.t;
      var fn = el('input', { id: 'flagnote', type: 'text', maxlength: '1000' });
      fn.value = dft.n;
      var ct = el('textarea', { id: 'comment', rows: 3, maxlength: '2000' });
      ct.value = dft.c;
      refs.ct = ct; refs.fs = fs; refs.fn = fn;
      var status = el('p', { class: 'msg', id: 'flag-status', role: 'status', 'aria-live': 'polite' });
      box.append(el('label', { class: 'lbl', for: 'flagtype' }, 'What is wrong?'), fs,
                 el('label', { class: 'lbl', for: 'flagnote' }, 'Note about the problem (optional)'), fn,
                 el('label', { class: 'lbl', for: 'comment' }, 'Or just a comment on this photograph (optional)'), ct,
                 el('p', { class: 'help' }, 'What you type is kept if you close this by accident.'), status);
      var row = el('div', { class: 'row' }), busy = false;
      function save(flag, okText) {
        if (busy) return;
        busy = true; status.className = 'msg'; status.textContent = 'Saving...';
        var body = E.flagBody(ct.value, flag, fs.value, fn.value);
        api.putComment(photo.id, body).then(function () {
          refs.saved = true; delete drafts[photo.id];
          photo.mine = (body.comment || body.flag) ? body : null;
          if (opts.onSaved) opts.onSaved(photo.mine, okText);
          closeDialog();
        }, function (e) { busy = false; status.className = 'msg bad'; status.textContent = 'Not saved: ' + e.message + ' Your text is still here; try again.'; });
      }
      row.append(btn(cm.flag ? 'Update the flag' : 'Flag this photograph', 'btn-flag', 'bad', function () { save(true, 'Photograph flagged.'); }));
      row.append(btn('Save comment only', 'btn-comment', 'good', function () { save(false, 'Comment saved.'); }));
      if (cm.flag) row.append(btn('Remove the flag', 'btn-unflag', 'ghost', function () { save(false, 'Flag removed.'); }));
      row.append(btn('Close', 'btn-comment-close', 'ghost', closeDialog));
      box.append(row);
    }, function () { if (!refs.saved && refs.ct) drafts[photo.id] = { c: refs.ct.value, t: refs.fs.value, n: refs.fn.value }; if (opts.onClose) opts.onClose(); });
    var c0 = $('#flagtype'); if (c0) c0.focus();
  }

  window.Explore = { btn: btn, link: link, thumb: thumb, scoreLine: scoreLine, nameLines: nameLines, tbtn: tbtn, toolbar: toolbar, keysButton: keysButton,
                     openPreview: openPreview, openSimilar: openSimilar, openEdge: openEdge, openFlag: openFlag };
})();
