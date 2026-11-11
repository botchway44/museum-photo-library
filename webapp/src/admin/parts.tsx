import {useEffect, useRef, useState, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';

/** Admin-only gate: a reviewer who opens an admin address sees one plain sentence (the server refuses the data anyway). */
export function AdminOnly({children}: {children: ReactNode}) {
  const {user} = useAuth();
  if (user?.role !== 'admin') return <div className="kiosk-center"><p className="kiosk-error" role="alert" id="denied">This page is for administrators only.</p></div>;
  return <>{children}</>;
}

export interface Tab { id: string; label: string }
/** One section at a time (the page never scrolls; the section's own panel does when it must). */
export function Tabs({tabs, value, onChange, label}: {tabs: Tab[]; value: string; onChange(id: string): void; label: string}) {
  return (
    <nav className="ad-tabs" aria-label={label}>
      {tabs.map(t => <Button key={t.id} label={t.label} id={'tab-' + t.id} size="lg" variant={t.id === value ? 'primary' : 'secondary'} aria-pressed={t.id === value} onClick={() => onChange(t.id)} />)}
    </nav>
  );
}

export function Table({head, rows, className = '', caption}: {head: (string | [string, string])[]; rows: ReactNode[][]; className?: string; caption?: string}) {
  return (
    <div className="ad-tablewrap" tabIndex={0} role="region" aria-label={caption}>
      <table className={'ad-table ' + className}>
        <thead><tr>{head.map((h, i) => <th key={i} scope="col" className={typeof h === 'string' ? '' : h[1]}>{typeof h === 'string' ? h : h[0]}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={head[j] && typeof head[j] !== 'string' ? (head[j] as [string, string])[1] : ''}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export function Stat({value, label, id}: {value: string | number; label: string; id?: string}) {
  return <div className="ad-stat" id={id}><b>{value}</b><span>{label}</span></div>;
}

/** A short line that says what just happened (and clears itself). */
export function useMessage(): [{text: string; bad: boolean} | null, (text: string, bad?: boolean) => void] {
  const [m, setM] = useState<{text: string; bad: boolean} | null>(null);
  const t = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(t.current), []);
  return [m, (text, bad = false) => { setM({text, bad}); clearTimeout(t.current); if (!bad) t.current = setTimeout(() => setM(null), 6000); }];
}
export function Msg({m}: {m: {text: string; bad: boolean} | null}) {
  return <p className={'ad-msg' + (m?.bad ? ' bad' : '')} role={m?.bad ? 'alert' : 'status'} aria-live="polite" id="msg">{m?.text ?? ''}</p>;
}
