// Browse, photo and map logic must parse, build queries and move exactly as the classic module does.
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as X from './explore';

const require = createRequire(import.meta.url);
const EL = require(resolve(__dirname, '../../../review_server/static/js/explorelogic.js'));

describe('explore logic parity with the classic explorelogic.js', () => {
  it('parseBrowse and browseQuery', () => {
    for (const s of ['', '?view=people&q=ann', '?view=zzz&album=A%20B&cat=album&person=ann&has=1', '?q=' + 'x'.repeat(150)]) {
      expect(X.parseBrowse(s)).toEqual(EL.parseBrowse(s));
      expect(X.browseQuery(X.parseBrowse(s), 60, 90)).toEqual(EL.browseQuery(EL.parseBrowse(s), 60, 90));
    }
  });
  it('browse and graph addresses carry the same parameters (classic .html address vs router path)', () => {
    const b = {view: 'people' as const, q: 'a b', album: '', cat: '', person: 'ann', has: true};
    expect(X.browseHref(b).replace('/browse', '')).toBe(EL.browseHref(b).replace('browse.html', ''));
    const g = {depth: 2 as const, album: 'Z', min: 0.5, show: ['confirmed']};
    expect(X.graphHref('p:ann', g).replace('/graph', '')).toBe(EL.graphHref('p:ann', g).replace('graph.html', ''));
  });
  it('parseGraph / graphQuery', () => {
    for (const s of ['', '?center=p:ann&depth=2&min=0.5&show=confirmed,zzz', '?min=9', '?show=zzz']) {
      expect(X.parseGraph(s)).toEqual(EL.parseGraph(s));
      expect(X.graphQuery(X.parseGraph(s))).toEqual(EL.graphQuery(EL.parseGraph(s)));
    }
  });
  it('chain, grid movement, face step, flag body, group ids', () => {
    let a: X.ChainEntry[] = [], b: any[] = [];
    for (const id of 'abcdefghijkcb') { a = X.chainPush(a, {id, label: id}); b = EL.chainPush(b, {id, label: id}); }
    expect(a).toEqual(b);
    expect(X.chainTrim(a, 1)).toEqual(EL.chainTrim(b, 1));
    for (const k of ['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Home', 'End', 'x']) expect(X.gridMove(5, k, 4, 12)).toBe(EL.gridMove(5, k, 4, 12));
    expect([X.faceStep(0, -1, 3), X.faceStep(2, 1, 3), X.faceStep(0, 1, 0)]).toEqual([EL.faceStep(0, -1, 3), EL.faceStep(2, 1, 3), EL.faceStep(0, 1, 0)]);
    expect(X.flagBody('c', true, 'duplicate', 'n')).toEqual(EL.flagBody('c', true, 'duplicate', 'n'));
    expect(X.flagBody('c', false, 'duplicate', 'n')).toEqual(EL.flagBody('c', false, 'duplicate', 'n'));
    expect(X.REASONS.map(r => r.value)).toEqual(EL.REASONS.map((r: any) => r.value));
    expect(X.isGroupId('p:x')).toBe(EL.isGroupId('p:x'));
  });
  it('safe back targets are only Browse, map or Family screens', () => {
    expect(X.safeBack('/browse?person=ann')).toBe('/browse?person=ann');
    expect(X.safeBack('/family/tree?x=1')).toBe('/family/tree?x=1');
    expect(X.safeBack('https://evil.example/')).toBe('/browse');
    expect(X.safeBack('//evil.example')).toBe('/browse');
    expect(X.safeBack('/admin.html')).toBe('/browse');
  });
  it('wording never claims identity: says "looks alike" and keeps the provisional-name note', () => {
    expect(X.scoreText(0.2412)).toBe('looks alike (0.24)');
    expect(X.statusText('proposed')).toMatch(/Suggested by the computer/);
    expect(X.answerText('same', 'unsure')).toBe('Reviewers agree: same person. You were not sure.');
  });
});
