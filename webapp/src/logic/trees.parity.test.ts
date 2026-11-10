import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as T from './trees';

const require = createRequire(import.meta.url);
const TL = require(resolve(__dirname, '../../../review_server/static/js/treelogic.js'));

const people = [{key: 'a', generation: -1}, {key: 'b', generation: -1}, {key: 'c', generation: 0}, {key: 'd', generation: 0}, {key: 'e', generation: 1}, {key: 'f', generation: 0}];
const links = [{a: 'a', b: 'c', kind: 'parent'}, {a: 'a', b: 'b', kind: 'spouse'}, {a: 'c', b: 'd', kind: 'sibling'}, {a: 'c', b: 'e', kind: 'parent'}, {a: 'd', b: 'f', kind: 'spouse'}];

describe('tree logic parity with the classic treelogic.js', () => {
  it('family layout and line paths are identical', () => {
    expect(T.familyLayout(people as never, links as never)).toEqual(TL.familyLayout(people, links));
    const lay = TL.familyLayout(people, links);
    for (const l of links) expect(T.edgePath(l.kind, lay.pos[l.a], lay.pos[l.b], lay.r)).toEqual(TL.edgePath(l.kind, lay.pos[l.a], lay.pos[l.b], lay.r));
    for (const s of ['confirmed', 'rejected', 'proposed']) expect(T.lineLook(s)).toEqual(TL.lineLook(s));
  });
  it('relationship wording is the classic wording', () => {
    const base = {id: 1, a: 'a', b: 'c', kind: 'parent' as const, a_label: 'Ada', b_label: 'Grace'};
    for (const l of [{status: 'confirmed', n_agree: 2, n_disagree: 0}, {status: 'confirmed', n_agree: 1}, {status: 'rejected', n_disagree: 1}, {status: 'proposed', n_agree: 1, n_disagree: 1, need: 2}, {status: 'proposed', n_agree: 1}, {status: 'proposed', n_agree: 0}]) {
      const x = {...base, ...l} as never;
      expect(T.relStatusText(x)).toBe(TL.relStatusText(x));
      expect(T.relSentence(x)).toBe(TL.relSentence(x));
      expect(T.relChip((x as {status: string}).status)).toBe(TL.relChip((x as {status: string}).status));
    }
    for (const m of ['agree', 'disagree', 'none']) expect(T.mineText({mine: m} as never)).toBe(TL.mineText({mine: m}));
    const f = {counts: {people: 3, links: 2, by_status: {confirmed: 1, proposed: 1, rejected: 0}}};
    expect(T.familySummary(f)).toBe(TL.familySummary(f));
    expect(T.KINDS.map(k => [k.value, k.label])).toEqual(TL.KINDS.map((k: any) => [k.value, k.label]));
    expect(T.CONFIRM_MIN).toBe(TL.CONFIRM_MIN);
  });
  it('parsing', () => {
    for (const s of ['', '?root=p:ann&branches=9&depth=1&rejected=1', '?root=x&branches=3']) {
      expect(T.parsePicture(s)).toEqual(TL.parsePicture(s));
      expect(T.pictureQuery(T.parsePicture(s))).toEqual(TL.pictureQuery(TL.parsePicture(s)));
    }
    for (const s of ['', '?root=Ann&depth=9&show=confirmed,zzz', '?show=rejected']) {
      expect(T.parseFamily(s)).toEqual(TL.parseFamily(s));
      expect(T.familyQuery(T.parseFamily(s))).toEqual(TL.familyQuery(TL.parseFamily(s)));
    }
    expect(T.personFromId('p:Ada Lovelace')).toBe(TL.personFromId('p:Ada Lovelace'));
  });
  it('counts and closer wording; plain words on screen (album, name instead of folder, person)', () => {
    const n = {kind: 'person', count_photos: 3, count_faces: 1} as never;
    expect(T.countsText(n)).toBe(TL.countsText(n));
    expect(T.closerText(0.314)).toBe(TL.closerText(0.314));
    expect(T.closerLine('Ann', 0.3)).toBe(TL.closerLine('Ann', 0.3));
    expect(T.closerStatus('proposed')).toMatch(/Suggested by the computer/);
  });
});
