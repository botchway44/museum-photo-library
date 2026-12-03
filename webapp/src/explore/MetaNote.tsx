import {S} from '../strings';

const E = S.explore;
const L = E.meta;

/** Album folder metadata as the server sends it: [{type: 'year' | 'folder_code', text}]. */
export interface Meta { type: string; text: string }

export interface NamePerson { name?: string; title?: string; role_or_relation?: string; maiden_or_other_name?: string; position?: string; uncertain?: boolean }
/** The structured record of a file name (docs/reference/NAME_CLEANUP.md): who, what the picture shows, where, when, and the codes left out of the name. */
export interface NameMeta {
  people?: NamePerson[]; is_group?: boolean; group_label?: string; event_or_subject?: string; place?: string; notes?: string; confidence?: string;
  dates?: {text: string; kind?: string}[]; catalog_ids?: string[]; counters?: string[]; folder_codes?: string[];
}

const ALBUM_WORDS: Record<string, string> = {folder_code: 'Folder code', year: 'Year', catalog_id: 'Catalogue number', other: ''};

/** 'Folder code 5465' / 'Year 1918' (joined with ' · '), empty when there is nothing. */
export function albumMetaText(items?: Meta[] | null): string {
  return (items ?? []).map(m => [ALBUM_WORDS[m.type] ?? '', m.text].filter(Boolean).join(' ')).filter(Boolean).join(' · ');
}

const join = (xs: (string | undefined)[]) => xs.filter(Boolean).join(', ');

/** The labelled parts of a name record, as two groups of 'Label: value' pieces: who is in the picture, and what / where / when / codes.
 *  `shown` is the name already displayed: a lone person whose title and name are that name is not repeated. */
export function nameParts(m?: NameMeta | null, shown = ''): {who: string[]; what: string[]} {
  const who: string[] = [], what: string[] = [];
  if (!m) return {who, what};
  const ps = m.people ?? [];
  const full = (p: NamePerson) => [p.title, p.name].filter(Boolean).join(' ');
  const repeats = ps.length === 1 && !m.is_group && full(ps[0]) === shown;
  if (!repeats) {
    const names = join(ps.map(p => p.name).filter((n): n is string => !!n));
    if (names) who.push((ps.length > 1 || m.is_group ? L.people : L.person) + ': ' + names);
    const titles = join(ps.map(p => p.title).filter((t): t is string => !!t));
    if (titles && !(ps.length === 1 && shown.startsWith(titles))) who.push(L.title + ': ' + titles);
  }
  const rel = join(ps.map(p => p.role_or_relation));
  if (rel) who.push(L.relation + ': ' + rel);
  const other = join(ps.map(p => p.maiden_or_other_name));
  if (other) who.push(L.otherName + ': ' + other);
  const pos = join(ps.map(p => p.position));
  if (pos) who.push(L.position + ': ' + pos);
  if (m.group_label) what.push(L.group + ': ' + m.group_label);
  if (m.event_or_subject) what.push(L.event + ': ' + m.event_or_subject);
  if (m.place) what.push(L.place + ': ' + m.place);
  const dates = join((m.dates ?? []).map(d => d.text));
  if (dates) what.push(L.dates + ': ' + dates);
  if (m.catalog_ids?.length) what.push(L.catalogueNo + ': ' + m.catalog_ids.join(', '));
  if (m.counters?.length) what.push(L.scanNo + ': ' + m.counters.join(', '));
  if (m.folder_codes?.length) what.push(L.folderLabel + ': ' + m.folder_codes.join(', '));
  if (m.notes) what.push(L.note + ': ' + m.notes);
  if (m.confidence) what.push(L.splitGuess(m.confidence));
  return {who, what};
}

/** Small grey lines under a photograph's name or an album's name. Renders nothing when there is nothing to say. */
export function MetaNote({name, album, shown, id}: {name?: NameMeta | null; album?: Meta[] | null; shown?: string; id?: string}) {
  const {who, what} = nameParts(name, shown);
  const a = albumMetaText(album);
  if (!who.length && !what.length && !a) return null;
  return (
    <div className="ex-fromfile" id={id}>
      {who.length > 0 && <p className="ex-note" data-line="who">{E.fromFileName}: {who.join(' · ')}</p>}
      {what.length > 0 && <p className="ex-note" data-line="what">{who.length === 0 ? E.fromFileName + ': ' : ''}{what.join(' · ')}</p>}
      {a && <p className="ex-note" data-line="album">{a}</p>}
    </div>
  );
}
