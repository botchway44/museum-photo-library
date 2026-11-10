import {describe, expect, it} from 'vitest';
import {appHref, grouped, keyForPath, navEntries} from './nav';

describe('menu sections', () => {
  it('has four sections only: Review, Explore, Family and (admins only) Admin', () => {
    expect(grouped(navEntries('reviewer', true, null)).map(g => g.title)).toEqual(['Review', 'Explore', 'Family']);
    expect(grouped(navEntries('admin', true, null)).map(g => g.title)).toEqual(['Review', 'Explore', 'Family', 'Admin']);
  });
  it('Face labelling only when the package has it; Find faces only for admins while the switch is on', () => {
    const keys = (r: 'admin' | 'reviewer', a: boolean, f: any) => navEntries(r, a, f).map(e => e.key);
    expect(keys('reviewer', false, null)).not.toContain('annotate');
    expect(keys('reviewer', true, null)).toContain('annotate');
    expect(keys('admin', true, null)).not.toContain('photosearch');
    expect(keys('admin', true, {photo_search: true})).toContain('photosearch');
    expect(keys('reviewer', true, {photo_search: true})).not.toContain('photosearch');
  });
  it('no entry says Classic any more for ported screens; the rest are classic pages in the same tab', () => {
    const e = navEntries('admin', true, {photo_search: true});
    expect(e.filter(x => x.to).map(x => x.key)).toEqual(['task:pair', 'task:label', 'task:dup', 'task:alias', 'browse', 'graph', 'family']);
    expect(e.filter(x => !x.to).map(x => x.key)).toEqual(['annotate', 'team', 'admin', 'photosearch']);
    e.filter(x => !x.to).forEach(x => expect(x.legacy).toMatch(/^\/[a-z]+\.html/));
  });
  it('maps routes to entries and classic hrefs to app routes', () => {
    expect(keyForPath('/review/dup')).toBe('task:dup');
    expect(keyForPath('/photo/abc')).toBe('browse');
    expect(keyForPath('/family/tree')).toBe('family');
    expect(appHref('/review.html?task=label&item=x%201')).toBe('/app/review/label?item=x%201');
    expect(appHref('/review.html?task=pair')).toBe('/app/review/pair');
    expect(appHref('/browse.html')).toBe('/app/browse');
    expect(appHref('/picturetree.html')).toBe('/app/family/picture');
    expect(appHref('/annotate.html#set=pilot')).toBe('/annotate.html#set=pilot');
  });
});
