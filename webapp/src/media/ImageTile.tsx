import type {ReactNode} from 'react';
import {Thumb, type MediaKind} from './Thumb';
import {IconChevronRight} from '../layout/icons';

/**
 * A large picture tile: the picture fills the tile, the title sits on a dark scrim at the bottom with a chevron and a one-line description.
 * Only authenticated /media/* pictures. `alt` describes the picture and never claims an identity ("Photograph in the album X" when there is no name).
 */
export function ImageTile({id, kind = 'thumb', alt, title, desc, badge, onClick, label, className = '', selected, children}: {
  id: string; kind?: MediaKind; alt: string; title: string; desc?: string; badge?: ReactNode; onClick?: () => void; label?: string; className?: string; selected?: boolean; children?: ReactNode;
}) {
  return (
    <button type="button" className={'itile ' + className + (selected ? ' on' : '')} onClick={onClick} aria-label={label ?? (title + (desc ? ', ' + desc : ''))} aria-pressed={selected === undefined ? undefined : selected}>
      <Thumb kind={kind} id={id} alt={alt} width={480} height={360} className="itile-pic" fit="cover" />
      {badge && <span className="itile-badge">{badge}</span>}
      <span className="itile-scrim">
        <span className="itile-head"><span className="itile-title">{title}</span><IconChevronRight /></span>
        {desc && <span className="itile-desc">{desc}</span>}
      </span>
      {children}
    </button>
  );
}
