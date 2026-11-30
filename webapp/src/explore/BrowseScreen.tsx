import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useLocation, useNavigate, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Pick, Check} from '../layout/fields';
import {TabList, Tab} from '@astryxdesign/core/TabList';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useAuth} from '../auth/AuthContext';
import {ImageTile} from '../media/ImageTile';
import {JumpDialog} from '../pages/PagedGrid';
import {DensitySwitch, MosaicGrid, rowsFor, useDensity, usePortrait, type MosaicHandle} from '../layout/MosaicGrid';
import * as X from '../logic/explore';
import {S} from '../strings';
import {MetaNote, type Meta} from './MetaNote';
import {altFor, Preview, type Spec, type Summary} from './Popups';

const E = S.explore;
interface Foc { x: number; y: number }
interface Photo extends Summary { album_label?: string; cat?: string; n_faces: number; has_suggestions?: boolean; focus?: Foc | null }
interface Person { key: string; name: string; count: number; thumb: string; albums?: string[]; focus?: Foc | null }
interface Folder { name: string; label?: string; album_meta?: Meta[]; count: number; thumb: string; focus?: Foc | null; n_people: number; people: {name: string; key: string; count: number}[]; people_truncated?: boolean }
interface Filters { albums: {name: string; label?: string; count: number}[]; cats: {name: string; count: number}[] }

/** Browse: photographs, names and albums as big picture tiles that page instead of scrolling. Names come from file names and are provisional. */
export function BrowseScreen() {
  const {api, user} = useAuth();
  const [sp, setSp] = useSearchParams();
  const loc = useLocation();
  const nav = useNavigate();
  const state = useMemo(() => X.parseBrowse(sp.toString()), [sp]);
  const [density, setDensity] = useDensity(user?.username);
  const portrait = usePortrait();
  const rows = rowsFor(density, portrait);
  const per = rows * 18;          // tiles fetched at a time (a few screens of the mosaic); the arrows cross from one set to the next
  const [page, setPage] = useState(0);   // which set
  const [land, setLand] = useState<'start' | 'end' | number>('start');
  const [jumpOpen, setJumpOpen] = useState(false);
  const [sps, setSps] = useState(1);     // screens in a full set (measured)
  const [scr, setScr] = useState(1);     // screens in the current set
  const mosaic = useRef<MosaicHandle>(null);
  const toSet = useCallback((p: number, l: 'start' | 'end' | number = 'start') => { setLand(l); setPage(p); }, []);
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
  const prevPer = useRef(per);
  const back = loc.pathname.replace(/^\/app/, '') + loc.search;

  const patch = useCallback((p: Partial<X.BrowseState>) => {
    const n = {...state, ...p};
    setSp(new URLSearchParams(X.browseHref(n).split('?')[1] ?? ''), {replace: true});
  }, [state, setSp]);

  useEffect(() => { setQ(state.q); }, [state.q]);
  useEffect(() => { const t = setTimeout(() => { if (q.trim() !== state.q) { toSet(0); patch({q: q.trim()}); } }, 300); return () => clearTimeout(t); }, [q]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { toSet(0); }, [state.view, state.album, state.cat, state.person, state.has]);

  useEffect(() => {   // a different tile size changes how many tiles a set holds: stay at the same photograph
    if (prevPer.current !== per) { toSet(Math.floor(firstIndex.current / per)); prevPer.current = per; }
    else firstIndex.current = page * per;
  }, [page, per, toSet]);

  // photographs and names come page by page from the server; albums come whole and are filtered here
  useEffect(() => {
    const my = ++token.current;
    setErr('');
    if (state.view === 'folders') {
      const go = (list: Folder[]) => {
        if (my !== token.current) return;
        const toks = state.q.toLowerCase().split(/\s+/).filter(Boolean);
        const items = list.filter(f => toks.every(t => f.name.toLowerCase().includes(t) || (f.label || '').toLowerCase().includes(t) || f.people.some(p => p.name.toLowerCase().includes(t))));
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
    toSet(Math.floor(Math.min(lo, Math.max(0, total - 1)) / per));
  }

  const any = !!(state.q || state.album || state.cat || state.person || state.has);
  const noun = state.view === 'people' ? (data?.total === 1 ? 'name' : 'names') : state.view === 'folders' ? (data?.total === 1 ? 'album' : 'albums') : (data?.total === 1 ? 'photograph' : 'photographs');

  const shown = data && data.view === state.view ? data.items : [];
  const keyOf = (it: Photo | Person | Folder) => (it as Photo).id ?? (it as Person).key ?? (it as Folder).name;
  const total = data?.total ?? 0, sets = Math.max(1, Math.ceil(total / per));
  const lastCount = total - (sets - 1) * per;
  const pagesAll = (sets - 1) * sps + (page === sets - 1 ? scr : Math.max(1, Math.ceil(sps * lastCount / per)));
  const onScreens = useCallback((n: number) => { setScr(n); if (shown.length === per) setSps(n); }, [shown.length, per]);
  const jumpTo = (g0: number) => {
    const set = Math.min(Math.floor(g0 / sps), sets - 1), inner = g0 - set * sps;
    if (set === page) mosaic.current?.toScreen(inner); else toSet(set, inner);
  };

  function tile(it: Photo | Person | Folder) {
    if (state.view === 'people') {
      const p = it as Person;
      return <ImageTile key={p.key} id={p.thumb.replace('/media/thumb/', '')} alt={'Photograph filed under the name ' + p.name} title={p.name} desc={E.nPhotos(p.count)} className="person" focus={p.focus}
        label={p.name + ' (' + E.nameNote + '), ' + E.nPhotos(p.count)} onClick={() => { toSet(0); patch({view: 'photos', person: p.key, q: ''}); }} />;
    }
    if (state.view === 'folders') {
      const f = it as Folder;
      return <ImageTile key={f.name} id={f.thumb.replace('/media/thumb/', '')} alt={'Photograph in the album ' + (f.label || f.name)} title={f.label || f.name} desc={E.nPhotos(f.count) + ' · ' + E.nNames(f.n_people)} className="folder" focus={f.focus}
        onClick={() => setFolder(f)} />;
    }
    const ph = it as Photo;
    const desc = [ph.album_label || ph.album, E.nFaces(ph.n_faces)].filter(Boolean).join(' · ');
    return <ImageTile key={ph.id} id={ph.id} alt={altFor(ph)} title={ph.name || ph.file || E.noName} desc={desc} focus={ph.focus}
      label={(ph.name ? ph.name + ' (' + E.nameNote + ')' : ph.file) + (ph.album ? ', ' + E.albumFolder + ' ' + (ph.album_label || ph.album) : '') + ', ' + E.nFaces(ph.n_faces)}
      onClick={() => setSpec({kind: 'photo', ...ph})} />;
  }

  return (
    <div className="ex" id="browse">
      <div className="ex-bar" role="search" aria-label="Find photographs">
        <TabList overflow="visible" role="tablist" aria-label={E.whatToList} size="lg" value={state.view} onChange={v => { const view = v as typeof state.view; toSet(0); setQ(''); patch({view, q: '', person: view === 'photos' ? state.person : ''}); }}>
          {X.VIEWS.map(v => <Tab key={v} value={v} label={E.views[v]} id={'view-' + v} panelId="browse-panel" />)}
        </TabList>
        <div className="ex-search"><TextInput label={S.common.search} isLabelHidden type="search" id="q" value={q} onChange={setQ} placeholder={E.searchPh[state.view]} size="lg" autoComplete="off" /></div>
        {state.view === 'photos' && <Button label={E.filter + (state.album || state.cat || state.has ? ' •' : '')} id="btn-filter" variant="secondary" size="lg" aria-haspopup="dialog" onClick={() => { setDraft(state); setFilterOpen(true); }} />}
        {state.person && state.view === 'photos' && (
          <span className="ex-chip" id="chip-person">{E.person(state.person)}<Button label="×" id="chip-clear" variant="ghost" size="lg" aria-label="Show every name again" onClick={() => patch({person: ''})} /></span>
        )}
        <DensitySwitch value={density} onChange={setDensity} />
        {any && <Button label={E.clear} id="btn-clear" variant="secondary" size="lg" onClick={() => { setQ(''); toSet(0); patch({q: '', album: '', cat: '', person: '', has: false}); }} />}
      </div>
      <div className="ex-panel" id="browse-panel" role="tabpanel" aria-labelledby={'view-' + state.view}>
      {err ? <p className="kiosk-error" role="alert">{E.loadFail(err)}</p> : (
        <MosaicGrid ref={mosaic} label={E.views[state.view]} rows={rows} ratio={0.95} className="mg-browse"
          resetKey={state.view + '|' + page + '|' + per + '|' + (shown.length ? keyOf(shown[0]) : '') + '|' + shown.length} land={land}
          pageBase={page * sps} pageTotal={sets > 1 ? pagesAll : undefined}
          hasPrevSet={page > 0} hasNextSet={page < sets - 1} onPrevSet={() => toSet(page - 1, 'end')} onNextSet={() => toSet(page + 1)}
          onJump={() => setJumpOpen(true)}
          onFirst={() => { if (page === 0) mosaic.current?.toScreen(0); else toSet(0); }}
          onLast={() => { if (page === sets - 1) mosaic.current?.toScreen(9999); else toSet(sets - 1, 'end'); }}
          onScreens={onScreens}
          empty={data && data.total === 0 ? E.emptyBrowse : data ? undefined : S.common.loading}>
          {shown.map(tile)}
        </MosaicGrid>
      )}
      </div>
      <p className="sr-only" id="count" aria-live="polite">{data ? E.count(data.total, noun) : ''}</p>

      <JumpDialog isOpen={jumpOpen} onOpenChange={setJumpOpen} pages={Math.max(1, sets > 1 ? pagesAll : scr)} page={page * sps}
        onGo={jumpTo}
        renderJump={state.view === 'people' ? close => (
          <>
            <h3 className="kiosk-label">{E.jumpLetter}</h3>
            <div className="ex-letters" id="goto-letters" role="group" aria-label={E.jumpLetter}>
              {'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').map(l => <Button key={l} label={l} variant="secondary" size="lg" onClick={() => void jumpLetter(l).then(() => close())} />)}
            </div>
          </>
        ) : undefined} />

      <Preview spec={spec} opts={{back, hasSimilar: data?.hasSimilar}} onClose={() => setSpec(null)} />

      <Dialog isOpen={filterOpen} onOpenChange={setFilterOpen} width={480}>
        <DialogHeader title={E.filterTitle} onOpenChange={setFilterOpen} />
        <div className="ex-pop" id="filters">
          <Pick id="f-album" label={E.albumFolder} value={draft.album} onChange={v => setDraft({...draft, album: v})}
            options={[{value: '', label: E.allAlbums}, ...filters.albums.map(a => ({value: a.name, label: (a.label || a.name) + ' (' + a.count + ')'}))]} />
          <Pick id="f-cat" label={E.kind} value={draft.cat} onChange={v => setDraft({...draft, cat: v})}
            options={[{value: '', label: E.allKinds}, ...filters.cats.map(c => ({value: c.name, label: (E.cats[c.name] || c.name) + ' (' + c.count + ')'}))]} />
          <Check id="f-has" label={E.onlySug} checked={draft.has} onChange={v => setDraft({...draft, has: v})} />
          <div className="kiosk-actions">
            <Button label={E.apply} id="btn-filter-apply" variant="primary" size="lg" onClick={() => { setFilterOpen(false); toSet(0); patch({album: draft.album, cat: draft.cat, has: draft.has}); }} />
            <Button label={E.clear} id="btn-filter-clear" variant="secondary" size="lg" onClick={() => setDraft({...draft, album: '', cat: '', has: false})} />
          </div>
        </div>
      </Dialog>

      <Dialog isOpen={!!folder} onOpenChange={o => { if (!o) setFolder(null); }} width={600}>
        <DialogHeader title={folder ? E.albumFolder + ': ' + (folder.label || folder.name) : ''} onOpenChange={o => { if (!o) setFolder(null); }} />
        {folder && (
          <div className="ex-pop" id="folder-pop">
            <p>{E.nPhotos(folder.count)}. {E.folderNote}</p>
            <MetaNote album={folder.album_meta} id="folder-meta" />
            <h3>{E.namesInFolder}{folder.people_truncated ? ' (the first 60)' : ''}</h3>
            <ul id="fo-people" className="kiosk-steps">
              {folder.people.length === 0 && <li>None of the photographs here has a name in its file name.</li>}
              {folder.people.map(p => <li key={p.key}>{p.name} <span className="ex-note">{E.nPhotos(p.count)}</span></li>)}
            </ul>
            <div className="kiosk-actions">
              <Button label={E.showPhotos} id="fo-show" variant="primary" size="lg" onClick={() => { const f = folder; setFolder(null); toSet(0); patch({view: 'photos', album: f.name, q: '', person: ''}); }} />
              <Button label={E.showOnMap} id="fo-graph" variant="secondary" size="lg" onClick={() => nav(X.graphHref('a:' + folder.name))} />
            </div>
          </div>
        )}
      </Dialog>
    </div>
  );
}
