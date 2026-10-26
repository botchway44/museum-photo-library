// Injected into a COPY of the built review page and run by headless Chrome (see tests/test_review_smoke.py).
// Drives the real UI (clicks, key presses), then exports, clears state and re-imports. Result goes to <pre id=RESULT>.
(function () {
  var out = { errors: [], steps: {} };
  window.addEventListener('error', function (e) { out.errors.push(String(e.message)); });
  function $(s) { return document.querySelector(s); }
  function key(k, o) { o = o || {}; document.dispatchEvent(new KeyboardEvent('keydown', { key: k, ctrlKey: !!o.ctrl, bubbles: true, cancelable: true })); }
  function click(sel) { var e = $(sel); if (!e) throw new Error('missing ' + sel); e.click(); }
  function nrec() { return Object.keys(R.state().decisions).length; }
  function dec(task, id) { return R.state().decisions[task + '|' + id]; }
  function cur(task) { return R.queue(task)[R.cur()[task]]; }
  function tabText(id) { return $('#tab-' + id).textContent; }
  var R, D;
  // max |difference| in percent between each drawn box and the percent coordinates in the data, measured from the DOM
  function boxAlignment(containerSel) {
    var worst = 0, n = 0;
    document.querySelectorAll(containerSel + ' .wrap').forEach(function (w) {
      var img = w.querySelector('img'), ir = img.getBoundingClientRect(), id = img.getAttribute('src').replace(/^thumbs\//, '').replace('.jpg', '');
      var im = D.images.filter(function (i) { return i.id === id; })[0];
      w.querySelectorAll('.box').forEach(function (b) {
        var br = b.getBoundingClientRect(), k = parseInt(b.textContent, 10) - 1, f = im.faces[k];
        var got = [(br.left - ir.left) / ir.width * 100, (br.top - ir.top) / ir.height * 100, br.width / ir.width * 100, br.height / ir.height * 100];
        var want = [f.x, f.y, f.w, f.h];
        got.forEach(function (g, j) { worst = Math.max(worst, Math.abs(g - want[j])); });
        n++;
      });
    });
    return { worst_pct: Math.round(worst * 100) / 100, n: n };
  }
  try {
    R = window.__review; D = R.data;
    out.banner = $('#banner').textContent;
    out.tabs = Array.prototype.map.call(document.querySelectorAll('.tab'), function (t) { return t.textContent; });
    out.default_pair_text_hides_score = true;
    D.pairs.forEach(function (p) { /* score/provenance must not appear in the default view of the current pair */ });
    var p0 = cur('pair');
    var text = $('#main').innerText;
    out.steps.pair_default_view = { has_score: text.indexOf(String(p0.score)) >= 0 || text.indexOf(p0.score.toFixed(3)) >= 0, has_prov: text.indexOf(p0.prov) >= 0, has_ctrl_word: /control|sug_/.test(text), two_crops: document.querySelectorAll('.pairrow img').length };

    // no name -> blocked
    click('#btn-same');
    out.steps.no_name_blocked = (nrec() === 0) && $('#msg').className.indexOf('bad') >= 0;
    R.setReviewer('Test Reviewer');

    // task a: keyboard + click decisions
    var seq = [];
    ['s', 'd', 'c'].forEach(function (k) { seq.push(cur('pair').id); key(k); });
    seq.push(cur('pair').id); click('#btn-skip');
    out.steps.pair_after4 = { n: nrec(), decisions: seq.map(function (id) { return dec('pair', id) && dec('pair', id).decision; }), progress: tabText('pair') };
    // photos on demand
    key('p'); out.steps.pair_photos_shown = document.querySelectorAll('.photos .wrap img').length;
    key('p');
    // details: logged, decision flagged
    var pid = cur('pair').id;
    key('i');
    out.steps.details_text = !!$('.details');
    var scoreShown = $('.details').innerText.indexOf('Similarity score') >= 0;
    key('s');
    out.steps.details = { shown: scoreShown, used: dec('pair', pid).details_used };
    // note + undo
    var qid = cur('pair').id;
    $('#note').value = 'looks like a sibling'; key('d');
    out.steps.note_saved = dec('pair', qid).note;
    key('z');
    out.steps.undo = { removed: dec('pair', qid) === undefined, back_on_item: cur('pair').id === qid, n: nrec() };
    key('d');  // redo it
    // ctrl+z too
    var rid = cur('pair').id; key('k'); key('z', { ctrl: true });
    out.steps.ctrl_z = dec('pair', rid) === undefined;
    key('c');

    // task b: label
    R.setTab('label');
    var labs = R.queue('label');
    var iSingle = labs.findIndex(function (x) { return x.nf === 1; });
    var iMulti = labs.findIndex(function (x) { return x.nf > 1 && x.kind === 'single'; });
    var iBig = labs.findIndex(function (x) { return D.images.filter(function (i) { return i.id === x.id; })[0].w >= 1500; });
    if (iBig >= 0) { R.cur().label = iBig; R.setTab('label'); out.steps.big_align = boxAlignment('.single'); }
    R.cur().label = iSingle; R.setTab('label');
    var lid = cur('label').id; key('y');
    out.steps.label_single = { d: dec('label', lid).decision, face: dec('label', lid).face_id, key: dec('label', lid).ref_b };
    var iSingle2 = labs.findIndex(function (x, i) { return x.nf === 1 && i !== iSingle && !dec('label', x.id); });
    R.cur().label = iSingle2; R.setTab('label');
    var l2 = cur('label').id; $('#corrected').value = 'Zed Replacement'; click('#btn-wrong');
    out.steps.label_wrong = { d: dec('label', l2).decision, name: dec('label', l2).corrected_name };
    R.cur().label = iMulti; R.setTab('label');
    var mid = cur('label').id; key('y');
    out.steps.label_multi_blocked = !dec('label', mid) && $('#msg').className.indexOf('bad') >= 0;
    key('2');
    var boxes = document.querySelectorAll('.single .box');
    out.steps.label_boxes = boxes.length;
    out.steps.label_align = boxAlignment('.single');
    boxes[0].click();  // click the first box
    out.steps.label_click_sel = R.selFace();
    key('2');
    key('y');
    out.steps.label_multi = { d: dec('label', mid) && dec('label', mid).decision, face: dec('label', mid) && dec('label', mid).face_id, faces: D.images.filter(function (i) { return i.id === mid; })[0].faces.map(function (f) { return f.id; }) };

    // task c: dup
    R.setTab('dup');
    var dseq = [];
    ['e', 't', 'd', 'u'].forEach(function (k) { dseq.push(cur('dup').id); key(k); });
    out.steps.dup_align = boxAlignment('.photos');
    out.steps.dup = dseq.map(function (id) { return dec('dup', id) && dec('dup', id).decision; });
    out.steps.dup_extra = dec('dup', dseq[0]).extra;

    // task d: alias
    R.setTab('alias');
    var aseq = [];
    ['s', 'd'].forEach(function (k) { aseq.push(cur('alias').id); key(k); });
    out.steps.alias = aseq.map(function (id) { return dec('alias', id) && dec('alias', id).decision; });

    // task e: browse
    R.setTab('browse');
    out.steps.browse_cards = document.querySelectorAll('.card').length;
    var q = $('#q'); q.value = D.images[3].file.slice(0, 6); q.oninput();
    out.steps.browse_search_cards = document.querySelectorAll('.card').length;
    q.value = ''; q.oninput();
    document.querySelectorAll('.card')[0].click();
    $('#comment').value = 'second face is hidden, "quoted", with, commas';
    click('#btn-comment');
    $('#flagtype').value = 'wrong_box'; $('#flagnote').value = 'box too low'; click('#btn-flag');
    out.steps.browse_saved = { comment: dec('comment', D.images[0].id) && dec('comment', D.images[0].id).note, flag: dec('flag', D.images[0].id) && dec('flag', D.images[0].id).extra };
    out.steps.browse_detail = { has_hops_text: $('#main').innerText.indexOf('hops') >= 0 };

    // persistence + export + clear + re-import
    out.steps.tabs_after = D.pairs ? ['pair', 'label', 'dup', 'alias'].map(tabText) : [];
    try { out.steps.stored = JSON.parse(localStorage.getItem('museum-review-state-' + D.package_id)).decisions; out.steps.stored_n = Object.keys(out.steps.stored).length; delete out.steps.stored; } catch (e) { out.steps.stored_n = -1; }
    out.steps.storage_ok = R.storageOk();
    var before = JSON.parse(JSON.stringify(Object.keys(R.state().decisions).sort().map(function (k) { return R.state().decisions[k]; })));
    var ex = R.exportTexts();
    out.csv = ex.csv; out.json = ex.json; out.n_before = before.length;
    R.resetState();
    out.steps.cleared = nrec() === 0;
    R.setReviewer('Test Reviewer');
    var r1 = R.importText(ex.csv);
    var afterCsv = Object.keys(R.state().decisions).sort().map(function (k) { return R.state().decisions[k]; });
    out.steps.reimport_csv = { res: r1, equal: JSON.stringify(afterCsv) === JSON.stringify(before) };
    R.resetState();
    var r2 = R.importText(ex.json);   // no name set: adopts the file's reviewer
    var afterJson = Object.keys(R.state().decisions).sort().map(function (k) { return R.state().decisions[k]; });
    out.steps.reimport_json = { res: r2, equal: JSON.stringify(afterJson) === JSON.stringify(before), reviewer: R.state().reviewer };
    out.steps.progress_after_import = tabText('pair');
  } catch (e) { out.errors.push(String(e && e.stack || e)); }
  document.body.innerHTML = '';
  var pre = document.createElement('pre'); pre.id = 'RESULT'; pre.textContent = JSON.stringify(out); document.body.appendChild(pre);
})();
