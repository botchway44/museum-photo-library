import {useEffect, useState} from 'react';
import {useAuth} from '../auth/AuthContext';
import {mediaUrl} from '../media/Thumb';

interface Box { x: number; y: number; w: number; h: number }
interface Geo { r: number; box: Box | null }   // r = picture width / height; box = its largest detected face, percent of the picture
const cache = new Map<string, Promise<Geo | null>>();

/** The largest detected face of a (non-blind) photograph, read from the same endpoint as the photograph page. Cached per id. */
function geometry(api: {get<T>(url: string): Promise<T>}, id: string): Promise<Geo | null> {
  let p = cache.get(id);
  if (!p) {
    p = api.get<{w?: number; h?: number; faces?: Box[]}>('/api/photo/' + encodeURIComponent(id)).then(j => {
      const faces = (j.faces ?? []).filter(f => f.w > 0 && f.h > 0).sort((a, b) => b.w * b.h - a.w * a.h);
      return j.w && j.h ? {r: j.w / j.h, box: faces[0] ?? null} : null;
    }, () => null);
    cache.set(id, p);
  }
  return p;
}

/** CSS that shows a square window around the face (padded) of a whole-picture thumbnail. Pure, so it can be tested. */
export function faceWindow(g: Geo, pad = 1.9): {width: string; left: string; top: string} | null {
  if (!g.box || !(g.r > 0)) return null;
  const {x, y, w, h} = g.box, H = 1 / g.r;                                   // picture is 1 wide and H tall
  const side = Math.min(Math.max(w / 100, (h / 100) * H) * pad, 1, H);       // square window, in picture widths
  const cx = Math.min(Math.max((x + w / 2) / 100, side / 2), 1 - side / 2);
  const cy = Math.min(Math.max(((y + h / 2) / 100) * H, side / 2), H - side / 2);
  return {width: (100 / side).toFixed(1) + '%', left: (-(cx - side / 2) / side * 100).toFixed(1) + '%', top: (-(cy - side / 2) / side * 100).toFixed(1) + '%'};
}

/** One "looks closer to" card: a square crop of the face, the name written out in full, then the score. */
export function FaceCard({id, alt, title, desc, label, focus, onClick}: {id: string; alt: string; title: string; desc: string; label: string; focus?: {x: number; y: number} | null; onClick(): void}) {
  const {api} = useAuth();
  const [win, setWin] = useState<ReturnType<typeof faceWindow>>(null);
  useEffect(() => {
    let alive = true;
    geometry(api, id).then(g => { if (alive && g) setWin(faceWindow(g)); });
    return () => { alive = false; };
  }, [api, id]);
  return (
    <button type="button" className="fcard" onClick={onClick} aria-label={label}>
      <span className="fcard-pic">
        <img src={mediaUrl('thumb', id)} alt={alt} loading="lazy" decoding="async" draggable={false}
          style={win ? {width: win.width, left: win.left, top: win.top} : {objectPosition: focus ? focus.x + '% ' + focus.y + '%' : '50% 18%'}}
          className={win ? 'fcard-win' : 'fcard-fill'} />
      </span>
      <span className="fcard-text">
        <span className="fcard-name">{title}</span>
        <span className="fcard-score">{desc}</span>
      </span>
    </button>
  );
}
