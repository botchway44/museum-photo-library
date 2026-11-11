import {describe, expect, it} from 'vitest';
import * as L from './adminLogic';

describe('Find faces wording and checks (port of the classic photosearchlogic tests)', () => {
  it('the notice says photos are not kept, results are proposals and the museum must allow the photo', () => {
    expect(L.NOTICE).toMatch(/not kept/);
    expect(L.NOTICE).toMatch(/proposals/);
    expect(L.NOTICE).toMatch(/museum allows/);
    expect(L.NOTICE).not.toMatch(/\bis the same person\b/);
  });
  it('fileProblem: size, type and empty files', () => {
    const ok = {name: 'a.jpg', type: 'image/jpeg', size: 1000};
    expect(L.fileProblem(ok, {max_bytes: 5000})).toBe('');
    expect(L.fileProblem(null)).toMatch(/Choose/);
    expect(L.fileProblem({...ok, size: 0})).toMatch(/empty/);
    expect(L.fileProblem({...ok, size: 9 * 1048576}, {max_bytes: 8 * 1048576})).toMatch(/9 MB.*8 MB/);
    expect(L.fileProblem({name: 'a.gif', type: 'image/gif', size: 10})).toMatch(/JPEG, PNG or WebP/);
    expect(L.fileProblem({name: 'a.pdf', type: 'application/pdf', size: 10})).toMatch(/JPEG, PNG or WebP/);
    expect(L.fileProblem({name: 'x.PNG', type: '', size: 10})).toBe('');   // an empty type falls back on the extension; the server decides from the bytes anyway
    expect(L.fileProblem({name: 'x.txt', type: '', size: 10})).toMatch(/JPEG/);
    expect(L.fileProblem({name: 'a.webp', type: 'image/webp', size: 10})).toBe('');
  });
  it('searchErrorText covers the server answers in plain words and never shows a code', () => {
    expect(L.searchErrorText({status: 429, retryAfter: 42})).toMatch(/42 seconds/);
    expect(L.searchErrorText({status: 429, retryAfter: 200})).toMatch(/4 minutes/);
    expect(L.searchErrorText({status: 503, code: 'busy'})).toMatch(/few seconds/);
    expect(L.searchErrorText({status: 503, code: 'no_gallery'})).toMatch(/project lead/);
    expect(L.searchErrorText({status: 413})).toMatch(/too large/);
    expect(L.searchErrorText({status: 415})).toMatch(/JPEG/);
    expect(L.searchErrorText({status: 422, code: 'too_many_pixels'})).toMatch(/pixels/);
    expect(L.searchErrorText({status: 422, code: 'bad_image'})).toMatch(/could not be read/);
    expect(L.searchErrorText({status: 404})).toMatch(/switched off/);
    expect(L.searchErrorText({status: 0})).toMatch(/Cannot reach/);
    expect(L.searchErrorText({status: 503, code: 'no_gallery'})).not.toMatch(/no_gallery/);
  });
  it('wording: looks closer to, never "is"', () => {
    expect(L.closerLine(2, 0.523)).toBe('looks closer to face 2 of your photo (0.52)');
    expect(L.faceLabel(1)).toBe('Face 1 of your photo');
    const label = L.rowLabel({image: {name: 'Ada Lovelace'}, score: 0.5}, 1);
    expect(label).toMatch(/provisional/);
    expect(label).toMatch(/looks closer to/);
    expect(label).not.toMatch(/\bis\b/);
    expect(L.rowLabel({image: {name: ''}, score: 0.5}, 1)).toMatch(/no name/);
  });
  it('summary, boxRect and previewSize', () => {
    expect(L.searchSummary({n_faces_found: 0, n_faces_searched: 0})).toBe('No face was found in that photograph.');
    expect(L.searchSummary({n_faces_found: 1, n_faces_searched: 1})).toBe('1 face found.');
    expect(L.searchSummary({n_faces_found: 8, n_faces_searched: 5})).toBe('8 faces found, the clearest 5 searched.');
    expect(L.searchSummary(null)).toBe('');
    expect(L.boxRect({x: 10, y: 20, w: 30, h: 40}, 200, 100)).toEqual({x: 20, y: 20, w: 60, h: 40});
    const r = L.boxRect({x: 90, y: 90, w: 30, h: 30}, 200, 100)!;
    expect(r.x + r.w <= 200 && r.y + r.h <= 100).toBe(true);
    expect(L.boxRect(null, 10, 10)).toBeNull();
    expect(L.boxRect({x: 100, y: 0, w: 10, h: 10}, 100, 100)).toBeNull();
    expect(L.previewSize(4000, 2000, 900)).toEqual({w: 900, h: 450});
    expect(L.previewSize(300, 200, 900)).toEqual({w: 300, h: 200});
  });
});

describe('Team and Admin helpers', () => {
  it('ago, in words, from the server\'s UTC time', () => {
    const now = Date.parse('2026-01-02T12:00:00Z');
    expect(L.ago('', now)).toBe('never');
    expect(L.ago('nonsense', now)).toBe('unknown');
    expect(L.ago('2026-01-02T11:59:50Z', now)).toBe('just now');
    expect(L.ago('2026-01-02T11:55:00Z', now)).toBe('5 minutes ago');
    expect(L.ago('2026-01-02T09:00:00Z', now)).toBe('3 hours ago');
    expect(L.ago('2025-12-30T12:00:00Z', now)).toBe('3 days ago');
    expect(L.ago('2026-01-02T12:05:00Z', now)).toBe('just now');
  });
  it('first passwords: 20 characters from the readable alphabet, drawn without modulo bias', () => {
    let calls = 0;
    const rnd = (n: number) => { calls++; return Uint8Array.from({length: n}, (_, i) => (i * 37 + calls * 11) % 256); };
    const p = L.genPassword(rnd);
    expect(p).toHaveLength(20);
    expect([...p].every(c => L.ALPHABET.includes(c))).toBe(true);
    expect(L.ALPHABET).not.toMatch(/[01OIl]/);
    // bytes at or above the cut-off are skipped, never wrapped
    const lim = 256 - (256 % L.ALPHABET.length);
    expect(L.genPassword(n => Uint8Array.from({length: n}, (_, i) => (i % 2 ? 255 : 3)), 4)).toBe(L.ALPHABET[3].repeat(4));
    expect(lim).toBeLessThanOrEqual(256);
  });
  it('small formatters', () => {
    expect(L.progCell(null)).toBe('0/0');
    expect(L.progCell({done: 3, total: 9, skipped: 2})).toBe('3/9 (2 skipped)');
    expect(L.pctText(null)).toBe('n/a');
    expect(L.pctText(33.349)).toBe('33.3%');
    expect(L.findRows([{a: 1}])).toEqual([{a: 1}]);
    expect(L.findRows({users: [{a: 1}], n: 3})).toEqual([{a: 1}]);
    expect(L.findRows(null)).toEqual([]);
    expect(L.pretty('last_login_at')).toBe('Last login at');
    expect(L.stamp(new Date(2026, 0, 5, 7, 9))).toBe('20260105-0709');
  });
});
