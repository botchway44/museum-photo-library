import {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Kbd} from '@astryxdesign/core/Kbd';
import {Table, TableBody, TableCell, TableRow} from '@astryxdesign/core/Table';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';
import {S} from '../strings';

export interface KeySection { h: string; rows: [string, string][] }
interface Ctx {
  openTour(): void;
  openShortcuts(): void;
  /** A screen says which keys it understands; pass null when it goes away. */
  setShortcuts(fn: (() => KeySection[]) | null): void;
}
const C = createContext<Ctx | null>(null);
export const useOverlays = (): Ctx => {
  const v = useContext(C);
  if (!v) throw new Error('useOverlays needs <OverlaysProvider>');
  return v;
};

const BASE: KeySection[] = [{h: S.keys.anywhere, rows: [['?', 'Show or hide this list'], ['Esc', 'Close a window or leave a text box'], ['Tab', 'Move to the next button or field']]}];

/** The quick tour and the '?' keyboard sheet, available on every signed-in screen. Closing the tour records `intro_done` on the server. */
export function OverlaysProvider({children, onTourClosed}: {children: ReactNode; onTourClosed?: () => void}) {
  const {api, mustChange} = useAuth();
  const [tour, setTour] = useState(false);
  const [keys, setKeys] = useState(false);
  const [step, setStep] = useState(0);
  const provider = useRef<(() => KeySection[]) | null>(null);

  const openTour = useCallback(() => { setStep(0); setTour(true); }, []);
  const openShortcuts = useCallback(() => setKeys(true), []);
  const setShortcuts = useCallback((fn: (() => KeySection[]) | null) => { provider.current = fn; }, []);

  useEffect(() => {
    if (mustChange) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== '?' || ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const t = ev.target as HTMLElement | null;
      if (t && (['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName) || t.isContentEditable)) return;
      ev.preventDefault();
      setKeys(k => !k);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [mustChange]);

  const closeTour = useCallback((o: boolean) => {
    if (o) return;
    setTour(false);
    api.setPrefs({intro_done: true}).then(() => onTourClosed?.(), () => { /* the tour simply shows again next time */ });
  }, [api, onTourClosed]);

  const value = useMemo(() => ({openTour, openShortcuts, setShortcuts}), [openTour, openShortcuts, setShortcuts]);
  const s = S.tour.steps[step], last = step === S.tour.steps.length - 1;
  const sections = keys ? [...(provider.current?.() ?? []), ...BASE] : [];

  return (
    <C.Provider value={value}>
      {children}
      <Dialog isOpen={tour} onOpenChange={closeTour} width={560}>
        <DialogHeader title={s.h} onOpenChange={closeTour} />
        <div className="kiosk-dialog" data-step={step}>
          <ol className="kiosk-dots" aria-label={'Step ' + (step + 1) + ' of ' + S.tour.steps.length}>
            {S.tour.steps.map((_, k) => <li key={k} className={k <= step ? 'on' : ''} />)}
          </ol>
          {s.p.map((t, i) => <p key={i}>{t}</p>)}
          <div className="kiosk-actions">
            <Button label={last ? S.tour.close : S.tour.skip} id="tour-skip" variant="ghost" size="lg" onClick={() => closeTour(false)} />
            {step > 0 && <Button label={S.tour.back} id="tour-back" variant="secondary" size="lg" onClick={() => setStep(step - 1)} />}
            <Button label={last ? S.tour.start : S.tour.next} id="tour-next" variant="primary" size="lg" onClick={() => (last ? closeTour(false) : setStep(step + 1))} />
          </div>
        </div>
      </Dialog>
      <Dialog isOpen={keys} onOpenChange={setKeys} width={620}>
        <DialogHeader title={S.keys.title} onOpenChange={setKeys} />
        <div className="kiosk-dialog kiosk-keys">
          <p className="kiosk-soft">{S.keys.help}</p>
          {sections.map(sec => (
            <section key={sec.h}>
              <h3 className="kiosk-label">{sec.h}</h3>
              <Table className="keytable" density="compact" dividers="rows" aria-label={sec.h}>
                <TableBody>
                  {sec.rows.map(r => (
                    <TableRow key={r[0]}>
                      <TableCell>{r[0].split(' / ').map((k, n) => <span key={k}>{n > 0 && ' or '}<Kbd keys={k} /></span>)}</TableCell>
                      <TableCell>{r[1]}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </section>
          ))}
          <Button label={S.common.close} id="keys-close" variant="primary" size="lg" onClick={() => setKeys(false)} />
        </div>
      </Dialog>
    </C.Provider>
  );
}
