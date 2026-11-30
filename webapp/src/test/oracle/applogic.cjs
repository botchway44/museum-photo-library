/* Pure logic of the home page, navigation, review feel and photo zoom (no DOM, no network). Unit-tested in tests/js/applogic.test.js.
 * Inputs are the server's GET /api/overview payload (own progress only) and plain numbers. Nothing here stores anything. */
(function (root) {
  'use strict';

  // Plain-language task descriptions. `why` is the one-line reason shown on the Home card and as the banner at the top of the task: it says
  // what the computer did and what the person's answer is for. No jargon, and nothing about which suggestions are deliberately weak.
  // There are NO per-task time constants here: the time estimate comes from the person's own measured pace (see paceFor), with one
  // stated default for people who have not been timed yet.
  var DEFAULT_SEC = 25;
  var TASK_INFO = [
    { id: 'pair', title: 'Same person?', sub: 'Compare two faces',
      purpose: 'Look at two faces cut from different photographs and say whether they show the same person.',
      why: 'The computer thinks these two faces may be the same person. Your answer tells us whether it is right.' },
    { id: 'label', title: 'Name read from the photo', sub: 'Is the name on the photo read right?',
      purpose: 'The computer read a name off a caption printed on a photograph. Look at the caption and say whether the reading is right.',
      why: 'A computer reading of handwriting or print can be wrong. Your answer tells us whether it read the caption correctly. (Names in file names were written by the museum and are not asked again.)' },
    { id: 'dup', title: 'Same photograph?', sub: 'Compare two scans',
      purpose: 'Decide whether two scans are the same photograph, the same sitting, or different photographs.',
      why: 'The computer found two scans that look alike. Your answer tells us whether they are the same photograph, so we can tidy up the collection.' },
    { id: 'alias', title: 'Same name?', sub: 'Spelling check',
      purpose: 'Say whether two spellings of a name, such as Gracie and Grace, belong to the same person.',
      why: 'The same person is sometimes spelled two ways in the file names. Your answer tells us whether we can treat them as one person.' }
  ];
  var ANNOTATE_INFO = { id: 'annotate', title: 'Face labelling', sub: 'Mark and name faces',
    purpose: 'Draw a box around each face in a photograph and, where you can tell, say who it is.',
    why: 'The computer tries to find the faces in old photographs. Your boxes and names show us what it found, what it missed and who is who.' };
  var BROWSE_INFO = { id: 'browse', title: 'Browse', sub: 'Names, albums and similar photographs',
    purpose: 'Look up photographs by name or album folder, see which ones look alike, and flag anything that looks wrong. Best done last: it shows the computer\u2019s suggestions.',
    why: 'Look around the collection and tell us about anything that looks wrong. Your notes help us fix mistakes.' };
  var GRAPH_INFO = { id: 'graph', title: 'Graph', sub: 'A map of similar faces',
    purpose: 'A map of which photographs and people the computer finds similar. The lines are suggestions, not confirmed identities.',
    why: 'The computer finds faces that look alike across photographs. The map shows those suggestions and the ones reviewers have confirmed.' };
  var HIERARCHY_INFO = { id: 'hierarchy', title: 'Hierarchy', sub: 'Folders, people, photographs, faces',
    purpose: 'Open the collection level by level: album folder, person (by file name), photograph, face, with counts at every level. Names are provisional.',
    why: 'See how the collection is organised and where the faces are. Folders and names are context only.' };
  var PICTURE_INFO = { id: 'picturetree', title: 'Picture tree', sub: 'Looks closer to',
    purpose: 'Pick a photograph or a person and see which photographs and people the computer finds closest, up to two steps. Every branch is a proposal.',
    why: 'The computer ranks which faces look alike. The tree shows its strongest proposals, and the ones reviewers have checked.' };
  var FAMILY_INFO = { id: 'family', title: 'Family tree', sub: 'Entered by reviewers',
    purpose: 'See relationships (parent, child, spouse, sibling) that reviewers have entered, and propose one. A relationship is confirmed when two reviewers agree.',
    why: 'Only people can say who is related to whom. Two reviewers agreeing makes a relationship confirmed; the computer never guesses it from faces.' };
  var TASK_IDS = TASK_INFO.map(function (t) { return t.id; });
  var NOT_SURE = { skip: 1, unsure: 1, cant_tell: 1 };

  function info(id) {
    if (id === 'annotate') return ANNOTATE_INFO;
    if (id === 'browse') return BROWSE_INFO;
    if (id === 'graph') return GRAPH_INFO;
    if (id === 'hierarchy') return HIERARCHY_INFO;
    if (id === 'picturetree') return PICTURE_INFO;
    if (id === 'family') return FAMILY_INFO;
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
  // ---------------------------------------------------------------- time estimate from the person's own pace
  // pace = the server's overview.pace: {default_sec, all:{n, median_sec}, tasks:{id:{n, median_sec}}}; median_sec is null until the person has
  // been timed on enough answers (breaks over 3 minutes are already left out by the server). Order of preference: the person's median on this
  // task, then their median over all review tasks, then the default of 25 seconds. Face labelling has no default: it is only estimated from
  // the person's own measured pace, otherwise the card just counts the images left.
  function paceFor(id, pace) {
    pace = pace || {};
    var t = pace.tasks && pace.tasks[id], a = pace.all;
    if (t && num(t.median_sec)) return { sec: num(t.median_sec), measured: true, n: num(t.n) };
    if (id !== 'annotate' && a && num(a.median_sec)) return { sec: num(a.median_sec), measured: true, n: num(a.n) };
    if (id === 'annotate') return { sec: 0, measured: false, n: 0 };
    return { sec: num(pace.default_sec) || DEFAULT_SEC, measured: false, n: 0 };
  }
  function minutesLeft(id, remaining, pace) {
    if (!info(id)) return 0;
    var p = paceFor(id, pace);
    return p.sec ? Math.ceil(num(remaining) * p.sec / 60) : 0;
  }
  function timeText(minutes) {
    minutes = num(minutes);
    if (minutes < 1) return 'under a minute';
    if (minutes === 1) return 'about 1 minute';
    if (minutes < 90) return 'about ' + minutes + ' minutes';
    var h = Math.round(minutes / 6) / 10;
    return 'about ' + h + ' hours';
  }
  // "12 left, about 5 minutes at your pace" / "... (typical pace: 25 seconds each)" / "3 images left" (no estimate); '' when nothing is left
  function leftText(id, remaining, pace) {
    remaining = num(remaining);
    if (!remaining) return '';
    var p = paceFor(id, pace);
    if (!p.sec) return remaining + (remaining === 1 ? ' image left' : ' images left');
    var t = timeText(minutesLeft(id, remaining, pace));
    return remaining + ' left, ' + t + (p.measured ? ' at your pace' : ' at a typical pace of ' + Math.round(p.sec) + ' seconds each');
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
    var pace = ov.pace;
    var out = TASK_INFO.map(function (t) {
      var p = taskProgress((ov.tasks || {})[t.id]), n = ((ov.tasks || {})[t.id] || {}).next_item_id || null;
      return { id: t.id, kind: 'review', title: t.title, sub: t.sub, purpose: t.purpose, why: t.why, progress: p, minutes: minutesLeft(t.id, p.remaining, pace),
               paceMeasured: paceFor(t.id, pace).measured, leftText: leftText(t.id, p.remaining, pace),
               href: reviewHref(t.id, p.remaining ? n : null), cta: ctaText(p.state), next: n };
    });
    var a = annotateSummary(ov.annotate);
    if (a) {
      out.push({ id: 'annotate', kind: 'annotate', title: ANNOTATE_INFO.title, sub: ANNOTATE_INFO.sub, purpose: ANNOTATE_INFO.purpose, why: ANNOTATE_INFO.why,
                 progress: { total: a.total, answered: a.answered, remaining: a.remaining, pct: a.pct, state: a.state, notSure: 0 },
                 minutes: minutesLeft('annotate', a.remaining, pace), paceMeasured: paceFor('annotate', pace).measured, leftText: leftText('annotate', a.remaining, pace), lines: a.lines, cta: ctaText(a.state),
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
             detail: pick.title + ' – ' + pick.leftText };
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
  // which nav entry is "current" for a page: home | task:<id> | annotate | browse (also the photo page) | graph | help | team | admin | account
  function navKey(pathname, search) {
    var p = String(pathname || '').replace(/^.*\//, '').replace(/\?.*$/, '');
    if (p === '' || p === 'home.html') return 'home';
    if (p === 'review.html') {
      var m = /[?&]task=([a-z]+)/.exec(search || '');
      if (m && m[1] === 'browse') return 'browse';
      return 'task:' + (m && TASK_IDS.indexOf(m[1]) >= 0 ? m[1] : 'pair');
    }
    if (p === 'browse.html' || p === 'photo.html') return 'browse';
    if (p === 'graph.html') return 'graph';
    if (p === 'hierarchy.html') return 'hierarchy';
    if (p === 'picturetree.html') return 'picturetree';
    if (p === 'family.html') return 'family';
    if (p === 'photosearch.html') return 'photosearch';
    if (p === 'annotate.html') return 'annotate';
    if (p === 'help.html') return 'help';
    if (p === 'team.html') return 'team';
    if (p === 'admin.html') return 'admin';
    if (p === 'password.html') return 'account';
    return '';
  }
  // ordered nav entries for a role: [{key, label, href, group}]
  function navItems(role, hasAnnotate, features) {
    var items = [{ key: 'home', label: 'Home', href: 'home.html', group: 'main' }];
    TASK_INFO.forEach(function (t) { items.push({ key: 'task:' + t.id, label: t.title, href: reviewHref(t.id), group: 'tasks' }); });
    if (hasAnnotate) items.push({ key: 'annotate', label: 'Face labelling', href: 'annotate.html', group: 'tasks' });
    items.push({ key: 'browse', label: 'Browse', href: 'browse.html', group: 'explore' });
    items.push({ key: 'graph', label: 'Graph', href: 'graph.html', group: 'explore' });
    if (features && features.photo_search) items.push({ key: 'photosearch', label: 'Find faces', href: 'photosearch.html', group: 'explore' });   // only while the admin has switched it on
    items.push({ key: 'hierarchy', label: 'Hierarchy', href: 'hierarchy.html', group: 'trees' });
    items.push({ key: 'picturetree', label: 'Picture tree', href: 'picturetree.html', group: 'trees' });
    items.push({ key: 'family', label: 'Family tree', href: 'family.html', group: 'trees' });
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

  // ---------------------------------------------------------------- fitting pictures into the space that is left (no page scrolling)
  // the largest w x h with the given aspect ratio (w / h) that fits inside W x H
  function fitInside(W, H, aspect) {
    W = Math.max(0, num(W)); H = Math.max(0, num(H)); aspect = num(aspect) || 1;
    var w = Math.min(W, H * aspect);
    return { w: Math.floor(w), h: Math.floor(w / aspect) };
  }
  // n pictures of one aspect ratio in a W x H box with `gap` pixels between them: the number of columns that makes each picture largest.
  // Returns {cols, rows, w, h, scroll}: scroll is true when even the best layout makes a picture smaller than `minSize` pixels wide, in which
  // case the pictures are given minSize and the box scrolls inside itself.
  function bestGrid(n, W, H, aspect, gap, minSize) {
    n = Math.max(0, Math.floor(num(n))); gap = num(gap); minSize = num(minSize) || 0; aspect = num(aspect) || 1;
    if (!n) return { cols: 0, rows: 0, w: 0, h: 0, scroll: false };
    var best = null;
    for (var c = 1; c <= n; c++) {
      var r = Math.ceil(n / c), f = fitInside((W - gap * (c - 1)) / c, (H - gap * (r - 1)) / r, aspect);
      if (!best || f.w > best.w) best = { cols: c, rows: r, w: f.w, h: f.h, scroll: false };
    }
    if (best.w < minSize) {
      var cols = Math.max(1, Math.floor((W + gap) / (minSize + gap)));
      best = { cols: cols, rows: Math.ceil(n / cols), w: minSize, h: Math.floor(minSize / aspect), scroll: true };
    }
    return best;
  }

  // ---------------------------------------------------------------- the one-line "why" banner: which tasks a person has closed
  // The list is the person's own preference kept on the server (prefs.why_hidden); these helpers are pure and always return a new list.
  var WHY_TASKS = ['pair', 'label', 'dup', 'alias', 'annotate', 'browse'];
  function whyHidden(list, task) { return Array.isArray(list) && list.indexOf(task) >= 0; }
  function whyHide(list, task) {
    var out = (Array.isArray(list) ? list : []).filter(function (t) { return WHY_TASKS.indexOf(t) >= 0 && t !== task; });
    if (WHY_TASKS.indexOf(task) >= 0) out.push(task);
    return WHY_TASKS.filter(function (t) { return out.indexOf(t) >= 0; });
  }
  function whyShow(list, task) { return (Array.isArray(list) ? list : []).filter(function (t) { return WHY_TASKS.indexOf(t) >= 0 && t !== task; }); }

  var exp = {
    TASK_INFO: TASK_INFO, ANNOTATE_INFO: ANNOTATE_INFO, BROWSE_INFO: BROWSE_INFO, GRAPH_INFO: GRAPH_INFO, HIERARCHY_INFO: HIERARCHY_INFO, PICTURE_INFO: PICTURE_INFO, FAMILY_INFO: FAMILY_INFO, TASK_IDS: TASK_IDS, DEFAULT_SEC: DEFAULT_SEC, info: info,
    paceFor: paceFor, leftText: leftText, fitInside: fitInside, bestGrid: bestGrid, whyHidden: whyHidden, whyHide: whyHide, whyShow: whyShow,
    ago: ago, percent: percent, taskProgress: taskProgress, minutesLeft: minutesLeft, timeText: timeText, milestone: milestone,
    reviewHref: reviewHref, annotateHref: annotateHref, annotateSummary: annotateSummary, cards: cards, ctaText: ctaText,
    pickContinue: pickContinue, allDone: allDone, nextTaskWithWork: nextTaskWithWork, navKey: navKey, navItems: navItems,
    newSession: newSession, sessionAdd: sessionAdd, sessionUndo: sessionUndo, sessionText: sessionText,
    MIN_SCALE: MIN_SCALE, MAX_SCALE: MAX_SCALE, clampView: clampView, zoomAt: zoomAt, panBy: panBy, fitView: fitView, wheelFactor: wheelFactor, pinch: pinch
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.AppLogic = exp;
})(typeof window !== 'undefined' ? window : this);
