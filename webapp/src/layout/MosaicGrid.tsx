import {Children, forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {IconButton} from '@astryxdesign/core/IconButton';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {IconChevronLeft, IconChevronRight, IconFirst, IconLast, IconTilesLarge, IconTilesSmall} from './icons';
import {S} from '../strings';

/**
 * MosaicGrid: ONE continuous set of picture tiles in a few rows that scroll sideways (CSS grid, grid-auto-flow: column dense). Every 7th tile is a large FEATURE tile
 * that spans two rows and two columns. Round arrows move one screen; scroll-snap lets a finger swipe; ArrowLeft / ArrowRight page too. The page itself never scrolls
 * up and down: the grid fills the room it is given (the screen must give it a definite height).
 *
 * DOM order = reading order of the grid = column by column (down, then across), which is also the order the tiles are laid out in, so Tab follows the picture.
 * The list is a real <ul>; each tile is one <li>.
 */

export type Density = 'large' | 'small';

/** Rows of tiles for a density and a window shape. Landscape: 2 rows (larger) or 3 (smaller). Portrait is taller than wide, so one more row each: 3 and 4. */
export function rowsFor(density: Density, portrait: boolean): number {
  return (density === 'large' ? 2 : 3) + (portrait ? 1 : 0);
}

/** How many tiles are 'in step' with a feature: every FEATURE_EVERY-th tile (the 1st, 8th, 15th ...) is a feature. Fixed, so nothing reshuffles when the list re-renders. */
export const FEATURE_EVERY = 7;

/**
 * Is tile `i` (0-based) of `n` a feature tile? With fewer than 5 tiles there is no feature (a lone big tile next to nothing looks odd).
 * `every` 0 means only the first tile is a feature (Home).
 */
export function isFeature(i: number, n: number, every: number = FEATURE_EVERY): boolean {
  if (n < 5 || i < 0 || i >= n) return false;
  return every <= 0 ? i === 0 : i % every === 0;
}

const KEY = 'museum-review-density-v1';
function readDensity(who: string): Density {
  try { return window.localStorage.getItem(KEY + ':' + who) === 'small' ? 'small' : 'large'; } catch { return 'large'; }
}

/** The person's density choice, kept in localStorage per person (in try/catch: the page works without it). */
export function useDensity(who: string | undefined): [Density, (d: Density) => void] {
  const id = who || '-';
  const [d, setD] = useState<Density>(() => readDensity(id));
  useEffect(() => { setD(readDensity(id)); }, [id]);
  const set = useCallback((n: Density) => {
    setD(n);
    try { window.localStorage.setItem(KEY + ':' + id, n); } catch { /* private window: the choice lasts until the page is closed */ }
  }, [id]);
  return [d, set];
}

const portraitNow = () => typeof window !== 'undefined' && window.innerHeight > window.innerWidth;
/** True while the window is taller than wide. */
export function usePortrait(): boolean {
  const [p, setP] = useState(portraitNow);
  useEffect(() => {
    const f = () => setP(portraitNow());
    window.addEventListener('resize', f);
    return () => window.removeEventListener('resize', f);
  }, []);
  return p;
}

const reduced = () => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** The two-state switch at the top right of a screen: fewer larger tiles / more smaller tiles. */
export function DensitySwitch({value, onChange}: {value: Density; onChange(d: Density): void}) {
  return (
    <SegmentedControl label={S.mosaic.density} value={value} onChange={v => onChange(v === 'small' ? 'small' : 'large')} size="lg" className="mg-density" id="density">
      <SegmentedControlItem value="large" label={S.mosaic.larger} isLabelHidden icon={<IconTilesLarge />} />
      <SegmentedControlItem value="small" label={S.mosaic.smaller} isLabelHidden icon={<IconTilesSmall />} />
    </SegmentedControl>
  );
}

export interface MosaicHandle { toScreen(n: number, instant?: boolean): void }
export interface MosaicProps {
  children: ReactNode;
  label: string;
  rows: number;
  /** width of a normal tile divided by its height */
  ratio?: number;
  /** 0 = only the first tile is a feature */
  featureEvery?: number;
  /** a key that changes whenever the list is replaced (a new set of tiles): the grid then goes to `land` */
  resetKey?: string;
  land?: 'start' | 'end' | number;
  /** screens before this list, and the total over all lists (Browse shows many lists one after another) */
  pageBase?: number;
  pageTotal?: number;
  hasPrevSet?: boolean; hasNextSet?: boolean; onPrevSet?(): void; onNextSet?(): void;
  /** makes the position text a button (opens a "Go to" popup), and adds First / Last buttons */
  onJump?(): void; onFirst?(): void; onLast?(): void;
  onScreens?(screens: number): void;
  empty?: ReactNode;
  className?: string;
}

/** Tiles in `children` (one element each, keyed). */
export const MosaicGrid = forwardRef<MosaicHandle, MosaicProps>(function MosaicGrid(
  {children, label, rows, ratio = 0.8, featureEvery = FEATURE_EVERY, resetKey = '', land = 'start', pageBase = 0, pageTotal, hasPrevSet, hasNextSet, onPrevSet, onNextSet, onJump, onFirst, onLast, onScreens, empty, className = ''}, ref) {
  const scroller = useRef<HTMLUListElement>(null);
  const [st, setSt] = useState({screen: 1, screens: 1, atStart: true, atEnd: true});
  const items = Children.toArray(children);
  const n = items.length;

  const measure = useCallback(() => {
    const el = scroller.current;
    if (!el || !el.clientWidth) return;
    const max = el.scrollWidth - el.clientWidth;
    const screens = max <= 2 ? 1 : Math.ceil(el.scrollWidth / el.clientWidth - 0.02);
    const atStart = el.scrollLeft <= 2, atEnd = max <= 2 || el.scrollLeft >= max - 2;
    const screen = atEnd ? screens : Math.min(screens, Math.max(1, Math.round(el.scrollLeft / el.clientWidth) + 1));
    setSt(p => (p.screen === screen && p.screens === screens && p.atStart === atStart && p.atEnd === atEnd ? p : {screen, screens, atStart, atEnd}));
  }, []);
  useEffect(() => { onScreens?.(st.screens); }, [st.screens, onScreens]);

  useEffect(() => {
    measure();
    const el = scroller.current;
    if (!el) return;
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener('resize', measure);
    return () => { ro?.disconnect(); window.removeEventListener('resize', measure); };
  }, [measure, n, rows, ratio]);

  // a new list: show its start (or end, or one screen of it) at once
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    el.scrollTo({left: land === 'end' ? el.scrollWidth : land === 'start' ? 0 : land * el.clientWidth, behavior: 'auto'});
    measure();
  }, [resetKey]);   // eslint-disable-line react-hooks/exhaustive-deps

  const slide = useCallback((left: number, instant?: boolean) => {
    scroller.current?.scrollTo({left, behavior: instant || reduced() ? 'auto' : 'smooth'});
  }, []);
  useImperativeHandle(ref, () => ({toScreen: (k, instant) => { const el = scroller.current; if (el) slide(Math.max(0, k) * el.clientWidth, instant); }}), [slide]);

  const canPrev = !st.atStart || !!hasPrevSet, canNext = !st.atEnd || !!hasNextSet;
  function go(dir: 1 | -1) {
    const el = scroller.current;
    if (!el) return;
    if (dir > 0) { if (!st.atEnd) slide(el.scrollLeft + el.clientWidth); else if (hasNextSet) onNextSet?.(); }
    else if (!st.atStart) slide(el.scrollLeft - el.clientWidth);
    else if (hasPrevSet) onPrevSet?.();
  }
  function onKey(ev: KeyboardEvent) {
    if (ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    const t = ev.target as HTMLElement;
    if (t.closest('input, textarea, select, [role="combobox"]')) return;
    if (ev.key === 'ArrowRight' && canNext) { ev.preventDefault(); go(1); }
    else if (ev.key === 'ArrowLeft' && canPrev) { ev.preventDefault(); go(-1); }
  }

  const total = pageTotal ?? st.screens, here = pageBase + st.screen;
  const posText = S.mosaic.pageOf(here, Math.max(total, here));
  return (
    <div className={'mg ' + className} data-rows={rows} style={{'--ratio': String(ratio)} as React.CSSProperties}>
      <div className="mg-view" onKeyDown={onKey}>
        {n === 0 && empty ? <div className="mg-empty">{empty}</div> : (
          <ul className="mg-scroll" ref={scroller} onScroll={measure} aria-label={label}>
            {items.map((it, i) => <li key={(it as {key?: string}).key ?? i} className={'mg-item' + (isFeature(i, n, featureEvery) ? ' mg-feature' : '')}>{it}</li>)}
          </ul>
        )}
        {n > 0 && (
          <>
            <div className="mg-fade mg-fade-l" data-on={canPrev} aria-hidden="true" />
            <div className="mg-fade mg-fade-r" data-on={canNext} aria-hidden="true" />
            <IconButton label={S.mosaic.prev} icon={<IconChevronLeft />} variant="secondary" size="lg" className="mg-arrow mg-prev" id="mg-prev" isDisabled={!canPrev} onClick={() => go(-1)} />
            <IconButton label={S.mosaic.next} icon={<IconChevronRight />} variant="secondary" size="lg" className="mg-arrow mg-next" id="mg-next" isDisabled={!canNext} onClick={() => go(1)} />
          </>
        )}
      </div>
      {(total > 1 || onJump) && n > 0 && (
        <div className="kiosk-pagebar mg-bar">
          {onFirst && <IconButton label={S.mosaic.first} id="pg-first" icon={<IconFirst />} variant="secondary" size="lg" isDisabled={!canPrev} onClick={onFirst} />}
          {onJump
            ? <Button label={posText} id="pg-goto" variant="ghost" size="lg" aria-haspopup="dialog" onClick={onJump} />
            : <p className="kiosk-pagetext" id="mg-pos" role="status">{posText}</p>}
          {onLast && <IconButton label={S.mosaic.last} id="pg-last" icon={<IconLast />} variant="secondary" size="lg" isDisabled={!canNext} onClick={onLast} />}
        </div>
      )}
    </div>
  );
});
