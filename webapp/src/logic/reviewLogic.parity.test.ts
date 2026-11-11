// The React review screens must decide, undo, count and zoom exactly as the classic page did (frozen oracles in src/test/oracle): same inputs through both modules.
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as T from './reviewLogic';
import type {TaskId} from '../api/types';

const require = createRequire(import.meta.url);
const oracle = resolve(__dirname, '../test/oracle/');
const RL = require(resolve(__dirname, '../../../cv_experiments/js/reviewlogic.js'));
const AL = require(resolve(oracle, 'applogic.cjs'));
const WC = require(resolve(oracle, 'webcore.cjs'));

describe('review logic parity with the classic modules', () => {
  it('decision sets and task table', () => {
    expect(T.DECISIONS).toEqual({pair: RL.DECISIONS.pair, label: RL.DECISIONS.label, dup: RL.DECISIONS.dup, alias: RL.DECISIONS.alias});
    expect(T.TASKS).toEqual(WC.TASKS);
  });
  it('fromServer / toBody', () => {
    const d = {decision: 'wrong', note: 'n', details_used: true, face_id: 'f1', corrected_name: 'Ann', client_ts: '2026-01-01T00:00:00Z'};
    const a = T.fromServer('label', 'i1', d), b = WC.fromServer('label', 'i1', d, 'u');
    expect({decision: a.decision, note: a.note, face_id: a.face_id, corrected_name: a.corrected_name, details_used: a.details_used, ts: a.ts, item_id: a.item_id})
      .toEqual({decision: b.decision, note: b.note, face_id: b.face_id, corrected_name: b.corrected_name, details_used: b.details_used, ts: b.ts, item_id: b.item_id});
    expect(T.toBody(a, 'T')).toEqual(WC.toBody(b, 'T'));
    expect(T.toBody(T.fromServer('pair', 'x', {decision: 'same'}), 'T')).toEqual(WC.toBody(WC.fromServer('pair', 'x', {decision: 'same'}, 'u'), 'T'));
  });
  it('set, undo, progress, next undecided, tally follow the same script', () => {
    const S = RL.newState(); S.reviewer = 'u';
    let s = T.newState();
    const ids = ['a', 'b', 'c', 'd'];
    const steps: [string, string, string][] = [['pair', 'a', 'same'], ['pair', 'b', 'skip'], ['pair', 'a', 'different'], ['pair', 'c', 'cant_tell']];
    for (const [task, id, dec] of steps) {
      RL.setDecision(S, {task, item_id: id, decision: dec}, 't', '');
      s = T.setDecision(s, task as TaskId, id, dec, {}, 't').state;
    }
    const same = () => {
      expect(T.progress(s, 'pair', ids)).toEqual(RL.progress(S, 'pair', ids.map(id => ({id}))));
      expect(T.nextUndecided(s, 'pair', ids, 1)).toBe(RL.nextUndecided(S, 'pair', ids.map(id => ({id})), 1));
      expect(T.tally(s, 'pair')).toEqual(RL.tally(S, 'pair'));
    };
    same();
    for (let i = 0; i < 5; i++) {
      const k = RL.undo(S), u = T.undoLast(s);
      expect(u ? u.k : null).toBe(k);
      if (u) s = u.state;
      same();
    }
  });
  it('rejects invalid decisions like the classic module', () => {
    expect(() => T.setDecision(T.newState(), 'pair', 'a', 'correct', {}, 't')).toThrow();
    expect(T.validDecision('dup', 'same_exposure')).toBe(RL.validDecision('dup', 'same_exposure'));
    expect(T.validDecision('dup', 'different_photo')).toBe(RL.validDecision('dup', 'different_photo'));
  });
  it('milestones, percent, session text and why preferences', () => {
    for (const [b, a, t] of [[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 4, 4], [3, 3, 4], [0, 0, 0]]) expect(T.milestone(b, a, t)).toBe(AL.milestone(b, a, t));
    let s = T.newSession(1000), c = AL.newSession(1000);
    s = T.sessionAdd(s, 'pair', 'skip'); c = AL.sessionAdd(c, 'pair', 'skip');
    s = T.sessionAdd(s, 'dup', 'same_exposure'); c = AL.sessionAdd(c, 'dup', 'same_exposure');
    s = T.sessionUndo(s, 'pair', 'skip'); c = AL.sessionUndo(c, 'pair', 'skip');
    expect(s).toEqual(c);
    expect(T.sessionText(s, 1000 + 180000)).toBe(AL.sessionText(c, 1000 + 180000));
    expect(T.whyHide(['pair'], 'dup')).toEqual(AL.whyHide(['pair'], 'dup'));
    expect(T.whyHide(['zzz', 'dup'], 'pair')).toEqual(AL.whyHide(['zzz', 'dup'], 'pair'));
    expect(T.whyHidden(['pair'], 'pair')).toBe(AL.whyHidden(['pair'], 'pair'));
  });
  it('picture fitting and zoom maths', () => {
    expect(T.fitInside(800, 300, 4 / 3)).toEqual(AL.fitInside(800, 300, 4 / 3));
    expect(T.bestGrid(5, 900, 400, 4 / 3, 8, 96)).toEqual(AL.bestGrid(5, 900, 400, 4 / 3, 8, 96));
    expect(T.bestGrid(40, 300, 200, 4 / 3, 8, 96)).toEqual(AL.bestGrid(40, 300, 200, 4 / 3, 8, 96));
    let v = T.fitView(), w = AL.fitView();
    v = T.zoomAt(v, 3, 100, 50, 400, 300); w = AL.zoomAt(w, 3, 100, 50, 400, 300);
    expect(v).toEqual(w);
    expect(T.panBy(v, -500, 20, 400, 300)).toEqual(AL.panBy(w, -500, 20, 400, 300));
    expect(T.pinch(v, 100, 150, 200, 150, 400, 300)).toEqual(AL.pinch(w, 100, 150, 200, 150, 400, 300));
    expect(T.wheelFactor(120)).toBe(AL.wheelFactor(120));
  });
});
