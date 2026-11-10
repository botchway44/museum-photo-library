import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import {DEFAULT_MODE, isMode, loadMode, MODE_KEY, saveMode} from './index';

describe('colour mode preference', () => {
  const store = () => { const m = new Map<string, string>(); return {m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v)}; };
  it('defaults to automatic, remembers a choice, ignores junk', () => {
    const s = store();
    expect(loadMode(s)).toBe(DEFAULT_MODE);
    saveMode('dark', s);
    expect(s.m.get(MODE_KEY)).toBe('dark');
    expect(loadMode(s)).toBe('dark');
    s.m.set(MODE_KEY, '<script>');
    expect(loadMode(s)).toBe(DEFAULT_MODE);
    expect(isMode('light') && isMode('system') && !isMode('blue')).toBe(true);
  });
  it('survives a storage that throws (private mode)', () => {
    const bad = {getItem: () => { throw new Error('no'); }, setItem: () => { throw new Error('no'); }};
    expect(loadMode(bad)).toBe(DEFAULT_MODE);
    expect(() => saveMode('light', bad)).not.toThrow();
  });
});

describe('theme files', () => {
  const css = (f: string) => readFileSync(resolve(__dirname, f), 'utf8');
  it('load from local packages only: no @import url(), no web fonts', () => {
    for (const f of ['theme.css', 'skin.css', '../styles/app.css']) {
      expect(css(f)).not.toMatch(/https?:\/\//);
      expect(css(f)).not.toMatch(/@font-face/);
    }
  });
  it('body text is at least 16px and controls at least 48px', () => {
    // 114.5% of a 16px root, times Astryx's 0.875rem body size
    const pct = Number(/font-size:\s*([\d.]+)%/.exec(css('skin.css'))![1]);
    expect(16 * (pct / 100) * 0.875).toBeGreaterThanOrEqual(16);
    expect(css('../styles/app.css')).toMatch(/min-height: 48px/);
  });
});
