/* The small popup form to PROPOSE a relationship between two known people ("Ada Lovelace is a parent of Grace Hopper"), and the one-click
 * "I agree" / "I disagree" / "Take back my entry" answers to a relationship someone entered. Both names are picked with the name combobox
 * (combobox.js) from the known names. A relationship is only ever what a reviewer says; nothing here looks at faces.
 * It is the app's one dialog (AppNav.openDialog: focus trap, Esc closes, focus returns). Text only through textContent (common.js). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, T = window.TreeLogic, api = window.WebApi.createApi();
  var namesLoader = window.NameCombo.loader(function () { return api.names(); });
  var knownPromise = null;

  function nav() { return window.AppNav; }
  function known() { if (!knownPromise) knownPromise = namesLoader().then(function (list) { return list || []; }); return knownPromise; }
  function isKnown(list, text) {
    var f = window.NameMatch.fold(text);
    return !!f && list.some(function (n) { return window.NameMatch.fold(n.name) === f; });
  }

  // opts: {a, b, kind, onSaved(link), onClose}
  function open(opts) {
    opts = opts || {};
    if (!nav()) return;
    var saved = false, busy = false;
    nav().openDialog('rf-title', function (box) {
      box.classList.add('relform');
      box.append(el('h2', { id: 'rf-title' }, 'Propose a relationship'));
      box.append(el('p', { class: 'help' }, 'Say how two people are related, only if you know it from a source (a record, a caption, the family). It is saved as a proposal and becomes confirmed when at least ' + T.CONFIRM_MIN + ' reviewers agree. Never guess from how faces look.'));
      var a = el('input', { id: 'rf-a', type: 'text', maxlength: '200', 'aria-label': 'Person A' });
      var b = el('input', { id: 'rf-b', type: 'text', maxlength: '200', 'aria-label': 'Person B' });
      a.value = opts.a || ''; b.value = opts.b || '';
      var kind = el('select', { id: 'rf-kind' });
      T.KINDS.forEach(function (k) { kind.append(el('option', { value: k.value }, k.label)); });
      kind.value = opts.kind || 'parent';
      var note = el('input', { id: 'rf-note', type: 'text', maxlength: '300' });
      var status = el('p', { class: 'msg', id: 'rf-status', role: 'status', 'aria-live': 'polite' });
      box.append(el('label', { class: 'lbl', for: 'rf-a' }, 'Person A'), a,
                 el('label', { class: 'lbl', for: 'rf-kind' }, 'Person A …'), kind,
                 el('label', { class: 'lbl', for: 'rf-b' }, 'Person B'), b,
                 el('label', { class: 'lbl', for: 'rf-note' }, 'Where do you know this from? (optional, only you and the project lead see it)'), note,
                 el('p', { class: 'help' }, 'Names are the names from file names (provisional). Pick them from the list.'), status);
      if (window.NameCombo) { window.NameCombo.attach(a, { load: namesLoader }); window.NameCombo.attach(b, { load: namesLoader }); }
      var row = el('div', { class: 'row' });
      var save = el('button', { type: 'button', class: 'b primary', id: 'rf-save' }, 'Propose this');
      var cancel = el('button', { type: 'button', class: 'b ghost', id: 'rf-cancel' }, 'Cancel');
      cancel.addEventListener('click', function () { nav().closeDialog(); });
      function say(t, bad) { status.className = 'msg' + (bad ? ' bad' : ''); status.textContent = t; }
      save.addEventListener('click', function () {
        if (busy) return;
        var na = window.NameCombo.tidy(a.value), nb = window.NameCombo.tidy(b.value);
        if (!na || !nb) { say('Choose both people first.', true); (na ? b : a).focus(); return; }
        known().then(function (list) {
          if (list.length && !isKnown(list, na)) { say('Person A is not one of the known names. Pick a name from the list.', true); a.focus(); return null; }
          if (list.length && !isKnown(list, nb)) { say('Person B is not one of the known names. Pick a name from the list.', true); b.focus(); return null; }
          if (window.NameMatch.fold(na) === window.NameMatch.fold(nb)) { say('Choose two different people.', true); b.focus(); return null; }
          busy = true; save.disabled = true; say('Saving...');
          return api.tree.propose({ person_a: na, person_b: nb, kind: kind.value, note: note.value, stance: 'agree' }).then(function (j) {
            saved = true;
            if (opts.onSaved) opts.onSaved(j.link);
            nav().closeDialog();
          }, function (e) { busy = false; save.disabled = false; say('Not saved: ' + e.message, true); });
        });
      });
      row.append(cancel, save);
      box.append(row);
    }, function () { if (!saved && opts.onClose) opts.onClose(); });
    var first = document.querySelector('#rf-a') && !document.querySelector('#rf-a').value ? document.querySelector('#rf-a') : document.querySelector('#rf-b');
    if (first && !first.value) first.focus();
  }

  // answer to a relationship that is already there (link = a link of GET /api/tree/family): stance 'agree' | 'disagree'
  function answer(link, stance) {
    return api.tree.propose({ person_a: link.a_label, person_b: link.b_label, kind: link.kind, note: link.my_note && link.my_note.charAt(0) !== '(' ? link.my_note : '', stance: stance }).then(function (j) { return j.link; });
  }
  function remove(link) { return api.tree.remove(link.my_id); }

  window.RelForm = { open: open, answer: answer, remove: remove };
})();
