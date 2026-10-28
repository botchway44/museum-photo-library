/* The one-line "why" banner at the top of a task: what the computer did and what the person's answer is for (text from applogic.js).
 * The person can close it; that is remembered for them and that task as a preference on the server (prefs.why_hidden), so it also holds on
 * another computer. The Home cards always show the line. Text only through textContent. Nothing is stored in the browser. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, L = window.AppLogic, api = window.WebApi.createApi();
  var hidden = [], loaded = null, known = false;
  function load() {
    if (!loaded) loaded = api.prefs().then(function (j) { hidden = (j && j.prefs && j.prefs.why_hidden) || []; known = true; }, function () { hidden = []; known = true; });
    return loaded;
  }
  // fills the element `box` for task `id`; hidden when the person closed it before, or when the task has no why line
  function mount(box, id) {
    if (!box) return;
    C.clear(box);
    var info = L.info(id);
    if (!known || !info || !info.why || L.whyHidden(hidden, id)) { box.classList.add('hidden'); return; }
    box.classList.remove('hidden');
    box.setAttribute('role', 'note');
    box.append(el('span', { class: 'whytext' }, info.why));
    var b = el('button', { type: 'button', class: 'whyclose', id: 'why-close', 'aria-label': 'Hide this note for ' + info.title, title: 'Hide this note' }, '×');
    b.addEventListener('click', function () {
      hidden = L.whyHide(hidden, id);
      api.setPrefs({ why_hidden: hidden }).catch(function () { /* the note simply comes back next time */ });
      box.classList.add('hidden'); C.clear(box);
      var m = document.getElementById('main'); if (m) m.focus();
    });
    box.append(b);
  }
  // runs fn when the person's preferences are known (after sign-in has been checked)
  function ready(fn) {
    var go = function () { load().then(fn, fn); };
    if (window.AppNav && window.AppNav.ready) window.AppNav.ready.then(go, go); else go();
  }
  window.Why = { mount: mount, ready: ready };
})();
