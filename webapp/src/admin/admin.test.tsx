import {describe, expect, it, vi} from 'vitest';
import {screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {ADMIN, fakeApi, me, overview, renderApp, REVIEWER} from '../test/helpers';
import type {Api} from '../api/client';

const TEAM = {
  users: [{username: 'boss', display_name: 'The Boss', role: 'admin', last_active_at: null, tasks: {pair: {total: 4, done: 0, skipped: 0}}},
    {username: 'ann', display_name: 'Ann', role: 'reviewer', last_active_at: '2026-01-01T00:00:00Z', tasks: {pair: {total: 4, done: 3, skipped: 1}}}],
  annotate: null,
  tasks: {pair: {answers: 4, reviewers: 1, total: 4, shared_items: 0}},
  coverage: {pair: {total: 4, zero: 0, one: 4, two_plus: 0}},
  agreement: [], controls: {},
};

function adminApi(extra: Record<string, (method: string, path: string, o?: unknown) => unknown> = {}) {
  const calls: string[] = [];
  const request = vi.fn(async (method: string, path: string, o?: unknown) => {
    calls.push(method + ' ' + path);
    for (const k of Object.keys(extra)) if (path.startsWith(k)) return extra[k](method, path, o);
    if (path === '/api/admin/team') return TEAM;
    if (path === '/api/admin/users' && method === 'GET') return {users: [{id: 1, username: 'boss', display_name: 'The Boss', role: 'admin'}, {id: 2, username: 'ann', display_name: 'Ann', role: 'reviewer', must_change: true}]};
    if (path === '/api/admin/progress') return {users: []};
    if (path === '/api/admin/agreement') return {rows: []};
    if (path === '/api/admin/annotate/progress') return {available: false};
    if (path === '/api/package') return {package_id: 'pkgX', counts: {}};
    return null;
  });
  return {api: fakeApi({meValue: me(ADMIN), ov: overview(), request, packageInfo: () => Promise.resolve({package_id: 'pkgX', counts: {}})} as Partial<Api>), calls, request};
}

describe('Team screen', () => {
  it('a reviewer sees one sentence and no data is asked for', async () => {
    const {api, calls} = adminApi();
    renderApp(fakeApi({meValue: me(REVIEWER), request: api.request}), '/team');
    expect(await screen.findByText('This page is for administrators only.')).toBeInTheDocument();
    expect(calls).toEqual([]);
  });
  it('shows the counts, then the other sections one at a time', async () => {
    const {api} = adminApi();
    renderApp(api, '/team');
    expect(await screen.findByText('active accounts')).toBeInTheDocument();
    expect(document.getElementById('st-accounts')).toHaveTextContent('2');
    expect(document.getElementById('st-answers')).toHaveTextContent('4');
    await userEvent.click(screen.getByRole('button', {name: 'Coverage'}));
    expect(document.querySelector('.coverage-table tbody')).toHaveTextContent(/Same person\?40400%/);   // items 4, none unanswered, 4 by one person, 0 by two or more
    await userEvent.click(screen.getByRole('button', {name: 'Who has done what'}));
    expect(document.querySelector('[data-answered="4"]')).toHaveTextContent('4 / 4 (25% not sure)');   // answers = done + skipped, with the share that was not sure
    await userEvent.click(screen.getByRole('button', {name: 'Do reviewers agree?'}));
    expect(screen.getByText(/Nobody has answered the same item/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Control items'}));
    expect(screen.getByText('This package has no face-labelling task.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Downloads'}));
    expect(screen.getByRole('button', {name: 'Download face labelling for Excel (safe)'})).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('button', {name: 'Download family relationships for Excel (safe)'})).toBeInTheDocument();
  });
});

describe('Admin screen', () => {
  it('lists the people with their state and a reset button that asks first', async () => {
    const reset = vi.fn(() => ({initial_password: 'Zq7Rk2Wm9Xc4Vb8Nn3Pa'}));
    const {api, calls} = adminApi({'/api/admin/users/2/reset-password': reset});
    renderApp(api, '/admin');
    const row = await screen.findByText('ann');
    const tr = row.closest('tr')!;
    expect(within(tr).getByText('must change password')).toBeInTheDocument();
    await userEvent.click(within(tr).getByRole('button', {name: 'Reset password for ann'}));
    expect(await screen.findByRole('alertdialog')).toHaveTextContent('signed out everywhere');
    expect(reset).not.toHaveBeenCalled();
    await userEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', {name: 'Reset password'}));
    await waitFor(() => expect(reset).toHaveBeenCalled());
    expect(await screen.findByText('Zq7Rk2Wm9Xc4Vb8Nn3Pa')).toBeInTheDocument();
    expect(calls.filter(c => c.startsWith('POST /api/admin/users/2/reset-password'))).toHaveLength(1);
  });
  it('a new person: the username rule is checked first; the generated password is shown once and forgotten when hidden', async () => {
    const create = vi.fn((_m: string, _p: string, o: unknown) => ({initial_password: 'Zq7Rk2Wm9Xc4Vb8Nn3Pa', user: (o as {body: {username: string}}).body}));
    const {api} = adminApi({'/api/admin/users': (m, p, o) => (m === 'POST' ? create(m, p, o) : {users: [{id: 1, username: 'boss', role: 'admin'}]})});
    renderApp(api, '/admin');
    await userEvent.click(await screen.findByRole('button', {name: 'Add a person'}));
    await userEvent.type(screen.getByLabelText(/^Username/), 'Bad Name!');
    await userEvent.click(screen.getByRole('button', {name: 'Create user'}));
    expect(await screen.findByText(/3 to 32 letters/)).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
    await userEvent.clear(screen.getByLabelText(/^Username/));
    await userEvent.type(screen.getByLabelText(/^Username/), 'Newbie');
    await userEvent.click(screen.getByRole('button', {name: 'Create user'}));
    await waitFor(() => expect(create).toHaveBeenCalled());
    const body = (create.mock.calls[0][2] as {body: Record<string, string>}).body;
    expect(body).toMatchObject({username: 'newbie', display_name: 'newbie', role: 'reviewer'});
    expect(body.password).toHaveLength(20);   // a generated password is sent, never typed
    expect(await screen.findByText(/will not be shown again/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'I have saved it, hide'}));
    await waitFor(() => expect(document.getElementById('secret-value')).toBeEmptyDOMElement());
    expect(document.body.textContent).not.toContain('Zq7Rk2Wm9Xc4Vb8Nn3Pa');
  });
  it('the Find faces switch is off and explained when the server setting is missing', async () => {
    const {api} = adminApi({'/api/admin/photo-search': () => ({env_flag: false, enabled: false, effective: false, engine: {available: false, reason: 'no model'}, gallery: {available: false, reason: 'none'}})});
    renderApp(api, '/admin');
    await userEvent.click(await screen.findByRole('button', {name: 'Find faces'}));
    expect(await screen.findByText(/Museum approval is required/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Switch on'})).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByText(/REVIEW_PHOTO_SEARCH=1 is not set/)).toBeInTheDocument();
  });
  it('the package section names the package in use and asks for a file', async () => {
    const {api} = adminApi();
    renderApp(api, '/admin');
    await userEvent.click(await screen.findByRole('button', {name: 'Photo package'}));
    expect(await screen.findByText('Package in use now: pkgX')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Import package'}));
    expect(await screen.findByText('Choose the package zip first.')).toBeInTheDocument();
  });
});
