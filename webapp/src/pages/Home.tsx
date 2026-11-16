import {useEffect, useRef} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {cards, pickContinue, sessionText} from '../logic/home';
import type {Cover} from '../api/types';
import {appHref} from '../logic/nav';
import {MosaicGrid, DensitySwitch, rowsFor, useDensity, usePortrait} from '../layout/MosaicGrid';
import {About, ExploreTile, useAbout} from './tiles';
import {useOverlays} from '../layout/Overlays';
import {S} from '../strings';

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

  const [about, setAbout] = useAbout();
  const [density, setDensity] = useDensity(user?.username);
  const rows = rowsFor(density, usePortrait());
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
  const list = cards(ov).filter(c => c.id !== 'label' || c.progress.total > 0);   // no names read off any photograph: no tile
  const covers: Record<string, Cover> = ov.covers ?? {};
  const todo = list.filter(c => c.progress.remaining > 0);
  // the Tasks tile wears the cover of the first task that still has work (never a held-back blind image: the server filters those out)
  const taskCover = (todo[0] && covers[todo[0].id]) || list.map(c => covers[c.id]).find(Boolean);
  const T = S.home;

  return (
    <div className="kiosk-home" id="home">
      <div className="kiosk-homehead">
        <div className="kiosk-homehead-text">
          <h1 className="kiosk-title" id="greeting">{greeting(name, h)}</h1>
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
        <DensitySwitch value={density} onChange={setDensity} />
      </div>
      <MosaicGrid label="Features of the site" rows={rows} ratio={density === 'small' ? 1.5 : 1.05} featureEvery={0} className="mg-home">
        <ExploreTile id="tasks" title={S.tasks.title} sub={S.tasks.sub} href="/app/tasks" cta="Open the tasks" cover={taskCover} kind="tasks"
          tag={todo.length ? S.tasks.toDo(todo.length) : S.tasks.allDone} onInfo={() => setAbout({title: S.tasks.title, text: [S.tasks.purpose]})} />
        {T.explore.map(x => <ExploreTile key={x.id} id={x.id} title={x.title} sub={x.sub} href={x.to} cta={x.cta} cover={covers[x.id]} onInfo={() => setAbout({title: x.title, text: [x.purpose]})} />)}
        {pkg?.features?.photo_search && <ExploreTile id="findfaces" title={T.find.title} sub={T.find.sub} href="/app/findfaces" cta="Open Find faces" kind="findfaces" onInfo={() => setAbout({title: T.find.title, text: [T.find.purpose]})} />}
        {user?.role === 'admin' && <ExploreTile id="team" title={T.team.title} sub={T.team.sub} href="/app/team" cta="Open the team page" onInfo={() => setAbout({title: T.team.title, text: [T.team.purpose]})} />}
        {user?.role === 'admin' && <ExploreTile id="admin" title={T.admin.title} sub={T.admin.sub} href="/app/admin" cta="Open the admin page" onInfo={() => setAbout({title: T.admin.title, text: [T.admin.purpose]})} />}
        <ExploreTile id="help" title={T.help.title} sub={T.help.sub} href="/app/help" cta="Open Help" onInfo={() => setAbout({title: T.help.title, text: [T.help.purpose]})} />
      </MosaicGrid>
      <About about={about} onClose={() => setAbout(null)} />
    </div>
  );
}
