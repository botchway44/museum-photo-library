#!/usr/bin/env python3
"""Make ONE local HTML page for checking the museum names (album names, cleaned names, kept names, spelling variants, all names).

The page is self-contained (no network, no libraries). It holds museum names, so it is written to data/private/name_cleanup/ (git-ignored) and must
not be published or uploaded. Decisions are saved in the browser (localStorage) and downloaded as JSON / CSV with the buttons on the page.

    .venv/bin/python scripts/analysis/make_name_validator.py [--package var/outputs/museum-review-small-nb-20261116b.zip]
"""
import argparse
import collections
import csv
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "private" / "name_cleanup"


def rows(name):
    p = D / name
    return list(csv.DictReader(p.open(encoding="utf-8"))) if p.exists() else []


def albums_from_package(zpath):
    out = collections.Counter()
    with zipfile.ZipFile(zpath) as z:
        member = next(n for n in z.namelist() if n.endswith("/data.json") and "annotate" not in n)
        data = json.loads(z.read(member))
    for im in data["images"]:
        out[im.get("album", "")] += 1
    return out


def structured():
    p = D / "structured_names.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def build(package):
    from review_server.album_names import album_label, album_meta  # noqa: E402  (after sys.path is set by the caller)

    counts = albums_from_package(package) if package else {}
    albums = [{"raw": a, "label": album_label(a), "meta": album_meta(a), "count": n} for a, n in sorted(counts.items()) if a]
    none_count = counts.get("", 0)
    applied = rows("applied.csv")
    kept = [r for r in rows("review.csv")]
    no_action = rows("no_action.csv")
    variants = rows("variants.csv")
    allraw = rows("distinct_raw.csv")
    return {
        "albums": albums, "noAlbum": none_count,
        "applied": [{"raw": r["raw"], "clean": r["clean"], "why": r.get("reason", ""), "meta": json.loads(r.get("meta") or "{}")} for r in applied],
        "kept": [{"raw": r["raw"], "suggested": r.get("suggested", ""), "why": r.get("reason", "")} for r in kept],
        "variants": [{"a": r["raw"], "b": r["other"], "why": r.get("note", "")} for r in variants],
        "others": [{"raw": r["raw"], "kind": r.get("kind", ""), "why": r.get("reason", "")} for r in no_action],
        "structured": [{"raw": r["raw"], "kind": r.get("kind", ""), "conf": r["confidence"], "second": r.get("second_pass", ""), "isGroup": r["is_group"], "groupLabel": r["group_label"],
                        "event": r["event_or_subject"], "place": r["place"], "notes": r["notes"], "dates": [d["text"] for d in r["dates"]],
                        "ids": r["catalog_ids"], "counters": r["counters"], "folders": r["folder_codes"],
                        "people": [{"name": p["name"], "title": p["title"], "role": p["role_or_relation"], "other": p["maiden_or_other_name"], "pos": p["position"], "unc": p["uncertain"]} for p in r["people"]]}
                       for r in structured()],
        "allNames": [r.get("raw") or list(r.values())[0] for r in allraw],
    }


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Check the names</title>
<style>
:root{--page:#FBFBFC;--paper:#fff;--ink:#111418;--soft:#3F4650;--line:#D3D7DD;--field:#5F6772;--blue:#1A44BD;--green:#17603A;--greenbg:#DFF0E5;--red:#A6271E;--redbg:#F9E1DD}
@media (prefers-color-scheme:dark){:root{--page:#14171B;--paper:#1D2127;--ink:#F2F4F7;--soft:#C3C9D2;--line:#363C45;--field:#9AA3AF;--blue:#8FA9FF;--green:#7FD6A3;--greenbg:#16301F;--red:#FF9B91;--redbg:#3A1B18}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:18px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--paper);border-bottom:1px solid var(--line);padding:.6rem 1rem}
h1{font-size:1.35rem;margin:0 0 .4rem}h2{font-size:1.15rem;margin:1.4rem 0 .3rem}
nav{display:flex;flex-wrap:wrap;gap:.4rem}
button,select,input[type=text],input[type=search]{font:inherit;color:var(--ink)}
button{min-height:44px;padding:.25rem 1rem;border-radius:999px;border:2px solid var(--field);background:var(--paper);cursor:pointer}
button[aria-pressed=true],button.on{background:var(--ink);color:var(--paper);border-color:var(--ink)}
button.primary{background:var(--blue);border-color:var(--blue);color:#fff}
button.ok.on{background:var(--green);border-color:var(--green);color:var(--paper)}button.no.on{background:var(--red);border-color:var(--red);color:var(--paper)}
input[type=text],input[type=search]{min-height:44px;width:100%;padding:.25rem .8rem;border-radius:12px;border:2px solid var(--field);background:var(--paper)}
main{max-width:70rem;margin:0 auto;padding:.5rem 1rem 4rem}
.note{color:var(--soft);margin:.2rem 0 .8rem}
.row{background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:.7rem .9rem;margin:.5rem 0;display:grid;gap:.5rem}
.raw{font-weight:700}.why{color:var(--soft);font-size:.9rem}
.acts{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center}
.pill{display:inline-block;padding:.05rem .6rem;border-radius:999px;font-size:.85rem;border:1px solid var(--line)}
.warn{background:var(--redbg);color:var(--red);border-color:var(--red)}
.bar{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.5rem 0}
.count{margin-left:auto;color:var(--soft)}
section[hidden]{display:none}
:focus-visible{outline:3px solid var(--blue);outline-offset:2px}
@media (min-width:46rem){.row.two{grid-template-columns:1fr 1fr;align-items:start}}
</style></head><body>
<header><h1>Check the names</h1>
<nav aria-label="Sections" id="tabs"></nav></header>
<main id="main"></main>
<script>
const DATA = __DATA__;
const KEY = 'name-validator-v1';
let S = {}; try { S = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { S = {}; }
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) {} };
const get = (k, d) => (k in S ? S[k] : d);
const set = (k, v) => { S[k] = v; save(); count(); };
const el = (t, a = {}, ...kids) => { const e = document.createElement(t); for (const k in a) { if (k === 'class') e.className = a[k]; else if (k.startsWith('on')) e.addEventListener(k.slice(2), a[k]); else if (a[k] !== false && a[k] != null) e.setAttribute(k, a[k] === true ? '' : a[k]); } kids.flat().forEach(x => e.append(x && x.nodeType ? x : document.createTextNode(x ?? ''))); return e; };
const tail = l => { const m = l.match(/\s(\d{1,6})$/); if (!m) return null; const n = +m[1]; return (m[1].length === 4 && n >= 1700 && n <= 2030) ? null : m[1]; };   // a trailing year (1700-2030) is part of the name, any other number may be a folder code
const fragText = m => { const o = []; if (!m) return ''; (m.people || []).forEach(p => { if (p.role_or_relation) o.push('relation: ' + p.role_or_relation); if (p.position) o.push('position: ' + p.position); if (p.maiden_or_other_name) o.push('other name: ' + p.maiden_or_other_name); });
  if (m.event_or_subject) o.push('event: ' + m.event_or_subject); if (m.place) o.push('place: ' + m.place); if (m.group_label) o.push('group: ' + m.group_label);
  (m.dates || []).forEach(d => o.push('date: ' + d.text)); (m.catalog_ids || []).forEach(x => o.push('catalogue no.: ' + x)); (m.counters || []).forEach(x => o.push('scan number: ' + x)); (m.folder_codes || []).forEach(x => o.push('folder label: ' + x)); if (m.notes) o.push('note: ' + m.notes); return o.join('; '); };
const metaText = fragText;
const TABS = [['albums', 'Albums'], ['applied', 'Cleaned names'], ['kept', 'Kept as is'], ['struct', 'Names in parts'], ['variants', 'Possible spelling variants'], ['all', 'All names'], ['export', 'Save my answers']];
let cur = 'albums';
function choice(key, opts, onchange) { // one-of buttons
  const wrap = el('div', {class: 'acts', role: 'group'});
  opts.forEach(([v, label, cls]) => { const b = el('button', {type: 'button', class: (cls || '') + (get(key) === v ? ' on' : ''), 'aria-pressed': String(get(key) === v), onclick: () => { set(key, get(key) === v ? undefined : v); if (get(key) === undefined) delete S[key], save(); render(); }}, label); wrap.append(b); });
  return wrap;
}
function secAlbums() {
  const s = el('section', {}, el('h2', {}, 'Album folders'), el('p', {class: 'note'}, DATA.albums.length + ' album folders. ' + DATA.noAlbum + ' photographs are in no album folder. A year or code at the end of a folder name is taken out of the name shown and kept as metadata (small grey text next to the name). The stored folder name never changes. Choose what to show, or type your own.'));
  DATA.albums.forEach((a, i) => {
    const id = 'alb' + i;
    const row = el('div', {class: 'row two'});
    row.append(el('div', {}, el('div', {class: 'raw'}, a.raw.replace(/\s+/g, ' ')), el('div', {class: 'why'}, a.count + ' photographs · stored name: “' + a.raw + '”'), a.meta.length ? el('div', {class: 'why'}, 'kept as metadata: ' + a.meta.map(m => (m.type === 'year' ? 'Year ' : 'Folder code ') + m.text).join(', ')) : ''));
    const inp = el('input', {type: 'text', id, value: get(id + 'v', a.label), 'aria-label': 'Name to show for ' + a.label, oninput: e => set(id + 'v', e.target.value)});
    const quick = el('div', {class: 'acts'}, el('button', {type: 'button', onclick: () => { inp.value = a.label; set(id + 'v', a.label); }}, 'Keep: ' + a.label));
    const whole = a.raw.replace(/\s+/g, ' ').trim();
    if (whole !== a.label) quick.append(el('button', {type: 'button', onclick: () => { inp.value = whole; set(id + 'v', whole); }}, 'Put the number back: ' + whole));
    row.append(el('div', {}, el('label', {for: id}, 'Name to show'), inp, quick, choice(id + 'ok', [['ok', 'Looks right', 'ok'], ['ask', 'Ask the museum', 'no']])));
    s.append(row);
  });
  return s;
}
function secApplied() {
  const s = el('section', {}, el('h2', {}, 'Names that were cleaned (' + DATA.applied.length + ')'), el('p', {class: 'note'}, 'Left is the file name as the museum wrote it. Right is the cleaned name. Letters were never changed, only junk removed; what was removed is kept as metadata and shown below the original. Press “Undo” to keep the original.'));
  DATA.applied.forEach((a, i) => {
    const id = 'app' + i;
    s.append(el('div', {class: 'row two'}, el('div', {}, el('div', {class: 'why'}, 'Original'), el('div', {class: 'raw'}, a.raw), el('div', {class: 'why'}, a.why), fragText(a.meta) ? el('div', {class: 'why'}, 'kept as metadata: ' + fragText(a.meta)) : ''),
      el('div', {}, el('div', {class: 'why'}, 'Cleaned'), el('input', {type: 'text', 'aria-label': 'Cleaned name for ' + a.raw, value: get(id + 'v', a.clean), oninput: e => set(id + 'v', e.target.value)}), choice(id, [['ok', 'Cleaned is right', 'ok'], ['undo', 'Undo: keep original', 'no']]))));
  });
  return s;
}
function secKept() {
  const s = el('section', {}, el('h2', {}, 'Kept as the museum wrote them (' + DATA.kept.length + ')'), el('p', {class: 'note'}, 'These had a possible cleanup that would have removed information. They are unchanged unless you choose otherwise.'));
  DATA.kept.forEach((a, i) => {
    const id = 'keep' + i;
    s.append(el('div', {class: 'row two'}, el('div', {}, el('div', {class: 'raw'}, a.raw), el('div', {class: 'why'}, 'Possible cleanup: “' + a.suggested + '”'), el('div', {class: 'why'}, a.why)),
      el('div', {}, choice(id, [['keep', 'Keep as is', 'ok'], ['clean', 'Use the cleaned name', 'no']]))));
  });
  return s;
}
function secStruct() {
  const s = el('section', {}, el('h2', {}, 'Names in parts (' + DATA.structured.length + ')'), el('p', {class: 'note'}, 'Each file name split into the person and the extra words (event, place, position, dates, codes). Nothing is lost: every word is in one of the boxes. Several people in one name are only proposals. Fix the text boxes if a part is wrong.'));
  const q = el('input', {type: 'search', id: 'sq', placeholder: 'Search names', 'aria-label': 'Search names in parts', value: get('sq', '')});
  const only = el('button', {type: 'button', 'aria-pressed': String(!!get('sonly')), onclick: () => { set('sonly', !get('sonly')); draw(); }}, 'Only groups and doubtful splits');
  const list = el('div');
  const orig = r => ({people: r.people.map(p => p.name).join('; '), event: r.event, place: r.place});
  const draw = () => { only.setAttribute('aria-pressed', String(!!get('sonly'))); const t = q.value.toLowerCase(); list.replaceChildren(); let n = 0;
    DATA.structured.forEach((r, i) => { if (t && !r.raw.toLowerCase().includes(t)) return; if (get('sonly') && !(r.isGroup || r.conf !== 'high' || r.people.length > 1)) return; if (++n > 60) return; const id = 'st' + i, o = orig(r);
      const chips = []; r.people.forEach(p => { if (p.title) chips.push('title: ' + p.title); if (p.role) chips.push('relation: ' + p.role); if (p.other) chips.push('other name: ' + p.other); if (p.pos) chips.push('position: ' + p.pos); if (p.unc) chips.push('not sure'); });
      if (r.groupLabel) chips.push('group: ' + r.groupLabel); r.dates.forEach(x => chips.push('date: ' + x)); r.ids.forEach(x => chips.push('catalogue no.: ' + x)); r.counters.forEach(x => chips.push('scan number: ' + x)); r.folders.forEach(x => chips.push('folder label: ' + x)); if (r.notes) chips.push('note: ' + r.notes);
      const field = (k, label, val) => el('label', {}, label, el('input', {type: 'text', 'aria-label': label + ' for ' + r.raw, value: get(id + k, val), oninput: e => set(id + k, e.target.value)}));
      list.append(el('div', {class: 'row two'}, el('div', {}, el('div', {class: 'raw'}, r.raw), el('div', {class: 'why'}, (r.isGroup ? 'group · ' : '') + r.conf + ' confidence' + (r.second ? ' · second look ' + r.second : '')), el('div', {class: 'why'}, chips.length ? 'kept as metadata: ' + chips.join('; ') : '')),
        el('div', {}, field('p', 'Person (separate several with ;)', o.people), field('e', 'Event or subject', o.event), field('l', 'Place', o.place)))); });
    if (n > 60) list.append(el('p', {class: 'note'}, 'Showing the first 60. Type to narrow the list.')); };
  q.addEventListener('input', () => { set('sq', q.value); draw(); }); draw();
  s.append(el('div', {class: 'bar'}, q, only), list); return s;
}
function secVariants() {
  const s = el('section', {}, el('h2', {}, 'Possible spelling variants (' + DATA.variants.length + ')'), el('p', {class: 'note'}, 'Two spellings that may be one person. Nothing is merged by the computer. Say what you think.'));
  DATA.variants.forEach((a, i) => {
    const id = 'var' + i;
    s.append(el('div', {class: 'row two'}, el('div', {}, el('div', {class: 'raw'}, a.a), el('div', {class: 'raw'}, a.b), el('div', {class: 'why'}, a.why)),
      el('div', {}, choice(id, [['same', 'Same person, same name', 'ok'], ['diff', 'Different people', 'no'], ['unsure', 'Not sure']]))));
  });
  return s;
}
function secAll() {
  const s = el('section', {}, el('h2', {}, 'All names (' + DATA.allNames.length + ')'), el('p', {class: 'note'}, 'Search any name. Tick “Looks wrong” and add what it should be.'));
  const q = el('input', {type: 'search', id: 'q', placeholder: 'Search names', 'aria-label': 'Search names', value: get('q', '')});
  const list = el('div');
  const draw = () => { const t = q.value.toLowerCase(); list.replaceChildren(); let n = 0;
    DATA.allNames.forEach((name, i) => { if (t && !name.toLowerCase().includes(t)) return; if (++n > 80) return; const id = 'all' + i;
      list.append(el('div', {class: 'row two'}, el('div', {class: 'raw'}, name), el('div', {}, choice(id, [['wrong', 'Looks wrong', 'no']]), el('input', {type: 'text', 'aria-label': 'What it should be: ' + name, placeholder: 'What it should be', value: get(id + 'v', ''), oninput: e => set(id + 'v', e.target.value)})))); });
    if (n > 80) list.append(el('p', {class: 'note'}, 'Showing the first 80 of ' + n + '. Type to narrow the list.')); };
  q.addEventListener('input', () => { set('q', q.value); draw(); }); draw();
  s.append(el('div', {class: 'bar'}, q), list); return s;
}
function result() {
  const out = {albums: [], applied: [], kept: [], variants: [], wrong: [], structured_edits: []};
  DATA.albums.forEach((a, i) => { const id = 'alb' + i; out.albums.push({raw: a.raw, show: get(id + 'v', a.label), status: get(id + 'ok') || ''}); });
  DATA.applied.forEach((a, i) => { const id = 'app' + i; out.applied.push({raw: a.raw, clean: get(id + 'v', a.clean), decision: get(id) || ''}); });
  DATA.kept.forEach((a, i) => out.kept.push({raw: a.raw, suggested: a.suggested, decision: get('keep' + i) || ''}));
  DATA.variants.forEach((a, i) => out.variants.push({a: a.a, b: a.b, decision: get('var' + i) || ''}));
  DATA.structured.forEach((r, i) => { const id = 'st' + i, o = {people: r.people.map(p => p.name).join('; '), event: r.event, place: r.place}, e = {people: get(id + 'p', o.people), event: get(id + 'e', o.event), place: get(id + 'l', o.place)}; if (e.people !== o.people || e.event !== o.event || e.place !== o.place) out.structured_edits.push({raw: r.raw, was: o, now: e}); });
  DATA.allNames.forEach((n, i) => { if (get('all' + i) === 'wrong') out.wrong.push({raw: n, shouldBe: get('all' + i + 'v', '')}); });
  return out;
}
function download(name, text, type) { const a = el('a', {href: URL.createObjectURL(new Blob([text], {type})), download: name}); document.body.append(a); a.click(); a.remove(); }
function csv(rows) { const q = v => '"' + String(v ?? '').replace(/"/g, '""') + '"'; const cols = [...new Set(rows.flatMap(r => Object.keys(r)))]; return [cols.join(',')].concat(rows.map(r => cols.map(c => q(r[c])).join(','))).join('\n'); }
function secExport() {
  const r = result(); const done = r.albums.filter(x => x.status).length + r.applied.filter(x => x.decision).length + r.kept.filter(x => x.decision).length + r.variants.filter(x => x.decision).length;
  return el('section', {}, el('h2', {}, 'Save my answers'), el('p', {class: 'note'}, 'You have answered ' + done + ' items. Your answers are also kept in this browser. Send the downloaded file back and nothing else is needed.'),
    el('div', {class: 'acts'}, el('button', {class: 'primary', type: 'button', onclick: () => download('name-decisions.json', JSON.stringify(result(), null, 2), 'application/json')}, 'Download my answers (JSON)'),
      el('button', {type: 'button', onclick: () => { const x = result(); download('name-decisions.csv', csv([].concat(x.albums.map(a => ({section: 'album', ...a})), x.applied.map(a => ({section: 'cleaned', ...a})), x.kept.map(a => ({section: 'kept', ...a})), x.variants.map(a => ({section: 'variant', ...a})), x.wrong.map(a => ({section: 'wrong', ...a})), x.structured_edits.map(a => ({section: 'parts', raw: a.raw, people: a.now.people, event: a.now.event, place: a.now.place})))), 'text/csv'); }}, 'Download as a spreadsheet (CSV)'),
      el('button', {type: 'button', onclick: () => { if (confirm('Clear every answer on this page?')) { S = {}; save(); render(); } }}, 'Start over')));
}
function count() { const r = result(); const n = r.albums.filter(x => x.status).length + r.applied.filter(x => x.decision).length + r.kept.filter(x => x.decision).length + r.variants.filter(x => x.decision).length; const c = document.getElementById('cnt'); if (c) c.textContent = n + ' answered'; }
function render() {
  const tabs = document.getElementById('tabs'); tabs.replaceChildren();
  TABS.forEach(([k, label]) => tabs.append(el('button', {type: 'button', 'aria-pressed': String(cur === k), onclick: () => { cur = k; render(); window.scrollTo(0, 0); }}, label)));
  tabs.append(el('span', {class: 'count', id: 'cnt'}));
  const main = document.getElementById('main'); main.replaceChildren({albums: secAlbums, applied: secApplied, kept: secKept, variants: secVariants, struct: secStruct, all: secAll, export: secExport}[cur]()); count();
}
render();
</script></body></html>
"""


def main():
    import sys
    sys.path.insert(0, str(ROOT))
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", default=str(ROOT / "var" / "outputs" / "museum-review-small-nb-20261116b.zip"))
    ap.add_argument("--out", default=str(D / "validate_names.html"))
    a = ap.parse_args()
    pkg = a.package if Path(a.package).exists() else None
    data = build(pkg)
    html = PAGE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    Path(a.out).write_text(html, encoding="utf-8")
    print("wrote", a.out, "| albums", len(data["albums"]), "cleaned", len(data["applied"]), "kept", len(data["kept"]), "variants", len(data["variants"]), "all", len(data["allNames"]))


if __name__ == "__main__":
    main()
