import {describe, expect, it, vi} from 'vitest';
import {AnnotateController} from './annotateController';
import type {AnnotateApi} from '../api/endpoints';
import type {Entry} from './annotateCore';
import {ApiError} from '../api/client';

interface Calls { image: [string, string | undefined][]; save: [string, Record<string, unknown>][]; unlock: string[] }

function fake(entries: Entry[], over: Partial<AnnotateApi> = {}) {
  const calls: Calls = {image: [], save: [], unlock: []};
  const stamp = {n: 0};
  const api: AnnotateApi = {
    images: async () => ({package_id: 'p', set: 'pilot', images: entries.map(e => ({...e})), sets: [{name: 'pilot', total: entries.length}], policy: {line: 'rules'}}),
    image: async (id, mode) => {
      calls.image.push([id, mode]);
      const e = entries.find(x => x.id === id)!;
      return {mode, unlocked: !e.blind || e.unlocked, image: {w: 1000, h: 800, dw: 500, dh: 400, scale: 0.5,
        faces: mode === 'assisted' ? [{id: id + '_0', box: [100, 100, 80, 90], score: 0.9}] : [],
        suggestions: mode === 'assisted' ? {[id + '_0']: {candidates: [{key: 'k', name: 'Ada', crop: 'c'}], filename: null, caption_name: '', caption: null}} : {}}, record: null};
    },
    save: async (id, body) => { calls.save.push([id, body]); stamp.n++; return {record: {image_decision: String(body.image_decision), skip_reason: String(body.skip_reason), updated_at: 'T' + stamp.n, faces: body.faces as unknown[]}}; },
    unlock: async id => { calls.unlock.push(id); const e = entries.find(x => x.id === id)!; e.unlocked = true; return {unlocked: true, created: true}; },
    ...over,
  };
  return {api, calls};
}
const E = (id: string, blind: boolean, unlocked = false): Entry => ({id, blind, unlocked, blind_status: null, assisted_status: null});
const mk = (api: AnnotateApi) => new AnnotateController({api, userId: 7, username: 'rev', storage: null});
const tick = () => new Promise(r => setTimeout(r, 0));
const settle = async (c: AnnotateController) => { for (let i = 0; i < 30 && (c.SQ.status().pending || c.dirty); i++) { c.flushDirty(); await new Promise(r => setTimeout(r, 5)); } };

async function open(entries: Entry[], over: Partial<AnnotateApi> = {}, want?: string) {
  const f = fake(entries, over), c = mk(f.api);
  c.setSize(600, 400);
  await c.init('pilot', want);
  await tick(); await tick();
  return {...f, c};
}

describe('Face labelling controller: the blind rules', () => {
  it('a blind image is opened in the blind pass only; the assisted pass (boxes, suggestions) is never requested before the unlock, not even by the prefetch', async () => {
    const {c, calls} = await open([E('b1', true), E('b2', true), E('p1', false)]);
    expect(c.curMode).toBe('blind');
    expect(c.meta!.faces).toEqual([]);
    expect(c.suggestions).toEqual({});
    expect(calls.image.every(([, mode]) => mode === 'blind' || mode === 'assisted')).toBe(true);
    expect(calls.image.filter(([id, m]) => m === 'assisted' && (id === 'b1' || id === 'b2'))).toEqual([]);
    expect(c.curImg.faces).toEqual([]);                  // nothing to accept or reject: model boxes do not exist here
  });
  it('an ordinary image is shown with the computer boxes and its suggestions', async () => {
    const {c} = await open([E('p1', false)]);
    expect(c.curMode).toBe('assisted');
    expect(c.curImg.faces.map(f => f.face_id)).toEqual(['p1_0']);
    expect(c.suggestFor(c.curImg.faces[0])!.candidates[0].name).toBe('Ada');
  });
  it('the unlock needs a finished blind pass, saves it first, freezes it, and only then fetches the assisted pass', async () => {
    const {c, calls} = await open([E('b1', true)]);
    expect(c.canUnlock).toBe(false);
    c.decide('done');
    expect(c.canUnlock).toBe(true);
    expect(await c.unlock()).toBe(true);
    expect(calls.save.length).toBe(1);                     // saved before the unlock
    expect(calls.save[0][1]).toMatchObject({mode: 'blind', image_decision: 'done'});
    expect(calls.unlock).toEqual(['b1']);
    await tick(); await tick();
    expect(c.curMode).toBe('assisted');
    expect(calls.image.filter(([, m]) => m === 'assisted').length).toBe(1);
    // the frozen blind pass is read only
    c.togglePass(); await tick();
    expect(c.curMode).toBe('blind');
    expect(c.readOnly).toBe(true);
    expect(c.blocked).toBe(true);
    c.decide(''); c.pointerDown({x: 10, y: 10});
    expect(c.curImg.decision).toBe('done');
    expect(c.drag).toBeNull();
  });
  it('the unlock is refused while the save has not gone through', async () => {
    let fail = true;
    const {c, calls} = await open([E('b1', true)], {save: async () => { if (fail) throw new ApiError(0, 'network', 'Cannot reach the server.'); return {record: {image_decision: 'done', skip_reason: '', updated_at: 'T', faces: []}}; }});
    c.decide('done');
    vi.useFakeTimers();
    try {
      const p = c.unlock();
      await vi.advanceTimersByTimeAsync(16000);
      expect(await p).toBe(false);
    } finally { vi.useRealTimers(); }
    expect(calls.unlock).toEqual([]);
    fail = false;
  });
});

describe('Face labelling controller: drawing, editing, undo and finishing', () => {
  it('draws a box (pointer events), moves it, resizes it, undoes each step, and finishes the image', async () => {
    const {c, calls} = await open([E('b1', true)]);
    const vp = c.params();
    const scr = (x: number, y: number) => ({x: x * vp.s + vp.pan.x, y: y * vp.s + vp.pan.y});
    c.pointerDown(scr(100, 100)); c.pointerMove(scr(200, 220)); c.pointerUp();
    expect(c.curImg.faces).toHaveLength(1);
    expect(c.curImg.faces[0]).toMatchObject({source: 'manual', status: 'accepted', x: 100, y: 100, w: 100, h: 120});
    expect(c.sel).toBe(0);
    // move: press inside the box and drag by (50, 30) original px
    c.pointerDown(scr(150, 160)); c.pointerMove(scr(200, 190)); c.pointerUp();
    expect(c.curImg.faces[0]).toMatchObject({x: 150, y: 130, w: 100, h: 120});
    // resize: grab the south-east handle at the box corner
    const f = c.curImg.faces[0];
    c.pointerDown(scr(f.x + f.w, f.y + f.h)); expect(c.drag!.kind).toBe('resize');
    c.pointerMove(scr(f.x + f.w + 40, f.y + f.h + 20)); c.pointerUp();
    expect(c.curImg.faces[0]).toMatchObject({x: 150, y: 130, w: 140, h: 140});
    // name, certainty, evidence (one undo step per field)
    c.fieldEdit('name', {name: 'Ada', cert: '', evid: ''}); c.fieldEdit('name', {name: 'Ada L', cert: '', evid: ''}); c.fieldBlur();
    c.fieldEdit('cert', {name: 'Ada L', cert: 'certain', evid: ''});
    expect(c.curImg.faces[0]).toMatchObject({person_name: 'Ada L', certainty: 'certain'});
    c.undoLast(); expect(c.curImg.faces[0].certainty).toBe('');
    c.undoLast(); expect(c.curImg.faces[0].person_name).toBe('');
    c.undoLast(); expect(c.curImg.faces[0]).toMatchObject({w: 100, h: 120});    // the resize
    c.undoLast(); expect(c.curImg.faces[0]).toMatchObject({x: 100, y: 100});    // the move
    c.undoLast(); expect(c.curImg.faces).toHaveLength(0);                       // the drawing
    c.undoLast(); expect(c.toast!.text).toBe('Nothing to undo');
    // draw again, finish
    c.pointerDown(scr(10, 10)); c.pointerMove(scr(60, 70)); c.pointerUp();
    c.decide('done');
    expect(c.curImg.decision).toBe('done');
    await settle(c);
    const last = calls.save[calls.save.length - 1][1];
    expect(last).toMatchObject({mode: 'blind', image_decision: 'done', skip_reason: ''});
    expect((last.faces as unknown[]).length).toBe(1);
    expect(last).not.toHaveProperty('_base');
    expect(c.saveInfo.cls).toBe('saved');
  });
  it('too small a box is not kept and says so; a click without a drag draws nothing', async () => {
    const {c} = await open([E('b1', true)]);
    const vp = c.params(), scr = (x: number, y: number) => ({x: x * vp.s + vp.pan.x, y: y * vp.s + vp.pan.y});
    c.pointerDown(scr(100, 100)); c.pointerUp();
    expect(c.curImg.faces).toHaveLength(0);
    c.zoomBy(10);   // zoomed in, a drag of a few screen pixels is under 2 original pixels
    const z = c.params(), p0 = {x: 300, y: 200};
    c.pointerDown(p0); c.pointerMove({x: p0.x + 4, y: p0.y + 4}); c.pointerUp();
    expect(z.s).toBeGreaterThan(3);
    expect(c.curImg.faces).toHaveLength(0);
    expect(c.toast!.text).toMatch(/too small/);
  });
  it('a second finger cancels a half-drawn or half-moved box', async () => {
    const {c} = await open([E('b1', true)]);
    const vp = c.params(), scr = (x: number, y: number) => ({x: x * vp.s + vp.pan.x, y: y * vp.s + vp.pan.y});
    c.pointerDown(scr(100, 100)); c.pointerMove(scr(300, 300)); c.cancelDrag(); c.pointerUp();
    expect(c.curImg.faces).toHaveLength(0);
    // a pinch that starts on empty picture keeps the box that was selected
    c.pointerDown(scr(100, 100)); c.pointerMove(scr(200, 200)); c.pointerUp();
    expect(c.sel).toBe(0);
    c.pointerDown(scr(600, 500)); expect(c.sel).toBeNull(); c.cancelDrag();
    expect(c.sel).toBe(0);
    c.undoLast();
    c.pointerDown(scr(100, 100)); c.pointerMove(scr(200, 200)); c.pointerUp();
    const before = {...c.curImg.faces[0]}, depth = c.H.blind.stack.length;
    c.pointerDown(scr(150, 150)); c.pointerMove(scr(250, 250)); c.cancelDrag();
    expect(c.curImg.faces[0]).toMatchObject({x: before.x, y: before.y});
    expect(c.H.blind.stack.length).toBe(depth);
  });
  it('manual boxes are deleted with two taps and the model box needs Reject, not Delete', async () => {
    const {c} = await open([E('p1', false)]);
    c.select(0);
    expect(c.deleteSel()).toBe('none');
    const vp = c.params(), scr = (x: number, y: number) => ({x: x * vp.s + vp.pan.x, y: y * vp.s + vp.pan.y});
    c.pointerDown(scr(400, 400)); c.pointerMove(scr(480, 480)); c.pointerUp();
    expect(c.curImg.faces).toHaveLength(2);
    expect(c.deleteSel()).toBe('armed'); expect(c.curImg.faces).toHaveLength(2);
    expect(c.deleteSel()).toBe('deleted'); expect(c.curImg.faces).toHaveLength(1);
    c.undoLast(); expect(c.curImg.faces).toHaveLength(2);
  });
  it('done is refused while computer boxes are pending; accept / reject / cannot tell then allow it; skip keeps its reason', async () => {
    const {c} = await open([E('p1', false)]);
    c.decide('done');
    expect(c.curImg.decision).toBe('');
    expect(c.toast!.text).toMatch(/pending model boxes/);
    c.select(0); c.setStatus('unassessable'); c.setStatus('accepted'); c.setStatus('rejected');
    expect(c.curImg.faces[0].status).toBe('rejected');
    c.decide('skip', 'no-faces-visible');
    expect(c.curImg).toMatchObject({decision: 'skip', skip_reason: 'no-faces-visible'});
    c.setSkipReason('hard'); expect(c.curImg.skip_reason).toBe('hard');
    c.decide(''); expect(c.curImg).toMatchObject({decision: '', skip_reason: ''});
  });
  it('the suggestions: Yes sets the name, Not them keeps a typed name, Someone else types one; none of it is offered in the blind pass', async () => {
    const {c} = await open([E('p1', false)]);
    c.select(0);
    c.answer({type: 'candidate', key: 'k'});
    expect(c.curImg.faces[0]).toMatchObject({person_name: 'Ada', sg: {action: 'accepted', accepted_source: 'looks_like'}});
    c.answer({type: 'notthem'});
    expect(c.curImg.faces[0].person_name).toBe('');
    c.fieldEdit('name', {name: 'Typed Name', cert: '', evid: ''});
    expect(c.curImg.faces[0].sg).toMatchObject({action: 'typed', typed_name: 'Typed Name'});
    c.answer({type: 'skip'});
    expect(c.curImg.faces[0].person_name).toBe('Typed Name');
    const b = await open([E('b1', true)]);
    b.c.pointerDown({x: 100, y: 100}); b.c.pointerMove({x: 200, y: 200}); b.c.pointerUp();
    expect(b.c.suggestFor(b.c.curImg.faces[0])).toBeNull();
    b.c.answer({type: 'candidate', key: 'k'});
    expect(b.c.curImg.faces[0].person_name).toBe('');
  });
});

describe('Face labelling controller: saving, conflicts, filters', () => {
  it('a 409 shows both versions; keeping mine re-sends against the saved version, using theirs replaces the local one', async () => {
    let n = 0;
    const theirs = {image_decision: 'skip', skip_reason: 'hard', updated_at: 'TX', faces: []};
    const log: [string, Record<string, unknown>][] = [];
    const {c} = await open([E('b1', true)], {save: async (id: string, body: Record<string, unknown>) => {
      log.push([id, body]); n++;
      if (n === 1) throw new ApiError(409, 'conflict', 'conflict', {detail: {error: {code: 'conflict'}, current: theirs}});
      return {record: {image_decision: String(body.image_decision), skip_reason: '', updated_at: 'T9', faces: body.faces as unknown[]}};
    }});
    const calls2 = {save: log};
    c.decide('done');
    await settle(c);
    expect(c.conflict).not.toBeNull();
    expect(c.blocked).toBe(true);
    expect(c.saveInfo.text).toMatch(/saved elsewhere/);
    c.resolveConflict(false);
    await settle(c);
    expect(calls2.save[calls2.save.length - 1][1]).toMatchObject({base_updated_at: 'TX', image_decision: 'done'});
    expect(c.conflict).toBeNull();
    // and the other choice
    n = 0;
    c.decide('');
    c.CONFLICTS['blind|b1'] = {theirs, mine: {}};
    c.resolveConflict(true);
    expect(c.curImg).toMatchObject({decision: 'skip', skip_reason: 'hard', updated_at: 'TX'});
  });
  it('a refused save is reported and Retry re-sends it', async () => {
    let refuse = true;
    const {c} = await open([E('b1', true)], {save: async () => { if (refuse) throw new ApiError(422, 'invalid_input', 'Not accepted.'); return {record: {image_decision: 'done', skip_reason: '', updated_at: 'T', faces: []}}; }});
    c.decide('done'); await settle(c);
    expect(c.saveInfo.failText).toMatch(/NOT SAVED/);
    refuse = false; c.retryFailed(); await settle(c);
    expect(c.status.failed).toEqual([]);
    expect(c.saveInfo.cls).toBe('saved');
  });
  it('filters, the started list and moving on keep what was drawn; work that was not saved is restored from this tab', async () => {
    const store: Record<string, string> = {};
    const storage = {getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; }, removeItem: (k: string) => { delete store[k]; }};
    const f = fake([E('p1', false), E('p2', false)], {save: async () => { throw new ApiError(0, 'network', 'down'); }});
    const c = new AnnotateController({api: f.api, userId: 7, username: 'rev', storage, onlineNow: () => true});
    c.setSize(600, 400); await c.init('pilot'); await tick(); await tick();
    c.select(0); c.setStatus('accepted');
    c.touch(0);
    expect(c.startedEntries.map(e => e.id)).toEqual(['p1']);
    c.go(1); await tick();
    expect(c.entry!.id).toBe('p2');
    expect(c.toast!.text).toMatch(/not marked done/);
    c.setFilter('started'); expect(c.order.map(e => e.id)).toEqual(['p1', 'p2'].filter(x => x === 'p1' || x === c.entry!.id));
    // a new tab for the same person gets the unsaved work back
    const c2 = new AnnotateController({api: fake([E('p1', false), E('p2', false)]).api, userId: 7, username: 'rev', storage});
    c2.setSize(600, 400); await c2.init('pilot', 'p1'); await tick(); await tick();
    expect(c2.restored).toBe(1);
    expect(c2.curImg.faces[0].status).toBe('accepted');
    const other = new AnnotateController({api: fake([E('p1', false)]).api, userId: 8, username: 'someone', storage});
    await other.init('pilot'); expect(other.restored).toBe(0);                 // never another person's work
  });
  it('work restored after a reload is sent against the record that is saved now (no conflict with itself)', async () => {
    const store: Record<string, string> = {};
    const storage = {getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; }, removeItem: (k: string) => { delete store[k]; }};
    store['museum-annotate-pending-v1'] = JSON.stringify({user: '7', items: [{key: 'blind|b1', op: 'put', task: 'blind', id: 'b1', body: {image_decision: 'done', skip_reason: '', faces: [], _base: 'OLD'}}]});
    const sent: Record<string, unknown>[] = [];
    const f = fake([E('b1', true)], {
      image: async () => ({mode: 'blind', unlocked: false, image: {w: 1000, h: 800, dw: 500, dh: 400, scale: 0.5, faces: []}, record: {image_decision: 'done', skip_reason: '', updated_at: 'NEW', faces: []}}),
      save: async (_id: string, body: Record<string, unknown>) => { sent.push(body); return {record: {image_decision: 'done', skip_reason: '', updated_at: 'NEWER', faces: []}}; },
    });
    const c = new AnnotateController({api: f.api, userId: 7, username: 'rev', storage});
    c.setSize(600, 400); await c.init('pilot'); await settle(c);
    expect(sent.length).toBe(1);
    expect(sent[0].base_updated_at).toBe('NEW');
    expect(c.conflict).toBeNull();
  });
  it('zoom and pan stay inside the picture', async () => {
    const {c} = await open([E('b1', true)]);
    c.zoomBy(1.5); c.zoomBy(1.5); expect(c.zoom).toBeCloseTo(2.25);
    c.panScreen(-5000, 5000); expect(c.vs!.cx).toBeGreaterThanOrEqual(0); expect(c.vs!.cy).toBeLessThanOrEqual(800);
    c.zoomReset(); expect(c.zoom).toBe(1);
  });
});
