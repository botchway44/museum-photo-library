import {describe, expect, it, vi} from 'vitest';
import {screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {fakeApi, renderApp} from '../test/helpers';
import type {Api} from '../api/client';
import type {PolicyDoc} from '../api/endpoints';

const t = (s: string) => [{t: s}];
const DOC: PolicyDoc = {sha256: 'abcdef0123456789', line: 'Tight box', blocks: [
  {type: 'h', level: 2, id: 'sec-0', runs: t('Boxes')},
  {type: 'p', runs: [{t: 'Draw '}, {t: 'tight', b: true}, {t: ' around the face, use '}, {t: 'x1', c: true}, {t: '.'}]},
  {type: 'h', level: 3, id: 'sec-2', runs: t('Sub part')},
  {type: 'ul', items: [t('one'), t('two')]},
  {type: 'h', level: 2, id: 'sec-4', runs: t('Names')},
  {type: 'ol', items: [t('first'), t('second')]},
  {type: 'table', head: [t('Topic'), t('Rule'), t('c3'), t('c4'), t('c5'), t('c6')], rows: [[t('Box'), t('<img src=x onerror=alert(1)>'), t('a'), t('b'), t('c'), t('d')]]},
]};

function api(doc: PolicyDoc | Error) {
  const request = vi.fn(async (_m: string, path: string) => {
    if (path === '/api/annotate/policy.json') { if (doc instanceof Error) throw doc; return doc; }
    return null;
  });
  return fakeApi({request} as Partial<Api>);
}

describe('Labelling rules page', () => {
  it('shows one h1, a table of contents of the h2 headings, real tables, and the text as text', async () => {
    renderApp(api(DOC), '/policy');
    await screen.findByRole('heading', {level: 1, name: 'Face labelling rules'});
    expect(screen.getAllByRole('heading', {level: 1})).toHaveLength(1);
    const toc = await screen.findByRole('navigation', {name: 'On this page'});
    expect(within(toc).getAllByRole('link').map(a => a.textContent)).toEqual(['Boxes', 'Names']);
    expect(screen.getByRole('heading', {level: 3, name: 'Sub part'})).toBeInTheDocument();
    expect(screen.getByText('tight').tagName).toBe('STRONG');
    expect(screen.getByText('x1').tagName).toBe('CODE');
    expect(screen.getAllByRole('listitem').length).toBeGreaterThanOrEqual(4);
    const tbl = screen.getByRole('table');
    expect(within(tbl).getAllByRole('columnheader')).toHaveLength(6);
    // markup in the policy is only ever text
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
    expect(document.querySelector('.pol img')).toBeNull();
    expect(screen.getByRole('region', {name: /Table 1 of 1/})).toHaveAttribute('tabindex', '0');
    expect(screen.getByText(/Version of the rules: abcdef01/)).toBeInTheDocument();
  });

  it('a table of contents link jumps to its heading without leaving the page', async () => {
    renderApp(api(DOC), '/policy');
    const link = await screen.findByRole('link', {name: 'Names'});
    const target = document.getElementById('sec-4')!;
    target.scrollIntoView = vi.fn();
    await userEvent.click(link);
    expect(target.scrollIntoView).toHaveBeenCalled();
    expect(document.activeElement).toBe(target);
    expect(screen.getByRole('heading', {level: 1, name: 'Face labelling rules'})).toBeInTheDocument();
  });

  it('the back button is there with the right name', async () => {
    renderApp(api(DOC), '/policy');
    const b = await screen.findByRole('button', {name: /Back to face labelling/});
    expect(b).toBeInTheDocument();
  });

  it('says clearly when the package has no policy text', async () => {
    renderApp(api({blocks: []}), '/policy');
    expect(await screen.findByText('No written rules came with this set of photographs.')).toBeInTheDocument();
    expect(screen.queryByRole('navigation', {name: 'On this page'})).toBeNull();
  });

  it('shows an error with a retry when the rules cannot be loaded', async () => {
    renderApp(api(new Error('down')), '/policy');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The rules could not be loaded');
    await waitFor(() => expect(screen.getByRole('button', {name: 'Try again'})).toBeInTheDocument());
  });
});
