import {useEffect, useRef, useState} from 'react';
import {useNavigate} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Pick} from '../layout/fields';
import {TextArea} from '@astryxdesign/core/TextArea';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useAuth} from '../auth/AuthContext';
import {ImageTile} from '../media/ImageTile';
import {Thumb} from '../media/Thumb';
import * as X from '../logic/explore';
import type {GraphEdge, GraphNode} from '../logic/explore';
import {S} from '../strings';
import {MetaNote, type Meta, type NameMeta} from './MetaNote';

const E = S.explore;

export interface Summary { id: string; name?: string; name_note?: string; name_meta?: NameMeta; file?: string; album?: string; album_meta?: Meta[]; thumb?: string; focus?: {x: number; y: number} | null }
export interface PhotoSpec extends Summary { kind: 'photo'; score?: number | null; answer?: string; mine?: string }
export interface GroupSpec { kind: 'group'; id: string; groupKind: 'person' | 'album'; label: string; count: number; albums?: string[]; thumb?: string }
export type Spec = PhotoSpec | GroupSpec;
export interface PopOpts { back?: string; hasSimilar?: boolean; onCentre?(id: string): void }

export const altFor = (s: {name?: string; album?: string; file?: string}): string => (s.name ? 'Photograph named ' + s.name : s.album ? 'Photograph in the album ' + s.album : 'Photograph');

/** The popup for one picture or one group: what it is, and where it can lead. Nothing leaves the screen until the person chooses. */
export function Preview({spec, opts, onClose}: {spec: Spec | null; opts: PopOpts; onClose(): void}) {
  const nav = useNavigate();
  const [similar, setSimilar] = useState<PhotoSpec | null>(null);
  const go = (to: string) => { onClose(); nav(to); };
  return (
    <>
      <Dialog isOpen={!!spec && !similar} onOpenChange={o => { if (!o) onClose(); }} width={820}>
        <DialogHeader title={spec ? (spec.kind === 'photo' ? X.titleOf(spec) : spec.label || E.noName) : ''} onOpenChange={o => { if (!o) onClose(); }} />
        {spec?.kind === 'photo' && <PhotoBody spec={spec} opts={opts} go={go} onClose={onClose} onSimilar={() => setSimilar(spec)} />}
        {spec?.kind === 'group' && <GroupBody spec={spec} opts={opts} go={go} onClose={onClose} />}
      </Dialog>
      <SimilarPopup start={similar} opts={opts} onClose={() => { setSimilar(null); onClose(); }} />
    </>
  );
}

function PhotoBody({spec, opts, go, onClose, onSimilar}: {spec: PhotoSpec; opts: PopOpts; go(to: string): void; onClose(): void; onSimilar(): void}) {
  return (
    <div className="ex-pop" id="pv">
      <div className="ex-pv">
        <div className="ex-pv-pic"><Thumb id={spec.id} alt={altFor(spec)} width={480} height={360} fit="contain" /></div>
        <div className="ex-pv-text">
          <p>{spec.name ? E.nameNote + ': ' + spec.name : E.noNameNote}</p>
          {spec.file && <p className="ex-note">{E.fileLabel(spec.file)}</p>}
          <p>{spec.album ? E.albumFolder + ': ' + spec.album : E.noAlbum}</p>
          <MetaNote name={spec.name_meta} album={spec.album_meta} shown={spec.name} id="pv-meta" />
          {spec.score !== undefined && spec.score !== null && (
            <>
              <p><b>{X.scoreText(spec.score)}</b></p>
              <p className="ex-note">{E.howAlike}</p>
              {spec.answer !== undefined && <p>{X.answerText(spec.answer, spec.mine)}</p>}
            </>
          )}
        </div>
      </div>
      <div className="kiosk-actions">
        <Button label={E.openFull} id="pv-open" variant="primary" size="lg" onClick={() => go(opts.back !== undefined ? X.photoHref(spec.id, opts.back) : X.photoHref(spec.id))} />
        {opts.hasSimilar !== false && <Button label={E.moreLikeThis} id="pv-similar" variant="secondary" size="lg" onClick={onSimilar} />}
        {opts.onCentre
          ? <Button label={E.showOnMap} id="pv-centre" variant="secondary" size="lg" onClick={() => { onClose(); opts.onCentre!(spec.id); }} />
          : <Button label={E.showOnMap} id="pv-graph" variant="secondary" size="lg" onClick={() => go(X.graphHref(spec.id))} />}
      </div>
    </div>
  );
}

function GroupBody({spec, opts, go, onClose}: {spec: GroupSpec; opts: PopOpts; go(to: string): void; onClose(): void}) {
  const {api} = useAuth();
  const nav = useNavigate();
  const [items, setItems] = useState<(Summary & {n_faces?: number})[] | null>(null);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState('');
  const person = spec.groupKind === 'person', key = spec.id.slice(2);
  useEffect(() => {
    let alive = true;
    api.get<{total: number; items: Summary[]}>('/api/browse', person ? {person: key, limit: 8} : {album: key, limit: 8})
      .then(j => { if (alive) { setItems(j.items); setTotal(j.total); } }, e => { if (alive) setErr(e instanceof Error ? e.message : ''); });
    return () => { alive = false; };
  }, [api, person, key]);
  return (
    <div className="ex-pop" id="pv-group">
      <p>{person ? E.nameNote + '. ' + E.group(spec.count) : E.albumGroup(spec.count)}</p>
      {spec.albums && spec.albums.length > 0 && <p className="ex-note">{E.albumFolder}: {spec.albums.join(', ')}</p>}
      {err && <p className="kiosk-error">{E.loadFail(err)}</p>}
      <div className="ex-mini" id="pv-grid">
        {(items ?? []).map(it => (
          <ImageTile key={it.id} id={it.id} alt={altFor(it)} title={it.name || it.file || E.noName} desc={it.album || undefined} className="mini" focus={it.focus}
            onClick={() => go(X.photoHref(it.id, opts.back))} />
        ))}
      </div>
      {items && total > items.length && <p className="ex-note">{total} photographs in all.</p>}
      <div className="kiosk-actions">
        {opts.onCentre
          ? <Button label={E.showOnMap} id="pv-centre" variant="primary" size="lg" onClick={() => { onClose(); opts.onCentre!(spec.id); }} />
          : <Button label={E.showOnMap} id="pv-graph" variant="primary" size="lg" onClick={() => go(X.graphHref(spec.id))} />}
        <Button label={E.browseThese} id="pv-browse" variant="secondary" size="lg" onClick={() => go(X.browseHref(person ? {view: 'photos', person: key} : {view: 'photos', album: key}))} />
        {person && <Button label={E.picture} id="pv-ptree" variant="secondary" size="lg" onClick={() => nav('/family/picture?person=' + encodeURIComponent(spec.label))} />}
        {person && <Button label={E.family} id="pv-family" variant="secondary" size="lg" onClick={() => nav('/family/tree?person=' + encodeURIComponent(spec.label))} />}
      </div>
    </div>
  );
}

/** A line of the map: both ends, the score, what reviewers said. */
export function EdgePopup({edge, a, b, opts, onClose}: {edge: GraphEdge | null; a?: GraphNode; b?: GraphNode; opts: PopOpts; onClose(): void}) {
  return (
    <Dialog isOpen={!!edge && !!a && !!b} onOpenChange={o => { if (!o) onClose(); }} width={720}>
      <DialogHeader title={a ? E.edgeTitle(a.kind === 'photo' ? 'photographs' : 'groups') : ''} onOpenChange={o => { if (!o) onClose(); }} />
      {edge && a && b && (
        <div className="ex-pop" id="edge-pop">
          <div className="ex-pair">
            {[a, b].map(n => <figure key={n.id}><Thumb id={n.thumb ? n.thumb.replace('/media/thumb/', '') : n.id} alt={n.kind === 'photo' ? 'Photograph' : 'Group of photographs'} width={480} height={360} /><figcaption>{n.label || E.noName}</figcaption></figure>)}
          </div>
          <p><b>{X.scoreText(edge.score)}</b></p>
          <p className="ex-note">{E.howAlike}</p>
          <p>{X.statusText(edge.status)}</p>
          {(edge.n ?? 0) > 1 && <p className="ex-note">{E.nPairs(edge.n!)}</p>}
          {opts.onCentre && (
            <div className="kiosk-actions">
              <Button label={E.centreA} id="pv-centre-a" variant="primary" size="lg" onClick={() => { onClose(); opts.onCentre!(a.id); }} />
              <Button label={E.centreB} id="pv-centre-b" variant="secondary" size="lg" onClick={() => { onClose(); opts.onCentre!(b.id); }} />
            </div>
          )}
        </div>
      )}
    </Dialog>
  );
}

interface SimilarItem { image: Summary; score: number; answer?: string; mine?: string }

/** "Looks closer to…": a chain of photographs in one popup, with a path to go back along. Every card is a suggestion. */
export function SimilarPopup({start, opts, onClose}: {start: PhotoSpec | null; opts: PopOpts; onClose(): void}) {
  const {api} = useAuth();
  const nav = useNavigate();
  const [chain, setChain] = useState<(X.ChainEntry & {spec: PhotoSpec})[]>([]);
  const [data, setData] = useState<{available: boolean; items: SimilarItem[]} | null>(null);
  const [err, setErr] = useState('');
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (start) setChain([{id: start.id, label: X.titleOf(start), spec: start}]); else setChain([]); }, [start]);
  const cur = chain.length ? chain[chain.length - 1].spec : null;
  useEffect(() => {
    if (!cur) return;
    let alive = true;
    setData(null); setErr('');
    api.get<{available: boolean; items: SimilarItem[]}>('/api/photo/' + encodeURIComponent(cur.id) + '/similar', {limit: 12})
      .then(j => { if (alive) setData(j); }, e => { if (alive) setErr(e instanceof Error ? e.message : ''); });
    return () => { alive = false; };
  }, [api, cur?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Dialog isOpen={!!start} onOpenChange={o => { if (!o) onClose(); }} width={880}>
      <DialogHeader title={E.similarTitle} onOpenChange={o => { if (!o) onClose(); }} />
      {cur && (
        <div className="ex-pop" id="sim">
          <nav aria-label={E.path}>
            <ol className="ex-crumbs">
              {chain.map((c, i) => (
                <li key={c.id}>{i === chain.length - 1 ? <b aria-current="step">{c.label}</b> : <Button label={c.label} variant="ghost" size="lg" onClick={() => setChain(X.chainTrim(chain, i))} />}</li>
              ))}
            </ol>
          </nav>
          <p ref={head as never} tabIndex={-1}>{[cur.name, cur.album].filter(Boolean).join(' · ')}</p>
          {err && <p className="kiosk-error">{E.loadFail(err)}</p>}
          {!data && !err && <p className="ex-note" role="status">{E.similarLoading}</p>}
          {data && !data.available && <p className="ex-note">{E.similarNoLinks}</p>}
          {data && data.available && !data.items.length && <p className="ex-note">{E.similarNone}</p>}
          {data && data.items.length > 0 && <p className="ex-note">{E.similarIntro} {E.howAlike}</p>}
          <div className="ex-sim" id="sim-grid">
            {(data?.items ?? []).slice(0, 6).map(it => (
              <div className="ex-simcell" key={it.image.id}>
                <ImageTile id={it.image.id} alt={altFor(it.image)} title={it.image.name || it.image.file || E.noName} desc={X.scoreText(it.score)} focus={it.image.focus}
                  label={(it.image.name || E.noName) + ', ' + X.scoreText(it.score)}
                  onClick={() => setChain(c => X.chainPush(c, {id: it.image.id, label: X.titleOf(it.image), spec: {kind: 'photo', ...it.image, score: it.score, answer: it.answer, mine: it.mine}}))} />
              </div>
            ))}
          </div>
          <div className="kiosk-actions">
            <Button label={E.openFull} id="sim-open" variant="primary" size="lg" onClick={() => { onClose(); nav(X.photoHref(cur.id, opts.back)); }} />
            {opts.onCentre
              ? <Button label={E.showOnMap} id="sim-centre" variant="secondary" size="lg" onClick={() => { onClose(); opts.onCentre!(cur.id); }} />
              : <Button label={E.showOnMap} id="sim-graph" variant="secondary" size="lg" onClick={() => { onClose(); nav(X.graphHref(cur.id)); }} />}
          </div>
        </div>
      )}
    </Dialog>
  );
}

export interface Mine { comment?: string; flag?: boolean; flag_note?: string; flag_extra?: string }
const drafts: Record<string, {c: string; t: string; n: string}> = {};   // text kept if a popup is closed by accident (this screen only)

/** Flag a problem or leave a comment (PUT /api/comments/{image}, the existing API). */
export function FlagPopup({photo, mine, onSaved, onClose}: {photo: Summary | null; mine: Mine | null; onSaved(m: Mine | null, text: string): void; onClose(): void}) {
  const {api} = useAuth();
  const [c, setC] = useState(''), [t, setT] = useState('wrong_name'), [n, setN] = useState('');
  const [status, setStatus] = useState(''), [busy, setBusy] = useState(false);
  const id = photo?.id ?? '';
  useEffect(() => {
    if (!photo) return;
    const m = mine ?? {}, d = drafts[photo.id] ?? {c: m.comment || '', t: m.flag ? m.flag_extra || 'other' : 'wrong_name', n: m.flag ? m.flag_note || '' : ''};
    setC(d.c); setT(d.t); setN(d.n); setStatus(''); setBusy(false);
  }, [photo?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { if (id) drafts[id] = {c, t, n}; onClose(); };
  async function save(flag: boolean, text: string) {
    if (busy || !photo) return;
    setBusy(true); setStatus(E.saving);
    const body = X.flagBody(c, flag, t, n);
    try {
      await api.putComment(photo.id, body);
      delete drafts[photo.id];
      onSaved(body.comment || body.flag ? body : null, text);
      onClose();
    } catch (e) { setBusy(false); setStatus(E.notSaved(e instanceof Error ? e.message : '')); }
  }
  const flagged = !!mine?.flag;
  return (
    <Dialog isOpen={!!photo} onOpenChange={o => { if (!o) close(); }} width={560}>
      <DialogHeader title={E.flagTitle} onOpenChange={o => { if (!o) close(); }} />
      <div className="ex-pop" id="flag-pop">
        <p className="ex-note">{photo?.name ? E.nameNote + ': ' + photo.name : photo?.file || E.noName}</p>
        <Pick id="flagtype" label={E.flagWhat} value={t} onChange={setT} options={X.reasonOptions(t).map(o => ({value: o.value, label: o.label}))} />
        <TextInput label={E.flagNote} id="flagnote" value={n} onChange={setN} size="lg" />
        <TextArea label={E.flagComment} id="comment" rows={3} value={c} onChange={setC} />
        <p className="ex-note">{E.flagKept}</p>
        <p className="kiosk-soft" id="flag-status" role="status" aria-live="polite">{status}</p>
        <div className="kiosk-actions">
          <Button label={flagged ? E.flagUpdate : E.flagBtn} id="btn-flag" variant="primary" size="lg" onClick={() => void save(true, 'flagged')} />
          <Button label={E.commentOnly} id="btn-comment" variant="secondary" size="lg" onClick={() => void save(false, 'comment saved')} />
          {flagged && <Button label={E.flagRemove} id="btn-unflag" variant="secondary" size="lg" onClick={() => void save(false, 'flag removed')} />}
        </div>
      </div>
    </Dialog>
  );
}
