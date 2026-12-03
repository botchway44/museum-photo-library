# Album folder names

The collection has 7 named album folders (1617 of 2140 photographs are in no album folder, 523 are). The folder name is the **ID** everywhere (filters, URLs, `data.json`, the database). What people see is a **display name**.

## How the display name is made

1. Automatic and safe: the raw name with whitespace collapsed and trimmed (`Bryant  Wormwood Wildes Griffen` becomes `Bryant Wormwood Wildes Griffen`).
2. Optional curator mapping `review_server/data/album_display_names.json` (`{"raw folder name": "display name"}`). An entry wins over the automatic fix. It ships with only the whitespace fix. Edit it and restart the server to apply a proposal below; nothing needs a package rebuild.

The raw name stays available as secondary text and as a search term (searching `5465` still finds `Lord Family 5465` even if its display name drops the number).

## API fields (added, no existing field renamed)

- `GET /api/browse`: `albums[].label`, `items[].album_label`, `no_album_count`.
- `GET /api/browse/albums`: `items[].label`, `in_album_count`, `no_album_count`, `no_album_note` ("1617 of the 2140 photographs are not in any album folder." in the real package).
- `GET /api/photo/{id}`, photo summaries (suggestions, similar), graph photo nodes, hierarchy photo children and person nodes: `album_label` next to `album`. Hierarchy folder nodes: `label` and `album_label` (raw stays in `album` and in `query`). Graph and people group nodes: `album_labels`. Admin image list: `album_label`.
- Metadata (optional, only when present): `album_meta` `[{type: year|folder_code, text}]` next to `album_label` (and `album_metas` next to `album_labels`); photographs also get `name_meta` `[{type, text}]` next to `name` (what the name cleanup removed plus years kept in the name; docs/reference/NAME_CLEANUP.md). A trailing 4-digit number 1700-2030 is a `year` ; any other trailing number is a `folder_code`. The mapping file takes the number out of the label for three folders; the number is kept in `album_meta` and shown as small grey text ('Year 1918', 'Folder code 50'). A shorter label never hides the code.

## Proposals (not applied; need museum or project owner confirmation)

| Raw folder name | Suggested display name | Reason | Confidence |
|---|---|---|---|
| `Bourne Family 1918` | `Bourne Family` (or keep `Bourne Family 1918`) | The number may be a year or an accession number; unknown | Low: confirm what `1918` means |
| `Bryant  Wormwood Wildes Griffen` | `Bryant Wormwood Wildes Griffen` | Double space only. Applied automatically | High (applied) |
| `Bryant  Wormwood Wildes Griffen` | `Bryant Wormwood Wildes Griffin` | `Griffen` may be a spelling of `Griffin`; other names in the collection are `Hackett` | Needs confirmation (do not change without the museum) |
| `Coleman Deering` | `Coleman Deering` | Already readable | High |
| `Dudley Family Collection 50` | `Dudley Family Collection` | Trailing `50` looks like a catalogue number | Needs confirmation |
| `Lord Family 5465` | `Lord Family` | Trailing `5465` looks like a catalogue number; the raw name stays searchable | Needs confirmation |
| `Lord Thompson Hacket Warren` | `Lord Thompson Hackett Warren` | Files elsewhere spell `Will Hackett`; `Hacket` may be a typo | Needs confirmation |
| `Titcomb Family` | `Titcomb Family` | Already readable | High |

Rule kept: no spelling is corrected and no number is dropped by the code. Only the museum or the project owner can confirm `Griffen`, `Hacket`, `50` and `5465`.
