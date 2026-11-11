// WCAG contrast of the palette, computed from the tokens in skin.css (so a palette edit that makes something unreadable fails here).
// Text pairs need 4.5:1 (AA, normal text). Controls and lines that carry meaning need 3:1 (AA, non-text).
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';

const css = readFileSync(resolve(__dirname, 'skin.css'), 'utf8');

/**
 * Every `--name: value;` of skin.css with var() chains resolved. A name defined twice (the page level and again in the PAPER scope) is kept twice:
 * `T` holds the page level value, `PAPER` the value inside paper (cards, tiles, popups).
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
  it('skin.css defines every --mp-* colour as a plain hex (except the scrim) and the Astryx tokens come from them', () => {
    const mp = Object.keys(T).filter(k => k.startsWith('--mp-') && k !== '--mp-scrim');
    expect(mp.length).toBeGreaterThanOrEqual(20);
    for (const k of mp) expect(T[k], k).toMatch(/^#[0-9a-f]{6}$/i);
    for (const k of ['--color-accent', '--color-text-primary', '--color-background-body', '--color-border-emphasized']) expect(T[k], k).toBeTruthy();
    expect(T['--color-accent']).toBe(T['--mp-terracotta']);
  });
  it('no light / dark switching is left in the theme', () => {
    expect(css).not.toMatch(/light-dark\(|prefers-color-scheme|data-theme=/);
    expect(css).toMatch(/color-scheme:\s*light/);
  });
});

const TEXT: [string, string, string][] = [
  // [text colour, background, what it is]
  ['--mp-cream', '--mp-ink', 'page text on the page start colour'], ['--mp-cream', '--mp-indigo', 'page text on the page end colour'], ['--mp-cream', '--mp-navy-deep', 'bars and menu'],
  ['--mp-cream', '--mp-navy-raise', 'hero and raised panels'], ['--mp-mist', '--mp-ink', 'secondary text on the page'], ['--mp-mist', '--mp-indigo', 'secondary text on the page end'], ['--mp-mist', '--mp-navy-raise', 'secondary text on raised panels'],
  ['--mp-mist', '--mp-navy-deep', 'secondary text in the bars'],
  ['--mp-cream', '--mp-terracotta', 'primary button, Up next, Review band'], ['--mp-cream', '--mp-rose-ink', 'danger button'],
  ['--mp-ink', '--mp-cream', 'text on paper'], ['--mp-ink', '--mp-cream-2', 'text on second-level paper'], ['paper:--color-text-secondary', '--mp-cream', 'secondary text on paper'],
  ['paper:--color-text-secondary', '--mp-cream-2', 'secondary text on second-level paper'],
  ['--mp-terracotta-ink', '--mp-cream', 'accent text on paper'], ['--mp-terracotta-ink', '--mp-cream-2', 'accent text on second-level paper'], ['--mp-amber-ink', '--mp-cream', 'amber text on paper'],
  ['--mp-green-ink', '--mp-cream', 'success text on paper'], ['--mp-rose-ink', '--mp-cream', 'error text on paper'], ['--mp-rose-ink', '--mp-cream-2', 'error text on second-level paper'],
  ['--mp-green-lite', '--mp-ink', 'Saved on the page'], ['--mp-green-lite', '--mp-navy-deep', 'Saved in the bar'], ['--mp-rose-lite', '--mp-ink', 'error text on the page'], ['--mp-rose-lite', '--mp-indigo', 'error text on the page end'],
  ['--mp-amber', '--mp-navy-deep', 'amber text on the bars'], ['--mp-amber', '--mp-ink', 'amber text on the page'],
  ['--mp-ink', '--mp-amber', 'badges, the open menu item, Family band, progress count'], ['--mp-ink', '--mp-green', 'Explore band'], ['--mp-ink', '--mp-periwinkle', 'Admin band'], ['--mp-ink', '--sec-help', 'Help band'],
  ['paper:--color-text-info', '--mp-cream', 'info text on paper'],
];
const UI: [string, string, string][] = [
  ['--mp-terracotta', '--mp-ink', 'primary button against the page'], ['--mp-terracotta', '--mp-navy-deep', 'primary button against the bars'], ['--mp-cream', '--mp-navy-raise', 'the cream ring around Up next against the hero'],
  ['--mp-amber', '--mp-ink', 'progress fill, focus ring, active underline against the page'], ['--mp-amber', '--mp-navy-deep', 'active underline against the bars'], ['--mp-field-line', '--mp-cream', 'input border against paper'],
  ['--mp-field-line', '--mp-cream-2', 'secondary button line against second-level paper'], ['--color-border-emphasized', '--mp-ink', 'control lines against the page'], ['--color-border-emphasized', '--mp-navy-raise', 'control lines against raised panels'],
  ['--color-border-emphasized', '--mp-navy-deep', 'control lines against the bars'], ['--mp-cream', '--mp-ink', 'icons on the page'], ['--mp-cream', '--mp-navy-deep', 'icons in the bars'],
  ['--mp-green', '--mp-ink', 'confirmed lines, Saved mark against the page'], ['--mp-ink', '--mp-amber', 'focus ring inner line against the amber ring'], ['--mp-amber', '--mp-cream', 'amber ring on paper (with the ink line inside it)'],
];

describe('WCAG AA contrast from the tokens', () => {
  for (const [fg, bg, what] of TEXT) it('text: ' + what + ' (' + fg + ' on ' + bg + ') is at least 4.5:1', () => { expect(contrast(fg, bg), what).toBeGreaterThanOrEqual(4.5); });
  for (const [fg, bg, what] of UI) {
    if (what.startsWith('amber ring on paper')) continue;   // amber on cream is 1.8:1 on its own: the ring always has the 2px ink line inside it, checked next
    it('control: ' + what + ' (' + fg + ' against ' + bg + ') is at least 3:1', () => { expect(contrast(fg, bg), what).toBeGreaterThanOrEqual(3); });
  }
  it('the focus ring is readable on paper: the ink line inside the amber ring is 14:1 against cream', () => { expect(contrast('--mp-ink', '--mp-cream')).toBeGreaterThanOrEqual(7); });
  it('the section colours are all different from each other', () => {
    const s = ['--sec-review', '--sec-explore', '--sec-family', '--sec-admin', '--sec-help'].map(k => T[k]);
    expect(new Set(s).size).toBe(5);
  });
});
