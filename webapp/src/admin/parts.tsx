import {useEffect, useRef, useState, type ReactNode} from 'react';
import {TabList, Tab as AstryxTab} from '@astryxdesign/core/TabList';
import {Table as AstryxTable, TableBody, TableCell, TableHeader, TableHeaderCell, TableRow} from '@astryxdesign/core/Table';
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
    <div className="ad-tabs">
      <TabList overflow="visible" role="tablist" aria-label={label} size="lg" value={value} onChange={onChange}>
        {tabs.map(t => <AstryxTab key={t.id} value={t.id} label={t.label} id={'tab-' + t.id} panelId={'panel-' + t.id} />)}
      </TabList>
    </div>
  );
}

/** A table of facts on a white card. Wide tables scroll sideways inside the card (the card can be reached with the keyboard). */
export function Table({head, rows, className = '', caption}: {head: (string | [string, string])[]; rows: ReactNode[][]; className?: string; caption?: string}) {
  return (
    <div className="ad-tablewrap" tabIndex={0} role="region" aria-label={caption}>
      <AstryxTable className={'ad-table ' + className} density="balanced" dividers="rows" textOverflow="wrap">
        <TableHeader><TableRow>{head.map((h, i) => <TableHeaderCell key={i} className={typeof h === 'string' ? '' : h[1]}>{typeof h === 'string' ? h : h[0]}</TableHeaderCell>)}</TableRow></TableHeader>
        <TableBody>{rows.map((r, i) => <TableRow key={i}>{r.map((c, j) => <TableCell key={j} className={head[j] && typeof head[j] !== 'string' ? (head[j] as [string, string])[1] : ''}>{c}</TableCell>)}</TableRow>)}</TableBody>
      </AstryxTable>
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
