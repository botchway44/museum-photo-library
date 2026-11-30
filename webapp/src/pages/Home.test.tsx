import {describe, expect, it, vi} from 'vitest';
import {screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {ADMIN, fakeApi, me, overview, renderApp} from '../test/helpers';
import {greeting} from './Home';
import {layoutFor} from './Pager';
import {isFeature, rowsFor} from '../layout/MosaicGrid';

describe('Home', () => {
  it('greeting by hour', () => {
    expect(greeting('Ann', 9)).toBe('Good morning, Ann');
    expect(greeting('Ann', 12)).toBe('Good afternoon, Ann');
    expect(greeting('Ann', 20)).toBe('Good evening, Ann');
  });

  it('shows, on the Tasks page, a tile per task with the person’s own progress, the why line, the estimate and the right link', async () => {
    renderApp(fakeApi(), '/tasks');
    await waitFor(() => expect(document.querySelector('.mg [data-task]')).not.toBeNull());
    const pair = document.querySelector('[data-task="pair"]') as HTMLAnchorElement;
    expect(within(pair).getByRole('heading', {name: 'Same person?'})).toBeInTheDocument();
    expect(pair).toHaveAttribute('href', '/review/pair?item=P7');
    expect(pair).toHaveTextContent('3 of 12 answered');
    expect(pair).toHaveTextContent('1 not sure or skipped');
    expect(pair).not.toHaveTextContent('…');
    // the full reason and the estimate are in the About popup (never cut off with an ellipsis)
    (document.querySelector('[data-info="pair"]') as HTMLButtonElement).click();
    const pop = await screen.findByText('The computer thinks these two faces may be the same person. Your answer tells us whether it is right.');
    expect(pop).toBeInTheDocument();
    expect(document.getElementById('about-pop')).toHaveTextContent('9 left, about 4 minutes at a typical pace of 25 seconds each');
    const dup = document.querySelector('[data-task="dup"]') as HTMLAnchorElement;
    expect(dup).toHaveTextContent('All answered');
    expect(dup).toHaveAttribute('href', '/review/dup');
    expect(dup).toHaveAttribute('aria-label', 'Look back at your answers: Same photograph?');
    expect(document.querySelector('[data-task="alias"]')).toHaveTextContent('Nothing to do here yet.');
  });

  it('the big button goes to the next unanswered item of the last task, with welcome-back wording', async () => {
    const first = renderApp(fakeApi({ov: overview({last_task: 'label'})}), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    const btn = document.querySelector('#btn-continue');
    expect(btn).toHaveAttribute('href', '/review/label?item=L1');
    first.unmount();
    renderApp(fakeApi({ov: overview({last_task: 'pair'})}), '/');
    expect(await screen.findByText('Welcome back')).toBeInTheDocument();
  });

  it('the bell in the bottom bar counts tasks that still have questions', async () => {
    renderApp(fakeApi(), '/');
    expect(await screen.findByRole('button', {name: 'Tasks with questions left: 2'})).toBeInTheDocument();
  });

  it('a Team tile appears for administrators only', async () => {
    const a = renderApp(fakeApi({meValue: me(ADMIN)}), '/');
    await screen.findByRole('heading', {level: 1, name: /The Boss/});
    expect(document.querySelector('[data-task="team"]')).not.toBeNull();
    a.unmount();
    renderApp(fakeApi(), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    expect(document.querySelector('[data-task="team"]')).toBeNull();
  });

  it('face labelling appears when the package has it, with its passes', async () => {
    const ann = {sets: [{name: 'pilot', total: 4, complete: 1, remaining: 3, next_image_id: 'img9', blind: {total: 2, done: 1, skipped: 0}, assisted: {total: 4, done: 1, skipped: 0}}]};
    renderApp(fakeApi({ov: overview({annotate: ann})}), '/tasks');
    await waitFor(() => expect(document.querySelector('.mg [data-task]')).not.toBeNull());
    const t = document.querySelector('[data-task="annotate"]') as HTMLAnchorElement;
    expect(t).toHaveAttribute('href', '/annotate?set=pilot&img=img9');
    (document.querySelector('[data-info="annotate"]') as HTMLButtonElement).click();
    await waitFor(() => expect(document.getElementById('about-pop')).toHaveTextContent('Draw a box'));
    expect(document.getElementById('about-pop')).toHaveTextContent('First pass, without suggestions: 1 of 2');
  });

  it('no package: says so plainly; an error offers Try again', async () => {
    const a = renderApp(fakeApi({ov: overview({package_id: null})}), '/');
    expect(await screen.findByText(/No photographs have been loaded/)).toBeInTheDocument();
    a.unmount();
    const overviewFn = vi.fn().mockRejectedValueOnce(new Error('boom')).mockResolvedValue(overview());
    renderApp(fakeApi({overview: overviewFn}), '/');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load your tasks: boom');
    await userEvent.click(screen.getByRole('button', {name: 'Try again'}));
    expect(await screen.findByRole('heading', {level: 1, name: /Reviewer One/})).toBeInTheDocument();
  });

  it('pages tiles by window shape: portrait 2x2, narrow landscape 2, tablet landscape 3, desktop 4', () => {
    expect(layoutFor(800, 1280)).toEqual({cols: 2, rows: 2});
    expect(layoutFor(768, 1024)).toEqual({cols: 2, rows: 2});
    expect(layoutFor(880, 600)).toEqual({cols: 2, rows: 1});
    expect(layoutFor(1024, 768)).toEqual({cols: 3, rows: 1});
    expect(layoutFor(1366, 768)).toEqual({cols: 4, rows: 1});
  });

  it('every Tasks tile has a photograph chosen by the server (cropped around its face), a drawing when it has none, and no progress ring', async () => {
    const covers = {pair: {id: 'c1', thumb: '/media/thumb/c1', focus: {x: 31.5, y: 22}}, browse: {id: 'c2', thumb: '/media/thumb/c2', focus: null}};
    renderApp(fakeApi({ov: overview({covers})}), '/tasks');
    await waitFor(() => expect(document.querySelector('.mg [data-task]')).not.toBeNull());
    const pair = document.querySelector('[data-task="pair"]') as HTMLElement;
    const img = pair.querySelector('img.thumb-img') as HTMLImageElement;
    expect(img).toHaveAttribute('src', '/media/thumb/c1');
    expect(img).toHaveAttribute('loading', 'lazy');
    expect(img).toHaveAttribute('width');
    expect(img).toHaveAttribute('alt', 'A photograph from the museum collection');
    expect(img.style.objectPosition).toBe('31.5% 22%');
    expect(document.querySelector('[data-task="label"] img.thumb-img')).toBeNull();           // no cover for this tile (nothing unrelated to its questions was left)
    expect(document.querySelector('[data-task="label"] .tile-illu')).not.toBeNull();         // so it shows a drawing, never an empty slab
    expect(document.querySelector('.tile-ring, .tile-ringbox')).toBeNull();
    expect(document.body.textContent).not.toContain('…');                                      // no description is cut off with an ellipsis
  });

  it('Home is a mosaic of features only: Tasks is the large feature tile, no task tile is on Home, and the covers are the server-chosen ones', async () => {
    const covers = {pair: {id: 'c1', thumb: '/media/thumb/c1', focus: {x: 31.5, y: 22}}, browse: {id: 'c2', thumb: '/media/thumb/c2', focus: null}};
    renderApp(fakeApi({ov: overview({covers})}), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    const tiles = Array.from(document.querySelectorAll('.mg-item [data-task]')).map(t => t.getAttribute('data-task'));
    expect(tiles).toEqual(['tasks', 'browse', 'graph', 'family', 'help']);
    expect(document.querySelector('.mg-item:first-child')).toHaveClass('mg-feature');
    expect(document.querySelectorAll('.mg-feature')).toHaveLength(1);
    expect(document.querySelector('[data-task="tasks"]')).toHaveAttribute('href', '/tasks');
    expect(document.querySelector('[data-task="tasks"]')).toHaveTextContent('2 tasks with questions left');
    expect((document.querySelector('[data-task="tasks"] img.thumb-img') as HTMLImageElement).getAttribute('src')).toBe('/media/thumb/c1');   // the cover of the first task with work
    expect(document.querySelector('.mg [data-task="pair"]')).toBeNull();
    expect(document.querySelector('[data-task="browse"] img.thumb-img')).not.toBeNull();
    expect(document.querySelector('[data-task="graph"] .tile-illu')).not.toBeNull();
  });

  it('Find faces has a tile only while the administrator switch is on; Help always has one', async () => {
    renderApp(fakeApi({packageInfo: () => Promise.resolve({package_id: 'pkg1', counts: {}, features: {photo_search: true}})}), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    expect(document.querySelector('[data-task="findfaces"]')).toHaveAttribute('href', '/findfaces');
    expect(document.querySelector('[data-task="help"]')).toHaveAttribute('href', '/help');
    expect(document.querySelector('[data-task="team"]')).toBeNull();
  });

  it('the feature pattern is fixed: every 7th tile, none for fewer than 5 tiles, only the first when asked; rows by density and window shape', () => {
    const f = (n: number, e?: number) => Array.from({length: n}, (_, i) => isFeature(i, n, e));
    expect(f(0)).toEqual([]);
    expect(f(4).some(Boolean)).toBe(false);
    expect(f(1).some(Boolean)).toBe(false);
    expect(f(5).filter(Boolean)).toHaveLength(1);
    expect(f(16).map((b, i) => (b ? i : -1)).filter(i => i >= 0)).toEqual([0, 7, 14]);
    expect(f(16, 0).map((b, i) => (b ? i : -1)).filter(i => i >= 0)).toEqual([0]);
    expect(f(16)).toEqual(f(16));   // the same every time
    expect([rowsFor('large', false), rowsFor('small', false), rowsFor('large', true), rowsFor('small', true)]).toEqual([2, 3, 3, 4]);
  });
});
