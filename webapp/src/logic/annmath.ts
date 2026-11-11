/**
 * Box maths, zoom/pan view, state transitions and undo for Face labelling. TypeScript port of the pure part of
 * cv_experiments/js/annmath.js (the offline annotation tool's logic, still the reference): `annmath.parity.test.ts` runs both on the same inputs.
 * Not ported on purpose: CSV encode/decode, merge and the local export guard (the offline page's backup features). On the website every change is
 * saved to the server per account; admins download CSV files from the Admin page.
 *
 * All stored boxes are in ORIGINAL EXIF-oriented pixels {x, y, w, h}, top-left origin. Screen conversion goes only through toScreen/toOriginal.
 * Touch additions (defaults keep the original behaviour): handles and grab areas can be made finger sized through `Touch` options.
 */

export interface Box { x: number; y: number; w: number; h: number }
export interface Pt { x: number; y: number }
export type Status = 'pending' | 'accepted' | 'rejected' | 'unassessable';
export interface SugAnswer { action: 'accepted' | 'rejected_all' | 'typed' | 'skipped'; accepted_key: string; accepted_source: '' | 'looks_like' | 'filename' | 'caption'; typed_name: string }
export interface Face {
  face_id: string; source: 'model' | 'manual'; model_face_id: string; status: Status;
  x: number; y: number; w: number; h: number;
  person_name: string; certainty: string; evidence: string; reviewer: string;
  sg?: SugAnswer;
}
export interface ImageRec { decision: '' | 'done' | 'skip'; skip_reason: string; updated_at: string; faces: Face[] }
export interface State { version: number; reviewer: string; unlocked: Record<string, boolean>; images: Record<string, ImageRec> }
export interface ModelFace { id: string; box: [number, number, number, number]; score?: number | null }
export interface Meta {
  id: string; category?: string; album?: string; w: number; h: number; dw: number; dh: number; scale: number; faces: ModelFace[]; blind?: boolean;
}
export interface View { zoom: number; cx: number; cy: number }
export interface History { stack: {id: string; snap: string | null}[] }
export interface Opts { history?: History; now?: string; reviewer?: string; reason?: string }
export type Result = {ok: true} | {ok: false; msg: string};
/** Finger-sized interaction: boxes smaller than `smallPx` on screen get outside corner handles `out` px away; `tol` is the half-size of a handle's grab square. */
export interface Touch { smallPx?: number; out?: number; tol?: number }

export const SKIP_REASONS = ['hard', 'ambiguous', 'no-faces-visible', 'other'] as const;
export const MIN_SIZE = 2;
export const MAX_UNDO = 50;
export const SMALL_PX = 30;
export const HANDLE_OUT = 12;
export const MIN_HIT = 14;
export const MIN_ZOOM = 1, MAX_ZOOM = 40;
/** Touch profile: 48 px grab squares (tol 24), outside handles for boxes under 96 px, 30 px away from the corner. */
export const TOUCH: Required<Touch> = {smallPx: 96, out: 30, tol: 24};

export const round2 = (v: number) => Math.round(v * 100) / 100;
export const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);

export const viewScale = (displayScale: number, fit: number) => displayScale * fit;
/** Factor that fits a displayW x displayH image into availW x availH (never more than 2x). */
export const fitFactor = (displayW: number, displayH: number, availW: number, availH: number) => Math.min(2, availW / displayW, availH / displayH);

export function toScreen(b: Box, s: number, pan?: Pt): Box {
  const px = pan ? pan.x : 0, py = pan ? pan.y : 0;
  return {x: b.x * s + px, y: b.y * s + py, w: b.w * s, h: b.h * s};
}
export function toOriginal(p: Pt, s: number, pan?: Pt): Pt {
  const px = pan ? pan.x : 0, py = pan ? pan.y : 0;
  return {x: (p.x - px) / s, y: (p.y - py) / s};
}

// ---------- zoom / pan view ----------
export const newView = (meta: Pick<Meta, 'w' | 'h'>): View => ({zoom: 1, cx: meta.w / 2, cy: meta.h / 2});
export function viewParams(meta: Meta, vs: View, cw: number, ch: number): {s: number; fit: number; pan: Pt} {
  let fit = fitFactor(meta.dw, meta.dh, cw - 8, ch - 8);
  if (!(fit > 0)) fit = 1;
  const s = viewScale(meta.scale, fit) * vs.zoom;
  return {s, fit, pan: {x: cw / 2 - vs.cx * s, y: ch / 2 - vs.cy * s}};
}
export function clampView(meta: Pick<Meta, 'w' | 'h'>, vs: View): View {
  const z = clamp(vs.zoom, MIN_ZOOM, MAX_ZOOM);
  if (z <= MIN_ZOOM) return {zoom: MIN_ZOOM, cx: meta.w / 2, cy: meta.h / 2};
  return {zoom: z, cx: clamp(vs.cx, 0, meta.w), cy: clamp(vs.cy, 0, meta.h)};
}
/** Multiply the zoom by `factor`, keeping the original point under screen point `pt` fixed. */
export function zoomAt(meta: Meta, vs: View, factor: number, pt: Pt, cw: number, ch: number): View {
  const vp = viewParams(meta, vs, cw, ch), o = toOriginal(pt, vp.s, vp.pan);
  const z = clamp(vs.zoom * factor, MIN_ZOOM, MAX_ZOOM);
  const s2 = viewParams(meta, {zoom: z, cx: vs.cx, cy: vs.cy}, cw, ch).s;
  return clampView(meta, {zoom: z, cx: o.x - (pt.x - cw / 2) / s2, cy: o.y - (pt.y - ch / 2) / s2});
}
export function panBy(meta: Meta, vs: View, dx: number, dy: number, cw: number, ch: number): View {
  const s = viewParams(meta, vs, cw, ch).s;
  return clampView(meta, {zoom: vs.zoom, cx: vs.cx - dx / s, cy: vs.cy - dy / s});
}

// ---------- boxes ----------
export function clampBox(b: Box, W: number, H: number): Box {
  const w = clamp(b.w, 0, W), h = clamp(b.h, 0, H);
  return {x: round2(clamp(b.x, 0, W - w)), y: round2(clamp(b.y, 0, H - h)), w: round2(w), h: round2(h)};
}
export function rectFromPoints(p0: Pt, p1: Pt, W: number, H: number): Box {
  const x0 = clamp(Math.min(p0.x, p1.x), 0, W), x1 = clamp(Math.max(p0.x, p1.x), 0, W);
  const y0 = clamp(Math.min(p0.y, p1.y), 0, H), y1 = clamp(Math.max(p0.y, p1.y), 0, H);
  return {x: round2(x0), y: round2(y0), w: round2(x1 - x0), h: round2(y1 - y0)};
}
export const moveBox = (b: Box, dx: number, dy: number, W: number, H: number): Box => clampBox({x: b.x + dx, y: b.y + dy, w: b.w, h: b.h}, W, H);
export function resizeBox(b: Box, handle: string, px: number, py: number, W: number, H: number): Box {
  let l = b.x, t = b.y, r = b.x + b.w, bt = b.y + b.h;
  if (handle.indexOf('w') >= 0) l = clamp(px, 0, W);
  if (handle.indexOf('e') >= 0) r = clamp(px, 0, W);
  if (handle.indexOf('n') >= 0) t = clamp(py, 0, H);
  if (handle.indexOf('s') >= 0) bt = clamp(py, 0, H);
  return rectFromPoints({x: l, y: t}, {x: r, y: bt}, W, H);
}
/** Resize relative to where the handle was grabbed: the dragged edge keeps its offset from the pointer. */
export function resizeBoxGrab(b: Box, handle: string, start: Pt, p: Pt, W: number, H: number): Box {
  const ex = handle.indexOf('w') >= 0 ? b.x : handle.indexOf('e') >= 0 ? b.x + b.w : null;
  const ey = handle.indexOf('n') >= 0 ? b.y : handle.indexOf('s') >= 0 ? b.y + b.h : null;
  return resizeBox(b, handle, p.x + (ex === null ? 0 : ex - start.x), p.y + (ey === null ? 0 : ey - start.y), W, H);
}
const HANDLES: Record<string, [number, number]> = {nw: [0, 0], n: [0.5, 0], ne: [1, 0], e: [1, 0.5], se: [1, 1], s: [0.5, 1], sw: [0, 1], w: [0, 0.5]};
const OUTSIDE: Record<string, [number, number]> = {nw: [-1, -1], ne: [1, -1], se: [1, 1], sw: [-1, 1]};
export const isSmall = (sb: Box, smallPx: number = SMALL_PX) => sb.w < smallPx || sb.h < smallPx;
/** Handle centres in screen px. Small boxes: 4 handles OUTSIDE the corners (the inside stays free for moving); larger boxes: 8 on the edges. */
export function handlePositions(sb: Box, t: Touch = {}): {name: string; x: number; y: number}[] {
  const out = [], off = t.out ?? HANDLE_OUT;
  if (isSmall(sb, t.smallPx ?? SMALL_PX)) {
    for (const n in OUTSIDE) out.push({name: n, x: sb.x + (OUTSIDE[n][0] > 0 ? sb.w : 0) + OUTSIDE[n][0] * off, y: sb.y + (OUTSIDE[n][1] > 0 ? sb.h : 0) + OUTSIDE[n][1] * off});
  } else {
    for (const n in HANDLES) out.push({name: n, x: sb.x + sb.w * HANDLES[n][0], y: sb.y + sb.h * HANDLES[n][1]});
  }
  return out;
}
export function bodyRect(sb: Box, minHit: number = MIN_HIT): Box {
  const w = Math.max(sb.w, minHit), h = Math.max(sb.h, minHit);
  return {x: sb.x + sb.w / 2 - w / 2, y: sb.y + sb.h / 2 - h / 2, w, h};
}
/** What is under screen point `pt` for box `b`: a handle name, 'move', or null. `tol` > 0 tests handles. */
export function hitTest(b: Box, pt: Pt, s: number, tol: number, pan?: Pt, t: Touch = {}): string | null {
  const sb = toScreen(b, s, pan);
  if (tol > 0) {
    const hs = handlePositions(sb, t);
    for (const h of hs) if (Math.abs(pt.x - h.x) <= tol && Math.abs(pt.y - h.y) <= tol) return h.name;
  }
  const r = bodyRect(sb);
  if (pt.x >= r.x && pt.x <= r.x + r.w && pt.y >= r.y && pt.y <= r.y + r.h) return 'move';
  return null;
}
/** The selected box's handles first, then the SMALLEST body hit (a tiny box inside a larger one stays reachable); ties go to the later box. */
export function pickBox(faces: Box[], sel: number | null | undefined, pt: Pt, s: number, pan: Pt | undefined, tol?: number, t: Touch = {}): {i: number; hit: string} | null {
  let best: number | null = null, bestArea = Infinity;
  if (sel !== null && sel !== undefined && faces[sel]) {
    const h = hitTest(faces[sel], pt, s, tol === undefined ? 7 : tol, pan, t);
    if (h) return {i: sel, hit: h};
  }
  for (let i = 0; i < faces.length; i++) {
    if (hitTest(faces[i], pt, s, 0, pan, t) === 'move') {
      const a = faces[i].w * faces[i].h;
      if (a <= bestArea) { bestArea = a; best = i; }
    }
  }
  return best === null ? null : {i: best, hit: 'move'};
}
export const validBox = (b: Box) => b.w >= MIN_SIZE && b.h >= MIN_SIZE;

// ---------- state ----------
export const newState = (): State => ({version: 2, reviewer: '', unlocked: {}, images: {}});
export function modelFaces(meta: Pick<Meta, 'faces'>): Face[] {
  return meta.faces.map(f => ({face_id: f.id, source: 'model' as const, model_face_id: f.id, status: 'pending' as const,
    x: round2(f.box[0]), y: round2(f.box[1]), w: round2(f.box[2]), h: round2(f.box[3]), person_name: '', certainty: '', evidence: '', reviewer: ''}));
}
export function getImage(state: State, meta: Meta): ImageRec {
  if (!state.images[meta.id]) state.images[meta.id] = {decision: '', skip_reason: '', updated_at: '', faces: modelFaces(meta)};
  return state.images[meta.id];
}
export const isLocked = (state: State, meta: Meta) => !!meta.blind && !(state.unlocked && state.unlocked[meta.id]);
export function modelBox(meta: Pick<Meta, 'faces'>, face: Face): Box | null {
  const m = face.model_face_id ? meta.faces.filter(f => f.id === face.model_face_id)[0] : undefined;
  return m ? {x: round2(m.box[0]), y: round2(m.box[1]), w: round2(m.box[2]), h: round2(m.box[3])} : null;
}
/** Manual boxes are the person's own (1); a model box is edited iff its geometry differs. */
export function isEdited(face: Face, meta: Pick<Meta, 'faces'>): 0 | 1 {
  if (face.source !== 'model') return 1;
  const mb = modelBox(meta, face);
  if (!mb) return 1;
  return (Math.abs(mb.x - face.x) > 0.004 || Math.abs(mb.y - face.y) > 0.004 || Math.abs(mb.w - face.w) > 0.004 || Math.abs(mb.h - face.h) > 0.004) ? 1 : 0;
}
export function nextManualId(imageId: string, faces: Face[]): string {
  let max = 0;
  faces.forEach(f => { const m = /_m(\d+)$/.exec(f.face_id); if (f.source === 'manual' && m) max = Math.max(max, parseInt(m[1], 10)); });
  return imageId + '_m' + (max + 1);
}
const stamp = (img: ImageRec, now?: string) => { if (now) img.updated_at = now; };
export function addManual(state: State, meta: Meta, box: Box, reviewer?: string, now?: string): Face {
  const im = getImage(state, meta);
  const f: Face = {face_id: nextManualId(meta.id, im.faces), source: 'manual', model_face_id: '', status: 'accepted', x: box.x, y: box.y, w: box.w, h: box.h,
    person_name: '', certainty: '', evidence: '', reviewer: reviewer || ''};
  im.faces.push(f);
  stamp(im, now);
  return f;
}
export const pendingCount = (img: ImageRec) => img.faces.filter(f => f.status === 'pending').length;

// ---------- undo history (50 steps; snapshots of one image record) ----------
export const newHistory = (): History => ({stack: []});
export function pushUndo(h: History | undefined, state: State, imageId: string) {
  if (!h) return;
  const img = state.images[imageId];
  h.stack.push({id: imageId, snap: img ? JSON.stringify(img) : null});
  if (h.stack.length > MAX_UNDO) h.stack.shift();
}
/** The image id that was restored, or null when there is nothing to undo. */
export function undo(h: History | undefined, state: State): string | null {
  const e = h && h.stack.pop();
  if (!e) return null;
  if (e.snap === null) delete state.images[e.id]; else state.images[e.id] = JSON.parse(e.snap);
  return e.id;
}

// ---------- state transitions ----------
const fail = (msg: string): Result => ({ok: false, msg});
export function setFaceStatus(state: State, meta: Meta, idx: number, status: string, opts: Opts = {}): Result {
  if (isLocked(state, meta)) return fail('Annotate this image in the blind page first');
  const img = getImage(state, meta), f = img.faces[idx];
  if (!f) return fail('No box selected');
  if (['accepted', 'rejected', 'unassessable'].indexOf(status) < 0) return fail('bad status');
  pushUndo(opts.history, state, meta.id);
  f.status = status as Status; f.reviewer = opts.reviewer || f.reviewer || ''; stamp(img, opts.now);
  return {ok: true};
}
/** decision: 'done' (never a toggle; needs no pending model boxes), 'skip' (with an optional reason), '' (re-open). */
export function setDecision(state: State, meta: Meta, decision: string, opts: Opts = {}): Result {
  if (isLocked(state, meta)) return fail('Annotate this image in the blind page first');
  const img = getImage(state, meta);
  if (decision === 'done' && pendingCount(img)) return fail('Resolve pending model boxes first (accept/reject/unassessable)');
  if (decision !== 'done' && decision !== 'skip' && decision !== '') return fail('bad decision');
  pushUndo(opts.history, state, meta.id);
  img.decision = decision;
  if (decision === 'skip') img.skip_reason = (SKIP_REASONS as readonly string[]).indexOf(opts.reason ?? '') >= 0 ? opts.reason! : (img.skip_reason || '');
  else img.skip_reason = '';
  stamp(img, opts.now);
  return {ok: true};
}
export function setSkipReason(state: State, meta: Meta, reason: string, opts: Opts = {}): Result {
  if (reason !== '' && (SKIP_REASONS as readonly string[]).indexOf(reason) < 0) return fail('bad skip reason');
  const img = getImage(state, meta);
  if (img.decision !== 'skip') return fail('Image is not marked skipped');
  pushUndo(opts.history, state, meta.id);
  img.skip_reason = reason; stamp(img, opts.now);
  return {ok: true};
}
export function deleteManual(state: State, meta: Meta, idx: number, opts: Opts = {}): Result {
  if (isLocked(state, meta)) return fail('Annotate this image in the blind page first');
  const img = getImage(state, meta), f = img.faces[idx];
  if (!f) return fail('No box selected');
  if (f.source !== 'manual') return fail('Model boxes cannot be deleted: reject them');
  pushUndo(opts.history, state, meta.id);
  img.faces.splice(idx, 1); stamp(img, opts.now);
  return {ok: true};
}
/** Restore a moved or resized model box to the detector's geometry. */
export function resetBox(state: State, meta: Meta, idx: number, opts: Opts = {}): Result {
  const img = getImage(state, meta), f = img.faces[idx];
  if (!f) return fail('No box selected');
  const mb = f.source === 'model' ? modelBox(meta, f) : null;
  if (!mb) return fail('Only model boxes can be reset');
  if (!isEdited(f, meta)) return fail('Box is already the model box');
  pushUndo(opts.history, state, meta.id);
  f.x = mb.x; f.y = mb.y; f.w = mb.w; f.h = mb.h; stamp(img, opts.now);
  return {ok: true};
}
/** Keys must not fire while the person is typing in or operating a form control. */
export function shouldIgnoreKey(tagName?: string | null, isContentEditable?: boolean): boolean {
  const t = String(tagName || '').toUpperCase();
  return t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT' || !!isContentEditable;
}
