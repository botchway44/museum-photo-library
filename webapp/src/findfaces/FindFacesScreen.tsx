import {useCallback, useEffect, useRef, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';
import {photoSearchApi, type PhotoSearchStatus, type SearchResult} from '../api/endpoints';
import {boxRect, closerLine, faceLabel, fileProblem, NOTICE, previewSize, rowLabel, searchErrorText, searchSummary} from '../logic/adminLogic';
import {ImageTile} from '../media/ImageTile';
import {PagedGrid} from '../pages/PagedGrid';
import {Preview, altFor, type Spec} from '../explore/Popups';
import {Fd, S} from '../strings';

const PREVIEW_MAX = 900;

/** Find faces: one photograph of the person's own, sent once, never kept. Results are proposals ("looks closer to"), never names. Off (404) unless an admin switched it on. */
export function FindFacesScreen() {
  const {api} = useAuth();
  const ps = photoSearchApi(api);
  const [status, setStatus] = useState<PhotoSearchStatus | null>(null);
  const [off, setOff] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [face, setFace] = useState(1);
  const [busy, setBusy] = useState(false);
  const [say, setSay] = useState<{text: string; bad: boolean}>({text: '', bad: false});
  const [page, setPage] = useState(0), [per, setPer] = useState(6);
  const [pv, setPv] = useState<Spec | null>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null), canvas = useRef<HTMLCanvasElement>(null), token = useRef(0);
  const ready = !!status?.ready;

  useEffect(() => {
    let alive = true;
    ps.status().then(s => { if (!alive) return; setStatus(s); setSay(s.ready ? {text: Fd.chooseOne, bad: false} : {text: s.reason || Fd.notReady, bad: true}); },
      e => { if (!alive) return; if (e?.status === 404) setOff(true); else if (e?.status !== 401) setSay({text: searchErrorText(e), bad: true}); });
    return () => { alive = false; token.current++; };
  }, [api]);   // eslint-disable-line react-hooks/exhaustive-deps

  const draw = useCallback(() => {
    const cv = canvas.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (!img) return;
    const sz = previewSize(img.naturalWidth || img.width, img.naturalHeight || img.height, PREVIEW_MAX);
    cv.width = sz.w; cv.height = sz.h;
    ctx.drawImage(img, 0, 0, sz.w, sz.h);
    result?.faces.forEach(f => {
      const r = boxRect(f.box, sz.w, sz.h);
      if (!r) return;
      const on = f.index === face, lw = Math.max(2, Math.round(Math.max(sz.w, sz.h) / (on ? 160 : 300)));
      ctx.lineWidth = lw; ctx.strokeStyle = on ? '#ffd60a' : 'rgba(255,255,255,0.85)'; ctx.strokeRect(r.x, r.y, r.w, r.h);
      const fs = Math.max(14, Math.round(sz.h / 24)); ctx.font = '700 ' + fs + 'px system-ui, sans-serif'; ctx.textBaseline = 'top';
      const tw = ctx.measureText(String(f.index)).width + 10;
      ctx.fillStyle = on ? '#ffd60a' : '#ffffff'; ctx.fillRect(r.x, r.y, tw, fs + 6);
      ctx.fillStyle = '#000'; ctx.fillText(String(f.index), r.x + 5, r.y + 3);
    });
  }, [img, result, face]);
  useEffect(() => { draw(); }, [draw]);

  function choose(f: File) {
    const problem = fileProblem(f, status?.limits);
    setResult(null); setFace(1); setPage(0);
    if (problem) { setFile(null); setImg(null); setSay({text: problem, bad: true}); return; }
    const my = ++token.current;
    setFile(f); setSay({text: Fd.reading, bad: false});
    const fr = new FileReader();
    fr.onload = () => {
      if (my !== token.current) return;
      const im = new Image();
      im.onload = () => { if (my !== token.current) return; setImg(im); setSay({text: ready ? Fd.readyToGo : '', bad: false}); };
      im.onerror = () => { if (my !== token.current) return; setImg(null); setFile(null); setSay({text: Fd.notPicture, bad: true}); };
      im.src = String(fr.result);   // a data: URL that lives only in this page; nothing is kept in storage or in the address
    };
    fr.onerror = () => { if (my === token.current) setSay({text: Fd.notRead, bad: true}); };
    fr.readAsDataURL(f);
  }
  function clear() {
    token.current++; setFile(null); setImg(null); setResult(null); setFace(1); setPage(0); if (input.current) input.current.value = '';
    setSay({text: Fd.cleared, bad: false});
  }
  async function search() {
    if (busy || !file || !ready) return;
    const problem = fileProblem(file, status?.limits);
    if (problem) { setSay({text: problem, bad: true}); return; }
    setBusy(true); setSay({text: Fd.searching, bad: false});
    try {
      const j = await ps.search(file);
      setResult(j); setFace(j.faces.length ? j.faces[0].index : 1); setPage(0); setSay({text: searchSummary(j), bad: false});
    } catch (e) {
      const err = e as {status?: number};
      if (err?.status === 401) return;
      if (err?.status === 404) { setOff(true); return; }
      setSay({text: searchErrorText(err as never), bad: true});
    } finally { setBusy(false); }
  }

  if (off) return <div className="kiosk-center" id="ps-off" role="status"><p><b>{Fd.off}</b></p><p className="kiosk-soft">{Fd.offHelp}</p></div>;

  const cur = result?.faces.find(f => f.index === face) ?? result?.faces[0];
  const matches = cur?.matches ?? [];
  const shown = matches.slice(page * per, page * per + per);
  return (
    <div className="ff" id="ps-page">
      <div className="ff-bar" role="group" aria-label={Fd.chooseLabel}>
        <input ref={input} id="ps-file" className="ff-file" type="file" accept="image/jpeg,image/png,image/webp" aria-label={Fd.chooseLabel} tabIndex={-1}
          onChange={ev => { const f = ev.target.files?.[0]; if (f && !busy) choose(f); }} />
        <Button label={Fd.choose} id="ps-choose" variant="secondary" size="lg" isDisabled={busy || !ready} onClick={() => input.current?.click()} />
        <Button label={Fd.go} id="ps-go" variant="primary" size="lg" isDisabled={busy || !file || !img || !ready} onClick={() => void search()} />
        <Button label={Fd.clear} id="ps-clear" variant="ghost" size="lg" isDisabled={busy || !file} onClick={clear} />
        <span className={'ff-say' + (say.bad ? ' bad' : '')} id="ps-sum" role="status" aria-live="polite">{say.text}</span>
      </div>
      <p className="ff-notice" id="ps-notice" role="note"><b>{Fd.read} </b>{status?.notice || NOTICE}</p>
      <div className="ff-stage">
        <div className={'ff-pic' + (drag ? ' drag' : '')} id="ps-pic"
          onDragEnter={e => { e.preventDefault(); setDrag(true); }} onDragOver={e => { e.preventDefault(); setDrag(true); }} onDragLeave={e => { e.preventDefault(); setDrag(false); }}
          onDrop={e => { e.preventDefault(); setDrag(false); const f = e.dataTransfer?.files?.[0]; if (f && !busy && ready) choose(f); }}>
          {!img && <p className="ff-hint" id="ps-hint">{Fd.hint}</p>}
          <canvas ref={canvas} id="ps-canvas" className={img ? '' : 'ff-hidden'} role="img"
            aria-label={result ? Fd.canvasResult(result.faces.length) : Fd.canvasPreview} />
        </div>
        <div className="ff-results" id="ps-list" aria-live="polite">
          {!result && <p className="kiosk-soft">{Fd.resultsHelp}</p>}
          {result && !result.faces.length && <p className="kiosk-soft" id="ps-none">{searchSummary(result)} {Fd.tryClearer}</p>}
          {result && result.faces.length > 0 && (
            <>
              {result.faces.length > 1 && (
                <div className="ff-tabs" id="ps-tabs" role="group" aria-label={Fd.whichFace}>
                  {result.faces.map(f => <Button key={f.index} label={'Face ' + f.index} data-face={f.index} size="lg" variant={f.index === face ? 'primary' : 'secondary'} aria-pressed={f.index === face} onClick={() => { setFace(f.index); setPage(0); }} />)}
                </div>
              )}
              <h2 className="kiosk-subtitle ff-head">{Fd.closerTo(faceLabel(face).toLowerCase())}</h2>
              {!matches.length ? <p className="kiosk-soft">{Fd.noCompare}</p> : (
                <PagedGrid total={matches.length} page={page} setPage={setPage} per={per} onShape={setPer} label={Fd.closerTo(faceLabel(face).toLowerCase())} minW={170} minH={250}>
                  {shown.map((m, n) => {
                    const im = m.image, named = !!im.name;
                    return (
                      <ImageTile key={im.id + ':' + n} id={im.id} alt={altFor({name: im.name, album: im.album})} title={named ? im.name! : S.explore.noName} desc={closerLine(cur!.index, m.score)}
                        badge={Fd.proposed} label={rowLabel(m, cur!.index)} className="ff-row" onClick={() => setPv({kind: 'photo', id: im.id, name: im.name, file: im.file, album: im.album, thumb: im.thumb, score: m.score})} />
                    );
                  })}
                </PagedGrid>
              )}
              {result.note && <p className="kiosk-soft">{result.note} {S.explore.howAlike}</p>}
            </>
          )}
        </div>
      </div>
      <Preview spec={pv} opts={{hasSimilar: true, back: '/findfaces'}} onClose={() => setPv(null)} />
    </div>
  );
}
