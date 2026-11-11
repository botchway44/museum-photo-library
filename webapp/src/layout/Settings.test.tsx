import {describe, expect, it} from 'vitest';
import {screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {fakeApi, renderApp} from '../test/helpers';
import {sectionOf} from './Shell';
import {THEME_MODE} from '../theme';

describe('one theme', () => {
  it('Settings has no colour-mode choice and nothing about colour is stored', async () => {
    localStorage.clear();
    renderApp(fakeApi(), '/');
    await screen.findByRole('heading', {level: 1, name: /Reviewer One/});
    await userEvent.click(screen.getByRole('button', {name: 'Settings'}));
    const dlg = await screen.findByText('Signed in as Reviewer One.');
    const box = dlg.closest('dialog')!;
    expect(box.querySelectorAll('[role=radio]')).toHaveLength(0);
    expect(box.textContent).not.toMatch(/Colours|Dark|Light|Automatic/);
    expect(screen.getByRole('button', {name: 'Change password'})).toBeInTheDocument();
    expect(localStorage.length).toBe(0);
    expect(THEME_MODE).toBe('light');
  });
  it('every screen belongs to one coloured part of the site (top bar line, menu, bar)', () => {
    expect(['/', '/review/pair', '/annotate', '/browse', '/photo/x', '/graph', '/findfaces', '/family/tree', '/team', '/admin', '/help', '/password'].map(sectionOf))
      .toEqual(['home', 'review', 'review', 'explore', 'explore', 'explore', 'explore', 'family', 'admin', 'admin', 'help', 'home']);
  });
  it('the shell carries the section of the current screen', async () => {
    renderApp(fakeApi(), '/help');
    await screen.findByRole('heading', {level: 1, name: 'Help'});
    expect(document.querySelector('.kiosk')!.getAttribute('data-section')).toBe('help');
  });
});
