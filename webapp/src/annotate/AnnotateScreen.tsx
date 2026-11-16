import {useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode} from 'react';
import {Link, useLocation, useNavigate, useSearchParams} from 'react-router';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {IconButton} from '@astryxdesign/core/IconButton';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {annotateApi} from '../api/endpoints';
import {AnnotateController} from '../logic/annotateController';
import * as AC from '../logic/annotateCore';
import * as M from '../logic/annmath';
import {NameCombobox} from '../names/NameCombobox';
import type {KnownName} from '../names/nameMatch';
import {useOverlays, type KeySection} from '../layout/Overlays';
import {mediaUrl, Thumb} from '../media/Thumb';
import {A} from '../strings';

const COLORS = ['#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#008080', '#9a6324', '#800000', '#808000', '#000075', '#f032e6', '#469990'];
const col = (i: number) => COLORS[i % COLORS.length];

const IconPlus = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>;
const IconMinus = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M5 12h14" /></svg>;
const IconFit = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg>;
const IconHand = () => <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V12M11 11V4.5a1.5 1.5 0 0 1 3 0V12M14 11.5V6.5a1.5 1.5 0 0 1 3 0V15a6 6 0 0 1-6 6h-1a6 6 0 0 1-5-2.7L3 14.5a1.5 1.5 0 0 1 2.5-1.6L8 15" /></svg>;

export function shortcutSections(): KeySection[] {
  return [{h: A.keys.h, rows: A.keys.rows.map(r => [...r] as [string, string])}, {h: 'Moving around', rows: A.keys.moving.map(r => [...r] as [string, string])}, {h: 'Zoom and pan', rows: A.keys.zoom.map(r => [...r] as [string, string])}];
}

/** `set` and `img` come from the address (?set=pilot&img=ID). An old #set=...&img=... link is understood too. */
function startFrom(search: URLSearchParams, hash: string): {set: string; img: string | null} {
  const h = new URLSearchParams(hash.replace(/^#/, ''));
  const set = search.get('set') || h.get('set') || 'pilot';
  return {set: set === 'groups' ? 'groups' : 'pilot', img: search.get('img') || h.get('img') || null};
}

export function AnnotateScreen() {
  const {user} = useAuth();
  const [qs] = useSearchParams();
  const loc = useLocation();
  const start = useMemo(() => startFrom(qs, loc.hash), [qs, loc.hash]);
  return <AnnotateBody key={user!.id + '|' + start.set} set={start.set} wantImage={start.img} />;
}

/**
 * Going to the rules page unmounts this screen. Nothing is lost: leaving flushes every edit to the save queue (kept in sessionStorage and sent on return),
 * and here the address of THIS history entry is rewritten to name the photograph being worked on, so Back lands on the same photograph.
 */
function rememberPlace(ctrl: AnnotateController) {
  ctrl.flushDirty();
  const id = ctrl.entry?.id;
  if (!id) return;
  try {
    const u = new URL(window.location.href);
    u.searchParams.set('img', id);
    window.history.replaceState(window.history.state, '', u.toString());
  } catch { /* the address stays as it was */ }
}

function AnnotateBody({set, wantImage}: {set: string; wantImage: string | null}) {
  const {api, user} = useAuth();
  const nav = useNavigate();
  const {reload} = useShellData();
  const overlays = useOverlays();
  const ctrl = useMemo(() => {
    const c = new AnnotateController({api: annotateApi(api), userId: user!.id, username: user!.username});
    if (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches) c.touchOpts = M.TOUCH;
    return c;
  }, [api, user]);
  useSyncExternalStore(ctrl.subscribe, ctrl.getVersion);
  const [names, setNames] = useState<KnownName[] | null>(null);
  const [popup, setPopup] = useState<null | 'more' | 'skip'>(null);
  const [confirmUnlock, setConfirmUnlock] = useState(false);
  const [typedOpen, setTypedOpen] = useState(false);
  const [typedName, setTypedName] = useState('');

  useEffect(() => { void ctrl.init(set, wantImage); }, [ctrl, set, wantImage]);
  useEffect(() => { api.names().then(j => setNames(j?.names ?? []), () => setNames([])); }, [api]);
  useEffect(() => {
    const on = () => ctrl.setOnline(true), off = () => ctrl.setOnline(false);
    window.addEventListener('online', on); window.addEventListener('offline', off);
    const warn = (e: BeforeUnloadEvent) => { ctrl.flushDirty(); if (ctrl.hasUnsaved) { e.preventDefault(); e.returnValue = ''; } };
    const hide = () => ctrl.flushDirty();
    window.addEventListener('beforeunload', warn); window.addEventListener('pagehide', hide);
    return () => { ctrl.flushDirty(); window.removeEventListener('online', on); window.removeEventListener('offline', off); window.removeEventListener('beforeunload', warn); window.removeEventListener('pagehide', hide); void reload(); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ctrl]);
  useEffect(() => { overlays.setShortcuts(shortcutSections); return () => overlays.setShortcuts(null); }, [overlays]);
  // the "Retrying in N s" text counts down
  const [, setTick] = useState(0);
  useEffect(() => { if (ctrl.status.state !== 'retrying') return; const t = setInterval(() => setTick(x => x + 1), 1000); return () => clearInterval(t); }, [ctrl.status.state, ctrl]);

  const e = ctrl.entry, m = ctrl.meta, loaded = ctrl.loaded, mode = ctrl.curMode;
  const f = loaded && ctrl.sel !== null ? ctrl.curImg.faces[ctrl.sel] : null;

  // ---- keys (off while typing in a field or while a popup is open)
  const space = useRef(false);
  const kbd = useRef({ctrl, setPopup});
  kbd.current = {ctrl, setPopup};
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const c = kbd.current.ctrl;
      if (document.querySelector('dialog[open]')) return;
      if (ev.key === 'Escape') { if (ev.defaultPrevented || document.querySelector('.nc-pop')) return;   /* a dialog that just closed on this Escape has already put focus back on its button: leave it there */ (document.activeElement as HTMLElement | null)?.blur?.(); c.select(null); return; }   // an open name list closes first
      const t = ev.target as HTMLElement | null, a = document.activeElement as HTMLElement | null;
      if (M.shouldIgnoreKey(t?.tagName, t?.isContentEditable) || M.shouldIgnoreKey(a?.tagName, a?.isContentEditable) || !c.ready) return;
      if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && ev.key.toLowerCase() === 'z' && !ev.shiftKey) { c.undoLast(); ev.preventDefault(); return; }
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const k = ev.key, img = c.meta && c.loaded ? c.curImg : null;
      if (k === ' ') { space.current = true; ev.preventDefault(); return; }
      if (k === 'ArrowRight' || k === ']') c.go(1);
      else if (k === 'ArrowLeft' || k === '[') c.go(-1);
      else if (k === 'a') c.setStatus('accepted');
      else if (k === 'r') c.setStatus('rejected');
      else if (k === 'u') c.setStatus('unassessable');
      else if (k === 'x') c.resetSel();
      else if (k === 'n') { c.select(null); c.say(A.draw); }
      else if (k === 's') c.saveNow();
      else if (k === 'd') c.decide('done');
      else if (k === 'o') c.decide('');
      else if (k === 'k') { if (!c.blocked) kbd.current.setPopup('skip'); }
      else if (k === '+' || k === '=') c.zoomBy(1.5);
      else if (k === '-' || k === '_') c.zoomBy(1 / 1.5);
      else if (k === '0') c.zoomReset();
      else if (k === 'h') { c.handMode = !c.handMode; c.say(c.handMode ? A.handOn : 'Hand mode off'); }
      else if (k === 'Tab') { const n = img ? img.faces.length : 0; if (n && !c.blocked) { c.select(c.sel === null ? 0 : (c.sel + (ev.shiftKey ? n - 1 : 1)) % n); } else return; }
      else if (k === 'Delete' || k === 'Backspace') c.deleteSel();
      else if (/^[1-9]$/.test(k)) { const i = parseInt(k, 10) - 1; if (img && i < img.faces.length && !c.blocked) c.select(i); else return; }
      else if (k === 'f') { if (c.sel !== null && !c.blocked) document.querySelector<HTMLInputElement>('.an-panel .nc-field input')?.focus(); else return; }
      else return;
      ev.preventDefault();
    };
    const onUp = (ev: KeyboardEvent) => { if (ev.key === ' ') space.current = false; };
    document.addEventListener('keydown', onKey); document.addEventListener('keyup', onUp);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('keyup', onUp); };
  }, []);

  // ---- loading / error / empty
  if (ctrl.loadError) return <div className="kiosk-center"><p className="kiosk-error" role="alert" id="an-error">{ctrl.loadError}</p><Button label="Back to Home" variant="primary" size="lg" onClick={() => nav('/')} /></div>;
  if (!ctrl.ready) return <p className="kiosk-loading" role="status">Loading…</p>;

  const info = ctrl.saveInfo, prog = AC.plainProgress(ctrl.progress, ctrl.set, mode), progAll = AC.plainProgressAll(ctrl.progress, ctrl.set);
  const img = loaded ? ctrl.curImg : null;
  const startedList = ctrl.startedEntries;
  const decided = img?.decision ?? '';
  const started = !!img && AC.isStarted(decided, img.faces.filter(x => x.source === 'manual' || x.status !== 'pending').length);

  const modeText = mode === 'blind' ? (e?.unlocked ? A.modeBlindFrozen : A.modeBlind) : A.modeAssisted + (e?.blind ? A.modeAssistedBlind : '');

  return (
    <div className="an" data-mode={mode} data-image={e?.id ?? ''} data-ready={loaded ? '1' : '0'}>
      {info.offline && <p className="rv-alert" role="alert" id="offline">{A.offline}</p>}
      {info.paused && <p className="rv-alert" role="alert" id="authwarn">{A.authWarn}</p>}
      {info.failText && (info.failText.startsWith('NOT SAVED')) && (
        <p className="rv-alert" role="alert" id="savefail">{info.failText} <Button label={A.retry} id="b-retry" variant="secondary" size="lg" onClick={() => ctrl.retryFailed()} /></p>
      )}
      <div className="an-modebar" id="modebar" role="status" data-mode={mode}>
        <span className="an-modetext">{modeText}</span>
        <Link className="an-rules" to="/policy" aria-label={A.rulesLabel} title={ctrl.policy.line || ''} onClick={() => rememberPlace(ctrl)}>{A.rules}</Link>
      </div>
      <div className="an-body">
        <div className="an-main">
          <Stage ctrl={ctrl} space={space} />
          {ctrl.loadFailed && e && ctrl.loadFailed === e.id && <p className="an-note" role="alert">{A.loadFailHint}</p>}
          {!e && <p className="an-note" role="status">{A.noMatch}</p>}
          {e && !loaded && !ctrl.loadFailed && <p className="an-note" role="status">{A.loadingImage}</p>}
          {ctrl.readOnly && <p className="an-note" role="status" id="lock-note">{A.frozen}</p>}
        </div>
        <aside className="an-side" aria-label="Boxes and names">
          {e && loaded && img && (
            <>
              <div className="an-chips" role="group" aria-label={A.boxes}>
                <span className="an-chiplabel">{img.faces.length ? A.boxes : A.noBoxes}</span>
                {img.faces.map((x, i) => (
                  <Button key={x.face_id} label={String(i + 1)} aria-label={A.boxLabel(i + 1, x)} aria-pressed={ctrl.sel === i} variant={ctrl.sel === i ? 'primary' : 'secondary'} size="lg"
                    className={'an-chip c' + (i % COLORS.length) + ' ' + x.status} onClick={() => ctrl.select(ctrl.sel === i ? null : i)} data-i={i} />
                ))}
              </div>
              {M.pendingCount(img) > 0 && <p className="kiosk-soft" id="pending">{A.pending(M.pendingCount(img))}</p>}
              {!f && <p className="kiosk-soft an-hint">{A.draw}</p>}
              {f && <FacePanel key={f.face_id + '|' + mode} ctrl={ctrl} face={f} index={ctrl.sel!} names={names} onTyped={() => setTypedOpen(true)} typedOpen={typedOpen} setTypedOpen={setTypedOpen} typedName={typedName} setTypedName={setTypedName} />}
              {ctrl.canUnlock && (
                <div className="an-unlock" id="unlock-area">
                  <p><b>{A.unlockTitle}</b> {A.unlockText}</p>
                  <Button label={A.unlock} id="b-unlock" variant="primary" size="lg" onClick={() => setConfirmUnlock(true)} />
                </div>
              )}
              {e.blind && e.unlocked && (
                <Button label={mode === 'blind' ? A.toSecond : A.toFirst} id="b-pass" variant="secondary" size="lg" onClick={() => ctrl.togglePass()} />
              )}
            </>
          )}
        </aside>
      </div>

      {e && loaded && img && (
        <div className="an-actions" role="group" aria-label="Finish this image">
          <Button label={A.done} id="b-done" variant={decided === 'skip' ? 'secondary' : 'primary'} aria-pressed={decided === 'done'} size="lg" isDisabled={ctrl.blocked} onClick={() => ctrl.decide('done')} />
          <Button label={A.noFaces} id="b-nofaces" variant={decided === 'skip' && img.skip_reason === 'no-faces-visible' ? 'primary' : 'secondary'} size="lg" isDisabled={ctrl.blocked} onClick={() => ctrl.decide('skip', 'no-faces-visible')} />
          {decided === 'skip'
            ? <Button label={A.changeReason} id="b-skip" variant="secondary" size="lg" isDisabled={ctrl.blocked} onClick={() => setPopup('skip')} />
            : <Button label={A.skip} aria-label={A.skipAria} id="b-skip" variant="secondary" size="lg" isDisabled={ctrl.blocked} onClick={() => setPopup('skip')} />}
          {decided && <Button label={A.reopen} id="b-reopen" variant="secondary" size="lg" isDisabled={ctrl.blocked} onClick={() => ctrl.decide('')} />}
        </div>
      )}

      <div className="rv-bar an-bar">
        <div className="rv-bar-l">
          <Button label={A.prevImage} id="prev" variant="secondary" size="lg" isDisabled={!ctrl.order.length} onClick={() => ctrl.go(-1)} />
          <Button label={A.nextImage} id="next" variant="secondary" size="lg" isDisabled={!ctrl.order.length} onClick={() => ctrl.go(1)} />
          <Button label={A.more} id="btn-more" variant="secondary" size="lg" aria-haspopup="dialog" onClick={() => setPopup('more')} />
          {e && loaded && <Button label={A.undo} id="b-undo" variant="secondary" size="lg" isDisabled={ctrl.blocked} onClick={() => ctrl.undoLast()} />}
        </div>
        <div className="rv-bar-m an-barinfo">
          {e && loaded && img && (
            <span className={'an-decision ' + decided + (started ? ' started' : '')} id="decision" role="status">
              {decided === 'done' ? A.decisionDone : decided === 'skip' ? A.decisionSkip + (img.skip_reason ? ': ' + (A.skipReasons.find(r => r[0] === img.skip_reason)?.[1] ?? img.skip_reason) : '') : A.decisionNone}{started ? A.decisionStarted : ''}
            </span>
          )}
          <span id="pos">{e ? A.imageOf(ctrl.cur + 1, ctrl.order.length) : ''}</span>
          <span id="progress" className="an-progress">{prog}</span>
          <span className={'rv-save ' + info.cls} id="savebox" role="status" aria-live="polite">{info.text}</span>
        </div>
      </div>

      {ctrl.toast && <ToastLine key={ctrl.toast.n} text={ctrl.toast.text} ms={ctrl.toast.ms} />}

      <Dialog isOpen={popup === 'more'} onOpenChange={o => { if (!o) setPopup(null); }} width={520}>
        <DialogHeader title={A.more} onOpenChange={o => { if (!o) setPopup(null); }} />
        <div className="kiosk-dialog an-more">
          <Button label={A.saveNow + ' (S)'} id="b-save" variant="secondary" size="lg" onClick={() => { ctrl.saveNow(); setPopup(null); }} />
          <Button label={A.shortcuts} id="btn-keys" variant="secondary" size="lg" onClick={() => { setPopup(null); overlays.openShortcuts(); }} />
          <p className="kiosk-label">{A.filterTitle}</p>
          <div className="an-choices" role="group" aria-label={A.filterTitle}>
            {A.filters.map(([v, l]) => <Button key={v} label={l} data-filter={v} variant={ctrl.filter === v ? 'primary' : 'secondary'} aria-pressed={ctrl.filter === v} size="lg" onClick={() => { ctrl.setFilter(v); setPopup(null); }} />)}
          </div>
          {ctrl.sets.length > 1 && (
            <>
              <p className="kiosk-label">{A.setTitle}</p>
              <div className="an-choices" role="group" aria-label={A.setTitle}>
                {ctrl.sets.map(s => <Button key={s.name} label={(A.sets[s.name] ?? s.name) + ' (' + s.total + ')'} data-set={s.name} variant={ctrl.set === s.name ? 'primary' : 'secondary'} aria-pressed={ctrl.set === s.name} size="lg"
                  onClick={() => { ctrl.flushDirty(); setPopup(null); nav('/annotate?set=' + s.name); }} />)}
              </div>
            </>
          )}
          {ctrl.set === 'groups' && <p className="kiosk-soft">{A.groupsNote}</p>}
          {startedList.length > 0 && (
            <>
              <p className="kiosk-label" id="started-title">{A.started(startedList.length)}</p>
              <div className="an-choices" id="started-list">
                {startedList.slice(0, 40).map(x => <Button key={x.id} label={A.startedBtn(x.id, ctrl.facesOf(x.id, ctrl.activeMode(x)))} variant="secondary" size="lg" onClick={() => { ctrl.flushDirty(); ctrl.gotoId(x.id); setPopup(null); }} />)}
              </div>
            </>
          )}
          <p className="kiosk-soft">{progAll}</p>
          {ctrl.policy.line && <p className="kiosk-soft" id="policy-line">{A.rulesLine(ctrl.policy.line, ctrl.policy.sha256)}</p>}
        </div>
      </Dialog>

      <Dialog isOpen={popup === 'skip'} onOpenChange={o => { if (!o) setPopup(null); }} width={440}>
        <DialogHeader title={A.skipTitle} onOpenChange={o => { if (!o) setPopup(null); }} />
        <div className="kiosk-dialog" id="skip-pop">
          {A.skipReasons.map(([v, l]) => (
            <Button key={v} label={l} data-reason={v} variant={decided === 'skip' && img?.skip_reason === v ? 'primary' : 'secondary'} size="lg"
              onClick={() => { setPopup(null); if (decided === 'skip') ctrl.setSkipReason(v); else ctrl.decide('skip', v); }} />
          ))}
          <Button label={A.cancel} variant="secondary" size="lg" onClick={() => setPopup(null)} />
        </div>
      </Dialog>

      <AlertDialog isOpen={confirmUnlock} onOpenChange={setConfirmUnlock} title={A.unlock + '?'} description={A.unlockAsk} actionLabel={A.unlockYes} actionVariant="primary"
        onAction={() => { setConfirmUnlock(false); void ctrl.unlock(); }} />

      <Dialog isOpen={!!ctrl.conflict} onOpenChange={() => { /* a choice is required */ }} width={560}>
        <DialogHeader title={A.conflictTitle} />
        <div className="kiosk-dialog" id="conflict" role="alertdialog">
          <p>{A.conflictText}</p>
          {ctrl.conflict && <>
            <p><b>{A.theirs}</b> {ctrl.conflict.theirs ? '(' + ctrl.conflict.theirs.updated_at + ')' : ''}<br /><span id="conflict-theirs">{AC.describe(ctrl.conflict.theirs).text}</span></p>
            <p><b>{A.mine}</b><br /><span id="conflict-mine">{img ? AC.describeLocal(img).text : ''}</span></p>
          </>}
          <Button label={A.useTheirs} id="conflict-theirs-btn" variant="secondary" size="lg" onClick={() => ctrl.resolveConflict(true)} />
          <Button label={A.useMine} id="conflict-mine-btn" variant="primary" size="lg" onClick={() => ctrl.resolveConflict(false)} />
        </div>
      </Dialog>
    </div>
  );
}

function ToastLine({text, ms}: {text: string; ms: number}) {
  const [on, setOn] = useState(true);
  useEffect(() => { const t = setTimeout(() => setOn(false), ms); return () => clearTimeout(t); }, [ms]);
  return on ? <div className="rv-toast an-toast" id="toast" role="status" aria-live="polite"><span>{text}</span></div> : null;
}

// ------------------------------------------------------------------ the picture and its boxes

function Stage({ctrl, space}: {ctrl: AnnotateController; space: {current: boolean}}) {
  const box = useRef<HTMLDivElement>(null);
  const pointers = useRef(new Map<number, M.Pt>());
  const pinch = useRef<{d: number; mid: M.Pt} | null>(null);
  const ignore = useRef(false);
  const [cursor, setCursor] = useState('crosshair');
  const m = ctrl.meta, e = ctrl.entry;

  const size = useCallback(() => { const el = box.current; if (el) ctrl.setSize(el.clientWidth, el.clientHeight); }, [ctrl]);
  useEffect(() => {
    size();
    let raf = 0;
    const later = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(size); };   // measure after the browser has laid out (no ResizeObserver loop)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(later) : null;
    if (box.current) ro?.observe(box.current);
    window.addEventListener('resize', later);
    return () => { cancelAnimationFrame(raf); ro?.disconnect(); window.removeEventListener('resize', later); };
  }, [size]);
  useEffect(() => {   // the wheel must be non-passive so the page itself never zooms or scrolls
    const el = box.current;
    if (!el) return;
    const onWheel = (ev: WheelEvent) => {
      if (!ctrl.meta) return;
      ev.preventDefault();
      const dy = ev.deltaMode === 1 ? ev.deltaY * 16 : ev.deltaY, r = el.getBoundingClientRect();
      ctrl.zoomBy(Math.exp(-dy * (ev.ctrlKey ? 0.01 : 0.0015)), {x: ev.clientX - r.left, y: ev.clientY - r.top});
    };
    el.addEventListener('wheel', onWheel, {passive: false});
    return () => el.removeEventListener('wheel', onWheel);
  }, [ctrl]);

  const local = (ev: {clientX: number; clientY: number}): M.Pt => { const r = box.current!.getBoundingClientRect(); return {x: ev.clientX - r.left, y: ev.clientY - r.top}; };
  const dist = () => { const [a, b] = [...pointers.current.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const mid = () => { const [a, b] = [...pointers.current.values()]; return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2}; };
  const touchKind = (ev: React.PointerEvent) => { ctrl.touchOpts = ev.pointerType === 'mouse' ? undefined : M.TOUCH; };

  const loaded = ctrl.loaded && !!m && !!e;
  let content: ReactNode = null;
  if (loaded && m && e) {
    const vp = ctrl.params(), s = vp.s, pan = vp.pan, img = ctrl.curImg, d = ctrl.drag;
    const t = ctrl.touchOpts, hOut = t ? t.out : M.HANDLE_OUT, radius = t ? 12 : 5;
    content = (
      <>
        <img id="pic" key={e.id} src={mediaUrl('display', e.id)} alt={A.title + ': ' + e.id} draggable={false} data-id={e.id}
          style={{width: m.dw + 'px', height: m.dh + 'px', transform: 'translate(' + pan.x + 'px,' + pan.y + 'px) scale(' + (s * m.w / m.dw) + ',' + (s * m.h / m.dh) + ')'}} />
        <svg id="overlay" width={ctrl.cw} height={ctrl.ch} aria-hidden="true" focusable="false">
          {img.faces.map((f, i) => {
            const b = M.toScreen(f, s, pan), c = col(i), sel = i === ctrl.sel;
            const sc = f.model_face_id ? m.faces.filter(x => x.id === f.model_face_id)[0]?.score ?? null : null;
            const label = (i + 1) + (sc !== null && sc !== undefined ? ' ' + sc.toFixed(2) : f.source === 'manual' ? ' mine' : '') + (f.source === 'model' && M.isEdited(f, m) ? ' (edited)' : '') + (f.status === 'accepted' ? ' ✓' : f.status === 'rejected' ? ' ✗' : f.status === 'unassessable' ? ' ?' : '');
            const ty = b.y > 22 ? b.y - 5 : b.y + b.h + 17, op = f.status === 'rejected' ? 0.45 : 1;
            return (
              <g key={f.face_id} data-i={i} data-sel={sel ? '1' : '0'}>
                <rect x={b.x} y={b.y} width={b.w} height={b.h} fill={c} fillOpacity={sel ? 0.18 : 0.04} stroke={c} strokeWidth={sel ? 4 : 2.5} strokeDasharray={f.status === 'rejected' ? '6,4' : f.status === 'unassessable' ? '2,3' : undefined} opacity={op} />
                <rect x={b.x} y={ty - 15} width={label.length * 9 + 8} height={20} fill={c} opacity={op} rx={4} />
                <text x={b.x + 4} y={ty} fill="#fff" fontSize={14} fontFamily="monospace" fontWeight={700}>{label}</text>
                {(sel || (i === ctrl.hoverI && M.isSmall(b, t?.smallPx))) && M.handlePositions(b, {smallPx: t?.smallPx, out: hOut}).map(h => (
                  <circle key={h.name} cx={h.x} cy={h.y} r={radius} fill="#fff" stroke={c} strokeWidth={3} data-handle={h.name} opacity={sel ? 1 : 0.6} />
                ))}
              </g>
            );
          })}
          {d && d.kind === 'new' && d.box && (() => { const nb = M.toScreen(d.box, s, pan); return <rect x={nb.x} y={nb.y} width={nb.w} height={nb.h} fill="none" stroke="#000" strokeDasharray="4,3" strokeWidth={2} />; })()}
        </svg>
      </>
    );
  }

  return (
    <div className="an-stagebox">
      <div ref={box} id="stage" className={'an-stage' + (ctrl.handMode ? ' hand' : '')} data-zoom={ctrl.zoom.toFixed(2)} role="group" aria-label="The photograph. Press and drag to draw a box. Pinch to zoom." style={{cursor}}
        onContextMenu={ev => ev.preventDefault()}
        onPointerDown={ev => {
          if ((ev.target as HTMLElement).closest('.an-zctl')) return;
          touchKind(ev);
          pointers.current.set(ev.pointerId, local(ev));
          try { box.current!.setPointerCapture(ev.pointerId); } catch { /* not capturable */ }
          if (pointers.current.size === 2) { ctrl.cancelDrag(); ignore.current = true; pinch.current = {d: dist(), mid: mid()}; return; }
          if (pointers.current.size > 2 || ignore.current) return;
          if (ctrl.pointerDown(local(ev), {pan: ev.button === 1 || space.current || ev.shiftKey})) ev.preventDefault();
        }}
        onPointerMove={ev => {
          const p = local(ev);
          if (pointers.current.has(ev.pointerId)) pointers.current.set(ev.pointerId, p);
          if (pointers.current.size >= 2 && pinch.current) {
            const d = dist(), mm = mid(), prev = pinch.current;
            if (prev.d > 0 && d > 0) ctrl.zoomBy(d / prev.d, mm);
            ctrl.panScreen(mm.x - prev.mid.x, mm.y - prev.mid.y);
            pinch.current = {d, mid: mm};
            return;
          }
          if (ignore.current) return;
          if (ctrl.drag) { ctrl.pointerMove(p); return; }
          if (ev.pointerType === 'mouse') setCursor(ctrl.hover(p));
        }}
        onPointerUp={ev => { pointers.current.delete(ev.pointerId); if (pointers.current.size < 2) pinch.current = null; if (!pointers.current.size) { ignore.current = false; ctrl.pointerUp(); } }}
        onPointerCancel={ev => { pointers.current.delete(ev.pointerId); pinch.current = null; if (!pointers.current.size) { ignore.current = false; ctrl.cancelDrag(); } }}
      >
        {content}
        {!loaded && <div className="an-stage-wait" aria-hidden="true" />}
      </div>
      <div className="an-zctl" role="group" aria-label="Zoom and move">
        <IconButton label={A.zoomIn} id="b-zin" icon={<IconPlus />} variant="secondary" size="lg" onClick={() => ctrl.zoomBy(1.5)} />
        <IconButton label={A.zoomOut} id="b-zout" icon={<IconMinus />} variant="secondary" size="lg" onClick={() => ctrl.zoomBy(1 / 1.5)} />
        <IconButton label={A.fit} id="b-zreset" icon={<IconFit />} variant="secondary" size="lg" onClick={() => ctrl.zoomReset()} />
        <IconButton label={A.hand} id="b-hand" icon={<IconHand />} variant={ctrl.handMode ? 'primary' : 'secondary'} aria-pressed={ctrl.handMode} size="lg" onClick={() => { ctrl.handMode = !ctrl.handMode; ctrl.say(ctrl.handMode ? A.handOn : 'Drawing boxes again.'); }} />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ the selected box: answer, name, certainty, evidence, suggestions

function FacePanel({ctrl, face: f, index, names, onTyped, typedOpen, setTypedOpen, typedName, setTypedName}: {
  ctrl: AnnotateController; face: M.Face; index: number; names: KnownName[] | null; onTyped(): void; typedOpen: boolean; setTypedOpen(v: boolean): void; typedName: string; setTypedName(v: string): void;
}) {
  const ro = ctrl.blocked, mode = ctrl.curMode, m = ctrl.meta!;
  const entry = ctrl.suggestFor(f);
  const sg = f.sg || null;
  // computer-suggested names exist only in the second pass (the first pass has none: the controller gives no entry then)
  const suggestions = useMemo(() => (entry && entry.candidates ? entry.candidates.map(c => c.name) : []), [entry]);
  const [name, setName] = useState(f.person_name);
  const [evid, setEvid] = useState(f.evidence);
  useEffect(() => { setName(f.person_name); }, [f.person_name]);
  useEffect(() => { setEvid(f.evidence); }, [f.evidence]);
  const edited = f.source === 'model' && M.isEdited(f, m) === 1;
  const push = (w: 'name' | 'cert' | 'evid', v: Partial<{name: string; cert: string; evid: string}>) => ctrl.fieldEdit(w, {name: v.name ?? f.person_name, cert: v.cert ?? f.certainty, evid: v.evid ?? f.evidence});
  const cap = entry && AC.hasCaption(entry) ? entry : null;
  const note = cap ? AC.captionNote(cap) : null;

  const typedOk = () => { const v = typedName.trim().replace(/\s+/g, ' '); if (v) { ctrl.answer({type: 'typed', name: v}); setTypedName(''); setTypedOpen(false); } };

  return (
    <div className="an-panel" id="panel" data-face={f.face_id} data-source={f.source}>
      <h3 className="an-ptitle" id="f-title">{A.box(index + 1)} <span className="kiosk-soft" id="f-status">{f.source === 'manual' ? 'drawn by you' : 'computer box'}, {A.statusWords[f.status]}</span></h3>
      {f.source === 'model' && (
        <div className="an-statusrow" role="group" aria-label="Your answer for this box">
          {([['accepted', A.accept, 'a'], ['rejected', A.reject, 'r'], ['unassessable', A.cantTell, 'u']] as const).map(([v, l]) => (
            <Button key={v} label={l} id={'b-' + v} variant={f.status === v ? 'primary' : 'secondary'} aria-pressed={f.status === v} size="lg" isDisabled={ro} onClick={() => ctrl.setStatus(v)} />
          ))}
        </div>
      )}
      {f.source === 'manual' && !ro && <Button label={ctrl.deleteArmed ? A.deleteAgain : A.deleteBox} id="f-del" variant="secondary" size="lg" onClick={() => ctrl.deleteSel()} />}
      {edited && !ro && <Button label={A.resetBox} id="f-reset" variant="secondary" size="lg" onClick={() => ctrl.resetSel()} />}

      {cap && note && (
        <div className="an-cap" id="cap" data-kind={note.kind}>
          <p className="kiosk-label">{A.caption}</p>
          <a id="cap-open" href={cap.caption.url} target="_blank" rel="noopener" aria-label={A.captionOpen}><img id="cap-img" src={cap.caption.url} alt={A.captionAlt} decoding="async" /></a>
          <p className="kiosk-soft" id="cap-note">{note.text}</p>
        </div>
      )}

      {entry && AC.hasSuggestions(entry) && mode === 'assisted' && (
        <div className="an-sug" id="sug">
          <p className="kiosk-label">{A.looksLike}</p>
          {entry.candidates.map(c => {
            const chosen = !!sg && sg.action === 'accepted' && sg.accepted_source === 'looks_like' && sg.accepted_key === c.key;
            return (
              <div className="an-sugrow sugrow" key={c.key} data-key={c.key}>
                <Thumb kind="crop" id={c.crop} alt={A.refAlt(c.name)} width={96} height={96} className="an-sugcrop" fit="cover" />
                <Button label={A.yes(c.name)} className={'sug-yes' + (chosen ? ' chosen' : '')} variant={chosen ? 'primary' : 'secondary'} aria-pressed={chosen} size="lg" isDisabled={ro} onClick={() => ctrl.answer({type: 'candidate', key: c.key})} />
              </div>
            );
          })}
          {entry.filename && (
            <div className="an-sugrow sugrow"><span className="an-src">{A.fromFile(entry.filename.name)}</span>
              <Button label={A.yesThem} className="sug-file" variant={sg && sg.action === 'accepted' && sg.accepted_source === 'filename' ? 'primary' : 'secondary'} size="lg" isDisabled={ro} onClick={() => ctrl.answer({type: 'filename'})} /></div>
          )}
          {entry.caption_name && (
            <div className="an-sugrow sugrow"><span className="an-src">{A.fromCaption(entry.caption_name)}</span><span className="kiosk-soft">{A.captionWarn}</span>
              <Button label={A.yesThem} className="sug-caption" variant={sg && sg.action === 'accepted' && sg.accepted_source === 'caption' ? 'primary' : 'secondary'} size="lg" isDisabled={ro} onClick={() => ctrl.answer({type: 'caption'})} /></div>
          )}
          <div className="an-sugactions">
            <Button label={A.notThem} id="sug-not" variant={sg?.action === 'rejected_all' ? 'primary' : 'secondary'} size="lg" isDisabled={ro} onClick={() => ctrl.answer({type: 'notthem'})} />
            <Button label={A.someoneElse} id="sug-else" variant={sg?.action === 'typed' || typedOpen ? 'primary' : 'secondary'} size="lg" isDisabled={ro} onClick={() => setTypedOpen(true)} />
            <Button label={A.skipFace} id="sug-skip" variant={sg?.action === 'skipped' ? 'primary' : 'secondary'} size="lg" isDisabled={ro} onClick={() => ctrl.answer({type: 'skip'})} />
          </div>
          {typedOpen && (
            <div className="an-typed" id="sug-typed-row">
              {/* the plain list only: this is "someone else", so no computer suggestion is offered again */}
              <NameCombobox label={A.someoneName} value={typedName} onChange={setTypedName} names={names} isDisabled={ro} />
              <Button label={A.useName} id="sug-typed-ok" variant="primary" size="lg" isDisabled={ro || !typedName.trim()} onClick={typedOk} />
            </div>
          )}
          <p className="kiosk-soft" id="sug-answer">{AC.describeAnswer(entry, sg)}</p>
        </div>
      )}

      <div id="f-name-wrap" onBlur={() => ctrl.fieldBlur()}>
        <NameCombobox label={A.name} value={name} names={names} suggestions={suggestions} isDisabled={ro} description={A.nameNote}
          onChange={v => { setName(v); push('name', {name: v}); }} />
      </div>
      <p className="kiosk-label">{A.certainty}</p>
      <div className="an-certs" role="group" aria-label={A.certainty}>
        {A.certainties.map(([v, l]) => <Button key={v} label={l} data-cert={v} variant={f.certainty === v ? 'primary' : 'secondary'} aria-pressed={f.certainty === v} size="lg" isDisabled={ro}
          onClick={() => { push('cert', {cert: f.certainty === v ? '' : v}); ctrl.fieldBlur(); }} />)}
      </div>
      <div onBlur={() => ctrl.fieldBlur()}>
        <TextArea label={A.evidence} id="f-evid" rows={3} value={evid} isDisabled={ro} onChange={v => { setEvid(v); push('evid', {evid: v}); }} />
      </div>
    </div>
  );
}
