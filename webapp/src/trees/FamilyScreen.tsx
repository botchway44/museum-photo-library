import {useEffect, useState} from 'react';
import {Navigate, useNavigate, useParams, useSearchParams} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {TabList, Tab as AstryxTab} from '@astryxdesign/core/TabList';
import {useOverlays} from '../layout/Overlays';
import {F} from '../strings';
import {FamilyTab} from './FamilyTab';
import {HierarchyTab} from './HierarchyTab';
import {PersonPicker} from './PersonPicker';
import {PictureTab} from './PictureTab';
import {useKnownNames} from './RelForm';
import {fold} from '../names/nameMatch';

export const TABS = ['hierarchy', 'picture', 'tree'] as const;
type Tab = typeof TABS[number];

/** One Family screen with three tabs (Collection, Looks closer to, Family tree) and one person picker shared by the last two (kept in the address as ?person=). */
export function FamilyScreen() {
  const {tab} = useParams();
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const overlays = useOverlays();
  const names = useKnownNames();
  const [pick, setPick] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  // an old or hand-made address may carry the internal key ("p:alexander warren"): show the real name from the list instead
  const raw = sp.get('person') ?? '';
  const person = /^p:/i.test(raw) ? (names?.find(n => fold(n.name) === fold(raw.replace(/^p:/i, '')))?.name ?? raw.replace(/^p:/i, '')) : raw;
  useEffect(() => {
    overlays.setShortcuts(() => [{h: 'Family', rows: [['Tab', 'Move between people, pictures and lines'], ['Enter', 'Open the person, picture or relationship'], ['Esc', 'Close a window']]}]);
    return () => overlays.setShortcuts(null);
  }, [overlays]);
  if (!tab) return <Navigate to={'/family/tree' + (sp.toString() ? '?' + sp.toString() : '')} replace />;
  if (!(TABS as readonly string[]).includes(tab)) return <Navigate to="/family/tree" replace />;
  const t = tab as Tab;
  const to = (x: Tab, p?: string) => '/family/' + x + (p ? '?person=' + encodeURIComponent(p) : person ? '?person=' + encodeURIComponent(person) : '');
  const setPerson = (n: string) => { const q = new URLSearchParams(); if (n) q.set('person', n); setSp(q, {replace: false}); };
  return (
    <div className="fy" id="family-screen">
      <div className="ex-bar">
        <TabList overflow="visible" role="tablist" aria-label={F.tabsLabel} size="lg" value={t} onChange={x => nav(to(x as Tab))}>
          {TABS.map(x => <AstryxTab key={x} value={x} label={F.tabs[x]} id={'tab-' + x} panelId="fam-panel" />)}
        </TabList>
        {t !== 'hierarchy' && <Button label={person ? F.person + ': ' + person : F.choosePerson} id="btn-person" variant="secondary" size="lg" aria-haspopup="dialog" onClick={() => setPick(true)} />}
        <span className="fy-slot" ref={setSlot} />
      </div>
      <div className="fy-body" role="tabpanel" id="fam-panel" aria-labelledby={'tab-' + t}>
        {t === 'hierarchy' && <HierarchyTab onPerson={(n, x) => nav(to(x, n))} />}
        {t === 'picture' && <PictureTab person={person} slot={slot} />}
        {t === 'tree' && <FamilyTab slot={slot} person={person} names={names} setPerson={setPerson} goPicture={n => nav(to('picture', n))} />}
      </div>
      <PersonPicker open={pick} names={names} current={person} onClose={() => setPick(false)} onPick={setPerson} />
    </div>
  );
}
