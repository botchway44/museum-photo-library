#!/usr/bin/env python
"""Task A8: detect same-person name variants (nicknames, titles, initials, married-name forms) WITHOUT any LLM or network.

Evidence: curated nickname dictionary + edit distance on names + cosine between gallery faces of the two keys in
different photographs. Writes (all under data/private/, never person_aliases.csv):
  person_aliases_auto.csv         tier 'auto' pairs, status 'provisional' (applied by normalize_leads/build_links unless --no-aliases-auto)
  person_alias_candidates.csv     every evaluated pair with its tier and evidence (auto, review, reject)
  person_alias_suggestions.csv    existing rows kept; rows from an earlier run of this script replaced; all 'auto' + 'review'
                                  pairs appended so the 'Same name?' review task asks about each
  person_aliases_auto.csv.config.json  parameters, input hashes, tier counts
Reviewer decisions (person_aliases_confirmed.csv / person_aliases_rejected.csv: alias_key,canonical_key,note) are never
re-evaluated; rejected pairs are never merged again.
Usage: .venv/bin/python scripts/pipeline/detect_aliases.py [--data-dir data/private] [--outputs var/outputs]
"""
import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import aliases as A  # noqa: E402
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import people as P  # noqa: E402

SUGG_COLUMNS = ["alias_key", "canonical_key", "source", "cosine", "shared_tokens", "note"]


def sha(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


def write_rows(path, cols, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def run(a):
    d = Path(a.data_dir)
    rows = L.read_rows(a.manifest or d / "manifest.csv")
    face_ids, face_images, emb = L.load_faces(a.embeddings, a.index)
    people, leads = P.build_people_leads(rows)  # raw keys: no aliases of any kind
    n_images = {r["person_key"]: len(json.loads(r["image_ids"])) for r in people if r["kind"] == "single"}
    dup_pairs = L.read_dup_pairs(d / "dup_candidates.csv", d / "dup_decisions.csv")
    sg_pairs = L.read_source_groups(d / "source_groups.csv")
    sp_pairs = []
    spf = Path(a.same_photo_pairs or d / "same_photo_pairs.csv")
    if spf.exists():
        sp_pairs = [(r["image_a"], r["image_b"]) for r in L.read_rows(spf) if r.get("applied_as_exclusion") == "1"]
    groups = L.build_image_groups(rows, dup_pairs, sg_pairs + sp_pairs)
    face_group = [groups.get(im, im) for im in face_images]
    gallery, _ = L.build_gallery(face_ids, face_images, leads)
    key_faces = {}
    for f, k in gallery:
        key_faces.setdefault(k, []).append(f)

    rejected = {frozenset(p) for p in P.read_alias_edges(a.rejected)}
    confirmed = {frozenset(p) for p in P.read_alias_edges(a.confirmed)}
    sugg_path = d / "person_alias_suggestions.csv"
    existing = L.read_rows(sugg_path) if sugg_path.exists() else []
    kept = [r for r in existing if not (r.get("source") or "").startswith(A.DETECT_SOURCE)]
    external = [((r["alias_key"] or "").strip().lower(), (r["canonical_key"] or "").strip().lower(), r.get("source", ""))
                for r in kept]
    cands = A.detect(sorted(n_images), n_images, key_faces, emb, face_group, external, rejected, confirmed)

    out_auto = Path(a.out_auto or d / "person_aliases_auto.csv")
    write_rows(out_auto, A.AUTO_COLUMNS, A.candidates_to_auto_rows(cands))
    write_rows(d / "person_alias_candidates.csv", A.CAND_COLUMNS, A.candidates_to_rows(cands))
    new = A.suggestion_rows(cands, [(r["alias_key"], r["canonical_key"]) for r in kept])
    write_rows(sugg_path, SUGG_COLUMNS, kept + new)

    tiers = Counter(c.tier for c in cands)
    by_prior = {}
    for c in cands:
        if c.source:
            by_prior[(c.alias_key, c.canonical_key)] = c
    cfg = dict(task="A8-detect-aliases", seed=None, deterministic=True, network=False,
               thresholds=dict(face_support=A.FACE_SUPPORT, face_strong=A.FACE_STRONG, face_contradict=A.FACE_CONTRADICT,
                               min_contradict_pairs=A.MIN_CONTRA_PAIRS, fuzzy_min_len=A.FUZZY_MIN_LEN),
               n_single_keys=len(n_images), n_keys_with_gallery_faces=len(key_faces), n_gallery_faces=len(gallery),
               n_candidates=len(cands), tiers=dict(tiers), n_suggestions_added=len(new),
               n_decided_rejected=len(rejected), n_decided_confirmed=len(confirmed),
               inputs={k: sha(v) for k, v in dict(manifest=a.manifest or d / "manifest.csv", embeddings=a.embeddings,
                                                  index=a.index, same_photo_pairs=spf, rejected=a.rejected,
                                                  confirmed=a.confirmed).items()},
               dictionary=dict(n_formal_female=len(A.FEMALE_FORMAL), n_formal_male=len(A.MALE_FORMAL)),
               args={k: str(v) for k, v in vars(a).items()})
    Path(str(out_auto) + ".config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True))
    return cands, cfg


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=str(ROOT / "data/private"))
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--embeddings", default=str(ROOT / "var/outputs/embeddings.npy"))
    ap.add_argument("--index", default=str(ROOT / "var/outputs/embeddings_index.csv"))
    ap.add_argument("--same-photo-pairs", default=None)
    ap.add_argument("--confirmed", default=None)
    ap.add_argument("--rejected", default=None)
    ap.add_argument("--out-auto", default=None)
    a = ap.parse_args(argv)
    d = Path(a.data_dir)
    a.confirmed = a.confirmed or str(d / "person_aliases_confirmed.csv")
    a.rejected = a.rejected or str(d / "person_aliases_rejected.csv")
    cands, cfg = run(a)
    print(json.dumps(dict(tiers=cfg["tiers"], candidates=cfg["n_candidates"], suggestions_added=cfg["n_suggestions_added"]), indent=1))


if __name__ == "__main__":
    main()
