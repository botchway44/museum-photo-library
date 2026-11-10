import {afterEach, describe, expect, it, vi} from 'vitest';
import {cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {gridShape} from '../pages/PagedGrid';
import {Thumb} from '../media/Thumb';
import {ImageTile} from '../media/ImageTile';
import {fakeApi, overview, renderApp} from '../test/helpers';

afterEach(() => cleanup());

const photo = (n: number, extra: Record<string, unknown> = {}) => ({id: 'img' + n, name: n % 2 ? 'Ann Smith' : '', file: 'img' + n + '.jpg', album: n % 2 ? 'Album A' : '', n_faces: 2, thumb: '/media/thumb/img' + n, cat: 'album', ...extra});

describe('picture tiles', () => {
  it('Thumb is lazy, always has width and height, and shows a calm placeholder on error', () => {
    render(<Thumb id="abc" alt="Photograph in the album X" width={480} height={360} />);
    const img = screen.getByAltText('Photograph in the album X');
    expect(img).toHaveAttribute('loading', 'lazy');
    expect(img).toHaveAttribute('width', '480'); expect(img).toHaveAttribute('height', '360');
    expect(img.getAttribute('src')).toBe('/media/thumb/abc');
    fireEvent.error(img);
    expect(screen.getByRole('img', {name: 'Picture not available'})).toBeInTheDocument();
    expect(screen.queryByAltText('Photograph in the album X')).toBeNull();
  });
  it('ImageTile puts the title and the one-line description on the tile, the picture behind', () => {
    const f = vi.fn();
    render(<ImageTile id="x1" alt="Photograph named Ann" title="Ann" desc="3 photographs" onClick={f} />);
    const b = screen.getByRole('button', {name: 'Ann, 3 photographs'});
    expect(within(b).getByAltText('Photograph named Ann')).toBeInTheDocument();
    fireEvent.click(b);
    expect(f).toHaveBeenCalled();
  });
  it('how many tiles fit: columns by width, rows by height, never fewer than one', () => {
    expect(gridShape(1300, 560)).toEqual({cols: 5, rows: 3});
    expect(gridShape(700, 900)).toEqual({cols: 3, rows: 5});
    expect(gridShape(10, 10)).toEqual({cols: 1, rows: 1});
  });
});

describe('Browse', () => {
  it('shows photographs as picture tiles with alt text from the name or the album (never an identity claim) and one Filter button', async () => {
    const get = vi.fn((path: string) => Promise.resolve(path === '/api/browse'
      ? {total: 2, items: [photo(1), photo(2)], has_similar: true, albums: [{name: 'Album A', count: 1}], cats: []} : null));
    renderApp(fakeApi({get: get as never}), '/browse');
    const a = await screen.findByAltText('Photograph named Ann Smith');
    expect(a).toHaveAttribute('loading', 'lazy');
    expect(screen.getByAltText('Photograph')).toBeInTheDocument();
    expect(screen.getAllByRole('button', {name: /^Filter/})).toHaveLength(1);
    expect(screen.queryByRole('combobox', {name: /Album/})).toBeNull();   // filters stay behind the button
  });

  it('a tile opens a popup that calls the name "not checked" and leads to the photograph page', async () => {
    const get = vi.fn((path: string) => Promise.resolve(path === '/api/browse' ? {total: 1, items: [photo(1)], has_similar: true, albums: [], cats: []} : null));
    renderApp(fakeApi({get: get as never}), '/browse');
    await userEvent.click(await screen.findByRole('button', {name: /Ann Smith/}));
    expect(await screen.findByText(/name from the file name, not checked: Ann Smith/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Open the photograph'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Looks closer to…'})).toBeInTheDocument();
  });

  it('the Names view asks for names, not photographs', async () => {
    const get = vi.fn((path: string) => Promise.resolve(path === '/api/browse/people' ? {total: 1, items: [{key: 'ann smith', name: 'Ann Smith', count: 3, thumb: '/media/thumb/img1'}]} : {total: 0, items: []}));
    renderApp(fakeApi({get: get as never}), '/browse?view=people');
    expect(await screen.findByRole('button', {name: /Ann Smith \(name from the file name, not checked\), 3 photographs/})).toBeInTheDocument();
    expect(get.mock.calls.some(c => c[0] === '/api/browse/people')).toBe(true);
  });
});

describe('Menu, notifications and sign out', () => {
  it('the bell is on the right of the bottom bar and opens a right-hand sheet with the tasks waiting; Sign out has a text label', async () => {
    renderApp(fakeApi({ov: overview()}), '/');
    await screen.findByRole('heading', {level: 1});
    const bar = screen.getByRole('navigation', {name: 'Tools'});
    const labels = within(bar).getAllByRole('button').map(b => b.getAttribute('aria-label') || b.textContent);
    expect(labels.indexOf('Help')).toBeGreaterThan(labels.findIndex(l => /Tasks with questions left/.test(l ?? '')) - 1);
    expect(labels[0]).toBe('Back'); expect(labels[1]).toBe('Home');
    expect(within(bar).getByRole('button', {name: 'Sign out'})).toHaveTextContent('Sign out');
    await userEvent.click(within(bar).getByRole('button', {name: /Tasks with questions left/}));
    const sheet = document.querySelector('#notices') as HTMLElement;
    expect(within(sheet).getAllByRole('button', {name: /^Continue:/}).length).toBe(2);   // pair and label have questions left; dup is done, alias empty
    expect(sheet.textContent).not.toContain('Reviewer Two');
  });
  it('says "Nothing waiting" when every task is answered', async () => {
    const ov = overview({tasks: {pair: {total: 2, done: 2, skipped: 0}, label: {total: 0, done: 0, skipped: 0}, dup: {total: 1, done: 1, skipped: 0}, alias: {total: 0, done: 0, skipped: 0}}});
    renderApp(fakeApi({ov}), '/');
    await screen.findByRole('heading', {level: 1});
    await userEvent.click(within(screen.getByRole('navigation', {name: 'Tools'})).getByRole('button', {name: /No tasks with questions left/}));
    await waitFor(() => expect(document.querySelector('#notices-empty')).toHaveTextContent('Nothing waiting'));
  });
  it('the sign-out icon is the leaving-arrow, not a power symbol, anywhere in the app source', async () => {
    const {readFileSync, readdirSync, statSync} = await import('node:fs');
    const {resolve} = await import('node:path');
    const walk = (d: string): string[] => readdirSync(d).flatMap(f => (statSync(resolve(d, f)).isDirectory() ? walk(resolve(d, f)) : [resolve(d, f)]));
    const src = walk(resolve(__dirname, '..')).filter(f => /\.(tsx?|css)$/.test(f) && !/\.test\./.test(f)).map(f => readFileSync(f, 'utf8')).join('\n');
    expect(src).not.toMatch(/IconPower/);
    expect(src).not.toContain('M6.3 6.8a8 8 0 1011.4');
    expect(src).toContain('IconLogout');
  });
});
