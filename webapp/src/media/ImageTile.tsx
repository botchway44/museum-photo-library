import type {ReactNode} from 'react';
import {Thumb, type MediaKind} from './Thumb';
import {IconChevronRight} from '../layout/icons';

/**
 * A large picture tile: the picture fills the top (cropped around the detected face when `focus` is known, else the top centre), the title, a chevron and a short
 * description sit on a solid strip BELOW the picture, so the text never covers a face.
 * Only authenticated /media/* pictures. `alt` describes the picture and never claims an identity ("Photograph in the album X" when there is no name).
 */
export function ImageTile({id, kind = 'thumb', alt, title, desc, badge, onClick, label, className = '', selected, focus, children}: {
  id: string; kind?: MediaKind; alt: string; title: string; desc?: string; badge?: ReactNode; onClick?: () => void; label?: string; className?: string; selected?: boolean; focus?: {x: number; y: number} | null; children?: ReactNode;
}) {
  return (
    <button type="button" className={'itile ' + className + (selected ? ' on' : '')} onClick={onClick} aria-label={label ?? (title + (desc ? ', ' + desc : ''))} aria-pressed={selected === undefined ? undefined : selected}>
      <Thumb kind={kind} id={id} alt={alt} width={480} height={360} className="itile-pic" fit="cover" pos={focus ? focus.x + '% ' + focus.y + '%' : '50% 18%'} />
      {badge && <span className="itile-badge">{badge}</span>}
      <span className="itile-scrim">
        <span className="itile-head"><span className="itile-title">{title}</span><IconChevronRight /></span>
        {desc && <span className="itile-desc">{desc}</span>}
      </span>
      {children}
    </button>
  );
}
