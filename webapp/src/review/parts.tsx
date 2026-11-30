import {useEffect, useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Button} from '@astryxdesign/core/Button';
import {Fit} from '../media/Fit';
import {mediaUrl, Thumb} from '../media/Thumb';
import {useAuth} from '../auth/AuthContext';
import {ZoomBox} from '../media/ZoomBox';
import {bestGrid} from '../logic/reviewLogic';
import type {ImageMeta} from '../api/types';
import {S} from '../strings';

export const aspectOf = (m?: ImageMeta | null): number => (m && m.w && m.h ? m.w / m.h : 4 / 3);

/** One photograph, fitted to the room and zoomable, with optional face boxes (percent of the picture) that can be tapped. */
export function PhotoView({id, meta, alt, hl, all, sel, onBox, label}: {id: string; meta?: ImageMeta | null; alt: string; hl?: string[]; all?: boolean; sel?: string; onBox?: (faceId: string) => void; label: string}) {
  return (
    <Fit aspect={aspectOf(meta)}>
      <ZoomBox label={label}>
        <img className="rv-img" src={mediaUrl('thumb', id)} alt={alt} draggable={false} />
        {(meta?.faces ?? []).map((f, k) => {
          const on = !!hl && hl.includes(f.id);
          if (hl && !on && !all) return null;
          const cls = 'rv-box' + (on ? ' hl' : '') + (sel === f.id ? ' sel' : '') + (onBox ? ' pick' : '');
          const st = {left: f.x + '%', top: f.y + '%', width: f.w + '%', height: f.h + '%'};
          return onBox
            ? <button key={f.id} type="button" className={cls} style={st} data-face={f.id} aria-label={S.review.face(k + 1)} aria-pressed={sel === f.id} onClick={ev => { ev.stopPropagation(); onBox(f.id); }}><span>{k + 1}</span></button>
            : <div key={f.id} className={cls} style={st}><span>{k + 1}</span></div>;
        })}
      </ZoomBox>
    </Fit>
  );
}

export function Cell({children, caption}: {children: ReactNode; caption?: ReactNode}) {
  return <figure className="rv-cell">{children}{caption && <figcaption className="rv-cap">{caption}</figcaption>}</figure>;
}
/** The album-folder pill under a picture: a real button that opens that album's photographs in a popup, read-only, so the reviewer keeps their place in the task.
 *  The server's /api/browse never lists blind-pass images, so this cannot show one. */
export function AlbumTag({album}: {album: string}) {
  const {api} = useAuth();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<{id: string; file?: string; name?: string}[] | null>(null);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState(false);
  useEffect(() => {
    if (!open) return;
    let alive = true;
    setItems(null); setErr(false);
    api.get<{total: number; items: {id: string; file?: string; name?: string}[]}>('/api/browse', {album, limit: 8})
      .then(j => { if (alive) { setItems(j.items); setTotal(j.total); } }, () => { if (alive) setErr(true); });
    return () => { alive = false; };
  }, [api, album, open]);
  return (
    <>
      <button type="button" className="rv-tag album rv-tag-btn" aria-haspopup="dialog" aria-label={S.review.openAlbum(album)} onClick={() => setOpen(true)}>{S.review.album(album)}</button>
      <Dialog isOpen={open} onOpenChange={setOpen} width={760}>
        <DialogHeader title={S.review.album(album)} onOpenChange={setOpen} />
        <div className="ex-pop" id="rv-album-pop">
          {err && <p className="kiosk-error" role="alert">{S.review.albumLoadFail}</p>}
          {items && <p className="ex-note">{items.length ? S.review.albumDialogNote(total) : S.review.albumEmpty}</p>}
          <div className="rv-albumgrid">
            {(items ?? []).map(it => <Thumb key={it.id} id={it.id} alt={'Photograph in the album ' + album} width={480} height={360} className="rv-albumpic" fit="cover" />)}
          </div>
          {items && total > items.length && <p className="ex-note">{total} photographs in all.</p>}
          <div className="kiosk-actions"><Button label={S.common.close} id="btn-album-close" variant="primary" size="lg" onClick={() => setOpen(false)} /></div>
        </div>
      </Dialog>
    </>
  );
}
export const Tag = ({children, album}: {children: ReactNode; album?: boolean}) => <span className={'rv-tag' + (album ? ' album' : '')}>{children}</span>;

/** Many small photographs in one box: the grid that makes them largest; tap one to look at it big (zoomable) in a popup. */
export function AliasGrid({ids, metas, albums, name}: {ids: string[]; metas: Record<string, ImageMeta | undefined>; albums: string[]; name: string}) {
  const box = useRef<HTMLDivElement>(null);
  const [g, setG] = useState({w: 96, h: 72, scroll: false});
  const [big, setBig] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const m = () => { const n = bestGrid(ids.length, el.clientWidth - 2, el.clientHeight - 2, 4 / 3, 8, 96); setG(p => (p.w === n.w && p.h === n.h && p.scroll === n.scroll ? p : {w: n.w, h: n.h, scroll: n.scroll})); };
    m();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(m) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, [ids.length]);
  return (
    <>
      <div ref={box} className={'rv-agrid' + (g.scroll ? ' scrolls' : '')}>
        {ids.map((id, n) => (
          <button key={id + n} type="button" className="rv-gcell" style={{width: g.w, height: g.h}} onClick={() => setBig(n)}
            aria-label={'Look at photograph ' + (n + 1) + ' of ' + ids.length + ' for ' + name + (albums[n] ? ', ' + S.review.album(albums[n]) : '')}>
            <img src={mediaUrl('thumb', id)} alt="" loading="lazy" draggable={false} />
          </button>
        ))}
      </div>
      <Dialog isOpen={big !== null} onOpenChange={o => { if (!o) setBig(null); }} width={900}>
        <DialogHeader title={name} onOpenChange={o => { if (!o) setBig(null); }} />
        {big !== null && (
          <div className="rv-bigphoto">
            <PhotoView id={ids[big]} meta={metas[ids[big]]} alt={'Photograph ' + (big + 1) + ' of ' + ids.length} all label="photograph" />
            {albums[big] && <p className="kiosk-soft">{S.review.album(albums[big])}</p>}
          </div>
        )}
      </Dialog>
    </>
  );
}

export function PopupRow({children}: {children: ReactNode}) { return <div className="rv-popup">{children}</div>; }
export {Button};
