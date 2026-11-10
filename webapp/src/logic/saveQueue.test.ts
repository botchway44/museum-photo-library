import {describe, expect, it} from 'vitest';
import {createSaveQueue, saveView, type QueueApi} from './saveQueue';

function rig(over: Partial<QueueApi> = {}) {
  const sent: string[] = [], timers: (() => void)[] = [];
  const store: Record<string, string> = {};
  const api: QueueApi = {
    putDecision: (t, i, b) => { sent.push('put ' + t + '|' + i + ' ' + b.decision); return Promise.resolve(); },
    deleteDecision: (t, i) => { sent.push('del ' + t + '|' + i); return Promise.resolve(); },
    ...over,
  };
  const q = createSaveQueue({api, userId: 7, storage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem: k => { delete store[k]; }},
    setTimeout: fn => { timers.push(fn); return timers.length; }, clearTimeout: () => {}, now: () => 1000});
  const run = async (max = 3) => { for (let n = 0; n < max && timers.length; n++) { timers.shift()!(); await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); } };
  return {q, sent, store, run, timers};
}

describe('save queue', () => {
  it('sends only the latest intent per item and ends idle', async () => {
    const r = rig();
    r.q.enqueue({op: 'put', task: 'pair', id: 'a', body: {decision: 'same'}});
    r.q.enqueue({op: 'put', task: 'pair', id: 'a', body: {decision: 'different'}});
    await r.run();
    expect(r.sent).toEqual(['put pair|a different']);
    expect(r.q.status()).toMatchObject({state: 'idle', pending: 0, saved: 1});
    expect(r.store['museum-review-pending-v1']).toBeUndefined();
  });
  it('keeps unsent answers in sessionStorage for this user only and restores them', async () => {
    const r = rig({putDecision: () => Promise.reject({status: 0, message: 'offline'})});
    r.q.enqueue({op: 'put', task: 'label', id: 'x', body: {decision: 'correct'}});
    await r.run();
    expect(JSON.parse(r.store['museum-review-pending-v1']).items).toHaveLength(1);
    expect(r.q.status().state).toBe('retrying');
    const other = createSaveQueue({api: {putDecision: () => Promise.resolve(), deleteDecision: () => Promise.resolve()}, userId: 8, storage: {getItem: k => r.store[k] ?? null, setItem() {}, removeItem() {}}, setTimeout: () => 1});
    expect(other.restore()).toBe(0);
  });
  it('pauses on 401, drops refused answers into failed, and a delete of a missing item is fine', async () => {
    let r = rig({putDecision: () => Promise.reject({status: 401})});
    r.q.enqueue({op: 'put', task: 'pair', id: 'a', body: {decision: 'same'}});
    await r.run();
    expect(r.q.status()).toMatchObject({state: 'paused', pending: 1});
    r = rig({putDecision: () => Promise.reject({status: 422, message: 'no'}), deleteDecision: () => Promise.reject({status: 404})});
    r.q.enqueue({op: 'put', task: 'pair', id: 'a', body: {decision: 'same'}});
    r.q.enqueue({op: 'delete', task: 'pair', id: 'b'});
    await r.run();
    expect(r.q.status()).toMatchObject({state: 'failed', pending: 0});
    expect(r.q.status().failed[0].message).toBe('no');
  });
  it('save indicator wording matches the classic page', () => {
    const base = {pending: 0, failed: [], nextRetryAt: 0, lastError: '', netdown: false, online: true, saved: 0, paused: ''};
    expect(saveView({...base, state: 'idle'}, true, 0).text).toBe('All answers saved');
    expect(saveView({...base, state: 'saving', pending: 1}, true, 0).text).toBe('Saving...');
    expect(saveView({...base, state: 'retrying', pending: 2, nextRetryAt: 4000}, true, 1000).text).toBe('Not saved yet (2 waiting). Retrying in 3 s.');
    expect(saveView({...base, state: 'paused', pending: 1}, true, 0).text).toBe('1 answer waiting: sign in again to save');
  });
});
