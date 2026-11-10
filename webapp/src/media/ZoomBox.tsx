import {useCallback, useEffect, useRef, useState, type ReactNode} from 'react';
import {IconButton} from '@astryxdesign/core/IconButton';
import {clampView, fitView, panBy, pinch, wheelFactor, zoomAt, type View} from '../logic/reviewLogic';
import {S} from '../strings';

/** The zoom box the + - 0 keys act on (the one last pointed at or focused). */
interface ZH { zoomIn(): void; zoomOut(): void; reset(): void; el: HTMLElement | null }
let active: ZH | null = null;
const all = new Set<ZH>();
export function zoomKey(k: string): boolean {
  const list = [...all].filter(z => z.el && document.contains(z.el));
  const cur = active && list.includes(active) ? active : list[0];
  if (!cur) return false;
  if (k === '+' || k === '=') cur.zoomIn();
  else if (k === '-' || k === '_') cur.zoomOut();
  else if (k === '0') list.forEach(z => z.reset());
  else return false;
  return true;
}

const IconPlus = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>;
const IconMinus = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M5 12h14" /></svg>;
const IconFit = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg>;

/**
 * Zoom and pan for one picture. Buttons (+, -, whole picture), two-finger pinch, double tap / double click, Ctrl or Cmd + wheel, drag to move
 * while zoomed, keys + - 0. The picture is moved with a CSS transform set from script. The maths is in logic/reviewLogic.ts (tested against the classic viewer).
 */
export function ZoomBox({children, label, className = ''}: {children: ReactNode; label: string; className?: string}) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>(fitView());
  const viewRef = useRef(view);
  const pointers = useRef(new Map<number, {x: number; y: number}>());
  const drag = useRef<{x: number; y: number} | null>(null);
  const pinch0 = useRef(0);
  const moved = useRef(0);

  const apply = useCallback((v: View) => { viewRef.current = v; setView(v); }, []);
  const size = () => ({w: box.current?.clientWidth || 1, h: box.current?.clientHeight || 1});
  const local = (e: {clientX: number; clientY: number}) => { const r = box.current!.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; };
  const zoomTo = useCallback((s: number, px?: number, py?: number) => {
    const z = size();
    apply(zoomAt(viewRef.current, s, px ?? z.w / 2, py ?? z.h / 2, z.w, z.h));
  }, [apply]);

  useEffect(() => {
    const handle = {zoomIn: () => zoomTo(viewRef.current.s * 1.5), zoomOut: () => zoomTo(viewRef.current.s / 1.5), reset: () => apply(fitView()), el: box.current};
    all.add(handle);
    return () => { all.delete(handle); if (active === handle) active = null; };
  }, [zoomTo, apply]);

  useEffect(() => {   // wheel must be non-passive to stop the browser's own page zoom on Ctrl + wheel
    const el = box.current;
    if (!el) return;
    const onWheel = (ev: WheelEvent) => {
      if (!(ev.ctrlKey || ev.metaKey)) return;
      ev.preventDefault();
      const p = local(ev), z = size();
      apply(zoomAt(viewRef.current, viewRef.current.s * wheelFactor(ev.deltaY), p.x, p.y, z.w, z.h));
    };
    el.addEventListener('wheel', onWheel, {passive: false});
    return () => el.removeEventListener('wheel', onWheel);
  }, [apply]);

  const mark = () => { const h = [...all].find(z => z.el === box.current); if (h) active = h; };
  const dist = () => { const [a, b] = [...pointers.current.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const mid = () => { const [a, b] = [...pointers.current.values()]; return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2}; };

  return (
    <div ref={box} className={'zoombox ' + className + (view.s > 1 ? ' zoomed' : '')} data-zoom={view.s.toFixed(2)} role="group" aria-label={label}
      onPointerEnter={mark} onFocus={mark}
      onDoubleClick={ev => { if ((ev.target as HTMLElement).closest('.zctl')) return; const p = local(ev); if (viewRef.current.s > 1) apply(fitView()); else zoomTo(2.5, p.x, p.y); }}
      onPointerDown={ev => {
        if ((ev.target as HTMLElement).closest('.zctl')) return;
        pointers.current.set(ev.pointerId, local(ev));
        moved.current = 0;
        if (pointers.current.size === 2) { pinch0.current = dist(); drag.current = null; }
        else if (viewRef.current.s > 1) { drag.current = local(ev); try { box.current!.setPointerCapture(ev.pointerId); } catch { /* not capturable */ } }
      }}
      onPointerMove={ev => {
        if (!pointers.current.has(ev.pointerId)) return;
        const p = local(ev), z = size();
        pointers.current.set(ev.pointerId, p);
        if (pointers.current.size >= 2 && pinch0.current > 0) {
          const d = dist(), m = mid();
          apply(pinch(viewRef.current, pinch0.current, d, m.x, m.y, z.w, z.h));
          pinch0.current = d; moved.current = 99;
        } else if (drag.current && viewRef.current.s > 1) {
          const dx = p.x - drag.current.x, dy = p.y - drag.current.y;
          moved.current += Math.abs(dx) + Math.abs(dy);
          drag.current = p;
          apply(panBy(viewRef.current, dx, dy, z.w, z.h));
        }
      }}
      onPointerUp={ev => { pointers.current.delete(ev.pointerId); if (pointers.current.size < 2) pinch0.current = 0; if (!pointers.current.size) drag.current = null; }}
      onPointerCancel={ev => { pointers.current.delete(ev.pointerId); if (pointers.current.size < 2) pinch0.current = 0; if (!pointers.current.size) drag.current = null; }}
      onClickCapture={ev => { if (moved.current > 6) { ev.stopPropagation(); ev.preventDefault(); moved.current = 0; } }}   // a drag must not also tap a face under the finger
    >
      <div className="zoominner" style={view.s === 1 ? undefined : {transform: `translate(${view.x.toFixed(2)}px,${view.y.toFixed(2)}px) scale(${view.s.toFixed(4)})`}}>{children}</div>
      <div className="zctl" role="group" aria-label={'Zoom: ' + label} onPointerDown={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}>
        <IconButton label={S.review.zoomIn} icon={<IconPlus />} variant="secondary" size="lg" onClick={() => zoomTo(viewRef.current.s * 1.5)} />
        <IconButton label={S.review.zoomOut} icon={<IconMinus />} variant="secondary" size="lg" onClick={() => zoomTo(viewRef.current.s / 1.5)} />
        <IconButton label={S.review.zoomFit} icon={<IconFit />} variant="secondary" size="lg" onClick={() => apply(fitView())} />
      </div>
    </div>
  );
}
export {clampView};
