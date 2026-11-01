/* Family tree: ONLY relationships that reviewers entered (parent, child, spouse, sibling). A relationship is "confirmed" when at least two reviewers
 * agree and nobody disagrees; until then it is "proposed" and drawn differently (dashed, amber, tagged). The computer never works a relationship out
 * from faces, album folders or names, and the page says so. People are rows of round pictures by generation; every line is also in the list on the
 * right, so the page works with the keyboard and with a screen reader. Layout maths is in treelogic.js (unit-tested). Plain SVG, no inline styles.
 * Text only through textContent (common.js). */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, E = window.ExploreLogic, T = window.TreeLogic, X = window.Explore, api = window.WebApi.createApi();
  var NS = 'http://www.w3.org/2000/svg';
  var state = T.parseFamily(location.search);
  var data = null, people = null, lay = null, token = 0, ready = false, refs = {}, byKey = {};
  var namesLoader = window.NameCombo.loader(function () { return api.names(); });
  C.watchOnline();

  function svg(tag, attrs) {
    var e = document.createElementNS(NS, tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { if (attrs[k] !== undefined && attrs[k] !== null && attrs[k] !== false) e.setAttribute(k, String(attrs[k])); });
    return e;
  }
  function here() { return T.familyHref(state.root); }
  function say(t, bad) { C.setMsg(t, bad); if (t && !bad) setTimeout(function () { if ($('#msg') && $('#msg').textContent === t) C.setMsg(''); }, 4000); }

  // ---------------------------------------------------------------- shell
  function buildShell() {
    var main = $('#main');
    C.clear(main);
    var bar = el('div', { class: 'xbar fbar', role: 'group', 'aria-label': 'Family tree options' });
    var who = el('input', { id: 'fam-person', type: 'text', maxlength: '200', 'aria-label': 'Whose family tree', placeholder: 'Type a name or choose one' });
    var lbl = el('label', { class: 'lbl glab', for: 'fam-person' }, 'Family of');
    var pf = el('span', { class: 'pickfield' }); pf.append(who);
    var go = el('button', { type: 'button', class: 'b tb', id: 'fam-go' }, 'Show');
    function submit() { var t = window.NameCombo.tidy(who.value); if (t) setRoot(t); }
    go.addEventListener('click', submit);
    who.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); submit(); } });
    var depth = el('select', { id: 'fam-depth', 'aria-label': 'How many steps from the person' });
    [1, 2, 3, 4].forEach(function (n) { depth.append(el('option', { value: String(n) }, n + (n === 1 ? ' step' : ' steps'))); });
    depth.addEventListener('change', function () { state.depth = Number(depth.value); pushLoad(); });
    var shows = el('span', { class: 'gshow', role: 'group', 'aria-label': 'Which relationships to show' });
    [['confirmed', 'Confirmed'], ['proposed', 'Proposed'], ['rejected', 'Marked wrong']].forEach(function (s) {
      var l = el('label', { class: 'xcheck', for: 'fam-show-' + s[0] }), c = el('input', { type: 'checkbox', id: 'fam-show-' + s[0] });
      c.addEventListener('change', function () {
        var on = ['confirmed', 'proposed', 'rejected'].filter(function (k) { var b = $('#fam-show-' + k); return b && b.checked; });
        if (!on.length) { c.checked = true; return; }
        state.show = on; pushLoad();
      });
      l.append(c, document.createTextNode(' ' + s[1])); shows.append(l); refs['show_' + s[0]] = c;
    });
    var propose = el('button', { type: 'button', class: 'b primary tb', id: 'fam-propose' }, 'Propose a relationship');
    propose.addEventListener('click', function () { openForm({ a: data ? data.people.filter(function (p) { return p.root; })[0].label : '' }); });
    bar.append(lbl, pf, go, depth, shows, propose);
    var line = el('p', { class: 'gline famnote', id: 'famline' }, T.FAMILY_NOTE + ' A line is confirmed when ' + T.CONFIRM_MIN + ' reviewers agree and nobody disagrees.');
    var stage = el('div', { class: 'stage famstage' });
    var left = el('div', { class: 'fampane', id: 'fampane' });
    var s = svg('svg', { id: 'fsvg', class: 'fsvg hidden', role: 'group', 'aria-label': 'Family tree. Only relationships that reviewers entered. Tab moves between people and lines; Enter opens one.', preserveAspectRatio: 'xMidYMid meet' });
    var defs = svg('defs'), cp = svg('clipPath', { id: 'clip-fam' }); cp.append(svg('circle', { r: T.R })); defs.append(cp);
    var ge = svg('g', { class: 'fedges' }), gn = svg('g', { class: 'fnodes' });
    s.append(defs, ge, gn);
    var over = el('div', { class: 'famover', id: 'famover' });
    var legend = el('details', { class: 'glegend famlegend', id: 'famlegend' });
    legend.append(el('summary', 0, 'Legend'));
    var ul = el('ul', { class: 'gleglist' });
    [['confirmed', 'Solid green: confirmed (' + T.CONFIRM_MIN + ' reviewers agree, nobody disagrees).'], ['proposed', 'Dashed amber, tagged “proposed”: entered but not confirmed yet.'], ['rejected', 'Dotted red: reviewers say it is wrong (only when shown).']].forEach(function (l) {
      var li = el('li'), look = T.lineLook(l[0]), sw = svg('svg', { class: 'gsample', width: 34, height: 10, 'aria-hidden': 'true', focusable: 'false' });
      sw.append(svg('line', { x1: 2, y1: 5, x2: 32, y2: 5, class: look.cls, 'stroke-width': 3, 'stroke-dasharray': look.dash || null }));
      li.append(sw, el('span', 0, l[1])); ul.append(li);
    });
    ['A parent line runs from the parent (above) to the child (below).', 'Spouses stand side by side; siblings are joined by an arc above.', 'Names come from file names and are provisional.'].forEach(function (t) { ul.append(el('li', 0, t)); });
    legend.append(ul);
    left.append(s, over, legend);
    var side = el('aside', { class: 'side wide famside', id: 'famside', 'aria-label': 'Relationships as a list' });
    stage.append(left, side);
    var ctl = el('div', { class: 'ctl' });
    var sum = el('span', { class: 'pos', id: 'famsum', 'aria-live': 'polite' }, 'Loading...');
    ctl.append(X.toolbar([el('a', { class: 'b ghost tb', id: 'btn-back', href: 'browse.html' }, '← Browse')], [sum], [X.keysButton()]));
    main.append(bar, line, stage, ctl);
    Object.assign(refs, { who: who, depth: depth, svg: s, ge: ge, gn: gn, over: over, side: side, sum: sum, propose: propose, legend: legend });
    window.NameCombo.attach(who, { load: namesLoader, onPick: function () { submit(); } });
  }
  function syncControls() {
    refs.depth.value = String(state.depth);
    ['confirmed', 'proposed', 'rejected'].forEach(function (k) { refs['show_' + k].checked = state.show.indexOf(k) >= 0; });
    var root = data ? data.people.filter(function (p) { return p.root; })[0] : null;
    if (document.activeElement !== refs.who && root) refs.who.value = root.label;
    if (!state.root && document.activeElement !== refs.who) refs.who.value = '';
  }

  // ---------------------------------------------------------------- loading
  function setRoot(name, noPush) {
    state.root = T.personFromId(name);
    if (!noPush) { try { history.pushState(null, '', here()); } catch (e) { /* ignore */ } }
    load();
  }
  function pushLoad() { try { history.replaceState(null, '', T.familyHref(state.root) + (state.root ? '&' : '?') + 'depth=' + state.depth + '&show=' + state.show.join(',')); } catch (e) { /* ignore */ } load(); }
  function load() {
    var my = ++token;
    syncControls();
    if (!state.root) {
      data = null; clearPicture();
      api.tree.people().then(function (j) { if (my !== token) return; people = j; drawOverview(); }, function (e) { if (my === token && !(e && e.status === 401)) refs.sum.textContent = 'Could not load: ' + e.message; });
      return;
    }
    api.tree.family(T.familyQuery(state)).then(function (j) {
      if (my !== token) return;
      data = j; byKey = {}; j.people.forEach(function (p) { byKey[p.key] = p; });
      draw(); syncControls();
    }, function (e) {
      if (my !== token || (e && e.status === 401)) return;
      if (e && e.status === 404) { data = null; clearPicture(); refs.over.append(el('p', { class: 'xempty' }, 'That name is not one of the known names. Pick a name from the list.')); refs.sum.textContent = ''; return; }
      refs.sum.textContent = 'Could not load: ' + (e && e.message ? e.message : 'unknown error');
    });
  }
  function clearPicture() {
    C.clear(refs.ge); C.clear(refs.gn); C.clear(refs.over); C.clear(refs.side);
    refs.svg.classList.add('hidden'); refs.legend.classList.add('hidden');
  }
  function drawOverview() {
    clearPicture();
    refs.sum.textContent = people.total ? people.total + (people.total === 1 ? ' person has' : ' people have') + ' relationships' : 'No relationships entered yet';
    var box = el('div', { class: 'famwelcome' });
    box.append(el('h2', 0, 'Family tree'), el('p', 0, 'This page shows relationships that reviewers have entered: parent, child, spouse or sibling. Nothing is worked out from faces. Choose a person above, or start with one of these.'));
    if (!people.items.length) box.append(el('p', { class: 'help', id: 'fam-none' }, 'Nobody has entered a relationship yet. Use “Propose a relationship” to add the first one.'));
    var grid = el('div', { class: 'famlist', id: 'fam-people' });
    people.items.forEach(function (p) {
      var b = el('button', { type: 'button', class: 'simcard', 'data-key': p.key });
      b.append(X.thumb(p, 'simimg'));
      var t = el('span', { class: 'simtext' });
      t.append(el('span', { class: 'xname' }, p.name), el('span', { class: 'xnote' }, T.NAME_NOTE), el('span', { class: 'xnote' }, p.confirmed + ' confirmed, ' + p.proposed + ' proposed'));
      b.append(t); b.addEventListener('click', function () { setRoot(p.name); });
      grid.append(b);
    });
    box.append(grid);
    refs.over.append(box);
    refs.side.append(el('h3', { class: 'sugtitle' }, 'How it works'), el('p', { class: 'help' }, 'Anyone can propose a relationship. It becomes confirmed when ' + T.CONFIRM_MIN + ' different reviewers agree and nobody disagrees. Until then it is shown as proposed.'),
                     el('p', { class: 'help' }, 'Please only enter what you know from a source. A family resemblance is not a source.'));
  }

  // ---------------------------------------------------------------- drawing
  function draw() {
    clearPicture();
    refs.svg.classList.remove('hidden'); refs.legend.classList.remove('hidden');
    lay = T.familyLayout(data.people, data.links);
    var vw = Math.max(lay.width, 560), vh = Math.max(lay.height, 330), ox = (vw - lay.width) / 2, oy = (vh - lay.height) / 2;
    refs.svg.setAttribute('viewBox', '0 0 ' + vw + ' ' + vh);
    data.links.forEach(function (l) {
      var pa = lay.pos[l.a], pb = lay.pos[l.b];
      if (!pa || !pb) return;
      var A = { x: pa.x + ox, y: pa.y + oy }, B = { x: pb.x + ox, y: pb.y + oy }, ep = T.edgePath(l.kind, A, B, lay.r), look = T.lineLook(l.status);
      var g = svg('g', { class: 'fedgeg ' + l.status + (l.conflict ? ' conflict' : ''), tabindex: '0', role: 'button', 'data-id': l.id });
      g.setAttribute('aria-label', T.relSentence(l) + '. ' + T.relChip(l.status) + '. Enter shows details.');
      g.append(svg('path', { class: look.cls, d: ep.d, 'stroke-width': look.width, 'stroke-dasharray': look.dash || null }), svg('path', { class: 'fedge-hit', d: ep.d, 'stroke-width': 16 }));
      var tx = svg('text', { class: 'fedgelabel', x: ep.mx, y: ep.my, 'text-anchor': 'middle' });
      tx.textContent = l.kind;
      if (l.status !== 'confirmed') { var t2 = svg('tspan', { x: ep.mx, dy: 12 }); t2.textContent = l.status === 'proposed' ? 'proposed' : 'marked wrong'; tx.append(t2); }
      g.append(tx);
      var ti = svg('title'); ti.textContent = T.relSentence(l) + ' - ' + T.relStatusText(l); g.append(ti);
      g.addEventListener('click', function () { openLink(l); });
      g.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); openLink(l); } });
      refs.ge.append(g);
    });
    data.people.forEach(function (p) {
      var pos = lay.pos[p.key]; if (!pos) return;
      var g = svg('g', { class: 'fnode' + (p.root ? ' root' : ''), tabindex: '0', role: 'button', 'data-key': p.key, transform: 'translate(' + (pos.x + ox) + ',' + (pos.y + oy) + ')' });
      g.setAttribute('aria-label', p.label + ' (' + T.NAME_NOTE + '), ' + p.count + ' photographs' + (p.root ? ', the person this tree is about' : '') + '. Enter shows the person.');
      g.append(svg('circle', { class: 'gfill', r: lay.r }), svg('image', { href: p.thumb, x: -lay.r, y: -lay.r, width: 2 * lay.r, height: 2 * lay.r, preserveAspectRatio: 'xMidYMid slice', 'clip-path': 'url(#clip-fam)' }), svg('circle', { class: 'gring', r: lay.r }));
      var tx = svg('text', { class: 'glabel', y: lay.r + 17, 'text-anchor': 'middle' }); tx.textContent = T.shortLabel(p.label, 20); g.append(tx);
      var ti = svg('title'); ti.textContent = p.label + ' - ' + T.NAME_NOTE; g.append(ti);
      g.addEventListener('click', function () { openPerson(p); });
      g.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); openPerson(p); } });
      refs.gn.append(g);
    });
    drawList();
    var root = data.people.filter(function (p) { return p.root; })[0];
    refs.sum.textContent = T.familySummary(data) + (data.truncated ? ' (more people were left out: choose fewer steps)' : '');
    if (!data.links.length) {
      refs.over.append(el('p', { class: 'gmsg famempty', id: 'fam-empty', role: 'status' }, 'No relationship has been entered for ' + root.label + ' yet' + (state.show.length < 3 ? ' at these settings' : '') + '. Nothing is guessed from faces. Use “Propose a relationship” if you know one.'));
    }
    document.title = 'Family tree: ' + root.label + ' - Museum photo review';
    window.__family.last = { people: data.people.length, links: data.links.length };
  }
  function drawList() {
    var side = refs.side;
    side.append(el('h3', { class: 'sugtitle' }, 'Relationships (' + data.links.length + ')'));
    if (!data.links.length) { side.append(el('p', { class: 'help' }, 'None at these settings.')); }
    var ul = el('ul', { class: 'flinks', id: 'fam-links' });
    data.links.forEach(function (l) {
      var li = el('li'), b = el('button', { type: 'button', class: 'flink ' + l.status, 'data-id': l.id });
      b.append(el('span', { class: 'fsent' }, T.relSentence(l)));
      var row = el('span', { class: 'fmeta' });
      row.append(el('span', { class: 'chip ' + l.status }, T.relChip(l.status)), document.createTextNode(' ' + l.n_agree + ' agree' + (l.n_disagree ? ', ' + l.n_disagree + ' disagree' : '') + (l.mine !== 'none' ? ' · ' + (l.mine === 'agree' ? 'you entered it' : 'you disagree') : '')));
      b.append(row);
      if (l.conflict) b.append(el('span', { class: 'fwarn' }, 'This does not fit the other relationships (the generations disagree).'));
      b.addEventListener('click', function () { b.focus(); openLink(l); });
      li.append(b); ul.append(li);
    });
    side.append(ul, el('p', { class: 'help' }, 'Reviewers’ names and notes are never shown to other reviewers.'));
  }

  // ---------------------------------------------------------------- popups
  function openForm(pre) {
    if (!window.RelForm) return;
    window.RelForm.open(Object.assign({}, pre || {}, { onSaved: function (link) { say('Saved. “' + T.relSentence(link) + '” is ' + link.status + '.'); if (state.root) load(); else load(); } }));
  }
  function openPerson(p) {
    if (!window.AppNav) return;
    var focusEl = document.activeElement;
    window.AppNav.openDialog('fp-title', function (box) {
      box.classList.add('preview');
      box.append(el('h2', { id: 'fp-title' }, p.label), el('p', { class: 'pvnote' }, T.NAME_NOTE + ': ' + p.label + ' (' + p.count + (p.count === 1 ? ' photograph)' : ' photographs)')));
      var pic = el('div', { class: 'hpic' }), w = el('div', { class: 'hpicwrap' }); w.append(X.thumb(p, 'hpimg')); pic.append(w); box.append(pic);
      var row = el('div', { class: 'row pvbuttons' });
      if (!p.root) { var cen = el('button', { type: 'button', class: 'b primary', id: 'fp-centre' }, 'Show the family of ' + T.shortLabel(p.label, 24)); cen.addEventListener('click', function () { window.AppNav.closeDialog(); setRoot(p.label); }); row.append(cen); }
      row.append(X.link('Picture tree', T.pictureHref(p.id), '', 'fp-ptree'), X.link('Browse their photographs', E.browseHref({ view: 'photos', person: p.key }), '', 'fp-browse'));
      var rel = el('button', { type: 'button', class: 'b', id: 'fp-rel' }, 'Propose a relationship'); rel.addEventListener('click', function () { window.AppNav.closeDialog(); openForm({ a: p.label }); }); row.append(rel);
      var close = el('button', { type: 'button', class: 'b ghost', id: 'fp-close' }, 'Close'); close.addEventListener('click', function () { window.AppNav.closeDialog(); }); row.append(close);
      box.append(row);
    });
    void focusEl;
  }
  function openLink(l) {
    if (!window.AppNav) return;
    window.AppNav.openDialog('fl-title', function (box) {
      box.classList.add('relform');
      box.append(el('h2', { id: 'fl-title' }, T.relSentence(l)));
      var st = el('p', { class: 'fl-status' }); st.append(el('span', { class: 'chip ' + l.status }, T.relChip(l.status)), document.createTextNode(' ' + T.relStatusText(l)));
      box.append(st, el('p', { class: 'help' }, T.mineText(l) + (l.other_notes ? ' ' + l.other_notes + (l.other_notes === 1 ? ' other reviewer' : ' other reviewers') + ' gave a source note (not shown).' : '')));
      if (l.my_note) box.append(el('p', { class: 'pvnote' }, 'Your note: ' + l.my_note));
      if (l.conflict) box.append(el('p', { class: 'fwarn' }, 'This does not fit the other relationships on this page (the generations disagree). Someone may have entered a mistake.'));
      box.append(el('p', { class: 'help' }, 'Answer only if you know it from a source. A likeness between faces is not a reason.'));
      var status = el('p', { class: 'msg', id: 'fl-msg', role: 'status', 'aria-live': 'polite' });
      var row = el('div', { class: 'row pvbuttons' }), busy = false;
      function act(label, id, cls, fn) {
        var b = el('button', { type: 'button', class: 'b ' + cls, id: id }, label);
        b.addEventListener('click', function () {
          if (busy) return; busy = true; status.className = 'msg'; status.textContent = 'Saving...';
          fn().then(function (r) { window.AppNav.closeDialog(); say(r); load(); }, function (e) { busy = false; status.className = 'msg bad'; status.textContent = 'Not saved: ' + e.message; });
        });
        row.append(b);
      }
      if (l.mine !== 'agree') act(l.mine === 'disagree' ? 'Change my answer: I agree' : 'I agree', 'fl-agree', 'primary', function () { return window.RelForm.answer(l, 'agree').then(function () { return 'Saved: you agree.'; }); });
      if (l.mine !== 'disagree') act(l.mine === 'agree' ? 'Change my answer: I disagree' : 'I disagree', 'fl-disagree', '', function () { return window.RelForm.answer(l, 'disagree').then(function () { return 'Saved: you disagree.'; }); });
      if (l.my_id) act('Take back my answer', 'fl-remove', 'ghost', function () { return window.RelForm.remove(l).then(function () { return 'Your answer was taken back.'; }); });
      var close = el('button', { type: 'button', class: 'b ghost', id: 'fl-close' }, 'Close'); close.addEventListener('click', function () { window.AppNav.closeDialog(); }); row.append(close);
      box.append(status, row);
    });
  }

  function shortcuts() {
    return [{ h: 'The family tree', rows: [['Tab', 'Move between people, lines and the list'], ['Enter', 'Open the person or the relationship'], ['Esc', 'Close a window']] }];
  }
  if (window.AppNav) window.AppNav.setShortcuts(shortcuts);
  window.addEventListener('popstate', function () { state = T.parseFamily(location.search); load(); });

  function start() {
    buildShell(); syncControls();
    api.me().then(function (m) {
      if (m.must_change) { C.go('password.html?next=' + encodeURIComponent('/family.html')); return null; }
      ready = true; load();
    }, function (e) { if (!(e && e.status === 401)) refs.sum.textContent = 'Could not load: ' + e.message; });
  }
  window.__family = { ready: function () { return ready && token > 0 && (!!data || !!people); }, state: function () { return state; }, data: function () { return data; }, last: null };
  start();
})();
