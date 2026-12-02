// WCAG contrast of the palette, computed from the tokens in skin.css (so a palette edit that makes something unreadable fails here).
// Body text on the page and on paper needs 7:1 (the AAA level, the aim for this app). Other text needs 4.5:1 (AA). Controls and lines that carry meaning need 3:1 (AA, non-text).
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';

const css = readFileSync(resolve(__dirname, 'skin.css'), 'utf8');

/**
 * Every `--name: value;` of skin.css with var() chains resolved. A name defined twice (the page level and again in the PAPER scope) is kept twice:
 * `T` holds the page level value, `PAPER` the value inside light surfaces (popups, tables, toasts).
 */
function tokens(paper: boolean): Record<string, string> {
  const raw: Record<string, string> = {};
  const at = css.indexOf('/* ---- PAPER');
  const end = css.indexOf('/* ---- BARS');
  const pageCss = css.slice(0, at), paperCss = css.slice(at, end);
  for (const m of pageCss.matchAll(/(--[a-z0-9-]+):\s*([^;]+);/g)) raw[m[1]] = m[2].trim().replace(/\s*\/\*.*$/, '');
  if (paper) for (const m of paperCss.matchAll(/(--[a-z0-9-]+):\s*([^;]+);/g)) raw[m[1]] = m[2].trim().replace(/\s*\/\*.*$/, '');
  const out: Record<string, string> = {};
  const resolveName = (n: string, depth = 0): string => {
    const v = raw[n];
    if (v === undefined || depth > 6) return '';
    const ref = /^var\((--[a-z0-9-]+)\)$/.exec(v);
    return ref ? resolveName(ref[1], depth + 1) : v;
  };
  for (const n of Object.keys(raw)) out[n] = resolveName(n);
  return out;
}
const T = tokens(false), PAPER = tokens(true);
const hex = (name: string): [number, number, number] => {
  const v = name.startsWith('paper:') ? PAPER[name.slice(6)] : T[name];
  const m = /^#([0-9a-f]{6})$/i.exec(v ?? '');
  if (!m) throw new Error(name + ' is not a plain #rrggbb colour: ' + v);
  return [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16)) as [number, number, number];
};
const lum = ([r, g, b]: [number, number, number]) => { const f = (c: number) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
export const contrast = (a: string, b: string) => { const [x, y] = [lum(hex(a)), lum(hex(b))].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

describe('the palette is defined in one place', () => {
  it('skin.css defines every --mp-* colour as a plain hex (except the scrims) and the Astryx tokens come from them', () => {
    const mp = Object.keys(T).filter(k => k.startsWith('--mp-') && !/^--mp-(dur|ease|rise|stagger)/.test(k) && !['--mp-scrim', '--mp-photo-chip'].includes(k));   // motion tokens are not colours
    expect(mp.length).toBeGreaterThanOrEqual(17);
    for (const k of mp) expect(T[k], k).toMatch(/^#[0-9a-f]{6}$/i);
    for (const k of ['--color-accent', '--color-text-primary', '--color-background-body', '--color-border-emphasized']) expect(T[k], k).toBeTruthy();
    expect(T['--color-accent']).toBe(T['--mp-blue']);
    expect(T['--color-background-body']).toBe(T['--mp-page']);
    expect(T['--color-text-primary']).toBe(T['--mp-ink']);
  });
  it('no light / dark switching is left in the theme', () => {
    expect(css).not.toMatch(/light-dark\(|prefers-color-scheme|data-theme=/);
    expect(css).toMatch(/color-scheme:\s*light/);
  });
  it('no old palette name is left anywhere in the styles', () => {
    const app = readFileSync(resolve(__dirname, '../styles/app.css'), 'utf8');
    expect(css + app).not.toMatch(/--mp-(cream|terracotta|amber|indigo|ink-deep|navy|navy-deep|navy-raise|navy-bar|navy-edge|rose|green|periwinkle|royal|royal-text|cyan|sky|mint|mint-lite|mint-ink|coral|coral-lite|coral-ink|ice|ice-2|ice-line|mist|panel|panel-deep|lilac|peri|yellow-soft)(?![a-z0-9-])/);
  });
  it('the page is warm off-white and near-black, not blue', () => {
    expect(T['--mp-page']).toMatch(/^#f[0-9a-f]{5}$/i);
    const [r, g, b] = hex('--mp-ink');
    expect(Math.max(r, g, b)).toBeLessThan(40);
  });
});

// Body text: 7:1.
const BODY: [string, string, string][] = [
  ['--mp-ink', '--mp-page', 'body text on the page'], ['--mp-ink', '--mp-paper', 'body text on paper (tiles, popups, bars, fields)'], ['--mp-ink', '--mp-page-2', 'body text on the second-level surface'],
  ['--mp-ink-soft', '--mp-page', 'secondary text on the page'], ['--mp-ink-soft', '--mp-paper', 'secondary text on paper'], ['--mp-ink-soft', '--mp-page-2', 'secondary text on the second-level surface'],
  ['--mp-white', '--mp-blue', 'the label of a primary (blue) button'], ['--mp-white', '--mp-blue-deep', 'the label of a primary button when hovered'], ['--mp-white', '--mp-ink', 'a chosen option (ink pill) and the open menu item'],
  ['--mp-blue', '--mp-page', 'blue text (links, the active tab) on the page'], ['--mp-blue', '--mp-paper', 'blue text on paper'],
  ['--mp-ink', '--mp-green-soft', 'the yes buttons'], ['--mp-ink', '--mp-red-soft', 'the no buttons'], ['--mp-ink', '--mp-amber-soft', 'warning notes'],
  ['--mp-green-ink', '--mp-paper', 'success text on paper'], ['--mp-red-ink', '--mp-paper', 'error text on paper'], ['--mp-amber-ink', '--mp-paper', 'warning text on paper'],
  ['--mp-amber-ink', '--mp-page', 'warning text on the page'], ['--mp-white', '--mp-ink', 'the notification count badge (white text on ink)'],
];
// Other text: 4.5:1 (AA).
const TEXT: [string, string, string][] = [
  ['--mp-green-ink', '--mp-page', 'success text on the page'], ['--mp-red-ink', '--mp-page', 'error text on the page'], ['--mp-green-ink', '--mp-green-soft', 'success text on its fill'],
  ['--mp-red-ink', '--mp-red-soft', 'error text on its fill'], ['--mp-amber-ink', '--mp-amber-soft', 'warning text on its fill'], ['--mp-placeholder', '--mp-paper', 'placeholder in a field'],
  ['paper:--color-text-secondary', '--mp-paper', 'secondary text inside popups'], ['--color-text-disabled', '--mp-page', 'a disabled label'],
];
// Controls, lines and graphics that carry meaning: 3:1.
const UI: [string, string, string][] = [
  ['--mp-blue', '--mp-page', 'focus ring and active tab line against the page'], ['--mp-blue', '--mp-paper', 'focus ring against paper'], ['--mp-blue', '--mp-page-2', 'focus ring against the second-level surface'],
  ['--mp-field-line', '--mp-page', 'field and outline-button line against the page'], ['--mp-field-line', '--mp-paper', 'field line against paper'], ['--mp-field-line', '--mp-page-2', 'field line against the second-level surface'],
  ['--mp-ink', '--mp-page-2', 'progress fill against its track'], ['--mp-green-ink', '--mp-page-2', 'finished progress fill against its track'],
  ['--mp-ink', '--mp-paper', 'icons and the badge border against paper'],
  ['--mp-ink-soft', '--mp-paper', 'the neutral section marker against paper'], ['--mp-ink-soft', '--mp-page', 'the neutral section marker against the page'],
  ['--mp-green-ink', '--mp-green-soft', 'the yes button line against its fill'], ['--mp-red-ink', '--mp-red-soft', 'the no button line against its fill'],
];

describe('WCAG contrast from the tokens', () => {
  for (const [fg, bg, what] of BODY) it('body text: ' + what + ' (' + fg + ' on ' + bg + ') is at least 7:1', () => { expect(contrast(fg, bg), what).toBeGreaterThanOrEqual(7); });
  for (const [fg, bg, what] of TEXT) it('text: ' + what + ' (' + fg + ' on ' + bg + ') is at least 4.5:1', () => { expect(contrast(fg, bg), what).toBeGreaterThanOrEqual(4.5); });
  for (const [fg, bg, what] of UI) it('control: ' + what + ' (' + fg + ' against ' + bg + ') is at least 3:1', () => { expect(contrast(fg, bg), what).toBeGreaterThanOrEqual(3); });
  it('no section has a colour of its own: the markers are neutral and the old section colours are gone', () => {
    expect(css).not.toMatch(/--sec-(review|explore|family|admin|help)\s*:/);
    expect(css).toMatch(/\[data-section\] \{ --sec: var\(--mp-ink-soft\)/);
  });
  it('there is no yellow anywhere; the notification count badge is solid ink with white text and a white ring', () => {
    const app = readFileSync(resolve(__dirname, '../styles/app.css'), 'utf8');
    expect(css + app).not.toMatch(/--mp-yellow|#FFD400/i);
    expect(app).toMatch(/\.kiosk-count \{[^}]*background: var\(--mp-ink\)[^}]*color: var\(--mp-white\)[^}]*2px solid var\(--mp-white\)/);
    expect(app).toMatch(/\.kiosk-count \{ background: var\(--mp-blue\); \}/);  // the accent pass makes the badge blue
  });
  it('the blue accent marks state only: primary button, focus ring, active tab, selected states, count badge', () => {
    const app = readFileSync(resolve(__dirname, '../styles/app.css'), 'utf8').split('\n');
    const lines = app.filter(l => /var\(--mp-blue(-deep)?\)/.test(l)).map(l => l.trim().split(' {')[0]);
    for (const sel of lines) expect(sel, sel).toMatch(/astryx-button\[data-variant="primary"\]|focus|\[role="tab"\]|astryx-text|caret|nc-opt\.on|itile\.on|tablist|ex-select|astryx-selector|kiosk-(tool|count)|rv-ans|side-nav|progress-bar|radiogroup|aria-pressed/);
  });
});

describe('the motion tokens (skin.css) and the motion layer (styles/motion.css)', () => {
  const motion = readFileSync(resolve(__dirname, '../styles/motion.css'), 'utf8');
  it('durations are short: quick 120, base 200, slow 320 ms at most', () => {
    expect(css).toMatch(/--mp-dur-quick:\s*120ms/); expect(css).toMatch(/--mp-dur-base:\s*200ms/); expect(css).toMatch(/--mp-dur-slow:\s*320ms/);
  });
  it('the motion layer collapses completely under prefers-reduced-motion', () => {
    expect(motion).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[^@]*animation: none !important; transition: none !important/);
  });
  it('hover effects are only for a real pointer', () => {
    const outside = motion.replace(/@media \(hover: hover\) and \(pointer: fine\) \{[\s\S]*?\n\}/, '');
    expect(outside).not.toMatch(/:hover/);
  });
  it('only transform and opacity are animated (named paint-only exceptions: focus ring offset, the tick dash)', () => {
    const frames = [...motion.matchAll(/@keyframes ([\w-]+) \{([^@]*?)\n/g)].map(m => m[0]);
    const props = frames.join('\n').match(/(?:from|to|\d+%)\s*\{[^}]*\}/g) ?? [];
    for (const p of props) for (const d of p.replace(/^[^{]*\{|\}$/g, '').split(';').map(x => x.split(':')[0].trim()).filter(Boolean)) expect(['opacity', 'transform', 'outline-offset', 'stroke-dashoffset'], d).toContain(d);
  });
});
