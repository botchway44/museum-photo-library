/**
 * The menu: four sections only (Review, Explore, Family, Admin). Help, Home and Settings live in the bottom bar.
 * `to` = a screen of this app (router path); `legacy` = still the classic page, opened in the same tab (Face labelling, Team, Admin, Find faces).
 * Photo page: reached from Browse. Hierarchy, Picture tree and Family tree are tabs of the one Family screen.
 */
import type {Role} from '../api/types';
import {S} from '../strings';
import {TASK_INFO} from './home';

export type SectionId = 'review' | 'explore' | 'family' | 'admin';

export interface NavEntry {
  key: string;
  label: string;
  section: SectionId;
  to?: string;
  legacy?: string;
}

export const SECTION_TITLES: Record<SectionId, string> = {review: S.nav.review, explore: S.nav.explore, family: S.nav.family, admin: S.nav.admin};

export function navEntries(role: Role, hasAnnotate: boolean, features?: {photo_search?: boolean} | null): NavEntry[] {
  const e: NavEntry[] = [];
  TASK_INFO.forEach(t => e.push({key: 'task:' + t.id, label: t.title, section: 'review', to: '/review/' + t.id}));
  if (hasAnnotate) e.push({key: 'annotate', label: 'Face labelling', section: 'review', legacy: '/annotate.html'});
  e.push({key: 'browse', label: 'Browse', section: 'explore', to: '/browse'});
  e.push({key: 'graph', label: 'Look-alike map', section: 'explore', to: '/graph'});
  e.push({key: 'family', label: 'Family', section: 'family', to: '/family'});
  if (role === 'admin') {
    e.push({key: 'team', label: 'Team', section: 'admin', legacy: '/team.html'});
    e.push({key: 'admin', label: 'Admin', section: 'admin', legacy: '/admin.html'});
    if (features?.photo_search) e.push({key: 'photosearch', label: 'Find faces', section: 'admin', legacy: '/photosearch.html'});   // only while an admin has switched it on
  }
  return e;
}

export function grouped(entries: NavEntry[]): {section: SectionId; title: string; items: NavEntry[]}[] {
  const order: SectionId[] = ['review', 'explore', 'family', 'admin'];
  return order.map(s => ({section: s, title: SECTION_TITLES[s], items: entries.filter(x => x.section === s)})).filter(g => g.items.length);
}

/** Which menu entry a router path belongs to (for the highlighted item and the screen title). */
export function keyForPath(path: string): string {
  let m = /^\/review\/([a-z]+)/.exec(path);
  if (m) return 'task:' + m[1];
  if (path.startsWith('/browse') || path.startsWith('/photo')) return 'browse';
  if (path.startsWith('/graph')) return 'graph';
  if (path.startsWith('/family') || path === '/hierarchy' || path === '/picturetree') return 'family';
  m = null;
  return '';
}

/** Where an old classic address now lives in this app (tiles and links built from the classic hrefs). Anything else is returned unchanged. */
export function appHref(href: string): string {
  const m = /^\/?(review|browse|graph|hierarchy|picturetree|family|photo)\.html(?:\?(.*))?$/.exec(href);
  if (!m) return href;
  const p = new URLSearchParams(m[2] ?? '');
  switch (m[1]) {
    case 'review': return '/app/review/' + (p.get('task') || 'pair') + (p.get('item') ? '?item=' + encodeURIComponent(p.get('item')!) : '');
    case 'browse': return '/app/browse';
    case 'graph': return '/app/graph' + (m[2] ? '?' + m[2] : '');
    case 'hierarchy': return '/app/family/hierarchy' + (m[2] ? '?' + m[2] : '');
    case 'picturetree': return '/app/family/picture' + (m[2] ? '?' + m[2] : '');
    case 'family': return '/app/family/tree' + (m[2] ? '?' + m[2] : '');
    default: return '/app/photo/' + encodeURIComponent(p.get('id') || '');
  }
}
