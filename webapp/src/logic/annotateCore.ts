/**
 * Pure helpers of Face labelling (no DOM): server record <-> working state, which pass an image is shown in, conflict summaries, save texts,
 * the "looks like" answers. TypeScript port of the classic annotatecore.js (`annotateCore.parity.test.ts` runs both on the same inputs).
 */
import type {Face, ImageRec, Meta, ModelFace, Status, SugAnswer} from './annmath';

const STATUSES: Status[] = ['pending', 'accepted', 'rejected', 'unassessable'];

export interface SuggestIn { action?: string; accepted_key?: string; accepted_source?: string; typed_name?: string }
export interface ServerFace {
  face_id: string; source: 'model' | 'manual'; model_face_id?: string; status?: string; x: number; y: number; w: number; h: number;
  person_name?: string; certainty?: string; evidence?: string; suggest?: SuggestIn | null;
}
export interface ServerRecord { image_decision?: string; skip_reason?: string; updated_at?: string; faces?: ServerFace[] }

function sgOf(f: ServerFace): SugAnswer | null {
  return f.suggest && f.suggest.action
    ? {action: f.suggest.action as SugAnswer['action'], accepted_key: f.suggest.accepted_key || '', accepted_source: (f.suggest.accepted_source || '') as SugAnswer['accepted_source'], typed_name: f.suggest.typed_name || ''}
    : null;
}

/** Server record -> working record. `face.sg` exists only when an answer to the suggestions exists. */
export function recordToImage(rec: ServerRecord): ImageRec {
  return {
    decision: (rec.image_decision || '') as ImageRec['decision'], skip_reason: rec.skip_reason || '', updated_at: rec.updated_at || '',
    faces: (rec.faces || []).map(f => {
      const face: Face = {face_id: f.face_id, source: f.source, model_face_id: f.model_face_id || '', status: STATUSES.indexOf(f.status as Status) >= 0 ? f.status as Status : 'pending',
        x: f.x, y: f.y, w: f.w, h: f.h, person_name: f.person_name || '', certainty: f.certainty || '', evidence: f.evidence || '', reviewer: ''};
      const s = sgOf(f);
      if (s) face.sg = s;
      return face;
    }),
  };
}

/** Working record -> PUT body (mode and base_updated_at are added when the request is sent). */
export function imageToBody(img: ImageRec): {image_decision: string; skip_reason: string; faces: Record<string, unknown>[]} {
  return {
    image_decision: img.decision || '', skip_reason: img.decision === 'skip' ? (img.skip_reason || '') : '',
    faces: img.faces.map(f => {
      const o: Record<string, unknown> = {face_id: f.face_id, source: f.source, model_face_id: f.model_face_id || '', status: f.status || 'pending',
        x: f.x, y: f.y, w: f.w, h: f.h, person_name: f.person_name || '', certainty: f.certainty || '', evidence: f.evidence || ''};
      if (f.sg && f.sg.action) o.suggest = {action: f.sg.action, accepted_key: f.sg.accepted_key || '', accepted_source: f.sg.accepted_source || '', typed_name: f.sg.typed_name || ''};
      return o;
    }),
  };
}

export type Mode = 'blind' | 'assisted';
export interface Entry {
  id: string; blind: boolean; unlocked: boolean; category?: string; album?: string; w?: number; h?: number;
  blind_status?: Status0 | null; assisted_status?: Status0 | null;
}
export interface Status0 { decision: string; skip_reason?: string; updated_at?: string; n_faces?: number }

/** Which pass is shown: 'blind' until the model boxes are unlocked, then 'assisted' (or the frozen blind pass on request). */
export function viewMode(entry: Pick<Entry, 'blind' | 'unlocked'>, showBlindPass: boolean): Mode {
  if (!entry.blind) return 'assisted';
  if (!entry.unlocked) return 'blind';
  return showBlindPass ? 'blind' : 'assisted';
}
export const readOnly = (entry: Pick<Entry, 'blind' | 'unlocked'>, mode: Mode) => !!entry.blind && !!entry.unlocked && mode === 'blind';

export interface ImageDetail {
  image?: {category?: string; album?: string; w: number; h: number; dw?: number; dh?: number; scale?: number; faces?: {id: string; box: number[]; score?: number | null}[]; suggestions?: Record<string, SuggestEntry>};
}
/** The image metadata the maths works with: model faces only in the assisted pass. */
export function metaFor(entry: Pick<Entry, 'id'> & Partial<Entry>, detail: ImageDetail | null | undefined, mode: Mode): Meta {
  const im = (detail && detail.image ? detail.image : entry) as NonNullable<ImageDetail['image']>;
  return {id: entry.id, category: im.category || '', album: im.album || '', w: im.w, h: im.h, dw: im.dw || im.w, dh: im.dh || im.h, scale: im.scale || 1,
    faces: mode === 'assisted' ? (im.faces || []).map(f => ({id: f.id, box: f.box.slice() as ModelFace['box'], score: f.score})) : []};
}

export function describe(rec: ServerRecord | null | undefined) {
  if (!rec) return {decision: 'none', faces: 0, names: [] as string[], text: 'no saved version'};
  const names = (rec.faces || []).filter(f => f.person_name).map(f => f.person_name as string);
  const acc = (rec.faces || []).filter(f => f.status === 'accepted').length;
  const dec = rec.image_decision || 'not finished';
  return {decision: dec, faces: (rec.faces || []).length, accepted: acc, names,
    text: dec + (rec.image_decision === 'skip' && rec.skip_reason ? ' (' + rec.skip_reason + ')' : '') + ', ' + (rec.faces || []).length + ' box(es), ' + acc + ' accepted' + (names.length ? ', names: ' + names.join('; ') : '')};
}
export const describeLocal = (img: ImageRec) => describe({image_decision: img.decision, skip_reason: img.skip_reason, faces: img.faces});

/** An image with boxes (or any saved work) but no done/skip decision: easy to leave behind, so it is flagged everywhere. */
export const isStarted = (decision: string, nFaces: number) => !decision && nFaces > 0;

export function failureText(failed: {message?: string}[] | undefined): string {
  if (!failed || !failed.length) return '';
  const n = failed.length;
  return 'NOT SAVED: ' + n + ' image' + (n === 1 ? ' was' : 's were') + ' refused by the server (' + (failed[0].message || 'unknown reason') + '). Press Retry; if it keeps failing, tell the team before closing this page.';
}
/** Header indicator text; `conflicts` = number of images waiting for a decision. */
export function saveText(sv: {cls: string; text: string}, conflicts: number, dirty: boolean): {cls: string; text: string} {
  if (conflicts) return {cls: 'failed', text: conflicts + ' image' + (conflicts === 1 ? '' : 's') + ' saved elsewhere: choose a version'};
  if (sv.cls === 'saved' && dirty) return {cls: 'saving', text: 'Saving...'};
  if (sv.cls === 'failed') return {cls: 'failed', text: 'Failed - ' + sv.text + ' (press Retry)'};
  return sv;
}

export interface Progress { blind: {total: number; done: number; skipped: number}; assisted: {total: number; done: number; skipped: number}; started: number }
export function localProgress(entries: Entry[], stateOf: (id: string, mode: Mode) => string, facesOf?: (id: string, mode: Mode) => number): Progress {
  const p: Progress = {blind: {total: 0, done: 0, skipped: 0}, assisted: {total: 0, done: 0, skipped: 0}, started: 0};
  entries.forEach(e => {
    if (facesOf) { const am: Mode = e.blind && !e.unlocked ? 'blind' : 'assisted'; if (isStarted(stateOf(e.id, am), facesOf(e.id, am))) p.started++; }
    const b = stateOf(e.id, 'blind'), a = stateOf(e.id, 'assisted');
    if (e.blind) { p.blind.total++; if (b === 'done') p.blind.done++; else if (b === 'skip') p.blind.skipped++; }
    if (!e.blind || e.unlocked) { p.assisted.total++; if (a === 'done') p.assisted.done++; else if (a === 'skip') p.assisted.skipped++; }
  });
  return p;
}
export function progressText(p: Progress, set: string): string {
  const b = p.blind, a = p.assisted;
  const as = 'Assisted ' + a.done + '/' + a.total + (a.skipped ? ' (skipped ' + a.skipped + ')' : '');
  const base = set === 'groups' || !b.total ? (set === 'groups' ? 'Groups set: ' : '') + as : 'Blind ' + b.done + '/' + b.total + (b.skipped ? ' (skipped ' + b.skipped + ')' : '') + ' | ' + as;
  return p.started ? base + ' | ' + p.started + ' with boxes not marked done' : base;
}
/** Plain words for the bar under the picture: the pass the current image belongs to, e.g. "First pass 3/20". (progressText above stays for the parity tests.) */
export function plainProgress(p: Progress, set: string, mode: Mode): string {
  const part = (label: string, x: {total: number; done: number; skipped: number}) => label + ' ' + x.done + '/' + x.total + (x.skipped ? ' (' + x.skipped + ' skipped)' : '');
  const base = set === 'groups' ? part('Groups', p.assisted) : mode === 'blind' && p.blind.total ? part('First pass', p.blind) : p.blind.total ? part('Second pass', p.assisted) : part('Images done', p.assisted);
  return p.started ? base + ' · ' + p.started + ' not marked done' : base;
}
/** Both passes in one sentence, for the More popup. */
export function plainProgressAll(p: Progress, set: string): string {
  const part = (label: string, x: {total: number; done: number; skipped: number}) => label + ' ' + x.done + '/' + x.total + (x.skipped ? ' (' + x.skipped + ' skipped)' : '');
  const base = set === 'groups' ? part('Groups', p.assisted) : p.blind.total ? part('First pass', p.blind) + ' · ' + part('Second pass', p.assisted) : part('Images done', p.assisted);
  return p.started ? base + ' · ' + p.started + ' with boxes not marked done' : base;
}
export function matchesFilter(decision: string, filter: string, nFaces: number): boolean {
  if (filter === 'started') return isStarted(decision, nFaces || 0);
  if (filter === 'unannotated') return !decision;
  if (filter === 'done') return decision === 'done';
  if (filter === 'skip') return decision === 'skip';
  return true;
}

// ---- 'looks like' suggestions (assisted pass only: the server sends them with the model boxes and never in blind mode)
export interface Candidate { key: string; name: string; crop: string }
export interface SuggestEntry {
  candidates: Candidate[]; filename?: {key: string; name: string} | null; caption_name?: string; caption?: {url: string; link: 'linked' | 'group' | 'ambiguous'} | null;
}
export const suggestEntry = (sug: Record<string, SuggestEntry> | null | undefined, face: Face | null | undefined): SuggestEntry | null =>
  sug && face && face.source === 'model' && sug[face.model_face_id] ? sug[face.model_face_id] : null;
export const hasSuggestions = (e: SuggestEntry | null): e is SuggestEntry => !!e && (e.candidates.length > 0 || !!e.filename || !!e.caption_name);
export const hasCaption = (e: SuggestEntry | null): e is SuggestEntry & {caption: {url: string; link: string}} => !!e && !!e.caption && !!e.caption.url;
export function captionNote(e: SuggestEntry | null): {kind: '' | 'ambiguous' | 'typed' | 'read'; text: string} {
  if (!hasCaption(e)) return {kind: '', text: ''};
  if (e.caption.link === 'ambiguous') return {kind: 'ambiguous', text: 'This caption may belong to a neighbouring face. Read it and use it only if it fits this face. No name is suggested from it.'};
  if (e.caption_name) return {kind: 'typed', text: 'Typed caption. The name offered below is a machine reading of it and can be wrong: check it against this picture.'};
  return {kind: 'read', text: 'Read the caption yourself. No machine reading is offered (handwriting and unclear text are not read by the computer).'};
}
export function nameOfAnswer(entry: SuggestEntry | null, sg: SugAnswer | null | undefined): string {
  if (!sg || !entry) return '';
  if (sg.action === 'typed') return sg.typed_name;
  if (sg.action !== 'accepted') return '';
  if (sg.accepted_source === 'filename') return entry.filename ? entry.filename.name : '';
  if (sg.accepted_source === 'caption') return entry.caption_name || '';
  const c = entry.candidates.filter(x => x.key === sg.accepted_key)[0];
  return c ? c.name : '';
}
export type Act = {type: 'candidate'; key: string} | {type: 'filename'} | {type: 'caption'} | {type: 'notthem'} | {type: 'typed'; name: string} | {type: 'skip'};
/**
 * Updates face.sg and face.person_name (a name that came from a previous suggestion answer is replaced or cleared; a name the reviewer typed in the
 * name field is never silently dropped by Not them / Skip). Returns true when the face changed.
 */
export function answerSuggestion(face: Face, entry: SuggestEntry | null, act: Act): boolean {
  if (!entry) return false;
  const prev = face.sg || null, prevName = nameOfAnswer(entry, prev), setName = (n: string) => { face.person_name = n; };
  const fromSuggestion = !!prev && prev.action === 'accepted' && face.person_name === prevName;
  let sg: SugAnswer | null = null;
  if (act.type === 'candidate') {
    const c = entry.candidates.filter(x => x.key === act.key)[0];
    if (!c) return false;
    sg = {action: 'accepted', accepted_key: c.key, accepted_source: 'looks_like', typed_name: ''}; setName(c.name);
  } else if (act.type === 'filename') {
    if (!entry.filename) return false;
    sg = {action: 'accepted', accepted_key: entry.filename.key, accepted_source: 'filename', typed_name: ''}; setName(entry.filename.name);
  } else if (act.type === 'caption') {
    if (!entry.caption_name) return false;
    sg = {action: 'accepted', accepted_key: '', accepted_source: 'caption', typed_name: ''}; setName(entry.caption_name);
  } else if (act.type === 'typed') {
    const n = String(act.name || '').trim();
    if (n) { sg = {action: 'typed', accepted_key: '', accepted_source: '', typed_name: n}; setName(n); }
    else if (prev && prev.action === 'typed' && face.person_name === prev.typed_name) setName('');
  } else if (act.type === 'notthem' || act.type === 'skip') {
    sg = {action: act.type === 'notthem' ? 'rejected_all' : 'skipped', accepted_key: '', accepted_source: '', typed_name: ''};
    if (fromSuggestion) setName('');
  } else return false;
  if (JSON.stringify(sg) === JSON.stringify(prev)) return false;
  if (sg) face.sg = sg; else delete face.sg;
  return true;
}
/** The reviewer edited the name field of a face that has suggestions: that is a typed answer ("Someone else"). */
export function nameFieldEdited(face: Face, entry: SuggestEntry | null, value: string): boolean {
  if (!entry) return false;
  if (!String(value || '').trim()) {   // cleared: a name answer is withdrawn (Not them / Skip answers stay)
    if (face.sg && (face.sg.action === 'accepted' || face.sg.action === 'typed')) { delete face.sg; return true; }
    return false;
  }
  return answerSuggestion(face, entry, {type: 'typed', name: value});
}
export function describeAnswer(entry: SuggestEntry | null, sg: SugAnswer | null | undefined): string {
  if (!sg) return '';
  if (sg.action === 'accepted') return 'You said: that is ' + nameOfAnswer(entry, sg) + ' (' + (sg.accepted_source === 'looks_like' ? 'looks-like suggestion' : sg.accepted_source === 'filename' ? 'from the file name' : 'from the caption') + ')';
  if (sg.action === 'typed') return 'You typed a different name: ' + sg.typed_name;
  if (sg.action === 'rejected_all') return 'You said: none of these is them';
  return 'You skipped the suggestions for this face';
}
