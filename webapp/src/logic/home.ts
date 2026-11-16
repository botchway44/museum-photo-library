/**
 * Pure logic of the Home screen: task cards, progress, the person's own pace and the 'continue' pick. TypeScript port of the card half of
 * the retired classic applogic.js (frozen copy in src/test/oracle) (same wording, same numbers; src/logic/home.parity.test.ts runs both on the same fixtures).
 * Input is GET /api/overview (own progress only). Nothing here stores or sends anything.
 */
import type {AnnotateSet, Overview, Pace, TaskCounts} from '../api/types';

const DEFAULT_SEC = 25;

export interface TaskInfo {
  id: string;
  title: string;
  sub: string;
  purpose: string;
  why: string;
}

export const TASK_INFO: TaskInfo[] = [
  {id: 'pair', title: 'Same person?', sub: 'Compare two faces',
    purpose: 'Look at two faces cut from different photographs and say whether they show the same person.',
    why: 'The computer thinks these two faces may be the same person. Your answer tells us whether it is right.'},
  {id: 'label', title: 'Name read from the photo', sub: 'Is the name on the photo read right?',
    purpose: 'The computer read a name off a caption printed on a photograph. Look at the caption and say whether the reading is right.',
    why: 'A computer reading of handwriting or print can be wrong. Your answer tells us whether it read the caption correctly. (Names in file names were written by the museum and are not asked again.)'},
  {id: 'dup', title: 'Same photograph?', sub: 'Compare two scans',
    purpose: 'Decide whether two scans are the same photograph, the same sitting, or different photographs.',
    why: 'The computer found two scans that look alike. Your answer tells us whether they are the same photograph, so we can tidy up the collection.'},
  {id: 'alias', title: 'Same name?', sub: 'Spelling check',
    purpose: 'Say whether two spellings of a name, such as Gracie and Grace, belong to the same person.',
    why: 'The same person is sometimes spelled two ways in the file names. Your answer tells us whether we can treat them as one person.'},
];
export const ANNOTATE_INFO: TaskInfo = {id: 'annotate', title: 'Face labelling', sub: 'Mark and name faces',
  purpose: 'Draw a box around each face in a photograph and, where you can tell, say who it is.',
  why: 'The computer tries to find the faces in old photographs. Your boxes and names show us what it found, what it missed and who is who.'};
export const EXPLORE_INFO: TaskInfo[] = [
  {id: 'browse', title: 'Browse', sub: 'Names, albums and similar photographs',
    purpose: 'Look up photographs by name or album folder, see which ones look alike, and flag anything that looks wrong. Best done last: it shows the computer’s suggestions.',
    why: 'Look around the collection and tell us about anything that looks wrong. Your notes help us fix mistakes.'},
  {id: 'graph', title: 'Graph', sub: 'A map of similar faces',
    purpose: 'A map of which photographs and people the computer finds similar. The lines are suggestions, not confirmed identities.',
    why: 'The computer finds faces that look alike across photographs. The map shows those suggestions and the ones reviewers have confirmed.'},
  {id: 'hierarchy', title: 'Hierarchy', sub: 'Folders, people, photographs, faces',
    purpose: 'Open the collection level by level: album folder, person (by file name), photograph, face, with counts at every level. Names are provisional.',
    why: 'See how the collection is organised and where the faces are. Folders and names are context only.'},
  {id: 'picturetree', title: 'Picture tree', sub: 'Looks closer to',
    purpose: 'Pick a photograph or a person and see which photographs and people the computer finds closest, up to two steps. Every branch is a proposal.',
    why: 'The computer ranks which faces look alike. The tree shows its strongest proposals, and the ones reviewers have checked.'},
  {id: 'family', title: 'Family tree', sub: 'Entered by reviewers',
    purpose: 'See relationships (parent, child, spouse, sibling) that reviewers have entered, and propose one. A relationship is confirmed when two reviewers agree.',
    why: 'Only people can say who is related to whom. Two reviewers agreeing makes a relationship confirmed; the computer never guesses it from faces.'},
];

export function info(id: string): TaskInfo | null {
  if (id === 'annotate') return ANNOTATE_INFO;
  return [...TASK_INFO, ...EXPLORE_INFO].find(t => t.id === id) ?? null;
}

const num = (v: unknown): number => {
  const n = Number(v);
  return isFinite(n) && n > 0 ? n : 0;
};

export type CardState = 'empty' | 'new' | 'started' | 'done';

export interface Progress {
  total: number;
  answered: number;
  notSure: number;
  remaining: number;
  pct: number;
  state: CardState;
}

export function percent(answered: unknown, total: unknown): number {
  const a = num(answered), t = num(total);
  if (!t) return 0;
  return Math.max(0, Math.min(100, Math.floor((100 * a) / t)));
}

export function taskProgress(p?: Partial<TaskCounts> | null): Progress {
  const q = p ?? {};
  const total = num(q.total), answered = Math.min(total, num(q.done) + num(q.skipped));
  const state: CardState = !total ? 'empty' : answered >= total ? 'done' : answered > 0 ? 'started' : 'new';
  return {total, answered, notSure: num(q.skipped), remaining: total - answered, pct: percent(answered, total), state};
}

export function paceFor(id: string, pace?: Pace | null): {sec: number; measured: boolean; n: number} {
  const p = pace ?? {};
  const t = p.tasks?.[id], a = p.all;
  if (t && num(t.median_sec)) return {sec: num(t.median_sec), measured: true, n: num(t.n)};
  if (id !== 'annotate' && a && num(a.median_sec)) return {sec: num(a.median_sec), measured: true, n: num(a.n)};
  if (id === 'annotate') return {sec: 0, measured: false, n: 0};
  return {sec: num(p.default_sec) || DEFAULT_SEC, measured: false, n: 0};
}

export function minutesLeft(id: string, remaining: number, pace?: Pace | null): number {
  if (!info(id)) return 0;
  const p = paceFor(id, pace);
  return p.sec ? Math.ceil((num(remaining) * p.sec) / 60) : 0;
}

export function timeText(minutes: number): string {
  const m = num(minutes);
  if (m < 1) return 'under a minute';
  if (m === 1) return 'about 1 minute';
  if (m < 90) return 'about ' + m + ' minutes';
  return 'about ' + Math.round(m / 6) / 10 + ' hours';
}

export function leftText(id: string, remaining: number, pace?: Pace | null): string {
  const r = num(remaining);
  if (!r) return '';
  const p = paceFor(id, pace);
  if (!p.sec) return r + (r === 1 ? ' image left' : ' images left');
  const t = timeText(minutesLeft(id, r, pace));
  return r + ' left, ' + t + (p.measured ? ' at your pace' : ' at a typical pace of ' + Math.round(p.sec) + ' seconds each');
}

const ctaText = (s: CardState): string =>
  s === 'new' ? 'Start' : s === 'started' ? 'Continue' : s === 'done' ? 'Look back at your answers' : 'Nothing here yet';

/* These are the old page addresses the logic layer still speaks (compared with the retired classic module in the parity tests); the screens turn them into /app routes with nav.ts `appHref`. */
export const reviewHref = (id: string, itemId?: string | null): string =>
  '/review.html?task=' + encodeURIComponent(id) + (itemId ? '&item=' + encodeURIComponent(itemId) : '');
export const annotateHref = (setName: string, imageId?: string | null): string =>
  '/annotate.html#set=' + (setName === 'groups' ? 'groups' : 'pilot') + (imageId ? '&img=' + encodeURIComponent(imageId) : '');

export interface AnnotateLine { key: string; label: string; done: number; total: number }

export function annotateSummary(ann: Overview['annotate']) {
  if (!ann || !ann.sets || !ann.sets.length) return null;
  let total = 0, complete = 0;
  const nxt: {v: {set: string; image: string | null} | null} = {v: null};
  const lines: AnnotateLine[] = [];
  ann.sets.forEach((s: AnnotateSet) => {
    total += num(s.total); complete += num(s.complete);
    if (!nxt.v && num(s.remaining) > 0) nxt.v = {set: s.name, image: s.next_image_id};
    if (s.name === 'pilot') {
      if (s.blind && num(s.blind.total)) lines.push({key: 'blind', label: 'First pass, without suggestions', done: num(s.blind.done) + num(s.blind.skipped), total: num(s.blind.total)});
      lines.push({key: 'assisted', label: 'Second pass, with suggestions', done: num(s.assisted.done) + num(s.assisted.skipped), total: num(s.assisted.total)});
    } else {
      lines.push({key: 'groups', label: 'Group photographs', done: num(s.assisted.done) + num(s.assisted.skipped), total: num(s.assisted.total)});
    }
  });
  const remaining = total - complete;
  const state: CardState = !total ? 'empty' : remaining <= 0 ? 'done' : complete > 0 ? 'started' : 'new';
  return {total, answered: complete, remaining, pct: percent(complete, total), next: nxt.v, lines, state};
}

export interface Card {
  id: string;
  kind: 'review' | 'annotate';
  title: string;
  sub: string;
  purpose: string;
  why: string;
  progress: Progress;
  minutes: number;
  paceMeasured: boolean;
  leftText: string;
  href: string;
  cta: string;
  next: string | null;
  lines?: AnnotateLine[];
}

export function cards(ov?: Partial<Overview> | null): Card[] {
  const o = ov ?? {};
  const pace = o.pace;
  const out: Card[] = TASK_INFO.map(t => {
    const raw = o.tasks?.[t.id as keyof NonNullable<Overview['tasks']>];
    const p = taskProgress(raw);
    const n = raw?.next_item_id ?? null;
    return {id: t.id, kind: 'review', title: t.title, sub: t.sub, purpose: t.purpose, why: t.why, progress: p,
      minutes: minutesLeft(t.id, p.remaining, pace), paceMeasured: paceFor(t.id, pace).measured, leftText: leftText(t.id, p.remaining, pace),
      href: reviewHref(t.id, p.remaining ? n : null), cta: ctaText(p.state), next: n};
  });
  const a = annotateSummary(o.annotate ?? null);
  if (a) {
    out.push({id: 'annotate', kind: 'annotate', title: ANNOTATE_INFO.title, sub: ANNOTATE_INFO.sub, purpose: ANNOTATE_INFO.purpose, why: ANNOTATE_INFO.why,
      progress: {total: a.total, answered: a.answered, remaining: a.remaining, pct: a.pct, state: a.state, notSure: 0},
      minutes: minutesLeft('annotate', a.remaining, pace), paceMeasured: paceFor('annotate', pace).measured,
      leftText: leftText('annotate', a.remaining, pace), lines: a.lines, cta: ctaText(a.state),
      href: annotateHref(a.next ? a.next.set : 'pilot', a.next ? a.next.image : null), next: a.next ? a.next.image : null});
  }
  return out;
}

export interface Continue { id: string; href: string; title: string; resumed: boolean; label: string; detail: string }

/** The one big button: the task the person worked on last if it still has work, else the first with work in card order. */
export function pickContinue(ov?: Partial<Overview> | null): Continue | null {
  const list = cards(ov).filter(c => c.progress.remaining > 0);
  if (!list.length) return null;
  const last = ov?.last_task;
  let pick = list.find(c => c.id === last);
  const resumed = !!pick;
  if (!pick) pick = list[0];
  const started = pick.progress.answered > 0;
  return {id: pick.id, href: pick.href, title: pick.title, resumed: resumed && started,
    label: resumed && started ? 'Continue where you left off' : started ? 'Continue' : 'Up next', detail: pick.title + ' – ' + pick.leftText};
}

/** How many tasks still have questions left: the number on the bell in the bottom bar. */
export function tasksWithWork(ov?: Partial<Overview> | null): number {
  return cards(ov).filter(c => c.progress.remaining > 0).length;
}

/** "3 answers this session, in about 2 minutes (1 marked not sure or skipped)." from the review screen's sessionStorage record; '' if none. */
export function sessionText(s: {start?: number; n?: number; notSure?: number} | null, nowMs: number): string {
  if (!s || !num(s.n)) return '';
  const n = num(s.n);
  const mins = Math.max(1, Math.round((num(nowMs) - num(s.start)) / 60000));
  let t = n + (n === 1 ? ' answer' : ' answers') + ' this session, in about ' + mins + (mins === 1 ? ' minute' : ' minutes');
  if (num(s.notSure)) t += ' (' + s.notSure + ' marked not sure or skipped)';
  return t + '.';
}
