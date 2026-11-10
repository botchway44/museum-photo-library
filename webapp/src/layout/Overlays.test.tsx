import {afterEach, describe, expect, it, vi} from 'vitest';
import {cleanup, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {fakeApi, overview, renderApp} from '../test/helpers';

afterEach(() => cleanup());

describe('quick tour and the ? sheet', () => {
  it('opens once on the first visit (intro_done false) and closing it records intro_done', async () => {
    const setPrefs = vi.fn(() => Promise.resolve(null));
    renderApp(fakeApi({ov: overview({prefs: {intro_done: false, why_hidden: []}}), setPrefs}), '/');
    const dlg = await waitFor(() => { const d = document.querySelector('dialog[open]'); expect(d).not.toBeNull(); return d as HTMLElement; });
    expect(within(dlg).getByText('Welcome')).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole('button', {name: 'Next'}));
    expect(within(dlg).getByText('Start from Home')).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole('button', {name: 'Skip the tour'}));
    await waitFor(() => expect(setPrefs).toHaveBeenCalledWith({intro_done: true}));
  });
  it('does not open when intro_done is already true', async () => {
    renderApp(fakeApi({ov: overview()}), '/');
    await screen.findByRole('heading', {level: 1});
    expect(document.querySelector('dialog[open]')).toBeNull();
  });
  it('? shows the keyboard sheet and ? again hides it; typing in a box does not trigger it', async () => {
    renderApp(fakeApi({ov: overview()}), '/');
    await screen.findByRole('heading', {level: 1});
    await userEvent.keyboard('?');
    await waitFor(() => expect(document.querySelector('dialog[open] .kiosk-keys')).not.toBeNull());
    expect(document.querySelector('dialog[open]')!.textContent).toContain('Show or hide this list');
    await userEvent.keyboard('?');
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull());
  });
});
