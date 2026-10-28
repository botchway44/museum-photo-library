// Unit tests of review_server/static/js/applogic.js: progress math, next-item/continue selection, milestones, navigation highlight,
// session summary and photo zoom/pan geometry. Synthetic overview payloads only.
const test = require('node:test');
const assert = require('node:assert/strict');
const A = require('../../review_server/static/js/applogic.js');

function ov(over) {
  const base = {
    package_id: 'p1', last_task: null,
    tasks: {
      pair: { total: 10, done: 0, skipped: 0, next_item_id: 'P0' },
      label: { total: 6, done: 0, skipped: 0, next_item_id: 'L0' },
      dup: { total: 4, done: 0, skipped: 0, next_item_id: 'D0' },
      alias: { total: 3, done: 0, skipped: 0, next_item_id: 'A0' }
    },
    annotate: null
  };
  return Object.assign(base, over || {});
}
function annotateOv(pilot, groups) {
  const sets = [Object.assign({ name: 'pilot', total: 6, complete: 0, remaining: 6, next_image_id: 'ann00', blind: { total: 3, done: 0, skipped: 0 }, assisted: { total: 3, done: 0, skipped: 0 } }, pilot || {})];
  if (groups) sets.push(Object.assign({ name: 'groups', total: 4, complete: 0, remaining: 4, next_image_id: 'grp00', blind: null, assisted: { total: 4, done: 0, skipped: 0 } }, groups));
  return { sets };
}

test('percent: clamps, floors and survives empty or odd input', () => {
  assert.equal(A.percent(0, 0), 0);
  assert.equal(A.percent(1, 3), 33);
  assert.equal(A.percent(2, 3), 66);
  assert.equal(A.percent(3, 3), 100);
  assert.equal(A.percent(7, 3), 100);
  assert.equal(A.percent(-4, 10), 0);
  assert.equal(A.percent('x', 10), 0);
  assert.equal(A.percent(undefined, undefined), 0);
});

test('taskProgress: answered = done + skipped, states', () => {
  assert.deepEqual(A.taskProgress({ total: 10, done: 3, skipped: 2 }), { total: 10, answered: 5, notSure: 2, remaining: 5, pct: 50, state: 'started' });
  assert.equal(A.taskProgress({ total: 10, done: 0, skipped: 0 }).state, 'new');
  assert.equal(A.taskProgress({ total: 10, done: 9, skipped: 1 }).state, 'done');
  assert.equal(A.taskProgress({ total: 0, done: 0, skipped: 0 }).state, 'empty');
  assert.equal(A.taskProgress(null).state, 'empty');
  // more answers than items (an old package) never gives a negative number of items left
  const p = A.taskProgress({ total: 4, done: 9, skipped: 0 });
  assert.equal(p.remaining, 0);
  assert.equal(p.answered, 4);
});

test('timeText and minutesLeft are rounded up and plain', () => {
  assert.equal(A.minutesLeft('pair', 6), 1);
  assert.equal(A.minutesLeft('pair', 7), 2);
  assert.equal(A.minutesLeft('nope', 7), 0);
  assert.equal(A.timeText(0), 'under a minute');
  assert.equal(A.timeText(1), 'about 1 minute');
  assert.equal(A.timeText(45), 'about 45 minutes');
  assert.equal(A.timeText(120), 'about 2 hours');
});

test('milestone: reports the highest mark crossed by the last answer, once', () => {
  assert.equal(A.milestone(1, 2, 10), null);       // 10 -> 20
  assert.equal(A.milestone(2, 3, 10), 25);         // 20 -> 30
  assert.equal(A.milestone(2, 3, 12), 25);         // 16 -> 25
  assert.equal(A.milestone(4, 5, 10), 50);
  assert.equal(A.milestone(7, 8, 10), 75);         // 70 -> 80
  assert.equal(A.milestone(9, 10, 10), 100);
  assert.equal(A.milestone(5, 5, 10), null);       // nothing changed
  assert.equal(A.milestone(6, 5, 10), null);       // an undo never celebrates
  assert.equal(A.milestone(0, 10, 10), 100);       // jumped over several marks: the top one
  assert.equal(A.milestone(0, 1, 0), null);
});

test('cards: one per task, with hrefs that jump to the next unanswered item', () => {
  const o = ov();
  o.tasks.pair = { total: 10, done: 4, skipped: 1, next_item_id: 'P7' };
  const cs = A.cards(o);
  assert.deepEqual(cs.map(c => c.id), ['pair', 'label', 'dup', 'alias']);
  const pair = cs[0];
  assert.equal(pair.progress.answered, 5);
  assert.equal(pair.progress.pct, 50);
  assert.equal(pair.cta, 'Continue');
  assert.equal(pair.href, 'review.html?task=pair&item=P7');
  assert.equal(cs[1].cta, 'Start');
  assert.equal(cs[1].minutes, 2);
  // item ids are URL-encoded
  const o2 = ov(); o2.tasks.dup.next_item_id = 'a b&c';
  assert.equal(A.cards(o2)[2].href, 'review.html?task=dup&item=a%20b%26c');
});

test('cards: a finished task links to the task without an item and says so', () => {
  const o = ov();
  o.tasks.alias = { total: 3, done: 2, skipped: 1, next_item_id: null };
  const c = A.cards(o)[3];
  assert.equal(c.progress.state, 'done');
  assert.equal(c.href, 'review.html?task=alias');
  assert.equal(c.cta, 'Look back at your answers');
});

test('cards: face labelling card appears only when the package has it, with the three sets', () => {
  assert.equal(A.cards(ov()).length, 4);
  const o = ov({ annotate: annotateOv({ complete: 2, remaining: 4, blind: { total: 3, done: 2, skipped: 0 }, assisted: { total: 3, done: 0, skipped: 0 } }, {}) });
  const cs = A.cards(o);
  assert.equal(cs.length, 5);
  const a = cs[4];
  assert.equal(a.id, 'annotate');
  assert.equal(a.progress.total, 10);
  assert.equal(a.progress.answered, 2);
  assert.equal(a.progress.pct, 20);
  assert.deepEqual(a.lines.map(l => [l.key, l.done, l.total]), [['blind', 2, 3], ['assisted', 0, 3], ['groups', 0, 4]]);
  assert.equal(a.href, 'annotate.html#set=pilot&img=ann00');
});

test('annotate: when the first set is finished the next set is offered', () => {
  const o = ov({ annotate: annotateOv({ complete: 6, remaining: 0, next_image_id: null }, {}) });
  const a = A.cards(o)[4];
  assert.equal(a.href, 'annotate.html#set=groups&img=grp00');
  assert.equal(a.progress.remaining, 4);
  const done = ov({ annotate: annotateOv({ complete: 6, remaining: 0, next_image_id: null }, { complete: 4, remaining: 0, next_image_id: null }) });
  const d = A.cards(done)[4];
  assert.equal(d.progress.state, 'done');
  assert.equal(d.href, 'annotate.html#set=pilot');
});

test('annotate: no sets or no annotate section gives no card', () => {
  assert.equal(A.annotateSummary(null), null);
  assert.equal(A.annotateSummary({ sets: [] }), null);
});

test('pickContinue: first task with work when nothing was started', () => {
  const c = A.pickContinue(ov());
  assert.equal(c.id, 'pair');
  assert.equal(c.label, 'Up next');
  assert.equal(c.href, 'review.html?task=pair&item=P0');
  assert.equal(c.resumed, false);
});

test('pickContinue: resumes the task worked on last, if it still has work', () => {
  const o = ov({ last_task: 'dup' });
  o.tasks.dup = { total: 4, done: 1, skipped: 0, next_item_id: 'D1' };
  const c = A.pickContinue(o);
  assert.equal(c.id, 'dup');
  assert.equal(c.label, 'Continue where you left off');
  assert.equal(c.href, 'review.html?task=dup&item=D1');
  assert.equal(c.resumed, true);
});

test('pickContinue: last task finished -> the first other task with work', () => {
  const o = ov({ last_task: 'pair' });
  o.tasks.pair = { total: 10, done: 10, skipped: 0, next_item_id: null };
  const c = A.pickContinue(o);
  assert.equal(c.id, 'label');
  assert.equal(c.resumed, false);
});

test('pickContinue: annotate can be the continue target; all done gives null', () => {
  const o = ov({ last_task: 'annotate', annotate: annotateOv({ complete: 1, remaining: 5, next_image_id: 'ann01' }) });
  const c = A.pickContinue(o);
  assert.equal(c.id, 'annotate');
  assert.equal(c.href, 'annotate.html#set=pilot&img=ann01');
  const finished = ov();
  Object.keys(finished.tasks).forEach(k => { finished.tasks[k] = { total: 2, done: 2, skipped: 0, next_item_id: null }; });
  assert.equal(A.pickContinue(finished), null);
  assert.equal(A.allDone(finished), true);
  assert.equal(A.allDone(ov()), false);
  assert.equal(A.allDone(ov({ tasks: {} })), false);   // nothing to do at all is not "all done"
});

test('nextTaskWithWork skips the finished task', () => {
  const o = ov();
  o.tasks.pair = { total: 10, done: 10, skipped: 0 };
  assert.equal(A.nextTaskWithWork(o, 'pair').id, 'label');
  assert.equal(A.nextTaskWithWork(o, 'label').id, 'dup');
  const none = ov();
  Object.keys(none.tasks).forEach(k => { none.tasks[k] = { total: 1, done: 1, skipped: 0 }; });
  assert.equal(A.nextTaskWithWork(none, 'pair'), null);
});

test('navKey highlights the current page', () => {
  assert.equal(A.navKey('/home.html', ''), 'home');
  assert.equal(A.navKey('/', ''), 'home');
  assert.equal(A.navKey('/review.html', '?task=dup&item=D1'), 'task:dup');
  assert.equal(A.navKey('/review.html', ''), 'task:pair');
  assert.equal(A.navKey('/review.html', '?task=browse'), 'task:browse');
  assert.equal(A.navKey('/review.html', '?task=bogus'), 'task:pair');
  assert.equal(A.navKey('/annotate.html', ''), 'annotate');
  assert.equal(A.navKey('/help.html', ''), 'help');
  assert.equal(A.navKey('/team.html', ''), 'team');
  assert.equal(A.navKey('/admin.html', ''), 'admin');
  assert.equal(A.navKey('/password.html', ''), 'account');
  assert.equal(A.navKey('/x/y/other.html', ''), '');
});

test('navItems: Team and Admin only for admins, Face labelling only when the package has it', () => {
  const keys = (r, a) => A.navItems(r, a).map(i => i.key);
  assert.deepEqual(keys('reviewer', false), ['home', 'task:pair', 'task:label', 'task:dup', 'task:alias', 'task:browse', 'help']);
  assert.ok(keys('reviewer', true).includes('annotate'));
  assert.ok(!keys('reviewer', true).includes('team') && !keys('reviewer', true).includes('admin'));
  assert.deepEqual(keys('admin', true).slice(-2), ['team', 'admin']);
  A.navItems('admin', true).forEach(i => assert.ok(/^[a-z]+\.html(\?task=[a-z]+)?$/.test(i.href), i.href));
});

test('session summary counts answers, not-sure answers and undo', () => {
  let s = A.newSession(0);
  s = A.sessionAdd(s, 'pair', 'same');
  s = A.sessionAdd(s, 'pair', 'cant_tell');
  s = A.sessionAdd(s, 'dup', 'skip');
  assert.deepEqual([s.n, s.notSure, s.byTask.pair, s.byTask.dup], [3, 2, 2, 1]);
  assert.equal(A.sessionText(s, 5 * 60000), '3 answers this session, in about 5 minutes (2 marked not sure or skipped).');
  s = A.sessionUndo(s, 'dup', 'skip');
  assert.deepEqual([s.n, s.notSure, s.byTask.dup], [2, 1, 0]);
  assert.equal(A.sessionText(A.newSession(0), 1000), '');
  assert.equal(A.sessionText(A.sessionAdd(A.newSession(0), 'pair', 'same'), 1000), '1 answer this session, in about 1 minute.');
  assert.equal(A.sessionUndo(A.newSession(0), 'pair', 'same').n, 0);   // undo with nothing counted stays at zero
  assert.equal(A.sessionAdd(null, 'pair', 'same').n, 1);               // damaged stored value is replaced
});

test('zoom: scale is clamped to 1..8 and a fitted view never moves', () => {
  const v = A.fitView();
  assert.deepEqual(A.zoomAt(v, 0.2, 50, 50, 200, 100), { s: 1, x: 0, y: 0 });
  assert.equal(A.zoomAt(v, 99, 50, 50, 200, 100).s, 8);
  assert.deepEqual(A.panBy(v, 30, 30, 200, 100), { s: 1, x: 0, y: 0 });
});

test('zoom keeps the point under the pointer fixed', () => {
  const w = 400, h = 300;
  const v = A.zoomAt(A.fitView(), 2, 100, 60, w, h);
  assert.equal(v.s, 2);
  // the content point under the pointer before = (100, 60); after, screen = x + s * cx
  assert.ok(Math.abs(v.x + v.s * 100 - 100) < 1e-9);
  assert.ok(Math.abs(v.y + v.s * 60 - 60) < 1e-9);
  const v2 = A.zoomAt(v, 4, 250, 200, w, h);
  const cx = (250 - v.x) / v.s, cy = (200 - v.y) / v.s;
  assert.ok(Math.abs(v2.x + v2.s * cx - 250) < 1e-9);
  assert.ok(Math.abs(v2.y + v2.s * cy - 200) < 1e-9);
});

test('pan never shows blank space beyond the picture', () => {
  const w = 400, h = 300;
  let v = A.zoomAt(A.fitView(), 2, 0, 0, w, h);
  v = A.panBy(v, 1000, 1000, w, h);
  assert.deepEqual([v.x, v.y], [0, 0]);
  v = A.panBy(v, -5000, -5000, w, h);
  assert.deepEqual([v.x, v.y], [w - 2 * w, h - 2 * h]);
  // zooming out toward 1 pulls the picture back inside
  const out = A.zoomAt(v, 1, 200, 150, w, h);
  assert.deepEqual(out, { s: 1, x: 0, y: 0 });
});

test('wheelFactor and pinch zoom in and out in the expected direction', () => {
  assert.ok(A.wheelFactor(-100) > 1);
  assert.ok(A.wheelFactor(100) < 1);
  assert.equal(A.wheelFactor(0), 1);
  assert.ok(A.wheelFactor(1e9) > 0);                       // huge deltas are limited
  const w = 400, h = 300, v = A.fitView();
  assert.equal(A.pinch(v, 100, 200, 200, 150, w, h).s, 2);
  assert.equal(A.pinch(v, 100, 50, 200, 150, w, h).s, 1);  // cannot go below 1
  assert.deepEqual(A.pinch(v, 0, 50, 200, 150, w, h), v);   // fingers at the same spot at the start: ignored
});

test('ago: plain relative times', () => {
  const now = Date.parse('2026-10-28T12:00:00.000Z');
  assert.equal(A.ago('', now), 'never');
  assert.equal(A.ago(null, now), 'never');
  assert.equal(A.ago('garbage', now), 'unknown');
  assert.equal(A.ago('2026-10-28T11:59:40.000Z', now), 'just now');
  assert.equal(A.ago('2026-10-28T12:30:00.000Z', now), 'just now');      // a clock a little ahead is not shown as the future
  assert.equal(A.ago('2026-10-28T11:59:00.000Z', now), '1 minute ago');
  assert.equal(A.ago('2026-10-28T11:15:00.000Z', now), '45 minutes ago');
  assert.equal(A.ago('2026-10-28T09:00:00.000Z', now), '3 hours ago');
  assert.equal(A.ago('2026-10-26T12:00:00.000Z', now), '2 days ago');
});
