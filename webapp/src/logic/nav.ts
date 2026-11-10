/**
 * The menu: which sections and screens exist, and where each one lives right now.
 * `to` = a screen already built in this app (router path); `legacy` = still the classic page, opened in the same tab.
 * When a screen is migrated, move its entry from `legacy` to `to`: nothing else changes. Port of applogic.navItems.
 */
import type {Role} from '../api/types';
import {reviewHref, TASK_INFO, EXPLORE_INFO} from './home';

export type SectionId = 'main' | 'tasks' | 'explore' | 'trees' | 'admin';

export interface NavEntry {
  key: string;
  label: string;
  section: SectionId;
  to?: string;
  legacy?: string;
}

export const SECTION_TITLES: Record<SectionId, string> = {
  main: 'Start',
  tasks: 'Review tasks',
  explore: 'Explore',
  trees: 'Trees',
  admin: 'Admin',
};

export function navEntries(role: Role, hasAnnotate: boolean, features?: {photo_search?: boolean} | null): NavEntry[] {
  const e: NavEntry[] = [{key: 'home', label: 'Home', section: 'main', to: '/'}];
  TASK_INFO.forEach(t => e.push({key: 'task:' + t.id, label: t.title, section: 'tasks', legacy: reviewHref(t.id)}));
  if (hasAnnotate) e.push({key: 'annotate', label: 'Face labelling', section: 'tasks', legacy: '/annotate.html'});
  const title = (id: string) => EXPLORE_INFO.find(x => x.id === id)?.title ?? id;
  e.push({key: 'browse', label: title('browse'), section: 'explore', legacy: '/browse.html'});
  e.push({key: 'graph', label: title('graph'), section: 'explore', legacy: '/graph.html'});
  if (features?.photo_search) e.push({key: 'photosearch', label: 'Find faces', section: 'explore', legacy: '/photosearch.html'});   // only while an admin has switched it on
  e.push({key: 'hierarchy', label: title('hierarchy'), section: 'trees', legacy: '/hierarchy.html'});
  e.push({key: 'picturetree', label: title('picturetree'), section: 'trees', legacy: '/picturetree.html'});
  e.push({key: 'family', label: title('family'), section: 'trees', legacy: '/family.html'});
  e.push({key: 'help', label: 'Help', section: 'main', to: '/help'});
  if (role === 'admin') {
    e.push({key: 'team', label: 'Team', section: 'admin', legacy: '/team.html'});
    e.push({key: 'admin', label: 'Admin', section: 'admin', legacy: '/admin.html'});
  }
  return e;
}

export function grouped(entries: NavEntry[]): {section: SectionId; title: string; items: NavEntry[]}[] {
  const order: SectionId[] = ['main', 'tasks', 'explore', 'trees', 'admin'];
  return order
    .map(s => ({section: s, title: SECTION_TITLES[s], items: entries.filter(x => x.section === s)}))
    .filter(g => g.items.length);
}
