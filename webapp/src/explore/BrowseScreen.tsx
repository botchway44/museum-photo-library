import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useLocation, useNavigate, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useAuth} from '../auth/AuthContext';
import {ImageTile} from '../media/ImageTile';
import {PagedGrid} from '../pages/PagedGrid';
import * as X from '../logic/explore';
import {S} from '../strings';
import {altFor, Preview, type Spec, type Summary} from './Popups';

const E = S.explore;
interface Foc { x: number; y: number }
interface Photo extends Summary { cat?: string; n_faces: number; has_suggestions?: boolean; focus?: Foc | null }
interface Person { key: string; name: string; count: number; thumb: string; albums?: string[]; focus?: Foc | null }
interface Folder { name: string; count: number; thumb: string; focus?: Foc | null; n_people: number; people: {name: string; key: string; count: number}[]; people_truncated?: boolean }
interface Filters { albums: {name: string; count: number}[]; cats: {name: string; count: number}[] }

/** Browse: photographs, names and albums as big picture tiles that page instead of scrolling. Names come from file names and are provisional. */
export function BrowseScreen() {
  const {api} = useAuth();
  const [sp, setSp] = useSearchParams();
  const loc = useLocation();
  const nav = useNavigate();
  const state = useMemo(() => X.parseBrowse(sp.toString()), [sp]);
  const [per, setPer] = useState(6);
  const [page, setPage] = useState(0);
  const [data, setData] = useState<{view: string; total: number; items: (Photo | Person | Folder)[]; hasSimilar: boolean} | null>(null);
  const [filters, setFilters] = useState<Filters>({albums: [], cats: []});
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [err, setErr] = useState('');
  const [q, setQ] = useState(state.q);
  const [filterOpen, setFilterOpen] = useState(false);
  const [draft, setDraft] = useState(state);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [folder, setFolder] = useState<Folder | null>(null);
  const token = useRef(0);
  const firstIndex = useRef(0);
  const back = loc.pathname.replace(/^\/app/, '') + loc.search;

  const patch = useCallback((p: Partial<X.BrowseState>) => {
    const n = {...state, ...p};
    setSp(new URLSearchParams(X.browseHref(n).split('?')[1] ?? ''), {replace: true});
  }, [state, setSp]);

  useEffect(() => { setQ(state.q); }, [state.q]);
  useEffect(() => { const t = setTimeout(() => { if (q.trim() !== state.q) { setPage(0); patch({q: q.trim()}); } }, 300); return () => clearTimeout(t); }, [q]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setPage(0); }, [state.view, state.album, state.cat, state.person, state.has]);

  const onShape = useCallback((n: number) => {
    setPer(prev => { if (prev !== n) setPage(Math.floor(firstIndex.current / n)); return n; });
  }, []);
  useEffect(() => { firstIndex.current = page * per; }, [page, per]);

  // photographs and names come page by page from the server; albums come whole and are filtered here
  useEffect(() => {
    const my = ++token.current;
    setErr('');
    if (state.view === 'folders') {
      const go = (list: Folder[]) => {
        if (my !== token.current) return;
        const toks = state.q.toLowerCase().split(/\s+/).filter(Boolean);
        const items = list.filter(f => toks.every(t => f.name.toLowerCase().includes(t) || f.people.some(p => p.name.toLowerCase().includes(t))));
        setData({view: 'folders', total: items.length, items: items.slice(page * per, page * per + per), hasSimilar: true});
      };
      if (folders) go(folders);
      else api.get<{items: Folder[]}>('/api/browse/albums').then(j => { setFolders(j.items); go(j.items); }, e => my === token.current && setErr(e instanceof Error ? e.message : ''));
      return;
    }
    const call = state.view === 'people'
      ? api.get<{total: number; items: Person[]}>('/api/browse/people', {q: state.q, offset: page * per, limit: per})
      : api.get<{total: number; items: Photo[]; has_similar?: boolean; albums?: Filters['albums']; cats?: Filters['cats']}>('/api/browse', X.browseQuery(state, page * per, per));
    call.then(j => {
      if (my !== token.current) return;
      const jj = j as {total: number; items: (Photo | Person)[]; has_similar?: boolean; albums?: Filters['albums']; cats?: Filters['cats']};
      setData({view: state.view, total: jj.total, items: jj.items, hasSimilar: jj.has_similar !== false});
      if (jj.albums) setFilters({albums: jj.albums, cats: jj.cats ?? []});
    }, e => { if (my === token.current) setErr(e instanceof Error ? e.message : 'unknown error'); });
  }, [api, state, page, per, folders]);

  /** First name that starts with the letter (or the next one after it): the list is A to Z, so a binary search over offsets finds it in a few requests. */
  async function jumpLetter(letter: string) {
    const total = data?.total ?? 0, want = letter.toLowerCase();
    let lo = 0, hi = total;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      const j = await api.get<{items: Person[]}>('/api/browse/people', {q: state.q, offset: mid, limit: 1});
      const key = (j.items[0]?.key ?? '').toLowerCase();
      if (key < want) lo = mid + 1; else hi = mid;
    }
    setPage(Math.floor(Math.min(lo, Math.max(0, total - 1)) / per));
  }

  const any = !!(state.q || state.album || state.cat || state.person || state.has);
  const noun = state.view === 'people' ? (data?.total === 1 ? 'name' : 'names') : state.view === 'folders' ? (data?.total === 1 ? 'album' : 'albums') : (data?.total === 1 ? 'photograph' : 'photographs');

  function tile(it: Photo | Person | Folder) {
    if (state.view === 'people') {
      const p = it as Person;
      return <ImageTile key={p.key} id={p.thumb.replace('/media/thumb/', '')} alt={'Photograph filed under the name ' + p.name} title={p.name} desc={E.nPhotos(p.count)} className="person" focus={p.focus}
        label={p.name + ' (' + E.nameNote + '), ' + E.nPhotos(p.count)} onClick={() => { setPage(0); patch({view: 'photos', person: p.key, q: ''}); }} />;
    }
    if (state.view === 'folders') {
      const f = it as Folder;
      return <ImageTile key={f.name} id={f.thumb.replace('/media/thumb/', '')} alt={'Photograph in the album ' + f.name} title={f.name} desc={E.nPhotos(f.count) + ' · ' + E.nNames(f.n_people)} className="folder" focus={f.focus}
        onClick={() => setFolder(f)} />;
    }
    const ph = it as Photo;
    const desc = [ph.album, E.nFaces(ph.n_faces)].filter(Boolean).join(' · ');
    return <ImageTile key={ph.id} id={ph.id} alt={altFor(ph)} title={ph.name || ph.file || E.noName} desc={desc} focus={ph.focus}
      label={(ph.name ? ph.name + ' (' + E.nameNote + ')' : ph.file) + (ph.album ? ', ' + E.albumFolder + ' ' + ph.album : '') + ', ' + E.nFaces(ph.n_faces)}
      onClick={() => setSpec({kind: 'photo', ...ph})} />;
  }

  return (
    <div className="ex" id="browse">
      <div className="ex-bar" role="search" aria-label="Find photographs">
        <div className="ex-seg" role="group" aria-label="What to list">
          {X.VIEWS.map(v => <Button key={v} label={E.views[v]} id={'view-' + v} size="lg" variant={state.view === v ? 'primary' : 'ghost'} aria-pressed={state.view === v}
            onClick={() => { setPage(0); setQ(''); patch({view: v, q: '', person: v === 'photos' ? state.person : ''}); }} />)}
        </div>
        <div className="ex-search"><TextInput label={S.common.search} isLabelHidden type="search" id="q" value={q} onChange={setQ} placeholder={E.searchPh[state.view]} size="lg" autoComplete="off" /></div>
        {state.view === 'photos' && <Button label={E.filter + (state.album || state.cat || state.has ? ' •' : '')} id="btn-filter" variant="secondary" size="lg" aria-haspopup="dialog" onClick={() => { setDraft(state); setFilterOpen(true); }} />}
        {state.person && state.view === 'photos' && (
          <span className="ex-chip" id="chip-person">{E.person(state.person)}<Button label="×" id="chip-clear" variant="ghost" size="lg" aria-label="Show every name again" onClick={() => patch({person: ''})} /></span>
        )}
        {any && <Button label={E.clear} id="btn-clear" variant="ghost" size="lg" onClick={() => { setQ(''); setPage(0); patch({q: '', album: '', cat: '', person: '', has: false}); }} />}
      </div>
      {err ? <p className="kiosk-error" role="alert">{E.loadFail(err)}</p> : (
        <PagedGrid total={data?.total ?? 0} page={page} setPage={setPage} per={per} onShape={onShape} label="Photographs" empty={data ? E.emptyBrowse : S.common.loading}
          renderJump={state.view === 'people' ? close => (
            <>
              <h3 className="kiosk-label">{E.jumpLetter}</h3>
              <div className="ex-letters" id="goto-letters" role="group" aria-label={E.jumpLetter}>
                {'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').map(l => <Button key={l} label={l} variant="secondary" size="lg" onClick={() => void jumpLetter(l).then(() => close())} />)}
              </div>
            </>
          ) : undefined}>
          {(data && data.view === state.view ? data.items : []).map(tile)}
        </PagedGrid>
      )}
      <p className="sr-only" id="count" aria-live="polite">{data ? E.count(data.total, noun) : ''}</p>

      <Preview spec={spec} opts={{back, hasSimilar: data?.hasSimilar}} onClose={() => setSpec(null)} />

      <Dialog isOpen={filterOpen} onOpenChange={setFilterOpen} width={480}>
        <DialogHeader title={E.filterTitle} onOpenChange={setFilterOpen} />
        <div className="ex-pop" id="filters">
          <label className="kiosk-label" htmlFor="f-album">{E.albumFolder}</label>
          <select id="f-album" className="ex-select" value={draft.album} onChange={ev => setDraft({...draft, album: ev.target.value})}>
            <option value="">{E.allAlbums}</option>
            {filters.albums.map(a => <option key={a.name} value={a.name}>{a.name + ' (' + a.count + ')'}</option>)}
          </select>
          <label className="kiosk-label" htmlFor="f-cat">{E.kind}</label>
          <select id="f-cat" className="ex-select" value={draft.cat} onChange={ev => setDraft({...draft, cat: ev.target.value})}>
            <option value="">{E.allKinds}</option>
            {filters.cats.map(c => <option key={c.name} value={c.name}>{(E.cats[c.name] || c.name) + ' (' + c.count + ')'}</option>)}
          </select>
          <label className="ex-check" htmlFor="f-has"><input type="checkbox" id="f-has" checked={draft.has} onChange={ev => setDraft({...draft, has: ev.target.checked})} />{E.onlySug}</label>
          <div className="kiosk-actions">
            <Button label={E.apply} id="btn-filter-apply" variant="primary" size="lg" onClick={() => { setFilterOpen(false); setPage(0); patch({album: draft.album, cat: draft.cat, has: draft.has}); }} />
            <Button label={E.clear} id="btn-filter-clear" variant="ghost" size="lg" onClick={() => setDraft({...draft, album: '', cat: '', has: false})} />
          </div>
        </div>
      </Dialog>

      <Dialog isOpen={!!folder} onOpenChange={o => { if (!o) setFolder(null); }} width={600}>
        <DialogHeader title={folder ? E.albumFolder + ': ' + folder.name : ''} onOpenChange={o => { if (!o) setFolder(null); }} />
        {folder && (
          <div className="ex-pop" id="folder-pop">
            <p>{E.nPhotos(folder.count)}. {E.folderNote}</p>
            <h3>{E.namesInFolder}{folder.people_truncated ? ' (the first 60)' : ''}</h3>
            <ul id="fo-people" className="kiosk-steps">
              {folder.people.length === 0 && <li>None of the photographs here has a name in its file name.</li>}
              {folder.people.map(p => <li key={p.key}>{p.name} <span className="ex-note">{E.nPhotos(p.count)}</span></li>)}
            </ul>
            <div className="kiosk-actions">
              <Button label={E.showPhotos} id="fo-show" variant="primary" size="lg" onClick={() => { const f = folder; setFolder(null); setPage(0); patch({view: 'photos', album: f.name, q: '', person: ''}); }} />
              <Button label={E.showOnMap} id="fo-graph" variant="secondary" size="lg" onClick={() => nav(X.graphHref('a:' + folder.name))} />
            </div>
          </div>
        )}
      </Dialog>
    </div>
  );
}
