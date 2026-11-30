import {useState} from 'react';
import {describe, expect, it} from 'vitest';
import {render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {Check, Pick, Range} from './fields';

function Host() {
  const [album, setAlbum] = useState('Family');
  const [on, setOn] = useState(false);
  const [n, setN] = useState(0.3);
  return (
    <div>
      <Pick label="Album folder" value={album} onChange={setAlbum} options={[{value: '', label: 'All albums'}, {value: 'Family', label: 'Family (3)'}]} />
      <Check label="Only with suggestions" checked={on} onChange={setOn} />
      <Range label="How alike at least" value={n} min={0} max={0.9} step={0.05} format={v => v.toFixed(2)} onChange={setN} />
      <p data-testid="out">{JSON.stringify({album, on, n})}</p>
    </div>
  );
}

describe('the Astryx fields', () => {
  it('a choice with an empty value ("All albums") comes back as an empty string', async () => {
    render(<Host />);
    await userEvent.click(screen.getByRole('combobox', {name: /Album folder/}));
    await userEvent.click(await screen.findByRole('option', {name: 'All albums'}));
    expect(screen.getByTestId('out').textContent).toContain('"album":""');
  });
  it('the checkbox is a real labelled checkbox that changes with a tap', async () => {
    render(<Host />);
    const box = screen.getByRole('checkbox', {name: 'Only with suggestions'});
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    expect(screen.getByTestId('out').textContent).toContain('"on":true');
  });
  it('the slider is a labelled slider with a written value and moves with the keyboard', async () => {
    render(<Host />);
    const s = screen.getByRole('slider', {name: /How alike at least/});
    expect(s).toHaveAttribute('aria-valuenow', '0.3');
    s.focus();
    await userEvent.keyboard('{End}');
    expect(screen.getByTestId('out').textContent).toContain('"n":0.9');
  });
});
