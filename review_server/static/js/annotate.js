/* Face labelling page (web version of cv_experiments/js/annotate_app.js).
 * All box maths, state transitions and undo come from AnnMath (verbatim copy of the local tool's annmath.js). What differs:
 *  - state lives on the server per account: every change is saved through the save queue (retry/backoff, saved/saving/failed
 *    indicator) as the image's full state, with an optimistic `base_updated_at` check; a 409 shows both versions and lets the
 *    user pick one;
 *  - blind images (the blind subset) start in the BLIND pass: the server sends no model boxes at all. After the image is marked
 *    done the user may unlock the model boxes (assisted pass); from then on the blind pass is frozen and read-only;
 *  - no CSV import/export here (admins export per user from the admin page).
 * Names, evidence and every other text are put in the page with textContent / .value only (never as HTML). No inline code (CSP).
 */
(function () {
  'use strict';
  var C = window.Common, M = window.AnnMath, AC = window.AnnotateCore, WC = window.WebCore;
  var api = window.WebApi.createApi();
  var COLORS = ['#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#008080', '#9a6324', '#800000', '#808000', '#000075', '#f032e6', '#469990'];
  var NS = 'http:' + '//www.w3.org/2000/svg';  // SVG namespace identifier (not a request); split so the static test can ban every URL literal
  var PENDING_KEY = 'museum-annotate-pending-v1';
  var DEBOUNCE_MS = 500;

  var me = null, SQ = null, ready = false, loadError = '';
  var ENTRIES = [], BYID = {}, NC = {}, POLICY = {}, SET = 'pilot', SETS = [], SUG = {}, sugFaceKey = null, capUrl = null;
  var S = { blind: M.newState(), assisted: M.newState() };
  var H = { blind: M.newHistory(), assisted: M.newHistory() };
  var META = {}, LOADED = {}, LOADING = {}, BASES = {}, CONFLICTS = {}, DIRTY = {}, SHOW_BLIND = {};
  var order = [], cur = 0, sel = null, hoverI = null, drag = null, filter = 'all';
  var vs = null, vsId = null, cw = 0, ch = 0, spaceDown = false, handMode = false, fieldUndoKey = null, pendingDelete = null, tickTimer = null;
  var $ = C.$;

  function toast(msg, ms) {
    var t = $('#toast'); t.textContent = msg; t.className = 'show';
    if (toast.timer) clearTimeout(toast.timer);
    toast.timer = setTimeout(function () { t.className = ''; }, ms || 1800);
  }
  var NOW = function () { return ''; };  // the server stamps updated_at; AnnMath must not overwrite it with a client time

  // ---------------------------------------------------------------- entries, modes, keys
  function entry() { return order[cur] || null; }
  function modeOf(e) { return AC.viewMode(e, !!SHOW_BLIND[e.id]); }
  function activeMode(e) { return e.blind && !e.unlocked ? 'blind' : 'assisted'; }  // the pass that counts for lists and filters
  function keyOf(id, mode) { return mode + '|' + id; }
  function curMode() { var e = entry(); return e ? modeOf(e) : 'assisted'; }
  function curKey() { var e = entry(); return e ? keyOf(e.id, modeOf(e)) : null; }
  function meta() { var k = curKey(); return k ? META[k] || null : null; }
  function curImg() { return M.getImage(S[curMode()], meta()); }
  function decisionOf(id, mode) {
    var im = S[mode].images[id];
    if (im) return im.decision || '';
    var e = BYID[id], st = e && (mode === 'blind' ? e.blind_status : e.assisted_status);
    return st ? st.decision : '';
  }
  // boxes that carry work: manual boxes and model boxes the reviewer has answered (a saved record counts by its face count)
  function facesOf(id, mode) {
    var im = S[mode].images[id];
    if (im) return im.faces.filter(function (f) { return f.source === 'manual' || f.status !== 'pending'; }).length;
    var e = BYID[id], st = e && (mode === 'blind' ? e.blind_status : e.assisted_status);
    return st ? st.n_faces || 0 : 0;
  }
  function blocked() {
    var e = entry();
    if (!e || !meta() || !LOADED[curKey()]) return true;
    return AC.readOnly(e, curMode()) || !!CONFLICTS[curKey()];
  }
  function opts() { return { history: H[curMode()], now: NOW(), reviewer: me ? me.user.username : '' }; }

  function rebuildOrder(keepId) {
    order = ENTRIES.filter(function (e) { return AC.matchesFilter(decisionOf(e.id, activeMode(e)), filter, facesOf(e.id, activeMode(e))) || e.id === keepId; });
    cur = Math.max(0, order.findIndex(function (e) { return e.id === keepId; }));
  }

  // ---------------------------------------------------------------- loading one image (server detail + the user's own record)
  function applyPending(k) {
    if (!SQ) return;
    SQ.pending().forEach(function (p) {
      if (p.key !== k || !p.body) return;
      var parts = k.split('|');
      S[parts[0]].images[parts[1]] = AC.recordToImage({ image_decision: p.body.image_decision, skip_reason: p.body.skip_reason, faces: p.body.faces });
    });
  }
  function ensure(id, mode) {
    var k = keyOf(id, mode);
    if (LOADED[k]) return Promise.resolve();
    if (LOADING[k]) return LOADING[k];
    var e = BYID[id];
    LOADING[k] = api.annotate.image(id, mode).then(function (d) {
      META[k] = AC.metaFor(e, d, mode);
      SUG[k] = mode === 'assisted' && d.image && d.image.suggestions ? d.image.suggestions : {};
      if (d.record) { S[mode].images[id] = AC.recordToImage(d.record); BASES[k] = d.record.updated_at; } else if (!BASES.hasOwnProperty(k)) BASES[k] = '';
      e.unlocked = !!d.unlocked;
      applyPending(k);
      LOADED[k] = true; delete LOADING[k];
    }, function (err) { delete LOADING[k]; throw err; });
    return LOADING[k];
  }
  function showCurrent() {
    var e = entry();
    if (!e) { render(); return; }
    var mode = modeOf(e);
    ensure(e.id, mode).then(function () { if (entry() && entry().id === e.id) render(); prefetch(); }, function (err) {
      if (err && err.status === 401) return;
      toast('Could not load this image: ' + (err && err.message ? err.message : 'error'), 4000);
      if (entry() && entry().id === e.id) { $('#lock-note').hidden = false; $('#lock-note').textContent = 'Could not load this image. Check your connection and use Next/Prev to retry.'; }
    });
    render();
  }
  function prefetch() {
    var n = order[cur + 1];
    if (n) ensure(n.id, modeOf(n)).catch(function () {});
  }

  // ---------------------------------------------------------------- saving
  function flushDirty() { Object.keys(DIRTY).forEach(function (k) { enqueueNow(k); }); }
  function enqueueNow(k) {
    if (DIRTY[k]) { clearTimeout(DIRTY[k]); delete DIRTY[k]; }
    var p = k.split('|'), mode = p[0], id = p[1];
    if (!META[k] || !SQ) return;
    var body = AC.imageToBody(M.getImage(S[mode], META[k]));
    body._base = BASES.hasOwnProperty(k) ? BASES[k] : '';
    SQ.enqueue({ op: 'put', task: mode, id: id, body: body });
    onSaveStatus(SQ.status());
  }
  function touch(delayMs) {
    var k = curKey();
    if (!k) return;
    if (delayMs) {  // schedule first so that the header already says "Saving..."
      if (DIRTY[k]) clearTimeout(DIRTY[k]);
      DIRTY[k] = setTimeout(function () { enqueueNow(k); }, delayMs);
      renderHeaderOnly();
    } else { renderHeaderOnly(); enqueueNow(k); }
  }
  // the queue's sender: base_updated_at is read at SEND time (several edits of one image coalesce into one request)
  function sendSave(mode, id, body) {
    var k = keyOf(id, mode);
    var base = BASES.hasOwnProperty(k) ? BASES[k] : (body._base === undefined ? '' : body._base);
    var b = {};
    Object.keys(body).forEach(function (x) { if (x !== '_base') b[x] = body[x]; });
    b.mode = mode; b.base_updated_at = base || '';
    return api.annotate.save(id, b).then(function (res) {
      BASES[k] = res.record.updated_at;
      var e = BYID[id];
      if (e) { var st = { decision: res.record.image_decision, skip_reason: res.record.skip_reason, updated_at: res.record.updated_at, n_faces: res.record.faces.length }; if (mode === 'blind') e.blind_status = st; else e.assisted_status = st; }
      return res;
    }, function (err) {
      if (err && err.status === 409 && err.code === 'conflict') {
        CONFLICTS[k] = { theirs: err.detail && err.detail.current ? err.detail.current : null, mine: body };
        onSaveStatus(SQ.status()); render();
        return null;  // handled: the user chooses a version; the queue need not retry
      }
      throw err;
    });
  }
  var queueApi = { putDecision: sendSave, deleteDecision: function () { return Promise.resolve(); }, putComment: function () { return Promise.resolve(); } };

  function onSaveStatus(st) {
    var n = Object.keys(CONFLICTS).length, dirty = Object.keys(DIRTY).length > 0;
    var v = AC.saveText(WC.saveView(st, navigator.onLine !== false, Date.now()), n, dirty), box = $('#savebox');
    if (box) { box.textContent = v.text; box.className = 'savebox ' + v.cls; }
    var off = $('#offline'); if (off) off.classList.toggle('hidden', navigator.onLine !== false && !(st.state === 'retrying' && st.netdown));
    var sf = $('#savefail'); if (sf) { var ft = AC.failureText(st.failed); sf.classList.toggle('hidden', !ft && st.state !== 'retrying'); $('#savefail-text').textContent = ft || (st.state === 'retrying' ? 'NOT SAVED YET: ' + st.pending + ' change(s) waiting for the server. Trying again automatically; press Retry to try now. ' + (st.lastError || '') : ''); }
    var aw = $('#authwarn'); if (aw) aw.classList.toggle('hidden', st.state !== 'paused');
    if (st.state === 'retrying' && !tickTimer) tickTimer = setInterval(function () { onSaveStatus(SQ.status()); }, 1000);
    if (st.state !== 'retrying' && tickTimer) { clearInterval(tickTimer); tickTimer = null; }
  }
  // wait until nothing for key k is queued, in flight or debounced; then run fn (used before unlocking)
  function whenSaved(k, fn, giveUp) {
    var t0 = Date.now();
    (function poll() {
      var pending = SQ.pendingKeys().indexOf(k) >= 0 || DIRTY[k];
      if (!pending) { fn(true); return; }
      if (Date.now() - t0 > (giveUp || 15000)) { fn(false); return; }
      setTimeout(poll, 100);
    })();
  }

  // ---------------------------------------------------------------- rendering
  function colorOf(i) { return COLORS[i % COLORS.length]; }
  function svgEl(name, attrs) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function modelScore(face) {
    var m = face.model_face_id && meta().faces.filter(function (f) { return f.id === face.model_face_id; })[0];
    return m ? m.score : null;
  }
  function params() {
    var m = meta();
    if (!vs || vsId !== m.id) { vs = M.newView(m); vsId = m.id; }
    return M.viewParams(m, vs, cw, ch);
  }
  function note(text) { var n = $('#lock-note'); n.hidden = !text; n.textContent = text || ''; }

  function render() {
    var e = entry(), m = meta();
    if (!ready) return;
    renderModebar();
    if (!e) { note('No images match this filter.'); renderProgress(); return; }
    if (!m || !LOADED[curKey()]) {
      $('#info').textContent = e.id + '  |  loading...'; $('#pos').textContent = (cur + 1) + ' / ' + order.length;
      note('Loading image...'); renderProgress();
      return;
    }
    renderInfo();
    var img = curImg(), area = $('#stage');
    cw = area.clientWidth; ch = area.clientHeight;
    var vp = params(), s = vp.s, pan = vp.pan, im = $('#pic');
    var src = '/media/display/' + encodeURIComponent(e.id);
    if (im.getAttribute('data-id') !== e.id) { im.setAttribute('data-id', e.id); im.setAttribute('src', src); }
    im.style.width = m.dw + 'px'; im.style.height = m.dh + 'px';
    im.style.transform = 'translate(' + pan.x + 'px,' + pan.y + 'px) scale(' + (s * m.w / m.dw) + ',' + (s * m.h / m.dh) + ')';
    im.style.opacity = 1;
    note(CONFLICTS[curKey()] ? '' : (AC.readOnly(e, curMode()) ? 'Your frozen BLIND pass (read-only). Use the button on the right to go back to the assisted pass.' : ''));
    var svg = $('#overlay');
    svg.setAttribute('width', cw); svg.setAttribute('height', ch);
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    img.faces.forEach(function (f, i) {
      var b = M.toScreen(f, s, pan), col = colorOf(i);
      var g = svgEl('g', { 'data-i': i });
      var dash = f.status === 'rejected' ? '6,4' : f.status === 'unassessable' ? '2,3' : '';
      var op = f.status === 'rejected' ? 0.45 : 1;
      g.appendChild(svgEl('rect', { x: b.x, y: b.y, width: b.w, height: b.h, fill: col, 'fill-opacity': i === sel ? 0.18 : 0.04,
        stroke: col, 'stroke-width': i === sel ? 3 : 2, 'stroke-dasharray': dash, opacity: op }));
      var sc = modelScore(f);
      var label = (i + 1) + (sc !== null ? ' ' + sc.toFixed(2) : f.source === 'manual' ? ' manual' : '') +
        (f.source === 'model' && M.isEdited(f, m) ? ' (edited)' : '') +
        (f.status === 'accepted' ? ' ✓' : f.status === 'rejected' ? ' ✗' : f.status === 'unassessable' ? ' ?' : '');
      var ty = b.y > 16 ? b.y - 4 : b.y + b.h + 13;
      var bg = svgEl('rect', { x: b.x, y: ty - 12, width: label.length * 7.2 + 6, height: 15, fill: col, opacity: op });
      var tx = svgEl('text', { x: b.x + 3, y: ty, fill: '#fff', 'font-size': 12, 'font-family': 'monospace' });
      tx.textContent = label;
      g.appendChild(bg); g.appendChild(tx);
      if (i === sel || (i === hoverI && M.isSmall(b))) {
        M.handlePositions(b).forEach(function (h) {
          g.appendChild(svgEl('rect', { x: h.x - 4, y: h.y - 4, width: 8, height: 8, fill: '#fff', stroke: col, 'data-handle': h.name, opacity: i === sel ? 1 : 0.6 }));
        });
      }
      svg.appendChild(g);
    });
    if (drag && drag.kind === 'new') {
      var nb = M.toScreen(drag.box, s, pan);
      svg.appendChild(svgEl('rect', { x: nb.x, y: nb.y, width: nb.w, height: nb.h, fill: 'none', stroke: '#000', 'stroke-dasharray': '4,3', 'stroke-width': 2 }));
    }
    renderPanel(); renderProgress(); renderList(); renderSide(); renderConflict();
  }
  function renderHeaderOnly() { renderProgress(); onSaveStatus(SQ ? SQ.status() : { state: 'idle', pending: 0, failed: [] }); }
  function renderModebar() {
    var e = entry(), mode = e ? curMode() : 'assisted', bar = $('#modebar');
    if (mode === 'blind') {
      bar.textContent = (e && e.unlocked ? 'Your frozen blind pass (read-only). ' : 'Blind: no model boxes. ') + 'Draw every face you can see (policy below).';
    } else {
      bar.textContent = 'Assisted: model boxes shown' + (e && e.blind ? ' (blind-subset image, unlocked after your blind pass)' : '') + '. Accept, fix or reject every model box, then add any face it missed.';
    }
    bar.className = mode;
    document.title = (mode === 'blind' ? 'Blind: ' : 'Assisted: ') + 'Face labelling - Museum photo review';
  }
  function renderInfo() {
    var e = entry(), m = meta(), img = curImg(), mode = curMode();
    $('#info').textContent = m.id + '  |  ' + (e.blind ? 'BLIND-SUBSET IMAGE  |  ' : '') + (SET === 'groups' ? 'GROUPS SET (chosen by rule, not random)  |  ' : '') + m.category + (m.album ? ' / Album folder: ' + m.album : '') + '  |  ' + m.w + 'x' + m.h +
      ' px original (display scale ' + m.scale.toFixed(3) + ')' + (mode === 'assisted' ? '  |  ' + m.faces.length + ' model box(es)' : '') +
      '  |  zoom ' + (vs && vsId === m.id ? vs.zoom.toFixed(2) : '1.00') + 'x';
    var started = AC.isStarted(img.decision, img.faces.filter(function (f) { return f.source === 'manual' || f.status !== 'pending'; }).length);
    $('#decision').textContent = 'Image: ' + (img.decision || 'not finished') + (img.decision === 'skip' && img.skip_reason ? ' (' + img.skip_reason + ')' : '') +
      (started ? ' - has boxes: press d (done) or k (skip)' : '');
    $('#decision').className = (img.decision || '') + (started ? ' started' : '');
    $('#pos').textContent = (cur + 1) + ' / ' + order.length + (e.blind ? ' (blind)' : '');
    $('#skip-reason').value = img.decision === 'skip' ? (img.skip_reason || '') : $('#skip-reason').value;
  }
  function renderProgress() {
    var p = AC.localProgress(ENTRIES, decisionOf, facesOf);
    $('#progress').textContent = AC.progressText(p, SET);
    renderStarted();
  }
  // the images that have boxes but no done/skip decision, as a clickable list (the only image list in this page is Prev/Next and the filter)
  function renderStarted() {
    var box = $('#started'), ul = $('#started-list');
    if (!box) return;
    var ids = ENTRIES.filter(function (e) { return AC.isStarted(decisionOf(e.id, activeMode(e)), facesOf(e.id, activeMode(e))); });
    box.hidden = !ids.length;
    $('#started-title').textContent = ids.length + ' image' + (ids.length === 1 ? '' : 's') + ' with boxes not marked done or skipped';
    C.clear(ul);
    ids.slice(0, 40).forEach(function (e) {
      var li = document.createElement('li'), b = document.createElement('button');
      b.type = 'button'; b.className = 'b ghost'; b.textContent = e.id.slice(0, 10) + ' (' + facesOf(e.id, activeMode(e)) + ' box' + (facesOf(e.id, activeMode(e)) === 1 ? '' : 'es') + ')';
      b.addEventListener('click', function () { flushDirty(); gotoId(e.id); });
      li.appendChild(b); ul.appendChild(li);
    });
  }
  function renderList() {
    var img = curImg(), ul = $('#facelist');
    C.clear(ul);
    img.faces.forEach(function (f, i) {
      var li = document.createElement('li');
      li.style.borderLeftColor = colorOf(i);
      li.className = (i === sel ? 'sel ' : '') + f.status;
      li.textContent = (i + 1) + '. ' + f.source + ' ' + f.status + (f.person_name ? ' - ' + f.person_name : '');
      li.addEventListener('click', function () { sel = i; render(); });
      ul.appendChild(li);
    });
    $('#pending').textContent = M.pendingCount(img) ? M.pendingCount(img) + ' model box(es) still pending' : '';
  }
  function renderPanel() {
    var img = curImg(), f = sel !== null ? img.faces[sel] : null;
    $('#panel').hidden = !f;
    if (!f) { clearSuggest(); clearCaption(); return; }
    var ro = blocked();
    $('#f-title').textContent = 'Face ' + (sel + 1) + ' (' + f.face_id + ')';
    $('#f-box').textContent = 'x ' + f.x + '  y ' + f.y + '  w ' + f.w + '  h ' + f.h + ' (original px)';
    if (document.activeElement !== $('#f-name')) { $('#f-name').value = f.person_name; if (NC.name) NC.name.sync(); }
    $('#f-cert').value = f.certainty;
    if (document.activeElement !== $('#f-evid')) $('#f-evid').value = f.evidence;
    ['f-name', 'f-cert', 'f-evid'].forEach(function (id) { $('#' + id).disabled = ro; });
    $('#f-del').hidden = ro || f.source !== 'manual';
    $('#f-reset').hidden = ro || !(f.source === 'model' && M.isEdited(f, meta()));
    renderCaption(f);
    renderSuggest(f, ro);
  }
  // 'looks like' suggestions of the selected face: shown only in the assisted pass (the server sends none otherwise), as text and
  // images created with textContent / setAttribute only. No score is ever shown.
  function sugBtn(text, cls, handler, ro) {
    var b = document.createElement('button'); b.type = 'button'; b.className = 'b ' + cls; b.textContent = text; b.disabled = ro; b.addEventListener('click', handler); return b;
  }
  // 'Caption on the photo' (task A6): the crop of the caption block next to the selected face, for typed AND handwritten captions. The only
  // text that is machine-read is the typed name on the 'From caption' button below; handwriting is never transcribed. The server sends the
  // crop only in the assisted pass (and for a blind image only after the unlock).
  function clearCaption() { var b = $('#cap'); b.hidden = true; $('#cap-img').removeAttribute('src'); $('#cap-open').removeAttribute('href'); $('#cap-note').textContent = ''; capUrl = null; }
  function renderCaption(f) {
    var entry = curMode() === 'assisted' ? AC.suggestEntry(SUG[curKey()], f) : null;
    if (!AC.hasCaption(entry)) { clearCaption(); return; }
    var note = AC.captionNote(entry), url = entry.caption.url;
    $('#cap').hidden = false;
    if (capUrl !== url) { capUrl = url; $('#cap-img').setAttribute('src', url); $('#cap-open').setAttribute('href', url); }
    $('#cap').setAttribute('data-kind', note.kind);
    $('#cap-note').textContent = note.text;
  }
  function clearSuggest() { $('#sug').hidden = true; C.clear($('#sug-list')); $('#sug-answer').textContent = ''; $('#sug-typed').value = ''; if (NC.typed) NC.typed.sync(); sugFaceKey = null; }
  function renderSuggest(f, ro) {
    var box = $('#sug'), entry = curMode() === 'assisted' ? AC.suggestEntry(SUG[curKey()], f) : null;
    if (!AC.hasSuggestions(entry)) { clearSuggest(); return; }
    box.hidden = false;
    var fk = curKey() + '|' + f.face_id;
    if (sugFaceKey !== fk) { sugFaceKey = fk; $('#sug-typed-row').hidden = true; $('#sug-typed').value = ''; if (NC.typed) NC.typed.sync(); }
    var list = $('#sug-list'); C.clear(list);
    var sg = f.sg || null;
    entry.candidates.forEach(function (c) {
      var row = document.createElement('div'); row.className = 'sugrow'; row.setAttribute('data-key', c.key);
      var im = document.createElement('img'); im.className = 'sugcrop'; im.setAttribute('src', '/media/crop/' + encodeURIComponent(c.crop)); im.setAttribute('alt', 'Reference face for ' + c.name);
      var nm = document.createElement('span'); nm.className = 'sugname';
      var chosen = !!sg && sg.action === 'accepted' && sg.accepted_source === 'looks_like' && sg.accepted_key === c.key;
      nm.appendChild(sugBtn('Yes, ' + c.name, 'ghost sug-yes' + (chosen ? ' chosen' : ''), function () { answer({ type: 'candidate', key: c.key }); }, ro));
      row.appendChild(im); row.appendChild(nm); list.appendChild(row);
    });
    if (entry.filename) {
      var r2 = document.createElement('div'); r2.className = 'sugrow';
      var s2 = document.createElement('span'); s2.className = 'sugname';
      var l2 = document.createElement('span'); l2.className = 'sugsrc'; l2.textContent = 'From filename: ' + entry.filename.name;
      s2.appendChild(l2);
      s2.appendChild(sugBtn('Yes, that\'s them', 'ghost sug-file' + (sg && sg.action === 'accepted' && sg.accepted_source === 'filename' ? ' chosen' : ''), function () { answer({ type: 'filename' }); }, ro));
      r2.appendChild(s2); list.appendChild(r2);
    }
    if (entry.caption_name) {
      var r3 = document.createElement('div'); r3.className = 'sugrow';
      var s3 = document.createElement('span'); s3.className = 'sugname';
      var l3 = document.createElement('span'); l3.className = 'sugsrc'; l3.textContent = 'From caption: ' + entry.caption_name;
      var w3 = document.createElement('span'); w3.className = 'sugwarn'; w3.textContent = 'Machine reading of the typed caption: it can be wrong. Check it against the caption picture above.';
      s3.appendChild(l3); s3.appendChild(w3);
      s3.appendChild(sugBtn('Yes, that\'s them', 'ghost sug-caption' + (sg && sg.action === 'accepted' && sg.accepted_source === 'caption' ? ' chosen' : ''), function () { answer({ type: 'caption' }); }, ro));
      r3.appendChild(s3); list.appendChild(r3);
    }
    ['sug-not', 'sug-else', 'sug-skip'].forEach(function (id) { $('#' + id).disabled = ro; });
    $('#sug-not').classList.toggle('chosen', !!sg && sg.action === 'rejected_all');
    $('#sug-skip').classList.toggle('chosen', !!sg && sg.action === 'skipped');
    $('#sug-else').classList.toggle('chosen', !!sg && sg.action === 'typed');
    $('#sug-answer').textContent = AC.describeAnswer(entry, sg);
  }
  function answer(act) {
    if (sel === null || blocked() || curMode() !== 'assisted') return;
    var f = curImg().faces[sel], entry = f ? AC.suggestEntry(SUG[curKey()], f) : null;
    if (!entry) return;
    if (!AC.answerSuggestion(JSON.parse(JSON.stringify(f)), entry, act)) { render(); return; }  // nothing would change
    M.pushUndo(H[curMode()], S[curMode()], meta().id);
    AC.answerSuggestion(f, entry, act);
    touch(); render();
  }
  // unlock / pass-toggle controls for blind-subset images
  function renderSide() {
    var e = entry(), img = curImg(), mode = curMode();
    var canUnlock = e.blind && !e.unlocked && mode === 'blind' && img.decision === 'done' && !CONFLICTS[curKey()];
    $('#unlock-area').hidden = !canUnlock;
    if (!canUnlock) $('#unlock-confirm').hidden = true;
    $('#pass-area').hidden = !(e.blind && e.unlocked);
    if (e.blind && e.unlocked) $('#b-pass').textContent = mode === 'blind' ? 'Back to the assisted pass' : 'View my frozen blind pass (read-only)';
    ['b-new', 'b-accept', 'b-reject', 'b-unass', 'b-done', 'b-reopen', 'b-skip'].forEach(function (id) { $('#' + id).disabled = blocked(); });
    $('#skip-reason').disabled = blocked();
  }
  function renderConflict() {
    var k = curKey(), c = k && CONFLICTS[k];
    $('#conflict').hidden = !c;
    if (!c) return;
    $('#conflict-theirs').textContent = AC.describe(c.theirs).text;
    $('#conflict-theirs-time').textContent = c.theirs ? '(saved ' + c.theirs.updated_at + ')' : '';
    $('#conflict-mine').textContent = AC.describeLocal(curImg()).text;
  }
  function resolveConflict(useTheirs) {
    var k = curKey(), c = k && CONFLICTS[k];
    if (!c) return;
    var p = k.split('|'), mode = p[0], id = p[1];
    BASES[k] = c.theirs ? c.theirs.updated_at : '';
    delete CONFLICTS[k];
    if (useTheirs) {
      if (c.theirs) S[mode].images[id] = AC.recordToImage(c.theirs); else delete S[mode].images[id];
      H[mode] = M.newHistory(); sel = null;
      var e = BYID[id]; if (e && c.theirs) { var st = { decision: c.theirs.image_decision, skip_reason: c.theirs.skip_reason, updated_at: c.theirs.updated_at, n_faces: c.theirs.faces.length }; if (mode === 'blind') e.blind_status = st; else e.assisted_status = st; }
    } else enqueueNow(k);
    onSaveStatus(SQ.status()); render();
  }

  // ---------------------------------------------------------------- actions (state transitions live in AnnMath)
  function result(r) { if (!r.ok) toast(r.msg, 2600); else { touch(); render(); } return r.ok; }
  function setStatus(st) {
    if (sel === null || blocked()) return;
    result(M.setFaceStatus(S[curMode()], meta(), sel, st, opts()));
  }
  function decide(d) {
    if (blocked()) return;
    var o = opts(); o.reason = $('#skip-reason').value;
    if (result(M.setDecision(S[curMode()], meta(), d, o)) && d === 'skip' && !curImg().skip_reason) {
      toast('Skipped. Choose a skip reason in the side panel (hard / ambiguous / no-faces-visible / other)', 3500);
    }
  }
  function deleteSel() {
    if (sel === null || blocked()) return;
    var f = curImg().faces[sel];
    if (!f) return;
    if (f.source !== 'manual') { toast('Model boxes cannot be deleted: reject them'); return; }
    var key = meta().id + '|' + f.face_id;
    if (pendingDelete && pendingDelete.key === key && Date.now() - pendingDelete.t < 3000) {
      pendingDelete = null;
      if (result(M.deleteManual(S[curMode()], meta(), sel, opts()))) { sel = null; render(); toast('Deleted. Ctrl/Cmd-Z undoes.'); }
    } else {
      pendingDelete = { key: key, t: Date.now() };
      toast('Press Del again within 3 s to delete this manual box (Ctrl/Cmd-Z undoes)', 3200);
    }
  }
  function resetSel() { if (sel === null || blocked()) return; result(M.resetBox(S[curMode()], meta(), sel, opts())); }
  function undoLast() {
    if (blocked()) return;
    var mode = curMode(), id = M.undo(H[mode], S[mode]);
    if (id === null) { toast('Nothing to undo'); return; }
    var k = keyOf(id, mode), e = BYID[id];
    if (!e) return;
    if (e.id !== entry().id) { rebuildOrder(id); }
    sel = null;
    if (META[k]) { M.getImage(S[mode], META[k]); enqueueNow(k); }
    renderHeaderOnly(); showCurrent(); toast('Undone');
  }
  function fieldEdit(which) {
    if (sel === null || blocked()) return;
    var f = curImg().faces[sel], key = meta().id + '|' + f.face_id + '|' + which;
    if (fieldUndoKey !== key) { M.pushUndo(H[curMode()], S[curMode()], meta().id); fieldUndoKey = key; }
    if (which === 'name') AC.nameFieldEdited(f, curMode() === 'assisted' ? AC.suggestEntry(SUG[curKey()], f) : null, $('#f-name').value);
    f.person_name = $('#f-name').value; f.certainty = $('#f-cert').value; f.evidence = $('#f-evid').value;
    touch(DEBOUNCE_MS); renderList();
  }

  // ---------------------------------------------------------------- navigation
  function go(delta) {
    if (!order.length) return;
    flushDirty();
    if (entry() && LOADED[curKey()] && AC.isStarted(decisionOf(entry().id, curMode()), facesOf(entry().id, curMode()))) toast('Left an image that has boxes but is not marked done or skipped (see the list on the right)', 3500);
    var keep = entry() ? entry().id : null;
    rebuildOrder(keep);
    cur = Math.min(Math.max(cur + delta, 0), order.length - 1);
    sel = null; hoverI = null; fieldUndoKey = null; pendingDelete = null; showCurrent();
  }
  function gotoId(id) {
    if (!order.some(function (e) { return e.id === id; })) { filter = 'all'; $('#filter').value = 'all'; }
    rebuildOrder(id); sel = null; hoverI = null; showCurrent();
  }

  // ---------------------------------------------------------------- unlock (assisted pass for blind-subset images)
  function askUnlock() { $('#unlock-confirm').hidden = false; }
  function doUnlock() {
    var e = entry();
    if (!e || !e.blind || e.unlocked) return;
    var k = keyOf(e.id, 'blind'), id = e.id;
    $('#unlock-confirm').hidden = true;
    toast('Saving your blind annotation first...');
    enqueueNow(k);
    whenSaved(k, function (ok) {
      if (!ok || CONFLICTS[k]) { toast('Your blind annotation is not saved yet; try again in a moment.', 3500); return; }
      api.annotate.unlock(id).then(function () {
        e.unlocked = true; SHOW_BLIND[id] = false; delete LOADED[keyOf(id, 'assisted')];
        toast('Model boxes unlocked for this image. Your blind pass is now frozen.', 3000);
        showCurrent();
      }, function (err) { toast('Could not unlock: ' + (err && err.message ? err.message : 'error'), 4000); });
    });
  }
  function togglePass() {
    var e = entry();
    if (!e || !e.blind || !e.unlocked) return;
    flushDirty();
    SHOW_BLIND[e.id] = !SHOW_BLIND[e.id]; sel = null; showCurrent();
  }

  // ---------------------------------------------------------------- zoom / pan
  function zoomBy(factor, pt) {
    var m = meta(); if (!m) return;
    params();
    vs = M.zoomAt(m, vs, factor, pt || { x: cw / 2, y: ch / 2 }, cw, ch);
    render();
  }
  function zoomReset() { var m = meta(); if (!m) return; vs = M.newView(m); vsId = m.id; render(); }

  // ---------------------------------------------------------------- pointer interaction (original px via AnnMath)
  function ptScreen(e) { var r = $('#overlay').getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
  var CURSORS = { nw: 'nwse-resize', se: 'nwse-resize', ne: 'nesw-resize', sw: 'nesw-resize', n: 'ns-resize', s: 'ns-resize', e: 'ew-resize', w: 'ew-resize', move: 'move' };
  function onDown(e) {
    if (!meta() || !LOADED[curKey()]) return;
    var pt = ptScreen(e);
    if (e.button === 1 || (e.button === 0 && (spaceDown || handMode || e.shiftKey))) {
      drag = { kind: 'pan', last: pt }; $('#overlay').style.cursor = 'grabbing'; e.preventDefault(); return;
    }
    if (e.button !== 0 || blocked()) return;
    var img = curImg(), vp = params(), pk = M.pickBox(img.faces, sel, pt, vp.s, vp.pan, 7);
    if (pk) {
      sel = pk.i;
      var f = img.faces[sel];
      drag = { kind: pk.hit === 'move' ? 'move' : 'resize', handle: pk.hit, start: M.toOriginal(pt, vp.s, vp.pan),
        orig: { x: f.x, y: f.y, w: f.w, h: f.h }, moved: false, undone: false };
    } else {
      sel = null;
      var o = M.toOriginal(pt, vp.s, vp.pan);
      drag = { kind: 'new', start: o, startScreen: pt, box: { x: o.x, y: o.y, w: 0, h: 0 }, far: false };
    }
    e.preventDefault(); render();
  }
  function onMove(e) {
    var m = meta();
    if (!m || !LOADED[curKey()]) return;
    var pt = ptScreen(e), vp;
    if (!drag) {
      if (blocked()) { $('#overlay').style.cursor = (spaceDown || handMode) ? 'grab' : 'not-allowed'; return; }
      vp = params();
      var pk = M.pickBox(curImg().faces, sel, pt, vp.s, vp.pan, 7);
      $('#overlay').style.cursor = (spaceDown || handMode) ? 'grab' : pk ? CURSORS[pk.hit] : 'crosshair';
      var hi = pk ? pk.i : null;
      if (hi !== hoverI) { hoverI = hi; render(); }
      return;
    }
    if (drag.kind === 'pan') {
      vs = M.panBy(m, vs, pt.x - drag.last.x, pt.y - drag.last.y, cw, ch); drag.last = pt; render(); return;
    }
    vp = params();
    var o = M.toOriginal(pt, vp.s, vp.pan), img = curImg();
    if (drag.kind === 'new') {
      if (Math.abs(pt.x - drag.startScreen.x) + Math.abs(pt.y - drag.startScreen.y) >= 3) drag.far = true;
      drag.box = M.rectFromPoints(drag.start, o, m.w, m.h);
    } else {
      var f = img.faces[sel], nb;
      if (!drag.undone) { M.pushUndo(H[curMode()], S[curMode()], m.id); drag.undone = true; }
      if (drag.kind === 'move') nb = M.moveBox(drag.orig, o.x - drag.start.x, o.y - drag.start.y, m.w, m.h);
      else nb = M.resizeBoxGrab(drag.orig, drag.handle, drag.start, o, m.w, m.h);
      f.x = nb.x; f.y = nb.y; f.w = nb.w; f.h = nb.h; drag.moved = true;
    }
    render();
  }
  function onUp() {
    if (!drag) return;
    var d = drag; drag = null;
    if (d.kind === 'pan') { $('#overlay').style.cursor = (spaceDown || handMode) ? 'grab' : 'crosshair'; render(); return; }
    if (d.kind === 'new') {
      if (d.far) {
        if (M.validBox(d.box)) {
          M.pushUndo(H[curMode()], S[curMode()], meta().id);
          M.addManual(S[curMode()], meta(), d.box, me.user.username, NOW());
          sel = curImg().faces.length - 1; touch();
        } else {
          toast('Box too small to keep (' + d.box.w + ' x ' + d.box.h + ' original px; minimum ' + M.MIN_SIZE + ' px each side). Zoom in (wheel or +) and draw it again.', 4500);
        }
      }
    } else if (d.moved) {
      var f = curImg().faces[sel];
      if (!M.validBox(f)) { f.x = d.orig.x; f.y = d.orig.y; f.w = d.orig.w; f.h = d.orig.h; toast('Box too small: reverted. Zoom in to resize precisely.', 3000); }
      touch();
    }
    render();
  }
  function onWheel(e) {
    if (!meta()) return;
    e.preventDefault();
    var dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
    zoomBy(Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0015)), ptScreen(e));
  }

  // ---------------------------------------------------------------- keyboard (inactive while typing in a field)
  function typing(e) {
    var a = document.activeElement;
    return M.shouldIgnoreKey(e.target && e.target.tagName, e.target && e.target.isContentEditable) || M.shouldIgnoreKey(a && a.tagName, a && a.isContentEditable);
  }
  function onKey(e) {
    if (!$('#conflict').hidden) return;
    if (e.key === 'Escape') { if (document.activeElement) document.activeElement.blur(); sel = null; pendingDelete = null; if (ready && meta()) render(); return; }
    if (typing(e) || !ready) return;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'z' || e.key === 'Z') && !e.shiftKey) { undoLast(); e.preventDefault(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var k = e.key, img = meta() && LOADED[curKey()] ? curImg() : null;
    if (k === ' ') { spaceDown = true; $('#overlay').style.cursor = 'grab'; e.preventDefault(); return; }
    if (k === 'ArrowRight' || k === ']') go(1);
    else if (k === 'ArrowLeft' || k === '[') go(-1);
    else if (k === 'a') setStatus('accepted');
    else if (k === 'r') setStatus('rejected');
    else if (k === 'u') setStatus('unassessable');
    else if (k === 'x') resetSel();
    else if (k === 'n') { $('#hint').textContent = 'Drag on the image to draw a new box'; sel = null; render(); }
    else if (k === 's') saveNow();
    else if (k === 'd') decide('done');
    else if (k === 'o') decide('');
    else if (k === 'k') decide('skip');
    else if (k === '+' || k === '=') zoomBy(1.5);
    else if (k === '-' || k === '_') zoomBy(1 / 1.5);
    else if (k === '0') zoomReset();
    else if (k === 'h') { handMode = !handMode; toast(handMode ? 'Hand mode on: drag pans (h to leave)' : 'Hand mode off'); }
    else if (k === 'Tab') { var n = img ? img.faces.length : 0; if (n && !blocked()) { sel = sel === null ? 0 : (sel + (e.shiftKey ? n - 1 : 1)) % n; render(); } }
    else if (k === 'Delete' || k === 'Backspace') deleteSel();
    else if (/^[1-9]$/.test(k)) { var i = parseInt(k, 10) - 1; if (img && i < img.faces.length && !blocked()) { sel = i; render(); } }
    else if (k === 'f') { if (sel !== null && !blocked()) $('#f-name').focus(); }
    else return;
    e.preventDefault();
  }
  // re-send every image the server refused (the queue forgets a refused answer, so it is rebuilt from the current local state), and
  // nudge the retrying ones
  function retryFailed() {
    if (!SQ) return;
    SQ.status().failed.forEach(function (f) { if (META[f.key]) enqueueNow(f.key); });
    SQ.clearFailed(); SQ.flush(); onSaveStatus(SQ.status());
    toast('Retrying...');
  }
  function saveNow() {
    flushDirty();
    if (SQ) SQ.flush();
    var st = SQ ? SQ.status() : null;
    toast(st && st.pending ? 'Saving...' : 'All saved');
  }

  // ---------------------------------------------------------------- wiring
  function wire() {
    $('#prev').addEventListener('click', function () { go(-1); }); $('#next').addEventListener('click', function () { go(1); });
    $('#b-accept').addEventListener('click', function () { setStatus('accepted'); });
    $('#b-reject').addEventListener('click', function () { setStatus('rejected'); });
    $('#b-unass').addEventListener('click', function () { setStatus('unassessable'); });
    $('#b-new').addEventListener('click', function () { toast('Drag on the image to draw a new box'); });
    $('#b-done').addEventListener('click', function () { decide('done'); });
    $('#b-reopen').addEventListener('click', function () { decide(''); });
    $('#b-skip').addEventListener('click', function () { decide('skip'); });
    $('#b-undo').addEventListener('click', undoLast);
    $('#b-zin').addEventListener('click', function () { zoomBy(1.5); }); $('#b-zout').addEventListener('click', function () { zoomBy(1 / 1.5); }); $('#b-zreset').addEventListener('click', zoomReset);
    $('#f-del').addEventListener('click', deleteSel); $('#f-reset').addEventListener('click', resetSel);
    $('#b-save').addEventListener('click', saveNow);
    // name fields: choose from the known names (GET /api/names, blind-only names excluded) or type any spelling.
    // Independence: only the assisted pass shows the computer's 'looks like' names, in their own labelled group; never the file name's own name.
    var namesLoad = window.NameCombo.loader(function () { return api.names(); });
    NC.name = window.NameCombo.attach($('#f-name'), { load: namesLoad, suggestions: function () {
      var img = ready && meta() ? curImg() : null, f = img && sel !== null ? img.faces[sel] : null;
      var en = f && curMode() === 'assisted' ? AC.suggestEntry(SUG[curKey()], f) : null;
      return en && en.candidates ? en.candidates.map(function (c) { return c.name; }) : [];
    } });
    NC.typed = window.NameCombo.attach($('#sug-typed'), { load: namesLoad });
    $('#sug-not').addEventListener('click', function () { answer({ type: 'notthem' }); });
    $('#sug-skip').addEventListener('click', function () { answer({ type: 'skip' }); });
    $('#sug-else').addEventListener('click', function () { $('#sug-typed-row').hidden = false; $('#sug-typed').focus(); });
    $('#sug-typed-ok').addEventListener('click', function () { var v = window.NameCombo.tidy($('#sug-typed').value); if (v) { answer({ type: 'typed', name: v }); $('#sug-typed').value = ''; NC.typed.sync(); $('#sug-typed-row').hidden = true; } });
    $('#sug-typed').addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); $('#sug-typed-ok').click(); } });
    $('#set-switch').addEventListener('change', function (e) { flushDirty(); var v = e.target.value; setTimeout(function () { window.location.hash = '#set=' + v; window.location.reload(); }, 50); });
    $('#b-unlock').addEventListener('click', askUnlock);
    $('#b-unlock-yes').addEventListener('click', doUnlock);
    $('#b-unlock-no').addEventListener('click', function () { $('#unlock-confirm').hidden = true; });
    $('#b-pass').addEventListener('click', togglePass);
    $('#conflict-theirs-btn').addEventListener('click', function () { resolveConflict(true); });
    $('#conflict-mine-btn').addEventListener('click', function () { resolveConflict(false); });
    $('#f-name').addEventListener('input', function () { fieldEdit('name'); });
    $('#f-evid').addEventListener('input', function () { fieldEdit('evid'); });
    $('#f-cert').addEventListener('change', function () { fieldEdit('cert'); });
    ['f-name', 'f-evid', 'f-cert'].forEach(function (id) { $('#' + id).addEventListener('blur', function () { fieldUndoKey = null; flushDirty(); }); });
    $('#skip-reason').addEventListener('change', function (e) {
      if (!blocked() && curImg().decision === 'skip') result(M.setSkipReason(S[curMode()], meta(), e.target.value, opts()));
    });
    $('#filter').addEventListener('change', function (e) { filter = e.target.value; rebuildOrder(entry() ? entry().id : null); sel = null; showCurrent(); });
    ['filter', 'f-cert', 'skip-reason'].forEach(function (id) { $('#' + id).addEventListener('change', function (e) { e.target.blur(); }); });
    var ov = $('#overlay');
    ov.addEventListener('mousedown', onDown);
    ov.addEventListener('contextmenu', function (e) { e.preventDefault(); });
    $('#stage').addEventListener('wheel', onWheel, { passive: false });
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    window.addEventListener('resize', function () { if (ready && meta()) render(); });
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(function () { if (ready && meta() && ($('#stage').clientWidth !== cw || $('#stage').clientHeight !== ch)) render(); }).observe($('#stage'));
    document.addEventListener('keydown', onKey);
    document.addEventListener('keyup', function (e) { if (e.key === ' ') { spaceDown = false; $('#overlay').style.cursor = 'crosshair'; } });
    window.addEventListener('beforeunload', function (e) {
      flushDirty();
      if (SQ && (SQ.status().pending || SQ.status().failed.length || Object.keys(CONFLICTS).length)) { e.preventDefault(); e.returnValue = ''; }
    });
    window.addEventListener('pagehide', flushDirty);
    $('#b-retry').addEventListener('click', retryFailed);
    $('#btn-logout').addEventListener('click', function () {
      flushDirty();
      $('#btn-logout').disabled = true;
      api.logout().then(function () { C.go('login.html'); }, function () { C.go('login.html'); });
    });
    var skipSel = $('#skip-reason');
    M.SKIP_REASONS.forEach(function (r) { var o = document.createElement('option'); o.value = r; o.textContent = r; skipSel.appendChild(o); });
  }

  // ---------------------------------------------------------------- start
  function init() {
    wire();
    C.watchOnline(function (on) { if (SQ) SQ.setOnline(on); });
    api.me().then(function (m) {
      me = m;
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/annotate.html')); return null; }
      $('#who').textContent = 'Signed in as ' + (m.user.display_name || m.user.username);
      if (m.user.role === 'admin') $('#link-admin').classList.remove('hidden');
      SQ = window.SaveQueue.createSaveQueue({ api: queueApi, userId: m.user.id, storeKey: PENDING_KEY, onChange: onSaveStatus });
      var restored = SQ.restore();
      onSaveStatus(SQ.status());
      var sm = /set=(pilot|groups)/.exec(window.location.hash || '');
      if (sm) SET = sm[1];
      return api.annotate.images(SET).then(function (j) {
        ENTRIES = j.images || []; ENTRIES.forEach(function (e) { BYID[e.id] = e; });
        SETS = j.sets || [];
        var ss = $('#set-switch');
        if (SETS.length > 1) {
          SETS.forEach(function (s) { var o = document.createElement('option'); o.value = s.name; o.textContent = (s.name === 'groups' ? 'Groups set' : 'Pilot set') + ' (' + s.total + ')'; ss.appendChild(o); });
          ss.value = SET; ss.hidden = false;
        }
        POLICY = j.policy || {};
        $('#policy-text').textContent = 'Policy: ' + (POLICY.line || '') + (POLICY.sha256 ? '  [policy ' + POLICY.sha256.slice(0, 8) + ']' : '');
        ready = true;
        order = ENTRIES.slice(); cur = 0;
        var first = ENTRIES.findIndex(function (e) { return !decisionOf(e.id, activeMode(e)); });
        if (first > 0) cur = first;
        var hm = /img=([0-9A-Za-z_.-]+)/.exec(window.location.hash || '');
        if (hm) { var hi = ENTRIES.findIndex(function (e) { return e.id === hm[1]; }); if (hi >= 0) cur = hi; }
        $('#filter').value = 'all';
        showCurrent();
        if (restored) toast('Restored ' + restored + ' unsaved change' + (restored === 1 ? '' : 's') + '; saving them now.', 3500);
      });
    }).catch(function (e) {
      if (e && e.status === 401) return;
      loadError = (e && e.status === 404 ? 'This package has no face-labelling task.' : 'Could not load the face-labelling task: ' + (e && e.message ? e.message : 'unknown error'));
      $('#lock-note').hidden = false; $('#lock-note').textContent = loadError;
      var sb = $('#savebox'); if (sb) sb.textContent = '';
    });
  }
  if (window.AppNav) window.AppNav.setShortcuts(function () {
    return [{ h: 'Face labelling', rows: [['a', 'Accept the selected model box'], ['r', 'Reject it'], ['u', 'Mark it unassessable'], ['x', 'Reset a moved model box'], ['n', 'Start a new box (then drag on the picture)'],
      ['d', 'Image done'], ['o', 'Re-open a finished image'], ['k', 'Skip the image (choose a reason)'], ['f', 'Edit the name'], ['s', 'Save now']] },
      { h: 'Moving around', rows: [['\u2190 / \u2192', 'Previous or next image'], ['Ctrl / Cmd + Z', 'Undo (50 steps)'], ['1-9', 'Select a box by number'], ['Del', 'Remove a manual box (press twice)']] },
      { h: 'Zoom and pan', rows: [['+ / -', 'Zoom in or out'], ['0', 'Fit the picture'], ['Mouse wheel', 'Zoom at the pointer'], ['Space + drag', 'Move the picture']] }];
  });
  if (window.Why) window.Why.ready(function () { window.Why.mount($('#why'), 'annotate'); });
  init();
  window.__annotate = {
    ready: function () { return ready && !!entry() && !!LOADED[curKey()]; },
    state: function (mode) { return S[mode || curMode()]; }, entries: function () { return ENTRIES; }, current: function () { return entry() ? entry().id : null; },
    mode: curMode, saveStatus: function () { return SQ ? SQ.status() : null; }, conflicts: function () { return CONFLICTS; }, bases: function () { return BASES; },
    history: function (mode) { return H[mode || curMode()]; }, view: function () { return { vs: vs, cw: cw, ch: ch, vp: meta() ? params() : null }; },
    meta: meta, set: function () { return SET; }, suggestions: function () { return SUG[curKey()] || {}; }, select: function (i) { sel = i; render(); }, flush: flushDirty, count: function () { return ENTRIES.length; }, gotoId: gotoId
  };
})();
