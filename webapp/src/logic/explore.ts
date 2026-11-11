/**
 * Pure helpers for Browse, the Photo page, "looks closer to" and the map. TypeScript port of the retired classic explorelogic.js (frozen copy in src/test/oracle) (same
 * parsing, same query building, same limits; explore.parity.test.ts runs both). Wording comes from strings.ts. A link is a PROPOSAL, never an
 * identity, and a name from a file name is provisional.
 */
import {S} from '../strings';

const E = S.explore;
export const CHAIN_MAX = 8;
export const VIEWS = ['photos', 'people', 'folders'] as const;
export type View = typeof VIEWS[number];

const num = (v: unknown): number => { const n = Number(v); return isFinite(n) ? n : 0; };
export const scoreText = (score: unknown): string => 'looks alike (' + num(score).toFixed(2) + ')';
export const displayName = (it?: {name?: string} | null): string => (it && it.name ? it.name : E.noName);
export const titleOf = (it?: {name?: string; file?: string; label?: string} | null): string => (it && (it.name || it.file || it.label) ? (it.name || it.label || it.file)! : E.noName);

export function answerText(answer?: string, mine?: string): string {
  const a = answer === 'same' ? E.answer.agree_same : answer === 'different' ? E.answer.agree_diff : E.answer.none;
  const m = mine === 'same' ? E.answer.youSame : mine === 'different' ? E.answer.youDiff : mine === 'unsure' ? E.answer.youUnsure : '';
  return m ? a + '. ' + m + '.' : a + '.';
}
export const statusText = (status?: string): string => (status === 'confirmed' ? E.status.confirmed : status === 'rejected' ? E.status.rejected : E.status.proposed);

export interface ChainEntry { id: string; label: string }
export function chainPush<T extends ChainEntry>(chain: T[], entry: T): T[] {
  const c = (chain || []).slice();
  for (let i = 0; i < c.length; i++) if (c[i].id === entry.id) return c.slice(0, i + 1);
  c.push(entry);
  while (c.length > CHAIN_MAX) c.splice(1, 1);   // keep where you started and the latest steps
  return c;
}
export const chainTrim = <T,>(chain: T[], index: number): T[] => (chain || []).slice(0, Math.max(1, Math.min(chain.length, index + 1)));

// ---- Browse state <-> URL ----
export interface BrowseState { view: View; q: string; album: string; cat: string; person: string; has: boolean }
export function parseBrowse(search: string): BrowseState {
  const p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
  const v = p.get('view') as View | null;
  return {view: v && VIEWS.includes(v) ? v : 'photos', q: (p.get('q') || '').slice(0, 100), album: (p.get('album') || '').slice(0, 200), cat: (p.get('cat') || '').slice(0, 20),
    person: (p.get('person') || '').slice(0, 200), has: p.get('has') === '1'};
}
export function browseQuery(s: BrowseState, offset?: number, limit?: number): Record<string, string | number> {
  const o: Record<string, string | number> = {};
  if (s.q) o.q = s.q;
  if (s.album) o.album = s.album;
  if (s.cat) o.cat = s.cat;
  if (s.person) o.person = s.person;
  if (s.has) o.has_suggestions = 1;
  if (offset) o.offset = offset;
  if (limit) o.limit = limit;
  return o;
}
/** Address inside the app (router path), e.g. /browse?person=ann. */
export function browseHref(s: Partial<BrowseState>): string {
  const p = new URLSearchParams();
  if (s.view && s.view !== 'photos') p.set('view', s.view);
  if (s.q) p.set('q', s.q);
  if (s.album) p.set('album', s.album);
  if (s.cat) p.set('cat', s.cat);
  if (s.person) p.set('person', s.person);
  if (s.has) p.set('has', '1');
  const t = p.toString();
  return '/browse' + (t ? '?' + t : '');
}
export const photoHref = (id: string, back?: string): string => '/photo/' + encodeURIComponent(id) + (back ? '?back=' + encodeURIComponent(back) : '');
/** A safe "back" target: only a Browse, map, Find faces or Family screen of this app. */
export function safeBack(v: unknown): string {
  const s = String(v || '');
  return /^\/(browse|graph|findfaces|family(\/[a-z]+)?)(\?[A-Za-z0-9%_.~=&+:\-]*)?$/.test(s) ? s : '/browse';
}

export interface GraphState { center: string; depth: 1 | 2; min: number; album: string; show: string[] }
export const GRAPH_DEFAULTS: GraphState = {center: '', depth: 1, min: 0.3, album: '', show: ['proposed', 'confirmed', 'rejected']};
export function graphHref(center?: string, o: Partial<GraphState> = {}): string {
  const p = new URLSearchParams();
  if (center) p.set('center', center);
  if (o.depth && Number(o.depth) !== 1) p.set('depth', String(o.depth));
  if (o.album) p.set('album', o.album);
  if (o.min !== undefined && o.min !== null && String(o.min) !== '' && num(o.min) !== GRAPH_DEFAULTS.min) p.set('min', String(num(o.min)));
  if (o.show && o.show.join(',') !== GRAPH_DEFAULTS.show.join(',')) p.set('show', o.show.join(','));
  const t = p.toString();
  return '/graph' + (t ? '?' + t : '');
}
export function parseGraph(search: string): GraphState {
  const p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
  const d = Number(p.get('depth')), m = p.get('min') === null ? GRAPH_DEFAULTS.min : Number(p.get('min'));
  const show = (p.get('show') || '').split(',').filter(x => x === 'proposed' || x === 'confirmed' || x === 'rejected');
  return {center: (p.get('center') || '').slice(0, 220), depth: d === 2 ? 2 : 1, min: isFinite(m) ? Math.max(0, Math.min(0.95, Math.round(m * 100) / 100)) : GRAPH_DEFAULTS.min,
    album: (p.get('album') || '').slice(0, 200), show: show.length ? show : GRAPH_DEFAULTS.show.slice()};
}
export function graphQuery(s: GraphState): Record<string, string | number> {
  const o: Record<string, string | number> = {depth: s.depth, min_score: s.min, show: s.show.join(',')};
  if (s.center) o.center = s.center;
  if (s.album) o.album = s.album;
  return o;
}
export const isGroupId = (id: unknown): boolean => /^[pa]:/.test(String(id || ''));

export function gridMove(i: number, key: string, cols: number, n: number): number {
  if (n <= 0) return -1;
  const c = Math.max(1, cols | 0);
  let j = i;
  if (key === 'ArrowRight') j = i + 1; else if (key === 'ArrowLeft') j = i - 1; else if (key === 'ArrowDown') j = i + c; else if (key === 'ArrowUp') j = i - c;
  else if (key === 'Home') j = 0; else if (key === 'End') j = n - 1; else return i;
  return Math.max(0, Math.min(n - 1, j));
}
export const faceStep = (i: number, delta: number, n: number): number => (n > 0 ? (((i + delta) % n) + n) % n : 0);

// ---- flag / comment ----
export const REASONS = E.reasons.map(([value, label]) => ({value, label}));
export const reasonLabel = (v: string): string => REASONS.find(r => r.value === v)?.label ?? E.legacyReasons[v] ?? 'Something else';
export const reasonOptions = (current: string) => (E.legacyReasons[current] ? [...REASONS, {value: current, label: E.legacyReasons[current]}] : REASONS);
export function flagBody(comment: string, flag: boolean, reason: string, note: string) {
  return {comment: String(comment || '').slice(0, 2000), flag: !!flag, flag_note: flag ? String(note || '').slice(0, 1000) : '', flag_extra: flag ? String(reason || 'other').slice(0, 100) : ''};
}

// ---- map messages ----
export interface GraphData {
  nodes: GraphNode[]; edges: GraphEdge[]; available?: boolean; truncated?: boolean; omitted_nodes?: number; level?: string;
  counts?: {nodes: number; edges: number; by_status?: Record<string, number>};
}
export interface GraphNode { id: string; label: string; kind: 'photo' | 'person' | 'album'; thumb: string; depth?: number; center?: boolean; count?: number; albums?: string[]; album?: string; file?: string; named?: boolean; name_note?: string }
export interface GraphEdge { a: string; b: string; score: number; status: 'proposed' | 'confirmed' | 'rejected'; n?: number }
export const truncationText = (g: GraphData | null): string => (!g || !g.truncated ? '' : S.map.truncated(g.counts ? g.counts.nodes : 0, g.omitted_nodes || 0));
export function graphSummary(g: GraphData | null): string {
  if (!g) return '';
  const c = g.counts || {nodes: 0, edges: 0, by_status: {}}, bs = c.by_status || {};
  return S.map.summary(c.nodes, g.level === 'group' ? 'names and albums' : 'photographs', c.edges, bs.confirmed || 0, bs.rejected || 0);
}
export const emptyGraphText = (g: GraphData | null): string => (g && g.available === false ? S.map.noLinks : S.map.noLines);
