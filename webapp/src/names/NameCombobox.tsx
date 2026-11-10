import {useEffect, useId, useMemo, useRef, useState} from 'react';
import {useCombobox} from '@astryxdesign/core/Selector';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Button} from '@astryxdesign/core/Button';
import {fold, plural, prepare, rank, status, tidy, type KnownName} from './nameMatch';

const MAX_ITEMS = 8;

export interface NameComboboxProps {
  label: string;
  value: string;
  onChange(text: string): void;
  /** The known names (GET /api/names) or null while they load. Typing is always possible, loaded or not. */
  names: KnownName[] | null;
  /** OPTIONAL, assisted pass only: shown in a separate, labelled group above the full list. Never ranks or pre-selects anything by itself. */
  suggestions?: string[];
  onPick?(name: string): void;
  placeholder?: string;
  description?: string;
  isDisabled?: boolean;
  size?: 'sm' | 'md' | 'lg';
}

interface Option { value: string; count: number | null; group: 'suggested' | 'all' }

/**
 * Name combobox: choose a known name or type your own (WAI-ARIA editable combobox, built on Astryx's useCombobox over a TextInput).
 * Same rules as the classic combobox (static/js/combobox.js):
 *  - typed text is ALWAYS kept as typed; only surrounding and doubled spaces are tidied when the field loses focus;
 *  - the list is plain relevance (prefix, then word start, then inside; ties by photograph count, then A to Z) and never ranks the file
 *    name or any computer suggestion; only the `suggestions` prop adds a separate "Suggested by the computer" group;
 *  - a "New name" tag and a one-line "Did you mean X?" hint never change the text by themselves;
 *  - Enter picks the highlighted name (none highlighted: the typed text stays), Escape closes the list and is not passed on, so a dialog stays open.
 * `data-picked` on the input says whether the current text was chosen from the list (the decision record has no such field; not stored).
 */
export function NameCombobox({label, value, onChange, names, suggestions, onPick, placeholder = 'Type a name or choose one', description, isDisabled, size = 'lg'}: NameComboboxProps) {
  const uid = useId();
  const listboxId = 'nc-list-' + uid.replace(/:/g, '');
  const statusId = 'nc-status-' + uid.replace(/:/g, '');
  const inputId = 'nc-input-' + uid.replace(/:/g, '');
  const [isOpen, setOpen] = useState(false);
  const [explicit, setExplicit] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const entries = useMemo(() => prepare(names), [names]);
  const loaded = names !== null;

  const {groups, options, total, shown} = useMemo(() => {
    const seen = new Set<string>();
    const sg: Option[] = [];
    const qf = fold(value);
    (suggestions ?? []).forEach(n => {
      const f = fold(n);
      if (!f || seen.has(f)) return;
      if (qf && f.indexOf(qf) < 0 && !qf.split(' ').every(t => f.indexOf(t) >= 0)) return;
      seen.add(f);
      sg.push({value: n, count: entries.find(e => e.name === n)?.count ?? null, group: 'suggested'});
    });
    const all = rank(entries.filter(e => !seen.has(e.fold)), value, MAX_ITEMS);
    const allOpts: Option[] = all.map(r => ({value: r.name, count: r.count, group: 'all'}));
    return {groups: {suggested: sg, all: allOpts}, options: [...sg, ...allOpts], total: all.total, shown: all.length};
  }, [entries, suggestions, value]);

  const combo = useCombobox<Option>({
    selectableItems: options,
    isOpen,
    onOpen: () => { setOpen(true); setExplicit(true); },
    onClose: () => { setOpen(false); setExplicit(false); },
    listboxId,
    hasSearch: true,
    isDisabled,
    onSelect: name => { onChange(name); setPicked(name); onPick?.(name); },
  });

  useEffect(() => { if (picked !== null && value !== picked) setPicked(null); }, [value, picked]);

  const st = loaded ? status(entries, value) : {state: 'empty' as const, hint: null};
  const t = tidy(value);
  const knownCount = st.state === 'known' ? entries.find(e => e.name === t)?.count ?? 0 : 0;
  const showList = isOpen && (options.length > 0 || explicit);

  const field = combo.getFieldProps();
  // flip above the field when there is little room below (an absolutely placed list inside a dialog or a short window)
  const [up, setUp] = useState(false);
  useEffect(() => {
    if (!showList || !wrap.current) return;
    const r = wrap.current.getBoundingClientRect();
    setUp(window.innerHeight - r.bottom < 260 && r.top > window.innerHeight - r.bottom);
  }, [showList, value]);

  function optionRow(o: Option, index: number) {
    const on = combo.highlightedIndex === index;
    const cnt = o.count === null ? '' : plural(o.count);
    return (
      <div key={o.group + o.value} id={combo.getItemId(index)} role="option" aria-selected={on} aria-label={o.value + (cnt ? ', ' + cnt : '')}
        className={'nc-opt' + (on ? ' on' : '')} onMouseEnter={() => combo.onItemMouseEnter(o, index)} onClick={() => combo.onItemSelect(o)}>
        <span className="nc-n">{o.value}</span>{cnt && <span className="nc-c">{cnt}</span>}
      </div>
    );
  }

  return (
    <div className="nc-wrap" ref={wrap}>
      <label className="nc-label" htmlFor={inputId}>{label}</label>
      <div className="nc-field">
      <TextInput
        {...(field as object)}
        id={inputId} label={label} isLabelHidden value={value} size={size} isDisabled={isDisabled} placeholder={placeholder} description={description}
        autoComplete="off" hasSpellCheck={false}
        aria-describedby={statusId}
        data-picked={picked !== null && picked === value ? '1' : '0'}
        onChange={v => { onChange(v); if (!isOpen) setOpen(true); }}
        onKeyDown={field.onKeyDown as never}
        onBlur={() => {
          setOpen(false); setExplicit(false);
          if (tidy(value) !== value) onChange(tidy(value));
        }}
      />
      <span className="nc-toggle">
        <Button label="" aria-label="Show known names" variant="ghost" size="lg" isIconOnly icon={<span aria-hidden="true">▾</span>}
          onMouseDown={e => e.preventDefault()} onClick={() => combo.onTriggerClick()} tabIndex={-1} />
      </span>
      {showList && (
        <div className={'nc-pop' + (up ? ' up' : '')} onMouseDown={e => e.preventDefault()}>
          <div className="nc-live" role="status">{options.length ? options.length + (total > shown ? ' of ' + total : '') + ' names available. Use the up and down arrow keys.' : 'No known name matches.'}</div>
          {options.length > 0 ? (
            <div id={listboxId} role="listbox" aria-label="Known names">
              {groups.suggested.length > 0 && (
                <div role="group" aria-label="Suggested by the computer">
                  <div className="nc-gh" aria-hidden="true">Suggested by the computer (not confirmed)</div>
                  {groups.suggested.map((o, i) => optionRow(o, i))}
                </div>
              )}
              {groups.suggested.length > 0 ? (
                <div role="group" aria-label="All known names">
                  <div className="nc-gh" aria-hidden="true">All known names</div>
                  {groups.all.map((o, i) => optionRow(o, groups.suggested.length + i))}
                </div>
              ) : groups.all.map((o, i) => optionRow(o, i))}
            </div>
          ) : (
            <div className="nc-empty">{loaded ? 'No known name matches. You can keep what you typed.' : 'Loading names... you can already type a name.'}</div>
          )}
          {total > shown && <div className="nc-foot">Showing {shown} of {total} names. Keep typing to narrow the list.</div>}
        </div>
      )}
      </div>
      <div className="nc-status" id={statusId} role="status">
        {st.state === 'known' && <span className="nc-known">In the list: {plural(knownCount)}</span>}
        {st.state === 'new' && st.hint && (
          <span className="nc-hint">
            Did you mean <strong>{st.hint.name}</strong>?{' '}
            <Button label="Use this spelling" aria-label={'Use the spelling ' + st.hint.name} variant="secondary" size="md" onClick={() => { onChange(st.hint!.name); setPicked(st.hint!.name); onPick?.(st.hint!.name); }} />
          </span>
        )}
        {st.state === 'new' && <span className="nc-tag">New name: this spelling is not in the list yet</span>}
      </div>
    </div>
  );
}

/** One request per page: a hook that loads GET /api/names once and shares it with every combobox that uses the same loader. */
export function createNamesLoader(fetchNames: () => Promise<{names: KnownName[]}>): () => Promise<KnownName[] | null> {
  let p: Promise<KnownName[] | null> | null = null;
  return () => {
    if (!p) p = Promise.resolve().then(fetchNames).then(j => j?.names ?? [], () => { p = null; return null; });
    return p;
  };
}

export function useKnownNames(load: () => Promise<KnownName[] | null>): KnownName[] | null {
  const [names, setNames] = useState<KnownName[] | null>(null);
  useEffect(() => {
    let live = true;
    void load().then(n => { if (live && n) setNames(n); });
    return () => { live = false; };
  }, [load]);
  return names;
}
