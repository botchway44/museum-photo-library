/**
 * Pure helpers for the Family screen: the collection (hierarchy), "looks closer to" (picture tree) and the family tree. TypeScript port of the pure
 * half of the retired classic treelogic.js (frozen copy in src/test/oracle) (trees.parity.test.ts runs both). A "looks closer to" branch is the computer's proposal; a family line is something
 * reviewers entered (confirmed only when enough agree) and is never worked out from faces; names from file names are provisional.
 */
export const CONFIRM_MIN = 2;
export const KINDS = [
  {value: 'parent', label: 'is a parent of'}, {value: 'child', label: 'is a child of'},
  {value: 'spouse', label: 'is the spouse of'}, {value: 'sibling', label: 'is a sibling of'},
] as const;
export type RelKind = typeof KINDS[number]['value'];

const num = (v: unknown): number => { const n = Number(v); return isFinite(n) ? n : 0; };
export const plural = (n: unknown, one: string, many?: string): string => num(n) + ' ' + (num(n) === 1 ? one : many || one + 's');

// ---- collection (hierarchy) ----
export interface HNode {
  kind: 'root' | 'folder' | 'nofolder' | 'person' | 'unnamed' | 'photo' | 'face';
  key: string; label: string; thumb: string; id?: string; image?: string; index?: number;
  count_folders?: number; count_people?: number; count_photos?: number; count_faces?: number; n_similar?: number;
  name?: string; name_note?: string; album?: string; file?: string; person?: string; named?: boolean; graph_id?: string;
  query?: Record<string, string | number>; leaf?: boolean;
}
export function countsText(n?: HNode | null): string {
  if (!n) return '';
  const p: string[] = [];
  if (n.kind === 'root') p.push(plural(n.count_folders, 'album'), plural(n.count_people, 'person', 'people'), plural(n.count_photos, 'photograph'), plural(n.count_faces, 'face'));
  else if (n.kind === 'folder' || n.kind === 'nofolder') p.push(plural(n.count_people, 'person', 'people'), plural(n.count_photos, 'photograph'), plural(n.count_faces, 'face'));
  else if (n.kind === 'person' || n.kind === 'unnamed') p.push(plural(n.count_photos, 'photograph'), plural(n.count_faces, 'face'));
  else if (n.kind === 'photo') p.push(plural(n.count_faces, 'face'));
  return p.join(', ');
}
export const kindWord = (n?: HNode | null): string => ({root: 'Collection', folder: 'Album', nofolder: 'No album', person: 'Name', unnamed: 'No name', photo: 'Photograph', face: 'Face'} as Record<string, string>)[n?.kind ?? ''] || '';

// ---- picture tree ----
export const closerText = (score: unknown): string => 'looks closer to (' + num(score).toFixed(2) + ')';
export const closerLine = (parentLabel: string, score: unknown): string => 'looks closer to ' + (parentLabel || '(no name)') + ' (' + num(score).toFixed(2) + ')';
export const closerStatus = (status?: string): string => (status === 'confirmed' ? 'Reviewers agree they are the same person' : status === 'rejected' ? 'Reviewers say they are different people' : 'Suggested by the computer, not checked by reviewers');
export interface PictureState { root: string; branches: number; depth: 1 | 2; rejected: boolean }
export function parsePicture(search: string): PictureState {
  const p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
  const b = Number(p.get('branches')), d = Number(p.get('depth'));
  return {root: (p.get('root') || '').slice(0, 220), branches: b >= 1 && b <= 8 ? Math.floor(b) : 5, depth: d === 1 ? 1 : 2, rejected: p.get('rejected') === '1'};
}
export const pictureQuery = (s: PictureState): Record<string, string | number> => { const o: Record<string, string | number> = {root: s.root, branches: s.branches, depth: s.depth}; if (s.rejected) o.rejected = 1; return o; };

// ---- family tree ----
export interface FamilyState { root: string; depth: number; show: string[] }
export function parseFamily(search: string): FamilyState {
  const p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
  const show = (p.get('show') || '').split(',').filter(x => x === 'proposed' || x === 'confirmed' || x === 'rejected');
  const d = Number(p.get('depth'));
  return {root: (p.get('root') || '').slice(0, 220), depth: d >= 1 && d <= 4 ? Math.floor(d) : 3, show: show.length ? show : ['proposed', 'confirmed']};
}
export const familyQuery = (s: FamilyState): Record<string, string | number> => ({root: s.root, depth: s.depth, show: s.show.join(',')});
export const personFromId = (id: string): string => String(id || '').replace(/^p:/i, '');

export interface FLink {
  id: string | number; a: string; b: string; kind: RelKind; status: 'proposed' | 'confirmed' | 'rejected'; a_label?: string; b_label?: string;
  n_agree?: number; n_disagree?: number; need?: number; mine?: 'agree' | 'disagree' | 'none'; my_id?: number | null; my_note?: string; other_notes?: number; conflict?: boolean;
}
export interface FPerson { key: string; id: string; label: string; thumb: string; count: number; generation: number; root?: boolean }
export const kindLabel = (kind: string): string => KINDS.find(k => k.value === kind)?.label ?? kind;
export const relSentence = (l: Pick<FLink, 'a' | 'b' | 'kind' | 'a_label' | 'b_label'>): string => (l.a_label || l.a) + ' ' + kindLabel(l.kind) + ' ' + (l.b_label || l.b);
export function relStatusText(l: FLink): string {
  const a = num(l.n_agree), d = num(l.n_disagree), need = num(l.need) || CONFIRM_MIN;
  if (l.status === 'confirmed') return 'Confirmed: ' + plural(a, 'reviewer') + ' agree' + (a === 1 ? 's' : '') + ' and nobody disagrees';
  if (l.status === 'rejected') return 'Marked wrong by ' + plural(d, 'reviewer') + ' (nobody says it is right)';
  if (d) return 'Proposed and disputed: ' + a + ' agree, ' + d + ' disagree. It needs ' + need + ' agreeing reviewers and nobody disagreeing to be confirmed.';
  return 'Proposed: ' + plural(a, 'reviewer') + ' so far. It needs ' + need + ' agreeing reviewers to be confirmed.';
}
export const relChip = (s: string): string => (s === 'confirmed' ? 'Confirmed' : s === 'rejected' ? 'Marked wrong' : 'Proposed');
export const mineText = (l: FLink): string => (l.mine === 'agree' ? 'You entered this.' : l.mine === 'disagree' ? 'You said this is wrong.' : 'You have not answered this.');
export function familySummary(f: {counts?: {people: number; links: number; by_status?: Record<string, number>}} | null): string {
  if (!f) return '';
  const c = f.counts || {people: 0, links: 0, by_status: {}}, b = c.by_status || {};
  const parts = [plural(c.people, 'person', 'people'), plural(c.links, 'relationship')];
  if (b.confirmed) parts.push(b.confirmed + ' confirmed');
  if (b.proposed) parts.push(b.proposed + ' proposed');
  if (b.rejected) parts.push(b.rejected + ' marked wrong');
  return parts.join(', ');
}

export const SLOT = 132, ROW = 150, R = 30, MARGIN = 54;
export function familyLayout(people: Pick<FPerson, 'key' | 'generation'>[], links: Pick<FLink, 'a' | 'b' | 'kind'>[]) {
  const rows: Record<number, string[]> = {}, gens: number[] = [];
  people.forEach(p => { const g = num(p.generation); if (!rows[g]) { rows[g] = []; gens.push(g); } rows[g].push(p.key); });
  gens.sort((a, b) => a - b);
  const sib: Record<string, string[]> = {}, spouse: Record<string, string[]> = {};
  links.forEach(l => {
    if (l.kind === 'sibling') { (sib[l.a] = sib[l.a] || []).push(l.b); (sib[l.b] = sib[l.b] || []).push(l.a); }
    if (l.kind === 'spouse') { (spouse[l.a] = spouse[l.a] || []).push(l.b); (spouse[l.b] = spouse[l.b] || []).push(l.a); }
  });
  gens.forEach(g => {
    const r = rows[g], inRow: Record<string, boolean> = {}, placed: Record<string, boolean> = {}, out: string[] = [];
    r.forEach(k => { inRow[k] = true; });
    const partners = (k: string) => (spouse[k] || []).filter(x => inRow[x]);
    r.forEach(k => {
      if (placed[k]) return;
      const comp = [k], seen: Record<string, boolean> = {[k]: true};
      let i = 0;
      while (i < comp.length) { (sib[comp[i]] || []).forEach(x => { if (inRow[x] && !seen[x] && !placed[x]) { seen[x] = true; comp.push(x); } }); i++; }
      const plain = comp.filter(x => !partners(x).length), coupled = comp.filter(x => partners(x).length);
      plain.concat(coupled).forEach(x => {
        if (placed[x]) return;
        placed[x] = true; out.push(x);
        partners(x).forEach(y => { if (!placed[y]) { placed[y] = true; out.push(y); } });
      });
    });
    rows[g] = out;
  });
  let widest = 1;
  gens.forEach(g => { widest = Math.max(widest, rows[g].length); });
  const width = widest * SLOT + 2 * MARGIN, height = gens.length * ROW + 2 * MARGIN - (ROW - 2 * R - 40);
  const pos: Record<string, {x: number; y: number}> = {};
  gens.forEach((g, ri) => { const r = rows[g], x0 = (width - r.length * SLOT) / 2 + SLOT / 2; r.forEach((k, i) => { pos[k] = {x: x0 + i * SLOT, y: MARGIN + R + ri * ROW}; }); });
  return {pos, width, height: Math.max(height, 2 * MARGIN + 2 * R), r: R, gens, rows};
}
export function edgePath(kind: string, pa: {x: number; y: number}, pb: {x: number; y: number}, r = R): {d: string; mx: number; my: number} {
  const dx = pb.x - pa.x, dy = pb.y - pa.y, adjacent = Math.abs(dy) < 1 && Math.abs(dx) <= SLOT * 1.01;
  if (kind === 'parent') {
    if (Math.abs(dy) < 1) { const mid = Math.min(pa.y, pb.y) - r - 34; return {d: 'M' + pa.x + ',' + (pa.y - r) + ' C' + pa.x + ',' + mid + ' ' + pb.x + ',' + mid + ' ' + pb.x + ',' + (pb.y - r), mx: (pa.x + pb.x) / 2, my: mid + 6}; }
    const down = dy > 0, y1 = pa.y + (down ? r : -r), y2 = pb.y + (down ? -r : r), my = (y1 + y2) / 2;
    return {d: 'M' + pa.x + ',' + y1 + ' C' + pa.x + ',' + my + ' ' + pb.x + ',' + my + ' ' + pb.x + ',' + y2, mx: (pa.x + pb.x) / 2, my};
  }
  if (kind === 'spouse' && adjacent) {
    const s = dx > 0 ? 1 : -1;
    return {d: 'M' + (pa.x + s * r) + ',' + pa.y + ' L' + (pb.x - s * r) + ',' + pb.y, mx: (pa.x + pb.x) / 2, my: pa.y - 8};
  }
  const y = Math.min(pa.y, pb.y) - r - (kind === 'spouse' ? 22 : 36);
  return {d: 'M' + pa.x + ',' + (pa.y - r) + ' C' + pa.x + ',' + y + ' ' + pb.x + ',' + y + ' ' + pb.x + ',' + (pb.y - r), mx: (pa.x + pb.x) / 2, my: y + 8};
}
export function lineLook(status: string): {cls: string; width: number; dash: string} {
  if (status === 'confirmed') return {cls: 'fedge confirmed', width: 4, dash: ''};
  if (status === 'rejected') return {cls: 'fedge rejected', width: 3, dash: '2 7'};
  return {cls: 'fedge proposed', width: 3, dash: '9 6'};
}
export const shortLabel = (s: string, n: number): string => { const t = String(s || ''); return t.length > n ? t.slice(0, n - 1) + '…' : t; };
