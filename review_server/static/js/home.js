/* Home page: what the signed-in person can do, how far they are, and one big button to the next unanswered item.
 * Only their OWN progress is shown (GET /api/overview). All text via textContent. */
(function () {
  'use strict';
  var C = window.Common, el = C.el, $ = C.$, L = window.AppLogic, api = window.WebApi.createApi();
  var me = null, ov = null;
  C.watchOnline();

  function greeting(name) {
    var h = new Date().getHours();
    return (h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening') + ', ' + name;
  }
  function session() {
    try { var j = JSON.parse(sessionStorage.getItem('museum-review-session-v1') || 'null'); return j && typeof j === 'object' ? j : null; } catch (e) { return null; }
  }
  function meter(pct, label, good) {
    var m = el('div', { class: 'meter' + (good ? ' good' : ''), role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(pct), 'aria-label': label });
    var f = el('i', { class: 'fill' });
    f.style.width = '0%';
    m.append(f);
    (window.requestAnimationFrame || function (fn) { fn(); })(function () { f.style.width = pct + '%'; });
    return m;
  }

  function card(c) {
    var p = c.progress, done = p.state === 'done';
    var art = el('article', { class: 'tcard' + (done ? ' done' : ''), 'data-task': c.id, 'aria-labelledby': 'h-' + c.id });
    var head = el('div', { class: 'cardhead' });
    head.append(el('h3', { id: 'h-' + c.id }, c.title), el('span', { class: 'sub' }, c.sub));
    if (done) head.append(el('span', { class: 'pill ok statepill' }, 'All answered'));
    art.append(head, el('p', { class: 'purpose' }, c.purpose), el('p', { class: 'why' }, c.why));
    if (p.total) {
      var prog = el('div', { class: 'progrow' });
      prog.append(meter(p.pct, c.title + ': ' + p.answered + ' of ' + p.total + ' answered', done));
      var counts = el('div', { class: 'counts' });
      var left = el('span'); left.append(el('b', { class: 'ans' }, String(p.answered)), document.createTextNode(' of ' + p.total + (c.kind === 'annotate' ? ' images finished' : ' answered')));
      counts.append(left, el('span', { class: 'pct' }, p.pct + '%'));
      prog.append(counts);
      art.append(prog);
      if (p.notSure) art.append(el('div', { class: 'est' }, p.notSure + ' marked “not sure” or skipped.'));
    } else {
      art.append(el('div', { class: 'est' }, 'Nothing to do here yet.'));
    }
    if (c.lines) {
      var ul = el('ul', { class: 'lines' });
      c.lines.forEach(function (l) { var li = el('li'); li.append(el('span', 0, l.label), el('span', 0, l.done + ' of ' + l.total)); ul.append(li); });
      art.append(ul);
    }
    var foot = el('div', { class: 'foot' });
    foot.append(el('span', { class: 'est left', 'data-measured': c.paceMeasured ? '1' : '0' }, p.remaining > 0 ? c.leftText : ''));
    if (p.total) {
      var a = el('a', { class: 'b ' + (done ? 'ghost' : 'primary'), href: c.href, 'data-cta': c.id }, c.cta);
      a.setAttribute('aria-label', c.cta + ': ' + c.title);
      foot.append(a);
    }
    art.append(foot);
    return art;
  }

  function simpleCard(id, title, sub, text, why, href, cta, extra) {
    var art = el('article', { class: 'tcard', 'data-task': id, 'aria-labelledby': 'h-' + id });
    var head = el('div', { class: 'cardhead' });
    head.append(el('h3', { id: 'h-' + id }, title), el('span', { class: 'sub' }, sub));
    art.append(head, el('p', { class: 'purpose' }, text), el('p', { class: 'why' }, why));
    if (extra) art.append(el('div', { class: 'est' }, extra));
    var foot = el('div', { class: 'foot' });
    foot.append(el('span'), el('a', { class: 'b', href: href }, cta));
    art.append(foot);
    return art;
  }

  // Browse, Graph and the three tree pages share one card slot (short rows, no progress bar) so the cards stay on one screen
  function exploreCard(rows) {
    var title = 'Explore the collection';
    var box = el('section', { class: 'tcard explore', id: 'card-explore', 'aria-label': title });
    var head = el('div', { class: 'cardhead' });
    head.append(el('h3', 0, title), el('span', { class: 'sub' }, 'Optional'));
    box.append(head);
    rows.forEach(function (r) {
      var art = el('article', { class: 'xrow', 'data-task': r.id, 'aria-labelledby': 'h-' + r.id });
      var txt = el('div', { class: 'xrowtext' });
      txt.append(el('b', { id: 'h-' + r.id }, r.info.title), el('span', { class: 'sub' }, ' ' + r.info.sub), el('p', { class: 'purpose', title: r.info.purpose + (r.extra ? ' ' + r.extra : '') }, r.info.purpose));   // one line per row (the card must stay on one screen); the rest is the tooltip
      art.append(txt, el('a', { class: 'b', href: r.href, 'data-cta': r.id }, r.cta));
      box.append(art);
    });
    return box;
  }

  function render() {
    var root = $('#home'); C.clear(root);
    var name = me.user.display_name || me.user.username;
    var hello = el('div', { class: 'hello' });
    hello.append(el('h1', { id: 'greeting' }, greeting(name)));
    if (!ov.package_id) {
      hello.append(el('p', 0, 'No photographs have been loaded onto the site yet, so there is nothing to answer. Please ask your project lead.'));
      root.append(hello);
      return;
    }
    hello.append(el('p', 0, 'Pick any task, in any order, and stop whenever you like. Your answers are saved as you go.'));
    var foot = el('p', { class: 'homefoot' });
    foot.append(document.createTextNode('New here? Open the '), el('a', { href: 'help.html' }, 'Help page'), document.createTextNode(' or press '), el('kbd', 0, '?'), document.createTextNode(' for keyboard shortcuts. Time estimates use your own pace once you have answered a few items.'));
    hello.append(foot);
    var s = session(), line = s ? L.sessionText(s, Date.now()) : '';
    if (line) hello.append(el('p', { class: 'sessionline', id: 'sessionline' }, line));

    var go = L.pickContinue(ov), hero = el('section', { class: 'hero' + (go ? '' : ' done'), 'aria-label': 'Next step' });
    var what = el('div', { class: 'what' });
    if (go) {
      what.append(el('b', 0, go.resumed ? 'Welcome back' : 'Ready when you are'), el('span', { id: 'continue-detail' }, go.detail));
      hero.append(what, el('a', { class: 'b primary', id: 'btn-continue', href: go.href }, go.label + ' →'));
    } else {
      what.append(el('b', 0, 'You are all caught up'), el('span', 0, 'You have answered everything that is available right now. Thank you! You can look back at any task below, or have a look at the Help page.'));
      hero.append(what, el('a', { class: 'b', href: 'help.html' }, 'Open Help'));
    }
    var head = el('div', { class: 'homehead' });
    head.append(hello, hero);
    root.append(head);

    var grid = el('div', { class: 'tcards', id: 'tcards' });
    L.cards(ov).forEach(function (c) { grid.append(card(c)); });
    grid.append(exploreCard([
      { id: 'browse', info: L.BROWSE_INFO, href: 'browse.html', cta: 'Browse', extra: ov.comments || ov.flags ? 'You have written ' + (ov.comments || 0) + ' comment' + (ov.comments === 1 ? '' : 's') + ' and flagged ' + (ov.flags || 0) + '.' : '' },
      { id: 'graph', info: L.GRAPH_INFO, href: 'graph.html', cta: 'Open the graph', extra: '' },
      { id: 'hierarchy', info: L.HIERARCHY_INFO, href: 'hierarchy.html', cta: 'Hierarchy', extra: '' },
      { id: 'picturetree', info: L.PICTURE_INFO, href: 'picturetree.html', cta: 'Picture tree', extra: '' },
      { id: 'family', info: L.FAMILY_INFO, href: 'family.html', cta: 'Family tree', extra: '' }]));
    if (me.user.role === 'admin') grid.append(simpleCard('team', 'Team progress', 'Administrators', 'See how far each reviewer has got, where reviewers agree, and download the answers.',
      'Shows whether every item has been answered by enough people, so we know when we have enough.', 'team.html', 'Open the team page'));
    root.append(grid);

    document.title = 'Home - Museum photo review';
  }

  function fail(e) {
    if (e && e.status === 401) return;
    var root = $('#home'); C.clear(root);
    root.append(el('p', { class: 'err', role: 'alert' }, 'Could not load your tasks: ' + (e && e.message ? e.message : 'unknown error')));
    var b = el('button', { type: 'button', class: 'b', id: 'btn-retry' }, 'Try again');
    b.addEventListener('click', load);
    root.append(b);
  }
  function load() {
    return Promise.all([api.me(), api.overview()]).then(function (r) {
      me = r[0]; ov = r[1];
      if (me.must_change) { C.go('password.html?next=' + encodeURIComponent('/home.html')); return; }
      render();
      // first visit: the short tour (dismissing it, in any way, remembers that on the server)
      if (!(ov.prefs && ov.prefs.intro_done) && window.AppNav) window.AppNav.ready.then(function () { if (!document.querySelector('.overlay')) window.AppNav.openTour(); });
    }).catch(fail);
  }
  window.__home = { overview: function () { return ov; }, reload: load };
  load();
})();
