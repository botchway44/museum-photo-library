import {useCallback, useEffect, useState} from 'react';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {FileInput} from '@astryxdesign/core/FileInput';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useAuth} from '../auth/AuthContext';
import {adminApi, type AdminUser, type AnnotateProgress, type PhotoSearchSettings} from '../api/endpoints';
import {TASK_INFO} from '../logic/home';
import {ago, cell, download, findRows, genPassword, pretty, progCell, randomBytes, stamp} from '../logic/adminLogic';
import {AdminOnly, Msg, Stat, Table, Tabs, useMessage} from './parts';
import {Ad} from '../strings';

const TABS = [{id: 'users', label: Ad.tabs.users}, {id: 'new', label: Ad.tabs.new}, {id: 'face', label: Ad.tabs.face}, {id: 'agree', label: Ad.tabs.agree}, {id: 'export', label: Ad.tabs.export},
  {id: 'search', label: Ad.tabs.search}, {id: 'package', label: Ad.tabs.package}];

/** Short column heads for the four review tasks (the full names are on the Team screen). */
const SHORT: Record<string, string> = {pair: 'Faces', label: 'Names', dup: 'Scans', alias: 'Spelling'};

export function AdminScreen() { return <AdminOnly><AdminBody /></AdminOnly>; }

type Rec = Record<string, unknown>;
const pickPassword = (r: Rec | null | undefined, sent: string): string => String((r && (r.initial_password || r.password || r.new_password)) || sent);

function AdminBody() {
  const {api} = useAuth();
  const ad = adminApi(api);
  const [tab, setTab] = useState('users');
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [progress, setProgress] = useState<Rec[]>([]);
  const [agreement, setAgreement] = useState<Rec[] | null | undefined>(undefined);
  const [ann, setAnn] = useState<AnnotateProgress | null | 'error'>(null);
  const [msg, say] = useMessage();
  const [secret, setSecret] = useState<{title: string; pw: string} | null>(null);
  const [confirmReset, setConfirmReset] = useState<AdminUser | null>(null);
  const [busy, setBusy] = useState('');

  const refresh = useCallback(async () => {
    ad.annotateProgress().then(setAnn, () => setAnn('error'));
    const [u, p, a] = await Promise.all([ad.users(), ad.progress().catch(() => null), ad.agreement().catch(() => null)]);
    setUsers(findRows(u) as unknown as AdminUser[]); setProgress(p ? findRows(p) : []); setAgreement(a ? findRows(a) : null);
  }, [api]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { refresh().catch(e => say(Ad.loadFail(e?.message ?? ''), true)); }, [refresh]);   // eslint-disable-line react-hooks/exhaustive-deps

  /** A random password can, rarely, contain a short part of the person's name and be refused by the policy: draw a new one (max 5 tries). */
  async function withFreshPassword(send: (pw: string) => Promise<Rec>): Promise<{resp: Rec; pw: string}> {
    for (let tries = 0; ; tries++) {
      const pw = genPassword(randomBytes);
      try { return {resp: await send(pw), pw}; } catch (e) { if ((e as {code?: string})?.code === 'weak_password' && tries < 4) continue; throw e; }
    }
  }
  const progFor = (u: AdminUser) => {
    const row = progress.find(p => String(p.user_id ?? p.id) === String(u.id) || p.username === u.username);
    return (row ? (row.tasks ?? row) : null) as Record<string, {done?: number; total?: number; skipped?: number}> | null;
  };

  async function doReset(u: AdminUser) {
    setConfirmReset(null); setBusy('reset:' + u.username);
    try {
      const x = await withFreshPassword(pw => ad.resetPassword(u.id, {password: pw}));
      setSecret({title: Ad.newPwFor(u.username), pw: pickPassword(x.resp, x.pw)}); say(Ad.resetDone(u.username)); await refresh();
    } catch (e) { say(Ad.resetFail((e as Error).message), true); } finally { setBusy(''); }
  }
  async function toggle(u: AdminUser) {
    setBusy('dis:' + u.username);
    try { await ad.setDisabled(u.id, !u.disabled); say((u.disabled ? 'Enabled ' : 'Disabled ') + u.username + '.'); await refresh(); } catch (e) { say(Ad.changeFail((e as Error).message), true); } finally { setBusy(''); }
  }
  const dl = (fn: () => Promise<string>, name: string, ok: string = Ad.exported) => () => fn().then(t => { download(name, t); say(ok); }, e => say(Ad.exportFail((e as Error).message), true));

  let body;
  if (tab === 'users') {
    body = users.length === 0 ? <p className="kiosk-soft">No users yet.</p> : (
      <Table caption={Ad.tabs.users} className="users-table" head={['Person', 'Role and status', 'Last sign-in', ...TASK_INFO.map(t => SHORT[t.id]), 'Actions']}
        rows={users.map(u => { const pg = progFor(u); return [
          <span key="u" data-user={u.username}><b>{u.username}</b>{u.display_name && u.display_name !== u.username ? <span className="ad-sub">{u.display_name}</span> : null}</span>,
          <span key="s" className="ad-stack"><span className={'ad-pill' + (u.role === 'admin' ? ' admin' : '')}>{u.role}</span><span className={'ad-pill' + (u.disabled ? ' off' : '')}>{u.disabled ? 'disabled' : 'active'}</span>{u.must_change ? <span className="ad-pill">must change password</span> : null}</span>,
          <span key="l" title={u.last_login_at ?? ''}>{ago(u.last_login_at, Date.now())}</span>, ...TASK_INFO.map(t => progCell(pg && pg[t.id])),
          <span key="a" className="ad-stack">
            <Button label={Ad.reset} aria-label={Ad.resetFor(u.username)} variant="secondary" size="lg" isDisabled={busy === 'reset:' + u.username} onClick={() => setConfirmReset(u)} />
            <Button label={u.disabled ? 'Enable' : 'Disable'} aria-label={(u.disabled ? 'Enable ' : 'Disable ') + u.username} variant="secondary" size="lg" isDisabled={busy === 'dis:' + u.username} onClick={() => void toggle(u)} />
          </span>]; })} />
    );
  } else if (tab === 'new') {
    body = <NewUser onCreate={async (name, disp, role) => {
      try {
        const x = await withFreshPassword(pw => ad.createUser({username: name, display_name: disp || name, role, password: pw}));
        setSecret({title: Ad.pwFor(name), pw: pickPassword(x.resp, x.pw)}); say('Created ' + name + '.'); await refresh(); return true;
      } catch (e) { say(Ad.createFail((e as Error).message), true); return false; }
    }} say={say} />;
  } else if (tab === 'face') {
    body = <FaceProgress ann={ann} dl={dl} />;
  } else if (tab === 'agree') {
    body = agreement === undefined ? <p className="kiosk-soft">Loading…</p> : agreement === null ? <p className="kiosk-error" role="alert">{Ad.agreeFail}</p> : <GenericTable rows={agreement} empty={Ad.agreeEmpty} />;
  } else if (tab === 'export') {
    body = (
      <>
        <p className="kiosk-soft">{Ad.exportHelp}</p>
        <div className="ad-actions">
          <Button label={Ad.dl.safe} id="btn-export" variant="primary" size="lg" onClick={dl(() => ad.exportCsv(true), 'review_decisions_' + stamp() + '_excel_safe.csv')} />
          <Button label={Ad.dl.raw} id="btn-export-raw" variant="secondary" size="lg" onClick={dl(() => ad.exportCsv(false), 'review_decisions_' + stamp() + '.csv')} />
        </div>
      </>
    );
  } else if (tab === 'search') {
    body = <PhotoSearchSection say={say} />;
  } else {
    body = <ImportSection say={say} />;
  }

  return (
    <div className="ad" id="admin-content">
      <Tabs tabs={TABS} value={tab} onChange={setTab} label="Admin sections" />
      <section className="ad-panel" role="tabpanel" id={'panel-' + tab} aria-labelledby={'tab-' + tab}>{body}</section>
      <Msg m={msg} />

      <AlertDialog isOpen={!!confirmReset} onOpenChange={o => { if (!o) setConfirmReset(null); }} title={Ad.resetTitle(confirmReset?.username ?? '')} description={Ad.resetAsk}
        actionLabel={Ad.reset} actionVariant="primary" onAction={() => { if (confirmReset) void doReset(confirmReset); }} />
      <Dialog isOpen={!!secret} onOpenChange={o => { if (!o) setSecret(null); }} width={520}>
        <DialogHeader title={secret?.title ?? ''} onOpenChange={o => { if (!o) setSecret(null); }} />
        <div className="kiosk-dialog" id="secret-box" role="alert">
          <p>{Ad.secretHelp}</p>
          <div className="ad-secret" id="secret-value" tabIndex={0}>{secret?.pw}</div>
          <div className="kiosk-actions">
            <Button label="Copy" id="secret-copy" variant="secondary" size="lg" onClick={() => { const t = secret?.pw ?? ''; if (navigator.clipboard?.writeText) navigator.clipboard.writeText(t).then(() => say('Copied.'), () => say(Ad.copyByHand, true)); else say(Ad.copyByHand, true); }} />
            <Button label={Ad.secretHide} id="secret-close" variant="primary" size="lg" onClick={() => setSecret(null)} />
          </div>
        </div>
      </Dialog>
    </div>
  );
}

function GenericTable({rows, empty}: {rows: Rec[]; empty: string}) {
  if (!rows.length) return <p className="kiosk-soft">{empty}</p>;
  const cols: string[] = [];
  rows.forEach(r => Object.keys(r).forEach(k => { if (!cols.includes(k)) cols.push(k); }));
  return <Table caption="Table" head={cols.map(pretty)} rows={rows.map(r => cols.map(c => cell(r[c])))} />;
}

function NewUser({onCreate, say}: {onCreate(name: string, display: string, role: string): Promise<boolean>; say(t: string, bad?: boolean): void}) {
  const [name, setName] = useState(''), [disp, setDisp] = useState(''), [role, setRole] = useState('reviewer'), [busy, setBusy] = useState(false);
  const submit = async () => {
    const n = name.trim().toLowerCase();
    if (!/^[a-z0-9._-]{3,32}$/.test(n)) { say(Ad.badUsername, true); return; }
    setBusy(true);
    const ok = await onCreate(n, disp.trim(), role);
    setBusy(false);
    if (ok) { setName(''); setDisp(''); }
  };
  return (
    <form className="ad-form" id="new-user" noValidate onSubmit={ev => { ev.preventDefault(); void submit(); }}>
      <TextInput label={Ad.username} id="nu-username" value={name} onChange={setName} size="lg" autoComplete="off" />
      <TextInput label={Ad.display} id="nu-display" value={disp} onChange={setDisp} size="lg" autoComplete="off" />
      <p className="kiosk-label">{Ad.role}</p>
      <SegmentedControl label={Ad.role} value={role} layout="fill" size="lg" onChange={v => setRole(String(v))}>
        <SegmentedControlItem value="reviewer" label="Reviewer" />
        <SegmentedControlItem value="admin" label="Admin" />
      </SegmentedControl>
      <p className="kiosk-soft">{Ad.newHelp}</p>
      <Button label={Ad.create} id="nu-submit" type="submit" variant="primary" size="lg" isDisabled={busy} />
    </form>
  );
}

function FaceProgress({ann, dl}: {ann: AnnotateProgress | null | 'error'; dl: (fn: () => Promise<string>, name: string, ok?: string) => () => void}) {
  const {api} = useAuth();
  const ad = adminApi(api);
  if (ann === null) return <p className="kiosk-soft">Loading…</p>;
  if (ann === 'error') return <p className="kiosk-error" role="alert">{Ad.annFail}</p>;
  if (!ann.available) return <p className="kiosk-soft">{Ad.annNone}</p>;
  const annCell = (p?: {done?: number; total?: number; skipped?: number}) => (p ? (p.done || 0) + '/' + (p.total || 0) + (p.skipped ? ' (' + p.skipped + ' skipped)' : '') : '0/0');
  const head = ['Username', 'Blind images done', 'Assisted images done', ...(ann.n_groups ? ['Groups set images done'] : []), 'Unlocked blind images', 'Last change', 'Download'];
  const rows = (ann.users ?? []).map(u => {
    const kinds: [string, string, string][] = [['blind', 'blind', 'pilot'], ['assisted', 'assisted', 'pilot'], ...(ann.n_groups ? [['groups', 'assisted', 'groups'] as [string, string, string]] : [])];
    return [<span key="u" data-user={u.username}>{u.username}</span>, annCell(u.blind), annCell(u.assisted), ...(ann.n_groups ? [annCell(u.groups)] : []), String(u.unlocked || 0), u.last_update || 'never',
      <span key="d" className="ad-rowbtns">{kinds.flatMap(([label, mode, set]) => [true, false].map(safe => (
        <Button key={label + safe} label={label + (safe ? ' (Excel safe)' : ' raw')} aria-label={'Download ' + label + ' annotations of ' + u.username + (safe ? ' for Excel (safe)' : ' as raw CSV for scripts')} variant="secondary" size="lg"
          onClick={dl(() => ad.annotateExport(u.username, mode, safe, set), 'face_annotations_' + u.username + '_' + label + (safe ? '_excel_safe' : '') + '.csv', 'Exported ' + label + ' annotations of ' + u.username + '.')} />)))}</span>];
  });
  return (
    <>
      <Table caption={Ad.tabs.face} head={head} rows={rows} />
      <p className="kiosk-soft">{Ad.annHelp}</p>
      <p className="kiosk-soft" id="ann-export-note"><b>Privacy note:</b> {Ad.annPrivacy}</p>
      <div className="ad-actions">
        <Button label={Ad.annDl.comb} id="btn-ann-combined" variant="primary" size="lg" onClick={dl(() => ad.annotateExportCombined(true), 'face_annotations_combined_' + stamp() + '_excel_safe.csv')} />
        <Button label={Ad.annDl.combRaw} id="btn-ann-combined-raw" variant="secondary" size="lg" onClick={dl(() => ad.annotateExportCombined(false), 'face_annotations_combined_' + stamp() + '.csv')} />
        <Button label={Ad.annDl.sug} id="btn-ann-sug" variant="secondary" size="lg" isDisabled={!ann.suggestions} onClick={dl(() => ad.annotateSuggestions(true), 'suggestion_answers_' + stamp() + '_excel_safe.csv')} />
        <Button label={Ad.annDl.sugRaw} id="btn-ann-sug-raw" variant="secondary" size="lg" isDisabled={!ann.suggestions} onClick={dl(() => ad.annotateSuggestions(false), 'suggestion_answers_' + stamp() + '.csv')} />
      </div>
      <p className="kiosk-soft">{Ad.sugHelp}</p>
    </>
  );
}

function PhotoSearchSection({say}: {say(t: string, bad?: boolean): void}) {
  const {api} = useAuth();
  const ad = adminApi(api);
  const [v, setV] = useState<PhotoSearchSettings | null>(null);
  const [ask, setAsk] = useState(false), [busy, setBusy] = useState(false);
  useEffect(() => { ad.photoSearchSettings().then(setV, () => say(Ad.psLoadFail, true)); }, [api]);   // eslint-disable-line react-hooks/exhaustive-deps
  const apply = async (want: boolean) => {
    setBusy(true);
    try { const r = await ad.setPhotoSearch(want); setV(r); say('Photo search is now ' + (r.enabled ? 'on' : 'off') + '.'); } catch (e) { say(Ad.psFail((e as Error).message), true); } finally { setBusy(false); }
  };
  if (!v) return <p className="kiosk-soft">Loading…</p>;
  const disabled = busy || (!v.enabled && !v.env_flag);
  return (
    <>
      <p className="kiosk-callout" id="ps-approval"><b>{Ad.psApproval}</b> {Ad.psHelp}</p>
      <div className="ad-stats" id="ps-state" aria-live="polite">
        <Stat id="ps-env" value={v.env_flag ? 'set' : 'not set'} label="server setting REVIEW_PHOTO_SEARCH=1" />
        <Stat id="ps-switch" value={v.enabled ? 'on' : 'off'} label="switch on this page" />
        <Stat id="ps-effective" value={v.effective ? 'ON for reviewers' : 'OFF (not found)'} label="result" />
        <Stat id="ps-engine" value={v.engine?.available ? 'installed' : 'missing'} label={'face model on the server' + (v.engine && !v.engine.available && v.engine.reason ? ': ' + v.engine.reason : '')} />
        <Stat id="ps-gallery" value={v.gallery?.available ? String(v.gallery.faces) : 'none'} label={'faces in the gallery' + (v.gallery && !v.gallery.available && v.gallery.reason ? ': ' + v.gallery.reason : '')} />
      </div>
      {!v.enabled && !v.env_flag && <p className="kiosk-soft" id="ps-needenv">{Ad.psNeedEnv}</p>}
      <div><Button label={v.enabled ? 'Switch off' : 'Switch on'} id="ps-toggle" variant="primary" size="lg" isDisabled={disabled} onClick={() => (v.enabled ? void apply(false) : setAsk(true))} /></div>
      <AlertDialog isOpen={ask} onOpenChange={setAsk} title={Ad.psConfirmTitle} description={Ad.psConfirm} actionLabel="Switch on" actionVariant="primary" onAction={() => { setAsk(false); void apply(true); }} />
    </>
  );
}

function ImportSection({say}: {say(t: string, bad?: boolean): void}) {
  const {api} = useAuth();
  const ad = adminApi(api);
  const [file, setFile] = useState<File | null>(null);
  const [force, setForce] = useState(false), [busy, setBusy] = useState(false), [result, setResult] = useState<{text: string; bad: boolean} | null>(null);
  const [pkg, setPkg] = useState<{package_id: string | null; counts?: Record<string, number>} | null>(null);
  useEffect(() => { api.packageInfo().then(setPkg, () => setPkg(null)); }, [api, result]);
  const submit = async () => {
    const f = file;
    if (!f) { setResult({text: Ad.chooseZip, bad: true}); return; }
    setBusy(true); setResult({text: 'Uploading…', bad: false});
    try { const r = await ad.importPackage(f, force); setResult({text: 'Imported package ' + (r?.package_id ?? '') + '.', bad: false}); setFile(null); say('Package imported.'); }
    catch (e) { setResult({text: 'Import failed: ' + (e as Error).message, bad: true}); } finally { setBusy(false); }
  };
  return (
    <form className="ad-form" id="pkg-form" noValidate onSubmit={ev => { ev.preventDefault(); void submit(); }}>
      <p id="pkg-current" className="kiosk-soft">{pkg?.package_id ? Ad.pkgNow(pkg.package_id) : Ad.pkgNone}</p>
      <div id="pkg-file"><FileInput label={Ad.pkgFile} accept=".zip,application/zip" value={file} onChange={f => setFile(f instanceof File ? f : null)} width="100%" /></div>
      <div id="pkg-force"><CheckboxInput label={Ad.pkgForce} value={force} onChange={v => setForce(v === true)} /></div>
      <p className={result?.bad ? 'kiosk-error' : 'kiosk-soft'} id="pkg-result" role="status">{result?.text ?? ''}</p>
      <div><Button label={Ad.pkgImport} id="pkg-submit" type="submit" variant="primary" size="lg" isDisabled={busy} /></div>
    </form>
  );
}
