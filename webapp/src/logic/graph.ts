/**
 * Pure logic of the look-alike map: a small deterministic force layout, zoom and pan maths, line styles. TypeScript port of the retired classic graphlogic.js (frozen copy in src/test/oracle)
 * (graph.parity.test.ts runs both on the same graphs and expects identical positions). Nothing here is random: start positions come from a hash of
 * the node id, so the same graph always settles into the same picture. World point (x, y) is drawn at screen (x * k + vx, y * k + vy).
 */
import type {GraphEdge, GraphNode} from './explore';

export const R_NODE = 22, R_CENTER = 30, R_GROUP = 26, MIN_K = 0.15, MAX_K = 4;
const REP = 9000, SPRING = 0.12;
const num = (v: unknown): number => { const n = Number(v); return isFinite(n) ? n : 0; };
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
export function hash(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = (h * 0x01000193) >>> 0; }
  return h >>> 0;
}
type NodeLike = Pick<GraphNode, 'id'> & Partial<GraphNode>;
export const radius = (n?: NodeLike | null): number => (n && n.center ? R_CENTER : n && n.kind && n.kind !== 'photo' ? R_GROUP : R_NODE);
export const restLength = (score: number): number => 175 - 115 * clamp((num(score) - 0.15) / 0.65, 0, 1);

interface P { x: number; y: number; vx: number; vy: number; fixed: boolean }
export interface Layout { pos: Record<string, P>; ids: string[]; links: {a: string; b: string; len: number; w: number}[]; alpha: number; radius: Record<string, number>; steps: number }

export function init(nodes: NodeLike[], edges: Pick<GraphEdge, 'a' | 'b' | 'score'>[], opts: {prev?: Record<string, {x: number; y: number}>} = {}): Layout {
  const prev = opts.prev || {}, pos: Record<string, P> = {}, ids: string[] = [];
  const sorted = nodes.slice().sort((a, b) => (num(a.depth) - num(b.depth)) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const byDepth: Record<number, NodeLike[]> = {};
  sorted.forEach(n => { (byDepth[num(n.depth)] = byDepth[num(n.depth)] || []).push(n); });
  sorted.forEach(n => {
    const d = num(n.depth), ring = byDepth[d], i = ring.indexOf(n), h = hash(n.id);
    let p: {x: number; y: number};
    if (prev[n.id]) p = {x: prev[n.id].x, y: prev[n.id].y};
    else if (n.center) p = {x: 0, y: 0};
    else {
      const r = d === 0 ? 40 + 8 * Math.sqrt(i + 1) : 120 * d + 12 * Math.sqrt(ring.length);
      const a = (i * 2.399963229728653) + (h % 628) / 100;   // golden angle, plus a small push from the id
      p = {x: Math.cos(a) * r, y: Math.sin(a) * r};
    }
    pos[n.id] = {x: p.x, y: p.y, vx: 0, vy: 0, fixed: !!(n.center && !prev[n.id] && sorted.length > 1)};
    ids.push(n.id);
  });
  const known: Record<string, number> = {}, deg: Record<string, number> = {}, links: Layout['links'] = [];
  ids.forEach(i => { known[i] = 1; deg[i] = 0; });
  edges.forEach(e => { if (known[e.a] && known[e.b] && e.a !== e.b) { deg[e.a]++; deg[e.b]++; } });
  edges.forEach(e => { if (known[e.a] && known[e.b] && e.a !== e.b) links.push({a: e.a, b: e.b, len: restLength(e.score), w: (0.5 + 0.5 * clamp(num(e.score), 0, 1)) / Math.sqrt(Math.min(deg[e.a], deg[e.b]))}); });
  return {pos, ids, links, alpha: 1, radius: {}, steps: 0};
}
export function setRadii(state: Layout, nodes: NodeLike[]): Layout { nodes.forEach(n => { state.radius[n.id] = radius(n); }); return state; }

export function step(state: Layout): Layout {
  const ids = state.ids, n = ids.length;
  if (n < 2) { state.alpha *= 0.9; return state; }
  const al = state.alpha;
  for (let i = 0; i < n; i++) {
    const a = state.pos[ids[i]];
    for (let j = i + 1; j < n; j++) {
      const b = state.pos[ids[j]];
      let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy;
      if (d2 > 360000) continue;                           // farther than 600: no push
      if (d2 < 0.01) { dx = ((hash(ids[i] + ids[j]) % 100) - 50) / 50; dy = 0.5; d2 = dx * dx + dy * dy; }
      const d = Math.sqrt(d2);
      let f = REP / d2;                                    // repulsion
      const rA = state.radius[ids[i]] || R_NODE, rB = state.radius[ids[j]] || R_NODE, min = rA + rB + 14;
      if (d < min) f += (min - d) * 0.9;                   // never overlap
      f *= al > 0.3 ? 1 : 0.3 + al;
      dx /= d; dy /= d;
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    }
  }
  state.links.forEach(l => {
    const a = state.pos[l.a], b = state.pos[l.b];
    let dx = b.x - a.x, dy = b.y - a.y;
    const d = Math.sqrt(dx * dx + dy * dy) || 0.01, f = (d - l.len) * SPRING * l.w * al;
    dx /= d; dy /= d;
    a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
  });
  for (let i = 0; i < n; i++) {
    const a = state.pos[ids[i]];
    if (a.fixed) { a.vx = a.vy = 0; continue; }
    a.vx -= a.x * 0.012 * al; a.vy -= a.y * 0.012 * al;      // gentle pull to the middle
    a.vx *= 0.62; a.vy *= 0.62;
    const sp = Math.sqrt(a.vx * a.vx + a.vy * a.vy);
    if (sp > 40) { a.vx *= 40 / sp; a.vy *= 40 / sp; }
    a.x += a.vx; a.y += a.vy;
  }
  state.alpha = Math.max(0, al * 0.985);
  state.steps++;
  return state;
}
export const settled = (state: Layout): boolean => state.alpha < 0.03;
export function run(state: Layout, iterations: number): Layout { for (let i = 0; i < iterations && !settled(state); i++) step(state); return state; }
export function reheat(state: Layout, alpha = 0.5): Layout { state.alpha = Math.max(state.alpha, alpha); return state; }
export function positions(state: Layout): Record<string, {x: number; y: number}> { const o: Record<string, {x: number; y: number}> = {}; state.ids.forEach(i => { o[i] = {x: state.pos[i].x, y: state.pos[i].y}; }); return o; }
export function bounds(state: Layout) {
  let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
  state.ids.forEach(i => {
    const p = state.pos[i], r = (state.radius[i] || R_NODE) + 18;
    minx = Math.min(minx, p.x - r); maxx = Math.max(maxx, p.x + r); miny = Math.min(miny, p.y - r); maxy = Math.max(maxy, p.y + r + 14);
  });
  if (!state.ids.length) return {x: -100, y: -100, w: 200, h: 200};
  return {x: minx, y: miny, w: maxx - minx, h: maxy - miny};
}
export function minDistance(state: Layout): number {
  let m = Infinity;
  for (let i = 0; i < state.ids.length; i++) for (let j = i + 1; j < state.ids.length; j++) {
    const a = state.pos[state.ids[i]], b = state.pos[state.ids[j]];
    m = Math.min(m, Math.hypot(a.x - b.x, a.y - b.y));
  }
  return m;
}

// ---- zoom and pan ----
export interface V { k: number; x: number; y: number }
export const view0 = (): V => ({k: 1, x: 0, y: 0});
export function fit(b: {x: number; y: number; w: number; h: number}, W: number, H: number, pad = 24): V {
  const w = Math.max(1, num(W) - 2 * pad), h = Math.max(1, num(H) - 2 * pad);
  const k = clamp(Math.min(w / Math.max(1, b.w), h / Math.max(1, b.h)), MIN_K, 1.6);
  return {k, x: pad + (w - b.w * k) / 2 - b.x * k, y: pad + (h - b.h * k) / 2 - b.y * k};
}
export function zoomAt(v: V, k2: number, sx: number, sy: number): V {
  const k = clamp(k2, MIN_K, MAX_K), wx = (sx - v.x) / v.k, wy = (sy - v.y) / v.k;
  return {k, x: sx - wx * k, y: sy - wy * k};
}
export const panBy = (v: V, dx: number, dy: number): V => ({k: v.k, x: v.x + dx, y: v.y + dy});
export const toWorld = (v: V, sx: number, sy: number) => ({x: (sx - v.x) / v.k, y: (sy - v.y) / v.k});
export const toScreen = (v: V, x: number, y: number) => ({x: x * v.k + v.x, y: y * v.k + v.y});
export const wheelFactor = (dy: number): number => Math.exp(-clamp(num(dy), -400, 400) * 0.0016);

// ---- how a line looks ----
export const edgeWidth = (score: number): number => Math.round((1 + 5 * clamp((num(score) - 0.2) / 0.6, 0, 1)) * 10) / 10;
const DASH: Record<string, string> = {proposed: '7 5', confirmed: '', rejected: '1.5 5'};
export function edgeStyle(e?: {status?: string; score?: number} | null) {
  const st = e && (e.status === 'confirmed' || e.status === 'rejected') ? e.status : 'proposed';
  const op = st === 'proposed' ? Math.round((0.3 + 0.55 * clamp((num(e && e.score) - 0.2) / 0.5, 0, 1)) * 100) / 100 : 1;
  return {width: edgeWidth(e && e.score ? e.score : 0), dash: DASH[st], cls: 'gedge ' + st, status: st, opacity: op};
}
export function shortLabel(text: string, max = 22): string {
  const t = String(text || '').replace(/\s+/g, ' ').trim();
  return t.length > max ? t.slice(0, max - 1).replace(/\s+\S*$/, m => (m.length > 8 ? '' : m)).trim() + '…' : t;
}
export function neighbours(edges: Pick<GraphEdge, 'a' | 'b'>[], id: string): Record<string, 1> {
  const out: Record<string, 1> = {};
  edges.forEach(e => { if (e.a === id) out[e.b] = 1; else if (e.b === id) out[e.a] = 1; });
  return out;
}
export function edgeLabel(e: GraphEdge, labelOf: (id: string) => string): string {
  const st = e.status === 'confirmed' ? 'confirmed by reviewers' : e.status === 'rejected' ? 'reviewers say different people' : 'suggested by the computer';
  return 'Line between ' + labelOf(e.a) + ' and ' + labelOf(e.b) + ': looks alike (' + num(e.score).toFixed(2) + '), ' + st;
}
