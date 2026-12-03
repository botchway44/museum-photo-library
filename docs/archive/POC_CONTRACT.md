# POC data contract (shared by all builders)

Collection root: `Brick Store Museum--Experiential Project Fall _26/`. Never modify it.

## data/private/manifest.csv  (task A1; one row per distinct sha256)
columns: image_id (first 16 hex of sha256), sha256, path (canonical path relative to project root: alphabetically first alias), aliases (JSON list of all relative paths), category (identified|unidentified|album), album (album folder name or ""), width, height (EXIF-oriented first frame), format, frames, name_lead (provisional name parsed from filename: category=identified, and category=album only for the albums in manifest.ALBUM_NAME_LEAD_ALBUMS = 'Lord Thompson Hacket Warren', 'Lord Family 5465', 'Titcomb Family' (only 3 of its files carry names); else ""), name_lead_uncertain (1 if filename has "Possibly"/"maybe"/"?" or no usable name, else 0; empty album leads are 0), name_lead_note (new, appended last; album rows only, else "": `;`-joined `kin:<Aunt|Uncle|Grampa|...>` for a stripped leading kin term, `number:<n>` for stripped trailing digits, `maybe` when maybe/possibly/? was removed, or the reason a lead is empty: `kin_only`, `not_a_name:unknown`, `not_a_name:old gray`, `not_a_name:place_or_object`; scanner names such as image00001 or 'Dudley Family album (9)' stay empty with an empty note)

name_lead parsing: strip extension, resolution suffix like "(1024x683)", leading catalog numbers/accession ids (e.g. "1965.401", "1978.M.d.52 (573)", "KFL.1.23", "65_401", "Album_80_L_88"), keep the remaining words. Leads are NOT ground truth. Album leads (manifest.parse_album_lead) reuse the same cleaning, treat duplicates.normalise_stem()=='' and any 'album' word as generic, and are classified like identified leads in people.py, except that album captions with 4+ name tokens are kind=group ('Will Annie Mary Hackett'). Trailing numbers merge with the unnumbered name by exact key only; kin-stripped names ('Uncle Will Hackett') merge with the plain name by exact key only.

people_leads.csv columns: person_key, display_name, kind, image_ids, source (identified|album|album+identified), album (album folder names, '; '-joined). Gallery rules unchanged: kind=single on single-face images.

## var/outputs/detections/<image_id>.json  (task B1)
{image_id, model:{name,sha256s}, det_size, max_edge, runtime_s, faces:[{face_id:"<image_id>_<k>", box:[x,y,w,h] original EXIF-oriented pixels, score, landmarks:[[x,y]*5], embedding_index}]}
Embeddings: var/outputs/embeddings.npy float32 [N,512] L2-normalised, with var/outputs/embeddings_index.csv (embedding_index,face_id,image_id).

## data/private/dup_candidates.csv (task A2)
image_id_a,image_id_b,phash_dist,dhash_dist,reason(exact|hash|filename-stem), plus data/private/dup_decisions.csv (image_id_a,image_id_b,decision confirm|reject|blank) and contact sheets in var/outputs/dups/.

## Later: face links (task L1) data/private/face_links.csv
face_a,face_b,cosine,rank_note ; link graph = connected "looks-like" suggestions. Suggestions only, never confirmed identity.

All scripts: `.venv/bin/python scripts/<name>.py`, deterministic, tested with synthetic data in tests/, no commits.
