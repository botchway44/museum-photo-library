import {useCallback, useEffect, useState} from 'react';
import {useNavigate, useParams, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {IconButton} from '@astryxdesign/core/IconButton';
import {useAuth} from '../auth/AuthContext';
import {IconChevronLeft, IconChevronRight} from '../layout/icons';
import {FaceCard} from './FaceCard';
import {useOverlays} from '../layout/Overlays';
import {PhotoView} from '../review/parts';
import {zoomKey} from '../media/ZoomBox';
import * as X from '../logic/explore';
import {S} from '../strings';
import type {ImageMeta} from '../api/types';
import {MetaNote, type Meta, type NameMeta} from './MetaNote';
import {altFor, FlagPopup, Preview, SimilarPopup, type Mine, type Spec} from './Popups';

const E = S.explore;
interface Sug { image: {id: string; name?: string; file?: string; album?: string; focus?: {x: number; y: number} | null}; person?: string; score: number }
interface Photo {
  id: string; name?: string; name_meta?: NameMeta; file: string; album?: string; album_label?: string; album_meta?: Meta[]; w?: number; h?: number; has_similar: boolean; n_similar: number; mine: Mine | null;
  faces: {id: string; x: number; y: number; w: number; h: number; suggestions: Sug[]}[];
}

/** One photograph on one screen: the picture with its numbered faces, one face at a time with the photographs it looks closer to. */
export function PhotoScreen() {
  const {id = ''} = useParams();
  const [sp] = useSearchParams();
  const {api} = useAuth();
  const nav = useNavigate();
  const overlays = useOverlays();
  const back = X.safeBack(sp.get('back'));
  const here = '/photo/' + encodeURIComponent(id) + (sp.get('back') ? '?back=' + encodeURIComponent(sp.get('back')!) : '');
  const [ph, setPh] = useState<Photo | null>(null);
  const [err, setErr] = useState('');
  const [face, setFace] = useState(0);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [similar, setSimilar] = useState(false);
  const [flag, setFlag] = useState(false);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    setPh(null); setErr(''); setFace(0);
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(id)) { setErr(E.noPhotoChosen); return; }
    let alive = true;
    api.get<Photo>('/api/photo/' + encodeURIComponent(id)).then(j => { if (alive) setPh(j); },
      e => { if (alive) setErr((e as {status?: number}).status === 404 ? E.photoGone : E.loadFail(e instanceof Error ? e.message : 'unknown error')); });
    return () => { alive = false; };
  }, [api, id]);
  useEffect(() => { const t = msg ? setTimeout(() => setMsg(''), 4000) : null; return () => { if (t) clearTimeout(t); }; }, [msg]);

  const n = ph?.faces.length ?? 0;
  const stepFace = useCallback((d: number) => setFace(f => X.faceStep(f, d, n)), [n]);
  useEffect(() => {
    overlays.setShortcuts(() => [
      {h: 'This photograph', rows: [['[ / ]', 'Previous or next face'], ['M', E.moreLikeThis], ['F', E.flag], ['Esc', 'Close a popup']]},
      {h: 'The picture', rows: [['+ / -', 'Zoom in or out'], ['0', 'Show the whole picture again'], ['Double tap', 'Zoom in or out'], ['Pinch', 'Zoom with two fingers']]},
    ]);
    return () => overlays.setShortcuts(null);
  }, [overlays]);
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.ctrlKey || ev.metaKey || ev.altKey || document.querySelector('dialog[open]') || !ph) return;
      const t = ev.target as HTMLElement | null;
      if (t && ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) return;
      if (zoomKey(ev.key)) { ev.preventDefault(); return; }
      if (ev.key === '[' && n > 1) { stepFace(-1); ev.preventDefault(); }
      else if (ev.key === ']' && n > 1) { stepFace(1); ev.preventDefault(); }
      else if ((ev.key === 'm' || ev.key === 'M') && ph.has_similar && ph.n_similar) { setSimilar(true); ev.preventDefault(); }
      else if (ev.key === 'f' || ev.key === 'F') { setFlag(true); ev.preventDefault(); }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [ph, n, stepFace]);

  if (err) return <div className="kiosk-center"><p className="kiosk-error" role="alert">{err}</p><Button label="Back to Browse" variant="primary" size="lg" onClick={() => nav(back)} /></div>;
  if (!ph) return <p className="kiosk-loading" role="status">{E.loadingPhoto}</p>;

  const f = ph.faces[face], sugs = f?.suggestions ?? [];
  const meta: ImageMeta = {id: ph.id, w: ph.w, h: ph.h, faces: ph.faces.map(x => ({id: x.id, x: x.x, y: x.y, w: x.w, h: x.h}))};
  const mine = ph.mine;
  const flagLabel = mine?.flag ? E.flag + ' (' + E.flagged.toLowerCase() + ')' : mine ? E.flag + ' (' + E.noted.toLowerCase() + ')' : E.flag;

  return (
    <div className="ex-photo-wrap" id="photo">
      <div className="ex-photo">
        <div className="ex-photo-pic">
          <PhotoView id={ph.id} meta={meta} alt={altFor(ph)} hl={f ? [f.id] : []} all sel={f?.id} onBox={fid => setFace(Math.max(0, ph.faces.findIndex(x => x.id === fid)))} label="photograph" />
        </div>
        <aside className="ex-photo-side" aria-label="About this photograph">
          <h2 id="ptitle">{ph.name || ph.file}</h2>
          <p className="ex-note" id="pnote">{ph.name ? E.nameNote + ': ' + ph.name : E.noNameNote}</p>
          <MetaNote name={ph.name_meta} album={ph.album_meta} shown={ph.name} id="pmeta" />
          <p className="ex-note ex-meta">{[ph.file, ph.album ? E.albumFolder + ': ' + (ph.album_label || ph.album) : 'No album folder'].join(' · ')}</p>
          {!n && <p id="pnone">{E.noFacesFound}</p>}
          {n > 0 && (
            <>
              <div className="ex-facestep" role="group" aria-label="Choose a face">
                <IconButton label={E.prevFace} id="face-prev" icon={<IconChevronLeft />} variant="secondary" size="lg" isDisabled={n < 2} onClick={() => stepFace(-1)} />
                <b id="face-label" aria-live="polite">{E.faceOf(face + 1, n)}</b>
                <IconButton label={E.nextFace} id="face-next" icon={<IconChevronRight />} variant="secondary" size="lg" isDisabled={n < 2} onClick={() => stepFace(1)} />
              </div>
              <h3 className="kiosk-label" style={{margin: 0}}>{sugs.length ? E.looksLike : E.noSug}</h3>
              {sugs.length > 0 && <p className="ex-note">{E.sugOnly} {E.howAlike}</p>}
              {sugs.length > 0
                ? <div className="ex-sugs" id="sugcards">
                    {sugs.slice(0, 6).map(s => (
                      <FaceCard key={s.image.id + s.score} id={s.image.id} alt={altFor(s.image)} title={s.person || s.image.name || E.noName} desc={X.scoreText(s.score)} focus={s.image.focus}
                        label={(s.person || s.image.name || E.noName) + ', ' + X.scoreText(s.score) + '. Look at the matching photograph.'}
                        onClick={() => setSpec({kind: 'photo', ...s.image, score: s.score})} />
                    ))}
                  </div>
                : <p className="ex-note">{E.noSugHelp}</p>}
            </>
          )}
        </aside>
      </div>
      <div className="ex-actions" role="group" aria-label="What to do with this photograph">
        <Button label={E.moreLikeThis} id="btn-similar" variant="primary" size="lg" isDisabled={!ph.has_similar || !ph.n_similar} onClick={() => setSimilar(true)} />
        <Button label={flagLabel} id="btn-flag-open" variant="secondary" size="lg" onClick={() => setFlag(true)} />
        <Button label={E.showOnMap} id="btn-graph" variant="secondary" size="lg" onClick={() => nav(X.graphHref(ph.id))} />
        <Button label={S.common.back} id="btn-back" variant="secondary" size="lg" onClick={() => nav(back)} />
      </div>
      <p className="sr-only" role="status">{msg || (mine && (mine.comment || mine.flag) ? E.noteOn : E.noNoteOn)}</p>
      {msg && <p className="rv-toast" role="status" style={{bottom: '5.5rem'}}>{msg}</p>}

      <Preview spec={spec} opts={{back: here, hasSimilar: ph.has_similar}} onClose={() => setSpec(null)} />
      <SimilarPopup start={similar ? {kind: 'photo', id: ph.id, name: ph.name, file: ph.file, album: ph.album} : null} opts={{back: here}} onClose={() => setSimilar(false)} />
      <FlagPopup photo={flag ? {id: ph.id, name: ph.name, file: ph.file} : null} mine={mine} onClose={() => setFlag(false)}
        onSaved={(m, text) => { setPh({...ph, mine: m}); setMsg(text.charAt(0).toUpperCase() + text.slice(1) + '.'); }} />
    </div>
  );
}
