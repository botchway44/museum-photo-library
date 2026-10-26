# POC data contract (shared by all builders)

Collection root: `Brick Store Museum--Experiential Project Fall _26/`. Never modify it.

## data/private/manifest.csv  (task A1; one row per distinct sha256)
columns: image_id (first 16 hex of sha256), sha256, path (canonical path relative to project root: alphabetically first alias), aliases (JSON list of all relative paths), category (identified|unidentified|album), album (album folder name or ""), width, height (EXIF-oriented first frame), format, frames, name_lead (provisional name parsed from filename, only for category=identified, else ""), name_lead_uncertain (1 if filename has "Possibly"/"maybe"/"?" or no usable name, else 0)

name_lead parsing: strip extension, resolution suffix like "(1024x683)", leading catalog numbers/accession ids (e.g. "1965.401", "1978.M.d.52 (573)", "KFL.1.23", "65_401", "Album_80_L_88"), keep the remaining words. Leads are NOT ground truth.

## var/outputs/detections/<image_id>.json  (task B1)
{image_id, model:{name,sha256s}, det_size, max_edge, runtime_s, faces:[{face_id:"<image_id>_<k>", box:[x,y,w,h] original EXIF-oriented pixels, score, landmarks:[[x,y]*5], embedding_index}]}
Embeddings: var/outputs/embeddings.npy float32 [N,512] L2-normalised, with var/outputs/embeddings_index.csv (embedding_index,face_id,image_id).

## data/private/dup_candidates.csv (task A2)
image_id_a,image_id_b,phash_dist,dhash_dist,reason(exact|hash|filename-stem), plus data/private/dup_decisions.csv (image_id_a,image_id_b,decision confirm|reject|blank) and contact sheets in var/outputs/dups/.

## Later: face links (task L1) data/private/face_links.csv
face_a,face_b,cosine,rank_note ; link graph = connected "looks-like" suggestions. Suggestions only, never confirmed identity.

All scripts: `.venv/bin/python scripts/<name>.py`, deterministic, tested with synthetic data in tests/, no commits.
