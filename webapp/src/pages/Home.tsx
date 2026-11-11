import {useEffect, useRef, useState} from 'react';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Button} from '@astryxdesign/core/Button';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {cards, pickContinue, sessionText, type Card} from '../logic/home';
import {IconChevronRight, IconInfo} from '../layout/icons';
import type {Cover} from '../api/types';
import {appHref} from '../logic/nav';
import {Pager} from './Pager';
import {useOverlays} from '../layout/Overlays';
import {Thumb} from '../media/Thumb';
import {S} from '../strings';
import {AppLink} from '../layout/AppLink';

export function greeting(name: string, hour: number): string {
  return (hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening') + ', ' + name;
}

function readSession() {
  try {
    const j = JSON.parse(window.sessionStorage.getItem('museum-review-session-v1') || 'null');
    return j && typeof j === 'object' ? j : null;
  } catch {
    return null;
  }
}

/** What a tile without a photograph shows: a plain picture drawn here (never an empty grey slab). */
function Illustration({kind}: {kind: string}) {
  const paths: Record<string, string> = {
    team: 'M16 70V40M32 70V24M48 70V48M64 70V30M10 74h60',
    admin: 'M40 14a10 10 0 100 20 10 10 0 000-20zM18 70c0-14 10-24 22-24s22 10 22 24',
    findfaces: 'M30 16a22 22 0 100 44 22 22 0 000-44zM46 52l20 20',
    help: 'M40 12a28 28 0 100 56 28 28 0 000-56zM32 32a8 8 0 1114 5c-4 3-6 5-6 10M40 58h.01',
    pair: 'M26 20a12 12 0 100 24 12 12 0 000-24zM54 20a12 12 0 100 24 12 12 0 000-24zM8 66c0-10 8-16 18-16s18 6 18 16M36 66c0-10 8-16 18-16s18 6 18 16',
    label: 'M12 22h56v36H12zM20 48h22M20 38h40',
    dup: 'M14 18h34v34H14zM32 30h34v34H32z',
    alias: 'M10 28h26M10 52h26M44 28h26M44 52h26M36 28l8 24',
    annotate: 'M14 14h52v52H14zM26 28h18v18H26z',
    browse: 'M12 20h56v40H12zM12 48l16-14 14 12 10-8 16 14',
    graph: 'M20 20a6 6 0 100 12 6 6 0 000-12zM58 18a6 6 0 100 12 6 6 0 000-12zM40 54a6 6 0 100 12 6 6 0 000-12zM25 31l12 24M54 29L43 55M26 24l26-2',
    family: 'M40 12a6 6 0 100 12 6 6 0 000-12zM20 44a6 6 0 100 12 6 6 0 000-12zM60 44a6 6 0 100 12 6 6 0 000-12zM40 24v10M40 34H20v10M40 34h20v10',
  };
  return (
    <svg className="tile-illu" viewBox="0 0 80 80" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={paths[kind] ?? paths.browse} />
    </svg>
  );
}

/** The picture at the top of a tile: the museum photograph chosen by the server for this tile (cropped around its face), else a drawing. */
function Cover({cover, kind}: {cover?: Cover; kind: string}) {
  return (
    <span className="tile-art" aria-hidden={cover ? undefined : true}>
      {cover
        ? <Thumb id={cover.id} alt={S.home.coverAlt} width={480} height={360} className="tile-cover" pos={cover.focus ? cover.focus.x + '% ' + cover.focus.y + '%' : '50% 28%'} />
        : <Illustration kind={kind} />}
    </span>
  );
}

const p0 = (c: Card) => (c.progress.remaining > 0 ? c.leftText : '');

/** Which coloured part of the site a Home tile belongs to; its band says so in words (and the menu and bars use the same colour). */
const TILE_SECTION: Record<string, {section: 'review' | 'explore' | 'family' | 'admin' | 'help'; label: string}> = {
  pair: {section: 'review', label: 'Review'}, label: {section: 'review', label: 'Review'}, dup: {section: 'review', label: 'Review'}, alias: {section: 'review', label: 'Review'}, annotate: {section: 'review', label: 'Review'},
  browse: {section: 'explore', label: 'Explore'}, graph: {section: 'explore', label: 'Explore'}, findfaces: {section: 'explore', label: 'Explore'},
  family: {section: 'family', label: 'Family'}, team: {section: 'admin', label: 'Admin'}, admin: {section: 'admin', label: 'Admin'}, help: {section: 'help', label: 'Help'},
};
function Band({id}: {id: string}) {
  const t = TILE_SECTION[id];
  return t ? <span className="tile-band" aria-hidden="true">{t.label}</span> : null;
}

function TaskTile({c, cover, onInfo}: {c: Card; cover?: Cover; onInfo(): void}) {
  const p = c.progress, done = p.state === 'done';
  return (
    <div className="tile-wrap" data-section={TILE_SECTION[c.id]?.section}>
      <AppLink className={'tile' + (done ? ' tile-done' : '')} href={appHref(c.href)} data-task={c.id} data-cta={c.id} aria-label={c.cta + ': ' + c.title}>
        <Band id={c.id} />
        <Cover cover={cover} kind={c.id} />
        <span className="tile-scrim">
          <span className="tile-head"><h3 className="tile-title">{c.title}</h3><IconChevronRight /></span>
          <span className="tile-sub">{c.sub}</span>
          {p.total > 0 ? (
            <>
              <ProgressBar label={c.title + ': ' + p.answered + ' of ' + p.total + ' answered'} isLabelHidden value={p.pct} max={100} variant={done ? 'success' : 'accent'} />
              <span className="tile-count"><b>{p.answered}</b> of {p.total} {c.kind === 'annotate' ? 'images finished' : 'answered'}{p.notSure ? ' · ' + p.notSure + ' not sure or skipped' : ''}{done ? ' · All answered' : ''}</span>
            </>
          ) : <span className="tile-count">Nothing to do here yet.</span>}
        </span>
      </AppLink>
      <IconButton label={'About ' + c.title} icon={<IconInfo />} variant="secondary" size="lg" className="tile-info" data-info={c.id} onClick={onInfo} />
    </div>
  );
}

function ExploreTile({id, title, sub, href, cta, cover, kind = id, onInfo, tag}: {id: string; title: string; sub: string; href: string; cta: string; cover?: Cover; kind?: string; onInfo?(): void; tag?: string}) {
  return (
    <div className="tile-wrap" data-section={TILE_SECTION[id]?.section}>
      <AppLink className="tile tile-explore" href={href} data-task={id} data-cta={id} aria-label={cta + ': ' + title}>
        <Band id={id} />
        <Cover cover={cover} kind={kind} />
        <span className="tile-scrim">
          <span className="tile-head"><h3 className="tile-title">{title}</h3><IconChevronRight /></span>
          <span className="tile-sub">{sub}</span>
          {tag && <span className="tile-count">{tag}</span>}
        </span>
      </AppLink>
      {onInfo && <IconButton label={'About ' + title} icon={<IconInfo />} variant="secondary" size="lg" className="tile-info" data-info={id} onClick={onInfo} />}
    </div>
  );
}

export function Home() {
  const {user} = useAuth();
  const {overview: ov, pkg, error, loading, reload} = useShellData();
  const first = useRef(true);
  useEffect(() => {   // coming back from another screen: fresh numbers (the first load is the shell's own)
    if (first.current) { first.current = false; return; }
    void reload();
  }, [reload]);

  const overlays = useOverlays();
  const tourAsked = useRef(false);
  useEffect(() => {   // first visit: the quick tour opens once (the server remembers it per person, pref intro_done)
    if (ov && ov.package_id && !ov.prefs?.intro_done && !tourAsked.current) { tourAsked.current = true; overlays.openTour(); }
  }, [ov, overlays]);

  const [about, setAbout] = useState<null | {title: string; text: string[]}>(null);
  const name = user?.display_name || user?.username || '';
  if (error && !ov) {
    return (
      <div className="kiosk-center">
        <p className="kiosk-error" role="alert">Could not load your tasks: {error}</p>
        <Button label="Try again" id="btn-retry" variant="primary" size="lg" onClick={() => void reload()} />
      </div>
    );
  }
  if (!ov) return <p className="kiosk-loading" role="status">{loading ? 'Loading your tasks…' : ''}</p>;

  const h = new Date().getHours();
  if (!ov.package_id) {
    return (
      <div className="kiosk-center">
        <h1 className="kiosk-title" id="greeting">{greeting(name, h)}</h1>
        <p>No photographs have been loaded onto the site yet, so there is nothing to answer. Please ask your project lead.</p>
      </div>
    );
  }

  const go = pickContinue(ov);
  const session = readSession();
  const line = session ? sessionText(session, Date.now()) : '';
  const list = cards(ov);
  const covers: Record<string, Cover> = ov.covers ?? {};

  return (
    <div className="kiosk-home" id="home">
      <div className="kiosk-homehead">
        <div>
          <h1 className="kiosk-title" id="greeting">{greeting(name, h)}</h1>
          <p className="kiosk-soft">Pick any task, in any order, and stop whenever you like. Your answers are saved as you go.</p>
          {line && <p className="kiosk-soft" id="sessionline">{line}</p>}
        </div>
        <section className="kiosk-hero" aria-label="Next step">
          {go ? (
            <>
              <p className="kiosk-hero-text"><b>{go.resumed ? 'Welcome back' : 'Ready when you are'}</b><span id="continue-detail">{go.detail}</span></p>
              <Button label={go.label + ' →'} id="btn-continue" href={appHref(go.href)} variant="primary" size="lg" />
            </>
          ) : (
            <>
              <p className="kiosk-hero-text"><b>You are all caught up</b><span>You have answered everything that is available right now. Thank you!</span></p>
              <Button label="Open Help" href="/app/help" variant="secondary" size="lg" />
            </>
          )}
        </section>
      </div>
      <Pager label="Tasks and places to explore">
        {list.map(c => <TaskTile key={c.id} c={c} cover={covers[c.id]} onInfo={() => setAbout({title: c.title, text: [c.purpose, c.why, ...(c.lines ?? []).map(l => l.label + ': ' + l.done + ' of ' + l.total), p0(c)].filter(Boolean)})} />)}
        {S.home.explore.map(x => <ExploreTile key={x.id} id={x.id} title={x.title} sub={x.sub} href={x.to} cta={x.cta} cover={covers[x.id]} tag={S.home.optional} onInfo={() => setAbout({title: x.title, text: [x.purpose]})} />)}
        {user?.role === 'admin' && <ExploreTile id="team" title={S.home.team.title} sub={S.home.team.sub} href="/app/team" cta="Open the team page" onInfo={() => setAbout({title: S.home.team.title, text: [S.home.team.purpose]})} />}
        {user?.role === 'admin' && <ExploreTile id="admin" title={S.home.admin.title} sub={S.home.admin.sub} href="/app/admin" cta="Open the admin page" onInfo={() => setAbout({title: S.home.admin.title, text: [S.home.admin.purpose]})} />}
        {pkg?.features?.photo_search && <ExploreTile id="findfaces" title={S.home.find.title} sub={S.home.find.sub} href="/app/findfaces" cta="Open Find faces" kind="findfaces" onInfo={() => setAbout({title: S.home.find.title, text: [S.home.find.purpose]})} />}
        <ExploreTile id="help" title={S.home.help.title} sub={S.home.help.sub} href="/app/help" cta="Open Help" onInfo={() => setAbout({title: S.home.help.title, text: [S.home.help.purpose]})} />
      </Pager>
      <Dialog isOpen={!!about} onOpenChange={o => { if (!o) setAbout(null); }} width={520}>
        <DialogHeader title={about?.title ?? ''} onOpenChange={o => { if (!o) setAbout(null); }} />
        <div className="kiosk-dialog" id="about-pop">{about?.text.map((t, i) => <p key={i}>{t}</p>)}<Button label={S.common.close} variant="primary" size="lg" onClick={() => setAbout(null)} /></div>
      </Dialog>
    </div>
  );
}
