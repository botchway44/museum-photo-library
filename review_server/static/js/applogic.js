/* Pure logic of the home page, navigation, review feel and photo zoom (no DOM, no network). Unit-tested in tests/js/applogic.test.js.
 * Inputs are the server's GET /api/overview payload (own progress only) and plain numbers. Nothing here stores anything. */
(function (root) {
  'use strict';

  // Plain-language task descriptions. `sec` = ROUGH seconds per item, an assumption (nobody has timed the museum staff), used only for
  // the "about N minutes" hint; the page says it is a rough estimate.
  var TASK_INFO = [
    { id: 'pair', title: 'Same person?', sub: 'Compare two faces', sec: 10,
      purpose: 'Look at two faces cut from different photographs and say whether they show the same person.' },
    { id: 'label', title: 'Is the name right?', sub: 'Name check', sec: 20,
      purpose: 'Check whether the name taken from a photograph’s file name fits the people in that photograph.' },
    { id: 'dup', title: 'Same photograph?', sub: 'Compare two scans', sec: 20,
      purpose: 'Decide whether two scans are the same photograph, the same sitting, or different photographs.' },
    { id: 'alias', title: 'Same name?', sub: 'Spelling check', sec: 25,
      purpose: 'Say whether two spellings of a name, such as Gracie and Grace, belong to the same person.' }
  ];
  var ANNOTATE_INFO = { id: 'annotate', title: 'Face labelling', sub: 'Mark and name faces', sec: 150,
    purpose: 'Draw a box around each face in a photograph and, where you can tell, say who it is.' };
  var TASK_IDS = TASK_INFO.map(function (t) { return t.id; });
  var NOT_SURE = { skip: 1, unsure: 1, cant_tell: 1 };

  function info(id) {
    if (id === 'annotate') return ANNOTATE_INFO;
    for (var i = 0; i < TASK_INFO.length; i++) if (TASK_INFO[i].id === id) return TASK_INFO[i];
    return null;
  }
  function num(v) { v = Number(v); return isFinite(v) && v > 0 ? v : 0; }

  // ---------------------------------------------------------------- progress math
  function percent(answered, total) {
    answered = num(answered); total = num(total);
    if (!total) return 0;
    return Math.max(0, Math.min(100, Math.floor(100 * answered / total)));
  }
  // p: {total, done, skipped} (answered = done + skipped, as the server counts it)
  function taskProgress(p) {
    p = p || {};
    var total = num(p.total), answered = Math.min(total, num(p.done) + num(p.skipped));
    var state = !total ? 'empty' : answered >= total ? 'done' : answered > 0 ? 'started' : 'new';
    return { total: total, answered: answered, notSure: num(p.skipped), remaining: total - answered, pct: percent(answered, total), state: state };
  }
  function minutesLeft(id, remaining) {
    var t = info(id);
    return t ? Math.ceil(num(remaining) * t.sec / 60) : 0;
  }
  function timeText(minutes) {
    minutes = num(minutes);
    if (minutes < 1) return 'under a minute';
    if (minutes === 1) return 'about 1 minute';
    if (minutes < 90) return 'about ' + minutes + ' minutes';
    var h = Math.round(minutes / 6) / 10;
    return 'about ' + h + ' hours';
  }
  // the next whole-number percentage mark (25, 50, 75, 100) crossed when `before` answers became `after`; null if none
  function milestone(before, after, total) {
    var a = percent(before, total), b = percent(after, total), marks = [100, 75, 50, 25];
    if (b <= a) return null;
    for (var i = 0; i < marks.length; i++) if (a < marks[i] && b >= marks[i]) return marks[i];
    return null;
  }

  // "5 minutes ago" for an ISO time string (UTC, as the server writes them); 'never' when empty
  function ago(iso, nowMs) {
    if (!iso) return 'never';
    var t = Date.parse(iso);
    if (!isFinite(t)) return 'unknown';
    var s = Math.round((num(nowMs) - t) / 1000);
    if (s < 0) s = 0;
    if (s < 60) return 'just now';
    var m = Math.round(s / 60);
    if (m < 60) return m + (m === 1 ? ' minute ago' : ' minutes ago');
    var h = Math.round(m / 60);
    if (h < 36) return h + (h === 1 ? ' hour ago' : ' hours ago');
    var d = Math.round(h / 24);
    return d + (d === 1 ? ' day ago' : ' days ago');
  }

  // ---------------------------------------------------------------- where to go
  function reviewHref(id, itemId) {
    return 'review.html?task=' + encodeURIComponent(id) + (itemId ? '&item=' + encodeURIComponent(itemId) : '');
  }
  function annotateHref(setName, imageId) {
    return 'annotate.html#set=' + (setName === 'groups' ? 'groups' : 'pilot') + (imageId ? '&img=' + encodeURIComponent(imageId) : '');
  }
  function annotateSummary(ann) {
    if (!ann || !ann.sets || !ann.sets.length) return null;
    var total = 0, complete = 0, next = null, lines = [];
    ann.sets.forEach(function (s) {
      total += num(s.total); complete += num(s.complete);
      if (!next && num(s.remaining) > 0) next = { set: s.name, image: s.next_image_id };
      if (s.name === 'pilot') {
        if (s.blind && num(s.blind.total)) lines.push({ key: 'blind', label: 'First pass, without suggestions', done: num(s.blind.done) + num(s.blind.skipped), total: num(s.blind.total) });
        lines.push({ key: 'assisted', label: 'Second pass, with suggestions', done: num(s.assisted.done) + num(s.assisted.skipped), total: num(s.assisted.total) });
      } else {
        lines.push({ key: 'groups', label: 'Group photographs', done: num(s.assisted.done) + num(s.assisted.skipped), total: num(s.assisted.total) });
      }
    });
    var remaining = total - complete;
    return { total: total, answered: complete, remaining: remaining, pct: percent(complete, total), next: next, lines: lines,
             state: !total ? 'empty' : remaining <= 0 ? 'done' : complete > 0 ? 'started' : 'new' };
  }
  // everything the home page needs about one card, from the overview
  function cards(ov) {
    ov = ov || {};
    var out = TASK_INFO.map(function (t) {
      var p = taskProgress((ov.tasks || {})[t.id]), n = ((ov.tasks || {})[t.id] || {}).next_item_id || null;
      return { id: t.id, kind: 'review', title: t.title, sub: t.sub, purpose: t.purpose, progress: p, minutes: minutesLeft(t.id, p.remaining),
               href: reviewHref(t.id, p.remaining ? n : null), cta: ctaText(p.state), next: n };
    });
    var a = annotateSummary(ov.annotate);
    if (a) {
      out.push({ id: 'annotate', kind: 'annotate', title: ANNOTATE_INFO.title, sub: ANNOTATE_INFO.sub, purpose: ANNOTATE_INFO.purpose,
                 progress: { total: a.total, answered: a.answered, remaining: a.remaining, pct: a.pct, state: a.state, notSure: 0 },
                 minutes: minutesLeft('annotate', a.remaining), lines: a.lines, cta: ctaText(a.state),
                 href: annotateHref(a.next ? a.next.set : 'pilot', a.next ? a.next.image : null), next: a.next ? a.next.image : null });
    }
    return out;
  }
  function ctaText(state) { return state === 'new' ? 'Start' : state === 'started' ? 'Continue' : state === 'done' ? 'Look back at your answers' : 'Nothing here yet'; }

  // The one big button. Prefer the task the person worked on last if it still has work; otherwise the first with work in the card order.
  function pickContinue(ov) {
    var list = cards(ov).filter(function (c) { return c.progress.remaining > 0; });
    if (!list.length) return null;
    var last = ov && ov.last_task, pick = null;
    list.forEach(function (c) { if (!pick && c.id === last) pick = c; });
    var resumed = !!pick;
    if (!pick) pick = list[0];
    var started = pick.progress.answered > 0;
    return { id: pick.id, href: pick.href, title: pick.title, resumed: resumed && started, label: resumed && started ? 'Continue where you left off' : (started ? 'Continue' : 'Up next'),
             detail: pick.title + ' – ' + pick.progress.remaining + ' left (' + timeText(pick.minutes) + ')' };
  }
  function allDone(ov) {
    var cs = cards(ov).filter(function (c) { return c.progress.total > 0; });
    return cs.length > 0 && cs.every(function (c) { return c.progress.remaining <= 0; });
  }
  // another task that still has work, after finishing `exceptId`; null when none
  function nextTaskWithWork(ov, exceptId) {
    var list = cards(ov).filter(function (c) { return c.id !== exceptId && c.progress.remaining > 0; });
    return list.length ? list[0] : null;
  }

  // ---------------------------------------------------------------- navigation
  // which nav entry is "current" for a page: home | task:<id> | annotate | help | team | admin | account
  function navKey(pathname, search) {
    var p = String(pathname || '').replace(/^.*\//, '').replace(/\?.*$/, '');
    if (p === '' || p === 'home.html') return 'home';
    if (p === 'review.html') {
      var m = /[?&]task=([a-z]+)/.exec(search || '');
      return 'task:' + (m && TASK_IDS.indexOf(m[1]) >= 0 ? m[1] : (m && m[1] === 'browse' ? 'browse' : 'pair'));
    }
    if (p === 'annotate.html') return 'annotate';
    if (p === 'help.html') return 'help';
    if (p === 'team.html') return 'team';
    if (p === 'admin.html') return 'admin';
    if (p === 'password.html') return 'account';
    return '';
  }
  // ordered nav entries for a role: [{key, label, href, group}]
  function navItems(role, hasAnnotate) {
    var items = [{ key: 'home', label: 'Home', href: 'home.html', group: 'main' }];
    TASK_INFO.forEach(function (t) { items.push({ key: 'task:' + t.id, label: t.title, href: reviewHref(t.id), group: 'tasks' }); });
    items.push({ key: 'task:browse', label: 'Browse and comment', href: 'review.html?task=browse', group: 'tasks' });
    if (hasAnnotate) items.push({ key: 'annotate', label: 'Face labelling', href: 'annotate.html', group: 'tasks' });
    items.push({ key: 'help', label: 'Help', href: 'help.html', group: 'main' });
    if (role === 'admin') {
      items.push({ key: 'team', label: 'Team', href: 'team.html', group: 'admin' });
      items.push({ key: 'admin', label: 'Admin', href: 'admin.html', group: 'admin' });
    }
    return items;
  }

  // ---------------------------------------------------------------- this session (kept in sessionStorage by the page)
  function newSession(nowMs) { return { start: nowMs, n: 0, notSure: 0, byTask: {} }; }
  function sessionAdd(s, task, decision) {
    s = s && typeof s === 'object' ? s : newSession(Date.now());
    s.n = num(s.n) + 1;
    if (NOT_SURE[decision]) s.notSure = num(s.notSure) + 1;
    s.byTask = s.byTask || {};
    s.byTask[task] = num(s.byTask[task]) + 1;
    return s;
  }
  function sessionUndo(s, task, decision) {
    if (!s || !num(s.n)) return s;
    s.n = num(s.n) - 1;
    if (NOT_SURE[decision]) s.notSure = Math.max(0, num(s.notSure) - 1);
    if (s.byTask && num(s.byTask[task])) s.byTask[task] = num(s.byTask[task]) - 1;
    return s;
  }
  function sessionText(s, nowMs) {
    if (!s || !num(s.n)) return '';
    var mins = Math.max(1, Math.round((num(nowMs) - num(s.start)) / 60000));
    var t = s.n + (s.n === 1 ? ' answer' : ' answers') + ' this session, in about ' + mins + (mins === 1 ? ' minute' : ' minutes');
    if (num(s.notSure)) t += ' (' + s.notSure + ' marked not sure or skipped)';
    return t + '.';
  }

  // ---------------------------------------------------------------- photo zoom and pan
  // view = {s, x, y}: the content (w x h) is drawn with transform translate(x,y) scale(s), origin at the top left.
  var MIN_SCALE = 1, MAX_SCALE = 8;
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function clampView(v, w, h) {
    var s = clamp(v.s, MIN_SCALE, MAX_SCALE);
    return { s: s, x: s === 1 ? 0 : clamp(v.x, w - w * s, 0), y: s === 1 ? 0 : clamp(v.y, h - h * s, 0) };
  }
  // zoom to scale `s2`, keeping the point (px, py) of the box where it is on screen
  function zoomAt(v, s2, px, py, w, h) {
    s2 = clamp(s2, MIN_SCALE, MAX_SCALE);
    var f = s2 / v.s;
    return clampView({ s: s2, x: px - (px - v.x) * f, y: py - (py - v.y) * f }, w, h);
  }
  function panBy(v, dx, dy, w, h) { return clampView({ s: v.s, x: v.x + dx, y: v.y + dy }, w, h); }
  function fitView() { return { s: 1, x: 0, y: 0 }; }
  function wheelFactor(deltaY) { return Math.exp(-clamp(deltaY, -300, 300) * 0.0025); }
  // two-finger pinch: scale by the ratio of finger distances around their midpoint
  function pinch(v, d0, d1, mx, my, w, h) { return d0 > 0 ? zoomAt(v, v.s * (d1 / d0), mx, my, w, h) : v; }

  var exp = {
    TASK_INFO: TASK_INFO, ANNOTATE_INFO: ANNOTATE_INFO, TASK_IDS: TASK_IDS, info: info,
    ago: ago, percent: percent, taskProgress: taskProgress, minutesLeft: minutesLeft, timeText: timeText, milestone: milestone,
    reviewHref: reviewHref, annotateHref: annotateHref, annotateSummary: annotateSummary, cards: cards, ctaText: ctaText,
    pickContinue: pickContinue, allDone: allDone, nextTaskWithWork: nextTaskWithWork, navKey: navKey, navItems: navItems,
    newSession: newSession, sessionAdd: sessionAdd, sessionUndo: sessionUndo, sessionText: sessionText,
    MIN_SCALE: MIN_SCALE, MAX_SCALE: MAX_SCALE, clampView: clampView, zoomAt: zoomAt, panBy: panBy, fitView: fitView, wheelFactor: wheelFactor, pinch: pinch
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.AppLogic = exp;
})(typeof window !== 'undefined' ? window : this);
