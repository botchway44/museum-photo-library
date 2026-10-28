/* Review page (web version of cv_experiments/js/review_app.js).
 * Storage layer replaced by the API client + save queue. Answers are applied to the screen first (optimistic) and
 * saved in the background; the indicator in the header says saved / saving / not saved yet. All text via textContent.
 */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, RL = window.ReviewLogic, WC = window.WebCore, L = window.AppLogic;
  var api = window.WebApi.createApi();
  var S = RL.newState(), SQ = null, me = null, params = { max_hops: 3, min_score: 0.3, weak_below: 0.3 };
  var TABS = WC.TASKS.concat([{ id: 'browse', title: 'Browse and comment' }]);
  var queues = {}, qItems = {}, cache = {}, detailsCache = {}, cur = { pair: 0, label: 0, dup: 0, alias: 0 };
  var tab = 'pair', showPhotos = false, detailsOn = false, drafts = {}, commentDrafts = {}, selFace = '', browseId = null, browseQuery = '', browseList = [], browseTotal = 0;
  var imgCache = {}, imgFail = {}, comments = {}, commentsLoaded = false, renderToken = 0, ready = false, loadError = '';
  var tickTimer = null;
  var SESSION_KEY = 'museum-review-session-v1';
  var sess = loadSession(), doneShown = {}, awaitingSaved = false, toastTimer = null, wantItem = null;

  function loadSession() {
    try { var j = JSON.parse(sessionStorage.getItem(SESSION_KEY) || 'null'); if (j && typeof j === 'object' && j.start) return j; } catch (e) { /* none */ }
    return L.newSession(Date.now());
  }
  function saveSession() { try { sessionStorage.setItem(SESSION_KEY, JSON.stringify(sess)); } catch (e) { /* memory only */ } }
  function taskTitle(id) { var t = tabCfg(id); return t ? t.title : id; }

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
    var f = fields || {}, k0 = dkey(task, itemId), old = S.decisions[k0];
    var rec = { task: task, item_id: itemId, decision: decision, note: drafts[k0] !== undefined ? drafts[k0] : (old ? old.note : ''), face_id: f.face_id, corrected_name: f.corrected_name };
    var r, before = RL.progress(S, task, itemsOf(task)).done;
    try { r = RL.setDecision(S, rec, null, ''); } catch (e) { setMsg(String(e.message), true); return false; }
    saveRecord(r);
    delete drafts[dkey(task, itemId)];
    sess = L.sessionAdd(sess, task, decision); saveSession();
    var after = RL.progress(S, task, itemsOf(task)).done, mark = L.milestone(before, after, itemsOf(task).length);
    awaitingSaved = true;
    showToast('Saving...', false);
    if (mark && mark < 100) celebrate(mark === 50 ? 'Halfway through \u201c' + taskTitle(task) + '\u201d.' : (mark === 25 ? 'A quarter of \u201c' : 'Three quarters of \u201c') + taskTitle(task) + '\u201d done.');
    return true;
  }
  // small, quiet feedback: a pill at the bottom ("Saving..." then "Saved" with an Undo button) and an occasional note at a milestone
  function showToast(text, saved) {
    var t = $('#rtoast');
    if (!t) return;
    C.clear(t);
    if (saved) t.append(el('span', { class: 'tick', 'aria-hidden': 'true' }, '\u2713'));
    t.append(el('span', 0, text));
    var u = el('button', { type: 'button', id: 'toast-undo' }, 'Undo');
    u.addEventListener('click', doUndo);
    t.append(u);
    t.classList.add('show');
    clearTimeout(toastTimer);
    if (saved) toastTimer = setTimeout(function () { t.classList.remove('show'); }, 3500);
  }
  function hideToast() { var t = $('#rtoast'); if (t) t.classList.remove('show'); awaitingSaved = false; }
  function celebrate(text) {
    var old = $('#milestone'); if (old) old.remove();
    var m = el('div', { class: 'milestone', id: 'milestone', role: 'status' });
    m.append(el('span', { class: 'tick', 'aria-hidden': 'true' }, '\u2713'), document.createTextNode(text));
    document.body.append(m);
    setTimeout(function () { m.remove(); }, 3200);
  }
  function advance(task) {
    var q = itemsOf(task), n = RL.nextUndecided(S, task, q, cur[task] + 1);
    if (n >= 0) cur[task] = n;
    else doneShown[task] = true;
    resetItemUi();
  }
  function decideAndAdvance(task, itemId, decision, fields) {
    if (decide(task, itemId, decision, fields)) { advance(task); renderAll(); }
  }
  function doUndo() {
    var undone = S.undo.length ? S.undo[S.undo.length - 1] : null, undoneRec = undone ? S.decisions[undone.k] : null;
    var k = RL.undo(S);
    if (!k) { setMsg('Nothing to undo.'); return; }
    var task = k.split('|')[0], id = k.slice(task.length + 1), rec = S.decisions[k];
    if (undoneRec) { sess = L.sessionUndo(sess, task, undoneRec.decision); saveSession(); }
    doneShown[task] = false; hideToast();
    if (rec) SQ.enqueue({ op: 'put', task: task, id: id, body: WC.toBody(rec, new Date().toISOString()) });
    else SQ.enqueue({ op: 'delete', task: task, id: id });
    tab = task;
    var q = ids(task);
    for (var i = 0; i < q.length; i++) if (q[i] === id) cur[task] = i;
    resetItemUi(); renderAll();
    setMsg('Undid your last answer.'); updateSessionLine();
  }
  function resetItemUi() { detailsOn = false; selFace = ''; setMsg(''); }

  // ---------------------------------------------------------------- fitting: everything for one question must fit on one screen (no page scrolling)
  // Pictures are sized from the room that is left (their box, a flex item) and the picture's own shape (applogic.fitInside / bestGrid), and
  // sized again whenever the window or the layout changes. The size is set from script (allowed by the strict style policy).
  var fits = [];
  function fitAdd(box, target, aspect) { fits.push({ box: box, target: target, aspect: aspect || 1 }); }
  function gridAdd(box, cells) { fits.push({ box: box, grid: cells }); }
  function layoutFits() {
    fits.forEach(function (f) {
      if (!f.box.isConnected) return;
      var W = f.box.clientWidth, H = f.box.clientHeight, d;
      if (f.grid) {
        var g = L.bestGrid(f.grid.length, W - 2, H - 2, 4 / 3, 8, 96);
        f.box.classList.toggle('scrolls', g.scroll);
        f.grid.forEach(function (c) {
          c.cell.style.width = g.w + 'px'; c.cell.style.height = g.h + 'px';
          d = L.fitInside(g.w, g.h, c.aspect); c.target.style.width = d.w + 'px'; c.target.style.height = d.h + 'px';
        });
      } else {
        d = L.fitInside(W, H, f.aspect); f.target.style.width = d.w + 'px'; f.target.style.height = d.h + 'px';
      }
    });
  }
  function cell(target, aspect, caption, tag) {
    var c = el(tag || 'div', { class: 'cell' }), pb = el('div', { class: 'pbox' });
    pb.append(target);
    fitAdd(pb, target, aspect);
    c.append(pb);
    if (caption) c.append(caption);
    return c;
  }
  function capLine(text, album, size) {
    var d = el('div', { class: 'capline' });
    if (text) d.append(el('span', { class: 'capname' }, text));
    if (album) d.append(el('span', { class: 'tag album' }, 'Album folder: ' + album));
    if (size) d.append(el('span', { class: 'tag' }, size));
    return d;
  }
  function question(root, text) { root.append(el('p', { class: 'qline' }, text)); }

  // ---------------------------------------------------------------- shared widgets
  function photoAspect(imageId) { var im = imgCache[imageId]; return im && im.w && im.h ? im.w / im.h : 4 / 3; }
  function photo(item, imageId, hlFaces, opts) {
    opts = opts || {};
    var im = meta(item, imageId), w = el('div', { class: 'wrap' });
    var inner = el('div', { class: 'zoominner' });
    var img = el('img', { src: WC.mediaUrl('thumb', imageId), alt: 'photograph' });
    img.addEventListener('error', function () { img.alt = '(photo not available)'; });
    inner.append(img);
    w.append(inner);
    if (window.Viewer) window.Viewer.attach(w, inner, { label: 'photograph' });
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
      inner.append(b);
    });
    return w;
  }
  // a photo in its own box, ready to be a flex item of a stage
  function photoCell(item, imageId, hlFaces, opts, caption) {
    var w = photo(item, imageId, hlFaces, opts);
    return cell(w, photoAspect(imageId), caption);
  }
  function decisionRow(task, item, defs, getFields) {
    var row = el('div', { class: 'row answers', role: 'group', 'aria-label': 'Your answer', 'data-n': String(defs.length) }), rec = S.decisions[dkey(task, item.id)];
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
  // the note lives in a popup; the text is kept in `drafts` so closing it by accident loses nothing, and it is sent with the answer
  function noteBox(task, item) {
    var k = dkey(task, item.id), rec = S.decisions[k];
    var lab = el('label', { class: 'lbl', for: 'note' }, 'Note (optional, e.g. why you are unsure)');
    var t = el('textarea', { id: 'note', rows: 5 });
    t.value = drafts[k] !== undefined ? drafts[k] : (rec ? rec.note : '');
    t.addEventListener('input', function () { drafts[k] = t.value; });
    var wrap = el('div', { class: 'notewrap' });
    wrap.append(lab, t);
    return wrap;
  }
  function noteHasText(task, item) { var k = dkey(task, item.id), rec = S.decisions[k]; return !!(drafts[k] !== undefined ? drafts[k] : (rec ? rec.note : '')); }
  function openNote() {
    var task = tab, id = curId(task), it = id && cache[dkey(task, id)];
    if (!it || !window.AppNav || document.querySelector('.overlay')) return;
    var k = dkey(task, id);
    window.AppNav.openDialog('note-title', function (box) {
      box.append(el('h2', { id: 'note-title' }, 'Your note on this item'), noteBox(task, it));
      box.append(el('p', { class: 'help' }, 'Your note is kept if you close this by accident. It is saved with your answer.'));
      var row = el('div', { class: 'row' });
      row.append(btn('Done', 'btn-note-done', 'primary', function () { window.AppNav.closeDialog(); }));
      box.append(row);
    }, function () {
      var r = S.decisions[k];
      if (r && drafts[k] !== undefined && drafts[k] !== r.note) {   // already answered: the note is saved now
        saveRecord(RL.setDecision(S, { task: task, item_id: id, decision: r.decision, note: drafts[k], face_id: r.face_id, corrected_name: r.corrected_name }, null, ''));
        renderTabs();
      }
      if (ready && tab === task) renderTab();
    });
    var n = $('#note'); if (n) n.focus();
  }
  function goTo(task, delta) {
    var q = ids(task); if (!q.length) return;
    doneShown[task] = false;
    cur[task] = (cur[task] + delta + q.length) % q.length; resetItemUi(); renderTab();
  }
  var DETAIL_LABELS = { score: 'Similarity score', prov: 'Where this pair came from', rank: 'Rank', bin: 'Score band', src: 'Source', sn: 'Same-name flag' };
  function detailLines(d) {
    return Object.keys(d || {}).map(function (k) { return (DETAIL_LABELS[k] || k) + ': ' + (typeof d[k] === 'number' && k === 'score' ? d[k].toFixed(3) : String(d[k])); });
  }
  function detailsPanel(task, item) {
    var d = el('div', { class: 'details', id: 'details-panel' });
    d.append(el('div', 0, 'Details were opened for this item; your answer to it will be set aside in the analysis.'));
    var dd = detailsCache[dkey(task, item.id)];
    if (dd) detailLines(dd).forEach(function (l) { d.append(el('div', 0, l)); }); else d.append(el('div', { class: 'loading' }, 'Loading details...'));
    return d;
  }
  function detailsButton(task, item) {
    var b = tbtn(detailsOn ? 'Hide details' : 'Details', 'btn-details', function () {
      detailsOn = !detailsOn;
      if (detailsOn) {
        RL.markDetails(S, task, item.id);
        var rec = S.decisions[dkey(task, item.id)];     // already answered: record that details were used
        if (rec) saveRecord(RL.setDecision(S, { task: task, item_id: item.id, decision: rec.decision, note: rec.note, face_id: rec.face_id, corrected_name: rec.corrected_name }, null, ''));
        var k = dkey(task, item.id);
        if (!detailsCache[k]) api.item(task, item.id, true).then(function (j) { var d = {}; Object.keys(DETAIL_LABELS).forEach(function (f) { if (j[f] !== undefined) d[f] = j[f]; }); detailsCache[k] = d; renderTab(); }, function (e) { setMsg('Could not load the details: ' + e.message, true); });
      }
      renderTab();
    }, 'I; not needed');
    b.setAttribute('aria-expanded', detailsOn ? 'true' : 'false');
    return b;
  }
  // ONE control bar at the bottom of every task page (same component everywhere):
  //   row 1: the answer buttons, one centred group, equal size;  row 2: [Back][Next][Undo] | progress | extras and [?]
  function toolbar(left, mid, right) {
    var t = el('div', { class: 'toolbar' }), l = el('div', { class: 'tbl' }), m = el('div', { class: 'tbm' }), r = el('div', { class: 'tbr' });
    left.forEach(function (x) { l.append(x); }); mid.forEach(function (x) { m.append(x); }); right.forEach(function (x) { r.append(x); });
    t.append(l, m, r);
    return t;
  }
  function tbtn(label, id, fn, title) {
    var b = el('button', { id: id, type: 'button', class: 'b ghost tb' }, label);
    if (title) { b.setAttribute('title', title); b.setAttribute('aria-label', label + ' (' + title + ')'); }
    b.addEventListener('click', fn);
    return b;
  }
  function keysButton() { return tbtn('?', 'btn-keys', function () { if (window.AppNav) window.AppNav.openShortcuts(); }, 'Keyboard shortcuts'); }
  function sessionSpan() { return el('span', { class: 'sessionline', id: 'sessionline', 'aria-live': 'off' }, sess.n ? L.sessionText(sess, Date.now()) : ''); }
  function progressBar(pct) {
    var b = el('span', { class: 'tbar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(pct), 'aria-label': 'Answered in this task' }), i = el('i');
    i.style.width = pct + '%'; b.append(i);
    return b;
  }
  function ctlHint() { return el('p', { class: 'ctlhint' }, 'Not sure? Press Not sure or Skip: there are no wrong answers.'); }
  function taskBottom(root, task, item, defs, getFields, extras) {
    var q = ids(task), rec = S.decisions[dkey(task, item.id)], pr = RL.progress(S, task, itemsOf(task));
    var ctl = el('div', { class: 'ctl' });
    ctl.append(decisionRow(task, item, defs, getFields));
    if (detailsOn) { var dr = el('div', { class: 'drawers' }); dr.append(detailsPanel(task, item)); ctl.append(dr); }
    var pos = el('span', { class: 'pos', id: 'pos' }, 'Item ' + (Math.min(cur[task], q.length - 1) + 1) + ' of ' + q.length + ' \u00b7 ' + (rec ? 'your answer: ' + rec.decision.replace(/_/g, ' ') : 'not answered yet'));
    var right = (extras || []).slice();
    if (task === 'pair' || task === 'dup') right.push(detailsButton(task, item));
    right.push(tbtn(noteHasText(task, item) ? 'Note' : 'Add a note', 'btn-note', openNote, 'N'), keysButton());
    ctl.append(toolbar([tbtn('Back', 'btn-prev', function () { goTo(task, -1); }, 'left arrow'), tbtn('Next', 'btn-next', function () { goTo(task, 1); }, 'right arrow'), tbtn('Undo', 'btn-undo', doUndo, 'Z')],
                       [pos, progressBar(L.percent(pr.done, pr.total)), sessionSpan()], right), ctlHint());
    root.append(ctl);
  }

  // ---------------------------------------------------------------- task renderers (item already loaded)
  function renderPair(root, it) {
    question(root, showPhotos ? 'Do these two photographs show the SAME person (the boxed face)? Judge from the faces. If you cannot tell, say so: that is a useful answer.'
                              : 'Do these two faces show the SAME person? They may be of different ages, in different clothes or photo styles. If you cannot tell, say so: that is a useful answer.');
    var st = el('div', { class: showPhotos ? 'stage photos' : 'stage pairrow' });
    if (!showPhotos) {
      [it.fa, it.fb].forEach(function (f, k) {
        var zf = el('div', { class: 'zoomfig' }), zin = el('div', { class: 'zoominner' });
        zin.append(el('img', { src: WC.mediaUrl('crop', f), alt: 'Face ' + (k + 1) }));
        zf.append(zin);
        if (window.Viewer) window.Viewer.attach(zf, zin, { label: 'face ' + (k + 1) });
        var cap = el('figcaption', { class: 'capline' });
        cap.append(el('span', { class: 'capname' }, 'Face ' + (k + 1)));
        var alb = k === 0 ? it.aa : it.ab;
        if (alb) cap.append(el('span', { class: 'tag album' }, 'Album folder: ' + alb));
        st.append(cell(zf, 1, cap, 'figure'));
      });
    } else {
      [[it.ia, it.fa, it.aa], [it.ib, it.fb, it.ab]].forEach(function (p, k) { st.append(photoCell(it, p[0], [p[1]], null, capLine('Photograph ' + (k + 1), p[2]))); });
    }
    root.append(st);
    taskBottom(root, 'pair', it, [
      { decision: 'same', label: 'Same person ', cls: 'good', key: 'S' },
      { decision: 'different', label: 'Different people ', cls: 'bad', key: 'D' },
      { decision: 'cant_tell', label: 'Not sure ', cls: '', key: 'C' },
      { decision: 'skip', label: 'Skip for now ', cls: 'ghost', key: 'K' }
    ], null, [tbtn(showPhotos ? 'Show faces' : 'Full photos', 'btn-photos', function () { showPhotos = !showPhotos; renderTab(); }, 'P')]);
  }
  function renderLabel(root, it) {
    var im = meta(it, it.id), rec = S.decisions[dkey('label', it.id)], nf = im && im.faces ? im.faces.length : (it.nf || 0);
    if (!selFace && rec && rec.face_id) selFace = rec.face_id;
    if (!selFace && im && im.faces && im.faces.length === 1) selFace = im.faces[0].id;
    question(root, 'The file name of this photo says who it shows. Is that name right? If there are several faces, click the face that belongs to the name (or press its number).');
    var st = el('div', { class: 'stage single' });
    st.append(photoCell(it, it.id, null, { all: true, sel: selFace, onBox: function (f) { selFace = f.id; renderTab(); } }));
    var side = el('aside', { class: 'side', 'aria-label': 'The name to check' });
    var nm = el('div', { class: 'bigname' });
    nm.append(document.createTextNode('File name says: '), el('b', 0, it.name));
    if (it.unc) nm.append(el('span', { class: 'tag' }, '  (the file name itself was marked uncertain)'));
    if (it.kind && it.kind !== 'single') nm.append(el('span', { class: 'tag' }, '  (looks like a caption for several people or a surname only)'));
    side.append(nm);
    if (it.album) side.append(el('div', { class: 'tag album' }, 'Album folder: ' + it.album));
    if (nf > 1) side.append(el('p', { class: 'tag', id: 'facehint' }, selFace ? 'Selected face: ' + (im.faces.map(function (f) { return f.id; }).indexOf(selFace) + 1) : 'Click the face that matches the name.'));
    if (nf === 0) side.append(el('p', { class: 'tag' }, 'No face was found in this photo by the computer.'));
    var cn = el('input', { id: 'corrected', type: 'text' });
    cn.value = rec ? rec.corrected_name : '';
    side.append(el('label', { class: 'lbl', for: 'corrected' }, 'Corrected name (only if the name is wrong)'), cn);
    st.append(side);
    root.append(st);
    var need = function (decision) {
      if (decision === 'correct' && nf > 1 && !selFace) { setMsg('Please click the face that belongs to this name first (or press Not sure or Skip).', true); return null; }
      return { face_id: (decision === 'correct' || decision === 'wrong') ? selFace : '', corrected_name: decision === 'wrong' ? $('#corrected').value : '' };
    };
    taskBottom(root, 'label', it, [
      { decision: 'correct', label: 'Name is correct ', cls: 'good', key: 'Y' }, { decision: 'wrong', label: 'Name is wrong ', cls: 'bad', key: 'W' },
      { decision: 'unsure', label: 'Not sure ', cls: '', key: 'U' }, { decision: 'skip', label: 'Skip for now ', cls: 'ghost', key: 'K' }], need);
  }
  function renderDup(root, it) {
    question(root, 'Same photograph? “Same exposure” = the same picture (a copy, scan, crop or re-photograph). “Same sitting” = same people, same session, but another frame or pose. “Different photo” = unrelated.');
    var st = el('div', { class: 'stage photos big' });
    [[it.a, it.aa], [it.b, it.ab]].forEach(function (p2) {
      var im = meta(it, p2[0]);
      st.append(photoCell(it, p2[0], null, { all: true }, capLine('', p2[1], im && im.w ? im.w + ' x ' + im.h + ' px' : '')));
    });
    root.append(st);
    taskBottom(root, 'dup', it, [
      { decision: 'same_exposure', label: 'Same exposure ', cls: 'good', key: 'E' },
      { decision: 'same_sitting', label: 'Different exposure, same sitting ', cls: '', key: 'T' },
      { decision: 'different', label: 'Different photo ', cls: 'bad', key: 'D' },
      { decision: 'unsure', label: 'Not sure ', cls: '', key: 'U' },
      { decision: 'skip', label: 'Skip for now ', cls: 'ghost', key: 'K' }
    ]);
  }
  function renderAlias(root, it) {
    question(root, 'Two spellings of a name appear in the file names. Do they refer to the SAME person (a nickname, title, middle name, a misspelling)? The photos filed under each spelling are shown to help.');
    var st = el('div', { class: 'stage cols' });
    [[it.na, it.ia, it.aa || []], [it.nb, it.ib, it.ab || []]].forEach(function (c) {
      var col = el('div', { class: 'col' });
      col.append(el('h3', 0, c[0]));
      if (!c[1] || !c[1].length) col.append(el('div', { class: 'tag' }, 'No photos found.'));
      var gbox = el('div', { class: 'agrid' }), cells = [];
      (c[1] || []).forEach(function (id, n) {
        var gc = el('div', { class: 'gcell' }), w = photo(it, id, null, { all: true });
        gc.append(w);
        gbox.append(gc);
        cells.push({ cell: gc, target: w, aspect: photoAspect(id) });
        if (c[2][n]) gc.setAttribute('title', 'Album folder: ' + c[2][n]);
      });
      if (cells.length) { gridAdd(gbox, cells); col.append(gbox); }
      var albums = (c[2] || []).filter(function (x, n, a) { return x && a.indexOf(x) === n; });
      if (albums.length) col.append(el('div', { class: 'tag album' }, 'Album folder' + (albums.length > 1 ? 's' : '') + ': ' + albums.join('; ')));
      st.append(col);
    });
    root.append(st);
    taskBottom(root, 'alias', it, [
      { decision: 'same', label: 'Same person ', cls: 'good', key: 'S' },
      { decision: 'different', label: 'Different people ', cls: 'bad', key: 'D' },
      { decision: 'unsure', label: 'Not sure ', cls: '', key: 'U' },
      { decision: 'skip', label: 'Skip for now ', cls: 'ghost', key: 'K' }
    ]);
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
      var bar = el('div', { class: 'row browsebar' });
      var lab = el('label', { class: 'lbl', for: 'q' }, 'Search by name or file name');
      var q = el('input', { id: 'q', type: 'search' });
      q.value = browseQuery;
      var timer = null;
      q.addEventListener('input', function () {
        browseQuery = q.value; clearTimeout(timer);
        timer = setTimeout(function () { loadBrowse().then(renderGrid, function (e) { setMsg('Search failed: ' + e.message, true); }); }, 250);
      });
      bar.append(lab, q, el('span', { id: 'count', class: 'tag' }));
      question(root, 'Look around the collection. Names are provisional (from file names) and “looks like” lists are computer suggestions, not facts. Finish the other tasks first so these lists do not influence your answers there. Select a photo to comment on it or flag a problem.');
      root.append(bar, el('div', { id: 'grid', class: 'grid gridscroll' }));
      renderGrid();
      return;
    }
    var im = imgCache[browseId];
    if (!im) { root.append(el('p', 0, 'Photo not found.')); root.append(btn('< back to all photos', 'btn-browseback', 'ghost', function () { browseId = null; renderTab(); })); return; }
    var st = el('div', { class: 'stage single browsedetail' });
    st.append(photoCell(im, im.id, null, { all: true }));
    var side = el('aside', { class: 'side wide', 'aria-label': 'About this photograph' });
    side.append(el('h3', 0, im.file), el('div', { class: 'tag' }, 'category: ' + (im.cat || '') + (im.album ? ' | album folder: ' + im.album : '') + (im.lead ? ' | file name says (provisional): ' + im.lead : '')));
    var faces = im.faces || [];
    if (im.blind_locked) side.append(el('p', { class: 'tag' }, 'The computer boxes for this photo are hidden: it belongs to the blind face-labelling subset. Annotate it under Face labelling first.'));
    else if (!faces.length) side.append(el('p', 0, 'No faces were detected in this photo.'));
    faces.forEach(function (f, k) {
      side.append(el('h4', 0, 'Face ' + (k + 1) + ' (detector confidence ' + f.score + ')'));
      if (!(f.sug || []).length) side.append(el('div', 0, 'No suggestions.'));
      (f.sug || []).forEach(function (s) {
        var p = el('div', { class: 'sug' });
        p.append(el('span', 0, 'looks like ' + s.name + ' (' + s.score + ') - via '), browseLink(s.img), el('span', { class: 'tag' }, '  suggestion, not confirmed; similarity, not probability'));
        side.append(p);
      });
    });
    if (!im.blind_locked) side.append(el('h4', 0, 'Photos connected by “looks like” hops (at most ' + params.max_hops + ' hops, similarity >= ' + params.min_score + ')'));
    if (!im.blind_locked && !(im.chain || []).length) side.append(el('div', 0, 'None.'));
    var ch = el('div', { class: 'chain' });
    (im.chain || []).forEach(function (h) {
      var s = el('div');
      s.append(browseLink(h.img), el('span', { class: 'tag' }, ' hop ' + h.hop + ', similarity ' + h.score + (h.via ? ', via ' : '')));
      if (h.via) s.append(browseLink(h.via));
      if (h.weak) s.append(el('span', { class: 'weak' }, ' [weak chain: a link on it scores below ' + params.weak_below + ']'));
      ch.append(s);
    });
    side.append(ch);
    st.append(side);
    root.append(st);
    // comment and flag: one button opens a popup (text kept if it is closed by accident)
    var cm = comments[im.id] || {};
    function openComment() {
      if (!window.AppNav || document.querySelector('.overlay')) return;
      var dft = commentDrafts[im.id] || { c: cm.comment || '', t: cm.flag_extra || 'missing_face', n: cm.flag ? (cm.flag_note || '') : '' }, refs = {};
      window.AppNav.openDialog('cm-title', function (box) {
        box.append(el('h2', { id: 'cm-title' }, 'Comment on, or flag, this photo'));
        var ct = el('textarea', { id: 'comment', rows: 4 });
        ct.value = dft.c;
        var fs = el('select', { id: 'flagtype' });
        [['missing_face', 'A face is missing (not boxed)'], ['wrong_box', 'A box is in the wrong place or is not a face'], ['other', 'Something else (say what in the note)']].forEach(function (o) { fs.append(el('option', { value: o[0] }, o[1])); });
        fs.value = dft.t;
        var fn = el('input', { id: 'flagnote', type: 'text' });
        fn.value = dft.n;
        refs.ct = ct; refs.fs = fs; refs.fn = fn;
        box.append(el('label', { class: 'lbl', for: 'comment' }, 'Your comment on this photo'), ct,
                   el('label', { class: 'lbl', for: 'flagtype' }, 'Flag a problem: kind of problem'), fs,
                   el('label', { class: 'lbl', for: 'flagnote' }, 'Flag note (optional)'), fn,
                   el('p', { class: 'help' }, 'What you type is kept if you close this by accident.'));
        var row = el('div', { class: 'row' });
        function save(flag, msg) {
          var body = { comment: ct.value, flag: flag, flag_note: flag ? fn.value : '', flag_extra: flag ? fs.value : '' };
          comments[im.id] = body;
          delete commentDrafts[im.id]; refs.saved = true;
          SQ.enqueue({ key: 'comment|' + im.id, op: 'comment', task: 'comment', id: im.id, body: body });
          window.AppNav.closeDialog();
          setMsg(msg); renderAll();
        }
        row.append(btn('Save comment', 'btn-comment', 'good', function () { save(!!cm.flag, 'Comment saved.'); }));
        row.append(btn(cm.flag ? 'Update flag' : 'Flag this photo', 'btn-flag', 'bad', function () { save(true, 'Photo flagged.'); }));
        if (cm.flag) row.append(btn('Remove flag', 'btn-unflag', 'ghost', function () { save(false, 'Flag removed.'); }));
        row.append(btn('Close', 'btn-comment-close', 'ghost', function () { window.AppNav.closeDialog(); }));
        box.append(row);
      }, function () { if (!refs.saved && refs.ct) commentDrafts[im.id] = { c: refs.ct.value, t: refs.fs.value, n: refs.fn.value }; });
      var c0 = $('#comment'); if (c0) c0.focus();
    }
    var ctl = el('div', { class: 'ctl' }), row1 = el('div', { class: 'row answers', 'data-n': '1' });
    row1.append(btn('Comment or flag this photo', 'btn-commentbox', 'primary', openComment));
    ctl.append(row1, toolbar([tbtn('Back to all photos', 'btn-browseback', function () { browseId = null; renderTab(); }), tbtn('Undo', 'btn-undo', doUndo, 'Z')],
                             [el('span', { class: 'pos', id: 'pos' }, (comments[im.id] && (comments[im.id].comment || comments[im.id].flag)) ? 'You have written a note on this photo' : 'No note on this photo yet'), sessionSpan()],
                             [keysButton()]));
    root.append(ctl);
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

  // ---------------------------------------------------------------- "you are done with this set"
  function renderDone(root, task) {
    var t = RL.tally(S, task), total = ids(task).length;
    var notSure = (t.skip || 0) + (t.unsure || 0) + (t.cant_tell || 0);
    var wrap = el('div', { class: 'stage donestage' });
    var card = el('div', { class: 'donecard', id: 'donecard' });
    card.append(el('h2', { id: 'done-title', tabindex: '-1' }, '✓ You have finished “' + taskTitle(task) + '”'));
    card.append(el('p', 0, 'Thank you. All ' + total + ' items in this task now have an answer' + (notSure ? ', ' + notSure + ' of them marked “not sure” or skipped. That is fine: an honest “not sure” is a useful answer.' : '.')));
    var g = el('div', { class: 'sumgrid' });
    [[String(total), 'items answered'], [String(notSure), 'not sure or skipped'], [String(sess.n || 0), 'answers this session']].forEach(function (x) {
      var d = el('div'); d.append(el('b', 0, x[0]), el('span', 0, x[1])); g.append(d);
    });
    card.append(g);
    var row = el('div', { class: 'row' });
    row.append(el('a', { class: 'b primary', id: 'btn-home', href: 'home.html' }, 'Back to Home'));
    var other = WC.taskIds().filter(function (x) { return x !== task && RL.nextUndecided(S, x, itemsOf(x), 0) >= 0; })[0];
    if (other) row.append(btn('Next: ' + taskTitle(other), 'btn-next-task', 'good', function () { tab = other; resetItemUi(); renderAll(); }));
    row.append(btn('Look back at my answers', 'btn-lookback', 'ghost', function () { doneShown[task] = false; cur[task] = 0; resetItemUi(); renderTab(); }));
    row.append(btn('Undo last answer', 'btn-undo', 'ghost', doUndo, 'Z'));
    card.append(row);
    wrap.append(card);
    root.append(wrap);
    var mm = $('#milestone'); if (mm) mm.remove();
    var h = $('#done-title'); if (h) h.focus();
  }

  // ---------------------------------------------------------------- shell
  function syncPage() {
    if (window.AppNav) window.AppNav.setCurrent('task:' + tab);
    try { history.replaceState(null, '', 'review.html?task=' + encodeURIComponent(tab)); } catch (e) { /* ignore */ }
    document.title = taskTitle(tab) + ' - Museum photo review';
  }
  function updateSessionLine() { var s = $('#sessionline'); if (s) s.textContent = L.sessionText(sess, Date.now()); }
  function renderTab() {
    var root = $('#main'), token = ++renderToken;
    C.clear(root);
    fits = [];
    if (loadError) { root.append(el('p', { class: 'err' }, loadError)); return; }
    if (!ready) { root.append(el('p', { class: 'loading' }, 'Loading your tasks...')); return; }
    if (tab === 'browse') {
      var go = function () { if (token === renderToken) { C.clear(root); fits = []; renderBrowse(root); layoutFits(); } };
      if (!commentsLoaded) {
        root.append(el('p', { class: 'loading' }, 'Loading photos...'));
        Promise.all([api.comments().then(function (j) { comments = (j && j.comments) || {}; commentsLoaded = true; }), loadBrowse()]).then(go, function (e) { if (token === renderToken) { C.clear(root); root.append(el('p', { class: 'err' }, 'Could not load the photos: ' + e.message)); } });
      } else if (!browseList.length && !browseQuery) loadBrowse().then(go, go);
      else { renderBrowse(root); layoutFits(); }
      return;
    }
    if (doneShown[tab]) { renderDone(root, tab); return; }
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
    layoutFits();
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
  function showWhy() { if (window.Why) window.Why.mount($('#why'), tab); }
  function renderAll() { renderTabs(); renderTab(); showWhy(); if (ready) { syncPage(); updateSessionLine(); } }

  function onSaveStatus(st) {
    var v = WC.saveView(st, navigator.onLine !== false, Date.now()), box = $('#savebox');
    if (box) { box.textContent = v.text; box.className = 'savebox ' + v.cls; }
    var off = $('#offline'); if (off) off.classList.toggle('hidden', navigator.onLine !== false && !(st.state === 'retrying' && st.netdown));
    var aw = $('#authwarn'); if (aw) aw.classList.toggle('hidden', st.state !== 'paused');
    if (awaitingSaved) {
      if (st.state === 'idle' && !st.pending) { awaitingSaved = false; showToast('Saved', true); }
      else if (st.state === 'failed' || st.state === 'paused' || st.state === 'retrying') hideToast();
    }
    if (st.state === 'retrying' && !tickTimer) tickTimer = setInterval(function () { onSaveStatus(SQ.status()); }, 1000);
    if (st.state !== 'retrying' && tickTimer) { clearInterval(tickTimer); tickTimer = null; }
  }

  function onKey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z') && !RL.shouldIgnoreKey(e.target && e.target.tagName)) { e.preventDefault(); doUndo(); }
      return;
    }
    if (RL.shouldIgnoreKey(e.target && e.target.tagName) || document.querySelector('.overlay')) return;
    if (!ready) return;
    var k = e.key, kl = k.length === 1 ? k.toLowerCase() : k;
    if (kl === 'z') { doUndo(); e.preventDefault(); return; }
    if (tab === 'browse') { if (kl === 'c' && $('#btn-commentbox')) { $('#btn-commentbox').click(); e.preventDefault(); return; } if (kl === '/') { var q = $('#q'); if (q) { q.focus(); e.preventDefault(); } } return; }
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
    if (kl === 'n' && $('#btn-note')) { e.preventDefault(); openNote(); return; }
    if (tab === 'label' && /^[1-9]$/.test(kl)) {
      var id = curId('label'), it = id && cache[dkey('label', id)], im = it && meta(it, id);
      if (im && im.faces && im.faces[+kl - 1]) { selFace = im.faces[+kl - 1].id; renderTab(); }
      return;
    }
    if (map && map[kl]) { var b = $('#btn-' + map[kl]); if (b) { b.click(); e.preventDefault(); } }
  }

  function shortcuts() {
    var per = {
      pair: [['S', 'Same person'], ['D', 'Different people'], ['C', 'Not sure'], ['K', 'Skip for now'], ['P', 'Show or hide the full photographs']],
      label: [['Y', 'Name is correct'], ['W', 'Name is wrong'], ['U', 'Not sure'], ['K', 'Skip for now'], ['1 / 2 / 3', 'Choose the face (by number) that goes with the name']],
      dup: [['E', 'Same exposure (the same picture)'], ['T', 'Different exposure, same sitting'], ['D', 'Different photograph'], ['U', 'Not sure'], ['K', 'Skip for now']],
      alias: [['S', 'Same person'], ['D', 'Different people'], ['U', 'Not sure'], ['K', 'Skip for now']],
      browse: [['/', 'Jump to the search box']]
    };
    var out = [{ h: tab === 'browse' ? 'Browsing' : taskTitle(tab), rows: per[tab] || [] }];
    if (tab !== 'browse') out.push({ h: 'Moving around and notes', rows: [['\u2190 / \u2192', 'Previous or next item'], ['Z', 'Undo your last answer'], ['N', 'Write a note'], ['I', 'Show details (not needed, and your answer is then set aside)']] });
    out.push({ h: 'Photographs', rows: [['+ / -', 'Zoom in or out on the picture you last pointed at'], ['0', 'Show the whole picture again'], ['Ctrl / Cmd + scroll', 'Zoom at the pointer'], ['Double-click', 'Zoom in or out'], ['Drag', 'Move a zoomed picture']] });
    return out;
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
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', layoutFits);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(layoutFits).observe($('#main'));
    if (window.Why) window.Why.ready(showWhy);
    if (window.AppNav) window.AppNav.setShortcuts(shortcuts);
    var qp = null;
    try { qp = new URLSearchParams(location.search); } catch (e) { qp = null; }
    var wantTask = qp && qp.get('task');
    wantItem = qp && qp.get('item');
    if (wantTask && TABS.some(function (t) { return t.id === wantTask; })) tab = wantTask;
    window.addEventListener('beforeunload', function (e) { if (SQ && SQ.status().pending) { e.preventDefault(); e.returnValue = ''; } });
    renderAll();
    api.me().then(function (m) {
      me = m;
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/review.html')); return null; }
      S.reviewer = m.user.username;
      $('#who').textContent = 'Signed in as ' + (m.user.display_name || m.user.username);
      SQ = window.SaveQueue.createSaveQueue({ api: api, userId: m.user.id, onChange: onSaveStatus });
      var restored = SQ.restore();
      onSaveStatus(SQ.status());
      return api.packageInfo().then(function (p) { if (p && p.params) Object.keys(params).forEach(function (k) { if (p.params[k] !== undefined) params[k] = p.params[k]; }); }, function () {})
        .then(function () { return Promise.all(WC.taskIds().map(function (t) { return api.queue(t).then(function (j) { applyServerQueue(t, j); }); })); })
        .then(function () {
          applyPending();
          WC.taskIds().forEach(function (t) { var n = RL.nextUndecided(S, t, itemsOf(t), 0); cur[t] = n >= 0 ? n : 0; });
          if (wantTask && wantItem && ids(wantTask).indexOf(wantItem) >= 0) cur[wantTask] = ids(wantTask).indexOf(wantItem);   // Home: jump to the next unanswered item
          if (wantTask) return null;
          // no task in the address: reopen the task worked on last (the server knows it from the newest answer); any failure keeps the first tab
          return api.overview().then(function (o) { if (o && WC.validTask(o.last_task)) tab = o.last_task; }, function () {});
        })
        .then(function () {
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
