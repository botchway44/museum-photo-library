/**
 * Pure logic of the four review tasks. TypeScript port of the parts of the offline reviewlogic.js (cv_experiments/js), webcore.js and applogic.js that
 * the screens need (decisions, undo, progress, next unanswered item, milestone, this-session text, why-line preferences, picture fitting).
 * Parity with the classic modules is tested in reviewLogic.parity.test.ts. No DOM, no network, no storage.
 */
import type {TaskId} from '../api/types';

export const TASKS: {id: TaskId; title: string}[] = [
  {id: 'pair', title: 'Same person?'},
  {id: 'label', title: 'Name read from the photo'},
  {id: 'dup', title: 'Same photograph?'},
  {id: 'alias', title: 'Same name?'},
];
export const TASK_IDS: TaskId[] = TASKS.map(t => t.id);
export const isTask = (v: unknown): v is TaskId => typeof v === 'string' && (TASK_IDS as string[]).includes(v);
export const taskTitle = (id: string): string => TASKS.find(t => t.id === id)?.title ?? id;

export const DECISIONS: Record<TaskId, string[]> = {
  pair: ['same', 'different', 'cant_tell', 'skip'],
  label: ['correct', 'wrong', 'unsure', 'skip'],
  dup: ['same_exposure', 'same_sitting', 'different', 'unsure', 'skip'],
  alias: ['same', 'different', 'unsure', 'skip'],
};
export const validDecision = (task: string, d: string): boolean => !!DECISIONS[task as TaskId] && DECISIONS[task as TaskId].includes(d);
const NOT_SURE = new Set(['skip', 'unsure', 'cant_tell']);
export const MAX_UNDO = 200;

export interface Rec {
  task: TaskId;
  item_id: string;
  decision: string;
  note: string;
  face_id: string;
  corrected_name: string;
  details_used: 0 | 1;
  ts: string;
}
export interface UndoEntry { k: string; prev: Rec | null }
export interface ReviewState {
  decisions: Record<string, Rec>;
  undo: UndoEntry[];
  detailsSeen: Record<string, 1>;
}

export const key = (task: string, id: string): string => task + '|' + id;
export const newState = (): ReviewState => ({decisions: {}, undo: [], detailsSeen: {}});

/** Server decision -> record (webcore.fromServer). */
export function fromServer(task: TaskId, itemId: string, d: Record<string, unknown> | null | undefined): Rec {
  const x = d ?? {};
  return {
    task, item_id: String(itemId), decision: String(x.decision ?? ''), note: String(x.note ?? ''), face_id: String(x.face_id ?? ''),
    corrected_name: String(x.corrected_name ?? ''), details_used: x.details_used ? 1 : 0, ts: String(x.client_ts ?? x.updated_at ?? ''),
  };
}

/** Record -> body of PUT /api/decisions/{task}/{item} (webcore.toBody). */
export function toBody(rec: Rec, ts: string): Record<string, unknown> {
  const b: Record<string, unknown> = {decision: rec.decision, note: rec.note || '', details_used: !!rec.details_used, client_ts: ts || rec.ts};
  if (rec.face_id) b.face_id = rec.face_id;
  if (rec.corrected_name) b.corrected_name = rec.corrected_name;
  return b;
}

export interface Fields { note?: string; face_id?: string; corrected_name?: string }

/** Immutable: returns the new state and the record that was set (reviewlogic.setDecision). */
export function setDecision(s: ReviewState, task: TaskId, itemId: string, decision: string, f: Fields, ts: string): {state: ReviewState; rec: Rec} {
  if (!validDecision(task, decision)) throw new Error('invalid decision ' + task + '/' + decision);
  if (!itemId) throw new Error('item_id required');
  const k = key(task, itemId), prev = s.decisions[k] ?? null;
  const rec: Rec = {task, item_id: String(itemId), decision, note: f.note ?? '', face_id: f.face_id ?? '', corrected_name: f.corrected_name ?? '',
    details_used: s.detailsSeen[k] ? 1 : 0, ts};
  const undo = [...s.undo, {k, prev}];
  if (undo.length > MAX_UNDO) undo.shift();
  return {state: {...s, decisions: {...s.decisions, [k]: rec}, undo}, rec};
}

/** Takes back the last answer. Returns the key undone and the record now in force (null = deleted), or null when there is nothing to undo. */
export function undoLast(s: ReviewState): {state: ReviewState; k: string; now: Rec | null; undone: Rec | null} | null {
  if (!s.undo.length) return null;
  const u = s.undo[s.undo.length - 1];
  const decisions = {...s.decisions};
  const undone = decisions[u.k] ?? null;
  if (u.prev) decisions[u.k] = u.prev; else delete decisions[u.k];
  return {state: {...s, decisions, undo: s.undo.slice(0, -1)}, k: u.k, now: u.prev, undone};
}

export const markDetails = (s: ReviewState, task: string, id: string): ReviewState => ({...s, detailsSeen: {...s.detailsSeen, [key(task, id)]: 1}});

export function progress(s: ReviewState, task: string, ids: string[]): {done: number; total: number} {
  let done = 0;
  ids.forEach(id => { if (s.decisions[key(task, id)]) done++; });
  return {done, total: ids.length};
}

/** First index >= from (wrapping) whose item has no decision; -1 if all are decided. */
export function nextUndecided(s: ReviewState, task: string, ids: string[], from: number): number {
  const n = ids.length;
  for (let i = 0; i < n; i++) {
    const j = (from + i) % n;
    if (!s.decisions[key(task, ids[j])]) return j;
  }
  return -1;
}

export function tally(s: ReviewState, task: string): Record<string, number> {
  const t: Record<string, number> = {};
  Object.values(s.decisions).forEach(r => { if (r.task === task) t[r.decision] = (t[r.decision] || 0) + 1; });
  return t;
}

export const shouldIgnoreKey = (tag: string | null | undefined): boolean => ['INPUT', 'TEXTAREA', 'SELECT'].includes(String(tag || '').toUpperCase());

// ---- numbers ----
const num = (v: unknown): number => { const n = Number(v); return isFinite(n) ? n : 0; };
export function percent(a: unknown, t: unknown): number {
  const total = num(t);
  if (total <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round(num(a) / total * 100)));
}
/** The next percentage mark (25, 50, 75, 100) crossed when `before` answers became `after`; null if none. */
export function milestone(before: number, after: number, total: number): number | null {
  const a = percent(before, total), b = percent(after, total);
  if (b <= a) return null;
  for (const m of [100, 75, 50, 25]) if (a < m && b >= m) return m;
  return null;
}

// ---- this session ----
export interface Session { start: number; n: number; notSure: number; byTask: Record<string, number> }
export const SESSION_KEY = 'museum-review-session-v1';
export const newSession = (now: number): Session => ({start: now, n: 0, notSure: 0, byTask: {}});
export function sessionAdd(s: Session, task: string, decision: string): Session {
  return {...s, n: num(s.n) + 1, notSure: num(s.notSure) + (NOT_SURE.has(decision) ? 1 : 0), byTask: {...s.byTask, [task]: num(s.byTask?.[task]) + 1}};
}
export function sessionUndo(s: Session, task: string, decision: string): Session {
  if (!num(s.n)) return s;
  return {...s, n: num(s.n) - 1, notSure: NOT_SURE.has(decision) ? Math.max(0, num(s.notSure) - 1) : s.notSure,
    byTask: {...s.byTask, [task]: Math.max(0, num(s.byTask?.[task]) - 1)}};
}
export function sessionText(s: Partial<Session> | null, now: number): string {
  if (!s || !num(s.n)) return '';
  const mins = Math.max(1, Math.round((num(now) - num(s.start)) / 60000));
  let t = s.n + (s.n === 1 ? ' answer' : ' answers') + ' this session, in about ' + mins + (mins === 1 ? ' minute' : ' minutes');
  if (num(s.notSure)) t += ' (' + s.notSure + ' marked not sure or skipped)';
  return t + '.';
}
export function loadSession(store: Pick<Storage, 'getItem'> | null, now: number): Session {
  try {
    const j = JSON.parse(store?.getItem(SESSION_KEY) || 'null');
    if (j && typeof j === 'object' && j.start) return {start: num(j.start), n: num(j.n), notSure: num(j.notSure), byTask: j.byTask && typeof j.byTask === 'object' ? j.byTask : {}};
  } catch { /* none */ }
  return newSession(now);
}

// ---- the "why" line (closed per person and task, kept on the server) ----
const WHY_TASKS = ['pair', 'label', 'dup', 'alias', 'annotate', 'browse'];
export const whyHidden = (list: unknown, task: string): boolean => Array.isArray(list) && list.includes(task);
export function whyHide(list: unknown, task: string): string[] {
  const out = (Array.isArray(list) ? list : []).filter((t: string) => WHY_TASKS.includes(t) && t !== task);
  if (WHY_TASKS.includes(task)) out.push(task);
  return WHY_TASKS.filter(t => out.includes(t));
}

// ---- fitting a picture into the room that is left (no page scrolling) ----
export function fitInside(W: number, H: number, aspect: number): {w: number; h: number} {
  const a = num(aspect) || 1, w = Math.min(Math.max(0, num(W)), Math.max(0, num(H)) * a);
  return {w: Math.floor(w), h: Math.floor(w / a)};
}
export function bestGrid(n: number, W: number, H: number, aspect: number, gap: number, minSize: number) {
  n = Math.max(0, Math.floor(num(n)));
  const a = num(aspect) || 1;
  if (!n) return {cols: 0, rows: 0, w: 0, h: 0, scroll: false};
  let best: {cols: number; rows: number; w: number; h: number; scroll: boolean} | null = null;
  for (let c = 1; c <= n; c++) {
    const r = Math.ceil(n / c), f = fitInside((W - gap * (c - 1)) / c, (H - gap * (r - 1)) / r, a);
    if (!best || f.w > best.w) best = {cols: c, rows: r, w: f.w, h: f.h, scroll: false};
  }
  if (best!.w < minSize) {
    const cols = Math.max(1, Math.floor((W + gap) / (minSize + gap)));
    best = {cols, rows: Math.ceil(n / cols), w: minSize, h: Math.floor(minSize / a), scroll: true};
  }
  return best!;
}

// ---- zoom and pan (view = content drawn with translate(x,y) scale(s) from the top-left) ----
export interface View { s: number; x: number; y: number }
export const MIN_SCALE = 1, MAX_SCALE = 8;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
export function clampView(v: View, w: number, h: number): View {
  const s = clamp(v.s, MIN_SCALE, MAX_SCALE);
  return {s, x: s === 1 ? 0 : clamp(v.x, w - w * s, 0), y: s === 1 ? 0 : clamp(v.y, h - h * s, 0)};
}
export function zoomAt(v: View, s2: number, px: number, py: number, w: number, h: number): View {
  const s = clamp(s2, MIN_SCALE, MAX_SCALE), f = s / v.s;
  return clampView({s, x: px - (px - v.x) * f, y: py - (py - v.y) * f}, w, h);
}
export const panBy = (v: View, dx: number, dy: number, w: number, h: number): View => clampView({s: v.s, x: v.x + dx, y: v.y + dy}, w, h);
export const fitView = (): View => ({s: 1, x: 0, y: 0});
export const wheelFactor = (dy: number): number => Math.exp(-clamp(dy, -300, 300) * 0.0025);
export const pinch = (v: View, d0: number, d1: number, mx: number, my: number, w: number, h: number): View => (d0 > 0 ? zoomAt(v, v.s * (d1 / d0), mx, my, w, h) : v);
