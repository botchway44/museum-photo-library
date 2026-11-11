// The TypeScript box maths must give exactly the offline tool's answers (cv_experiments/js/annmath.js, still shipped in the offline annotation page).
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as T from './annmath';

const require = createRequire(import.meta.url);
const O = require(resolve(__dirname, '../../../cv_experiments/js/annmath.js'));

const meta = (blind = false): T.Meta => ({id: 'imgA', w: 1000, h: 800, dw: 500, dh: 400, scale: 0.5, blind, faces: [{id: 'f0', box: [100, 100, 80, 90], score: 0.9}, {id: 'f1', box: [400.123, 300.5, 40, 44], score: 0.7}]});
const J = (v: unknown) => JSON.parse(JSON.stringify(v));

describe('annmath parity with the offline tool', () => {
  it('constants and plain maths', () => {
    expect([T.MIN_SIZE, T.MAX_UNDO, T.SMALL_PX, T.MIN_ZOOM, T.MAX_ZOOM]).toEqual([O.MIN_SIZE, O.MAX_UNDO, O.SMALL_PX, O.MIN_ZOOM, O.MAX_ZOOM]);
    expect(T.SKIP_REASONS).toEqual(O.SKIP_REASONS);
    for (const v of [0.004, 1.005, 2.675, -3.14159]) expect(T.round2(v)).toBe(O.round2(v));
    expect(T.fitFactor(500, 400, 300, 200)).toBe(O.fitFactor(500, 400, 300, 200));
    expect(T.fitFactor(500, 400, 3000, 2000)).toBe(O.fitFactor(500, 400, 3000, 2000));
  });
  it('screen <-> original and the zoom / pan view', () => {
    const m = meta(), pan = {x: 12, y: -7};
    expect(T.toScreen({x: 10, y: 20, w: 30, h: 40}, 0.7, pan)).toEqual(O.toScreen({x: 10, y: 20, w: 30, h: 40}, 0.7, pan));
    expect(T.toOriginal({x: 55, y: 66}, 0.7, pan)).toEqual(O.toOriginal({x: 55, y: 66}, 0.7, pan));
    let a = T.newView(m), b = O.newView(m);
    expect(a).toEqual(b);
    expect(T.viewParams(m, a, 640, 480)).toEqual(O.viewParams(m, b, 640, 480));
    for (const [f, p] of [[1.5, {x: 100, y: 50}], [3, {x: 600, y: 400}], [0.2, {x: 10, y: 10}], [50, {x: 320, y: 240}]] as [number, T.Pt][]) {
      a = T.zoomAt(m, a, f, p, 640, 480); b = O.zoomAt(m, b, f, p, 640, 480);
      expect(a).toEqual(b);
    }
    a = T.panBy(m, a, 30, -20, 640, 480); b = O.panBy(m, b, 30, -20, 640, 480);
    expect(a).toEqual(b);
    expect(T.clampView(m, {zoom: 99, cx: -5, cy: 5000})).toEqual(O.clampView(m, {zoom: 99, cx: -5, cy: 5000}));
  });
  it('boxes: draw, move, resize, hit tests and picking', () => {
    const b = {x: 100, y: 100, w: 80, h: 90};
    expect(T.rectFromPoints({x: 300, y: 5}, {x: 10, y: 900}, 1000, 800)).toEqual(O.rectFromPoints({x: 300, y: 5}, {x: 10, y: 900}, 1000, 800));
    expect(T.moveBox(b, 950, -200, 1000, 800)).toEqual(O.moveBox(b, 950, -200, 1000, 800));
    for (const h of ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw']) {
      expect(T.resizeBox(b, h, 130.55, 77.12, 1000, 800)).toEqual(O.resizeBox(b, h, 130.55, 77.12, 1000, 800));
      expect(T.resizeBoxGrab(b, h, {x: 101, y: 99}, {x: 140, y: 120}, 1000, 800)).toEqual(O.resizeBoxGrab(b, h, {x: 101, y: 99}, {x: 140, y: 120}, 1000, 800));
    }
    const sb = T.toScreen(b, 0.4, {x: 5, y: 5});
    expect(T.handlePositions(sb)).toEqual(O.handlePositions(sb));
    const small = T.toScreen({x: 10, y: 10, w: 20, h: 20}, 0.5);
    expect(T.handlePositions(small)).toEqual(O.handlePositions(small));
    expect(T.isSmall(small)).toBe(O.isSmall(small));
    expect(T.bodyRect(small)).toEqual(O.bodyRect(small));
    const faces = [b, {x: 120, y: 120, w: 20, h: 20}, {x: 600, y: 400, w: 100, h: 100}];
    for (const pt of [{x: 55, y: 55}, {x: 60, y: 60}, {x: 250, y: 160}, {x: 5, y: 5}, {x: 40, y: 40}, {x: 70, y: 74}])
      for (const sel of [null, 0, 1, 2]) expect(T.pickBox(faces, sel, pt, 0.5, {x: 0, y: 0}, 7)).toEqual(O.pickBox(faces, sel, pt, 0.5, {x: 0, y: 0}, 7));
    expect(T.validBox({x: 0, y: 0, w: 1.9, h: 40})).toBe(O.validBox({x: 0, y: 0, w: 1.9, h: 40}));
  });
  it('touch options only change things when asked (48 px grab squares, outside handles for boxes under 96 px)', () => {
    const sb = {x: 100, y: 100, w: 60, h: 80};
    expect(T.handlePositions(sb).length).toBe(8);
    expect(T.handlePositions(sb, T.TOUCH).length).toBe(4);
    const hs = T.handlePositions(sb, T.TOUCH);
    expect(hs.find(h => h.name === 'nw')).toEqual({name: 'nw', x: 100 - T.TOUCH.out, y: 100 - T.TOUCH.out});
    const pairs = hs.flatMap((a, i) => hs.slice(i + 1).map(b => Math.hypot(a.x - b.x, a.y - b.y)));
    expect(Math.min(...pairs)).toBeGreaterThanOrEqual(2 * T.TOUCH.tol);   // 48 px squares never overlap
    expect(T.hitTest({x: 100, y: 100, w: 60, h: 80}, {x: 100 - T.TOUCH.out + 20, y: 100 - T.TOUCH.out}, 1, T.TOUCH.tol, undefined, T.TOUCH)).toBe('nw');
  });
  it('state transitions and the undo history follow the same script', () => {
    const run = (X: any, mk: () => any) => {
      const st = mk(), h = X.newHistory(), m = meta(), log: unknown[] = [], o = {history: h, now: '', reviewer: 'u'};
      log.push(J(X.getImage(st, m)));
      log.push(X.setFaceStatus(st, m, 0, 'accepted', o), X.setFaceStatus(st, m, 5, 'accepted', o), X.setFaceStatus(st, m, 0, 'bad', o));
      log.push(X.setDecision(st, m, 'done', o));                       // refused: a model box is still pending
      log.push(X.setFaceStatus(st, m, 1, 'rejected', o));
      const f = X.addManual(st, m, {x: 5, y: 5, w: 30, h: 30}, 'u', ''); log.push(J(f));
      log.push(X.addManual(st, m, {x: 50, y: 5, w: 30, h: 30}, 'u', '').face_id);
      log.push(X.setDecision(st, m, 'done', o), X.setDecision(st, m, 'skip', {...o, reason: 'hard'}), X.setSkipReason(st, m, 'other', o), X.setSkipReason(st, m, 'nope', o), X.setDecision(st, m, '', o));
      log.push(X.deleteManual(st, m, 0, o), X.deleteManual(st, m, 2, o));
      st.images[m.id].faces[0].x = 101; log.push(X.isEdited(st.images[m.id].faces[0], m), X.resetBox(st, m, 0, o), X.resetBox(st, m, 0, o), X.resetBox(st, m, 2, o));
      log.push(X.pendingCount(st.images[m.id]));
      for (let i = 0; i < 4; i++) { log.push(X.undo(h, st)); log.push(J(st.images[m.id])); }
      log.push(J(X.modelFaces(m)), X.isLocked(st, meta(true)), X.shouldIgnoreKey('input'), X.shouldIgnoreKey('DIV', true), X.shouldIgnoreKey('div'));
      return log;
    };
    expect(run(T, T.newState)).toEqual(run(O, O.newState));
  });
  it('a blind-subset image stays locked until it is unlocked, and nothing can change it before', () => {
    const st = T.newState(), m = meta(true);
    for (const r of [T.setFaceStatus(st, m, 0, 'accepted'), T.setDecision(st, m, 'done'), T.deleteManual(st, m, 0)]) expect(r.ok).toBe(false);
    st.unlocked[m.id] = true;
    expect(T.setFaceStatus(st, m, 0, 'accepted').ok).toBe(true);
  });
  it('the undo history keeps 50 steps', () => {
    const st = T.newState(), h = T.newHistory(), m = meta();
    T.getImage(st, m);
    for (let i = 0; i < 60; i++) T.setFaceStatus(st, m, 0, i % 2 ? 'accepted' : 'rejected', {history: h});
    expect(h.stack.length).toBe(50);
  });
});
