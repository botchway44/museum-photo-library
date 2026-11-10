/**
 * THEME ENTRY (2 of 3): the only TypeScript that names a theme, plus the colour-mode preference.
 *
 * The look of the app is organised in three files inside src/theme/:
 *   theme.css  which stylesheets load (Astryx reset, Astryx components, the base theme, then skin.css)
 *   skin.css   tablet adjustments and the place to override any Astryx token (fonts, radii, sizes, colours). Edit this to restyle.
 *   index.ts   this file: the Astryx theme object and the light / dark / system choice.
 * The colours themselves come from Astryx's neutral theme (light and dark). The user's own template can replace it by changing the
 * imports in this file and theme.css, or by overriding tokens in skin.css. Layout rules (bottom bar, tile grid) are in ../styles/app.css.
 */
import './theme.css';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';

export const appTheme = neutralTheme;

export type Mode = 'system' | 'light' | 'dark';
export const MODES: {id: Mode; label: string}[] = [
  {id: 'system', label: 'Automatic'},
  {id: 'light', label: 'Light'},
  {id: 'dark', label: 'Dark'},
];
export const DEFAULT_MODE: Mode = 'system';
export const MODE_KEY = 'museum-review-mode-v1';

export function isMode(v: unknown): v is Mode {
  return v === 'system' || v === 'light' || v === 'dark';
}
export function loadMode(storage: Pick<Storage, 'getItem'> = window.localStorage): Mode {
  try {
    const v = storage.getItem(MODE_KEY);
    return isMode(v) ? v : DEFAULT_MODE;
  } catch {
    return DEFAULT_MODE;
  }
}
/** Remembers the choice in this browser only (a display preference, not personal data). */
export function saveMode(mode: Mode, storage: Pick<Storage, 'setItem'> = window.localStorage) {
  try {
    storage.setItem(MODE_KEY, mode);
  } catch {
    /* private mode: the choice just is not remembered */
  }
}
