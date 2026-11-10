// The React Home must say what the classic Home says. This runs the classic module (review_server/static/js/applogic.js, loaded as the
// browser would) and the TypeScript port on the same server payloads and compares the results field by field.
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import {cards, pickContinue, taskProgress, leftText, sessionText, TASK_INFO} from './home';
import {navEntries} from './nav';
import type {Overview} from '../api/types';
import {overview} from '../test/helpers';

const require = createRequire(import.meta.url);
const L = require(resolve(__dirname, '../../../review_server/static/js/applogic.js'));

const ann = {sets: [
  {name: 'pilot', total: 4, complete: 1, remaining: 3, next_image_id: 'img9', blind: {total: 2, done: 1, skipped: 0}, assisted: {total: 4, done: 1, skipped: 1}},
  {name: 'groups', total: 2, complete: 2, remaining: 0, next_image_id: null, blind: null, assisted: {total: 2, done: 2, skipped: 0}}]};

const FIXTURES: Overview[] = [
  overview(),
  overview({last_task: 'label'}),
  overview({last_task: 'pair', annotate: ann}),
  overview({annotate: ann, pace: {default_sec: 25, all: {n: 9, median_sec: 31.4}, tasks: {pair: {n: 6, median_sec: 12}, annotate: {n: 5, median_sec: 150}}}}),
  overview({tasks: {pair: {total: 3, done: 3, skipped: 0}, label: {total: 1, done: 0, skipped: 1}, dup: {total: 0, done: 0, skipped: 0}, alias: {total: 1, done: 0, skipped: 0, next_item_id: 'A1'}}}),
  {...overview(), tasks: {}, annotate: null},
];

describe('Home logic parity with the classic applogic.js', () => {
  it('has the same task wording', () => {
    expect(TASK_INFO.map(t => [t.id, t.title, t.sub, t.purpose, t.why])).toEqual(L.TASK_INFO.map((t: any) => [t.id, t.title, t.sub, t.purpose, t.why]));
  });

  FIXTURES.forEach((ov, i) => {
    it('cards for fixture ' + i, () => {
      const strip = (c: any) => ({id: c.id, kind: c.kind, title: c.title, progress: c.progress, minutes: c.minutes, paceMeasured: c.paceMeasured, leftText: c.leftText,
        href: c.href.replace(/^\//, ''), cta: c.cta, next: c.next ?? null, lines: c.lines ?? null});
      expect(cards(ov).map(strip)).toEqual(L.cards(ov).map(strip));
    });
    it('continue pick for fixture ' + i, () => {
      const a = pickContinue(ov), b = L.pickContinue(ov);
      expect(a ? {...a, href: a.href.replace(/^\//, '')} : null).toEqual(b);
    });
  });

  it('progress, left text and session line', () => {
    for (const p of [undefined, {total: 5, done: 2, skipped: 1}, {total: 5, done: 9, skipped: 9}, {total: 0, done: 3, skipped: 0}]) {
      expect(taskProgress(p as any)).toEqual(L.taskProgress(p));
    }
    for (const id of ['pair', 'annotate']) for (const n of [0, 1, 7, 400]) expect(leftText(id, n, {default_sec: 25})).toBe(L.leftText(id, n, {default_sec: 25}));
    const s = {start: 1000, n: 3, notSure: 1};
    expect(sessionText(s, 1000 + 4 * 60000)).toBe(L.sessionText(s, 1000 + 4 * 60000));
    expect(sessionText(null, 5)).toBe('');
  });

  it('the menu has the same entries as the classic navigation (labels, order, groups), with classic hrefs absolute', () => {
    for (const [role, annot, feat] of [['reviewer', false, {}], ['admin', true, {photo_search: true}]] as const) {
      const legacy = L.navItems(role, annot, feat).filter((i: any) => i.key !== 'help');
      const mine = navEntries(role, annot, feat).filter(e => e.key !== 'help');
      expect(mine.map(e => [e.key, e.label])).toEqual(legacy.map((i: any) => [i.key, i.label]));
      mine.forEach(e => {
        const l = legacy.find((i: any) => i.key === e.key);
        expect(e.to ?? e.legacy!.replace(/^\//, '')).toBe(e.to ? '/' : l.href);
      });
    }
  });
});
