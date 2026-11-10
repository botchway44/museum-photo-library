import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as G from './graph';

const require = createRequire(import.meta.url);
const GL = require(resolve(__dirname, '../../../review_server/static/js/graphlogic.js'));

function sample(n: number) {
  const nodes = Array.from({length: n}, (_, i) => ({id: 'n' + i, kind: (i % 5 === 0 ? 'person' : i % 7 === 0 ? 'album' : 'photo') as 'photo', depth: i === 0 ? 0 : 1 + (i % 2), center: i === 0}));
  const edges: {a: string; b: string; score: number; status: string}[] = nodes.slice(1).map((m, i) => ({a: 'n0', b: m.id, score: 0.3 + (i % 5) / 10, status: 'proposed'}));
  edges.push({a: 'n3', b: 'n4', score: 0.6, status: 'confirmed'});
  return {nodes, edges};
}

describe('look-alike map logic parity with graphlogic.js', () => {
  it('the layout settles into exactly the same picture', () => {
    for (const n of [1, 2, 9, 25]) {
      const {nodes, edges} = sample(n);
      const a = G.run(G.setRadii(G.init(nodes, edges), nodes), 450), b = GL.run(GL.setRadii(GL.init(nodes, edges), nodes), 450);
      expect(G.positions(a)).toEqual(GL.positions(b));
      expect(G.bounds(a)).toEqual(GL.bounds(b));
      if (n > 1) expect(G.minDistance(a)).toBe(GL.minDistance(b));
    }
  });
  it('is deterministic and keeps earlier positions when a filter changes', () => {
    const {nodes, edges} = sample(12);
    const a = G.run(G.setRadii(G.init(nodes, edges), nodes), 450), b = G.run(G.setRadii(G.init(nodes, edges), nodes), 450);
    expect(G.positions(a)).toEqual(G.positions(b));
    const c = G.init(nodes, edges.slice(0, 4), {prev: G.positions(a)});
    expect(c.pos.n5.x).toBe(a.pos.n5.x);
  });
  it('zoom, pan, fit and line styles', () => {
    const v = G.zoomAt(G.view0(), 2, 100, 80), w = GL.zoomAt(GL.view0(), 2, 100, 80);
    expect(v).toEqual(w);
    expect(G.panBy(v, 5, -6)).toEqual(GL.panBy(w, 5, -6));
    expect(G.fit({x: -100, y: -50, w: 300, h: 200}, 800, 500, 28)).toEqual(GL.fit({x: -100, y: -50, w: 300, h: 200}, 800, 500, 28));
    expect(G.toWorld(v, 30, 40)).toEqual(GL.toWorld(w, 30, 40));
    expect(G.wheelFactor(100)).toBe(GL.wheelFactor(100));
    for (const e of [{status: 'proposed', score: 0.25}, {status: 'confirmed', score: 0.9}, {status: 'rejected', score: 0.1}, null]) {
      expect(G.edgeStyle(e as never)).toEqual(GL.edgeStyle(e));
    }
    expect(G.shortLabel('Alexandrina Victoria Montgomery-Fitzwilliam the Third', 22)).toBe(GL.shortLabel('Alexandrina Victoria Montgomery-Fitzwilliam the Third', 22));
  });
});
