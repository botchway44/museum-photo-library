import {Fragment, useCallback, useEffect, useState, type ReactNode} from 'react';
import {Link, useLocation, useNavigate} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {Table as AstryxTable, TableBody, TableCell, TableHeader, TableHeaderCell, TableRow} from '@astryxdesign/core/Table';
import {useAuth} from '../auth/AuthContext';
import {policyDoc, type PolicyBlock, type PolicyDoc, type PolicyRun} from '../api/endpoints';
import {P} from '../strings';

/** Runs of text (plain, bold, code) as React text nodes. Nothing here is ever parsed as markup. */
function Runs({runs}: {runs: PolicyRun[]}) {
  return <>{runs.map((r, i) => r.c ? <code key={i}>{r.t}</code> : r.b ? <strong key={i}>{r.t}</strong> : <Fragment key={i}>{r.t}</Fragment>)}</>;
}

const plain = (runs: PolicyRun[]) => runs.map(r => r.t).join('');

function PolicyTable({block, n, of}: {block: Extract<PolicyBlock, {type: 'table'}>; n: number; of: number}) {
  const label = P.tableLabel(n, of, block.head.map(plain).join(', '));
  return (
    <div className="pol-tablewrap" tabIndex={0} role="region" aria-label={label}>
      <AstryxTable className="pol-table" density="balanced" dividers="rows" textOverflow="wrap">
        <TableHeader><TableRow>{block.head.map((h, i) => <TableHeaderCell key={i}><Runs runs={h} /></TableHeaderCell>)}</TableRow></TableHeader>
        <TableBody>{block.rows.map((r, i) => <TableRow key={i}>{r.map((c, j) => <TableCell key={j}><Runs runs={c} /></TableCell>)}</TableRow>)}</TableBody>
      </AstryxTable>
    </div>
  );
}

function Blocks({blocks}: {blocks: PolicyBlock[]}) {
  const tables = blocks.filter(b => b.type === 'table').length;
  let t = 0;
  return (
    <>
      {blocks.map((b, i): ReactNode => {
        switch (b.type) {
          case 'h': { const H = ('h' + Math.min(Math.max(b.level, 2), 4)) as 'h2' | 'h3' | 'h4'; return <H key={i} id={b.id} tabIndex={-1}><Runs runs={b.runs} /></H>; }
          case 'p': return <p key={i}><Runs runs={b.runs} /></p>;
          case 'ul': return <ul key={i}>{b.items.map((it, j) => <li key={j}><Runs runs={it} /></li>)}</ul>;
          case 'ol': return <ol key={i}>{b.items.map((it, j) => <li key={j}><Runs runs={it} /></li>)}</ol>;
          case 'table': return <PolicyTable key={i} block={b} n={++t} of={tables} />;
          default: return null;
        }
      })}
    </>
  );
}

/** The written labelling rules, as a page of the app. The text comes from /api/annotate/policy.json as structured data. */
export function Policy() {
  const {api} = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [doc, setDoc] = useState<PolicyDoc | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    setFailed(false); setDoc(null);
    policyDoc(api).then(setDoc, (e: {status?: number}) => { if (e?.status === 404) setDoc({blocks: []}); else setFailed(true); });
  }, [api]);
  useEffect(() => { load(); }, [load]);
  // the same photograph again: Back goes to the history entry before this one; a bookmark or a new tab goes to the Face labelling screen
  const back = () => { if (loc.key !== 'default') nav(-1); else nav('/annotate'); };
  // the h2 headings; a policy whose only h2 is its own title (the h3s are then the sections) lists the h3s instead
  const heads = (doc?.blocks ?? []).filter((b): b is Extract<PolicyBlock, {type: 'h'}> => b.type === 'h');
  const toc = heads.filter(b => b.level === 2).length > 1 ? heads.filter(b => b.level === 2) : heads.filter(b => b.level === 3);
  const go = (id: string) => (ev: React.MouseEvent) => {
    ev.preventDefault();   // no history entry for a jump inside the page
    const el = document.getElementById(id);
    if (el) { el.scrollIntoView({block: 'start'}); el.focus({preventScroll: true}); }
  };
  return (
    <div className="pol">
      <div className="pol-head">
        <Button label={P.back} id="pol-back" variant="secondary" size="lg" aria-label={P.backLabel} onClick={back} />
        <h1 className="kiosk-title" id="pol-title">{P.title}</h1>
      </div>
      {!doc && !failed && <p role="status" className="kiosk-soft">{P.loading}</p>}
      {failed && <div role="alert" id="pol-error"><p className="kiosk-error">{P.failed}</p><Button label={P.retry} variant="primary" size="lg" onClick={load} /></div>}
      {doc && doc.blocks.length === 0 && (
        <div className="pol-empty" id="pol-empty"><p><strong>{P.none}</strong></p><p>{P.noneHint}</p></div>
      )}
      {doc && doc.blocks.length > 0 && (
        <>
          {doc.sha256 && <p className="kiosk-soft" id="pol-version">{P.version(doc.sha256)}</p>}
          {toc.length > 1 && (
            <nav className="pol-toc" aria-label={P.contents}>
              <h2 className="pol-toc-h">{P.contents}</h2>
              <ol>{toc.map(h => <li key={h.id}><Link to={{hash: h.id}} onClick={go(h.id)} replace>{plain(h.runs)}</Link></li>)}</ol>
            </nav>
          )}
          <article className="pol-body" aria-labelledby="pol-title"><Blocks blocks={doc.blocks} /></article>
        </>
      )}
    </div>
  );
}
