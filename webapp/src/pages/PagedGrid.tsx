import {useCallback, useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {IconButton} from '@astryxdesign/core/IconButton';
import {IconChevronLeft, IconChevronRight} from '../layout/icons';
import {S} from '../strings';

/** How many tiles fit the box (columns by width, rows by height), at least one of each. Pure, so it is tested. */
export function gridShape(w: number, h: number, minW = 210, minH = 150, gap = 12): {cols: number; rows: number} {
  const cols = Math.max(1, Math.floor((w + gap) / (minW + gap))), rows = Math.max(1, Math.floor((h + gap) / (minH + gap)));
  return {cols, rows};
}

/**
 * A grid of tiles that pages instead of scrolling. The box measures itself; `onShape` tells the screen how many tiles one page holds (so it asks the
 * server for exactly that many). Previous / Next buttons under the grid; swipe is not needed because every page is one tap away.
 */
export function PagedGrid({total, page, setPage, per, onShape, children, label, minW = 210, minH = 150, empty}: {
  total: number; page: number; setPage(p: number): void; per: number; onShape(per: number): void; children: ReactNode; label: string; minW?: number; minH?: number; empty?: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [shape, setShape] = useState({cols: 3, rows: 2});
  const measure = useCallback(() => {
    const el = box.current;
    if (!el || !el.clientWidth || !el.clientHeight) return;
    const n = gridShape(el.clientWidth, el.clientHeight, minW, minH);
    setShape(p => (p.cols === n.cols && p.rows === n.rows ? p : n));
  }, [minW, minH]);
  useLayoutEffect(() => {
    measure();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    if (box.current) ro?.observe(box.current);
    return () => ro?.disconnect();
  }, [measure]);
  useLayoutEffect(() => { onShape(shape.cols * shape.rows); }, [shape, onShape]);
  const pages = Math.max(1, Math.ceil(total / Math.max(1, per)));
  return (
    <div className="pg">
      <div className="pg-box" ref={box}>
        {total === 0 && empty ? <div className="pg-empty">{empty}</div> : (
          <div className="pg-grid" role="group" aria-label={label} data-cols={shape.cols} data-rows={shape.rows}
            style={{gridTemplateColumns: 'repeat(' + shape.cols + ', minmax(0, 1fr))', gridTemplateRows: 'repeat(' + shape.rows + ', minmax(0, 1fr))'}}>{children}</div>
        )}
      </div>
      {pages > 1 && (
        <div className="kiosk-pagebar">
          <IconButton label="Previous page" icon={<IconChevronLeft />} variant="secondary" size="lg" isDisabled={page <= 0} onClick={() => setPage(page - 1)} />
          <p className="kiosk-pagetext" role="status">{S.explore.pageOf(page + 1, pages)}</p>
          <IconButton label="Next page" icon={<IconChevronRight />} variant="secondary" size="lg" isDisabled={page >= pages - 1} onClick={() => setPage(page + 1)} />
        </div>
      )}
    </div>
  );
}
