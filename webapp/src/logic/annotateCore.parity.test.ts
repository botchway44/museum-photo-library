// The TypeScript Face labelling helpers must give exactly the classic annotatecore.js answers (frozen in src/test/oracle).
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as T from './annotateCore';
import type {Face} from './annmath';

const require = createRequire(import.meta.url);
const O = require(resolve(__dirname, '../test/oracle/annotatecore.cjs'));
const J = (v: unknown) => JSON.parse(JSON.stringify(v));

const rec: T.ServerRecord = {image_decision: 'skip', skip_reason: 'hard', updated_at: 'T1', faces: [
  {face_id: 'a_0', source: 'model', model_face_id: 'a_0', status: 'accepted', x: 1, y: 2, w: 3, h: 4, person_name: 'Ada', certainty: 'certain', evidence: 'caption', suggest: {action: 'accepted', accepted_key: 'k1', accepted_source: 'looks_like'}},
  {face_id: 'a_m1', source: 'manual', status: 'weird', x: 5, y: 6, w: 7, h: 8}]};
const entry: T.SuggestEntry = {candidates: [{key: 'k1', name: 'Ada Lovelace', crop: 'c1'}, {key: 'k2', name: 'Grace Hopper', crop: 'c2'}], filename: {key: 'f1', name: 'Ada File'}, caption_name: 'Capt Name', caption: {url: '/media/x', link: 'linked'}};

describe('annotateCore parity with the classic module', () => {
  it('record <-> image <-> body', () => {
    const a = T.recordToImage(rec), b = O.recordToImage(rec);
    expect(J(a)).toEqual(J(b));
    expect(T.imageToBody(a)).toEqual(O.imageToBody(b));
    expect(T.imageToBody(T.recordToImage({faces: []}))).toEqual(O.imageToBody(O.recordToImage({faces: []})));
  });
  it('which pass, read only, image meta', () => {
    for (const e of [{blind: false, unlocked: false}, {blind: true, unlocked: false}, {blind: true, unlocked: true}])
      for (const s of [false, true]) { expect(T.viewMode(e, s)).toBe(O.viewMode(e, s)); expect(T.readOnly(e, T.viewMode(e, s))).toBe(O.readOnly(e, O.viewMode(e, s))); }
    const detail = {image: {category: 'c', album: 'al', w: 100, h: 80, dw: 50, dh: 40, scale: 0.5, faces: [{id: 'f', box: [1, 2, 3, 4], score: 0.5}]}};
    for (const mode of ['blind', 'assisted'] as const) expect(J(T.metaFor({id: 'x'}, detail, mode))).toEqual(J(O.metaFor({id: 'x'}, detail, mode)));
    expect(J(T.metaFor({id: 'x', album: 'e', w: 9, h: 8}, null, 'assisted'))).toEqual(J(O.metaFor({id: 'x', album: 'e', w: 9, h: 8}, null, 'assisted')));
  });
  it('texts, progress and filters', () => {
    expect(T.describe(rec)).toEqual(O.describe(rec));
    expect(T.describe(null)).toEqual(O.describe(null));
    for (const sv of [{cls: 'saved', text: 'All answers saved'}, {cls: 'failed', text: 'x'}, {cls: 'retrying', text: 'y'}]) for (const c of [0, 2]) for (const d of [false, true]) expect(T.saveText(sv, c, d)).toEqual(O.saveText(sv, c, d));
    expect(T.failureText([{message: 'm'}, {message: 'n'}])).toBe(O.failureText([{message: 'm'}, {message: 'n'}]));
    expect(T.failureText([])).toBe(O.failureText([]));
    const entries = [{id: 'a', blind: true, unlocked: false}, {id: 'b', blind: true, unlocked: true}, {id: 'c', blind: false, unlocked: false}];
    const st = (id: string, mode: string) => (id === 'a' && mode === 'blind' ? 'done' : id === 'b' && mode === 'assisted' ? 'skip' : id === 'c' ? 'done' : '');
    const fc = (id: string) => (id === 'b' ? 2 : 0);
    const p = T.localProgress(entries as never, st as never, fc as never), q = O.localProgress(entries, st, fc);
    expect(p).toEqual(q);
    for (const set of ['pilot', 'groups']) expect(T.progressText(p, set)).toBe(O.progressText(q, set));
    for (const f of ['all', 'unannotated', 'done', 'skip', 'started']) for (const d of ['', 'done', 'skip']) for (const n of [0, 2]) expect(T.matchesFilter(d, f, n)).toBe(O.matchesFilter(d, f, n));
  });
  it('suggestions, captions and the answers to them follow the same script', () => {
    const sug = {m0: entry};
    const face = (): Face => J({face_id: 'a_0', source: 'model', model_face_id: 'm0', status: 'pending', x: 0, y: 0, w: 1, h: 1, person_name: 'Typed', certainty: '', evidence: '', reviewer: ''});
    expect(T.suggestEntry(sug, face())).toEqual(O.suggestEntry(sug, face()));
    expect(T.suggestEntry(sug, {...face(), source: 'manual'})).toBe(O.suggestEntry(sug, {...face(), source: 'manual'}));
    expect(T.hasSuggestions(entry)).toBe(O.hasSuggestions(entry));
    expect(T.hasCaption(entry)).toBe(O.hasCaption(entry));
    for (const link of ['linked', 'ambiguous', 'group']) for (const cn of ['', 'N']) {
      const e = {...entry, caption: {url: 'u', link}, caption_name: cn};
      expect(T.captionNote(e as never)).toEqual(O.captionNote(e));
    }
    const acts: T.Act[] = [{type: 'candidate', key: 'k2'}, {type: 'candidate', key: 'zz'}, {type: 'filename'}, {type: 'caption'}, {type: 'typed', name: '  Someone  '}, {type: 'typed', name: ' '},
      {type: 'notthem'}, {type: 'skip'}, {type: 'candidate', key: 'k1'}, {type: 'notthem'}];
    const a = face(), b = face(), la: unknown[] = [], lb: unknown[] = [];
    for (const act of acts) { la.push(T.answerSuggestion(a, entry, act), J(a)); lb.push(O.answerSuggestion(b, entry, act), J(b)); la.push(T.describeAnswer(entry, a.sg), T.nameOfAnswer(entry, a.sg)); lb.push(O.describeAnswer(entry, b.sg), O.nameOfAnswer(entry, b.sg)); }
    expect(la).toEqual(lb);
    for (const v of ['', 'New Name', '  ']) { la.length = 0; lb.length = 0; la.push(T.nameFieldEdited(a, entry, v), J(a)); lb.push(O.nameFieldEdited(b, entry, v), J(b)); expect(la).toEqual(lb); }
    expect(T.answerSuggestion(face(), null, {type: 'skip'})).toBe(false);
  });
});
