import {useCallback, useEffect, useRef, useState} from 'react';
import {useNavigate} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';
import {ImageTile} from '../media/ImageTile';
import {PagedGrid} from '../pages/PagedGrid';
import {countsText, kindWord, type HNode} from '../logic/trees';
import {photoHref} from '../logic/explore';
import {F} from '../strings';

interface Level { node: HNode; children: HNode[]; total: number }

/** The collection, one level at a time: albums, names, photographs, faces. Big picture tiles with counts; the path above takes you back up. */
export function HierarchyTab({onPerson}: {onPerson(name: string, to: 'picture' | 'tree'): void}) {
  const {api} = useAuth();
  const nav = useNavigate();
  const [stack, setStack] = useState<HNode[]>([]);           // the nodes drilled into (empty = the collection)
  const [lvl, setLvl] = useState<Level | null>(null);
  const [page, setPage] = useState(0), [per, setPer] = useState(6);
  const [err, setErr] = useState('');
  const first = useRef(0);
  const cur = stack[stack.length - 1];
  const onShape = useCallback((n: number) => setPer(p => { if (p !== n) setPage(Math.floor(first.current / n)); return n; }), []);
  useEffect(() => { first.current = page * per; }, [page, per]);
  useEffect(() => { setPage(0); }, [cur?.key]);
  useEffect(() => {
    let alive = true;
    setErr('');
    const q = cur?.query ?? {level: 'root'};
    api.get<{node: HNode; children: HNode[]; total: number}>('/api/hierarchy', {...q, offset: page * per, limit: per})
      .then(j => { if (alive) setLvl({node: j.node, children: j.children, total: j.total}); }, e => { if (alive) setErr(e instanceof Error ? e.message : 'unknown error'); });
    return () => { alive = false; };
  }, [api, cur?.key, page, per]);   // eslint-disable-line react-hooks/exhaustive-deps

  const kids = lvl?.children ?? [];
  const node = lvl?.node;
  const path = [{key: 'root', label: 'Collection'}, ...stack.map(n => ({key: n.key, label: n.label}))];

  function tile(n: HNode) {
    if (n.kind === 'face') {
      return <ImageTile key={n.key} id={n.id!} kind="crop" alt={'Face ' + n.index + ' in this photograph'} title={'Face ' + n.index} desc={F.hier.faceDesc(n.n_similar ?? 0)} onClick={() => nav(photoHref(n.image!))} />;
    }
    const alt = n.kind === 'photo' ? (n.name ? 'Photograph named ' + n.name : 'Photograph') : n.kind === 'person' ? 'Photograph filed under the name ' + n.label : 'Photograph in the album ' + n.label;
    const id = n.kind === 'photo' ? n.id! : n.thumb.replace('/media/thumb/', '');
    return <ImageTile key={n.key} id={id} alt={alt} title={n.label} desc={countsText(n)} label={kindWord(n) + ' ' + n.label + ', ' + countsText(n)} onClick={() => setStack(s => [...s, n])} />;
  }

  return (
    <div className="ex" id="hier">
      <div className="ex-bar">
        <nav aria-label={F.hier.here}>
          <ol className="ex-crumbs">
            {path.map((p, i) => (
              <li key={p.key}>{i === path.length - 1 ? <b aria-current="step" id="hier-here">{p.label}</b> : <Button label={p.label} variant="ghost" size="lg" onClick={() => setStack(s => s.slice(0, i))} />}</li>
            ))}
          </ol>
        </nav>
        {node && <span className="ex-note" id="hier-counts">{countsText(node)}</span>}
        {cur?.kind === 'photo' && <Button label={F.hier.openPhoto} id="hier-open" variant="secondary" size="lg" onClick={() => nav(photoHref(cur.id!))} />}
        {cur?.kind === 'person' && cur.named && <>
          <Button label={F.hier.closer} id="hier-closer" variant="secondary" size="lg" onClick={() => onPerson(cur.label, 'picture')} />
          <Button label={F.hier.family} id="hier-family" variant="secondary" size="lg" onClick={() => onPerson(cur.label, 'tree')} />
        </>}
      </div>
      {err ? <p className="kiosk-error" role="alert">{F.hier.loadFail(err)}</p> : (
        <PagedGrid total={lvl?.total ?? 0} page={page} setPage={setPage} per={per} onShape={onShape} label={'Inside ' + path[path.length - 1].label} empty={lvl ? F.hier.empty : 'Loading…'} minH={280}>{kids.map(tile)}</PagedGrid>
      )}
      <p className="ex-note">{F.hier.note}</p>
    </div>
  );
}
