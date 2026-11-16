import {useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {useAuth} from '../auth/AuthContext';
import {adminApi, type TeamData, type TeamUser} from '../api/endpoints';
import {TASK_INFO, percent, taskProgress} from '../logic/home';
import {ago, download, pctText, stamp} from '../logic/adminLogic';
import {AdminOnly, Msg, Stat, Table, Tabs, useMessage} from './parts';
import {T} from '../strings';

const TABS = [{id: 'overview', label: T.tabs.overview}, {id: 'coverage', label: T.tabs.coverage}, {id: 'progress', label: T.tabs.progress}, {id: 'agree', label: T.tabs.agree},
  {id: 'controls', label: T.tabs.controls}, {id: 'download', label: T.tabs.download}];

export function TeamScreen() { return <AdminOnly><TeamBody /></AdminOnly>; }

function ProgressCell({p}: {p?: {done?: number; total?: number; skipped?: number}}) {
  const pr = taskProgress(p);
  if (!pr.total) return <>n/a</>;
  return <span className="ad-prog" data-answered={pr.answered}>{pr.answered} / {pr.total}{pr.notSure ? ' (' + Math.round(100 * pr.notSure / Math.max(1, pr.answered)) + '% not sure)' : ''}<ProgressBar label={pr.answered + ' of ' + pr.total} isLabelHidden value={pr.pct} max={100} variant="accent" /></span>;
}

function TeamBody() {
  const {api} = useAuth();
  const ad = adminApi(api);
  const [data, setData] = useState<TeamData | null>(null);
  const [err, setErr] = useState('');
  const [tab, setTab] = useState('overview');
  const [msg, say] = useMessage();
  useEffect(() => { ad.team().then(setData, e => setErr(e?.message ?? 'error')); }, [api]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <div className="kiosk-center"><p className="kiosk-error" role="alert">{T.loadFail(err)}</p></div>;
  if (!data) return <p className="kiosk-loading" role="status">Loading…</p>;
  const hasAnn = !!data.annotate;

  const dl = (fn: () => Promise<string>, name: string) => () => fn().then(t => { download(name + '_' + stamp() + '.csv', t); say(T.exported); }, e => say(T.exportFail(e?.message ?? ''), true));

  let body;
  if (tab === 'overview') {
    const users = data.users, active = users.filter(u => u.last_active_at).length;
    let total = 0;
    TASK_INFO.forEach(t => { total += data.tasks[t.id]?.answers || 0; });
    body = (
      <div className="ad-stats" id="overview">
        <Stat id="st-accounts" value={users.filter(u => !u.disabled).length} label="active accounts" />
        <Stat id="st-active" value={active} label="people who have answered something" />
        <Stat id="st-answers" value={total} label="answers in the four review tasks" />
        {TASK_INFO.map(t => { const d = data.tasks[t.id] ?? {answers: 0, reviewers: 0, total: 0}; return <Stat key={t.id} id={'st-' + t.id} value={d.answers ?? 0} label={t.title + ' – answers by ' + (d.reviewers ?? 0) + ((d.reviewers ?? 0) === 1 ? ' person' : ' people') + ' (' + (d.total ?? 0) + ' items)'} />; })}
      </div>
    );
  } else if (tab === 'coverage') {
    body = (
      <>
        <p className="kiosk-soft">{T.coverageHelp}</p>
        <Table caption={T.tabs.coverage} className="coverage-table" head={['Task', ['Items', 'num'], ['No answers', 'num'], ['One person', 'num'], ['Two or more people', 'num'], ['Share with two or more', 'num']]}
          rows={TASK_INFO.map(t => { const c = data.coverage?.[t.id] ?? {total: 0, zero: 0, one: 0, two_plus: 0}; return [t.title, c.total, c.zero, c.one, c.two_plus, c.total ? percent(c.two_plus, c.total) + '%' : 'n/a']; })} />
      </>
    );
  } else if (tab === 'progress') {
    const now = Date.now();
    const head: (string | [string, string])[] = ['Reviewer', 'Role', 'Last active', ...TASK_INFO.map(t => [t.title, 'num'] as [string, string])];
    if (hasAnn) head.push(['Face labelling images', 'num']);
    const rows = data.users.map((u: TeamUser) => {
      const r: React.ReactNode[] = [<span key="n" data-user={u.username}>{u.username}{u.display_name && u.display_name !== u.username ? ' (' + u.display_name + ')' : ''}{u.disabled ? <span className="ad-pill off"> disabled</span> : null}</span>, u.role, <span key="l" title={u.last_active_at ?? ''}>{ago(u.last_active_at, now)}</span>,
        ...TASK_INFO.map(t => <ProgressCell key={t.id} p={u.tasks[t.id]} />)];
      if (hasAnn) { let done = 0, total = 0; (u.annotate ?? []).forEach(s => { done += s.complete; total += s.total; }); r.push(<ProgressCell key="a" p={{total, done, skipped: 0}} />); }
      return r;
    });
    body = (
      <>
        <p className="kiosk-soft">{T.progressHelp}</p>
        {rows.length ? <Table caption={T.tabs.progress} head={head} rows={rows} /> : <p className="kiosk-soft">No accounts yet.</p>}
      </>
    );
  } else if (tab === 'agree') {
    const names: Record<string, string> = {all: 'All tasks together'};
    TASK_INFO.forEach(t => { names[t.id] = t.title; });
    const rows = (data.agreement ?? []).filter(r => r.n_overlap > 0);
    body = (
      <>
        <div className="ad-explain" id="agree-explain"><p><b>How to read this.</b> {T.agreeHelp1}</p><p>{T.agreeHelp2}</p></div>
        <div className="ad-stats" id="shared">{TASK_INFO.map(t => <Stat key={t.id} id={'sh-' + t.id} value={data.tasks[t.id]?.shared_items || 0} label={t.title + ' – items answered by two or more people'} />)}</div>
        {rows.length === 0 ? <p className="kiosk-soft" id="agree-none">{T.agreeNone}</p> : (
          <Table caption={T.tabs.agree} className="agreement-table" head={['Reviewers', 'Task', ['Items both answered', 'num'], ['Same answer', 'num'], ['Per cent the same', 'num'], ['Kappa', 'num']]}
            rows={rows.map(r => [r.reviewer_a + ' and ' + r.reviewer_b, names[r.task] || r.task, r.n_overlap, r.n_agree, pctText(r.pct_agreement), r.kappa === null || r.kappa === undefined ? (r.n_overlap < 10 ? 'too few items' : (r.note || 'n/a')) : String(r.kappa)])} />
        )}
      </>
    );
  } else if (tab === 'controls') {
    const per = data.controls?.per_reviewer ?? {}, names = Object.keys(per).sort();
    body = (
      <>
        <div className="ad-explain" id="ctl-explain"><p><b>What this is.</b> {T.ctl1}</p><p><b>How to read it.</b> {T.ctl2}</p></div>
        {!hasAnn || !names.length ? <p className="kiosk-soft" id="ctl-none">{hasAnn ? T.ctlNone : T.ctlNoTask}</p> : (
          <>
            <Table caption={T.tabs.controls} className="controls-table" head={['Reviewer', ['Control faces answered', 'num'], ['Accepted', 'num'], ['Accept rate', 'num'], ['Ordinary faces answered', 'num'], ['Accepted', 'num'], ['Accept rate', 'num']]}
              rows={[...names.map(n => [n, ...ctlRow(per[n])]), ...(data.controls?.overall ? [['Everyone', ...ctlRow(data.controls.overall)]] : [])]} />
            <p className="kiosk-soft">{T.ctlLow}</p>
          </>
        )}
      </>
    );
  } else {
    body = (
      <>
        <p className="kiosk-soft">{T.downloadHelp}</p>
        <div className="ad-actions">
          <Button label={T.dl.safe} id="btn-export" variant="primary" size="lg" onClick={dl(() => ad.exportCsv(true), 'review_decisions_excel_safe')} />
          <Button label={T.dl.raw} id="btn-export-raw" variant="secondary" size="lg" onClick={dl(() => ad.exportCsv(false), 'review_decisions')} />
          <Button label={T.dl.sug} id="btn-sug" variant="secondary" size="lg" isDisabled={!hasAnn} onClick={dl(() => ad.annotateSuggestions(true), 'suggestion_answers_excel_safe')} />
          <Button label={T.dl.comb} id="btn-comb" variant="secondary" size="lg" isDisabled={!hasAnn} onClick={dl(() => ad.annotateExportCombined(true), 'face_annotations_combined_excel_safe')} />
          <Button label={T.dl.rel} id="btn-rel" variant="secondary" size="lg" onClick={dl(() => ad.relationshipsCsv(), 'family_relationships_excel_safe')} />
        </div>
      </>
    );
  }

  return (
    <div className="ad" id="team-content">
      <p className="kiosk-soft">{T.counts}</p>
      <Tabs tabs={TABS} value={tab} onChange={setTab} label="Team sections" />
      <section className="ad-panel" role="tabpanel" id={'panel-' + tab} aria-labelledby={'tab-' + tab}>{body}</section>
      <Msg m={msg} />
    </div>
  );
}

function ctlRow(d: {control_n: number; control_accepted: number; control_rate: number | null; regular_n: number; regular_accepted: number; regular_rate: number | null}) {
  return [d.control_n, d.control_accepted, <span key="c" className={d.control_n < 10 ? 'low' : ''}>{pctText(d.control_rate)}</span>, d.regular_n, d.regular_accepted, pctText(d.regular_rate)];
}
