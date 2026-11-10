import {useEffect, useRef, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {cards, pickContinue, sessionText, type Card} from '../logic/home';
import {IconChevronRight} from '../layout/icons';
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

function TaskTile({c}: {c: Card}) {
  const p = c.progress, done = p.state === 'done';
  return (
    <AppLink className={'tile' + (done ? ' tile-done' : '')} href={appHref(c.href)} data-task={c.id} data-cta={c.id} aria-label={c.cta + ': ' + c.title}>
      <span className="tile-art tile-art-ring" aria-hidden="true">
        <span className="tile-ringbox">
          <svg className="tile-ring" viewBox="0 0 120 120" focusable="false">
            <circle className="tile-ring-track" cx="60" cy="60" r="52" />
            {p.total > 0 && p.pct > 0 && <circle className="tile-ring-bar" cx="60" cy="60" r="52" transform="rotate(-90 60 60)" strokeDasharray={String(Math.round(2 * Math.PI * 52 * (p.total ? p.pct : 0) / 100 * 10) / 10) + ' ' + String(Math.round(2 * Math.PI * 52 * 10) / 10)} />}
          </svg>
          <span className="tile-pct">{p.total ? p.pct + '%' : '–'}</span>
        </span>
      </span>
      <span className="tile-scrim">
        <span className="tile-head"><h3 className="tile-title">{c.title}</h3><IconChevronRight /></span>
        <span className="tile-sub">{c.sub}</span>
        <span className="tile-why">{c.why}</span>
        {p.total > 0 ? (
          <>
            <ProgressBar label={c.title + ': ' + p.answered + ' of ' + p.total + ' answered'} isLabelHidden value={p.pct} max={100} variant={done ? 'success' : 'accent'} />
            <span className="tile-count"><b>{p.answered}</b> of {p.total} {c.kind === 'annotate' ? 'images finished' : 'answered'}{p.notSure ? ' · ' + p.notSure + ' not sure or skipped' : ''}</span>
          </>
        ) : <span className="tile-count">Nothing to do here yet.</span>}
        {c.lines && <span className="tile-lines">{c.lines.map(l => <span key={l.key}>{l.label}: {l.done} of {l.total}</span>)}</span>}
        <span className="tile-foot" data-measured={c.paceMeasured ? '1' : '0'}>{done ? 'All answered' : p.remaining > 0 ? c.leftText : ''}</span>
      </span>
    </AppLink>
  );
}

function ExploreTile({id, title, sub, purpose, href, cta, cover}: {id: string; title: string; sub: string; purpose: string; href: string; cta: string; cover?: string}) {
  return (
    <AppLink className="tile tile-explore" href={href} data-task={id} data-cta={id} aria-label={cta + ': ' + title}>
      <span className="tile-art">
        {cover ? <Thumb id={cover} alt="" width={480} height={360} className="tile-cover" /> : null}
        <span className="tile-tag" aria-hidden="true">{S.home.optional}</span>
      </span>
      <span className="tile-scrim">
        <span className="tile-head"><h3 className="tile-title">{title}</h3><IconChevronRight /></span>
        <span className="tile-sub">{sub}</span>
        <span className="tile-why">{purpose}</span>
      </span>
    </AppLink>
  );
}

export function Home() {
  const {user} = useAuth();
  const {overview: ov, error, loading, reload} = useShellData();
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

  const {api} = useAuth();
  const [covers, setCovers] = useState<string[]>([]);
  useEffect(() => {   // cover pictures come from the ordinary Browse list (the server never lists a blind photograph there)
    let alive = true;
    api.get<{items?: {id: string}[]}>('/api/browse', {limit: 6}).then(j => { if (alive) setCovers((j?.items ?? []).map(i => i.id)); }, () => { /* tiles simply have no picture */ });
    return () => { alive = false; };
  }, [api]);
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
        {list.map(c => <TaskTile key={c.id} c={c} />)}
        {S.home.explore.map((x, i) => <ExploreTile key={x.id} id={x.id} title={x.title} sub={x.sub} purpose={x.purpose} href={x.to} cta={x.cta} cover={covers[i]} />)}
        {user?.role === 'admin' && <ExploreTile id="team" title={S.home.team.title} sub={S.home.team.sub} purpose={S.home.team.purpose} href="/team.html" cta="Open the team page" />}
      </Pager>
    </div>
  );
}
