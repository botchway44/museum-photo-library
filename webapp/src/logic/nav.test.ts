import {describe, expect, it} from 'vitest';
import {grouped, navEntries} from './nav';

describe('menu sections', () => {
  it('groups into Start, Review tasks, Explore, Trees and (admins only) Admin', () => {
    expect(grouped(navEntries('reviewer', true, null)).map(g => g.title)).toEqual(['Start', 'Review tasks', 'Explore', 'Trees']);
    expect(grouped(navEntries('admin', true, null)).map(g => g.title)).toEqual(['Start', 'Review tasks', 'Explore', 'Trees', 'Admin']);
  });
  it('Face labelling only when the package has it; Find faces only while the admin switch is on', () => {
    const keys = (a: boolean, f: any) => navEntries('reviewer', a, f).map(e => e.key);
    expect(keys(false, null)).not.toContain('annotate');
    expect(keys(true, null)).toContain('annotate');
    expect(keys(true, null)).not.toContain('photosearch');
    expect(keys(true, {photo_search: true})).toContain('photosearch');
  });
  it('only Home and Help are screens of this app; everything else is a classic page link in the same tab', () => {
    const e = navEntries('admin', true, {photo_search: true});
    expect(e.filter(x => x.to).map(x => x.key)).toEqual(['home', 'help']);
    e.filter(x => !x.to).forEach(x => expect(x.legacy).toMatch(/^\/[a-z]+\.html/));
  });
});
