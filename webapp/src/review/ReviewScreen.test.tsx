import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {cleanup, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {fakeApi, overview, renderApp} from '../test/helpers';

afterEach(() => { cleanup(); window.sessionStorage.clear(); });

const pairItems: Record<string, unknown> = {
  P1: {id: 'P1', fa: 'f1', fb: 'f2', ia: 'i1', ib: 'i2', aa: 'Album A'},
  P2: {id: 'P2', fa: 'f3', fb: 'f4', ia: 'i3', ib: 'i4'},
};
// an item of "Is the name right?": a name READ OFF a caption on photograph L1 (item id cap_fa); never a file-name name
const labelItem = {id: 'L1', name: 'Ann Smith', album: 'Album Z', nf: 2, unc: 0, source: 'caption', cap: 'L1_cap0'};

function api(over: Record<string, unknown> = {}) {
  const put = vi.fn(() => Promise.resolve(null));
  const del = vi.fn(() => Promise.resolve(null));
  const a = fakeApi({
    ov: overview(),
    queue: (t: string) => Promise.resolve(t === 'pair' ? {item_ids: ['P1', 'P2'], decisions: {}} : t === 'label' ? {item_ids: ['cap_fa'], decisions: {}} : {item_ids: [], decisions: {}}),
    item: ((t: string, id: string) => Promise.resolve(t === 'pair' ? pairItems[id] : labelItem)) as never,
    browseImage: ((id: string) => Promise.resolve({id, w: 400, h: 300, faces: id === 'L1' ? [{id: 'fa', x: 10, y: 10, w: 20, h: 20}, {id: 'fb', x: 50, y: 10, w: 20, h: 20}] : []})) as never,
    names: () => Promise.resolve({names: [{name: 'Grace Whitcombe', count: 4}, {name: 'Ann Smith', count: 2}]}),
    putDecision: put, deleteDecision: del,
    ...over,
  });
  return {a, put, del};
}

describe('Review screen (Same person?)', () => {
  it('shows the question, four answers none pre-selected, and Back / Next in the bar, More beside the question', async () => {
    renderApp(api().a, '/review/pair');
    await screen.findByText(/Do these two faces show the same person/);
    const answers = within(screen.getByRole('group', {name: 'Your answer'})).getAllByRole('button');
    expect(answers.map(b => b.textContent)).toEqual(['Same person', 'Different people', 'Not sure', 'Skip for now']);
    answers.forEach(b => expect(b).toHaveAttribute('aria-pressed', 'false'));
    expect(Array.from(document.querySelectorAll('.rv-bar button')).map(b => b.textContent)).toEqual(['Back', 'Next']);
    expect(Array.from(document.querySelectorAll('.rv-head button')).map(b => b.textContent)).toEqual(['More']);
    expect(screen.getByText('Item 1 of 2 · not answered yet')).toBeInTheDocument();
  });

  it('answering saves in the background with the saved fields, moves on, then Undo deletes it and returns', async () => {
    const {a, put, del} = api();
    renderApp(a, '/review/pair');
    const same = await screen.findByRole('button', {name: 'Same person'});
    await userEvent.click(same);
    await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
    expect(put).toHaveBeenCalledWith('pair', 'P1', expect.objectContaining({decision: 'same', note: '', details_used: false}));
    expect(await screen.findByText('Item 2 of 2 · not answered yet')).toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', {name: 'Undo'}));
    await waitFor(() => expect(del).toHaveBeenCalledWith('pair', 'P1'));
    expect(await screen.findByText('Item 1 of 2 · not answered yet')).toBeInTheDocument();
  });

  it('keys: D answers different, Z undoes', async () => {
    const {a, put, del} = api();
    renderApp(a, '/review/pair');
    await screen.findByRole('button', {name: 'Same person'});
    await userEvent.keyboard('d');
    await waitFor(() => expect(put).toHaveBeenCalledWith('pair', 'P1', expect.objectContaining({decision: 'different'})));
    await userEvent.keyboard('z');
    await waitFor(() => expect(del).toHaveBeenCalledWith('pair', 'P1'));
  });

  it('a task with every item answered shows the done card', async () => {
    const a = api({queue: () => Promise.resolve({item_ids: ['P1'], decisions: {P1: {decision: 'same', client_ts: 't'}}})}).a;
    renderApp(a, '/review/pair');
    await screen.findByText(/Item 1 of 1 · your answer: same/);
  });

  it('plain wording: no jargon on the screen', async () => {
    renderApp(api().a, '/review/pair');
    await screen.findByText(/Do these two faces/);
    const text = document.body.textContent!.toLowerCase();
    for (const bad of ['independence', 'assisted pass', 'blind', 'confirm_min', 'neighbors', 'similarity score']) expect(text).not.toContain(bad);
  });
});

describe('Review screen (name read from the photo)', () => {
  it('asks for the face before "Name is right" when there are several, and mounts the name field with the plain list only', async () => {
    const {a, put} = api();
    renderApp(a, '/review/label');
    await screen.findByText('Ann Smith');
    // the caption picture and the "machine reading" label are shown; nothing says the name came from a file name
    expect(document.querySelector('#cap-img')?.getAttribute('src')).toBe('/media/caption/L1_cap0');
    expect(document.body.textContent).toContain('Machine reading, may be wrong');
    expect(document.body.textContent).not.toMatch(/file name says/i);
    const name = await screen.findByRole('combobox');
    expect(document.body.textContent).not.toContain('Suggested by the computer');
    await userEvent.click(screen.getAllByRole('button', {name: 'Face 2'})[0]);
    await userEvent.type(name, 'Grace Whitcombe');
    await userEvent.click(screen.getByRole('button', {name: 'Name is wrong'}));
    await waitFor(() => expect(put).toHaveBeenCalledWith('label', 'cap_fa', expect.objectContaining({decision: 'wrong', face_id: 'fb', corrected_name: 'Grace Whitcombe'})));
  });

  it('pre-selects the face the caption sits under, so "Name is right" needs no extra tap', async () => {
    const {a, put} = api({item: (() => Promise.resolve({...labelItem, face: 'fa'})) as never});
    renderApp(a, '/review/label');
    await screen.findByText('Ann Smith');
    await userEvent.click(await screen.findByRole('button', {name: 'Name is right'}));
    await waitFor(() => expect(put).toHaveBeenCalledWith('label', 'cap_fa', expect.objectContaining({decision: 'correct', face_id: 'fa'})));
  });

  it('says plainly that there is nothing to check when no name was read off any photograph', async () => {
    const {a} = api({queue: () => Promise.resolve({item_ids: [], decisions: {}})});
    renderApp(a, '/review/label');
    expect(await screen.findByText(/No names were read off any photograph/)).toBeInTheDocument();
  });
});

describe('text field focus (sign-in screen fix)', () => {
  const css = readFileSync(resolve(__dirname, '../styles/app.css'), 'utf8');
  it('buttons and links keep the outline; text fields do not draw a second, square outline', () => {
    expect(css).toMatch(/:focus-visible:not\(:is\(input, textarea, select\)\)\s*\{[^}]*outline: 3px solid/);
    expect(css).toMatch(/:is\(input, textarea, select\):focus-visible\s*\{\s*outline: none;/);
  });
  it('the sign-in title is clamped and the two-column layout is centred and stacks only below 900 px', () => {
    expect(css).toMatch(/\.kiosk-title-sm \{[^}]*clamp\(/);
    expect(css).toMatch(/\.kiosk-two \{[^}]*max-width: 72rem; margin-inline: auto/);
    expect(css).toMatch(/@media \(max-width: 899px\) \{ \.kiosk-two/);
  });
});
