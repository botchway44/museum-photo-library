/**
 * Save queue: optimistic saving with retry/backoff so a dropped connection does not lose answers. TypeScript port of the retired classic savequeue.js.
 * Entries are coalesced per key ("task|item"): only the latest intent for an item is sent. Pending entries live in memory and are mirrored to
 * sessionStorage (never localStorage; no passwords or tokens) so a reload of the tab, or signing in again after the session ended, can still
 * deliver them. Timers, storage and the api are injected for tests.
 */
export const STORE_KEY = 'museum-review-pending-v1';
export const DEFAULT_BACKOFF = [1000, 2000, 4000, 8000, 15000, 30000];

export interface QueueEntry { key: string; op: 'put' | 'delete'; task: string; id: string; body?: Record<string, unknown> }
interface Held extends QueueEntry { version: number }
export interface QueueApi {
  putDecision(task: string, id: string, body: Record<string, unknown>): Promise<unknown>;
  deleteDecision(task: string, id: string): Promise<unknown>;
}
export interface QueueStatus {
  state: 'idle' | 'saving' | 'retrying' | 'paused' | 'failed';
  pending: number;
  failed: {key: string; status: number; message: string}[];
  nextRetryAt: number; lastError: string; netdown: boolean; online: boolean; saved: number; paused: string;
}
export interface QueueOptions {
  api: QueueApi;
  userId: string | number;
  onChange?(s: QueueStatus): void;
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null;
  storeKey?: string;
  backoff?: number[];
  now?(): number;
  setTimeout?: (fn: () => void, ms: number) => unknown;
  clearTimeout?: (h: unknown) => void;
}
type ErrLike = {status?: number; message?: string; retryAfter?: number};

export function createSaveQueue(opts: QueueOptions) {
  const STORE = opts.storeKey ?? STORE_KEY;
  const api = opts.api;
  const storage = opts.storage === undefined ? (typeof sessionStorage !== 'undefined' ? sessionStorage : null) : opts.storage;
  const setT = opts.setTimeout ?? ((fn: () => void, ms: number) => setTimeout(fn, ms));
  const clearT = opts.clearTimeout ?? ((h: unknown) => clearTimeout(h as number));
  const now = opts.now ?? Date.now, backoff = opts.backoff ?? DEFAULT_BACKOFF, userId = String(opts.userId ?? '');
  const onChange = opts.onChange ?? (() => {});
  const items: Record<string, Held> = {};
  const order: string[] = [];
  let failed: QueueStatus['failed'] = [], inflight: string | null = null, timer: unknown = null, attempts = 0, version = 0;
  let paused = '', nextRetryAt = 0, lastError = '', online = true, savedCount = 0, netdown = false;

  const persist = () => {
    if (!storage) return;
    try {
      if (!order.length) { storage.removeItem(STORE); return; }
      storage.setItem(STORE, JSON.stringify({user: userId, items: order.map(k => { const e = items[k]; return {key: e.key, op: e.op, task: e.task, id: e.id, body: e.body}; })}));
    } catch { /* storage unavailable: memory only */ }
  };
  function status(): QueueStatus {
    const pending = order.length;
    const state = failed.length ? 'failed' : paused ? 'paused' : pending && nextRetryAt ? 'retrying' : pending ? 'saving' : 'idle';
    return {state, pending, failed: failed.slice(), nextRetryAt, lastError, netdown, online, saved: savedCount, paused};
  }
  const notify = () => onChange(status());
  const drop = (key: string) => { delete items[key]; const i = order.indexOf(key); if (i >= 0) order.splice(i, 1); };

  function enqueue(e: {op: 'put' | 'delete'; task: string; id: string; body?: Record<string, unknown>}) {
    const key = e.task + '|' + e.id;
    version++;
    if (!items[key]) order.push(key);
    items[key] = {key, op: e.op, task: e.task, id: e.id, body: e.body, version};
    failed = failed.filter(f => f.key !== key);
    persist(); notify();
    if (!inflight && !paused) schedule(0);
  }
  function restore(): number {
    if (!storage) return 0;
    let n = 0;
    try {
      const raw = storage.getItem(STORE);
      if (!raw) return 0;
      const j = JSON.parse(raw);
      if (!j || String(j.user) !== userId || !Array.isArray(j.items)) return 0;
      j.items.forEach((e: QueueEntry) => {
        if (!e || !e.key || items[e.key] || (e.op !== 'put' && e.op !== 'delete')) return;
        version++; items[e.key] = {key: e.key, op: e.op, task: e.task, id: e.id, body: e.body, version}; order.push(e.key); n++;
      });
    } catch { return 0; }
    if (n) { persist(); notify(); schedule(0); }
    return n;
  }
  function schedule(ms: number) {
    if (timer) { clearT(timer); timer = null; }
    nextRetryAt = ms > 0 ? now() + ms : 0;
    timer = setT(() => { timer = null; nextRetryAt = 0; pump(); }, ms);
  }
  const sendOne = (e: Held) => (e.op === 'delete' ? api.deleteDecision(e.task, e.id) : api.putDecision(e.task, e.id, e.body ?? {}));
  function finish(key: string, ver: number) {
    const cur = items[key];
    if (cur && cur.version === ver) drop(key);
    savedCount++; attempts = 0; lastError = ''; nextRetryAt = 0; netdown = false;
  }
  function pump() {
    if (inflight || paused || !order.length) { notify(); return; }
    const key = order[0], entry = items[key], ver = entry.version;
    inflight = key; notify();
    let p: Promise<unknown>;
    try { p = sendOne(entry); } catch (e) { p = Promise.reject(e); }
    p.then(() => { inflight = null; finish(key, ver); persist(); notify(); pump(); }, (err: ErrLike) => {
      inflight = null;
      const st = err?.status;
      if (st === 404 && entry.op === 'delete') { finish(key, ver); persist(); notify(); pump(); return; }
      if (st === 401) { paused = 'auth'; lastError = 'Session ended'; persist(); notify(); return; }
      if (st === 400 || st === 403 || st === 404 || st === 409 || st === 413 || st === 422) {
        const cur = items[key];
        if (cur && cur.version === ver) drop(key);
        failed.push({key, status: st, message: err.message || 'Not saved'});
        lastError = err.message || 'Not saved'; attempts = 0;
        persist(); notify(); pump(); return;
      }
      const wait = st === 429 && err.retryAfter ? err.retryAfter * 1000 : backoff[Math.min(attempts, backoff.length - 1)];
      attempts++; netdown = st === 0; lastError = err?.message || 'Cannot reach the server.';
      schedule(wait); notify();
    });
  }
  return {
    enqueue, restore, status,
    setOnline(v: boolean) { online = !!v; notify(); if (online && order.length && !inflight && !paused) schedule(0); },
    resume() { paused = ''; attempts = 0; notify(); if (order.length && !inflight) schedule(0); },
    clearFailed() { failed = []; notify(); },
    flush() { if (!inflight && !paused && order.length) schedule(0); },
    pendingKeys: () => order.slice(),
    pending: (): QueueEntry[] => order.map(k => { const e = items[k]; return {key: e.key, op: e.op, task: e.task, id: e.id, body: e.body}; }),
  };
}
export type SaveQueue = ReturnType<typeof createSaveQueue>;

/** The save indicator: {cls, text} from the queue status (webcore.saveView). */
export function saveView(st: QueueStatus, onlineNow: boolean, nowMs: number): {cls: string; text: string} {
  if (st.state === 'failed') return {cls: 'failed', text: 'Not saved: ' + (st.failed[0]?.message || 'the server refused an answer')};
  if (st.state === 'paused') return {cls: 'failed', text: st.pending + ' answer' + (st.pending === 1 ? '' : 's') + ' waiting: sign in again to save'};
  if (!onlineNow || st.state === 'retrying') {
    let s = '';
    if (st.nextRetryAt && nowMs) { const sec = Math.max(0, Math.ceil((st.nextRetryAt - nowMs) / 1000)); s = sec ? ' Retrying in ' + sec + ' s.' : ' Retrying now.'; }
    return {cls: 'retrying', text: 'Not saved yet (' + st.pending + ' waiting).' + s};
  }
  if (st.state === 'saving') return {cls: 'saving', text: 'Saving...'};
  return {cls: 'saved', text: 'All answers saved'};
}
