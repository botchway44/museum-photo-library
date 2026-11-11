/**
 * The working state of Face labelling, outside React (so it can be tested with a fake server): the images of the set, the person's own record per image
 * and pass, undo history, save queue, conflict handling, the unlock step. A faithful port of the classic annotate.js without the DOM. React reads it
 * through `subscribe`/`version` and calls its methods; every change goes through the same maths as the offline tool (annmath.ts).
 *
 * Independence rules kept here (the server enforces them too):
 *  - a blind-subset image is shown in the BLIND pass (no model boxes, no suggestions) until the person finished it AND unlocked it; only then is the
 *    assisted pass fetched; the assisted record of a locked image is never requested (not even prefetched);
 *  - after the unlock the blind pass is frozen (read only);
 *  - the "looks like" suggestions exist only in the assisted pass.
 */
import type {AnnotateApi} from '../api/endpoints';
import * as M from './annmath';
import * as AC from './annotateCore';
import {createSaveQueue, saveView, type QueueStatus, type SaveQueue} from './saveQueue';

export const PENDING_KEY = 'museum-annotate-pending-v1';
export const DEBOUNCE_MS = 500;
export type Mode = AC.Mode;
export interface Conflict { theirs: (AC.ServerRecord & {updated_at: string}) | null; mine: Record<string, unknown> }
export interface Toast { text: string; ms: number; n: number }

export interface Drag {
  kind: 'new' | 'move' | 'resize' | 'pan';
  handle?: string; start?: M.Pt; startScreen?: M.Pt; last?: M.Pt; box?: M.Box; far?: boolean;
  orig?: M.Box; moved?: boolean; undone?: boolean;
  /** The selected box before this press, given back when a second finger turns the press into a pinch. */
  prevSel?: number | null;
}

export interface Options {
  api: AnnotateApi;
  userId: number | string;
  username: string;
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null;
  now?: () => number;
  setTimeout?: typeof setTimeout;
  clearTimeout?: typeof clearTimeout;
  onlineNow?: () => boolean;
}

export class AnnotateController {
  api: AnnotateApi;
  username: string;
  SQ: SaveQueue;
  ready = false;
  loadError = '';
  restored = 0;
  version = 0;
  entries: AC.Entry[] = [];
  byId: Record<string, AC.Entry> = {};
  set = 'pilot';
  sets: {name: string; total: number}[] = [];
  policy: {sha256?: string; line?: string} = {};
  S: Record<Mode, M.State> = {blind: M.newState(), assisted: M.newState()};
  H: Record<Mode, M.History> = {blind: M.newHistory(), assisted: M.newHistory()};
  META: Record<string, M.Meta> = {};
  SUG: Record<string, Record<string, AC.SuggestEntry>> = {};
  LOADED: Record<string, boolean> = {};
  private LOADING: Record<string, Promise<void>> = {};
  BASES: Record<string, string> = {};
  CONFLICTS: Record<string, Conflict> = {};
  private DIRTY: Record<string, unknown> = {};
  SHOW_BLIND: Record<string, boolean> = {};
  order: AC.Entry[] = [];
  cur = 0;
  sel: number | null = null;
  hoverI: number | null = null;
  filter = 'all';
  drag: Drag | null = null;
  vs: M.View | null = null;
  vsId: string | null = null;
  cw = 0;
  ch = 0;
  handMode = false;
  touchOpts: M.Touch | undefined;
  toast: Toast | null = null;
  status: QueueStatus;
  private fieldUndoKey: string | null = null;
  private pendingDelete: {key: string; t: number} | null = null;
  private subs = new Set<() => void>();
  private nowFn: () => number;
  private st: typeof setTimeout;
  private ct: typeof clearTimeout;
  private online: () => boolean;
  private toastN = 0;

  constructor(o: Options) {
    this.api = o.api;
    this.username = o.username;
    this.nowFn = o.now ?? (() => Date.now());
    this.st = o.setTimeout ?? ((fn: () => void, ms?: number) => setTimeout(fn, ms)) as typeof setTimeout;
    this.ct = o.clearTimeout ?? ((h => clearTimeout(h)) as typeof clearTimeout);
    this.online = o.onlineNow ?? (() => typeof navigator === 'undefined' || navigator.onLine !== false);
    this.SQ = createSaveQueue({
      api: {putDecision: (mode, id, body) => this.sendSave(mode as Mode, id, body), deleteDecision: () => Promise.resolve(), },
      userId: o.userId, storeKey: PENDING_KEY, storage: o.storage, onChange: st => { this.status = st; this.emit(); },
      setTimeout: (fn, ms) => this.st(fn, ms), clearTimeout: h => this.ct(h as ReturnType<typeof setTimeout>), now: o.now,
    });
    this.status = this.SQ.status();
  }

  // ------------------------------------------------------------ subscription
  subscribe = (cb: () => void) => { this.subs.add(cb); return () => { this.subs.delete(cb); }; };
  getVersion = () => this.version;
  emit() { this.version++; this.subs.forEach(f => f()); }
  say(text: string, ms = 1800) { this.toast = {text, ms, n: ++this.toastN}; this.emit(); }

  // ------------------------------------------------------------ entries, modes
  get entry(): AC.Entry | null { return this.order[this.cur] || null; }
  modeOf(e: AC.Entry): Mode { return AC.viewMode(e, !!this.SHOW_BLIND[e.id]); }
  /** The pass that counts for lists and filters. */
  activeMode(e: AC.Entry): Mode { return e.blind && !e.unlocked ? 'blind' : 'assisted'; }
  keyOf(id: string, mode: Mode) { return mode + '|' + id; }
  get curMode(): Mode { const e = this.entry; return e ? this.modeOf(e) : 'assisted'; }
  get curKey(): string | null { const e = this.entry; return e ? this.keyOf(e.id, this.modeOf(e)) : null; }
  get meta(): M.Meta | null { const k = this.curKey; return k ? this.META[k] || null : null; }
  get loaded(): boolean { const k = this.curKey; return !!k && !!this.LOADED[k] && !!this.META[k]; }
  get curImg(): M.ImageRec { return M.getImage(this.S[this.curMode], this.meta!); }
  decisionOf = (id: string, mode: Mode): string => {
    const im = this.S[mode].images[id];
    if (im) return im.decision || '';
    const e = this.byId[id], st = e && (mode === 'blind' ? e.blind_status : e.assisted_status);
    return st ? st.decision : '';
  };
  /** Boxes that carry work: manual boxes and model boxes the person answered (a saved record counts by its face count). */
  facesOf = (id: string, mode: Mode): number => {
    const im = this.S[mode].images[id];
    if (im) return im.faces.filter(f => f.source === 'manual' || f.status !== 'pending').length;
    const e = this.byId[id], st = e && (mode === 'blind' ? e.blind_status : e.assisted_status);
    return st ? st.n_faces || 0 : 0;
  };
  get readOnly(): boolean { const e = this.entry; return !!e && AC.readOnly(e, this.curMode); }
  get blocked(): boolean {
    const e = this.entry;
    if (!e || !this.meta || !this.loaded) return true;
    return AC.readOnly(e, this.curMode) || !!this.CONFLICTS[this.curKey!];
  }
  private opts(): M.Opts { return {history: this.H[this.curMode], now: '', reviewer: this.username}; }   // the server stamps updated_at, not the browser
  get suggestions(): Record<string, AC.SuggestEntry> { const k = this.curKey; return k ? this.SUG[k] || {} : {}; }
  suggestFor(f: M.Face | null | undefined): AC.SuggestEntry | null { return this.curMode === 'assisted' ? AC.suggestEntry(this.suggestions, f) : null; }
  get progress(): AC.Progress { return AC.localProgress(this.entries, this.decisionOf, this.facesOf); }
  get startedEntries(): AC.Entry[] { return this.entries.filter(e => AC.isStarted(this.decisionOf(e.id, this.activeMode(e)), this.facesOf(e.id, this.activeMode(e)))); }

  rebuildOrder(keepId: string | null) {
    this.order = this.entries.filter(e => AC.matchesFilter(this.decisionOf(e.id, this.activeMode(e)), this.filter, this.facesOf(e.id, this.activeMode(e))) || e.id === keepId);
    this.cur = Math.max(0, this.order.findIndex(e => e.id === keepId));
  }

  // ------------------------------------------------------------ start
  async init(set: string, wantImage?: string | null) {
    this.set = set === 'groups' ? 'groups' : 'pilot';
    this.restored = this.SQ.restore();
    try {
      const j = await this.api.images(this.set);
      this.entries = j.images || [];
      this.entries.forEach(e => { this.byId[e.id] = e; });
      this.sets = j.sets || [];
      this.policy = j.policy || {};
      this.ready = true;
      this.order = this.entries.slice(); this.cur = 0;
      const first = this.entries.findIndex(e => !this.decisionOf(e.id, this.activeMode(e)));
      if (first > 0) this.cur = first;
      if (wantImage) { const hi = this.entries.findIndex(e => e.id === wantImage); if (hi >= 0) this.cur = hi; }
      this.filter = 'all';
      this.showCurrent();
      if (this.restored) this.say('Restored ' + this.restored + ' unsaved change' + (this.restored === 1 ? '' : 's') + '; saving them now.', 3500);
    } catch (e) {
      const err = e as {status?: number; message?: string};
      if (err && err.status === 401) return;
      this.loadError = err && err.status === 404 ? 'This package has no face-labelling task.' : 'Could not load the face-labelling task: ' + (err && err.message ? err.message : 'unknown error');
      this.emit();
    }
  }

  private applyPending(k: string) {
    this.SQ.pending().forEach(p => {
      if (p.key !== k || !p.body) return;
      const parts = k.split('|');
      this.S[parts[0] as Mode].images[parts[1]] = AC.recordToImage({image_decision: p.body.image_decision as string, skip_reason: p.body.skip_reason as string, faces: p.body.faces as AC.ServerFace[]});
    });
  }
  ensure(id: string, mode: Mode): Promise<void> {
    const k = this.keyOf(id, mode);
    if (this.LOADED[k]) return Promise.resolve();
    const inflight = this.LOADING[k];
    if (inflight) return inflight;
    const e = this.byId[id];
    this.LOADING[k] = this.api.image(id, mode).then(d => {
      this.META[k] = AC.metaFor(e, d, mode);
      this.SUG[k] = mode === 'assisted' && d.image && d.image.suggestions ? d.image.suggestions : {};
      if (d.record) { this.S[mode].images[id] = AC.recordToImage(d.record); this.BASES[k] = d.record.updated_at; } else if (!Object.prototype.hasOwnProperty.call(this.BASES, k)) this.BASES[k] = '';
      e.unlocked = !!d.unlocked;
      this.applyPending(k);
      this.LOADED[k] = true; delete this.LOADING[k];
    }, err => { delete this.LOADING[k]; throw err; });
    return this.LOADING[k];
  }
  showCurrent() {
    const e = this.entry;
    if (!e) { this.emit(); return; }
    const mode = this.modeOf(e);
    this.ensure(e.id, mode).then(() => { if (this.entry && this.entry.id === e.id) this.emit(); this.prefetch(); }, (err: {status?: number; message?: string}) => {
      if (err && err.status === 401) return;
      this.say('Could not load this image: ' + (err && err.message ? err.message : 'error'), 4000);
      this.loadFailed = e.id; this.emit();
    });
    this.loadFailed = null;
    this.emit();
  }
  loadFailed: string | null = null;
  /** Warm the next image, in the pass it will be shown in (a blind image that is not unlocked is only ever warmed in the blind pass). */
  private prefetch() {
    const n = this.order[this.cur + 1];
    if (n) this.ensure(n.id, this.modeOf(n)).catch(() => { /* loaded when reached */ });
  }

  // ------------------------------------------------------------ saving
  flushDirty() { Object.keys(this.DIRTY).forEach(k => this.enqueueNow(k)); }
  private enqueueNow(k: string) {
    if (this.DIRTY[k]) { this.ct(this.DIRTY[k] as ReturnType<typeof setTimeout>); delete this.DIRTY[k]; }
    const [mode, id] = k.split('|') as [Mode, string];
    if (!this.META[k]) return;
    const body: Record<string, unknown> = AC.imageToBody(M.getImage(this.S[mode], this.META[k]));
    body._base = Object.prototype.hasOwnProperty.call(this.BASES, k) ? this.BASES[k] : '';
    this.SQ.enqueue({op: 'put', task: mode, id, body});
    this.status = this.SQ.status();
  }
  touch(delayMs?: number) {
    const k = this.curKey;
    if (!k) return;
    if (delayMs) {
      if (this.DIRTY[k]) this.ct(this.DIRTY[k] as ReturnType<typeof setTimeout>);
      this.DIRTY[k] = this.st(() => this.enqueueNow(k), delayMs);
      this.emit();
    } else { this.enqueueNow(k); this.emit(); }
  }
  /** The queue's sender: base_updated_at is read at SEND time (several edits of one image coalesce into one request). */
  private async sendSave(mode: Mode, id: string, body: Record<string, unknown>): Promise<unknown> {
    const k = this.keyOf(id, mode);
    // work restored from an earlier visit is sent as soon as the page starts: load the saved record first, so the check runs against what is saved NOW
    // (otherwise a save that had reached the server just before the tab closed would come back as a conflict with itself)
    if (!Object.prototype.hasOwnProperty.call(this.BASES, k) && this.byId[id]) { try { await this.ensure(id, mode); } catch { /* falls back to the base that was saved with the change */ } }
    const base = Object.prototype.hasOwnProperty.call(this.BASES, k) ? this.BASES[k] : (body._base === undefined ? '' : String(body._base));
    const b: Record<string, unknown> = {};
    Object.keys(body).forEach(x => { if (x !== '_base') b[x] = body[x]; });
    b.mode = mode; b.base_updated_at = base || '';
    try {
      const res = await this.api.save(id, b);
      this.BASES[k] = res.record.updated_at;
      const e = this.byId[id];
      if (e) {
        const st = {decision: res.record.image_decision || '', skip_reason: res.record.skip_reason, updated_at: res.record.updated_at, n_faces: res.record.faces.length};
        if (mode === 'blind') e.blind_status = st; else e.assisted_status = st;
      }
      return res;
    } catch (err) {
      const x = err as {status?: number; code?: string; detail?: {current?: Conflict['theirs']}};
      if (x && x.status === 409 && x.code === 'conflict') {
        this.CONFLICTS[k] = {theirs: x.detail && x.detail.current ? x.detail.current : null, mine: body};
        this.status = this.SQ.status(); this.emit();
        return null;   // handled: the person chooses a version; the queue need not retry
      }
      throw err;
    }
  }
  get dirty(): boolean { return Object.keys(this.DIRTY).length > 0; }
  /** Header text for the save indicator, plus whether the offline / session / failure bars show. */
  get saveInfo() {
    const st = this.status, n = Object.keys(this.CONFLICTS).length, onl = this.online();
    const v = AC.saveText(saveView(st, onl, this.nowFn()), n, this.dirty);
    const failure = AC.failureText(st.failed);
    return {text: v.text, cls: v.cls, offline: !onl || (st.state === 'retrying' && st.netdown), paused: st.state === 'paused',
      failText: failure || (st.state === 'retrying' ? 'NOT SAVED YET: ' + st.pending + ' change(s) waiting for the server. Trying again automatically; press Retry to try now. ' + (st.lastError || '') : ''),
      pending: st.pending, conflicts: n};
  }
  setOnline(v: boolean) { this.SQ.setOnline(v); this.status = this.SQ.status(); this.emit(); }
  /** Re-send every image the server refused (the queue forgot a refused answer, so it is rebuilt from the current local state). */
  retryFailed() {
    this.SQ.status().failed.forEach(f => { if (this.META[f.key]) this.enqueueNow(f.key); });
    this.SQ.clearFailed(); this.SQ.flush(); this.status = this.SQ.status();
    this.say('Retrying...');
  }
  saveNow() {
    this.flushDirty(); this.SQ.flush();
    this.say(this.SQ.status().pending ? 'Saving...' : 'All saved');
  }
  /** Wait until nothing for key k is queued, in flight or debounced (used before the unlock). */
  private whenSaved(k: string, giveUp = 15000): Promise<boolean> {
    const t0 = this.nowFn();
    return new Promise(res => {
      const poll = () => {
        const pending = this.SQ.pendingKeys().indexOf(k) >= 0 || this.DIRTY[k];
        if (!pending) { res(true); return; }
        if (this.nowFn() - t0 > giveUp) { res(false); return; }
        this.st(poll, 100);
      };
      poll();
    });
  }
  resume() { this.SQ.resume(); }
  get hasUnsaved(): boolean { const s = this.SQ.status(); return !!(s.pending || s.failed.length || Object.keys(this.CONFLICTS).length || this.dirty); }

  // ------------------------------------------------------------ view
  params() {
    const m = this.meta!;
    if (!this.vs || this.vsId !== m.id) { this.vs = M.newView(m); this.vsId = m.id; }
    return M.viewParams(m, this.vs, this.cw, this.ch);
  }
  setSize(w: number, h: number) { if (w !== this.cw || h !== this.ch) { this.cw = w; this.ch = h; this.emit(); } }
  zoomBy(factor: number, pt?: M.Pt) {
    const m = this.meta; if (!m) return;
    this.params();
    this.vs = M.zoomAt(m, this.vs!, factor, pt || {x: this.cw / 2, y: this.ch / 2}, this.cw, this.ch);
    this.emit();
  }
  panScreen(dx: number, dy: number) { const m = this.meta; if (!m) return; this.params(); this.vs = M.panBy(m, this.vs!, dx, dy, this.cw, this.ch); this.emit(); }
  zoomReset() { const m = this.meta; if (!m) return; this.vs = M.newView(m); this.vsId = m.id; this.emit(); }
  get zoom(): number { return this.vs && this.vsId === this.meta?.id ? this.vs.zoom : 1; }

  // ------------------------------------------------------------ actions
  private result(r: M.Result): boolean {
    if (!r.ok) { this.say(r.msg, 2600); return false; }
    this.touch(); return true;
  }
  setStatus(st: string) {
    if (this.sel === null || this.blocked) return;
    this.result(M.setFaceStatus(this.S[this.curMode], this.meta!, this.sel, st, this.opts()));
  }
  decide(d: '' | 'done' | 'skip', reason = '') {
    if (this.blocked) return;
    const o = this.opts(); o.reason = reason;
    if (this.result(M.setDecision(this.S[this.curMode], this.meta!, d, o)) && d === 'skip' && !this.curImg.skip_reason) {
      this.say('Skipped. Choose a reason so the team knows why.', 3500);
    }
  }
  setSkipReason(reason: string) {
    if (!this.blocked && this.curImg.decision === 'skip') this.result(M.setSkipReason(this.S[this.curMode], this.meta!, reason, this.opts()));
  }
  /** Manual boxes only; the first call arms the delete, the second one within 3 seconds deletes. Returns what happened. */
  deleteSel(): 'armed' | 'deleted' | 'none' {
    if (this.sel === null || this.blocked) return 'none';
    const f = this.curImg.faces[this.sel];
    if (!f) return 'none';
    if (f.source !== 'manual') { this.say('Model boxes cannot be deleted: reject them'); return 'none'; }
    const key = this.meta!.id + '|' + f.face_id;
    if (this.pendingDelete && this.pendingDelete.key === key && this.nowFn() - this.pendingDelete.t < 3000) {
      this.pendingDelete = null;
      if (this.result(M.deleteManual(this.S[this.curMode], this.meta!, this.sel, this.opts()))) { this.sel = null; this.say('Deleted. Undo brings it back.'); return 'deleted'; }
      return 'none';
    }
    this.pendingDelete = {key, t: this.nowFn()};
    this.say('Tap Delete again within 3 seconds to remove this box (Undo brings it back)', 3200);
    return 'armed';
  }
  get deleteArmed(): boolean { return !!this.pendingDelete && this.nowFn() - this.pendingDelete.t < 3000; }
  resetSel() { if (this.sel === null || this.blocked) return; this.result(M.resetBox(this.S[this.curMode], this.meta!, this.sel, this.opts())); }
  undoLast() {
    if (this.blocked) return;
    const mode = this.curMode, id = M.undo(this.H[mode], this.S[mode]);
    if (id === null) { this.say('Nothing to undo'); return; }
    const k = this.keyOf(id, mode), e = this.byId[id];
    if (!e) return;
    if (this.entry && e.id !== this.entry.id) this.rebuildOrder(id);
    this.sel = null;
    if (this.META[k]) { M.getImage(this.S[mode], this.META[k]); this.enqueueNow(k); }
    this.showCurrent(); this.say('Undone');
  }
  /** Name, certainty or evidence edited in the face panel (one undo step per field until the field loses focus). */
  fieldEdit(which: 'name' | 'cert' | 'evid', v: {name: string; cert: string; evid: string}) {
    if (this.sel === null || this.blocked) return;
    const f = this.curImg.faces[this.sel], key = this.meta!.id + '|' + f.face_id + '|' + which;
    if (this.fieldUndoKey !== key) { M.pushUndo(this.H[this.curMode], this.S[this.curMode], this.meta!.id); this.fieldUndoKey = key; }
    if (which === 'name') AC.nameFieldEdited(f, this.suggestFor(f), v.name);
    f.person_name = v.name; f.certainty = v.cert; f.evidence = v.evid;
    this.touch(DEBOUNCE_MS);
  }
  fieldBlur() { this.fieldUndoKey = null; this.flushDirty(); }
  answer(act: AC.Act) {
    if (this.sel === null || this.blocked || this.curMode !== 'assisted') return;
    const f = this.curImg.faces[this.sel], entry = f ? this.suggestFor(f) : null;
    if (!entry) return;
    if (!AC.answerSuggestion(JSON.parse(JSON.stringify(f)), entry, act)) { this.emit(); return; }   // nothing would change
    M.pushUndo(this.H[this.curMode], this.S[this.curMode], this.meta!.id);
    AC.answerSuggestion(f, entry, act);
    this.touch();
  }
  select(i: number | null) { this.sel = i; this.fieldUndoKey = null; this.emit(); }

  // ------------------------------------------------------------ conflicts
  get conflict(): Conflict | null { const k = this.curKey; return k ? this.CONFLICTS[k] || null : null; }
  resolveConflict(useTheirs: boolean) {
    const k = this.curKey, c = k && this.CONFLICTS[k];
    if (!k || !c) return;
    const [mode, id] = k.split('|') as [Mode, string];
    this.BASES[k] = c.theirs ? c.theirs.updated_at : '';
    delete this.CONFLICTS[k];
    if (useTheirs) {
      if (c.theirs) this.S[mode].images[id] = AC.recordToImage(c.theirs); else delete this.S[mode].images[id];
      this.H[mode] = M.newHistory(); this.sel = null;
      const e = this.byId[id];
      if (e && c.theirs) {
        const st = {decision: c.theirs.image_decision || '', skip_reason: c.theirs.skip_reason, updated_at: c.theirs.updated_at, n_faces: (c.theirs.faces || []).length};
        if (mode === 'blind') e.blind_status = st; else e.assisted_status = st;
      }
    } else this.enqueueNow(k);
    this.status = this.SQ.status(); this.emit();
  }

  // ------------------------------------------------------------ navigation
  go(delta: number) {
    if (!this.order.length) return;
    this.flushDirty();
    const e = this.entry;
    if (e && this.loaded && AC.isStarted(this.decisionOf(e.id, this.curMode), this.facesOf(e.id, this.curMode))) this.say('Left an image that has boxes but is not marked done or skipped (see the list under More)', 3500);
    this.rebuildOrder(e ? e.id : null);
    this.cur = Math.min(Math.max(this.cur + delta, 0), this.order.length - 1);
    this.sel = null; this.hoverI = null; this.fieldUndoKey = null; this.pendingDelete = null; this.showCurrent();
  }
  gotoId(id: string) {
    if (!this.order.some(e => e.id === id)) this.filter = 'all';
    this.rebuildOrder(id); this.sel = null; this.hoverI = null; this.showCurrent();
  }
  setFilter(f: string) { this.filter = f; this.rebuildOrder(this.entry ? this.entry.id : null); this.sel = null; this.showCurrent(); }

  // ------------------------------------------------------------ unlock (assisted pass of a blind-subset image) and pass toggle
  get canUnlock(): boolean {
    const e = this.entry;
    return !!e && !!e.blind && !e.unlocked && this.curMode === 'blind' && this.loaded && this.curImg.decision === 'done' && !this.CONFLICTS[this.curKey!];
  }
  async unlock(): Promise<boolean> {
    const e = this.entry;
    if (!e || !e.blind || e.unlocked) return false;
    const k = this.keyOf(e.id, 'blind'), id = e.id;
    this.say('Saving your blind annotation first...');
    this.enqueueNow(k);
    const ok = await this.whenSaved(k);
    if (!ok || this.CONFLICTS[k]) { this.say('Your blind annotation is not saved yet; try again in a moment.', 3500); return false; }
    try {
      await this.api.unlock(id);
    } catch (err) { this.say('Could not unlock: ' + ((err as Error).message || 'error'), 4000); return false; }
    e.unlocked = true; this.SHOW_BLIND[id] = false; delete this.LOADED[this.keyOf(id, 'assisted')];
    this.say('Model boxes unlocked for this image. Your blind pass is now frozen.', 3000);
    this.showCurrent();
    return true;
  }
  togglePass() {
    const e = this.entry;
    if (!e || !e.blind || !e.unlocked) return;
    this.flushDirty();
    this.SHOW_BLIND[e.id] = !this.SHOW_BLIND[e.id]; this.sel = null; this.showCurrent();
  }

  // ------------------------------------------------------------ pointer interaction (original px via annmath)
  pointerDown(pt: M.Pt, o: {pan?: boolean} = {}): boolean {
    if (!this.meta || !this.loaded) return false;
    if (o.pan || this.handMode) { this.drag = {kind: 'pan', last: pt}; this.emit(); return true; }
    if (this.blocked) return false;
    const img = this.curImg, vp = this.params(), pk = M.pickBox(img.faces, this.sel, pt, vp.s, vp.pan, this.touchOpts ? this.touchOpts.tol : 7, this.touchOpts);
    if (pk) {
      this.sel = pk.i;
      const f = img.faces[pk.i];
      this.drag = {kind: pk.hit === 'move' ? 'move' : 'resize', handle: pk.hit, start: M.toOriginal(pt, vp.s, vp.pan), orig: {x: f.x, y: f.y, w: f.w, h: f.h}, moved: false, undone: false};
    } else {
      const prevSel = this.sel;
      this.sel = null;
      const o2 = M.toOriginal(pt, vp.s, vp.pan);
      this.drag = {kind: 'new', start: o2, startScreen: pt, box: {x: o2.x, y: o2.y, w: 0, h: 0}, far: false, prevSel};
    }
    this.emit();
    return true;
  }
  hover(pt: M.Pt): string {
    const m = this.meta;
    if (!m || !this.loaded || this.drag) return 'crosshair';
    if (this.blocked) return this.handMode ? 'grab' : 'not-allowed';
    const vp = this.params(), pk = M.pickBox(this.curImg.faces, this.sel, pt, vp.s, vp.pan, 7);
    const hi = pk ? pk.i : null;
    if (hi !== this.hoverI) { this.hoverI = hi; this.emit(); }
    return this.handMode ? 'grab' : pk ? CURSORS[pk.hit] : 'crosshair';
  }
  pointerMove(pt: M.Pt) {
    const m = this.meta, d = this.drag;
    if (!m || !this.loaded || !d) return;
    if (d.kind === 'pan') { this.vs = M.panBy(m, this.vs!, pt.x - d.last!.x, pt.y - d.last!.y, this.cw, this.ch); d.last = pt; this.emit(); return; }
    const vp = this.params(), o = M.toOriginal(pt, vp.s, vp.pan);
    if (d.kind === 'new') {
      if (Math.abs(pt.x - d.startScreen!.x) + Math.abs(pt.y - d.startScreen!.y) >= 3) d.far = true;
      d.box = M.rectFromPoints(d.start!, o, m.w, m.h);
    } else {
      const f = this.curImg.faces[this.sel!];
      if (!d.undone) { M.pushUndo(this.H[this.curMode], this.S[this.curMode], m.id); d.undone = true; }
      const nb = d.kind === 'move' ? M.moveBox(d.orig!, o.x - d.start!.x, o.y - d.start!.y, m.w, m.h) : M.resizeBoxGrab(d.orig!, d.handle!, d.start!, o, m.w, m.h);
      f.x = nb.x; f.y = nb.y; f.w = nb.w; f.h = nb.h; d.moved = true;
    }
    this.emit();
  }
  pointerUp() {
    const d = this.drag;
    if (!d) return;
    this.drag = null;
    if (d.kind === 'pan') { this.emit(); return; }
    if (d.kind === 'new') {
      if (d.far) {
        if (M.validBox(d.box!)) {
          M.pushUndo(this.H[this.curMode], this.S[this.curMode], this.meta!.id);
          M.addManual(this.S[this.curMode], this.meta!, d.box!, this.username, '');
          this.sel = this.curImg.faces.length - 1; this.touch();
        } else {
          this.say('Box too small to keep (' + d.box!.w + ' x ' + d.box!.h + ' original px; minimum ' + M.MIN_SIZE + ' px each side). Zoom in and draw it again.', 4500);
        }
      }
    } else if (d.moved) {
      const f = this.curImg.faces[this.sel!];
      if (!M.validBox(f)) { f.x = d.orig!.x; f.y = d.orig!.y; f.w = d.orig!.w; f.h = d.orig!.h; this.say('Box too small: reverted. Zoom in to resize precisely.', 3000); }
      this.touch();
    }
    this.emit();
  }
  /** A second finger arrived: whatever the first finger was doing is undone (a pinch must never leave a half-drawn or half-moved box). */
  cancelDrag() {
    const d = this.drag;
    if (!d) return;
    this.drag = null;
    if (d.kind === 'new') this.sel = d.prevSel ?? null;
    if (d.kind === 'move' || d.kind === 'resize') {
      if (d.moved && this.sel !== null) { const f = this.curImg.faces[this.sel]; if (f) { f.x = d.orig!.x; f.y = d.orig!.y; f.w = d.orig!.w; f.h = d.orig!.h; } }
      if (d.undone) this.H[this.curMode].stack.pop();
    }
    this.emit();
  }
}

export const CURSORS: Record<string, string> = {nw: 'nwse-resize', se: 'nwse-resize', ne: 'nesw-resize', sw: 'nesw-resize', n: 'ns-resize', s: 'ns-resize', e: 'ew-resize', w: 'ew-resize', move: 'move'};
