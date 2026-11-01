/* Shared top navigation, quick tour and keyboard cheat sheet, used by every signed-in page.
 * A page only needs <div id="appnav"></div> and this script. The nav asks /api/me (role, name) and /api/package (is there a face-labelling
 * task) and builds the links; admins also get Team and Admin. Text is only ever put in with textContent (see common.js). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, L = window.AppLogic, api = window.WebApi.createApi();
  var mount = $('#appnav');
  if (!mount) return;
  var state = { me: null, hasAnnotate: false, features: {}, current: L.navKey(location.pathname, location.search), links: {}, menus: [] };
  var lastFocus = null, dialog = null, shortcutProvider = null;

  // ---------------------------------------------------------------- building the bar
  function link(item, inMenu) {
    var a = el('a', { class: 'navlink', href: item.href, 'data-key': item.key }, item.label);
    state.links[item.key] = a;
    return a;
  }
  function closeMenus(except) {
    state.menus.forEach(function (m) { if (m !== except) setMenu(m, false); });
  }
  function setMenu(m, open) {
    m.panel.classList.toggle('hidden', !open);
    m.btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  function menu(label, id, right) {
    var wrap = el('div', { class: 'navmenu' + (right ? ' right' : '') });
    var btn = el('button', { type: 'button', class: 'navlink', id: id, 'aria-haspopup': 'true', 'aria-expanded': 'false', 'aria-controls': id + '-panel' });
    btn.append(document.createTextNode(label + ' '), el('span', { class: 'caret', 'aria-hidden': 'true' }, '▾'));
    var panel = el('div', { class: 'menupanel hidden', id: id + '-panel' });
    var m = { wrap: wrap, btn: btn, panel: panel };
    btn.addEventListener('click', function (ev) { ev.stopPropagation(); var open = panel.classList.contains('hidden'); closeMenus(m); setMenu(m, open); });
    wrap.append(btn, panel);
    state.menus.push(m);
    return m;
  }
  function narrow() { return window.matchMedia && window.matchMedia('(max-width:880px)').matches; }

  function build() {
    C.clear(mount);
    state.links = {}; state.menus = [];
    mount.className = 'appnav';
    mount.setAttribute('role', 'navigation');
    mount.setAttribute('aria-label', 'Main');
    var me = state.me, role = me && me.user ? me.user.role : 'reviewer';
    var items = L.navItems(role, state.hasAnnotate, state.features);
    var brand = el('a', { class: 'brand', href: 'home.html' }, 'Museum photo review');
    var toggle = el('button', { type: 'button', class: 'b ghost navtoggle', id: 'nav-toggle', 'aria-expanded': 'false', 'aria-controls': 'nav-links' }, 'Menu');
    var links = el('div', { class: 'navlinks', id: 'nav-links' });
    mount.append(brand, toggle, links);
    if (!me) return;            // not signed in (or still loading): brand only
    if (me.must_change) return; // forced password change: no way around it
    items.filter(function (i) { return i.key === 'home'; }).forEach(function (i) { links.append(link(i)); });
    var tasks = menu('Tasks', 'nav-tasks');
    items.filter(function (i) { return i.group === 'tasks'; }).forEach(function (i) { tasks.panel.append(link(i, true)); });
    links.append(tasks.wrap);
    items.filter(function (i) { return i.group === 'explore'; }).forEach(function (i) { links.append(link(i)); });
    var trees = menu('Trees', 'nav-trees');
    items.filter(function (i) { return i.group === 'trees'; }).forEach(function (i) { trees.panel.append(link(i, true)); });
    links.append(trees.wrap);
    items.filter(function (i) { return i.key === 'help'; }).forEach(function (i) { links.append(link(i)); });
    items.filter(function (i) { return i.group === 'admin'; }).forEach(function (i) { links.append(link(i)); });
    links.append(el('span', { class: 'navspacer' }));
    var um = menu(me.user.display_name || me.user.username, 'nav-user', true);
    um.btn.setAttribute('title', 'Your account');
    um.panel.append(el('div', { class: 'menuhead' }, 'Signed in as ' + me.user.username));
    var pw = el('a', { class: 'navlink', href: 'password.html', 'data-key': 'account' }, 'Change password');
    state.links.account = pw;
    var tour = el('button', { type: 'button', class: 'navlink', id: 'nav-tour' }, 'Show the quick tour');
    var keys = el('button', { type: 'button', class: 'navlink', id: 'nav-keys' }, 'Keyboard shortcuts (?)');
    var out = el('button', { type: 'button', class: 'navlink', id: 'nav-logout' }, 'Sign out');
    um.panel.append(pw, tour, keys, el('div', { class: 'menusep' }), out);
    links.append(um.wrap);
    tour.addEventListener('click', function () { closeMenus(); openTour(); });
    keys.addEventListener('click', function () { closeMenus(); openShortcuts(); });
    out.addEventListener('click', function () {
      out.disabled = true;
      api.logout().then(function () { C.go('login.html'); }, function () { C.go('login.html'); });
    });
    toggle.addEventListener('click', function () {
      var open = !mount.classList.contains('open');
      mount.classList.toggle('open', open);
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      applyNarrow();
    });
    applyNarrow();
    setCurrent(state.current);
  }
  // on a narrow screen the menus are shown as plain lists inside the opened bar; on a wide one they are drop-downs
  function applyNarrow() {
    state.menus.forEach(function (m) {
      if (m.btn.id === 'nav-user' && narrow()) { m.panel.classList.remove('hidden'); m.btn.classList.add('hidden'); }
      else if ((m.btn.id === 'nav-tasks' || m.btn.id === 'nav-trees') && narrow()) { m.panel.classList.remove('hidden'); m.btn.classList.add('hidden'); }
      else { m.btn.classList.remove('hidden'); if (!m.btn.getAttribute('aria-expanded') || m.btn.getAttribute('aria-expanded') === 'false') m.panel.classList.add('hidden'); }
    });
  }

  function setCurrent(key) {
    state.current = key;
    Object.keys(state.links).forEach(function (k) {
      var on = k === key;
      if (on) state.links[k].setAttribute('aria-current', 'page'); else state.links[k].removeAttribute('aria-current');
    });
    var t = $('#nav-tasks');
    if (t) t.classList.toggle('here', /^task:/.test(key) || key === 'annotate');
    var tr = $('#nav-trees');
    if (tr) tr.classList.toggle('here', key === 'hierarchy' || key === 'picturetree' || key === 'family');
    var u = $('#nav-user');
    if (u) u.classList.toggle('here', key === 'account');
  }

  document.addEventListener('click', function (ev) {
    if (!mount.contains(ev.target)) closeMenus();
  });
  mount.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') {
      var open = state.menus.filter(function (m) { return !m.panel.classList.contains('hidden') && !narrow(); })[0];
      if (open) { setMenu(open, false); open.btn.focus(); ev.stopPropagation(); }
    }
  });
  window.addEventListener('resize', applyNarrow);

  // ---------------------------------------------------------------- dialogs
  function focusables(root) {
    return Array.prototype.slice.call(root.querySelectorAll('a[href],button:not([disabled]),input,select,textarea,[tabindex]:not([tabindex="-1"])')).filter(function (e) { return e.offsetParent !== null; });
  }
  function closeDialog() {
    if (!dialog) return;
    var d = dialog; dialog = null;
    document.removeEventListener('keydown', docKey, true);
    d.overlay.remove();
    if (d.onClose) d.onClose();
    if (lastFocus && document.contains(lastFocus)) lastFocus.focus();
  }
  // while a window is open, Esc closes it and Tab cannot leave it, even when the focused button was just removed and focus fell back to the page
  function docKey(ev) {
    if (!dialog || dialog.overlay.contains(ev.target)) return;
    if (ev.key === 'Escape') { ev.stopPropagation(); closeDialog(); return; }
    if (ev.key === 'Tab') {
      var f = focusables(dialog.box);
      ev.preventDefault();
      if (f.length) (ev.shiftKey ? f[f.length - 1] : f[0]).focus(); else dialog.box.focus();
    }
  }
  function openDialog(titleId, build, onClose) {
    if (dialog) closeDialog();
    lastFocus = document.activeElement;
    var overlay = el('div', { class: 'overlay' });
    var box = el('div', { class: 'dialog', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId, tabindex: '-1' });
    overlay.append(box);
    build(box);
    document.body.append(overlay);
    dialog = { overlay: overlay, box: box, onClose: onClose };
    document.addEventListener('keydown', docKey, true);
    overlay.addEventListener('mousedown', function (ev) { if (ev.target === overlay) closeDialog(); });
    overlay.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') { ev.stopPropagation(); closeDialog(); return; }
      if (ev.key !== 'Tab') return;
      var f = focusables(box);
      if (!f.length) { ev.preventDefault(); return; }
      var first = f[0], last = f[f.length - 1];
      if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
      else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
    });
    var h = box.querySelector('h2');
    if (h) { h.setAttribute('tabindex', '-1'); h.focus(); } else box.focus();
    return dialog;
  }

  // ---------------------------------------------------------------- quick tour
  var TOUR = [
    { h: 'Welcome', p: ['This website helps the museum team check what a computer program guessed about the photograph collection. You look at photographs and answer short, simple questions.',
                        'Your answers are what make those guesses trustworthy. It does not matter how many you do: a few minutes helps.'] },
    { h: 'Start from Home', p: ['Home shows every task as a card, with how far you are and a rough time estimate. The big button at the top takes you straight to the next question you have not answered yet.',
                              'You can stop whenever you like. Next time, “Continue where you left off” brings you back to the same place.'] },
    { h: 'There are no wrong answers', p: ['If you are not sure, press “Not sure” or “Skip”. That is a useful answer too, and we would always rather have an honest “not sure” than a guess.',
                                        'Look at the photographs and decide for yourself; the computer’s opinion is only shown when a task needs it.'] },
    { h: 'Your answers are saved as you go', p: ['A small “Saved” message appears after each answer. Made a slip? Press Z (or the Undo button) to take back your last answer.',
                                                'Press ? on any page to see the keyboard shortcuts. The Help page explains each task and what happens to your answers.'] }
  ];
  function openTour() {
    var i = 0, title = 'tour-title';
    function draw(box) {
      C.clear(box);
      var s = TOUR[i];
      var dots = el('ol', { class: 'steps', 'aria-label': 'Step ' + (i + 1) + ' of ' + TOUR.length });
      TOUR.forEach(function (x, k) { dots.append(el('li', { class: k <= i ? 'on' : '' })); });
      box.append(dots, el('h2', { id: title }, s.h));
      s.p.forEach(function (t) { box.append(el('p', 0, t)); });
      var row = el('div', { class: 'row' });
      var skip = el('button', { type: 'button', class: 'b ghost', id: 'tour-skip' }, i === TOUR.length - 1 ? 'Close' : 'Skip the tour');
      skip.addEventListener('click', closeDialog);
      var right = el('div', { class: 'row small' });
      if (i > 0) { var back = el('button', { type: 'button', class: 'b ghost', id: 'tour-back' }, 'Back'); back.addEventListener('click', function () { i--; draw(box); focusHeading(box); }); right.append(back); }
      var nxt = el('button', { type: 'button', class: 'b primary', id: 'tour-next' }, i === TOUR.length - 1 ? 'Got it, let’s start' : 'Next');
      nxt.addEventListener('click', function () { if (i === TOUR.length - 1) closeDialog(); else { i++; draw(box); focusHeading(box); } });
      right.append(nxt);
      row.append(skip, right);
      box.append(row);
    }
    function focusHeading(box) { var h = box.querySelector('h2'); if (h) { h.setAttribute('tabindex', '-1'); h.focus(); } }
    openDialog(title, draw, function () { api.setPrefs({ intro_done: true }).catch(function () {}); });
  }

  // ---------------------------------------------------------------- keyboard cheat sheet
  var BASE_KEYS = [
    { h: 'Anywhere', rows: [['?', 'Show or hide this list'], ['Esc', 'Close a window or leave a text box'], ['Tab', 'Move to the next button or field']] }
  ];
  function setShortcuts(fn) { shortcutProvider = fn; }
  function openShortcuts() {
    var sections = (shortcutProvider ? shortcutProvider() : []).concat(BASE_KEYS);
    openDialog('keys-title', function (box) {
      box.append(el('h2', { id: 'keys-title' }, 'Keyboard shortcuts'));
      box.append(el('p', { class: 'help' }, 'Shortcuts are switched off while you are typing in a box. Everything can also be done with the buttons.'));
      sections.forEach(function (s) {
        box.append(el('h3', 0, s.h));
        var t = el('table', { class: 'keytable' }), tb = el('tbody');
        s.rows.forEach(function (r) { var tr = el('tr'), td = el('td'); String(r[0]).split(' / ').forEach(function (k, n) { if (n) td.append(document.createTextNode(' or ')); td.append(el('kbd', 0, k)); }); tr.append(td, el('td', 0, r[1])); tb.append(tr); });
        t.append(tb); box.append(t);
      });
      var close = el('button', { type: 'button', class: 'b primary', id: 'keys-close' }, 'Close');
      close.addEventListener('click', closeDialog);
      box.append(el('div', { class: 'row' }), close);
    });
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== '?' || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (ev.target && ev.target.isContentEditable)) return;
    if (!state.me || state.me.must_change) return;
    ev.preventDefault();
    if (dialog && dialog.box.querySelector('#keys-title')) closeDialog(); else openShortcuts();
  });

  // ---------------------------------------------------------------- start
  build();
  var me = api.me().then(function (m) {
    state.me = m;
    if (m.must_change) { build(); return; }
    return api.packageInfo().then(function (p) { state.hasAnnotate = !!(p && p.counts && p.counts.annotate); state.features = (p && p.features) || {}; }, function () {}).then(build);
  }, function () {});
  window.AppNav = { me: function () { return state.me; }, setCurrent: setCurrent, current: function () { return state.current; }, openTour: openTour, openShortcuts: openShortcuts, closeDialog: closeDialog,
                    setShortcuts: setShortcuts, openDialog: openDialog, ready: me };
})();
