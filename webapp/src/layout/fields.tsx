import {Selector} from '@astryxdesign/core/Selector';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {Slider} from '@astryxdesign/core/Slider';

/** The Astryx Selector for a plain list of choices. A choice whose value is '' (for example "All albums") is allowed: it is passed on as a marker and turned back into ''. */
const NONE = '\u0000none';
export function Pick({id, label, value, options, onChange, hideLabel}: {id?: string; label: string; value: string; options: {value: string; label: string}[]; onChange(v: string): void; hideLabel?: boolean}) {
  return (
    <div id={id} className="pick">
      <Selector label={label} isLabelHidden={hideLabel} value={value === '' ? NONE : value} presentation="adaptive" width="100%" size="lg"
        options={options.map(o => ({value: o.value === '' ? NONE : o.value, label: o.label}))}
        onChange={v => onChange(v == null || v === NONE ? '' : String(v))} />
    </div>
  );
}

/** The Astryx checkbox with its label. */
export function Check({id, label, checked, onChange}: {id?: string; label: string; checked: boolean; onChange(v: boolean): void}) {
  return (
    <div id={id} className="check">
      <CheckboxInput label={label} value={checked} onChange={v => onChange(v === true)} />
    </div>
  );
}

/** The Astryx slider with its label and the current value written beside it (so the number is never only in the thumb). */
export function Range({id, label, value, min, max, step, onChange, format}: {id?: string; label: string; value: number; min: number; max: number; step: number; onChange(v: number): void; format?: (v: number) => string}) {
  return (
    <div id={id} className="range">
      <Slider label={label} value={value} min={min} max={max} step={step} valueDisplay="text" formatValue={format} width="100%" onChange={(v: number | [number, number]) => onChange(Array.isArray(v) ? v[0] : Number(v))} />
    </div>
  );
}
