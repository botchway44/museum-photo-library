import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Navigate, useNavigate, useParams, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {useOverlays, type KeySection} from '../layout/Overlays';
import {info} from '../logic/home';
import * as R from '../logic/reviewLogic';
import {createSaveQueue, saveView, type QueueStatus, type SaveQueue} from '../logic/saveQueue';
import {fromServer, isTask, key, taskTitle, type ReviewState} from '../logic/reviewLogic';
import {zoomKey} from '../media/ZoomBox';
import {NameCombobox} from '../names/NameCombobox';
import type {KnownName} from '../names/nameMatch';
import {S} from '../strings';
import type {ImageMeta, TaskId} from '../api/types';
import {aspectOf, AliasGrid, AlbumTag, Cell, PhotoView, Tag} from './parts';
import {Fit} from '../media/Fit';
import {slideIn} from '../media/motion';
import {IconCheckDraw} from '../layout/icons';
import {ZoomBox} from '../media/ZoomBox';
import {mediaUrl} from '../media/Thumb';

interface PairItem { id: string; fa: string; fb: string; ia: string; ib: string; aa?: string; ab?: string }
interface LabelItem { id: string; name: string; unc?: boolean; kind?: string; album?: string; nf?: number; face?: string; cap?: string; source?: string }
interface DupItem { id: string; a: string; b: string; aa?: string; ab?: string }
interface AliasItem { id: string; na: string; nb: string; ia?: string[]; ib?: string[]; aa?: string[]; ab?: string[] }
type Item = PairItem & LabelItem & DupItem & AliasItem;

interface AnswerDef { decision: string; label: string; cls: 'good' | 'bad' | 'plain' | 'ghost'; key: string }
const ANSWERS: Record<TaskId, AnswerDef[]> = {
  pair: [
    {decision: 'same', label: S.review.pair.same, cls: 'good', key: 'S'}, {decision: 'different', label: S.review.pair.different, cls: 'bad', key: 'D'},
    {decision: 'cant_tell', label: S.review.notSure, cls: 'plain', key: 'C'}, {decision: 'skip', label: S.review.skip, cls: 'ghost', key: 'K'}],
  label: [
    {decision: 'correct', label: S.review.label.correct, cls: 'good', key: 'Y'}, {decision: 'wrong', label: S.review.label.wrong, cls: 'bad', key: 'W'},
    {decision: 'unsure', label: S.review.notSure, cls: 'plain', key: 'U'}, {decision: 'skip', label: S.review.skip, cls: 'ghost', key: 'K'}],
  dup: [
    {decision: 'same_exposure', label: S.review.dup.sameExposure, cls: 'good', key: 'E'}, {decision: 'same_sitting', label: S.review.dup.sameSitting, cls: 'plain', key: 'T'},
    {decision: 'different', label: S.review.dup.different, cls: 'bad', key: 'D'}, {decision: 'unsure', label: S.review.notSure, cls: 'plain', key: 'U'},
    {decision: 'skip', label: S.review.skip, cls: 'ghost', key: 'K'}],
  alias: [
    {decision: 'same', label: S.review.alias.same, cls: 'good', key: 'S'}, {decision: 'different', label: S.review.alias.different, cls: 'bad', key: 'D'},
    {decision: 'unsure', label: S.review.notSure, cls: 'plain', key: 'U'}, {decision: 'skip', label: S.review.skip, cls: 'ghost', key: 'K'}],
};
const KEYMAP: Record<TaskId, Record<string, string>> = Object.fromEntries(
  (Object.keys(ANSWERS) as TaskId[]).map(t => [t, Object.fromEntries(ANSWERS[t].map(a => [a.key.toLowerCase(), a.decision]))])) as Record<TaskId, Record<string, string>>;

const DETAIL_LABELS: Record<string, string> = {score: 'How alike the faces look', prov: 'Where this pair came from', rank: 'Rank', bin: 'Band', src: 'Source', sn: 'Same-name flag'};

export function shortcutSections(task: TaskId): KeySection[] {
  const per: Record<TaskId, [string, string][]> = {
    pair: [['S', S.review.pair.same], ['D', S.review.pair.different], ['C', S.review.notSure], ['K', S.review.skip], ['P', S.review.fullPhotos]],
    label: [['Y', S.review.label.correct], ['W', S.review.label.wrong], ['U', S.review.notSure], ['K', S.review.skip], ['1 / 2 / 3', 'Choose the face (by number) that goes with the name']],
    dup: [['E', S.review.dup.sameExposure], ['T', S.review.dup.sameSitting], ['D', S.review.dup.different], ['U', S.review.notSure], ['K', S.review.skip]],
    alias: [['S', S.review.alias.same], ['D', S.review.alias.different], ['U', S.review.notSure], ['K', S.review.skip]],
  };
  return [
    {h: taskTitle(task), rows: per[task]},
    {h: S.keys.moving, rows: [['← / →', 'Previous or next item'], ['Z', 'Undo your last answer'], ['N', 'Write a note'], ['I', 'Show details (not needed; your answer is then set aside)']]},
    {h: S.keys.pics, rows: [['+ / -', 'Zoom in or out on the picture you last pointed at'], ['0', 'Show the whole picture again'], ['Double tap', 'Zoom in or out'], ['Pinch', 'Zoom with two fingers'], ['Drag', 'Move a zoomed picture']]},
  ];
}

/** /review/:task?item=ID. All four queues are loaded once; answers are applied on screen first and saved in the background (retry, no loss). */
export function ReviewScreen() {
  const {task: taskParam} = useParams();
  const [qs] = useSearchParams();
  const {overview} = useShellData();
  if (!taskParam) return <Navigate to={'/review/' + (isTask(overview?.last_task) ? overview!.last_task : 'pair')} replace />;
  if (!isTask(taskParam)) return <Navigate to="/review/pair" replace />;
  return <ReviewTask task={taskParam} wantItem={qs.get('item')} />;
}

/** True in landscape windows (the question can then sit beside the picture, which gets the full height). */
function useWide(): boolean {
  const q = () => (typeof window.matchMedia === 'function' ? window.matchMedia('(min-aspect-ratio: 1/1)').matches : true);
  const [w, setW] = useState(q);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const m = window.matchMedia('(min-aspect-ratio: 1/1)'), f = () => setW(m.matches);
    m.addEventListener?.('change', f);
    return () => m.removeEventListener?.('change', f);
  }, []);
  return w;
}

function ReviewTask({task, wantItem}: {task: TaskId; wantItem: string | null}) {
  const {api, user} = useAuth();
  const nav = useNavigate();
  const {reload} = useShellData();
  const overlays = useOverlays();
  const sq = useRef<SaveQueue | null>(null);
  const [phase, setPhase] = useState<'loading' | 'ready' | 'error'>('loading');
  const [error, setError] = useState('');
  const [queues, setQueues] = useState<Record<string, string[]>>({});
  const [rs, setRs] = useState<ReviewState>(R.newState());
  const rsRef = useRef(rs);
  const [cur, setCur] = useState<Record<string, number>>({pair: 0, label: 0, dup: 0, alias: 0});
  const [tick, setTick] = useState(0);
  const items = useRef<Record<string, Item>>({});
  const metas = useRef<Record<string, ImageMeta | undefined>>({});
  const failedImg = useRef<Set<string>>(new Set());
  const drafts = useRef<Record<string, string>>({});
  const [doneShown, setDoneShown] = useState<Record<string, boolean>>({});
  const [showPhotos, setShowPhotos] = useState(false);
  const [detailsOn, setDetailsOn] = useState(false);
  const details = useRef<Record<string, Record<string, string>>>({});
  const [selFace, setSelFace] = useState('');
  const [corrected, setCorrected] = useState('');
  const [names, setNames] = useState<KnownName[] | null>(null);
  const [popup, setPopup] = useState<null | 'more' | 'note'>(null);
  const [msg, setMsg] = useState('');
  const [status, setStatus] = useState<QueueStatus | null>(null);
  const [toast, setToast] = useState<{text: string; saved: boolean} | null>(null);
  const awaiting = useRef(false);
  const [milestone, setMilestone] = useState('');
  const [sess, setSess] = useState(() => R.loadSession(window.sessionStorage, Date.now()));
  const [hiddenWhy, setHiddenWhy] = useState<string[] | null>(null);
  const [online, setOnline] = useState(navigator.onLine !== false);
  const wide = useWide();
  const bump = () => setTick(t => t + 1);
  const commit = useCallback((s: ReviewState) => { rsRef.current = s; setRs(s); }, []);

  const ids = queues[task] ?? [];
  const idx = ids.length ? Math.min(cur[task] ?? 0, ids.length - 1) : 0;
  const itemId = ids[idx] ?? null;
  const item = itemId ? items.current[key(task, itemId)] : undefined;
  const rec = itemId ? rs.decisions[key(task, itemId)] : undefined;

  useEffect(() => { try { window.sessionStorage.setItem(R.SESSION_KEY, JSON.stringify(sess)); } catch { /* memory only */ } }, [sess]);

  // ---- load: save queue, the four queues with this person's answers, preferences ----
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const q = createSaveQueue({api, userId: user!.id, onChange: st => { if (alive) setStatus(st); }});
        sq.current = q;
        const restored = q.restore();
        const res = await Promise.all(R.TASK_IDS.map(t => api.queue(t)));
        if (!alive) return;
        let s = R.newState();
        const qmap: Record<string, string[]> = {};
        R.TASK_IDS.forEach((t, n) => {
          qmap[t] = (res[n].item_ids ?? []).map(String);
          const d = res[n].decisions ?? {};
          const decisions = {...s.decisions}, seen = {...s.detailsSeen};
          Object.keys(d).forEach(id => {
            const r = fromServer(t, id, d[id]);
            if (!R.validDecision(t, r.decision)) return;
            decisions[key(t, id)] = r;
            if (r.details_used) seen[key(t, id)] = 1;
          });
          s = {...s, decisions, detailsSeen: seen};
        });
        const decisions = {...s.decisions};
        q.pending().forEach(e => {   // answers not saved before a reload are still the person's latest word
          if (e.op === 'delete') delete decisions[key(e.task, e.id)];
          else if (e.body && R.validDecision(e.task, String(e.body.decision))) decisions[key(e.task, e.id)] = fromServer(e.task as TaskId, e.id, e.body);
        });
        s = {...s, decisions};
        const c: Record<string, number> = {};
        R.TASK_IDS.forEach(t => { const n = R.nextUndecided(s, t, qmap[t], 0); c[t] = n >= 0 ? n : 0; });
        if (wantItem && qmap[task].includes(wantItem)) c[task] = qmap[task].indexOf(wantItem);
        commit(s); setQueues(qmap); setCur(c); setPhase('ready');
        if (restored) setMsg(S.review.restored(restored));
        api.prefs().then(j => { if (alive) setHiddenWhy(j?.prefs?.why_hidden ?? []); }, () => { if (alive) setHiddenWhy([]); });
      } catch (e) {
        if (!alive) return;
        setError(e instanceof Error ? e.message : 'unknown error'); setPhase('error');
      }
    })();
    const on = () => { setOnline(true); sq.current?.setOnline(true); };
    const off = () => { setOnline(false); sq.current?.setOnline(false); };
    window.addEventListener('online', on); window.addEventListener('offline', off);
    const warn = (e: BeforeUnloadEvent) => { if (sq.current?.status().pending) { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('beforeunload', warn);
    return () => { alive = false; window.removeEventListener('online', on); window.removeEventListener('offline', off); window.removeEventListener('beforeunload', warn); void reload(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, user?.id]);

  // ---- the item in view: fetch it (and what it shows), prefetch the next two ----
  const needed = (t: TaskId, it: Item): string[] => (t === 'label' ? [it.id] : t === 'dup' ? [it.a, it.b] : t === 'alias' ? [...(it.ia ?? []), ...(it.ib ?? [])] : t === 'pair' && showPhotos ? [it.ia, it.ib] : []);
  const [itemError, setItemError] = useState('');
  useEffect(() => {
    if (phase !== 'ready' || !itemId || doneShown[task]) return;
    let alive = true;
    const k = key(task, itemId);
    (async () => {
      try {
        if (!items.current[k]) items.current[k] = await api.item<Item>(task, itemId);
        const it = items.current[k];
        const miss = needed(task, it).filter(i => i && !metas.current[i] && !failedImg.current.has(i));
        await Promise.all(miss.map(i => api.browseImage(i).then(m => { if (m && m.id) metas.current[i] = m; else failedImg.current.add(i); }, () => { failedImg.current.add(i); })));
        if (alive) { setItemError(''); bump(); }
        for (let d = 1; d <= 2; d++) {   // quietly warm the next two
          const nid = ids[(idx + d) % ids.length];
          if (nid && !items.current[key(task, nid)]) api.item<Item>(task, nid).then(x => { items.current[key(task, nid)] = x; }, () => { /* loaded when reached */ });
        }
      } catch (e) { if (alive) setItemError(e instanceof Error ? e.message : 'unknown error'); }
    })();
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, task, itemId, showPhotos, doneShown, itemError === '' ? 0 : 1]);

  // names for the combobox (only the label task needs them)
  useEffect(() => { if (task === 'label' && names === null) api.names().then(j => setNames(j?.names ?? []), () => setNames([])); }, [task, names, api]);

  // a new item: clean slate (selected face from the saved answer or the only face; corrected name from the saved answer)
  useEffect(() => {
    setDetailsOn(false); setMsg('');
    const r = itemId ? rsRef.current.decisions[key(task, itemId)] : undefined;
    setSelFace(r?.face_id ?? '');
    setCorrected(r?.corrected_name ?? '');
  }, [task, itemId]);
  const meta = (id: string) => metas.current[id];
  const faces = task === 'label' && item ? meta(item.id)?.faces ?? [] : [];   // the photograph is item.id; the item id itself names the caption (cap_<face>)
  useEffect(() => { if (task === 'label' && !selFace && faces.length === 1) setSelFace(faces[0].id); }, [task, selFace, faces.length, tick]);
  // the face the caption sits under is known from the picture: pre-select it so the reviewer only has to read the caption
  useEffect(() => { if (task === 'label' && itemId && item?.face && !rsRef.current.decisions[key(task, itemId)]?.face_id && faces.some(f => f.id === item.face)) setSelFace(item.face); }, [task, itemId, item?.face, faces.length, tick]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- saving, answering, undo ----
  const showToast = (text: string, saved: boolean) => setToast({text, saved});
  useEffect(() => {
    if (!status) return;
    if (awaiting.current) {
      if (status.state === 'idle' && !status.pending) { awaiting.current = false; showToast(S.review.saved, true); }
      else if (status.state === 'failed' || status.state === 'paused' || status.state === 'retrying') { awaiting.current = false; setToast(null); }
    }
  }, [status]);
  // the next photograph slides in (paint only: the content and the buttons are usable at once)
  const stageEl = useRef<HTMLDivElement>(null);
  const lastItem = useRef<string | null>(null);
  const lastIdx = useRef(0);
  useEffect(() => {
    if (lastItem.current !== null && itemId && itemId !== lastItem.current) slideIn(stageEl.current, idx >= lastIdx.current ? 1 : -1);
    lastItem.current = itemId; lastIdx.current = idx;
  }, [itemId, idx]);
  useEffect(() => { if (toast?.saved) { const t = setTimeout(() => setToast(null), 3500); return () => clearTimeout(t); } }, [toast]);
  useEffect(() => { if (milestone) { const t = setTimeout(() => setMilestone(''), 3200); return () => clearTimeout(t); } }, [milestone]);
  useEffect(() => { const t = status?.state === 'retrying' ? setInterval(() => setStatus(sq.current!.status()), 1000) : null; return () => { if (t) clearInterval(t); }; }, [status?.state]);

  const save = (rec2: R.Rec) => sq.current?.enqueue({op: 'put', task: rec2.task, id: rec2.item_id, body: R.toBody(rec2, new Date().toISOString())});

  function advance(from: TaskId, s: ReviewState) {
    const n = R.nextUndecided(s, from, queues[from], idx + 1);
    if (n >= 0) setCur(c => ({...c, [from]: n})); else setDoneShown(d => ({...d, [from]: true}));
  }
  function decide(decision: string): boolean {
    if (phase !== 'ready' || !itemId) { setMsg(S.review.stillLoading); return false; }
    let fields: R.Fields = {};
    if (task === 'label') {
      if (decision === 'correct' && faces.length > 1 && !selFace) { setMsg(S.review.label.needFace); return false; }
      fields = {face_id: decision === 'correct' || decision === 'wrong' ? selFace : '', corrected_name: decision === 'wrong' ? corrected.trim().replace(/\s+/g, ' ') : ''};
    }
    const k = key(task, itemId), old = rsRef.current.decisions[k];
    const before = R.progress(rsRef.current, task, ids).done;
    const {state, rec: r} = R.setDecision(rsRef.current, task, itemId, decision, {...fields, note: drafts.current[k] ?? old?.note ?? ''}, new Date().toISOString());
    commit(state); save(r);
    delete drafts.current[k];
    setSess(s => R.sessionAdd(s, task, decision));
    const mark = R.milestone(before, R.progress(state, task, ids).done, ids.length);
    if (mark && mark < 100) setMilestone(S.review.milestone(mark, taskTitle(task)));
    awaiting.current = true; showToast(S.review.saving, false); setMsg('');
    advance(task, state);
    return true;
  }
  function undo() {
    const u = R.undoLast(rsRef.current);
    if (!u) { setMsg(S.review.nothingToUndo); return; }
    const t = u.k.split('|')[0] as TaskId, id = u.k.slice(t.length + 1);
    commit(u.state);
    if (u.undone) setSess(s => R.sessionUndo(s, t, u.undone!.decision));
    setDoneShown(d => ({...d, [t]: false})); setToast(null); awaiting.current = false;
    if (u.now) save(u.now); else sq.current?.enqueue({op: 'delete', task: t, id});
    const pos = queues[t].indexOf(id);
    if (t !== task) nav('/review/' + t + '?item=' + encodeURIComponent(id), {replace: true});
    else if (pos >= 0) setCur(c => ({...c, [t]: pos}));
    setMsg(S.review.undid);
  }
  function go(delta: number) {
    if (!ids.length) return;
    setDoneShown(d => ({...d, [task]: false}));
    setCur(c => ({...c, [task]: (idx + delta + ids.length) % ids.length}));
  }
  function toggleDetails() {
    if (!itemId) return;
    const on = !detailsOn;
    setDetailsOn(on);
    if (!on) return;
    const k = key(task, itemId);
    let s = R.markDetails(rsRef.current, task, itemId);
    const r = s.decisions[k];
    if (r) { const x = R.setDecision(s, task, itemId, r.decision, {note: r.note, face_id: r.face_id, corrected_name: r.corrected_name}, new Date().toISOString()); s = x.state; save(x.rec); }
    commit(s);
    if (!details.current[k]) {
      api.item<Record<string, unknown>>(task, itemId, true).then(j => {
        const d: Record<string, string> = {};
        Object.keys(DETAIL_LABELS).forEach(f => { if (j[f] !== undefined) d[f] = f === 'score' && typeof j[f] === 'number' ? (j[f] as number).toFixed(3) : String(j[f]); });
        details.current[k] = d; bump();
      }, e => setMsg('Could not load the details: ' + (e instanceof Error ? e.message : '')));
    }
  }
  function closeNote() {
    setPopup(null);
    if (!itemId) return;
    const k = key(task, itemId), r = rsRef.current.decisions[k];
    if (r && drafts.current[k] !== undefined && drafts.current[k] !== r.note) {   // already answered: the note is saved now
      const x = R.setDecision(rsRef.current, task, itemId, r.decision, {note: drafts.current[k], face_id: r.face_id, corrected_name: r.corrected_name}, new Date().toISOString());
      commit(x.state); save(x.rec);
    }
  }

  // ---- keys ----
  const kbd = useRef({decide, undo, go, toggleDetails, task, itemId, faces, popup});
  kbd.current = {decide, undo, go, toggleDetails, task, itemId, faces, popup};
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const k0 = kbd.current;
      if (e.ctrlKey || e.metaKey || e.altKey) {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !R.shouldIgnoreKey((e.target as HTMLElement)?.tagName)) { e.preventDefault(); k0.undo(); }
        return;
      }
      if (R.shouldIgnoreKey((e.target as HTMLElement)?.tagName) || document.querySelector('dialog[open]')) return;
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      if (zoomKey(e.key)) { e.preventDefault(); return; }
      if (k === 'z') { k0.undo(); e.preventDefault(); return; }
      if (k === 'ArrowRight') { k0.go(1); return; }
      if (k === 'ArrowLeft') { k0.go(-1); return; }
      if (k === 'p' && k0.task === 'pair') { setShowPhotos(v => !v); return; }
      if (k === 'i' && (k0.task === 'pair' || k0.task === 'dup')) { k0.toggleDetails(); return; }
      if (k === 'n') { e.preventDefault(); setPopup('note'); return; }
      if (k0.task === 'label' && /^[1-9]$/.test(k)) { const f = k0.faces[+k - 1]; if (f) setSelFace(f.id); return; }
      const d = KEYMAP[k0.task][k];
      if (d) { k0.decide(d); e.preventDefault(); }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);
  useEffect(() => { overlays.setShortcuts(() => shortcutSections(task)); return () => overlays.setShortcuts(null); }, [task, overlays]);

  // ---- view ----
  const pr = R.progress(rs, task, ids), pct = R.percent(pr.done, pr.total);
  const sv = status ? saveView(status, online, Date.now()) : null;
  const noteText = itemId ? drafts.current[key(task, itemId)] ?? rec?.note ?? '' : '';
  const other = useMemo(() => R.TASK_IDS.find(x => x !== task && R.nextUndecided(rs, x, queues[x] ?? [], 0) >= 0), [rs, queues, task]);

  if (phase === 'loading') return <p className="kiosk-loading" role="status">{S.common.loading}</p>;
  if (phase === 'error') return <div className="kiosk-center"><p className="kiosk-error" role="alert">{S.review.loadFail(error)}</p><Button label={S.common.tryAgain} variant="primary" size="lg" onClick={() => window.location.reload()} /></div>;

  let body;
  if (doneShown[task]) {
    const t = R.tally(rs, task), ns = (t.skip || 0) + (t.unsure || 0) + (t.cant_tell || 0);
    body = (
      <div className="rv-done" id="donecard">
        <h2 className="kiosk-subtitle" id="done-title" tabIndex={-1} ref={el => el?.focus()}>✓ {S.review.doneTitle(taskTitle(task))}</h2>
        <p>{S.review.doneText(ids.length, ns)}</p>
        <div className="rv-sum">
          {([[ids.length, S.review.sumAnswered], [ns, S.review.sumNotSure], [sess.n || 0, S.review.sumSession]] as const).map(([n, l]) => <div key={l}><b>{n}</b><span>{l}</span></div>)}
        </div>
        <div className="kiosk-actions">
          <Button label={S.review.backHome} id="btn-home" variant="primary" size="lg" onClick={() => nav('/')} />
          {other && <Button label={S.review.nextTask(taskTitle(other))} id="btn-next-task" variant="secondary" size="lg" onClick={() => nav('/review/' + other)} />}
          <Button label={S.review.lookBack} id="btn-lookback" variant="secondary" size="lg" onClick={() => { setDoneShown(d => ({...d, [task]: false})); setCur(c => ({...c, [task]: 0})); }} />
          <Button label={S.common.undo} id="btn-undo" variant="secondary" size="lg" onClick={undo} />
        </div>
      </div>
    );
  } else if (!itemId) body = <p className="kiosk-soft" id="no-items">{task === 'label' ? S.review.label.none : S.review.noItems}</p>;
  else if (!item) {
    body = itemError
      ? <div className="kiosk-center"><p className="kiosk-error" role="alert">{S.review.itemFail(itemError)}</p><Button label={S.common.tryAgain} id="btn-retry-item" variant="primary" size="lg" onClick={() => setItemError('')} /></div>
      : <p className="kiosk-loading" role="status">{S.common.loading}</p>;
  } else {
    body = <TaskBody task={task} item={item} question={task === 'label' && wide ? S.review.label.q : ''} meta={meta} showPhotos={showPhotos} selFace={selFace} setSelFace={setSelFace} names={names} corrected={corrected} setCorrected={setCorrected} />;
  }
  const answering = !doneShown[task] && !!item;
  const q = task === 'pair' ? (showPhotos ? S.review.pair.qPhotos : S.review.pair.q) : S.review[task].q;

  return (
    <div className="rv" data-task={task}>
      {!online && <p className="rv-alert" role="alert" id="offline">{S.review.offline}</p>}
      {status?.state === 'paused' && <p className="rv-alert" role="alert" id="authwarn">{S.review.authWarn}</p>}
      {answering && (
        <div className="rv-head">
          {!(task === 'label' && wide) && <p className="rv-q" id="qline">{q}</p>}
          <Button label={S.common.more} id="btn-more" variant="secondary" size="lg" className="rv-more" aria-haspopup="dialog" onClick={() => setPopup('more')} />
        </div>
      )}
      <div className="rv-stage" ref={stageEl}>{body}</div>
      {answering && (
        <>
          <div className="rv-answers" role="group" aria-label="Your answer" data-n={ANSWERS[task].length}>
            {ANSWERS[task].map(a => {
              const sel = rec?.decision === a.decision;
              return <Button key={a.decision} id={'btn-' + a.decision} label={a.label} size="lg" variant={sel ? 'primary' : 'secondary'} aria-pressed={sel} className={'rv-ans ' + a.cls + (sel ? ' sel' : '')} onClick={() => decide(a.decision)} />;
            })}
          </div>
          {detailsOn && itemId && (
            <div className="rv-details" id="details-panel">
              <p>{S.review.detailsWarn}</p>
              {details.current[key(task, itemId)] ? Object.entries(details.current[key(task, itemId)]).map(([k, v]) => <p key={k}>{DETAIL_LABELS[k]}: {v}</p>) : <p>{S.common.loading}</p>}
            </div>
          )}
          <div className="rv-bar">
            <Button label={S.common.back} id="btn-prev" variant="secondary" size="lg" className="rv-prev" onClick={() => go(-1)} />
            <div className="rv-bar-m">
              <span id="pos">{S.review.item(idx + 1, ids.length)} · {rec ? S.review.yourAnswer(rec.decision) : S.review.notAnswered}</span>
              <ProgressBar label={'Answered in this task: ' + pct + '%'} isLabelHidden value={pct} max={100} variant="accent" />
              <span className={'rv-save ' + (sv?.cls ?? '')} id="savebox" role="status" aria-live="polite">{msg || sv?.text || ''}</span>
            </div>
            <Button label={S.common.next} id="btn-next" variant="secondary" size="lg" className="rv-nextb" onClick={() => go(1)} />
          </div>
        </>
      )}
      {toast && (
        <div className="rv-toast" id="rtoast" role="status" aria-live="polite">
          {toast.saved && <IconCheckDraw />}<span>{toast.text}</span>
          <Button label={S.common.undo} id="toast-undo" variant="secondary" size="lg" onClick={undo} />
        </div>
      )}
      {milestone && <div className="rv-milestone" id="milestone" role="status">✓ {milestone}</div>}

      <Dialog isOpen={popup === 'more'} onOpenChange={o => { if (!o) setPopup(null); }} width={440}>
        <DialogHeader title={S.common.more} onOpenChange={o => { if (!o) setPopup(null); }} />
        <div className="kiosk-dialog">
          <Button label={noteText ? S.review.editNote : S.review.addNote} id="btn-note" variant="secondary" size="lg" onClick={() => setPopup('note')} />
          {(task === 'pair' || task === 'dup') && <Button label={detailsOn ? S.review.hideDetails : S.review.details} id="btn-details" variant="secondary" size="lg" aria-expanded={detailsOn} onClick={() => { toggleDetails(); setPopup(null); }} />}
          {task === 'pair' && <Button label={showPhotos ? S.review.showFaces : S.review.fullPhotos} id="btn-photos" variant="secondary" size="lg" onClick={() => { setShowPhotos(v => !v); setPopup(null); }} />}
          <Button label={S.common.undo} id="btn-undo-more" variant="secondary" size="lg" onClick={() => { setPopup(null); undo(); }} />
          <Button label={S.review.shortcuts} id="btn-keys" variant="secondary" size="lg" onClick={() => { setPopup(null); overlays.openShortcuts(); }} />
          <p className="kiosk-soft">{S.review.noWrong}</p>
        </div>
      </Dialog>
      <Dialog isOpen={popup === 'note'} onOpenChange={o => { if (!o) closeNote(); }} width={520}>
        <DialogHeader title={S.review.noteTitle} onOpenChange={o => { if (!o) closeNote(); }} />
        <div className="kiosk-dialog">
          {itemId && <TextArea label={S.review.noteLabel} id="note" rows={5} value={noteText} onChange={v => { drafts.current[key(task, itemId)] = v; bump(); }} />}
          <p className="kiosk-soft">{S.review.noteHelp}</p>
          <Button label={S.common.done} id="btn-note-done" variant="primary" size="lg" onClick={closeNote} />
        </div>
      </Dialog>
    </div>
  );
}

function TaskBody({task, item, question, meta, showPhotos, selFace, setSelFace, names, corrected, setCorrected}: {
  task: TaskId; item: Item; question: string; meta: (id: string) => ImageMeta | undefined; showPhotos: boolean; selFace: string; setSelFace(v: string): void;
  names: KnownName[] | null; corrected: string; setCorrected(v: string): void;
}) {
  if (task === 'pair') {
    const both: [string, string, string | undefined][] = [[item.fa, item.ia, item.aa], [item.fb, item.ib, item.ab]];
    return (
      <div className="rv-two" data-photos={showPhotos ? '1' : '0'}>
        {both.map(([face, img, album], k) => (
          <Cell key={k} caption={<><b>{showPhotos ? S.review.photo(k + 1) : S.review.face(k + 1)}</b>{album && <AlbumTag album={album} />}</>}>
            {showPhotos
              ? <PhotoView id={img} meta={meta(img)} hl={[k === 0 ? item.fa : item.fb]} alt={S.review.photo(k + 1)} label={'photograph ' + (k + 1)} />
              : <Fit aspect={1}><ZoomBox label={'face ' + (k + 1)}><img className="rv-img" src={mediaUrl('crop', face)} alt={S.review.face(k + 1)} draggable={false} /></ZoomBox></Fit>}
          </Cell>
        ))}
      </div>
    );
  }
  if (task === 'dup') {
    return (
      <div className="rv-two big">
        {([[item.a, item.aa], [item.b, item.ab]] as const).map(([id, album], k) => {
          const m = meta(id);
          return (
            <Cell key={k} caption={<>{album && <AlbumTag album={album} />}{m?.w && <Tag>{m.w + ' x ' + m.h + ' px'}</Tag>}</>}>
              <PhotoView id={id} meta={m} all alt={S.review.photo(k + 1)} label={'photograph ' + (k + 1)} />
            </Cell>
          );
        })}
      </div>
    );
  }
  if (task === 'alias') {
    return (
      <div className="rv-two cols">
        {([[item.na, item.ia ?? [], item.aa ?? []], [item.nb, item.ib ?? [], item.ab ?? []]] as const).map(([name, pics, albs], k) => {
          const albums = albs.filter((x, n, a) => x && a.indexOf(x) === n);
          return (
            <div className="rv-col" key={k}>
              <h2 className="rv-colname">{name}</h2>
              {pics.length ? <AliasGrid ids={[...pics]} metas={Object.fromEntries(pics.map(i => [i, meta(i)]))} albums={[...albs]} name={name} /> : <Tag>{S.review.alias.noPhotos}</Tag>}
              {albums.map(al => <AlbumTag key={al} album={al} />)}
            </div>
          );
        })}
      </div>
    );
  }
  // label
  const m = meta(item.id), faces = m?.faces ?? [], nf = faces.length || item.nf || 0;
  return (
    <div className="rv-label">
      <div className="rv-labelpic"><PhotoView id={item.id} meta={m} all sel={selFace} onBox={setSelFace} alt={S.review.photo(1)} label="photograph" /></div>
      <aside className="rv-side" aria-label="The name to check">
        {question && <p className="rv-q" id="qline-side">{question}</p>}
        {item.cap && <div className="rv-caption"><a id="cap-open" href={'/media/caption/' + item.cap} target="_blank" rel="noopener" aria-label={S.review.label.captionOpen}>
          <img id="cap-img" src={'/media/caption/' + item.cap} alt={S.review.label.captionAlt} decoding="async" style={{maxWidth: '100%', maxHeight: '30vh'}} /></a></div>}
        <p className="rv-bigname">{S.review.label.fileSays} <b>{item.name}</b> <Tag>{S.review.label.machine}</Tag>
          {!!item.unc && <Tag>{S.review.label.uncertain}</Tag>}
          {item.kind && item.kind !== 'single' && <Tag>{S.review.label.several}</Tag>}
        </p>
        {item.album && <AlbumTag album={item.album} />}
        {nf > 1 && (
          <div className="rv-faces" role="group" aria-label="Choose the face">
            {faces.map((f, k) => <Button key={f.id} label={String(k + 1)} aria-label={S.review.face(k + 1)} aria-pressed={selFace === f.id} variant={selFace === f.id ? 'primary' : 'secondary'} size="lg" onClick={() => setSelFace(f.id)} />)}
            <span id="facehint" className="rv-tag">{selFace ? S.review.label.selected(faces.findIndex(f => f.id === selFace) + 1) : S.review.label.pickFace}</span>
          </div>
        )}
        {nf === 0 && <Tag>{S.review.label.noFace}</Tag>}
        {/* the plain list only: no computer suggestion here, and never the file name's own name (it is shown above) */}
        <NameCombobox label={S.review.label.corrected} value={corrected} onChange={setCorrected} names={names} />
      </aside>
    </div>
  );
}
export {aspectOf};
