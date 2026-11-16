/* Small line icons drawn here (no icon font, no CDN, no extra dependency). Decorative: the button that holds one carries the accessible name. */
import type {ReactNode} from 'react';

function Svg({children}: {children: ReactNode}) {
  return (
    <svg className="kiosk-icon" viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {children}
    </svg>
  );
}
export const IconMenu = () => <Svg><path d="M4 7h16M4 12h16M4 17h16" /></Svg>;
export const IconBack = () => <Svg><path d="M19 12H5M11 6l-6 6 6 6" /></Svg>;
export const IconHome = () => <Svg><path d="M4 11l8-7 8 7M6 10v10h12V10" /><path d="M10 20v-6h4v6" /></Svg>;
export const IconBell = () => <Svg><path d="M6 17V11a6 6 0 0112 0v6l1.5 2h-15z" /><path d="M10 21h4" /></Svg>;
/** A cog (Settings). Outline after the open-source Feather "settings" icon (MIT). */
export const IconGear = () => <Svg><circle cx="12" cy="12" r="3" /><path className="icon-gear" d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" /></Svg>;
export const IconLogout = () => <Svg><path d="M10 4H5v16h5" /><path d="M9 12h11M16 8l4 4-4 4" /></Svg>;   // arrow leaving a box
export const IconClose = () => <Svg><path d="M6 6l12 12M18 6L6 18" /></Svg>;
export const IconChevronRight = () => <Svg><path d="M9 5l7 7-7 7" /></Svg>;
export const IconChevronLeft = () => <Svg><path d="M15 5l-7 7 7 7" /></Svg>;
export const IconExternal = () => <Svg><path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6" /></Svg>;
export const IconHelp = () => <Svg><circle cx="12" cy="12" r="9" /><path d="M9.5 9.5a2.5 2.5 0 114 2c-.9.6-1.5 1.1-1.5 2.2M12 17h.01" /></Svg>;
export const IconFirst = () => <Svg><path d="M6 5v14M18 5l-7 7 7 7" /></Svg>;
export const IconLast = () => <Svg><path d="M18 5v14M6 5l7 7-7 7" /></Svg>;
export const IconTilesLarge = () => <Svg><rect x="4" y="4" width="7" height="16" rx="1.5" /><rect x="13" y="4" width="7" height="16" rx="1.5" /></Svg>;
export const IconTilesSmall = () => <Svg><rect x="3.5" y="4" width="4" height="7" rx="1" /><rect x="10" y="4" width="4" height="7" rx="1" /><rect x="16.5" y="4" width="4" height="7" rx="1" /><rect x="3.5" y="13" width="4" height="7" rx="1" /><rect x="10" y="13" width="4" height="7" rx="1" /><rect x="16.5" y="13" width="4" height="7" rx="1" /></Svg>;
export const IconInfo = () => <Svg><circle cx="12" cy="12" r="9" /><path d="M12 11v6M12 7.5h.01" /></Svg>;

/** A tick that draws itself (CSS: .kiosk-check path, styles/motion.css). pathLength=1 so the dash maths is the same for any size. */
export const IconCheckDraw = () => <svg className="kiosk-check" viewBox="0 0 24 24" width="1.1em" height="1.1em" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false"><path d="M5 12.5l4.5 4.5L19 7.5" pathLength="1" /></svg>;
