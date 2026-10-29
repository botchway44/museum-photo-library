/* Name combobox (WAI-ARIA 1.2 editable combobox with a listbox popup). Vanilla JS, no inline styles or handlers (strict CSP: positions are
 * set through the CSS object model).
 *
 *   var ctl = NameCombo.attach(inputElement, {
 *     load: function () { return Promise.resolve([{name, count}]); },   // the known names (see NameCombo.loader)
 *     suggestions: function () { return ['Name', ...]; },               // OPTIONAL: only for the assisted pass; shown in a separate labelled group
 *     onPick: function (name) {}                                        // OPTIONAL
 *   });
 *   ctl.picked()    true when the current value was chosen from the list (or the 'Did you mean' button) and not edited since
 *   ctl.sync()      call after setting input.value from code (updates the 'new name' tag and the hint)
 *   ctl.destroy()
 *
 * The popup is a fixed-position popover on <body>: it does not move the page layout, stays inside the viewport and sits above dialogs.
 * Typed text is always allowed and kept as typed (only surrounding/duplicate spaces are tidied when the field loses focus).
 * The popup never ranks the file name or any computer suggestion unless `suggestions` is given.
 * Keys: Down/Up open and move, Enter chooses the highlighted name (nothing highlighted: the typed text stays), Esc closes (and is not
 * passed on, so a dialog stays open), Tab leaves. All other keys type into the field; the pages' one-letter shortcuts ignore INPUT fields.
 */
(function (root) {
  'use strict';
  var NM = (typeof module !== 'undefined' && module.exports) ? require('./namematch.js') : root.NameMatch;
  var MAX_ITEMS = 8, uid = 0, current = null;

  function loader(fetchNames) {          // memoised per page: one request, shared by every combobox of the page
    var p = null;
    return function () {
      if (!p) p = Promise.resolve().then(fetchNames).then(function (j) { return (j && j.names) || []; }, function () { p = null; return null; });
      return p;
    };
  }

  function attach(input, opts) {
    opts = opts || {};
    var doc = input.ownerDocument, id = ++uid, entries = [], loaded = false, open = false, active = -1, shown = [], picked = false, pickedValue = null;
    var wrap = doc.createElement('div'); wrap.className = 'nc-wrap';
    input.parentNode.insertBefore(wrap, input); wrap.appendChild(input);
    var toggle = doc.createElement('button'); toggle.type = 'button'; toggle.className = 'nc-toggle'; toggle.tabIndex = -1;
    toggle.setAttribute('aria-label', 'Show known names'); toggle.textContent = '▾';
    wrap.appendChild(toggle);
    var statusEl = doc.createElement('div'); statusEl.className = 'nc-status'; statusEl.id = 'nc-status-' + id; statusEl.setAttribute('role', 'status');
    wrap.parentNode.insertBefore(statusEl, wrap.nextSibling);
    var listId = 'nc-list-' + id;
    input.setAttribute('role', 'combobox'); input.setAttribute('aria-autocomplete', 'list'); input.setAttribute('aria-haspopup', 'listbox');
    input.setAttribute('aria-expanded', 'false'); input.setAttribute('aria-controls', listId); input.setAttribute('autocomplete', 'off');
    input.setAttribute('aria-describedby', ((input.getAttribute('aria-describedby') || '') + ' ' + statusEl.id).trim());
    input.setAttribute('data-picked', '0');
    if (!input.getAttribute('placeholder')) input.setAttribute('placeholder', 'Type a name or choose one');
    input.classList.add('nc-input');

    var pop = doc.createElement('div'); pop.className = 'nc-pop';
    var live = doc.createElement('div'); live.className = 'nc-live'; live.setAttribute('role', 'status');
    var list = doc.createElement('div'); list.id = listId; list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', 'Known names');
    var foot = doc.createElement('div'); foot.className = 'nc-foot';
    pop.appendChild(live); pop.appendChild(list); pop.appendChild(foot);
    pop.addEventListener('mousedown', function (e) { e.preventDefault(); });     // keep the focus (and the caret) in the field

    function setPicked(v, name) { picked = v; pickedValue = v ? name : null; input.setAttribute('data-picked', v ? '1' : '0'); }
    function entryCount(name) { for (var i = 0; i < entries.length; i++) if (entries[i].name === name) return entries[i].count; return null; }

    function status() {
      var t = NM.tidy(input.value), st = loaded ? NM.status(entries, t) : { state: 'empty', hint: null };
      statusEl.textContent = '';
      if (st.state === 'known') {
        var s0 = doc.createElement('span'); s0.className = 'nc-known'; s0.textContent = 'In the list: ' + NM.plural(entryCount(t) || 0); statusEl.appendChild(s0);
      }
      if (st.state === 'new' && !st.hint) {
        var s1 = doc.createElement('span'); s1.className = 'nc-tag'; s1.textContent = 'New name: this spelling is not in the list yet'; statusEl.appendChild(s1);
      }
      if (st.hint) {
        var s2 = doc.createElement('span'); s2.className = 'nc-hint';
        s2.appendChild(doc.createTextNode('Did you mean '));
        var b = doc.createElement('strong'); b.textContent = st.hint.name; s2.appendChild(b); s2.appendChild(doc.createTextNode('? '));
        var btn = doc.createElement('button'); btn.type = 'button'; btn.className = 'b ghost nc-use'; btn.textContent = 'Use this spelling';
        btn.setAttribute('aria-label', 'Use the spelling ' + st.hint.name);
        btn.addEventListener('click', function () { choose(st.hint.name, false); input.focus(); });
        s2.appendChild(btn); statusEl.appendChild(s2);
        var s3 = doc.createElement('span'); s3.className = 'nc-tag'; s3.textContent = ' New name: this spelling is not in the list yet'; statusEl.appendChild(s3);
      }
    }

    function build() {
      var q = input.value, sugg = (opts.suggestions ? opts.suggestions() : []) || [], seen = {}, groups = [];
      var sg = [];
      sugg.forEach(function (n) {
        var f = NM.fold(n); if (!f || seen[f] || (q && NM.fold(n).indexOf(NM.fold(q)) < 0 && !NM.fold(q).split(' ').every(function (t) { return f.indexOf(t) >= 0; }))) return;
        seen[f] = 1; sg.push({ name: n, count: entryCount(n) });
      });
      var all = NM.rank(entries.filter(function (e) { return !seen[e.fold]; }), q, MAX_ITEMS);
      if (sg.length) groups.push({ label: 'Suggested by the computer (not confirmed)', cls: 'nc-sug', items: sg });
      groups.push({ label: sg.length ? 'All known names' : '', cls: '', items: all });
      return { groups: groups, total: all.total, shown: all.length };
    }

    function optionEl(it, n) {
      var o = doc.createElement('div'); o.className = 'nc-opt'; o.id = listId + '-o' + n; o.setAttribute('role', 'option'); o.setAttribute('aria-selected', 'false');
      var cnt = it.count === null || it.count === undefined ? '' : NM.plural(it.count);
      o.setAttribute('aria-label', it.name + (cnt ? ', ' + cnt : ''));
      var a = doc.createElement('span'); a.className = 'nc-n'; a.textContent = it.name; o.appendChild(a);
      if (cnt) { var c = doc.createElement('span'); c.className = 'nc-c'; c.textContent = cnt; o.appendChild(c); }
      o.addEventListener('mousemove', function () { if (active !== n) setActive(n, false); });
      o.addEventListener('click', function (e) { e.preventDefault(); choose(it.name, true); });
      return o;
    }

    function render() {
      var b = build(); list.textContent = ''; shown = [];
      b.groups.forEach(function (g) {
        if (!g.items.length) return;
        var host = list;
        if (g.label) {
          host = doc.createElement('div'); host.setAttribute('role', 'group'); host.setAttribute('aria-label', g.label.replace(/ \(.*$/, ''));
          var h = doc.createElement('div'); h.className = 'nc-gh ' + g.cls; h.setAttribute('aria-hidden', 'true'); h.textContent = g.label; host.appendChild(h);
          list.appendChild(host);
        }
        g.items.forEach(function (it) { var o = optionEl(it, shown.length); host.appendChild(o); shown.push({ name: it.name, el: o }); });
      });
      if (!shown.length) {
        var e0 = doc.createElement('div'); e0.className = 'nc-empty'; e0.textContent = loaded ? 'No known name matches. You can keep what you typed.' : 'Loading names... you can already type a name.';
        list.appendChild(e0);
      }
      foot.textContent = b.total > b.shown ? 'Showing ' + b.shown + ' of ' + b.total + ' names. Keep typing to narrow the list.' : '';
      foot.style.display = foot.textContent ? '' : 'none';
      live.textContent = shown.length ? shown.length + (b.total > b.shown ? ' of ' + b.total : '') + ' names available. Use the up and down arrow keys.' : 'No known name matches.';
      active = -1; input.removeAttribute('aria-activedescendant');
    }

    function setActive(n, scroll) {
      if (active >= 0 && shown[active]) { shown[active].el.classList.remove('on'); shown[active].el.setAttribute('aria-selected', 'false'); }
      active = n;
      if (n >= 0 && shown[n]) {
        var o = shown[n].el; o.classList.add('on'); o.setAttribute('aria-selected', 'true'); input.setAttribute('aria-activedescendant', o.id);
        if (scroll !== false) o.scrollIntoView({ block: 'nearest' });
      } else input.removeAttribute('aria-activedescendant');
    }

    function onScroll(e) { if (e && e.target && (e.target === pop || pop.contains(e.target))) return; place(); }
    function place() {
      var keep = pop.scrollTop, r = input.getBoundingClientRect(), vw = root.innerWidth, vh = root.innerHeight, M = 8;
      if (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) { close(); return; }
      pop.style.maxHeight = 'none';
      var w = Math.min(Math.max(r.width, 280), vw - 2 * M), left = Math.max(M, Math.min(r.left, vw - w - M));
      pop.style.width = w + 'px'; pop.style.left = left + 'px';
      var sb = statusEl.textContent && statusEl.getBoundingClientRect().height > 0 ? Math.max(r.bottom, statusEl.getBoundingClientRect().bottom) : r.bottom;   // keep the tag / hint below the field visible
      var natural = Math.min(pop.scrollHeight, 420), below = vh - sb - M - 2, above = r.top - M - 2;
      var useBelow = below >= Math.min(natural, 220) || below >= above, h = Math.max(80, Math.min(natural, useBelow ? below : above));
      pop.style.maxHeight = h + 'px';
      pop.style.top = (useBelow ? sb + 2 : Math.max(M, r.top - h - 2)) + 'px';
      pop.classList.toggle('up', !useBelow);
      pop.scrollTop = keep;
    }

    var mo = null;
    function openList(explicit) {
      if (input.disabled || input.readOnly) return;
      if (current && current !== api) current.close();
      render();
      if (explicit !== true && loaded && !shown.length) { close(); return; }   // typing with no match: no empty box, the 'new name' tag below says it
      if (!open) {
        open = true; current = api; doc.body.appendChild(pop); input.setAttribute('aria-expanded', 'true');
        root.addEventListener('resize', place); doc.addEventListener('scroll', onScroll, true);
        if (root.MutationObserver) { mo = new root.MutationObserver(function () { if (!input.isConnected) close(); }); mo.observe(doc.body, { childList: true, subtree: true }); }
      }
      place();
    }
    function close() {
      if (!open) return;
      open = false; if (current === api) current = null;
      if (pop.parentNode) pop.parentNode.removeChild(pop);
      input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); active = -1;
      root.removeEventListener('resize', place); doc.removeEventListener('scroll', onScroll, true);
      if (mo) { mo.disconnect(); mo = null; }
    }
    var internal = false;
    function fire() { internal = true; try { input.dispatchEvent(new root.Event('input', { bubbles: true })); } finally { internal = false; } }
    function choose(name, fromPopup) {
      input.value = name; fire();              // the page's own 'input' handlers run (they may clear the pick flag: set it after)
      setPicked(true, name); status(); close();
      if (opts.onPick) opts.onPick(name);
      if (fromPopup) input.focus();
    }

    input.addEventListener('input', function () {
      if (picked && input.value !== pickedValue) setPicked(false);
      status();
      if (!internal && doc.activeElement === input) openList();
    });
    input.addEventListener('click', function () { if (!open && doc.activeElement === input) openList(true); });
    toggle.addEventListener('mousedown', function (e) { e.preventDefault(); });
    toggle.addEventListener('click', function () { if (open) close(); else { input.focus(); openList(true); } });
    input.addEventListener('keydown', function (e) {
      var k = e.key;
      if (e.ctrlKey || e.metaKey) return;
      if (k === 'ArrowDown' || k === 'ArrowUp') {
        e.preventDefault();
        if (!open) { openList(true); if (k === 'ArrowDown' && !e.altKey) setActive(0); else if (k === 'ArrowUp') setActive(shown.length - 1); return; }
        if (e.altKey) return;
        var n = shown.length; if (!n) return;
        if (k === 'ArrowDown') setActive(active + 1 >= n ? -1 : active + 1); else setActive(active <= 0 ? (active === -1 ? n - 1 : -1) : active - 1);
      } else if (k === 'Enter') {
        if (open && active >= 0 && shown[active]) { e.preventDefault(); e.stopImmediatePropagation(); choose(shown[active].name, false); }
        else close();
      } else if (k === 'Escape') {
        if (open) { e.preventDefault(); e.stopPropagation(); close(); }
      } else if (k === 'Tab') close();
    });
    input.addEventListener('blur', function () {
      close();
      var t = NM.tidy(input.value);
      if (t !== input.value) { input.value = t; fire(); }
      status();
    });

    opts.load().then(function (list0) {
      if (list0) { entries = NM.prepare(list0); loaded = true; }
      status(); if (open) { render(); place(); }
    });
    status();

    var api = {
      input: input, picked: function () { return picked && input.value === pickedValue; }, sync: function () { if (picked && input.value !== pickedValue) setPicked(false); status(); },
      close: close, open: function () { openList(true); }, destroy: function () { close(); if (statusEl.parentNode) statusEl.parentNode.removeChild(statusEl); }
    };
    return api;
  }

  var out = { attach: attach, loader: loader, tidy: function (s) { return NM.tidy(s); } };
  if (typeof module !== 'undefined' && module.exports) module.exports = out; else root.NameCombo = out;
})(typeof window !== 'undefined' ? window : this);
