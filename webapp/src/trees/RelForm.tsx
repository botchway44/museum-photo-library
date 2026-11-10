import {useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useAuth} from '../auth/AuthContext';
import {NameCombobox} from '../names/NameCombobox';
import {fold, tidy, type KnownName} from '../names/nameMatch';
import {KINDS, relSentence, type FLink} from '../logic/trees';
import {F} from '../strings';

/** Known names (GET /api/names), loaded once per screen. */
export function useKnownNames(): KnownName[] | null {
  const {api} = useAuth();
  const [names, setNames] = useState<KnownName[] | null>(null);
  useEffect(() => { let alive = true; api.names().then(j => { if (alive) setNames(j?.names ?? []); }, () => { if (alive) setNames([]); }); return () => { alive = false; }; }, [api]);
  return names;
}
const isKnown = (list: KnownName[], t: string) => { const f = fold(t); return !!f && list.some(n => fold(n.name) === f); };

/** The popup to PROPOSE a relationship between two known people. Both names use the name combobox (plain list; never a computer suggestion). */
export function RelForm({open, a0, names, onClose, onSaved}: {open: boolean; a0?: string; names: KnownName[] | null; onClose(): void; onSaved(link: FLink): void}) {
  const {api} = useAuth();
  const [a, setA] = useState(''), [b, setB] = useState(''), [kind, setKind] = useState<string>('parent'), [note, setNote] = useState('');
  const [status, setStatus] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setA(a0 ?? ''); setB(''); setKind('parent'); setNote(''); setStatus(''); setBusy(false); } }, [open, a0]);
  async function save() {
    if (busy) return;
    const na = tidy(a), nb = tidy(b);
    if (!na || !nb) { setStatus(F.fam.chooseBoth); return; }
    if (names && names.length && !isKnown(names, na)) { setStatus(F.fam.unknownA); return; }
    if (names && names.length && !isKnown(names, nb)) { setStatus(F.fam.unknownB); return; }
    if (fold(na) === fold(nb)) { setStatus(F.fam.same); return; }
    setBusy(true); setStatus('Saving…');
    try {
      const j = await api.request<{link: FLink}>('POST', '/api/relationships', {body: {person_a: na, person_b: nb, kind, note, stance: 'agree'}});
      onSaved(j.link); onClose();
    } catch (e) { setBusy(false); setStatus(F.fam.notSaved(e instanceof Error ? e.message : '')); }
  }
  return (
    <Dialog isOpen={open} onOpenChange={o => { if (!o) onClose(); }} width={880}>
      <DialogHeader title={F.fam.formTitle} onOpenChange={o => { if (!o) onClose(); }} />
      <div className="ex-pop" id="relform">
        <p className="ex-note">{F.fam.formHelp}</p>
        <div className="ex-row3">
          <NameCombobox label={F.fam.pA} value={a} onChange={setA} names={names} />
          <select id="rf-kind" className="ex-select" aria-label={F.fam.kind} value={kind} onChange={ev => setKind(ev.target.value)}>{KINDS.map(k => <option key={k.value} value={k.value}>{k.label}</option>)}</select>
          <NameCombobox label={F.fam.pB} value={b} onChange={setB} names={names} />
        </div>
        <TextInput label={F.fam.note2} id="rf-note" value={note} onChange={setNote} size="lg" />
        <p className="kiosk-soft" id="rf-status" role="status" aria-live="polite">{status}</p>
        <div className="kiosk-actions">
          <Button label={F.fam.save} id="rf-save" variant="primary" size="lg" isDisabled={busy} onClick={() => void save()} />
          <Button label={F.fam.cancel} id="rf-cancel" variant="ghost" size="lg" onClick={onClose} />
        </div>
      </div>
    </Dialog>
  );
}
export {relSentence};
