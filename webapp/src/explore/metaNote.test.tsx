import {afterEach, describe, expect, it} from 'vitest';
import {cleanup, render, screen} from '@testing-library/react';
import {albumMetaText, MetaNote, nameParts} from './MetaNote';

afterEach(() => cleanup());

describe('what a file name said besides the person is shown as small grey labelled lines', () => {
  it('a person with an event, a place and dates: labelled pieces, plain words', () => {
    const m = {people: [{name: 'Ann Example', title: 'Mrs.', position: 'back row'}], event_or_subject: 'Wedding Photo', place: "Sam Test's House", dates: [{text: '1898', kind: 'year'}], catalog_ids: ['89.I.12.1']};
    const p = nameParts(m, 'Mrs. Ann Example');
    expect(p.who).toEqual(['Position: back row']);       // the person and title are already the displayed name
    expect(p.what).toEqual(["Event: Wedding Photo", "Place: Sam Test's House", 'Dates: 1898', 'Catalogue no.: 89.I.12.1']);
    render(<MetaNote name={m} shown="Mrs. Ann Example" id="m" />);
    expect(screen.getByText('From the file name: Position: back row')).toBeInTheDocument();
    expect(screen.getByText("Event: Wedding Photo · Place: Sam Test's House · Dates: 1898 · Catalogue no.: 89.I.12.1").closest('p')).toHaveClass('ex-note');
  });
  it('Person and Title lines show when the displayed name is different (a list of people, a split name)', () => {
    const p = nameParts({people: [{name: 'Ann Example', title: 'Mrs.'}, {name: 'Bo Test', role_or_relation: 'son of Ann Example'}], is_group: true}, 'Mrs. Ann Example and Bo Test');
    expect(p.who).toEqual(['People: Ann Example, Bo Test', 'Title: Mrs.', 'Relation: son of Ann Example']);
    expect(nameParts({people: [{name: 'Ann Example'}], event_or_subject: 'holding pail'}, 'Ann Example').who).toEqual([]);
    expect(nameParts({people: [{name: 'Ann Example', title: 'Capt'}]}, 'Ann Example').who).toEqual(['Person: Ann Example', 'Title: Capt']);
  });
  it('counters, folder labels, notes and a weak split are said in plain words', () => {
    const p = nameParts({counters: ['42'], folder_codes: ['People_File'], notes: 'stray letter', confidence: 'low'}, 'Ann Example');
    expect(p.what).toEqual(['Scan no.: 42', 'Folder label: People_File', 'Note: stray letter', 'The split of this name is a weak guess']);
  });
  it('albums: "Folder code 5465" and "Year 1918"', () => {
    expect(albumMetaText([{type: 'folder_code', text: '5465'}])).toBe('Folder code 5465');
    expect(albumMetaText([{type: 'year', text: '1918'}])).toBe('Year 1918');
    render(<MetaNote album={[{type: 'folder_code', text: '5465'}]} />);
    expect(screen.getByText('Folder code 5465')).toBeInTheDocument();
  });
  it('shows nothing when there is nothing', () => {
    const {container} = render(<MetaNote name={{}} album={undefined} shown="Ann Example" />);
    expect(container).toBeEmptyDOMElement();
  });
  it('only a record with extras starts its own "From the file name" line', () => {
    render(<MetaNote name={{dates: [{text: '1898'}]}} shown="Ann Example 1898" />);
    expect(screen.getByText('From the file name: Dates: 1898')).toBeInTheDocument();
  });
});
