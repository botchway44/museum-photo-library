/* Review page (web version of cv_experiments/js/review_app.js).
 * Storage layer replaced by the API client + save queue. Answers are applied to the screen first (optimistic) and
 * saved in the background; the indicator in the header says saved / saving / not saved yet. All text via textContent.
 */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, RL = window.ReviewLogic, WC = window.WebCore;
  var api = window.WebApi.createApi();
  var S = RL.newState(), SQ = null, me = null, params = { max_hops: 3, min_score: 0.3, weak_below: 0.3 };
  var TABS = WC.TASKS.concat([{ id: 'browse', title: 'Browse and comment' }]);
  var queues = {}, qItems = {}, cache = {}, detailsCache = {}, cur = { pair: 0, label: 0, dup: 0, alias: 0 };
  var tab = 'pair', showPhotos = false, detailsOn = false, selFace = '', browseId = null, browseQuery = '', browseList = [], browseTotal = 0;
  var imgCache = {}, imgFail = {}, comments = {}, commentsLoaded = false, renderToken = 0, ready = false, loadError = '';
  var tickTimer = null;

  function tabCfg(id) { return TABS.filter(function (t) { return t.id === id; })[0]; }
  function btn(label, id, cls, fn, hint) {
    var b = el('button', { id: id, type: 'button', class: 'b ' + (cls || '') });
    b.append(document.createTextNode(label));
    if (hint) b.append(el('kbd', 0, hint));
    b.addEventListener('click', fn);
    return b;
  }
  var setMsg = C.setMsg;
  function dkey(task, id) { return RL.key(task, id); }

  // ---------------------------------------------------------------- queues and items
  function ids(task) { return (queues[task] || []); }
  function itemsOf(task) { if (!qItems[task]) qItems[task] = ids(task).map(function (id) { return { id: id }; }); return qItems[task]; }
  function curId(task) { var q = ids(task); return q.length ? q[Math.min(cur[task], q.length - 1)] : null; }
  function fetchItem(task, id) {
    var k = dkey(task, id);
    if (cache[k]) return Promise.resolve(cache[k]);
    return api.item(task, id).then(function (it) { cache[k] = it; return it; });
  }
  function prefetch(task) {
    var q = ids(task), i = cur[task];
    for (var d = 1; d <= 2; d++) { var id = q[(i + d) % q.length]; if (id && !cache[dkey(task, id)]) fetchItem(task, id).catch(function () {}); }
  }
  function meta(item, imageId) { return imgCache[imageId] || null; }
  // photo ids an item needs face boxes / sizes for (fetched from /api/browse/images/{id}, cached)
  function neededImages(task, it) {
    if (task === 'label') return [it.id];
    if (task === 'dup') return [it.a, it.b];
    if (task === 'alias') return (it.ia || []).concat(it.ib || []);
    if (task === 'pair' && showPhotos) return [it.ia, it.ib];
    return [];
  }
  function loadImages(idsList) {
    var missing = idsList.filter(function (i) { return i && !imgCache[i] && !imgFail[i]; });
    return Promise.all(missing.map(function (i) { return api.browseImage(i).then(function (im) { if (im && im.id) imgCache[im.id] = im; else imgFail[i] = 1; }, function () { imgFail[i] = 1; }); }));
  }

  // ---------------------------------------------------------------- saving
  function saveRecord(rec) { SQ.enqueue({ op: 'put', task: rec.task, id: rec.item_id, body: WC.toBody(rec, new Date().toISOString()) }); }
  function requireReady() { if (!ready) { setMsg('Still loading, please wait a moment.', true); return false; } return true; }
  function decide(task, itemId, decision, fields) {
    if (!requireReady()) return false;
    var f = fields || {}, noteEl = $('#note');
    var rec = { task: task, item_id: itemId, decision: decision, note: noteEl ? noteEl.value : '', face_id: f.face_id, corrected_name: f.corrected_name };
    var r;
    try { r = RL.setDecision(S, rec, null, ''); } catch (e) { setMsg(String(e.message), true); return false; }
    saveRecord(r);
    return true;
  }
  function advance(task) {
    var q = itemsOf(task), n = RL.nextUndecided(S, task, q, cur[task] + 1);
    if (n >= 0) cur[task] = n;
    else setMsg('Every item in this task has an answer. Thank you!');
    resetItemUi();
  }
  function decideAndAdvance(task, itemId, decision, fields) {
    if (decide(task, itemId, decision, fields)) { advance(task); renderAll(); }
  }
  function doUndo() {
    var k = RL.undo(S);
    if (!k) { setMsg('Nothing to undo.'); return; }
    var task = k.split('|')[0], id = k.slice(task.length + 1), rec = S.decisions[k];
    if (rec) SQ.enqueue({ op: 'put', task: task, id: id, body: WC.toBody(rec, new Date().toISOString()) });
    else SQ.enqueue({ op: 'delete', task: task, id: id });
    tab = task;
    var q = ids(task);
    for (var i = 0; i < q.length; i++) if (q[i] === id) cur[task] = i;
    resetItemUi(); renderAll();
    setMsg('Undid your last answer.');
  }
  function resetItemUi() { detailsOn = false; selFace = ''; setMsg(''); }

  // ---------------------------------------------------------------- shared widgets
  function photo(item, imageId, hlFaces, opts) {
    opts = opts || {};
    var im = meta(item, imageId), w = el('div', { class: 'wrap' });
    // explicit width so percent-based boxes sit on the picture itself (same approach as the offline page)
    if (im && im.w && im.h) { w.style.width = 'min(100%,' + (opts.maxw || 760) + 'px,calc(58vh * ' + (im.w / im.h).toFixed(4) + '))'; w.style.aspectRatio = im.w + ' / ' + im.h; }
    var img = el('img', { src: WC.mediaUrl('thumb', imageId), alt: 'photograph' });
    img.addEventListener('error', function () { img.alt = '(photo not available)'; });
    w.append(img);
    if (im && im.faces) im.faces.forEach(function (f, k) {
      var hl = hlFaces && hlFaces.indexOf(f.id) >= 0;
      if (hlFaces && !hl && !opts.all) return;
      var b = el('div', { class: 'box' + (hl ? ' hl' : '') + (opts.sel === f.id ? ' sel' : '') });
      b.style.left = f.x + '%'; b.style.top = f.y + '%'; b.style.width = f.w + '%'; b.style.height = f.h + '%';
      b.append(el('span', 0, String(k + 1)));
      if (opts.onBox) {
        b.classList.add('pick'); b.setAttribute('role', 'button'); b.setAttribute('tabindex', '0');
        b.setAttribute('aria-label', 'Face ' + (k + 1)); b.setAttribute('aria-pressed', opts.sel === f.id ? 'true' : 'false');
        b.dataset.face = f.id;
        b.addEventListener('click', function (ev) { ev.stopPropagation(); opts.onBox(f); });
        b.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); opts.onBox(f); } });
      }
      w.append(b);
    });
    return w;
  }
  function decisionRow(task, item, defs, getFields) {
    var row = el('div', { class: 'row', role: 'group', 'aria-label': 'Your answer' }), rec = S.decisions[dkey(task, item.id)];
    defs.forEach(function (d) {
      var sel = rec && rec.decision === d.decision;
      var b = btn(d.label, 'btn-' + d.decision, d.cls + (sel ? ' sel' : ''), function () {
        var f = getFields ? getFields(d.decision) : {};
        if (f) decideAndAdvance(task, item.id, d.decision, f);
      }, d.key);
      b.setAttribute('aria-pressed', sel ? 'true' : 'false');
      row.append(b);
    });
    return row;
  }
  function noteBox(task, item) {
    var rec = S.decisions[dkey(task, item.id)];
    var lab = el('label', { class: 'lbl', for: 'note' }, 'Note (optional, e.g. why you are unsure)');
    var t = el('textarea', { id: 'note', rows: 2 });
    t.value = rec ? rec.note : '';
    t.addEventListener('change', function () {
      var r = S.decisions[dkey(task, item.id)];
      if (!r) return;      // a note with no answer yet is sent together with the answer
      var nr = RL.setDecision(S, { task: task, item_id: item.id, decision: r.decision, note: t.value, face_id: r.face_id, corrected_name: r.corrected_name }, null, '');
      saveRecord(nr); renderTabs();
    });
    t.addEventListener('keydown', function (e) { if (e.key === 'Escape') e.target.blur(); });
    var wrap = el('div', { class: 'notewrap' });
    wrap.append(lab, t);
    return wrap;
  }
  function currentTag(task, item) {
    var rec = S.decisions[dkey(task, item.id)];
    return el('div', { class: 'cur' }, rec ? 'Your answer so far: ' + rec.decision.replace(/_/g, ' ') : 'Not answered yet');
  }
  function navRow(task) {
    var q = ids(task), row = el('div', { class: 'nav' });
    row.append(btn('< Back', 'btn-prev', 'ghost', function () { goTo(task, -1); }, '←'));
    row.append(el('span', { class: 'pos', id: 'pos' }, 'Item ' + (Math.min(cur[task], q.length - 1) + 1) + ' of ' + q.length));
    row.append(btn('Next >', 'btn-next', 'ghost', function () { goTo(task, 1); }, '→'));
    row.append(btn('Undo last answer', 'btn-undo', 'ghost', doUndo, 'Z'));
    return row;
  }
  function goTo(task, delta) {
    var q = ids(task); if (!q.length) return;
    cur[task] = (cur[task] + delta + q.length) % q.length; resetItemUi(); renderTab();
  }
  var DETAIL_LABELS = { score: 'Similarity score', prov: 'Where this pair came from', rank: 'Rank', bin: 'Score band', src: 'Source', sn: 'Same-name flag' };
  function detailLines(d) {
    return Object.keys(d || {}).map(function (k) { return (DETAIL_LABELS[k] || k) + ': ' + (typeof d[k] === 'number' && k === 'score' ? d[k].toFixed(3) : String(d[k])); });
  }
  function details(task, item) {
    var row = el('div', { class: 'row small' });
    row.append(btn(detailsOn ? 'Hide details' : 'Details (not needed)', 'btn-details', 'ghost', function () {
      detailsOn = !detailsOn;
      if (detailsOn) {
        RL.markDetails(S, task, item.id);
        var rec = S.decisions[dkey(task, item.id)];     // already answered: record that details were used
        if (rec) saveRecord(RL.setDecision(S, { task: task, item_id: item.id, decision: rec.decision, note: rec.note, face_id: rec.face_id, corrected_name: rec.corrected_name }, null, ''));
        var k = dkey(task, item.id);
        if (!detailsCache[k]) api.item(task, item.id, true).then(function (j) { var d = {}; Object.keys(DETAIL_LABELS).forEach(function (f) { if (j[f] !== undefined) d[f] = j[f]; }); detailsCache[k] = d; renderTab(); }, function (e) { setMsg('Could not load the details: ' + e.message, true); });
      }
      renderTab();
    }, 'I'));
    if (detailsOn) {
      var d = el('div', { class: 'details' });
      d.append(el('div', 0, 'Details were opened for this item; your answer to it will be set aside in the analysis.'));
      var dd = detailsCache[dkey(task, item.id)];
      if (dd) detailLines(dd).forEach(function (l) { d.append(el('div', 0, l)); }); else d.append(el('div', { class: 'loading' }, 'Loading details...'));
      row.append(d);
    }
    return row;
  }

  // ---------------------------------------------------------------- task renderers (item already loaded)
  function renderPair(root, it) {
    root.append(el('p', { class: 'help' }, 'Do these two faces show the SAME person? Judge only from the faces (and the photos if you open them). They may be of different ages, in different clothes or photo styles. If you cannot tell, say so: that is a useful answer.'));
    var pr = el('div', { class: 'pairrow' });
    [it.fa, it.fb].forEach(function (f, k) {
      var fig = el('figure');
      fig.append(el('img', { src: WC.mediaUrl('crop', f), alt: 'Face ' + (k + 1) }), el('figcaption', 0, k === 0 ? 'Face 1' : 'Face 2'));
      var alb = k === 0 ? it.aa : it.ab;
      if (alb) fig.append(el('div', { class: 'tag album' }, 'Album folder: ' + alb));
      pr.append(fig);
    });
    root.append(pr);
    root.append(decisionRow('pair', it, [
      { decision: 'same', label: 'Same person ', cls: 'good', key: 'S' },
      { decision: 'different', label: 'Different people ', cls: 'bad', key: 'D' },
      { decision: 'cant_tell', label: "Can't tell ", cls: '', key: 'C' },
      { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }
    ]));
    root.append(noteBox('pair', it), currentTag('pair', it));
    var tg = el('div', { class: 'row small' });
    tg.append(btn(showPhotos ? 'Hide full photos' : 'Show full photos', 'btn-photos', 'ghost', function () { showPhotos = !showPhotos; renderTab(); }, 'P'));
    root.append(tg);
    if (showPhotos) {
      var ph = el('div', { class: 'photos' });
      [[it.ia, it.fa], [it.ib, it.fb]].forEach(function (p) { var c = el('div', { class: 'ph' }); c.append(photo(it, p[0], [p[1]])); ph.append(c); });
      root.append(ph);
    }
    root.append(details('pair', it), navRow('pair'));
  }
  function renderLabel(root, it) {
    var im = meta(it, it.id), rec = S.decisions[dkey('label', it.id)], nf = im && im.faces ? im.faces.length : (it.nf || 0);
    if (!selFace && rec && rec.face_id) selFace = rec.face_id;
    if (!selFace && im && im.faces && im.faces.length === 1) selFace = im.faces[0].id;
    root.append(el('p', { class: 'help' }, 'The file name of this photo says who it shows. Is that name right? If the photo has several faces, click the face that belongs to that name (or press its number).'));
    var nm = el('div', { class: 'bigname' });
    nm.append(document.createTextNode('File name says: '), el('b', 0, it.name));
    if (it.unc) nm.append(el('span', { class: 'tag' }, '  (the file name itself was marked uncertain)'));
    if (it.kind && it.kind !== 'single') nm.append(el('span', { class: 'tag' }, '  (looks like a caption for several people or a surname only)'));
    root.append(nm);
    if (it.album) root.append(el('div', { class: 'tag album' }, 'Album folder: ' + it.album));
    var cn = el('input', { id: 'corrected', type: 'text' });
    cn.value = rec ? rec.corrected_name : '';
    root.append(el('label', { class: 'lbl', for: 'corrected' }, 'Corrected name (only if the name is wrong)'), cn);
    var need = function (decision) {
      if (decision === 'correct' && nf > 1 && !selFace) { setMsg('Please click the face that belongs to this name first (or press Unsure or Skip).', true); return null; }
      return { face_id: (decision === 'correct' || decision === 'wrong') ? selFace : '', corrected_name: decision === 'wrong' ? $('#corrected').value : '' };
    };
    root.append(decisionRow('label', it, [
      { decision: 'correct', label: 'Name is correct ', cls: 'good', key: 'Y' }, { decision: 'wrong', label: 'Name is wrong ', cls: 'bad', key: 'W' },
      { decision: 'unsure', label: 'Unsure ', cls: '', key: 'U' }, { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }], need));
    root.append(noteBox('label', it), currentTag('label', it));
    if (nf > 1) root.append(el('p', { class: 'tag', id: 'facehint' }, selFace ? 'Selected face: ' + (im.faces.map(function (f) { return f.id; }).indexOf(selFace) + 1) : 'Click the face that matches the name.'));
    if (nf === 0) root.append(el('p', { class: 'tag' }, 'No face was found in this photo by the computer.'));
    var box = el('div', { class: 'single' });
    box.append(photo(it, it.id, null, { all: true, sel: selFace, onBox: function (f) { selFace = f.id; renderTab(); } }));
    root.append(box, navRow('label'));
  }
  function renderDup(root, it) {
    root.append(el('p', { class: 'help' }, 'Are these two images the same photograph? "Same exposure" = the same picture (a copy, a scan, a crop or re-photograph of one print). "Different exposure, same sitting" = the same people at the same session, but a different frame or pose. "Different photo" = unrelated.'));
    root.append(decisionRow('dup', it, [
      { decision: 'same_exposure', label: 'Same exposure ', cls: 'good', key: 'E' },
      { decision: 'same_sitting', label: 'Different exposure, same sitting ', cls: '', key: 'T' },
      { decision: 'different', label: 'Different photo ', cls: 'bad', key: 'D' },
      { decision: 'unsure', label: 'Unsure ', cls: '', key: 'U' },
      { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }
    ]));
    root.append(noteBox('dup', it), currentTag('dup', it));
    var ph = el('div', { class: 'photos big' });
    [[it.a, it.aa], [it.b, it.ab]].forEach(function (p2) {
      var id = p2[0], c = el('div', { class: 'ph' }), im = meta(it, id);
      c.append(photo(it, id, null, { all: true }));
      if (p2[1]) c.append(el('div', { class: 'tag album' }, 'Album folder: ' + p2[1]));
      if (im && im.w) c.append(el('div', { class: 'tag' }, im.w + ' x ' + im.h + ' px'));
      ph.append(c);
    });
    root.append(ph, details('dup', it), navRow('dup'));
  }
  function renderAlias(root, it) {
    root.append(el('p', { class: 'help' }, 'Two spellings of a name appear in the file names. Do they refer to the SAME person (e.g. a nickname, a title, a middle name, a misspelling)? The photos filed under each spelling are shown to help.'));
    root.append(decisionRow('alias', it, [
      { decision: 'same', label: 'Same person ', cls: 'good', key: 'S' },
      { decision: 'different', label: 'Different people ', cls: 'bad', key: 'D' },
      { decision: 'unsure', label: 'Unsure ', cls: '', key: 'U' },
      { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }
    ]));
    root.append(noteBox('alias', it), currentTag('alias', it));
    var cols = el('div', { class: 'cols' });
    [[it.na, it.ia, it.aa || []], [it.nb, it.ib, it.ab || []]].forEach(function (c) {
      var col = el('div', { class: 'col' });
      col.append(el('h3', 0, c[0]));
      if (!c[1] || !c[1].length) col.append(el('div', { class: 'tag' }, 'No photos found.'));
      (c[1] || []).forEach(function (id, n) { var p = el('div', { class: 'ph' }); p.append(photo(it, id, null, { all: true })); if (c[2][n]) p.append(el('div', { class: 'tag album' }, 'Album folder: ' + c[2][n])); col.append(p); });
      cols.append(col);
    });
    root.append(cols, navRow('alias'));
  }
  var TASK_RENDER = { pair: renderPair, label: renderLabel, dup: renderDup, alias: renderAlias };

  // ---------------------------------------------------------------- browse and comment
  function loadBrowse() {
    return api.browse({ q: browseQuery, limit: 200 }).then(function (j) {
      browseList = j.items || j.images || []; browseTotal = j.total !== undefined ? j.total : browseList.length;
          });
  }
  function openBrowse(id) {
    if (imgCache[id] && imgCache[id].faces) { browseId = id; renderTab(); window.scrollTo(0, 0); return; }
    api.browseImage(id).then(function (im) {
      imgCache[im.id] = im;
      browseId = id; renderTab(); window.scrollTo(0, 0);
    }, function (e) { setMsg('Could not open that photo: ' + e.message, true); });
  }
  function browseLink(id) {
    var im = imgCache[id];
    var a = el('button', { type: 'button', class: 'linkbtn' }, im ? im.file : id);
    a.addEventListener('click', function () { openBrowse(id); });
    return a;
  }
  function renderBrowse(root) {
    if (!browseId) {
      var bar = el('div', { class: 'row' });
      var lab = el('label', { class: 'lbl', for: 'q' }, 'Search by name or file name');
      var q = el('input', { id: 'q', type: 'search' });
      q.value = browseQuery;
      var timer = null;
      q.addEventListener('input', function () {
        browseQuery = q.value; clearTimeout(timer);
        timer = setTimeout(function () { loadBrowse().then(renderGrid, function (e) { setMsg('Search failed: ' + e.message, true); }); }, 250);
      });
      bar.append(q, el('span', { id: 'count', class: 'tag' }));
      root.append(el('p', { class: 'help' }, 'Look around the collection. Names are provisional (from file names) and "looks like" lists are computer suggestions, not facts. Hint: finish the other tasks first so these lists do not influence your answers there. Select a photo to comment on it or flag a problem.'), lab, bar, el('div', { id: 'grid', class: 'grid' }));
      renderGrid();
      return;
    }
    var im = imgCache[browseId];
    root.append(btn('< back to all photos', 'btn-browseback', 'ghost', function () { browseId = null; renderTab(); }));
    if (!im) { root.append(el('p', 0, 'Photo not found.')); return; }
    root.append(el('h3', 0, im.file), el('div', { class: 'tag' }, 'category: ' + (im.cat || '') + (im.album ? ' | album folder: ' + im.album : '') + (im.lead ? ' | file name says (provisional): ' + im.lead : '')));
    var box = el('div', { class: 'single' });
    box.append(photo(im, im.id, null, { all: true }));
    root.append(box);
    var faces = im.faces || [];
    if (im.blind_locked) root.append(el('p', { class: 'tag' }, 'The computer boxes for this photo are hidden: it belongs to the blind face-labelling subset. Annotate it under Face labelling first.'));
    else if (!faces.length) root.append(el('p', 0, 'No faces were detected in this photo.'));
    faces.forEach(function (f, k) {
      root.append(el('h4', 0, 'Face ' + (k + 1) + ' (detector confidence ' + f.score + ')'));
      if (!(f.sug || []).length) root.append(el('div', 0, 'No suggestions.'));
      (f.sug || []).forEach(function (s) {
        var p = el('div', { class: 'sug' });
        p.append(el('span', 0, 'looks like ' + s.name + ' (' + s.score + ') - via '), browseLink(s.img), el('span', { class: 'tag' }, '  suggestion, not confirmed; similarity, not probability'));
        root.append(p);
      });
    });
    if (!im.blind_locked) root.append(el('h4', 0, 'Photos connected by "looks like" hops (at most ' + params.max_hops + ' hops, similarity >= ' + params.min_score + ')'));
    if (!im.blind_locked && !(im.chain || []).length) root.append(el('div', 0, 'None.'));
    var ch = el('div', { class: 'chain' });
    (im.chain || []).forEach(function (h) {
      var s = el('div');
      s.append(browseLink(h.img), el('span', { class: 'tag' }, ' hop ' + h.hop + ', similarity ' + h.score + (h.via ? ', via ' : '')));
      if (h.via) s.append(browseLink(h.via));
      if (h.weak) s.append(el('span', { class: 'weak' }, ' [weak chain: a link on it scores below ' + params.weak_below + ']'));
      ch.append(s);
    });
    root.append(ch);
    var cm = comments[im.id] || {};
    root.append(el('h4', 0, 'Your comment on this photo'));
    root.append(el('label', { class: 'lbl', for: 'comment' }, 'Comment'));
    var ct = el('textarea', { id: 'comment', rows: 3 });
    ct.value = cm.comment || '';
    root.append(ct);
    root.append(el('h4', 0, 'Flag a problem with this photo'));
    root.append(el('label', { class: 'lbl', for: 'flagtype' }, 'Kind of problem'));
    var fs = el('select', { id: 'flagtype' });
    [['missing_face', 'A face is missing (not boxed)'], ['wrong_box', 'A box is in the wrong place or is not a face'], ['other', 'Something else (say what in the note)']].forEach(function (o) { fs.append(el('option', { value: o[0] }, o[1])); });
    if (cm.flag && cm.flag_extra) fs.value = cm.flag_extra;
    var fn = el('input', { id: 'flagnote', type: 'text' });
    fn.value = cm.flag ? (cm.flag_note || '') : '';
    root.append(fs, el('label', { class: 'lbl', for: 'flagnote' }, 'Flag note (optional)'), fn);
    function saveComment(flag, msg) {
      var body = { comment: ct.value, flag: flag, flag_note: flag ? fn.value : '', flag_extra: flag ? fs.value : '' };
      comments[im.id] = body;
      SQ.enqueue({ key: 'comment|' + im.id, op: 'comment', task: 'comment', id: im.id, body: body });
      setMsg(msg); renderAll();
    }
    var row = el('div', { class: 'row' });
    row.append(btn('Save comment', 'btn-comment', 'good', function () { saveComment(!!cm.flag, 'Comment saved.'); }));
    row.append(btn(cm.flag ? 'Update flag' : 'Flag this photo', 'btn-flag', 'bad', function () { saveComment(true, 'Photo flagged.'); }));
    if (cm.flag) row.append(btn('Remove flag', 'btn-unflag', 'ghost', function () { saveComment(false, 'Flag removed.'); }));
    root.append(row);
    root.append(el('div', { class: 'row small' }));
    root.lastChild.append(btn('Undo last answer', 'btn-undo', 'ghost', doUndo, 'Z'));
  }
  function renderGrid() {
    var g = $('#grid'); if (!g) return;
    C.clear(g);
    browseList.forEach(function (i) {
      var c = el('button', { type: 'button', class: 'card', 'data-id': i.id });
      c.append(el('img', { src: WC.mediaUrl('thumb', i.id), loading: 'lazy', alt: '' }), el('div', 0, i.file));
      if (i.lead) c.append(el('div', { class: 'tag' }, 'name: ' + i.lead));
      c.append(el('div', { class: 'tag' }, i.blind_locked ? 'boxes hidden (blind subset)' : (i.n_faces !== undefined ? i.n_faces : (i.faces || []).length) + ' face(s)'));
      var cm = comments[i.id], marks = [];
      if (cm && cm.comment) marks.push('commented');
      if (cm && cm.flag) marks.push('flagged');
      if (marks.length) c.append(el('div', { class: 'weak' }, marks.join(', ')));
      c.addEventListener('click', function () { openBrowse(i.id); });
      g.append(c);
    });
    var n = $('#count');
    if (n) n.textContent = browseTotal + ' photos' + (browseTotal > browseList.length ? ' (showing ' + browseList.length + '; refine the search)' : '');
  }

  // ---------------------------------------------------------------- shell
  function renderTab() {
    var root = $('#main'), token = ++renderToken;
    C.clear(root);
    if (loadError) { root.append(el('p', { class: 'err' }, loadError)); return; }
    if (!ready) { root.append(el('p', { class: 'loading' }, 'Loading your tasks...')); return; }
    if (tab === 'browse') {
      var go = function () { if (token === renderToken) { C.clear(root); renderBrowse(root); } };
      if (!commentsLoaded) {
        root.append(el('p', { class: 'loading' }, 'Loading photos...'));
        Promise.all([api.comments().then(function (j) { comments = (j && j.comments) || {}; commentsLoaded = true; }), loadBrowse()]).then(go, function (e) { if (token === renderToken) { C.clear(root); root.append(el('p', { class: 'err' }, 'Could not load the photos: ' + e.message)); } });
      } else if (!browseList.length && !browseQuery) loadBrowse().then(go, go);
      else renderBrowse(root);
      return;
    }
    var id = curId(tab);
    if (!id) { root.append(el('p', 0, 'No items in this task.')); return; }
    var k = dkey(tab, id);
    if (!cache[k]) {
      root.append(el('p', { class: 'loading' }, 'Loading item...'));
      fetchItem(tab, id).then(function () { if (token === renderToken) renderTab(); }, function (e) {
        if (token !== renderToken) return;
        C.clear(root);
        root.append(el('p', { class: 'err' }, 'Could not load this item: ' + e.message));
        root.append(btn('Try again', 'btn-retry-item', 'ghost', function () { renderTab(); }));
      });
      return;
    }
    var need = neededImages(tab, cache[k]).filter(function (i) { return i && !imgCache[i] && !imgFail[i]; });
    if (need.length) {
      root.append(el('p', { class: 'loading' }, 'Loading photos...'));
      loadImages(need).then(function () { if (token === renderToken) renderTab(); });
      return;
    }
    TASK_RENDER[tab](root, cache[k]);
    prefetch(tab);
  }
  function renderTabs() {
    var nav = $('#tabs'); C.clear(nav);
    TABS.forEach(function (t) {
      var b = el('button', { type: 'button', id: 'tab-' + t.id, class: 'tab' + (t.id === tab ? ' on' : ''), role: 'tab' });
      b.setAttribute('aria-selected', t.id === tab ? 'true' : 'false');
      var label = t.title;
      if (t.id !== 'browse') { var p = RL.progress(S, t.id, itemsOf(t.id)); label += '  ' + p.done + '/' + p.total; }
      else { var nc = 0; Object.keys(comments).forEach(function (i) { if (comments[i].comment || comments[i].flag) nc++; }); label += '  (' + nc + ' notes)'; }
      b.textContent = label;
      b.addEventListener('click', function () { tab = t.id; resetItemUi(); renderAll(); });
      nav.append(b);
    });
  }
  function renderAll() { renderTabs(); renderTab(); }

  function onSaveStatus(st) {
    var v = WC.saveView(st, navigator.onLine !== false, Date.now()), box = $('#savebox');
    if (box) { box.textContent = v.text; box.className = 'savebox ' + v.cls; }
    var off = $('#offline'); if (off) off.classList.toggle('hidden', navigator.onLine !== false && !(st.state === 'retrying' && st.netdown));
    var aw = $('#authwarn'); if (aw) aw.classList.toggle('hidden', st.state !== 'paused');
    if (st.state === 'retrying' && !tickTimer) tickTimer = setInterval(function () { onSaveStatus(SQ.status()); }, 1000);
    if (st.state !== 'retrying' && tickTimer) { clearInterval(tickTimer); tickTimer = null; }
  }

  function onKey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z') && !RL.shouldIgnoreKey(e.target && e.target.tagName)) { e.preventDefault(); doUndo(); }
      return;
    }
    if (RL.shouldIgnoreKey(e.target && e.target.tagName)) return;
    if (!ready) return;
    var k = e.key, kl = k.length === 1 ? k.toLowerCase() : k;
    if (kl === 'z') { doUndo(); e.preventDefault(); return; }
    if (tab === 'browse') { if (kl === '/') { var q = $('#q'); if (q) { q.focus(); e.preventDefault(); } } return; }
    if (kl === 'ArrowRight') { goTo(tab, 1); return; }
    if (kl === 'ArrowLeft') { goTo(tab, -1); return; }
    var map = {
      pair: { s: 'same', d: 'different', c: 'cant_tell', k: 'skip' },
      label: { y: 'correct', w: 'wrong', u: 'unsure', k: 'skip' },
      dup: { e: 'same_exposure', t: 'same_sitting', d: 'different', u: 'unsure', k: 'skip' },
      alias: { s: 'same', d: 'different', u: 'unsure', k: 'skip' }
    }[tab];
    if (kl === 'p' && tab === 'pair') { showPhotos = !showPhotos; renderTab(); return; }
    if (kl === 'i' && $('#btn-details')) { $('#btn-details').click(); return; }
    if (kl === 'n' && $('#note')) { e.preventDefault(); $('#note').focus(); return; }
    if (tab === 'label' && /^[1-9]$/.test(kl)) {
      var id = curId('label'), it = id && cache[dkey('label', id)], im = it && meta(it, id);
      if (im && im.faces && im.faces[+kl - 1]) { selFace = im.faces[+kl - 1].id; renderTab(); }
      return;
    }
    if (map && map[kl]) { var b = $('#btn-' + map[kl]); if (b) { b.click(); e.preventDefault(); } }
  }

  function applyServerQueue(task, j) {
    queues[task] = (j.item_ids || []).map(String); qItems[task] = null;
    var d = j.decisions || {};
    Object.keys(d).forEach(function (id) {
      var r = WC.fromServer(task, id, d[id], S.reviewer);
      if (!RL.validDecision(task, r.decision)) return;
      S.decisions[dkey(task, id)] = r;
      if (r.details_used) S.detailsSeen[dkey(task, id)] = 1;
    });
  }
  function applyPending() {
    SQ.pending().forEach(function (e) {
      if (e.op === 'comment') { if (e.body) comments[e.id] = e.body; return; }
      var k = dkey(e.task, e.id);
      if (e.op === 'delete') delete S.decisions[k];
      else if (e.body && RL.validDecision(e.task, e.body.decision)) S.decisions[k] = WC.fromServer(e.task, e.id, e.body, S.reviewer);
    });
  }

  function init() {
    C.watchOnline(function (on) { if (SQ) SQ.setOnline(on); });
    $('#btn-logout').addEventListener('click', function () {
      $('#btn-logout').disabled = true;
      api.logout().then(function () { C.go('login.html'); }, function () { C.go('login.html'); });
    });
    document.addEventListener('keydown', onKey);
    window.addEventListener('beforeunload', function (e) { if (SQ && SQ.status().pending) { e.preventDefault(); e.returnValue = ''; } });
    renderAll();
    api.me().then(function (m) {
      me = m;
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/review.html')); return null; }
      S.reviewer = m.user.username;
      $('#who').textContent = 'Signed in as ' + (m.user.display_name || m.user.username);
      if (m.user.role === 'admin') $('#link-admin').classList.remove('hidden');
      SQ = window.SaveQueue.createSaveQueue({ api: api, userId: m.user.id, onChange: onSaveStatus });
      var restored = SQ.restore();
      onSaveStatus(SQ.status());
      return api.packageInfo().then(function (p) { if (p && p.counts && p.counts.annotate) $('#link-annotate').classList.remove('hidden'); if (p && p.params) Object.keys(params).forEach(function (k) { if (p.params[k] !== undefined) params[k] = p.params[k]; }); }, function () {})
        .then(function () { return Promise.all(WC.taskIds().map(function (t) { return api.queue(t).then(function (j) { applyServerQueue(t, j); }); })); })
        .then(function () {
          applyPending();
          WC.taskIds().forEach(function (t) { var n = RL.nextUndecided(S, t, itemsOf(t), 0); cur[t] = n >= 0 ? n : 0; });
          ready = true;
          renderAll();
          if (restored) setMsg('Restored ' + restored + ' unsaved answer' + (restored === 1 ? '' : 's') + '; saving them now.');
        });
    }).catch(function (e) {
      if (e && e.status === 401) return;       // redirecting to the login page
      loadError = 'Could not load your tasks: ' + (e && e.message ? e.message : 'unknown error') + ' Reload the page to try again.';
      renderAll();
      var sb = $('#savebox'); if (sb) sb.textContent = '';
    });
    window.__review = {
      state: function () { return S; }, queue: function (t) { return ids(t); }, cur: function () { return cur; }, tab: function () { return tab; },
      saveStatus: function () { return SQ ? SQ.status() : null; }, ready: function () { return ready; }, cache: function () { return cache; },
      setTab: function (t) { tab = t; resetItemUi(); renderAll(); }, curItem: function () { var i = curId(tab); return i && cache[dkey(tab, i)]; }
    };
  }
  init();
})();
