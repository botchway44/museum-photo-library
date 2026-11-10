import {useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {NameCombobox} from '../names/NameCombobox';
import {fold, tidy, type KnownName} from '../names/nameMatch';
import {F} from '../strings';

/** The person chosen once for the Family screen (kept in the address as ?person=); both "Looks closer to" and "Family tree" start from it. */
export function PersonPicker({open, names, current, onClose, onPick}: {open: boolean; names: KnownName[] | null; current: string; onClose(): void; onPick(name: string): void}) {
  const [v, setV] = useState(current), [err, setErr] = useState('');
  useEffect(() => { if (open) { setV(current); setErr(''); } }, [open, current]);
  function go() {
    const t = tidy(v), hit = names?.find(n => fold(n.name) === fold(t));
    if (!t) { setErr(F.pickUnknown); return; }
    if (names && names.length && !hit) { setErr(F.pickUnknown); return; }
    onPick(hit ? hit.name : t); onClose();
  }
  return (
    <Dialog isOpen={open} onOpenChange={o => { if (!o) onClose(); }} width={520}>
      <DialogHeader title={F.pickTitle} onOpenChange={o => { if (!o) onClose(); }} />
      <div className="ex-pop" id="picker">
        <NameCombobox label={F.person} value={v} onChange={setV} names={names} />
        <p className="ex-note">{F.pickHelp}</p>
        <p className="kiosk-error" role="alert">{err}</p>
        <div className="kiosk-actions"><Button label={F.pickShow} id="pick-go" variant="primary" size="lg" onClick={go} /></div>
      </div>
    </Dialog>
  );
}
