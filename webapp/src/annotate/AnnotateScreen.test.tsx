import {describe, expect, it, vi} from 'vitest';
import {screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {fakeApi, me, overview, renderApp} from '../test/helpers';
import type {Api} from '../api/client';

const LIST = {package_id: 'p', set: 'pilot', policy: {line: 'Tight box'}, sets: [{name: 'pilot', total: 2}],
  images: [{id: 'b1', blind: true, unlocked: false, blind_status: null, assisted_status: null}, {id: 'p1', blind: false, unlocked: false, blind_status: null, assisted_status: null}]};

function api(extra: Record<string, (m: string, p: string, o?: unknown) => unknown> = {}, onPut?: (body: Record<string, unknown>) => unknown) {
  const seen: string[] = [];
  const request = vi.fn(async (method: string, path: string, o?: unknown) => {
    seen.push(method + ' ' + path);
    for (const k of Object.keys(extra)) if (path.startsWith(k)) return extra[k](method, path, o);
    if (path.startsWith('/api/annotate/images?')) return LIST;
    const m = /^\/api\/annotate\/images\/(\w+)\?mode=(\w+)/.exec(path);
    if (m && method === 'GET') {
      const [, id, mode] = m;
      return {mode, unlocked: id !== 'b1', image: {w: 400, h: 300, dw: 200, dh: 150, scale: 0.5, faces: mode === 'assisted' ? [{id: id + '_0', box: [40, 40, 80, 80], score: 0.9}] : [],
        suggestions: mode === 'assisted' ? {[id + '_0']: {candidates: [{key: 'k', name: 'Ada Lovelace', crop: 'c1'}], filename: null, caption_name: '', caption: null}} : {}}, record: null};
    }
    if (method === 'PUT' && path.startsWith('/api/annotate/images/')) return onPut ? onPut((o as {body: Record<string, unknown>}).body) : {record: {image_decision: 'done', skip_reason: '', updated_at: 'T1', faces: []}};
    return null;
  });
  return {api: fakeApi({meValue: me(), ov: overview({annotate: {sets: []} as never}), request} as Partial<Api>), seen, request};
}

describe('Face labelling screen', () => {
  it('opens a blind image in the first pass: no computer box, no suggestion, no assisted request', async () => {
    const {api: a, seen} = api();
    renderApp(a, '/annotate');
    expect(await screen.findByText(/First pass: the computer’s boxes are hidden/)).toBeInTheDocument();
    await waitFor(() => expect(document.querySelector('.an')!.getAttribute('data-ready')).toBe('1'));
    expect(document.querySelectorAll('#overlay g')).toHaveLength(0);
    expect(screen.queryByText(/Looks like/)).not.toBeInTheDocument();
    expect(seen.filter(s => s.includes('/b1?mode=assisted'))).toEqual([]);   // the next, ordinary image may be warmed in its own (assisted) pass; the blind one never
    expect(seen.some(s => s.includes('/api/annotate/images/b1?mode=blind'))).toBe(true);
    expect(screen.getByRole('link', {name: /full labelling rules/})).toHaveAttribute('href', '/api/annotate/policy');
  });
  it('an ordinary image shows the computer boxes; selecting one offers Accept / Reject / Cannot tell and the named suggestion in its own group', async () => {
    const {api: a} = api();
    renderApp(a, '/annotate?img=p1');
    await waitFor(() => expect(document.querySelector('.an')!.getAttribute('data-image')).toBe('p1'));
    await waitFor(() => expect(document.querySelectorAll('#overlay g')).toHaveLength(1));
    expect(screen.getByText(/Second pass: the computer’s boxes are shown/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: /Box 1, computer box, not answered/}));
    for (const l of ['Accept', 'Reject', 'Cannot tell']) expect(screen.getByRole('button', {name: l})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Yes, Ada Lovelace'})).toBeInTheDocument();
    expect(screen.getByText(/Looks like \(suggestions, not facts/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Yes, Ada Lovelace'}));
    expect(screen.getByText(/that is Ada Lovelace/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Yes, Ada Lovelace'})).toHaveAttribute('aria-pressed', 'true');
  });
  it('Image done is refused while a computer box waits; after Accept it saves; "No faces visible" is a skip with that reason', async () => {
    const puts: Record<string, unknown>[] = [];
    const {api: a} = api({}, body => { puts.push(body); return {record: {image_decision: 'done', skip_reason: '', updated_at: 'T' + puts.length, faces: []}}; });
    renderApp(a, '/annotate?img=p1');
    await waitFor(() => expect(document.querySelectorAll('#overlay g')).toHaveLength(1));
    await userEvent.click(screen.getByRole('button', {name: 'Image done'}));
    expect(document.getElementById('decision')).toHaveTextContent('Not finished');
    expect(document.getElementById('pending')).toHaveTextContent('1 computer box still to answer');
    await userEvent.click(screen.getByRole('button', {name: /Box 1, computer box/}));
    await userEvent.click(screen.getByRole('button', {name: 'Accept'}));
    await userEvent.click(screen.getByRole('button', {name: 'Image done'}));
    expect(document.getElementById('decision')).toHaveTextContent('Finished');
    await waitFor(() => expect(puts.length).toBeGreaterThan(0));
    expect(puts[puts.length - 1]).toMatchObject({mode: 'assisted', image_decision: 'done', skip_reason: ''});
    await userEvent.click(screen.getByRole('button', {name: 'No faces visible'}));
    expect(document.getElementById('decision')).toHaveTextContent('Skipped: No faces visible');
  });
  it('a package without face labelling says so in words', async () => {
    const {api: a} = api({'/api/annotate/images?': () => { throw Object.assign(new Error('none'), {status: 404}); }});
    renderApp(a, '/annotate');
    expect(await screen.findByText('This package has no face-labelling task.')).toBeInTheDocument();
  });
  it('Skip asks for one of four plain reasons', async () => {
    const {api: a} = api();
    renderApp(a, '/annotate?img=p1');
    await waitFor(() => expect(document.querySelectorAll('#overlay g')).toHaveLength(1));
    await userEvent.click(screen.getByRole('button', {name: 'Skip this image…'}));
    const pop = await screen.findByText('Why are you skipping this image?');
    const dlg = pop.closest('dialog')!;
    expect(within(dlg).getAllByRole('button').map(b => b.getAttribute('data-reason')).filter(Boolean)).toEqual(['hard', 'ambiguous', 'no-faces-visible', 'other']);
  });
});
