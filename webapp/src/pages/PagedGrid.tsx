import {useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {IconButton} from '@astryxdesign/core/IconButton';
import {TextInput} from '@astryxdesign/core/TextInput';
import {IconChevronLeft, IconChevronRight, IconFirst, IconLast} from '../layout/icons';
import {S} from '../strings';

/** How many tiles fit the box (columns by width, rows by height), at least one of each. Pure, so it is tested. */
export function gridShape(w: number, h: number, minW = 210, minH = 150, gap = 12): {cols: number; rows: number} {
  const cols = Math.max(1, Math.floor((w + gap) / (minW + gap))), rows = Math.max(1, Math.floor((h + gap) / (minH + gap)));
  return {cols, rows};
}

/** The "Go to" popup: a page number (1-based; `onGo` gets the 0-based page) and, optionally, extra ways to jump. Used by Browse and by the paged grid. */
export function JumpDialog({isOpen, onOpenChange, pages, page, onGo, renderJump}: {isOpen: boolean; onOpenChange(o: boolean): void; pages: number; page: number; onGo(p: number): void; renderJump?: (close: () => void) => ReactNode}) {
  const [num, setNum] = useState('');
  useEffect(() => { if (isOpen) setNum(String(page + 1)); }, [isOpen, page]);
  const go = () => { const n = Math.floor(Number(num)); if (n >= 1 && n <= pages) { onGo(n - 1); onOpenChange(false); } };
  return (
    <Dialog isOpen={isOpen} onOpenChange={onOpenChange} width={520}>
      <DialogHeader title={S.explore.goTo} onOpenChange={onOpenChange} />
      <div className="ex-pop" id="goto-pop">
        <form onSubmit={ev => { ev.preventDefault(); go(); }} className="ex-gorow">
          <TextInput label={S.explore.pageNumber(pages)} id="goto-num" value={num} onChange={setNum} size="lg" />
          <Button label={S.explore.go} id="goto-go" type="submit" variant="primary" size="lg" />
        </form>
        {renderJump?.(() => onOpenChange(false))}
      </div>
    </Dialog>
  );
}

/**
 * A grid of tiles that pages instead of scrolling. The box measures itself; `onShape` tells the screen how many tiles one page holds (so it asks the
 * server for exactly that many). Previous / Next buttons under the grid; swipe is not needed because every page is one tap away.
 */
export function PagedGrid({total, page, setPage, per, onShape, children, label, minW = 210, minH = 200, empty, renderJump}: {
  total: number; page: number; setPage(p: number): void; per: number; onShape(per: number): void; children: ReactNode; label: string; minW?: number; minH?: number; empty?: ReactNode;
  /** Extra ways to jump (for example a row of letters), shown in the "Go to" popup next to the page number. */
  renderJump?: (close: () => void) => ReactNode;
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
  const [jump, setJump] = useState(false);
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
          <IconButton label="First page" id="pg-first" icon={<IconFirst />} variant="secondary" size="lg" isDisabled={page <= 0} onClick={() => setPage(0)} />
          <IconButton label="Previous page" icon={<IconChevronLeft />} variant="secondary" size="lg" isDisabled={page <= 0} onClick={() => setPage(page - 1)} />
          <Button label={S.explore.pageOf(page + 1, pages)} id="pg-goto" variant="ghost" size="lg" aria-haspopup="dialog" onClick={() => setJump(true)} />
          <IconButton label="Next page" icon={<IconChevronRight />} variant="secondary" size="lg" isDisabled={page >= pages - 1} onClick={() => setPage(page + 1)} />
          <IconButton label="Last page" id="pg-last" icon={<IconLast />} variant="secondary" size="lg" isDisabled={page >= pages - 1} onClick={() => setPage(pages - 1)} />
        </div>
      )}
      <JumpDialog isOpen={jump} onOpenChange={setJump} pages={pages} page={page} onGo={n => setPage(n)} renderJump={renderJump} />
    </div>
  );
}
