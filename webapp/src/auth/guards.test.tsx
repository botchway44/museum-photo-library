import {describe, expect, it, vi} from 'vitest';
import {screen, waitFor, act} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {ApiError} from '../api/client';
import {ADMIN, fakeApi, me, renderApp, REVIEWER} from '../test/helpers';
import {RequireAdmin} from './AuthContext';
import {render} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router';
import {AuthProvider} from './AuthContext';

describe('router guards', () => {
  it('signed out: any screen goes to the sign-in screen', async () => {
    renderApp(fakeApi({signedOut: true}), '/help');
    expect(await screen.findByRole('heading', {name: 'Museum photo review'})).toBeInTheDocument();
    expect(screen.getByLabelText('Username')).toBeInTheDocument();
  });

  it('signed in: the sign-in screen is skipped and Home shows', async () => {
    renderApp(fakeApi(), '/login');
    expect(await screen.findByRole('heading', {level: 1, name: /Good (morning|afternoon|evening), Reviewer One/})).toBeInTheDocument();
  });

  it('must change password: every screen leads to the password screen, and the menu and tools are hidden', async () => {
    renderApp(fakeApi({meValue: me(REVIEWER, {must_change: true})}), '/help');
    expect(await screen.findByRole('heading', {name: 'Change password'})).toBeInTheDocument();
    expect(screen.getByText(/choose a password of your own/)).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Menu'})).toBeNull();
    expect(screen.queryByRole('navigation', {name: 'Tools'})).toBeNull();
    expect(screen.queryByRole('button', {name: 'Cancel'})).toBeNull();
  });

  it('a 401 from any later call puts the person back on sign-in without a page load', async () => {
    const api = fakeApi();
    renderApp(api, '/help');
    await screen.findByRole('heading', {name: 'Help'});
    act(() => api.handlers.onUnauthorized?.());
    expect(await screen.findByLabelText('Username')).toBeInTheDocument();
  });

  it('administrator-only routes send a reviewer Home and let an administrator in', async () => {
    const tree = (user: typeof ADMIN) => (
      <MemoryRouter initialEntries={['/team']}>
        <AuthProvider api={fakeApi({meValue: me(user)})}>
          <Routes><Route element={<RequireAdmin />}><Route path="/team" element={<p>team screen</p>} /></Route><Route path="/" element={<p>home screen</p>} /></Routes>
        </AuthProvider>
      </MemoryRouter>);
    const a = render(tree(REVIEWER));
    expect(await screen.findByText('home screen')).toBeInTheDocument();
    a.unmount();
    render(tree(ADMIN));
    expect(await screen.findByText('team screen')).toBeInTheDocument();
  });
});

describe('sign-in and password screens', () => {
  it('shows the server wording for a wrong password and clears the password field', async () => {
    const api = fakeApi({signedOut: true, login: vi.fn().mockRejectedValue(new ApiError(401, 'invalid_credentials', 'Invalid username or password.'))});
    renderApp(api, '/login');
    const u = userEvent.setup();
    await u.type(await screen.findByLabelText('Username'), 'boss');
    await u.type(screen.getByLabelText('Password'), 'wrong-wrong-1');
    await u.click(screen.getByRole('button', {name: 'Sign in'}));
    expect(await screen.findByRole('alert')).toHaveTextContent('Username or password is not correct.');
    expect(screen.getByLabelText('Password')).toHaveValue('');
  });

  it('asks for both fields before calling the server', async () => {
    const login = vi.fn();
    renderApp(fakeApi({signedOut: true, login}), '/login');
    await userEvent.click(await screen.findByRole('button', {name: 'Sign in'}));
    expect(screen.getByRole('alert')).toHaveTextContent('Please enter your username and password.');
    expect(login).not.toHaveBeenCalled();
  });

  it('a first sign-in that must change its password lands on the password screen', async () => {
    const api = fakeApi({signedOut: true, login: vi.fn().mockResolvedValue({user: REVIEWER, csrf: 'T', must_change: true})});
    renderApp(api, '/login');
    const u = userEvent.setup();
    await u.type(await screen.findByLabelText('Username'), 'review1');
    await u.type(screen.getByLabelText('Password'), 'first-password-1');
    await u.click(screen.getByRole('button', {name: 'Sign in'}));
    expect(await screen.findByRole('heading', {name: 'Change password'})).toBeInTheDocument();
  });

  it('password checks use the classic wording and block the request', async () => {
    const changePassword = vi.fn().mockResolvedValue(null);
    renderApp(fakeApi({meValue: me(REVIEWER, {must_change: true}), changePassword}), '/password');
    const u = userEvent.setup();
    await u.type(await screen.findByLabelText('Current password'), 'oldpassword-1');
    await u.type(screen.getByLabelText('New password'), 'short');
    await u.type(screen.getByLabelText('New password again'), 'short');
    await u.click(screen.getByRole('button', {name: 'Change password'}));
    expect(screen.getByRole('alert')).toHaveTextContent('The new password must have at least 12 characters.');
    await u.clear(screen.getByLabelText('New password'));
    await u.type(screen.getByLabelText('New password'), 'long-enough-password-1');
    await u.click(screen.getByRole('button', {name: 'Change password'}));
    expect(screen.getByRole('alert')).toHaveTextContent('The two new passwords are not the same.');
    expect(changePassword).not.toHaveBeenCalled();
    await u.clear(screen.getByLabelText('New password again'));
    await u.type(screen.getByLabelText('New password again'), 'long-enough-password-1');
    await u.click(screen.getByRole('button', {name: 'Change password'}));
    await waitFor(() => expect(changePassword).toHaveBeenCalledWith('oldpassword-1', 'long-enough-password-1'));
  });
});
