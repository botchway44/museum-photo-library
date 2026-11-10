import {Children, useCallback, useEffect, useRef, useState, type ReactNode} from 'react';
import {IconButton} from '@astryxdesign/core/IconButton';
import {IconChevronLeft, IconChevronRight} from '../layout/icons';

/**
 * A horizontally paged grid (CSS scroll-snap): swipe, or use the previous / next buttons. How many tiles one page shows is set in app.css
 * (rows and columns per window shape), so the same code serves landscape, portrait and desktop. No page scrolling: only this strip moves.
 */
/** Tiles per page for the current window shape (kept in step with the grid rules in app.css). */
export function layoutFor(w: number, h: number): {cols: number; rows: number} {
  if (h > w) return {cols: 2, rows: 2};          // portrait
  if (w < 900) return {cols: 2, rows: 1};
  return {cols: w >= 1200 ? 4 : 3, rows: 1};
}

export function Pager({children, label}: {children: ReactNode; label: string}) {
  const strip = useRef<HTMLDivElement>(null);
  const [page, setPage] = useState(0);
  const [shape, setShape] = useState(() => layoutFor(window.innerWidth, window.innerHeight));
  const [pages, setPages] = useState(1);

  const measure = useCallback(() => {
    setShape(prev => { const n = layoutFor(window.innerWidth, window.innerHeight); return n.cols === prev.cols && n.rows === prev.rows ? prev : n; });
    const el = strip.current;
    if (!el || !el.clientWidth) return;
    setPages(Math.max(1, Math.round(el.scrollWidth / el.clientWidth)));
    setPage(Math.min(Math.round(el.scrollLeft / el.clientWidth), Math.max(0, Math.round(el.scrollWidth / el.clientWidth) - 1)));
  }, []);

  useEffect(() => {
    measure();
    const el = strip.current;
    if (!el) return;
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener('resize', measure);
    return () => { ro?.disconnect(); window.removeEventListener('resize', measure); };
  }, [measure, Children.count(children), shape.cols, shape.rows]);

  const per = shape.cols * shape.rows, items = Children.toArray(children), chunks: ReactNode[][] = [];
  for (let i = 0; i < items.length; i += per) chunks.push(items.slice(i, i + per));

  function go(dir: number) {
    const el = strip.current;
    if (!el) return;
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    el.scrollTo({left: el.scrollLeft + dir * el.clientWidth, behavior: reduce ? 'auto' : 'smooth'});
  }

  return (
    <div className="kiosk-pager">
      <div className="kiosk-strip" ref={strip} onScroll={measure} role="group" aria-label={label}>
        {chunks.map((chunk, i) => (
          <div className="kiosk-page" key={i} data-cols={shape.cols} data-rows={shape.rows} role="group" aria-label={'Page ' + (i + 1) + ' of ' + chunks.length}>{chunk}</div>
        ))}
      </div>
      {pages > 1 && (
        <div className="kiosk-pagebar">
          <IconButton label="Previous page" icon={<IconChevronLeft />} variant="secondary" size="lg" isDisabled={page <= 0} onClick={() => go(-1)} />
          <p className="kiosk-pagetext" role="status">Page {page + 1} of {pages}</p>
          <IconButton label="Next page" icon={<IconChevronRight />} variant="secondary" size="lg" isDisabled={page >= pages - 1} onClick={() => go(1)} />
        </div>
      )}
    </div>
  );
}
