import {useCallback, useEffect, useRef, useState} from 'react';
import {useNavigate, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {createPortal} from 'react-dom';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {List, ListItem} from '@astryxdesign/core/List';
import {Check, Pick} from '../layout/fields';
import {useAuth} from '../auth/AuthContext';
import {ImageTile} from '../media/ImageTile';
import {mediaUrl} from '../media/Thumb';
import {PagedGrid} from '../pages/PagedGrid';
import {browseHref} from '../logic/explore';
import * as T from '../logic/trees';
import type {KnownName} from '../names/nameMatch';
import {F} from '../strings';
import {RelForm} from './RelForm';

interface FData { root: string; people: T.FPerson[]; links: T.FLink[]; truncated?: boolean; counts?: {people: number; links: number; by_status?: Record<string, number>} }
interface Overview { items: {key: string; id: string; name: string; thumb: string; confirmed: number; proposed: number}[]; total: number }
const tid = (thumb: string) => thumb.replace('/media/thumb/', '');

/** The family tree: only relationships that reviewers entered. Confirmed lines are solid, proposed dashed, marked-wrong dotted. */
/** `slot` is the far right of the Family tab row, where the Options button is placed. */
export function FamilyTab({person, names, setPerson, goPicture, slot}: {person: string; names: KnownName[] | null; setPerson(n: string): void; goPicture(n: string): void; slot?: HTMLElement | null}) {
  const {api} = useAuth();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const state = T.parseFamily(sp.toString());
  const root = person;
  const [data, setData] = useState<FData | null>(null);
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const [reload, setReload] = useState(0);
  const [form, setForm] = useState<string | null>(null);
  const [pp, setPp] = useState<T.FPerson | null>(null);
  const [link, setLink] = useState<T.FLink | null>(null);
  const [list, setList] = useState(false), [opts, setOpts] = useState(false);
  const [draft, setDraft] = useState(state);
  const [page, setPage] = useState(0), [per, setPer] = useState(6);
  const [busy, setBusy] = useState(false), [lmsg, setLmsg] = useState('');
  const onShape = useCallback((n: number) => setPer(n), []);
  const msgTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const say = (t: string) => { setMsg(t); if (msgTimer.current) clearTimeout(msgTimer.current); msgTimer.current = setTimeout(() => setMsg(''), 5000); };

  useEffect(() => {
    let alive = true;
    setErr('');
    if (!root) { setData(null); api.get<Overview>('/api/relationships/people').then(j => { if (alive) setOv(j); }, e => { if (alive) setErr(e instanceof Error ? e.message : ''); }); return () => { alive = false; }; }
    setData(null);
    api.get<FData>('/api/tree/family', T.familyQuery({...state, root})).then(j => { if (alive) setData(j); },
      e => { if (alive) setErr((e as {status?: number}).status === 404 ? F.fam.unknown : F.fam.loadFail(e instanceof Error ? e.message : '')); });
    return () => { alive = false; };
  }, [api, root, state.depth, state.show.join(','), reload]);   // eslint-disable-line react-hooks/exhaustive-deps

  const setOpt = (p: Partial<T.FamilyState>) => {
    const n = {...state, ...p}, q = new URLSearchParams(sp);
    q.set('depth', String(n.depth)); q.set('show', n.show.join(','));
    setSp(q, {replace: true});
  };
  async function answer(l: T.FLink, stance: 'agree' | 'disagree') {
    setBusy(true); setLmsg('Saving…');
    try {
      const j = await api.request<{link: FLink2}>('POST', '/api/relationships', {body: {person_a: l.a_label, person_b: l.b_label, kind: l.kind, note: l.my_note && l.my_note.charAt(0) !== '(' ? l.my_note : '', stance}});
      setLink(null); say(F.fam.answered(T.relSentence(j.link), j.link.status)); setReload(x => x + 1);
    } catch (e) { setLmsg(F.fam.notSaved(e instanceof Error ? e.message : '')); }
    setBusy(false);
  }
  async function takeBack(l: T.FLink) {
    setBusy(true);
    try { await api.request('DELETE', '/api/relationships/' + l.my_id); setLink(null); say(F.fam.takenBack); setReload(x => x + 1); } catch (e) { setLmsg(F.fam.notSaved(e instanceof Error ? e.message : '')); }
    setBusy(false);
  }
  type FLink2 = T.FLink;

  const lay = data ? T.familyLayout(data.people, data.links) : null;
  const vw = lay ? Math.max(lay.width, 560) : 0, vh = lay ? Math.max(lay.height, 330) : 0, ox = lay ? (vw - lay.width) / 2 : 0, oy = lay ? (vh - lay.height) / 2 : 0;
  const rootP = data?.people.find(p => p.root);

  const formEl = <RelForm open={form !== null} a0={form ?? ''} names={names} onClose={() => setForm(null)} onSaved={l => { say(F.fam.saved(T.relSentence(l), l.status)); setReload(x => x + 1); }} />;
  if (!root) {
    const items = ov?.items ?? [];
    return (
      <div className="ex" id="family">
        <div className="ex-bar"><p className="ex-note" style={{flex: '1 1 24rem'}}>{F.fam.note}</p><Button label={F.fam.propose} id="fam-propose" variant="primary" size="lg" onClick={() => setForm('')} /></div>
        {err ? <p className="kiosk-error" role="alert">{err}</p> : (
          <PagedGrid total={items.length} page={page} setPage={setPage} per={per} onShape={onShape} label="People with relationships" empty={ov ? <span id="fam-none">{F.fam.nobody}</span> : 'Loading…'}>
            {items.slice(page * per, page * per + per).map(p => <ImageTile key={p.key} id={tid(p.thumb)} alt={'Photograph filed under the name ' + p.name} title={p.name} desc={F.fam.cc(p.confirmed, p.proposed)} onClick={() => setPerson(p.name)} />)}
          </PagedGrid>
        )}
        {msg && <p className="rv-toast" role="status" style={{bottom: '5rem'}}>{msg}</p>}
        {formEl}
      </div>
    );
  }
  if (err) return <div className="kiosk-center"><p className="kiosk-error" role="alert">{err}</p><Button label={F.choosePerson} variant="primary" size="lg" onClick={() => setPerson('')} /></div>;
  if (!data || !lay) return <p className="kiosk-loading" role="status">Loading…</p>;
  const links = data.links;
  const optionsBtn = <Button label={F.fam.options} id="fam-options" variant="secondary" size="lg" onClick={() => { setDraft(state); setOpts(true); }} />;
  return (
    <div className="fam" id="family">
      <div className="ex-bar">
        <span className="ex-note" id="fam-summary" aria-live="polite">{T.familySummary(data)}{data.truncated ? ' (' + F.fam.truncated + ')' : ''}</span>
        <span className="ex-note">{F.fam.note}</span>
      </div>
      <div className="fam-stage">
        <svg className="fsvg" id="fsvg" viewBox={`0 0 ${vw} ${vh}`} preserveAspectRatio="xMidYMid meet" role="group" aria-label="Family tree. Tab moves between people and relationships.">
          <defs><clipPath id="clip-f"><circle r={lay.r} /></clipPath></defs>
          {links.map(l => {
            const pa = lay.pos[l.a], pb = lay.pos[l.b];
            if (!pa || !pb) return null;
            const ep = T.edgePath(l.kind, {x: pa.x + ox, y: pa.y + oy}, {x: pb.x + ox, y: pb.y + oy}, lay.r), look = T.lineLook(l.status);
            return (
              <g key={String(l.id)} className={'fedgeg ' + l.status + (l.conflict ? ' conflict' : '')} tabIndex={0} role="button" data-id={String(l.id)} aria-label={T.relSentence(l) + '. ' + T.relChip(l.status) + '. Enter shows details.'}
                onClick={() => { setLmsg(''); setLink(l); }} onKeyDown={ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); setLmsg(''); setLink(l); } }}>
                <path className={look.cls} d={ep.d} strokeWidth={look.width} strokeDasharray={look.dash || undefined} />
                <path className="fedge-hit" d={ep.d} strokeWidth={26} />
                <text className="fedgelabel" x={ep.mx} y={ep.my} textAnchor="middle">{l.kind}{l.status !== 'confirmed' && <tspan x={ep.mx} dy={12}>{l.status === 'proposed' ? 'proposed' : 'marked wrong'}</tspan>}</text>
                <title>{T.relSentence(l) + ' - ' + T.relStatusText(l)}</title>
              </g>
            );
          })}
          {data.people.map(p => {
            const pos = lay.pos[p.key];
            if (!pos) return null;
            return (
              <g key={p.key} className={'fnode' + (p.root ? ' root' : '')} tabIndex={0} role="button" data-key={p.key} transform={`translate(${pos.x + ox},${pos.y + oy})`}
                aria-label={p.label + ' (name from the file name, not checked), ' + p.count + ' photographs' + (p.root ? ', the person this tree is about' : '') + '. Enter shows the person.'}
                onClick={() => setPp(p)} onKeyDown={ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); setPp(p); } }}>
                <circle r={lay.r + 12} fill="transparent" />
                <circle className="gfill" r={lay.r} />
                <image href={mediaUrl('thumb', tid(p.thumb))} x={-lay.r} y={-lay.r} width={2 * lay.r} height={2 * lay.r} preserveAspectRatio="xMidYMid slice" clipPath="url(#clip-f)" />
                <circle className="gring" r={lay.r} />
                <text className="glabel" y={lay.r + 17} textAnchor="middle">{T.shortLabel(p.label, 20)}</text>
                <title>{p.label}</title>
              </g>
            );
          })}
        </svg>
        {!links.length && rootP && (
          <div className="gm-empty">
            <p id="fam-empty" role="status">{F.fam.empty(rootP.label, state.show.length < 3)}</p>
            <Button label={F.fam.addFor(T.shortLabel(rootP.label, 28))} id="fam-add-empty" variant="primary" size="lg" onClick={() => setForm(rootP.label)} />
          </div>
        )}
        <p className="gm-msg" style={{top: 'auto', bottom: '0.5rem', left: '0.5rem', right: 'auto', maxWidth: '60%'}}>{F.fam.legend}</p>
      </div>
      {slot && createPortal(optionsBtn, slot)}
      <div className="ex-actions">
        <Button label={F.fam.propose} id="fam-propose" variant={!links.length && rootP ? 'secondary' : 'primary'} size="lg" onClick={() => setForm(rootP?.label ?? '')} />
        <Button label={F.fam.list} id="fam-list" variant="secondary" size="lg" onClick={() => setList(true)} />
        {!slot && optionsBtn}
      </div>
      {msg && <p className="rv-toast" role="status" style={{bottom: '5rem'}}>{msg}</p>}
      {formEl}

      <Dialog isOpen={!!pp} onOpenChange={o => { if (!o) setPp(null); }} width={520}>
        <DialogHeader title={pp?.label ?? ''} onOpenChange={o => { if (!o) setPp(null); }} />
        {pp && (
          <div className="ex-pop" id="fam-person">
            <div className="ex-pv-pic"><ImageTile id={tid(pp.thumb)} alt={'Photograph filed under the name ' + pp.label} title={pp.label} desc={'name from the file name, not checked · ' + pp.count + ' photographs'} className="root contain" /></div>
            <div className="kiosk-actions">
              {!pp.root && <Button label={F.fam.personShow(T.shortLabel(pp.label, 24))} id="fp-centre" variant="primary" size="lg" onClick={() => { setPp(null); setPerson(pp.label); }} />}
              <Button label={F.fam.picture} id="fp-ptree" variant="secondary" size="lg" onClick={() => { setPp(null); goPicture(pp.label); }} />
              <Button label={F.fam.browse} id="fp-browse" variant="secondary" size="lg" onClick={() => nav(browseHref({view: 'photos', person: pp.key}))} />
              <Button label={F.fam.propose} id="fp-rel" variant="secondary" size="lg" onClick={() => { const n = pp.label; setPp(null); setForm(n); }} />
            </div>
          </div>
        )}
      </Dialog>

      <Dialog isOpen={!!link} onOpenChange={o => { if (!o) setLink(null); }} width={560}>
        <DialogHeader title={link ? T.relSentence(link) : ''} onOpenChange={o => { if (!o) setLink(null); }} />
        {link && (
          <div className="ex-pop" id="fam-link">
            <p><span className={'fy-chip ' + link.status}>{T.relChip(link.status)}</span> {T.relStatusText(link)}</p>
            <p className="ex-note">{T.mineText(link)}{link.other_notes ? ' ' + F.fam.otherNotes(link.other_notes) : ''}</p>
            {link.my_note && <p>{F.fam.yourNote(link.my_note)}</p>}
            {link.conflict && <p className="kiosk-error">{F.fam.conflict}</p>}
            <p className="ex-note">{F.fam.answerOnly}</p>
            <p className="kiosk-soft" id="fl-msg" role="status" aria-live="polite">{lmsg}</p>
            <div className="kiosk-actions">
              {link.mine !== 'agree' && <Button label={link.mine === 'disagree' ? F.fam.changeAgree : F.fam.agree} id="fl-agree" variant="primary" size="lg" isDisabled={busy} onClick={() => void answer(link, 'agree')} />}
              {link.mine !== 'disagree' && <Button label={link.mine === 'agree' ? F.fam.changeDisagree : F.fam.disagree} id="fl-disagree" variant="secondary" size="lg" isDisabled={busy} onClick={() => void answer(link, 'disagree')} />}
              {link.my_id && <Button label={F.fam.takeBack} id="fl-remove" variant="ghost" size="lg" isDisabled={busy} onClick={() => void takeBack(link)} />}
            </div>
          </div>
        )}
      </Dialog>

      <Dialog isOpen={list} onOpenChange={setList} width={600}>
        <DialogHeader title={F.fam.listTitle(links.length)} onOpenChange={setList} />
        <div className="ex-pop">
          {!links.length && <p>{F.fam.listNone}</p>}
          <List className="fy-list" id="fam-links" hasDividers density="spacious">
            {links.map(l => (
              <ListItem key={String(l.id)} data-id={String(l.id)} className="fy-item" onClick={() => { setList(false); setLmsg(''); setLink(l); }}
                label={<b>{T.relSentence(l)}</b>}
                description={<><span className={'fy-chip ' + l.status}>{T.relChip(l.status)}</span> {l.n_agree} agree{l.n_disagree ? ', ' + l.n_disagree + ' disagree' : ''}{l.conflict ? ' · ' + F.fam.conflict : ''}</>} />
            ))}
          </List>
          <p className="ex-note">{F.fam.hidden}</p>
        </div>
      </Dialog>

      <Dialog isOpen={opts} onOpenChange={setOpts} width={440}>
        <DialogHeader title={F.fam.options} onOpenChange={setOpts} />
        <div className="ex-pop" id="fam-opts">
          <Pick id="fam-d" label={F.fam.steps} value={String(draft.depth)} onChange={v => setDraft({...draft, depth: Number(v)})} options={[1, 2, 3, 4].map(n => ({value: String(n), label: n === 1 ? '1 step' : n + ' steps'}))} />
          <div className="ex-checks" role="group" aria-label={F.fam.show}>
            {(['proposed', 'confirmed', 'rejected'] as const).map(k => (
              <Check key={k} id={'fam-s-' + k} label={F.fam.kinds[k]} checked={draft.show.includes(k)}
                onChange={on => { const next = on ? [...draft.show, k] : draft.show.filter(x => x !== k); if (next.length) setDraft({...draft, show: ['proposed', 'confirmed', 'rejected'].filter(x => next.includes(x))}); }} />
            ))}
          </div>
          <div className="kiosk-actions"><Button label={F.apply} id="fam-apply" variant="primary" size="lg" onClick={() => { setOpts(false); setOpt({depth: draft.depth, show: draft.show}); }} /></div>
        </div>
      </Dialog>
    </div>
  );
}
