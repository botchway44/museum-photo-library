/**
 * Name matching for the name combobox (pure, no DOM). TypeScript port of the retired classic namematch.js (frozen copy in src/test/oracle), same rules and same output
 * (src/names/nameMatch.parity.test.ts runs the old module and this one on the same inputs).
 *  fold(s)    case, accent and punctuation insensitive key ("Zoe  O'Neil-Smith" -> "zoe oneil smith")
 *  tidy(s)    trims and collapses whitespace only; the spelling is kept exactly as typed
 *  prepare    [{name, count}] -> entries with a folded key and words
 *  rank       prefix matches first, then word-start matches, then other substring matches; ties by number of photographs, then alphabetical
 *  status     {state: 'empty'|'known'|'new', hint}; hint = a near match (case, accents, punctuation, title, nickname, one edit), never applied automatically
 * Nothing here corrects or merges names.
 */
import {nameTables as T} from './nicknames.generated';

export interface KnownName { name: string; count: number }
export interface Entry extends KnownName { fold: string; words: string[] }
export interface Ranked { name: string; count: number; kind: 0 | 1 | 2 }
export interface RankResult extends Array<Ranked> { total: number }
export interface Status { state: 'empty' | 'known' | 'new'; hint: KnownName | null }

const stripAccents = (s: unknown): string => String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '');
export const fold = (s: unknown): string => stripAccents(s).toLowerCase().replace(/['’]/g, '').replace(/[^a-z0-9Ͱ-￿]+/g, ' ').trim().replace(/\s+/g, ' ');
export const tidy = (s: unknown): string => String(s ?? '').replace(/\s+/g, ' ').trim();
export const plural = (n: number): string => n + ' photograph' + (n === 1 ? '' : 's');

export function prepare(list: KnownName[] | null | undefined): Entry[] {
  return (list ?? []).map(n => {
    const f = fold(n.name);
    return {name: n.name, count: n.count | 0, fold: f, words: f ? f.split(' ') : []};
  });
}

/* kind 0 = whole name starts with the query, 1 = every query word starts some word of the name, 2 = every query word occurs inside the name */
function kindOf(e: Entry, qf: string, qw: string[]): number {
  if (!qf) return 2;
  if (e.fold.indexOf(qf) === 0) return 0;
  if (qw.every(t => e.words.some(w => w.indexOf(t) === 0))) return 1;
  if (e.fold.indexOf(qf) >= 0 || qw.every(t => e.fold.indexOf(t) >= 0)) return 2;
  return -1;
}

export function rank(entries: Entry[], q: string, limit = 0): RankResult {
  const qf = fold(q), qw = qf ? qf.split(' ') : [];
  let out: {e: Entry; kind: number}[] = [];
  entries.forEach(e => { const k = kindOf(e, qf, qw); if (k >= 0) out.push({e, kind: k}); });
  out.sort((a, b) => {
    if (a.kind !== b.kind) return a.kind - b.kind;
    if (a.e.count !== b.e.count) return b.e.count - a.e.count;
    if (a.e.fold !== b.e.fold) return a.e.fold < b.e.fold ? -1 : 1;
    return a.e.name < b.e.name ? -1 : a.e.name > b.e.name ? 1 : 0;
  });
  const total = out.length;
  if (limit) out = out.slice(0, limit);
  const res = out.map(o => ({name: o.e.name, count: o.e.count, kind: o.kind as 0 | 1 | 2})) as RankResult;
  res.total = total;
  return res;
}

// ---- near match (port of cv_experiments/namehint.py and the helpers of cv_experiments/aliases.py it uses)
const TITLES = new Set(T.titles);
const has = (o: object, k: string): boolean => Object.prototype.hasOwnProperty.call(o, k);

function dl(a: string, b: string): number {
  const la = a.length, lb = b.length, d: number[][] = [];
  for (let i = 0; i <= la; i++) { d.push(new Array(lb + 1).fill(0)); d[i][0] = i; }
  for (let j = 0; j <= lb; j++) d[0][j] = j;
  for (let i = 1; i <= la; i++) for (let j = 1; j <= lb; j++) {
    const c = a[i - 1] === b[j - 1] ? 0 : 1;
    d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c);
    if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
  }
  return d[la][lb];
}
const formal = (tok: string): string[] => (has(T.forms, tok) ? T.forms[tok] : [tok]);
function nickEq(a: string, b: string): boolean {
  if (a === b) return false;
  const fa = formal(a), fb = formal(b), shared = fa.some(x => fb.indexOf(x) >= 0);
  return shared && (has(T.forms, a) || has(T.forms, b));
}
function tokMatch(a: string, b: string): string {
  if (a === b) return 'eq';
  if ((a.length === 1 || b.length === 1) && a[0] === b[0]) return 'init';
  if (nickEq(a, b)) return 'nick';
  return '';
}
const fuzzy = (a: string, b: string): boolean => Math.min(a.length, b.length) >= T.fuzzy_min_len && a !== b && dl(a, b) <= 1;
function restCompatible(ra: string[], rb: string[]): boolean {
  const short = ra.length <= rb.length ? ra : rb, long_ = ra.length <= rb.length ? rb : ra;
  let j = 0;
  for (let i = 0; i < short.length; i++) {
    while (j < long_.length && !tokMatch(short[i], long_[j])) j++;
    if (j === long_.length) return false;
    j++;
  }
  return true;
}
function parts(s: string): {toks: string[]; suffix: string} {
  const key = stripAccents(s).toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  const m = /^(.*?)\s*\(([^()]*)\)\s*$/.exec(key);
  const main = m ? m[1] : key;
  const toks = main.replace(/[^\w\s']/g, ' ').replace(/_/g, ' ').split(/\s+/).filter(Boolean);
  let suffix = '';
  const out: string[] = [];
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i].replace(/^'+|'+$/g, '');
    if (!t) continue;
    if (i === 0 && TITLES.has(t) && toks.length > 1) continue;
    if (has(T.suffix, t) && i === toks.length - 1 && out.length) { suffix = T.suffix[t]; continue; }
    out.push(t);
  }
  return {toks: out, suffix};
}

export function nearScore(typed: string, known: string): number | null {
  const a = parts(typed), b = parts(known);
  if (a.toks.length < 2 || b.toks.length < 2 || (a.suffix && b.suffix && a.suffix !== b.suffix)) return null;
  const ga = a.toks.slice(0, -1), gb = b.toks.slice(0, -1), sa = a.toks[a.toks.length - 1], sb = b.toks[b.toks.length - 1];
  let score = 0;
  if (sa !== sb) { if (!fuzzy(sa, sb)) return null; score += 1; }
  if (ga[0] !== gb[0]) { if (!(tokMatch(ga[0], gb[0]) || fuzzy(ga[0], gb[0]))) return null; score += 1; }
  if (!restCompatible(ga.slice(1), gb.slice(1))) return null;
  if (ga.length !== gb.length) score += 1;
  return score;
}

export function status(entries: Entry[], typed: string): Status {
  const t = tidy(typed);
  if (!t) return {state: 'empty', hint: null};
  const exact = entries.some(e => e.name === t);
  let best: {s: number; e: Entry} | null = null;
  if (t.length >= 4) entries.forEach(e => {
    if (e.name === t) return;
    const s = nearScore(t, e.name);
    if (s === null) return;
    if (!best || s < best.s || (s === best.s && (e.count > best.e.count || (e.count === best.e.count && e.name < best.e.name)))) best = {s, e};
  });
  const b = best as {s: number; e: Entry} | null;
  return {state: exact ? 'known' : 'new', hint: !exact && b ? {name: b.e.name, count: b.e.count} : null};
}
