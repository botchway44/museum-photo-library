import {describe, expect, it} from 'vitest';
import {appHref, grouped, keyForPath, navEntries} from './nav';

describe('menu sections', () => {
  it('has four sections only: Review, Explore, Family and (admins only) Admin', () => {
    expect(grouped(navEntries('reviewer', true, null)).map(g => g.title)).toEqual(['Review', 'Explore', 'Family']);
    expect(grouped(navEntries('admin', true, null)).map(g => g.title)).toEqual(['Review', 'Explore', 'Family', 'Admin']);
  });
  it('Review has one entry, Tasks (the Tasks page lists every task); Find faces only while the admin switch is on (then in Explore for everyone)', () => {
    const keys = (r: 'admin' | 'reviewer', a: boolean, f: any) => navEntries(r, a, f).map(e => e.key);
    expect(keys('reviewer', true, null)).toContain('tasks');
    expect(keys('reviewer', true, null)).not.toContain('annotate');
    expect(navEntries('reviewer', true, null).filter(e => e.section === 'review')).toHaveLength(1);
    expect(keys('admin', true, null)).not.toContain('photosearch');
    expect(keys('admin', true, {photo_search: true})).toContain('photosearch');
    expect(keys('reviewer', true, {photo_search: true})).toContain('photosearch');
    expect(navEntries('reviewer', true, {photo_search: true}).find(e => e.key === 'photosearch')!.section).toBe('explore');
  });
  it('every entry is a screen of this app (no classic pages are left)', () => {
    const e = navEntries('admin', true, {photo_search: true});
    expect(e.map(x => x.key)).toEqual(['tasks', 'browse', 'graph', 'photosearch', 'family', 'team', 'admin']);
    e.forEach(x => expect(x.to).toMatch(/^\/[a-z]/));
    expect(e.find(x => x.key === 'tasks')!.to).toBe('/tasks');
  });
  it('maps routes to entries and classic hrefs to app routes', () => {
    expect(keyForPath('/review/dup')).toBe('tasks');
    expect(keyForPath('/annotate')).toBe('tasks');
    expect(keyForPath('/tasks')).toBe('tasks');
    expect(keyForPath('/photo/abc')).toBe('browse');
    expect(keyForPath('/family/tree')).toBe('family');
    expect(appHref('/review.html?task=label&item=x%201')).toBe('/app/review/label?item=x%201');
    expect(appHref('/review.html?task=pair')).toBe('/app/review/pair');
    expect(appHref('/browse.html')).toBe('/app/browse');
    expect(appHref('/picturetree.html')).toBe('/app/family/picture');
    expect(appHref('/annotate.html#set=pilot&img=img9')).toBe('/app/annotate?set=pilot&img=img9');
    expect(appHref('/annotate.html')).toBe('/app/annotate');
    expect(appHref('/team.html')).toBe('/app/team');
    expect(appHref('/admin.html')).toBe('/app/admin');
    expect(appHref('/photosearch.html')).toBe('/app/findfaces');
    expect(appHref('/help.html#photosearch')).toBe('/app/help#photosearch');
    expect(appHref('/photo.html?id=a%20b&back=%2Fbrowse')).toBe('/app/photo/a%20b?back=%2Fbrowse');
    expect(appHref('/graph.html?center=img00')).toBe('/app/graph?center=img00');
    expect(appHref('/home.html')).toBe('/app/');
    expect(appHref('/somewhere/else')).toBe('/somewhere/else');
    expect(keyForPath('/annotate')).toBe('tasks');
    expect(keyForPath('/findfaces')).toBe('photosearch');
  });
});
