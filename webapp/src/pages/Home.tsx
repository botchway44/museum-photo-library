import {useEffect, useRef} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {cards, EXPLORE_INFO, pickContinue, sessionText, type Card} from '../logic/home';
import {IconChevronRight} from '../layout/icons';
import {Pager} from './Pager';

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
    <a className={'tile' + (done ? ' tile-done' : '')} href={c.href} data-task={c.id} data-cta={c.id} aria-label={c.cta + ': ' + c.title}>
      <span className="tile-art" aria-hidden="true"><span className="tile-pct">{p.total ? p.pct + '%' : '–'}</span></span>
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
    </a>
  );
}

function ExploreTile({id, title, sub, purpose, href, cta}: {id: string; title: string; sub: string; purpose: string; href: string; cta: string}) {
  return (
    <a className="tile tile-explore" href={href} data-task={id} data-cta={id} aria-label={cta + ': ' + title}>
      <span className="tile-art" aria-hidden="true"><span className="tile-tag">Optional</span></span>
      <span className="tile-scrim">
        <span className="tile-head"><h3 className="tile-title">{title}</h3><IconChevronRight /></span>
        <span className="tile-sub">{sub}</span>
        <span className="tile-why">{purpose}</span>
      </span>
    </a>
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
              <Button label={go.label + ' →'} id="btn-continue" href={go.href} variant="primary" size="lg" />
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
        {EXPLORE_INFO.map(x => <ExploreTile key={x.id} id={x.id} title={x.title} sub={x.sub} purpose={x.purpose} href={'/' + (x.id === 'browse' ? 'browse' : x.id) + '.html'} cta={x.title} />)}
        {user?.role === 'admin' && <ExploreTile id="team" title="Team progress" sub="Administrators" purpose="See how far each reviewer has got, where reviewers agree, and download the answers." href="/team.html" cta="Open the team page" />}
      </Pager>
    </div>
  );
}
