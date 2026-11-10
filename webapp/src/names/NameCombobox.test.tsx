import {useState} from 'react';
import {describe, expect, it, vi} from 'vitest';
import {render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {NameCombobox, createNamesLoader} from './NameCombobox';
import type {KnownName} from './nameMatch';

const NAMES: KnownName[] = [
  {name: 'Mary Coleman', count: 3}, {name: 'Marian Coleman', count: 1}, {name: 'Grace Thompson', count: 5}, {name: 'Gracie Thompson', count: 2}, {name: 'Anna Maryland', count: 9},
];

function Harness({names = NAMES as KnownName[] | null, suggestions, onPick, start = ''}: {names?: KnownName[] | null; suggestions?: string[]; onPick?: (n: string) => void; start?: string}) {
  const [v, setV] = useState(start);
  return <div><NameCombobox label="Corrected name" value={v} onChange={setV} names={names} suggestions={suggestions} onPick={onPick} /><output data-testid="out">{JSON.stringify(v)}</output></div>;
}
const out = () => screen.getByTestId('out').textContent;
const optionNames = () => screen.queryAllByRole('option').map(o => o.querySelector('.nc-n')!.textContent);

describe('NameCombobox', () => {
  it('is an editable combobox with a listbox that opens while typing, ranked by plain relevance', async () => {
    render(<Harness />);
    const input = screen.getByRole('combobox', {name: /Corrected name/});
    expect(input).toHaveAttribute('aria-expanded', 'false');
    await userEvent.type(input, 'mary');
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    expect(optionNames()).toEqual(['Mary Coleman', 'Anna Maryland']);   // prefix match first, even though Anna Maryland has more photographs
  });

  it('typed text is always kept as typed: a name that is not in the list stays, tagged as new', async () => {
    render(<Harness />);
    const input = screen.getByRole('combobox');
    await userEvent.type(input, 'Zelda Quill');
    expect(out()).toBe('"Zelda Quill"');
    expect(screen.getByText('New name: this spelling is not in the list yet')).toBeInTheDocument();
    expect(screen.queryByText(/Did you mean/)).toBeNull();
  });

  it('Enter with nothing highlighted keeps the typed text; ArrowDown then Enter picks, and onPick fires', async () => {
    const onPick = vi.fn();
    render(<Harness onPick={onPick} />);
    const input = screen.getByRole('combobox');
    await userEvent.type(input, 'grac{Enter}');
    expect(out()).toBe('"grac"');
    expect(onPick).not.toHaveBeenCalled();
    await userEvent.clear(input);
    await userEvent.type(input, 'grac{ArrowDown}{Enter}');
    expect(out()).toBe('"Grace Thompson"');
    expect(onPick).toHaveBeenCalledWith('Grace Thompson');
    expect(input).toHaveAttribute('data-picked', '1');
    await userEvent.type(input, 'x');
    expect(input).toHaveAttribute('data-picked', '0');
    expect(screen.getByText('New name: this spelling is not in the list yet')).toBeInTheDocument();
  });

  it('a near spelling gets a one-line hint that changes nothing until the person presses the button', async () => {
    render(<Harness />);
    await userEvent.type(screen.getByRole('combobox'), 'Gracy Thompson');
    expect(screen.getByText(/Did you mean/)).toHaveTextContent('Did you mean Grace Thompson?');
    expect(out()).toBe('"Gracy Thompson"');
    await userEvent.click(screen.getByRole('button', {name: 'Use the spelling Grace Thompson'}));
    expect(out()).toBe('"Grace Thompson"');
    expect(screen.getByText('In the list: 5 photographs')).toBeInTheDocument();
  });

  it('Escape closes the list and is not passed on, so a surrounding dialog stays open', async () => {
    const onKey = vi.fn();
    render(<div onKeyDown={e => { if (!e.defaultPrevented) onKey(e.key); }}><Harness /></div>);
    const input = screen.getByRole('combobox');
    await userEvent.type(input, 'ma');
    expect(input).toHaveAttribute('aria-expanded', 'true');
    await userEvent.keyboard('{Escape}');
    expect(input).toHaveAttribute('aria-expanded', 'false');
    expect(onKey).not.toHaveBeenCalledWith('Escape');
    expect(out()).toBe('"ma"');
  });

  it('whitespace is tidied when the field loses focus, nothing else', async () => {
    render(<Harness start="  mary   COLEMAN " />);
    const input = screen.getByRole('combobox');
    await userEvent.click(input);
    await userEvent.tab();
    await waitFor(() => expect(out()).toBe('"mary COLEMAN"'));
  });

  it('independence: no computer-suggested group unless suggestions are passed, and the file name is never ranked or highlighted', async () => {
    const a = render(<Harness />);
    await userEvent.type(screen.getByRole('combobox'), 'm');
    expect(screen.queryByText(/Suggested by the computer/)).toBeNull();
    expect(screen.queryByRole('option', {selected: true})).toBeNull();     // nothing pre-selected
    a.unmount();
    render(<Harness suggestions={['Marian Coleman']} />);
    const input = screen.getByRole('combobox');
    await userEvent.type(input, 'm');
    expect(screen.getByText('Suggested by the computer (not confirmed)')).toBeInTheDocument();
    expect(screen.getByText('All known names')).toBeInTheDocument();
    const opts = optionNames();
    expect(opts[0]).toBe('Marian Coleman');                                 // the suggestion sits in its own group, once
    expect(opts.filter(n => n === 'Marian Coleman')).toHaveLength(1);
    expect(screen.queryByRole('option', {selected: true})).toBeNull();      // and is still not pre-selected
  });

  it('works before the names have loaded: typing is possible and nothing is claimed about the spelling', async () => {
    render(<Harness names={null} />);
    const input = screen.getByRole('combobox');
    await userEvent.type(input, 'Ann');
    expect(out()).toBe('"Ann"');
    expect(screen.queryByText(/New name/)).toBeNull();    // no 'new name' claim while the list is unknown
  });

  it('limits the list to 8 and says how many more there are', async () => {
    const many = Array.from({length: 20}, (_, i) => ({name: 'Person ' + String.fromCharCode(65 + i), count: 20 - i}));
    render(<Harness names={many} />);
    await userEvent.type(screen.getByRole('combobox'), 'person');
    expect(screen.getAllByRole('option')).toHaveLength(8);
    expect(screen.getByText('Showing 8 of 20 names. Keep typing to narrow the list.')).toBeInTheDocument();
  });

  it('the names loader asks once and shares the answer; a failed load can be retried', async () => {
    const fetchNames = vi.fn().mockResolvedValue({names: NAMES});
    const load = createNamesLoader(fetchNames);
    await Promise.all([load(), load()]);
    expect(fetchNames).toHaveBeenCalledTimes(1);
    const bad = vi.fn().mockRejectedValueOnce(new Error('x')).mockResolvedValue({names: []});
    const l2 = createNamesLoader(bad);
    expect(await l2()).toBeNull();
    expect(await l2()).toEqual([]);
  });
});
