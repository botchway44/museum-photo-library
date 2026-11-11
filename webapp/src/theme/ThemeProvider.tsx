import type {ReactNode} from 'react';
import {Theme} from '@astryxdesign/core/theme';
import {appTheme, THEME_MODE} from './index';

/** The one theme. (There is no colour-mode choice any more: see theme/index.ts and theme/skin.css.) */
export function ThemeProvider({children}: {children: ReactNode}) {
  return <Theme theme={appTheme} mode={THEME_MODE}>{children}</Theme>;
}
