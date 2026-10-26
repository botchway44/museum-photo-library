/* Team review page UI. Needs window.ReviewLogic (reviewlogic.js, inlined before this) and window.REVIEW_DATA (data.js).
 * Works from file:// with no network. All text goes through textContent (names are data, never HTML).
 */
(function () {
  'use strict';
  var RL = window.ReviewLogic, D = window.REVIEW_DATA, PK = D.package_id;
  var STORE = 'museum-review-state-' + PK, NAMEKEY = 'museum-review-name';
  var S = RL.newState(), storageOk = true, lastSaved = '', fallbackAt = 0, FALLBACK_EVERY = 25;
  var IMG = {};
  D.images.forEach(function (i) { IMG[i.id] = i; });
  var TABS = [
    { id: 'pair', title: 'Same person?', items: D.pairs },
    { id: 'label', title: 'Is the name right?', items: D.labels },
    { id: 'dup', title: 'Same photograph?', items: D.dups },
    { id: 'alias', title: 'Same name?', items: D.aliases },
    { id: 'browse', title: 'Browse and comment', items: null }
  ];
  var tab = 'pair', queues = {}, cur = { pair: 0, label: 0, dup: 0, alias: 0 };
  var showPhotos = false, detailsOn = false, selFace = '', browseId = null, browseQuery = '';
  var $ = function (s) { return document.querySelector(s); };

  function el(t, a, txt) {
    var e = document.createElement(t);
    if (a) Object.keys(a).forEach(function (k) { if (k === 'class') e.className = a[k]; else e[k] = a[k]; });
    if (txt !== undefined) e.textContent = txt;
    return e;
  }
  function btn(label, id, cls, fn, hint) {
    var b = el('button', { id: id, type: 'button', class: 'b ' + (cls || '') });
    b.append(document.createTextNode(label));
    if (hint) b.append(el('kbd', 0, hint));
    b.onclick = fn;
    return b;
  }
  function tabCfg(id) { return TABS.filter(function (t) { return t.id === id; })[0]; }

  // ---------------------------------------------------------------- storage
  function persist() {
    var payload = JSON.stringify({ reviewer: S.reviewer, decisions: S.decisions, detailsSeen: S.detailsSeen, pos: cur });
    try { localStorage.setItem(STORE, payload); localStorage.setItem(NAMEKEY, S.reviewer); storageOk = true; lastSaved = new Date().toLocaleTimeString(); }
    catch (e) { storageOk = false; }
    if (!storageOk && S.unsaved - fallbackAt >= FALLBACK_EVERY) { fallbackAt = S.unsaved; exportFiles(true); }
    renderStatus();
  }
  function restore() {
    try {
      var raw = localStorage.getItem(STORE);
      if (raw) {
        var j = JSON.parse(raw);
        S.reviewer = j.reviewer || ''; S.decisions = j.decisions || {}; S.detailsSeen = j.detailsSeen || {};
        if (j.pos) Object.keys(cur).forEach(function (k) { if (typeof j.pos[k] === 'number') cur[k] = j.pos[k]; });
      }
      if (!S.reviewer) S.reviewer = localStorage.getItem(NAMEKEY) || '';
    } catch (e) { storageOk = false; }
  }
  function download(name, text, mime) {
    var a = el('a', { download: name });
    a.href = URL.createObjectURL(new Blob([text], { type: mime }));
    document.body.append(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  function stamp() { var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()); }
  function exportTexts() {
    return { csv: RL.toCsv(RL.records(S)), json: RL.toJson(S, PK), base: 'review_' + RL.slug(S.reviewer) + '_' + stamp() };
  }
  function exportFiles(quiet) {
    var t = exportTexts();
    download(t.base + '.csv', t.csv, 'text/csv');
    setTimeout(function () { download(t.base + '.json', t.json, 'application/json'); }, 400);
    S.unsaved = 0; fallbackAt = 0;
    if (!quiet) setMsg('Exported ' + RL.records(S).length + ' decisions. Please send the downloaded .csv (and .json) file(s) to the project lead.');
  }
  function importText(text, opts) {
    opts = opts || {};
    var p = RL.parseImport(text);
    if (p.package_id && p.package_id !== PK && !opts.force) throw new Error('This progress file was made with a different version of the review package.');
    if (!S.reviewer && p.reviewer) { S.reviewer = p.reviewer; }
    var res = RL.importRecords(S, p, { force: !!opts.force });
    persist(); renderAll();
    return res;
  }

  // ---------------------------------------------------------------- queues / navigation
  function queue(id) {
    if (!queues[id]) queues[id] = RL.orderQueue(tabCfg(id).items, S.reviewer || '');
    return queues[id];
  }
  function resetQueues() { queues = {}; }
  function curItem(id) { var q = queue(id); return q.length ? q[Math.min(cur[id], q.length - 1)] : null; }
  function setMsg(t, bad) { var m = $('#msg'); m.textContent = t || ''; m.className = bad ? 'msg bad' : 'msg'; }
  function goTo(id, delta) {
    var q = queue(id); if (!q.length) return;
    cur[id] = (cur[id] + delta + q.length) % q.length; resetItemUi(); renderTab(); persist();
  }
  function resetItemUi() { detailsOn = false; selFace = ''; setMsg(''); }
  function advance(id) {
    var q = queue(id), n = RL.nextUndecided(S, id, q, cur[id] + 1);
    if (n >= 0) cur[id] = n;
    else setMsg('Every item in this task has a decision. Thank you! Use Export my progress to send your answers.');
    resetItemUi();
  }
  function requireName() {
    if (String(S.reviewer || '').trim()) return true;
    setMsg('Please type your name in the box at the top first.', true);
    $('#reviewer').focus();
    return false;
  }
  function decide(task, item, decision, fields) {
    if (!requireName()) return false;
    var f = fields || {};
    var note = $('#note') ? $('#note').value : '';
    var rec = { task: task, item_id: item.id, decision: decision, note: note, face_id: f.face_id, corrected_name: f.corrected_name, extra: f.extra, ref_a: f.ref_a, ref_b: f.ref_b };
    try { RL.setDecision(S, rec, null, PK); } catch (e) { setMsg(String(e.message), true); return false; }
    persist();
    return true;
  }
  function decideAndAdvance(task, item, decision, fields) {
    if (decide(task, item, decision, fields)) { advance(task); renderAll(); }
  }
  function doUndo() {
    var k = RL.undo(S);
    if (!k) { setMsg('Nothing to undo.'); return; }
    var task = k.split('|')[0], id = k.slice(task.length + 1);
    persist();
    if (task === 'comment' || task === 'flag') { tab = 'browse'; browseId = id; }
    else {
      tab = task; var q = queue(task);
      for (var i = 0; i < q.length; i++) if (q[i].id === id) cur[task] = i;
    }
    resetItemUi(); setMsg('Undid your last decision.'); renderAll();
  }

  // ---------------------------------------------------------------- shared widgets
  function photo(imageId, hlFaces, opts) {
    opts = opts || {};
    var im = IMG[imageId], w = el('div', { class: 'wrap' });
    // the wrapper gets an explicit width so that percent-based face boxes always sit on the picture itself
    if (im && im.w && im.h) w.style.width = 'min(100%,' + (opts.maxw || 760) + 'px,calc(58vh * ' + (im.w / im.h).toFixed(4) + '))';
    if (im && im.w && im.h) w.style.aspectRatio = im.w + ' / ' + im.h;  // layout does not wait for the picture to load
    var img = el('img', { src: 'thumbs/' + imageId + '.jpg', alt: 'photo' });
    img.onerror = function () { img.alt = '(photo not available)'; };
    w.append(img);
    if (im) im.faces.forEach(function (f, k) {
      var hl = hlFaces && hlFaces.indexOf(f.id) >= 0;
      if (hlFaces && !hl && !opts.all) return;
      var b = el('div', { class: 'box' + (hl ? ' hl' : '') + (opts.sel === f.id ? ' sel' : '') });
      b.style.cssText = 'left:' + f.x + '%;top:' + f.y + '%;width:' + f.w + '%;height:' + f.h + '%';
      b.append(el('span', 0, String(k + 1)));
      if (opts.onBox) { b.style.cursor = 'pointer'; b.onclick = function (ev) { ev.stopPropagation(); opts.onBox(f); }; b.dataset.face = f.id; }
      w.append(b);
    });
    return w;
  }
  function decisionRow(task, item, defs, getFields) {
    var row = el('div', { class: 'row' }), rec = S.decisions[RL.key(task, item.id)];
    defs.forEach(function (d) {
      var b = btn(d.label, 'btn-' + d.decision, d.cls + (rec && rec.decision === d.decision ? ' sel' : ''), function () {
        decideAndAdvance(task, item, d.decision, getFields ? getFields(d.decision) : {});
      }, d.key);
      row.append(b);
    });
    return row;
  }
  function noteBox(task, item) {
    var rec = S.decisions[RL.key(task, item.id)];
    var t = el('textarea', { id: 'note', rows: 2, placeholder: 'Optional note (e.g. why you are unsure)' });
    t.value = rec ? rec.note : '';
    t.onchange = function () {
      var r = S.decisions[RL.key(task, item.id)];
      if (!r || !requireName()) return;
      RL.setDecision(S, { task: task, item_id: item.id, decision: r.decision, note: t.value, face_id: r.face_id, corrected_name: r.corrected_name, extra: r.extra, ref_a: r.ref_a, ref_b: r.ref_b }, null, PK);
      persist(); renderTabs();
    };
    var wrap = el('div', { class: 'notewrap' });
    wrap.append(t);
    return wrap;
  }
  function currentTag(task, item) {
    var rec = S.decisions[RL.key(task, item.id)];
    return el('div', { class: 'cur' }, rec ? 'Your answer so far: ' + rec.decision.replace(/_/g, ' ') : 'Not answered yet');
  }
  function navRow(task) {
    var q = queue(task), row = el('div', { class: 'nav' });
    row.append(btn('< Back', 'btn-prev', 'ghost', function () { goTo(task, -1); }, '←'));
    row.append(el('span', { class: 'pos', id: 'pos' }, 'Item ' + (Math.min(cur[task], q.length - 1) + 1) + ' of ' + q.length));
    row.append(btn('Next >', 'btn-next', 'ghost', function () { goTo(task, 1); }, '→'));
    row.append(btn('Undo last decision', 'btn-undo', 'ghost', doUndo, 'Z'));
    return row;
  }
  function details(task, item, lines) {
    var row = el('div', { class: 'row small' });
    row.append(btn(detailsOn ? 'Hide details' : 'Details (not needed)', 'btn-details', 'ghost', function () {
      detailsOn = !detailsOn;
      if (detailsOn) { RL.markDetails(S, task, item.id); persist(); }
      renderTab();
    }, 'I'));
    if (detailsOn) {
      var d = el('div', { class: 'details' });
      d.append(el('div', 0, 'Details were opened for this item; your answer to it will be set aside in the analysis.'));
      lines.forEach(function (l) { d.append(el('div', 0, l)); });
      row.append(d);
    }
    return row;
  }

  // ---------------------------------------------------------------- tab: same person?
  function renderPair(root) {
    var it = curItem('pair');
    if (!it) { root.append(el('p', 0, 'No items in this task.')); return; }
    root.append(el('p', { class: 'help' }, 'Do these two faces show the SAME person? Judge only from the faces (and the photos if you open them). They may be of different ages, in different clothes or photo styles. If you cannot tell, say so: that is a useful answer.'));
    var pr = el('div', { class: 'pairrow' });
    [it.fa, it.fb].forEach(function (f, k) {
      var fig = el('figure');
      var img = el('img', { src: 'crops/' + f + '.jpg', alt: 'face ' + (k + 1) });
      fig.append(img, el('figcaption', 0, k === 0 ? 'Face 1' : 'Face 2'));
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
    ], function () { return { ref_a: it.fa, ref_b: it.fb }; }));
    root.append(noteBox('pair', it), currentTag('pair', it));
    var tg = el('div', { class: 'row small' });
    tg.append(btn(showPhotos ? 'Hide full photos' : 'Show full photos', 'btn-photos', 'ghost', function () { showPhotos = !showPhotos; renderTab(); }, 'P'));
    root.append(tg);
    if (showPhotos) {
      var ph = el('div', { class: 'photos' });
      [[it.ia, it.fa], [it.ib, it.fb]].forEach(function (p) { var c = el('div', { class: 'ph' }); c.append(photo(p[0], [p[1]])); ph.append(c); });
      root.append(ph);
    }
    root.append(details('pair', it, ['Similarity score: ' + it.score.toFixed(3), 'Where this pair came from: ' + it.prov + (it.rank ? ' (rank ' + it.rank + ')' : ''), 'Score band: ' + it.bin]));
    root.append(navRow('pair'));
  }

  // ---------------------------------------------------------------- tab: is the name right?
  function renderLabel(root) {
    var it = curItem('label');
    if (!it) { root.append(el('p', 0, 'No items in this task.')); return; }
    var im = IMG[it.id], rec = S.decisions[RL.key('label', it.id)];
    if (!selFace && rec && rec.face_id) selFace = rec.face_id;
    if (!selFace && im && im.faces.length === 1) selFace = im.faces[0].id;
    root.append(el('p', { class: 'help' }, 'The file name of this photo says who it shows. Is that name right? If the photo has several faces, click the face that belongs to that name (or press its number).'));
    var nm = el('div', { class: 'bigname' });
    nm.append(document.createTextNode('File name says: '), el('b', 0, it.name));
    if (it.unc) nm.append(el('span', { class: 'tag' }, '  (the file name itself was marked uncertain)'));
    if (it.kind !== 'single') nm.append(el('span', { class: 'tag' }, '  (looks like a caption for several people or a surname only)'));
    root.append(nm);
    if (it.album) root.append(el('div', { class: 'tag album' }, 'Album folder: ' + it.album));
    var cn = el('input', { id: 'corrected', type: 'text', placeholder: 'If wrong: type the right name here (optional)' });
    cn.value = rec ? rec.corrected_name : '';
    root.append(el('label', { class: 'lbl' }, 'Corrected name (only if the name is wrong)'), cn);
    var need = function (decision) {
      if (decision === 'correct' && im && im.faces.length > 1 && !selFace) { setMsg('Please click the face that belongs to this name first (or press Unsure or Skip).', true); return null; }
      return { face_id: (decision === 'correct' || decision === 'wrong') ? selFace : '', corrected_name: decision === 'wrong' ? $('#corrected').value : '', ref_a: it.id, ref_b: it.key, extra: it.kind };
    };
    var row = el('div', { class: 'row' });
    [{ decision: 'correct', label: 'Name is correct ', cls: 'good', key: 'Y' }, { decision: 'wrong', label: 'Name is wrong ', cls: 'bad', key: 'W' },
      { decision: 'unsure', label: 'Unsure ', cls: '', key: 'U' }, { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }].forEach(function (d) {
      row.append(btn(d.label, 'btn-' + d.decision, d.cls + (rec && rec.decision === d.decision ? ' sel' : ''), function () {
        var f = need(d.decision); if (f) decideAndAdvance('label', it, d.decision, f);
      }, d.key));
    });
    root.append(row, noteBox('label', it), currentTag('label', it));
    if (im && im.faces.length > 1) root.append(el('p', { class: 'tag', id: 'facehint' }, selFace ? 'Selected face: ' + (im.faces.map(function (f) { return f.id; }).indexOf(selFace) + 1) : 'Click the face that matches the name.'));
    if (im && im.faces.length === 0) root.append(el('p', { class: 'tag' }, 'No face was found in this photo by the computer.'));
    var box = el('div', { class: 'single' });
    box.append(photo(it.id, null, { all: true, sel: selFace, onBox: function (f) { selFace = f.id; renderTab(); } }));
    root.append(box, navRow('label'));
  }

  // ---------------------------------------------------------------- tab: same photograph?
  function renderDup(root) {
    var it = curItem('dup');
    if (!it) { root.append(el('p', 0, 'No items in this task.')); return; }
    root.append(el('p', { class: 'help' }, 'Are these two images the same photograph? "Same exposure" = the same picture (a copy, a scan, a crop or re-photograph of one print). "Different exposure, same sitting" = the same people at the same session, but a different frame or pose. "Different photo" = unrelated.'));
    root.append(decisionRow('dup', it, [
      { decision: 'same_exposure', label: 'Same exposure ', cls: 'good', key: 'E' },
      { decision: 'same_sitting', label: 'Different exposure, same sitting ', cls: '', key: 'T' },
      { decision: 'different', label: 'Different photo ', cls: 'bad', key: 'D' },
      { decision: 'unsure', label: 'Unsure ', cls: '', key: 'U' },
      { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }
    ], function () { return { ref_a: it.a, ref_b: it.b, extra: it.src }; }));
    root.append(noteBox('dup', it), currentTag('dup', it));
    var ph = el('div', { class: 'photos big' });
    [[it.a, it.aa], [it.b, it.ab]].forEach(function (p2) {
      var id = p2[0], c = el('div', { class: 'ph' });
      c.append(photo(id, null, { all: true }));
      if (p2[1]) c.append(el('div', { class: 'tag album' }, 'Album folder: ' + p2[1]));
      var im = IMG[id]; c.append(el('div', { class: 'tag' }, im ? im.w + ' x ' + im.h + ' px' : ''));
      ph.append(c);
    });
    root.append(ph);
    root.append(details('dup', it, ['Source: ' + it.src, 'Score: ' + it.score]), navRow('dup'));
  }

  // ---------------------------------------------------------------- tab: same name?
  function renderAlias(root) {
    var it = curItem('alias');
    if (!it) { root.append(el('p', 0, 'No items in this task.')); return; }
    root.append(el('p', { class: 'help' }, 'Two spellings of a name appear in the file names. Do they refer to the SAME person (e.g. a nickname, a title, a middle name, a misspelling)? The photos filed under each spelling are shown to help.'));
    root.append(decisionRow('alias', it, [
      { decision: 'same', label: 'Same person ', cls: 'good', key: 'S' },
      { decision: 'different', label: 'Different people ', cls: 'bad', key: 'D' },
      { decision: 'unsure', label: 'Unsure ', cls: '', key: 'U' },
      { decision: 'skip', label: 'Skip ', cls: 'ghost', key: 'K' }
    ], function () { return { ref_a: it.a, ref_b: it.b }; }));
    root.append(noteBox('alias', it), currentTag('alias', it));
    var cols = el('div', { class: 'cols' });
    [[it.na, it.ia, it.aa || []], [it.nb, it.ib, it.ab || []]].forEach(function (c) {
      var col = el('div', { class: 'col' });
      col.append(el('h3', 0, c[0]));
      if (!c[1].length) col.append(el('div', { class: 'tag' }, 'No photos found.'));
      c[1].forEach(function (id, n) { var p = el('div', { class: 'ph' }); p.append(photo(id, null, { all: true })); if (c[2][n]) p.append(el('div', { class: 'tag album' }, 'Album folder: ' + c[2][n])); col.append(p); });
      cols.append(col);
    });
    root.append(cols, navRow('alias'));
  }

  // ---------------------------------------------------------------- tab: browse and comment
  function matchImages() {
    var q = browseQuery.toLowerCase().trim(), out = [];
    D.images.forEach(function (i) { if (!q || i.search.indexOf(q) >= 0) out.push(i); });
    return out;
  }
  function renderBrowse(root) {
    if (!browseId) {
      var bar = el('div', { class: 'row' });
      var q = el('input', { id: 'q', type: 'search', placeholder: 'Search by name or file name' });
      q.value = browseQuery;
      q.oninput = function () { browseQuery = q.value; renderGrid(); };
      bar.append(q, el('span', { id: 'count', class: 'tag' }));
      root.append(el('p', { class: 'help' }, 'Look around the collection. Names are provisional (from file names) and "looks like" lists are computer suggestions, not facts. Hint: finish the other tasks first so these lists do not influence your answers there. Click a photo to comment on it or flag a problem.'), bar, el('div', { id: 'grid', class: 'grid' }));
      renderGrid();
      return;
    }
    var im = IMG[browseId];
    root.append(btn('< back to all photos', 'btn-browseback', 'ghost', function () { browseId = null; renderTab(); }));
    if (!im) { root.append(el('p', 0, 'Photo not found.')); return; }
    root.append(el('h3', 0, im.file), el('div', { class: 'tag' }, 'category: ' + im.cat + (im.album ? ' | album folder: ' + im.album : '') + (im.lead ? ' | file name says (provisional): ' + im.lead : '')));
    var box = el('div', { class: 'single' });
    box.append(photo(im.id, null, { all: true }));
    root.append(box);
    if (!im.faces.length) root.append(el('p', 0, 'No faces were detected in this photo.'));
    im.faces.forEach(function (f, k) {
      root.append(el('h4', 0, 'Face ' + (k + 1) + ' (detector confidence ' + f.score + ')'));
      if (!f.sug.length) root.append(el('div', 0, 'No suggestions.'));
      f.sug.forEach(function (s) {
        var p = el('div', { class: 'sug' });
        p.append(el('span', 0, 'looks like ' + s.name + ' (' + s.score + ') - via '), browseLink(s.img), el('span', { class: 'tag' }, '  suggestion, not confirmed; similarity, not probability'));
        root.append(p);
      });
    });
    root.append(el('h4', 0, 'Photos connected by "looks like" hops (at most ' + D.params.max_hops + ' hops, similarity >= ' + D.params.min_score + ')'));
    if (!im.chain.length) root.append(el('div', 0, 'None.'));
    var ch = el('div', { class: 'chain' });
    im.chain.forEach(function (h) {
      var s = el('div');
      s.append(browseLink(h.img), el('span', { class: 'tag' }, ' hop ' + h.hop + ', similarity ' + h.score + (h.via ? ', via ' : '')));
      if (h.via) s.append(browseLink(h.via));
      if (h.weak) s.append(el('span', { class: 'weak' }, ' [weak chain: a link on it scores below ' + D.params.weak_below + ']'));
      ch.append(s);
    });
    root.append(ch);
    // comment + flag
    var ck = RL.key('comment', im.id), fk = RL.key('flag', im.id);
    var cr = S.decisions[ck], fr = S.decisions[fk];
    root.append(el('h4', 0, 'Your comment on this photo'));
    var ct = el('textarea', { id: 'comment', rows: 3, placeholder: 'Anything we should know about this photo' });
    ct.value = cr ? cr.note : '';
    root.append(ct, btn('Save comment', 'btn-comment', 'good', function () {
      if (!requireName()) return;
      RL.setDecision(S, { task: 'comment', item_id: im.id, decision: 'comment', note: ct.value, ref_a: im.id }, null, PK);
      persist(); setMsg('Comment saved.'); renderAll();
    }));
    root.append(el('h4', 0, 'Flag a problem with this photo'));
    var fs = el('select', { id: 'flagtype' });
    [['missing_face', 'A face is missing (not boxed)'], ['wrong_box', 'A box is in the wrong place or is not a face'], ['other', 'Something else (say what in the note)']].forEach(function (o) { fs.append(el('option', { value: o[0] }, o[1])); });
    if (fr && fr.decision === 'flag') fs.value = fr.extra;
    var fn = el('input', { id: 'flagnote', type: 'text', placeholder: 'Optional note' });
    fn.value = fr && fr.decision === 'flag' ? fr.note : '';
    root.append(fs, fn);
    root.append(btn(fr && fr.decision === 'flag' ? 'Update flag' : 'Flag this photo', 'btn-flag', 'bad', function () {
      if (!requireName()) return;
      RL.setDecision(S, { task: 'flag', item_id: im.id, decision: 'flag', note: fn.value, extra: fs.value, ref_a: im.id }, null, PK);
      persist(); setMsg('Photo flagged.'); renderAll();
    }));
    if (fr && fr.decision === 'flag') root.append(btn('Remove flag', 'btn-unflag', 'ghost', function () {
      RL.setDecision(S, { task: 'flag', item_id: im.id, decision: 'unflag', ref_a: im.id }, null, PK);
      persist(); renderAll();
    }));
    root.append(el('div', { class: 'row small' }, ''));
    root.lastChild.append(btn('Undo last decision', 'btn-undo', 'ghost', doUndo, 'Z'));
  }
  function browseLink(id) {
    var a = el('a', { href: '#' }, IMG[id] ? IMG[id].file : id);
    a.onclick = function (e) { e.preventDefault(); browseId = id; renderTab(); window.scrollTo(0, 0); };
    return a;
  }
  function renderGrid() {
    var g = $('#grid'); if (!g) return;
    g.replaceChildren();
    var list = matchImages(), n = 0;
    list.forEach(function (i) {
      n++; if (n > 300) return;
      var c = el('div', { class: 'card' });
      var im = el('img', { src: 'thumbs/' + i.id + '.jpg', loading: 'lazy', alt: '' });
      c.append(im, el('div', 0, i.file));
      if (i.lead) c.append(el('div', { class: 'tag' }, 'name: ' + i.lead));
      c.append(el('div', { class: 'tag' }, i.faces.length + ' face(s)'));
      var marks = [];
      if (S.decisions[RL.key('comment', i.id)] && S.decisions[RL.key('comment', i.id)].note) marks.push('commented');
      if (S.decisions[RL.key('flag', i.id)] && S.decisions[RL.key('flag', i.id)].decision === 'flag') marks.push('flagged');
      if (marks.length) c.append(el('div', { class: 'weak' }, marks.join(', ')));
      c.onclick = function () { browseId = i.id; renderTab(); window.scrollTo(0, 0); };
      g.append(c);
    });
    $('#count').textContent = list.length + ' photos' + (list.length > 300 ? ' (showing 300; refine the search)' : '');
  }

  // ---------------------------------------------------------------- shell
  var RENDER = { pair: renderPair, label: renderLabel, dup: renderDup, alias: renderAlias, browse: renderBrowse };
  function renderTab() {
    var root = $('#main'), keepScroll = window.scrollY;
    root.replaceChildren();
    RENDER[tab](root);
    $('#note') && ($('#note').onkeydown = function (e) { if (e.key === 'Escape') e.target.blur(); });
  }
  function renderTabs() {
    var nav = $('#tabs'); nav.replaceChildren();
    TABS.forEach(function (t, i) {
      var b = el('button', { type: 'button', id: 'tab-' + t.id, class: 'tab' + (t.id === tab ? ' on' : '') });
      var label = t.title;
      if (t.items) { var p = RL.progress(S, t.id, t.items); label += '  ' + p.done + '/' + p.total; }
      else {
        var nc = 0; Object.keys(S.decisions).forEach(function (k) { var r = S.decisions[k]; if ((r.task === 'comment' && r.note) || (r.task === 'flag' && r.decision === 'flag')) nc++; });
        label += '  (' + nc + ' notes)';
      }
      b.textContent = label;
      b.onclick = function () { tab = t.id; resetItemUi(); renderAll(); };
      nav.append(b);
    });
  }
  function renderStatus() {
    var s = $('#status'); if (!s) return;
    var n = RL.records(S).length;
    if (storageOk) s.textContent = n + ' answers saved in this browser' + (lastSaved ? ' (last at ' + lastSaved + ')' : '') + '. Still use Export my progress to send them.';
    else s.textContent = 'Warning: this browser cannot save automatically. A progress file is downloaded every ' + FALLBACK_EVERY + ' answers; keep those files and use Export my progress when you finish.';
    s.className = storageOk ? 'status' : 'status bad';
  }
  function renderAll() { renderTabs(); renderTab(); renderStatus(); }

  function onKey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z') && !RL.shouldIgnoreKey(e.target && e.target.tagName)) { e.preventDefault(); doUndo(); }
      return;
    }
    if (RL.shouldIgnoreKey(e.target && e.target.tagName)) return;
    var k = e.key, kl = k.length === 1 ? k.toLowerCase() : k, root = $('#main');
    if (kl === 'z') { doUndo(); e.preventDefault(); return; }
    if (tab === 'browse') { if (kl === '/' ) { var q = $('#q'); if (q) { q.focus(); e.preventDefault(); } } return; }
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
      var it = curItem('label'), im = it && IMG[it.id];
      if (im && im.faces[+kl - 1]) { selFace = im.faces[+kl - 1].id; renderTab(); }
      return;
    }
    if (map && map[kl]) { var b = $('#btn-' + map[kl]); if (b) { b.click(); e.preventDefault(); } }
  }

  function init() {
    restore();
    var nm = $('#reviewer'); nm.value = S.reviewer;
    function applyName(v, confirmChange) {
      if (v.trim() === String(S.reviewer).trim()) { S.reviewer = v; return true; }
      if (Object.keys(S.decisions).length) {
        if (!confirmChange) return false;
        if (!window.__review_noconfirm && !window.confirm('You already have answers saved under the name "' + S.reviewer + '". Change the name to "' + v.trim() + '"? (Only do this to correct a typo.)')) { nm.value = S.reviewer; return false; }
        Object.keys(S.decisions).forEach(function (k) { S.decisions[k].reviewer = v.trim(); });
      }
      S.reviewer = v; resetQueues(); persist(); renderAll();
      return true;
    }
    nm.oninput = function () { applyName(nm.value, false); };
    nm.onchange = function () { applyName(nm.value, true); };
    $('#btn-export').onclick = function () { if (requireName()) exportFiles(); };
    $('#file-import').onchange = function (e) {
      var f = e.target.files[0]; if (!f) return;
      var rd = new FileReader();
      rd.onload = function () {
        try {
          var p = RL.parseImport(rd.result), force = false;
          if (S.reviewer && p.reviewer && RL.reviewerKey(p.reviewer) !== RL.reviewerKey(S.reviewer)) {
            force = window.confirm('This file belongs to "' + p.reviewer + '" but you are "' + S.reviewer + '". Load it anyway?');
            if (!force) return;
          }
          var r = importText(rd.result, { force: force });
          setMsg('Loaded: ' + r.added + ' new, ' + r.updated + ' updated, ' + r.kept + ' already newer here, ' + r.foreign + ' skipped (other reviewer), ' + r.invalid + ' invalid.');
        } catch (err) { setMsg('Could not load that file: ' + err.message, true); }
        e.target.value = '';
      };
      rd.readAsText(f);
    };
    document.addEventListener('keydown', onKey);
    window.addEventListener('beforeunload', function (e) { if (!storageOk && S.unsaved > 0) { e.preventDefault(); e.returnValue = ''; } });
    renderAll();
    window.__review = {
      state: function () { return S; }, data: D, queue: queue, setReviewer: function (n) { nm.value = n; nm.onchange(); },
      setTab: function (t) { tab = t; resetItemUi(); renderAll(); }, current: function () { return tab; },
      cur: function () { return cur; }, exportTexts: exportTexts, importText: importText,
      resetState: function () { S = RL.newState(); S.reviewer = ''; cur = { pair: 0, label: 0, dup: 0, alias: 0 }; resetQueues(); try { localStorage.removeItem(STORE); } catch (e) {} nm.value = ''; renderAll(); },
      selFace: function () { return selFace; }, storageOk: function () { return storageOk; }
    };
  }
  init();
})();
