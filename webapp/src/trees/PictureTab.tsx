import {useEffect, useMemo, useState} from 'react';
import {createPortal} from 'react-dom';
import {useNavigate, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Check, Pick, Range} from '../layout/fields';
import {useAuth} from '../auth/AuthContext';
import {ImageTile} from '../media/ImageTile';
import {altFor} from '../explore/Popups';
import {browseHref, photoHref} from '../logic/explore';
import {closerLine, closerStatus, closerText, parsePicture, pictureQuery, type PictureState} from '../logic/trees';
import {F} from '../strings';

interface PNode {
  id: string; label: string; kind: 'photo' | 'person'; thumb: string; name?: string; album?: string; file?: string; count?: number; center?: boolean;
  link?: {score: number; status: string; answer?: string; mine?: string}; children?: PNode[];
}
interface PData { root: PNode; available: boolean; count: number }
const tid = (n: PNode) => n.thumb.replace('/media/thumb/', '');
const alt = (n: PNode) => (n.kind === 'person' ? 'Photograph filed under the name ' + n.label : altFor(n));
const chipText = (s?: string) => (s === 'confirmed' ? 'Same person' : s === 'rejected' ? 'Different' : '');

/** "Looks closer to": a starting picture (or name) and the pictures the computer finds closest, up to two steps. Every branch is a suggestion. */
/** `slot` is the far right of the Family tab row: the Options button is placed there (it lives here because it opens this tab's own settings). */
export function PictureTab({person, slot}: {person: string; slot?: HTMLElement | null}) {
  const {api} = useAuth();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const state: PictureState = useMemo(() => parsePicture(sp.toString()), [sp]);
  const root = state.root || (person ? 'p:' + person : '');
  const [data, setData] = useState<PData | null>(null);
  const [err, setErr] = useState('');
  const [sel, setSel] = useState<PNode | null>(null);
  const [opts, setOpts] = useState(false);
  const [draft, setDraft] = useState(state);

  useEffect(() => {
    if (!root) { setData(null); return; }
    let alive = true;
    setErr(''); setData(null);
    api.get<PData>('/api/tree/similar', pictureQuery({...state, root})).then(j => { if (alive) setData(j); },
      e => { if (alive) setErr((e as {status?: number}).status === 404 ? F.pic.gone : F.pic.loadFail(e instanceof Error ? e.message : '')); });
    return () => { alive = false; };
  }, [api, root, state.branches, state.depth, state.rejected]);   // eslint-disable-line react-hooks/exhaustive-deps

  const set = (p: Partial<PictureState>, push = false) => {
    const n = {...state, root, ...p}, q = new URLSearchParams(sp);
    q.set('root', n.root); q.set('branches', String(n.branches)); q.set('depth', String(n.depth)); if (n.rejected) q.set('rejected', '1'); else q.delete('rejected');
    setSp(q, {replace: !push});
  };
  if (!root) return <div className="kiosk-center" id="pic-none"><p>{F.pic.noRoot}</p></div>;
  if (err) return <div className="kiosk-center"><p className="kiosk-error" role="alert">{err}</p></div>;
  if (!data) return <p className="kiosk-loading" role="status">Loading…</p>;
  const r = data.root, branches = r.children ?? [];
  const optionsBtn = <Button label={F.options} id="pic-options" variant="secondary" size="lg" onClick={() => { setDraft({...state, root}); setOpts(true); }} />;
  return (
    <div className="pt" id="picture">
      {slot && createPortal(optionsBtn, slot)}
      <div className="pt-root"><ImageTile id={tid(r)} alt={alt(r)} title={r.label} desc={F.pic.starting} className="root contain" label={F.pic.starting + ' ' + r.label} onClick={() => setSel({...r, link: undefined})} /></div>
      <div className="pt-main">
        <div className="ex-bar">
          <p className="ex-note" style={{flex: '1 1 20rem'}}>{F.pic.note}</p>
          {!slot && optionsBtn}
        </div>
        {!data.available && <p className="ex-note">{F.pic.noLinks}</p>}
        {data.available && !branches.length && <p className="ex-note" id="pic-empty">{F.pic.noBranches}</p>}
        <div className="pt-grid" id="pic-branches" data-n={branches.length}>
          {branches.map(b => (
            <ImageTile key={b.id} id={tid(b)} alt={alt(b)} title={b.label || '(no name)'} desc={b.link ? closerText(b.link.score) : ''} badge={chipText(b.link?.status) || undefined}
              label={closerLine(r.label, b.link?.score) + (b.link?.status ? '. ' + closerStatus(b.link.status) : '')} onClick={() => setSel(b)} />
          ))}
        </div>
      </div>
      <Dialog isOpen={!!sel} onOpenChange={o => { if (!o) setSel(null); }} width={720}>
        <DialogHeader title={sel?.label ?? ''} onOpenChange={o => { if (!o) setSel(null); }} />
        {sel && (
          <div className="ex-pop" id="pic-pop">
            <div className="ex-pv">
              <div className="ex-pv-pic"><ImageTile id={tid(sel)} alt={alt(sel)} title={sel.label} className="root contain" /></div>
              <div className="ex-pv-text">
                {sel.link && <><p><b>{closerLine(r.label, sel.link.score)}</b></p><p>{closerStatus(sel.link.status)}</p></>}
                {sel.album && <p className="ex-note">Album: {sel.album}</p>}
              </div>
            </div>
            {(sel.children?.length ?? 0) > 0 && (
              <>
                <h3>{F.pic.further}</h3>
                <div className="ex-mini">
                  {sel.children!.slice(0, 4).map(c => <ImageTile key={c.id} id={tid(c)} alt={alt(c)} title={c.label || '(no name)'} desc={c.link ? closerText(c.link.score) : ''} onClick={() => setSel(c)} />)}
                </div>
              </>
            )}
            <div className="kiosk-actions">
              {sel.id !== r.id && <Button label={F.pic.makeStart} id="pic-reroot" variant="primary" size="lg" onClick={() => { setSel(null); set({root: sel.id}, true); }} />}
              {sel.kind === 'photo' ? <Button label={F.pic.openPhoto} id="pic-open" variant="secondary" size="lg" onClick={() => nav(photoHref(sel.id, '/family/picture'))} />
                : <Button label={F.pic.browse} id="pic-browse" variant="secondary" size="lg" onClick={() => nav(browseHref({view: 'photos', person: sel.id.replace(/^p:/, '')}))} />}
            </div>
          </div>
        )}
      </Dialog>
      <Dialog isOpen={opts} onOpenChange={setOpts} width={440}>
        <DialogHeader title={F.options} onOpenChange={setOpts} />
        <div className="ex-pop" id="pic-opts">
          <Range id="pic-b" label={F.pic.branches} value={draft.branches} min={1} max={8} step={1} onChange={v => setDraft({...draft, branches: v})} />
          <Pick id="pic-d" label={F.pic.steps} value={String(draft.depth)} onChange={v => setDraft({...draft, depth: Number(v) === 1 ? 1 : 2})} options={[{value: '1', label: F.pic.step1}, {value: '2', label: F.pic.step2}]} />
          <Check id="pic-r" label={F.pic.showDiff} checked={draft.rejected} onChange={v => setDraft({...draft, rejected: v})} />
          <div className="kiosk-actions"><Button label={F.apply} id="pic-apply" variant="primary" size="lg" onClick={() => { setOpts(false); set({branches: draft.branches, depth: draft.depth, rejected: draft.rejected}); }} /></div>
        </div>
      </Dialog>
    </div>
  );
}
