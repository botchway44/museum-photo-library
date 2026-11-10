import {useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {fitInside} from '../logic/reviewLogic';

/** A box that takes all the room it is given and shows its child at the picture's own shape, as large as fits (no page scrolling). The size is
 *  set from script on the element (allowed by the strict style policy) and again whenever the room changes. */
export function Fit({aspect, children, className = ''}: {aspect: number; children: ReactNode; className?: string}) {
  const box = useRef<HTMLDivElement>(null);
  const [d, setD] = useState({w: 0, h: 0});
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setD(prev => { const n = fitInside(el.clientWidth, el.clientHeight, aspect); return n.w === prev.w && n.h === prev.h ? prev : n; });
    measure();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener('resize', measure);
    return () => { ro?.disconnect(); window.removeEventListener('resize', measure); };
  }, [aspect]);
  return (
    <div className={'fit ' + className} ref={box}>
      <div className="fit-in" style={{width: d.w, height: d.h}}>{children}</div>
    </div>
  );
}
