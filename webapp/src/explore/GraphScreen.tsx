import {useCallback, useEffect, useMemo, useReducer, useRef, useState} from 'react';
import {useNavigate, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {useAuth} from '../auth/AuthContext';
import {useOverlays} from '../layout/Overlays';
import {IconClose} from '../layout/icons';
import {Check, Pick, Range} from '../layout/fields';
import * as X from '../logic/explore';
import type {GraphData, GraphEdge, GraphNode} from '../logic/explore';
import * as G from '../logic/graph';
import {mediaUrl} from '../media/Thumb';
import {S} from '../strings';
import {EdgePopup, Preview, type PopOpts, type Spec} from './Popups';

const E = S.explore, M = S.map;
const idOfThumb = (n: GraphNode) => (n.thumb ? n.thumb.replace('/media/thumb/', '') : n.id);
const clipOf = (n: GraphNode) => (n.center ? 'clip-c' : n.kind === 'album' ? 'clip-a' : n.kind === 'person' ? 'clip-g' : 'clip-n');

/** Close the legend and put focus back on its Legend button. */
function closeLegend(d: HTMLDetailsElement | null) { if (!d) return; d.open = false; (d.querySelector('summary') as HTMLElement | null)?.focus(); }

/** The look-alike map: photographs (or names and albums) as round pictures, lines for "looks alike". Drawn as SVG, touch pan and pinch zoom. Every line is a suggestion. */
export function GraphScreen() {
  const {api} = useAuth();
  const nav = useNavigate();
  const overlays = useOverlays();
  const [sp, setSp] = useSearchParams();
  const state = useMemo(() => X.parseGraph(sp.toString()), [sp]);
  const [data, setData] = useState<GraphData | null>(null);
  const [err, setErr] = useState('');
  const [note, setNote] = useState('');
  const [albums, setAlbums] = useState<{name: string; count: number}[]>([]);
  const [view, setViewState] = useState<G.V>(G.view0());
  const viewRef = useRef(view);
  const lay = useRef<G.Layout | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const fitNext = useRef(true);
  const anim = useRef(0);
  const token = useRef(0);
  const [, force] = useReducer((x: number) => x + 1, 0);
  const [hl, setHl] = useState<string | null>(null);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [edge, setEdge] = useState<GraphEdge | null>(null);
  const [opts, setOpts] = useState(false);
  const [draft, setDraft] = useState(state);

  const setView = useCallback((v: G.V) => { viewRef.current = v; setViewState(v); }, []);
  const size = () => ({w: svgRef.current?.clientWidth || 1, h: svgRef.current?.clientHeight || 1});
  const nodeInfo = useMemo(() => { const o: Record<string, GraphNode> = {}; (data?.nodes ?? []).forEach(n => { o[n.id] = n; }); return o; }, [data]);
  const labelOf = (id: string) => nodeInfo[id]?.label || E.noName;
  const here = '/graph' + (sp.toString() ? '?' + sp.toString() : '');

  const setCentre = useCallback((id: string) => {
    fitNext.current = true; lay.current = null;
    setSp(new URLSearchParams(X.graphHref(id, {...state, center: id}).split('?')[1] ?? ''));
  }, [setSp, state]);
  const patch = (p: Partial<X.GraphState>) => { fitNext.current = true; setSp(new URLSearchParams(X.graphHref(p.center ?? state.center, {...state, ...p}).split('?')[1] ?? ''), {replace: true}); };

  const doFit = useCallback(() => {
    if (!lay.current) return;
    const z = size();
    setView(G.fit(G.bounds(lay.current), z.w, z.h, 28));
  }, [setView]);

  useEffect(() => { api.get<{albums?: {name: string; count: number}[]}>('/api/browse', {limit: 1}).then(j => setAlbums(j.albums ?? []), () => { /* the filter just has no albums */ }); }, [api]);

  useEffect(() => {
    const my = ++token.current;
    setErr('');
    api.get<GraphData>('/api/graph', X.graphQuery(state)).then(j => {
      if (my !== token.current) return;
      const prev = lay.current ? G.positions(lay.current) : {};
      lay.current = G.setRadii(G.init(j.nodes, j.edges, {prev}), j.nodes);
      G.run(lay.current, 450);               // settled before the first picture: the same graph always looks the same
      setData(j); setNote('');
      if (fitNext.current || !viewRef.current) { fitNext.current = false; requestAnimationFrame(doFit); }
    }, e => {
      if (my !== token.current) return;
      if ((e as {status?: number}).status === 404 && state.center) { fitNext.current = true; lay.current = null; setNote(M.gone); setSp(new URLSearchParams(X.graphHref('', {...state, center: ''}).split('?')[1] ?? ''), {replace: true}); return; }
      setErr(e instanceof Error ? e.message : 'unknown error');
    });
  }, [api, state, doFit, setSp]);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { const r = () => doFit(); window.addEventListener('resize', r); return () => window.removeEventListener('resize', r); }, [doFit]);
  useEffect(() => () => { if (anim.current) cancelAnimationFrame(anim.current); }, []);
  useEffect(() => {
    overlays.setShortcuts(() => [
      {h: 'The map', rows: [['Tab', 'Move between the pictures'], ['Enter', 'Look at the picture'], ['Shift + Enter', 'Centre the map on it'], ['Arrow keys', 'Move the map'], ['+ / -', 'Zoom in or out'], ['0 or F', 'Fit everything in the window']]},
      {h: 'With a finger or the mouse', rows: [['Tap a picture', 'Look at it'], ['Double tap a picture', 'Centre the map on it'], ['Tap a line', 'See both ends and what reviewers said'], ['Drag a picture', 'Move it'], ['Drag the background', 'Move the map'], ['Pinch / scroll', 'Zoom']]},
    ]);
    return () => overlays.setShortcuts(null);
  }, [overlays]);

  function animate() {
    if (anim.current) return;
    const frame = () => {
      if (!lay.current) { anim.current = 0; return; }
      G.run(lay.current, 3); force();
      anim.current = !G.settled(lay.current) ? requestAnimationFrame(frame) : 0;
    };
    anim.current = requestAnimationFrame(frame);
  }
  const zoomBy = (f: number, sx?: number, sy?: number) => { const z = size(); setView(G.zoomAt(viewRef.current, viewRef.current.k * f, sx ?? z.w / 2, sy ?? z.h / 2)); };

  // ---- pointer handling: pan, pinch, drag a node, tap, double tap ----
  const pointers = useRef(new Map<number, {x: number; y: number}>());
  const down = useRef<{x: number; y: number; start: {x: number; y: number}; node: string | null; edge: {a: string; b: string} | null; moved: boolean; off?: {x: number; y: number}} | null>(null);
  const pinch0 = useRef(0);
  const lastTap = useRef<{id: string; t: number} | null>(null);
  const tapTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const local = (ev: {clientX: number; clientY: number}) => { const r = svgRef.current!.getBoundingClientRect(); return {x: ev.clientX - r.left, y: ev.clientY - r.top}; };
  const dist = () => { const [a, b] = [...pointers.current.values()]; return Math.hypot(a.x - b.x, a.y - b.y) || 1; };
  const mid = () => { const [a, b] = [...pointers.current.values()]; return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2}; };
  const openNode = (id: string) => {
    const n = nodeInfo[id];
    if (!n) return;
    setSpec(n.kind === 'photo' ? {kind: 'photo', id: n.id, name: n.named ? n.label : '', file: n.file, album: n.album} : {kind: 'group', id: n.id, groupKind: n.kind, label: n.label, count: n.count ?? 0, albums: n.albums});
  };
  function tapNode(id: string) {
    const now = Date.now();
    if (lastTap.current && lastTap.current.id === id && now - lastTap.current.t < 380) { if (tapTimer.current) clearTimeout(tapTimer.current); lastTap.current = null; setCentre(id); return; }
    lastTap.current = {id, t: now};
    if (tapTimer.current) clearTimeout(tapTimer.current);
    tapTimer.current = setTimeout(() => { lastTap.current = null; openNode(id); }, 390);   // waits a moment so a double tap does not open and close a popup
  }
  const closest = (t: EventTarget | null, sel: string) => (t instanceof Element ? t.closest(sel) : null);

  useEffect(() => {   // wheel needs a non-passive listener
    const s = svgRef.current;
    if (!s) return;
    const w = (ev: WheelEvent) => { ev.preventDefault(); const p = local(ev); setView(G.zoomAt(viewRef.current, viewRef.current.k * G.wheelFactor(ev.deltaY), p.x, p.y)); };
    s.addEventListener('wheel', w, {passive: false});
    return () => s.removeEventListener('wheel', w);
  }, [setView, data]);

  const onDown = (ev: React.PointerEvent<SVGSVGElement>) => {
    if (ev.button > 0 || !lay.current) return;
    const p = local(ev);
    pointers.current.set(ev.pointerId, p);
    if (pointers.current.size === 2) { down.current = null; pinch0.current = dist(); return; }
    const nodeEl = closest(ev.target, '.gnode'), edgeEl = closest(ev.target, '.gedgeg');
    const node = nodeEl ? nodeEl.getAttribute('data-id') : null;
    down.current = {x: p.x, y: p.y, start: p, node, edge: edgeEl ? {a: edgeEl.getAttribute('data-a')!, b: edgeEl.getAttribute('data-b')!} : null, moved: false};
    if (node && lay.current.pos[node]) { const w = G.toWorld(viewRef.current, p.x, p.y), q = lay.current.pos[node]; down.current.off = {x: q.x - w.x, y: q.y - w.y}; }
    try { ev.currentTarget.setPointerCapture(ev.pointerId); } catch { /* not capturable */ }
  };
  const onMove = (ev: React.PointerEvent<SVGSVGElement>) => {
    if (!pointers.current.has(ev.pointerId) || !lay.current) return;
    const p = local(ev);
    pointers.current.set(ev.pointerId, p);
    if (pointers.current.size >= 2 && pinch0.current > 0) {
      const d = dist(), m = mid();
      setView(G.zoomAt(viewRef.current, viewRef.current.k * d / pinch0.current, m.x, m.y));
      pinch0.current = d; if (down.current) down.current.moved = true;
      return;
    }
    const dn = down.current;
    if (!dn) return;
    if (!dn.moved && Math.hypot(p.x - dn.start.x, p.y - dn.start.y) > 6) dn.moved = true;
    if (!dn.moved) return;
    if (dn.node && dn.off) {            // dragging a picture: it stays where it is put, the others settle around it
      const w = G.toWorld(viewRef.current, p.x, p.y), q = lay.current.pos[dn.node];
      q.x = w.x + dn.off.x; q.y = w.y + dn.off.y; q.vx = q.vy = 0; q.fixed = true;
      G.reheat(lay.current, 0.35); animate();
    } else { setView(G.panBy(viewRef.current, p.x - dn.x, p.y - dn.y)); dn.x = p.x; dn.y = p.y; }
  };
  const onUp = (ev: React.PointerEvent<SVGSVGElement>) => {
    const was = down.current;
    pointers.current.delete(ev.pointerId);
    if (pointers.current.size < 2) pinch0.current = 0;
    if (pointers.current.size) return;
    down.current = null;
    if (!was || was.moved) return;
    if (was.node) tapNode(was.node);
    else if (was.edge) { const e = data?.edges.find(x => x.a === was.edge!.a && x.b === was.edge!.b); if (e) setEdge(e); }
  };
  const onKey = (ev: React.KeyboardEvent<SVGSVGElement>) => {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const k = ev.key, v = viewRef.current;
    if (k === 'ArrowLeft') setView(G.panBy(v, 60, 0)); else if (k === 'ArrowRight') setView(G.panBy(v, -60, 0));
    else if (k === 'ArrowUp') setView(G.panBy(v, 0, 60)); else if (k === 'ArrowDown') setView(G.panBy(v, 0, -60));
    else if (k === '+' || k === '=') zoomBy(1.25); else if (k === '-' || k === '_') zoomBy(1 / 1.25);
    else if (k === '0' || k === 'f' || k === 'F') doFit(); else return;
    ev.preventDefault();
  };

  const popOpts: PopOpts = {back: here, hasSimilar: !data || data.available !== false, onCentre: id => setCentre(id)};
  const L = lay.current;
  const nb = hl && data ? G.neighbours(data.edges, hl) : null;
  const labels = !!data && (data.nodes.length <= 30 || view.k >= 1.4);
  const empty = !!data && !data.edges.length;
  const centreLabel = !state.center ? M.overview : nodeInfo[state.center]?.label ?? state.center.replace(/^[pa]:/, '');
  const trunc = X.truncationText(data);

  return (
    <div className="gm" id="graph">
      <div className="ex-bar">
        <span className="kiosk-soft" style={{margin: 0}}>{M.centredOn} <b id="gcentre-label">{centreLabel}</b></span>
        {state.center && <Button label={M.overview} id="btn-overview" variant="secondary" size="lg" onClick={() => setCentre('')} />}
        <Button label={M.options} id="btn-options" variant="secondary" size="lg" aria-haspopup="dialog" onClick={() => { setDraft(state); setOpts(true); }} />
      </div>
      <div className="gm-lines">
        <p className="ex-note" id="gline">{E.mapLine}</p>
        {(note || trunc || empty) && <p className="ex-note gm-note" id="gmsg" role="status">{note || trunc || X.emptyGraphText(data)}</p>}
      </div>
      <div className="gm-stage" id="gstage">
        {err ? <p className="kiosk-error" role="alert" style={{padding: '1rem'}}>{M.loadFail(err)}</p> : (
          <svg ref={svgRef} id="gsvg" className={'gsvg' + (labels ? ' labels' : '') + (hl ? ' hl' : '')} role="group" aria-label={M.aria} tabIndex={0} data-zoom={view.k.toFixed(2)}
            onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={ev => { pointers.current.delete(ev.pointerId); down.current = null; pinch0.current = 0; }} onKeyDown={onKey}>
            <defs>
              <clipPath id="clip-n"><circle r={G.R_NODE} /></clipPath><clipPath id="clip-c"><circle r={G.R_CENTER} /></clipPath><clipPath id="clip-g"><circle r={G.R_GROUP} /></clipPath>
              <clipPath id="clip-a"><rect x={-G.R_GROUP} y={-G.R_GROUP} width={2 * G.R_GROUP} height={2 * G.R_GROUP} rx={7} /></clipPath>
            </defs>
            <g id="gview" transform={`translate(${view.x.toFixed(2)},${view.y.toFixed(2)}) scale(${view.k.toFixed(4)})`}>
              <g className="gedges">
                {L && data && data.edges.slice().reverse().map(e => {
                  const a = L.pos[e.a], b = L.pos[e.b], st = G.edgeStyle(e);
                  if (!a || !b) return null;
                  return (
                    <g key={e.a + '|' + e.b} className={'gedgeg' + (hl && (e.a === hl || e.b === hl) ? ' on' : '')} data-a={e.a} data-b={e.b}>
                      <line className={st.cls} x1={a.x} y1={a.y} x2={b.x} y2={b.y} strokeWidth={st.width} strokeDasharray={st.dash || undefined} strokeOpacity={st.opacity} vectorEffect="non-scaling-stroke" />
                      <line className="gedge-hit" x1={a.x} y1={a.y} x2={b.x} y2={b.y} strokeWidth={22} vectorEffect="non-scaling-stroke"><title>{G.edgeLabel(e, labelOf)}</title></line>
                    </g>
                  );
                })}
              </g>
              <g className="gnodes">
                {L && data && data.nodes.map(n => {
                  const p = L.pos[n.id];
                  if (!p) return null;
                  const r = G.radius(n);
                  const shape = n.kind === 'album' ? {x: -r, y: -r, width: 2 * r, height: 2 * r, rx: 7} : {r};
                  const Shape = n.kind === 'album' ? 'rect' : 'circle';
                  return (
                    <g key={n.id} className={'gnode ' + n.kind + (n.center ? ' center' : '') + (nb && (n.id === hl || nb[n.id]) ? ' nb' : '')} data-id={n.id} tabIndex={0} role="button"
                      transform={`translate(${p.x.toFixed(1)},${p.y.toFixed(1)})`}
                      aria-label={(n.kind === 'photo' ? 'Photograph ' : n.kind === 'person' ? 'Name ' : 'Album ') + (n.label || E.noName) + (n.name_note ? ' (' + E.nameNote + ')' : '') + (n.count ? ', ' + E.nPhotos(n.count) : '') + '. Enter to look at it, Shift and Enter to centre the map on it.'}
                      onKeyDown={ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); if (ev.shiftKey) setCentre(n.id); else openNode(n.id); } }}
                      onFocus={() => setHl(n.id)} onBlur={() => setHl(null)} onMouseOver={() => setHl(n.id)} onMouseOut={() => setHl(null)}>
                      <circle r={r + 12} fill="transparent" />
                      <Shape className="gfill" {...shape} />
                      <image href={mediaUrl('thumb', idOfThumb(n))} x={-r} y={-r} width={2 * r} height={2 * r} preserveAspectRatio="xMidYMid slice" clipPath={`url(#${clipOf(n)})`} />
                      <Shape className="gring" {...shape} />
                      {!!n.count && n.kind !== 'photo' && <g className="gbadge"><circle cx={r - 3} cy={-r + 3} r={10} /><text x={r - 3} y={-r + 7} textAnchor="middle">{n.count > 99 ? '99+' : n.count}</text></g>}
                      <text className="glabel" y={r + 14} textAnchor="middle">{G.shortLabel(n.label || E.noName, n.center ? 30 : 22)}</text>
                      <title>{(n.label || E.noName) + (n.name_note ? ' - ' + E.nameNote : '')}</title>
                    </g>
                  );
                })}
              </g>
            </g>
          </svg>
        )}
        {!data && !err && <p className="gm-msg gm-msg-c" role="status">{S.common.loading}</p>}
        <details className="gm-legend" id="glegend" onKeyDown={e => { if (e.key === 'Escape' && e.currentTarget.open) { e.stopPropagation(); closeLegend(e.currentTarget); } }}>
          <summary>{M.legend}</summary>
          <ul>
            <li className="gm-legend-close">
              <IconButton label="Close the legend" icon={<IconClose />} variant="ghost" size="lg" id="btn-legend-close" onClick={e => closeLegend((e.currentTarget as HTMLElement).closest('details') as HTMLDetailsElement)} />
            </li>
            {M.legendLines.map(([k, t]) => (
              <li key={k}>
                <svg width={34} height={10} aria-hidden="true" focusable="false"><line x1={2} y1={5} x2={32} y2={5} className={'gedge ' + (k === 'width' ? 'proposed' : k)} strokeWidth={k === 'width' ? 5 : 3} strokeDasharray={k === 'width' ? undefined : G.edgeStyle({status: k}).dash || undefined} /></svg>
                <span>{t}</span>
              </li>
            ))}
            {M.legendNodes.map(t => <li key={t}>{t}</li>)}
          </ul>
        </details>
      </div>
      <div className="gm-bar">
        <div className="gm-zoom" role="group" aria-label="Move and zoom the map">
          <Button label={M.zoomIn} id="btn-zin" variant="secondary" size="lg" onClick={() => zoomBy(1.4)} />
          <Button label={M.zoomOut} id="btn-zout" variant="secondary" size="lg" onClick={() => zoomBy(1 / 1.4)} />
          <Button label={M.fit} id="btn-fit" variant="secondary" size="lg" onClick={doFit} />
          <Button label={M.reset} id="btn-reset" variant="secondary" size="lg" onClick={() => { lay.current = null; fitNext.current = true; setSp(new URLSearchParams(), {replace: true}); }} />
        </div>
        <span className="ex-note" id="gsummary" aria-live="polite">{err ? '' : data ? X.graphSummary(data) : S.common.loading}</span>
        <Button label={S.common.back} id="btn-back" variant="secondary" size="lg" onClick={() => nav('/browse')} />
      </div>

      <Preview spec={spec} opts={popOpts} onClose={() => setSpec(null)} />
      <EdgePopup edge={edge} a={edge ? nodeInfo[edge.a] : undefined} b={edge ? nodeInfo[edge.b] : undefined} opts={popOpts} onClose={() => setEdge(null)} />
      <Dialog isOpen={opts} onOpenChange={setOpts} width={480}>
        <DialogHeader title={M.optionsTitle} onOpenChange={setOpts} />
        <div className="ex-pop" id="g-options">
          <Pick id="g-album" label={M.album} value={draft.album} onChange={v => setDraft({...draft, album: v})}
            options={[{value: '', label: E.allAlbums}, ...albums.map(a => ({value: a.name, label: a.name + ' (' + a.count + ')'}))]} />
          <Range id="g-min" label={M.minAlike} value={draft.min} min={0} max={0.9} step={0.05} format={v => v.toFixed(2)} onChange={v => setDraft({...draft, min: v})} />
          <Pick id="g-depth" label={M.steps} value={String(draft.depth)} onChange={v => setDraft({...draft, depth: Number(v) === 2 ? 2 : 1})}
            options={[{value: '1', label: M.step1}, {value: '2', label: M.step2}]} />
          <div className="ex-checks" role="group" aria-label="Which lines to show">
            {(['proposed', 'confirmed', 'rejected'] as const).map(k => (
              <Check key={k} id={'g-show-' + k} label={M.kinds[k]} checked={draft.show.includes(k)}
                onChange={on => { const next = on ? [...draft.show, k] : draft.show.filter(x => x !== k); if (next.length) setDraft({...draft, show: ['proposed', 'confirmed', 'rejected'].filter(x => next.includes(x))}); }} />
            ))}
          </div>
          <div className="kiosk-actions">
            <Button label={E.apply} id="g-apply" variant="primary" size="lg" onClick={() => { setOpts(false); lay.current = null; patch({album: draft.album, min: draft.min, depth: draft.depth, show: draft.show}); }} />
            <Button label={E.clear} id="g-defaults" variant="secondary" size="lg" onClick={() => setDraft({...draft, album: '', min: X.GRAPH_DEFAULTS.min, depth: 1, show: X.GRAPH_DEFAULTS.show.slice()})} />
          </div>
        </div>
      </Dialog>
    </div>
  );
}
