/**
 * THEME ENTRY (2 of 3): the only TypeScript that names a theme. ONE theme, no light / dark / automatic and no stored preference.
 *
 * The look of the app is organised in three files inside src/theme/:
 *   theme.css  which stylesheets load (Astryx reset, Astryx components, the base theme, then skin.css)
 *   skin.css   THE PALETTE (the --mp-* colour names), the Astryx tokens derived from it, the paper scope and the section colours. Edit this to recolour.
 *   index.ts   this file: the Astryx theme object, its fixed mode, and which section colour belongs to which screen.
 * Layout rules (bottom bar, tile grid, screens) are in ../styles/app.css and use only the tokens defined in skin.css.
 */
import './theme.css';
import {neutralTheme} from '@astryxdesign/theme-neutral/built';

export const appTheme = neutralTheme;
/** Astryx colour mode, fixed. skin.css re-points every colour token, so nothing follows the system light / dark setting. */
export const THEME_MODE = 'light' as const;

/** The parts of the site that have a colour (skin.css: --sec-<id>). The same id is the `data-section` attribute on the screen, the tile band, the menu and the bar. */
export type SectionId = 'review' | 'explore' | 'family' | 'admin' | 'help' | 'home';
