import {describe, expect, it, vi} from 'vitest';
import {screen, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {ADMIN, fakeApi, me, overview, renderApp} from '../test/helpers';
import {greeting} from './Home';
import {layoutFor} from './Pager';

describe('Home', () => {
  it('greeting by hour', () => {
    expect(greeting('Ann', 9)).toBe('Good morning, Ann');
    expect(greeting('Ann', 12)).toBe('Good afternoon, Ann');
    expect(greeting('Ann', 20)).toBe('Good evening, Ann');
  });

  it('shows a tile per task with the person’s own progress, the why line, the estimate and the right link', async () => {
    renderApp(fakeApi(), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    const pair = document.querySelector('[data-task="pair"]') as HTMLAnchorElement;
    expect(within(pair).getByRole('heading', {name: 'Same person?'})).toBeInTheDocument();
    expect(pair).toHaveAttribute('href', '/review.html?task=pair&item=P7');
    expect(pair).toHaveTextContent('The computer thinks these two faces may be the same person.');
    expect(pair).toHaveTextContent('3 of 12 answered');
    expect(pair).toHaveTextContent('1 not sure or skipped');
    expect(pair).toHaveTextContent('9 left, about 4 minutes at a typical pace of 25 seconds each');
    const dup = document.querySelector('[data-task="dup"]') as HTMLAnchorElement;
    expect(dup).toHaveTextContent('All answered');
    expect(dup).toHaveAttribute('href', '/review.html?task=dup');
    expect(dup).toHaveAttribute('aria-label', 'Look back at your answers: Same photograph?');
    expect(document.querySelector('[data-task="alias"]')).toHaveTextContent('Nothing to do here yet.');
  });

  it('the big button goes to the next unanswered item of the last task, with welcome-back wording', async () => {
    const first = renderApp(fakeApi({ov: overview({last_task: 'label'})}), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    const btn = document.querySelector('#btn-continue');
    expect(btn).toHaveAttribute('href', '/review.html?task=label&item=L1');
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
    renderApp(fakeApi({ov: overview({annotate: ann})}), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    const t = document.querySelector('[data-task="annotate"]') as HTMLAnchorElement;
    expect(t).toHaveAttribute('href', '/annotate.html#set=pilot&img=img9');
    expect(t).toHaveTextContent('First pass, without suggestions: 1 of 2');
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
});
