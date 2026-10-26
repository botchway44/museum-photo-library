#!/usr/bin/env python
"""Tasks L1/L2: gallery, suggestions, face links, link graph, weak-label evaluation + report.
SUGGESTIONS ONLY; leads are filename text, not ground truth.
Usage: .venv/bin/python scripts/build_links.py [--threshold 0.40] [--far 0.01] ...
"""
import argparse
import csv
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import duplicates as D  # noqa: E402
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import people as P  # noqa: E402

DEFAULT_THRESHOLD = 0.40  # provisional; the validation-selected value is reported separately
SMALL_IMAGE_FACES = 2  # "reliable" link graph: only edges between images with <= this many faces
WEAK_LINK = 0.50
# From the independent L1 review (nicknames/titles/spelling). SUGGESTIONS ONLY, never applied.
REVIEWER_ALIASES = {
    "sarah johnson shepley parsons": "sarah shepley parsons", "george little": "mr george little",
    "daniel c lord": "daniel cleaves lord", "capt wm symonds": "william symonds",
    "captain william symonds": "william symonds", "horace h burbank": "horace burbank",
    "lillie moody": "lillian moody", "mary moody": "mary wise moody", "mrs william lord": "sarah cleaves lord",
    "captain charles edward barry": "charles edward barry", "august mendum": "augustus mendum",
    "julia e moody": "julia moody", "robert w lord": "robert waterston lord"}
# L1 report numbers (before), for the before/after table.
L1 = dict(links=3990, edges=3372, grouped_images=417, largest_comp_040=823, loo="63/75 = 0.840", loo5="71/75 = 0.947",
          loo_people=28, hide_multi="2/6 top-1, 6/6 top-5 (any face)", thr="0.257 (chosen and scored on the same 92/21430 pairs; TAR 89/92)",
          hood="median 6, max 224", gallery="208 faces / 160 people")


def fmt_ci(ci):
    return "[%.3f, %.3f]" % ci


def hist_png(same, diff, thr, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 4))
    bins = np.linspace(-0.2, 1.0, 61)
    if len(diff):
        ax.hist(diff, bins=bins, alpha=0.6, density=True, label="different person (n=%d)" % len(diff))
    if len(same):
        ax.hist(same, bins=bins, alpha=0.6, density=True, label="same person (n=%d)" % len(same))
    if thr == thr:
        ax.axvline(thr, color="k", ls="--", label="threshold at target FAR = %.3f" % thr)
    ax.set_xlabel("cosine similarity (gallery faces, different source groups)")
    ax.set_ylabel("density")
    ax.set_title("WEAK labels (filename leads): pair cosine distributions")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def pct_row(name, v):
    if len(v) == 0:
        return "| %s | 0 | - | - | - | - | - |" % name
    q = np.quantile(v, [0.05, 0.5, 0.95, 0.99])
    return "| %s | %d | %.3f | %.3f | %.3f | %.3f | %.3f |" % (name, len(v), v.mean(), q[0], q[1], q[2], q[3])


def fmt_k(k, n):
    lo, hi = L.wilson(k, n)
    return "%d/%d = %.3f [%.3f, %.3f]" % (k, n, k / n if n else float("nan"), lo, hi)


def comp_rows(label, comp_by_ms):
    out = []
    for ms, sizes in comp_by_ms:
        multi = [x for x in sizes if x >= 2]
        out.append("| %s | %.2f | %d | %d | %s |" % (label, ms, len(multi), multi[0] if multi else 0,
                                                    ", ".join(map(str, multi[:5])) or "-"))
    return out


def write_report(path, n, ev, sens):
    lo = ev["loo"]
    t = ev["threshold"]
    k = n["k"]
    ln = ["# POC person-linking report (tasks L1 + L2)", "",
          "**WEAK-LABEL EVALUATION.** Labels are provisional filename leads, not ground truth, and the "
          "number of independent people behind every figure is small (see the people column). Near-duplicate and "
          "same-photograph groups are automatic candidates, not curator-confirmed. Scores are cosine similarities, "
          "not probabilities. Everything is a suggestion, never a confirmed identity. Aggregate numbers only; private "
          "detail is in data/private/ (same_photo_pairs.csv, person_alias_suggestions.csv, label_conflicts.csv, linking_split.json).", "",
          "## Inputs", "",
          "- Faces: %d in %d images (%d images with >=1 face)" % (n["n_faces"], n["n_images"], n["n_images_with_faces"]),
          "- Lead kinds (images): %s" % json.dumps(n["lead_images_per_kind"], sort_keys=True),
          "- Gallery: %d faces, %d people (single-kind leads on single-face images); aliases applied from person_aliases.csv: %d" % (n["n_gallery"], n["n_gallery_people"], n["n_aliases"]),
          "- Image-level leads not in gallery (multi-face or no face): %d" % n["n_image_level"],
          "- Exclusion groups: %d images in a multi-image group, largest group %d images (dup candidates %s, source groups %s, same-photograph pairs %d). "
          "Filename stems use duplicates.normalise_stem with its generic-name filter and group cap (<=%d images)." % (
              n["n_grouped_images"], n["largest_group"], n["dup_used"], n["sg_used"], n["n_same_photo_pairs"], n["max_stem_group"]),
          "- Same-photograph exclusion: face pairs in different images with cosine >= %.2f and eye-line-normalised landmark geometry diff <= %.3f: %d pairs -> %d groups (%d images). "
          "Reporting-only 'adjacent exposure' flag (cosine >= %.2f, geometry <= %.2f, not same-photograph): %d pairs." % (
              n["sp_cos"], n["sp_geom"], n["n_same_photo_pairs"], n["n_same_photo_groups"], n["n_same_photo_images"],
              n["adj_cos"], n["adj_geom"], n["n_adjacent_pairs"]),
          "- Label quality flags (not removed): %d keys with low mean intra-key cosine (label_conflicts.csv); %d alias suggestions for review (not applied)." % (n["n_conflicts"], n["n_alias_sugg"]),
          "- Suggestions: %d faces have >=1 suggestion; top-%d distinct people, max similarity per person" % (n["n_faces_with_sug"], k),
          "- Link threshold for face_links.csv: %.3f (cosine); face links: %d; image-level edges: %d (%d among images with <=%d faces)" % (
              n["threshold"], n["n_links"], n["n_edges"], n["n_edges_small"], SMALL_IMAGE_FACES), ""]
    ln += ["## Before / after versus L1", "",
           "| quantity | L1 | L2 |", "|---|---|---|",
           "| images in an exclusion group | %d | %d |" % (L1["grouped_images"], n["n_grouped_images"]),
           "| face links at %.2f (exclusion groups, no same-photograph rule) | %d | %d |" % (n["threshold"], L1["links"], n["n_links_no_sp"]),
           "| face links at %.2f (with same-photograph exclusion) | - | %d |" % (n["threshold"], n["n_links"]),
           "| image edges | %d | %d |" % (L1["edges"], n["n_edges"]),
           "| gallery | %s | %d faces / %d people |" % (L1["gallery"], n["n_gallery"], n["n_gallery_people"]),
           "| leave-one-image-out top-1 | %s (28 people) | %s (%d people) |" % (L1["loo"], fmt_k(lo["top1"], lo["n_queries"]), lo["n_people"]),
           "| leave-one-image-out top-%d | %s | %s |" % (k, L1["loo5"], fmt_k(lo["topk"], lo["n_queries"])),
           "| multi-face hide-the-lead | %s | any face %s; best face %s (not an accuracy) |" % (
               L1["hide_multi"], fmt_k(ev["hide_multi_any"]["top1"], ev["hide_multi_any"]["n_queries"]),
               fmt_k(ev["hide_multi_best"]["top1"], ev["hide_multi_best"]["n_queries"])),
           "| largest image component at 0.40 | %d | %d (all edges) / %d (<=%d-face images) |" % (L1["largest_comp_040"], n["comp_all"][0][1][0], n["comp_small"][0][1][0], SMALL_IMAGE_FACES),
           "| 2-hop neighbourhood | %s | median %.0f, max %d |" % (L1["hood"], n["hood_median"], n["hood_max"]),
           "| threshold | %s | %.3f chosen on validation people; test people FAR %.4f, TAR %d/%d |" % (
               L1["thr"], t["value"], t["test_far"], t["test_n_same_above"], t["test_n_same"]), ""]
    ln += ["## Link graph", "",
           "Union-find components with >=2 nodes. 'image, all edges' is the L1 definition; 'image, <=%d-face images' uses only edges between images "
           "with at most %d detected faces (crowd photos no longer bridge people); 'face' components join individual faces." % (SMALL_IMAGE_FACES, SMALL_IMAGE_FACES), "",
           "| graph | min score | components (>=2) | largest | top 5 sizes |", "|---|---|---|---|---|"]
    ln += comp_rows("image, all edges", n["comp_all"]) + comp_rows("image, <=%d-face images" % SMALL_IMAGE_FACES, n["comp_small"]) + comp_rows("face", n["comp_face"])
    ln += ["", "Hop-limited neighbourhood (max_hops=%d, min_score=%.2f, all edges): median %.0f, max %d photos reachable per photo; "
           "with <=%d-face edges only: median %.0f, max %d. The viewer marks any chain containing a link below %.2f as weak." % (
               n["max_hops"], n["graph_min_score"], n["hood_median"], n["hood_max"], SMALL_IMAGE_FACES, n["hood_median_small"], n["hood_max_small"], WEAK_LINK), ""]
    ln += ["## Leave-one-image-out retrieval (weak labels)", "",
           "Queries: gallery faces of people with >=2 gallery faces in different groups; the query's own image/near-duplicate/same-photograph group is removed. "
           "Conditional on exactly one detected face in the labelled image. Distractor people in gallery: %d." % lo["n_gallery_people"], "",
           "| metric | value [Wilson 95%] | cluster bootstrap 95% (by person) |", "|---|---|---|",
           "| queries / independent people | %d / %d | |" % (lo["n_queries"], lo["n_people"]),
           "| top-1 | %s | %s |" % (fmt_k(lo["top1"], lo["n_queries"]), fmt_ci(lo["top1_boot"])),
           "| top-%d | %s | %s |" % (k, fmt_k(lo["topk"], lo["n_queries"]), fmt_ci(lo["topk_boot"])), "",
           "Split by people (validation half / test half, seed %d): " % n["seed"] + "; ".join(
               "%s: %d queries / %d people, top-1 %s, top-%d %s" % (h, ev["loo_" + h]["n_queries"], ev["loo_" + h]["n_people"],
                                                                 fmt_k(ev["loo_" + h]["top1"], ev["loo_" + h]["n_queries"]), k,
                                                                 fmt_k(ev["loo_" + h]["topk"], ev["loo_" + h]["n_queries"]))
               for h in ("validation", "test")), ""]
    ln += ["## Sensitivity of leave-one-image-out to the exclusion rules and labels", "",
           "All rows are weak-label numbers. 'People' is the number of independent identities contributing queries; "
           "queries from the same person are correlated, so the Wilson intervals (which treat queries as independent) are too narrow.", "",
           "| variant | queries | people | top-1 [Wilson] | top-%d [Wilson] |" % k, "|---|---|---|---|---|"]
    for name, e in sens:
        ln.append("| %s | %d | %d | %s | %s |" % (name, e["n_queries"], e["n_people"], fmt_k(e["top1"], e["n_queries"]), fmt_k(e["topk"], e["n_queries"])))
    ln += ["", "## Hide-the-lead test (weak labels)", "",
           "For each image with a single-kind lead whose person has >=2 labelled images, the label is withheld and the face(s) are queried.", "",
           "- Single-face image: the one face belongs to the person; hit only if the person is in THAT face's suggestions. Overlaps leave-one-image-out by construction.",
           "- Multi-face image (no face is labelled, mean %.1f faces): 'any face' = the person is in the suggestions of at least one face (optimistic; grows with the number of faces); "
           "'best face' = only the face with the highest top-1 score is read. **The multi-face rows are not an accuracy**: the correct face is unknown and small n." % ev["hide_multi_mean_faces"], "",
           "| image type | images / people | top-1 [Wilson] | top-%d [Wilson] |" % k, "|---|---|---|---|"]
    for name, key in (("single-face image", "hide_single"), ("multi-face, any face", "hide_multi_any"), ("multi-face, best face", "hide_multi_best")):
        h = ev[key]
        ln.append("| %s | %d / %d | %s | %s |" % (name, h["n_queries"], h["n_people"], fmt_k(h["top1"], h["n_queries"]), fmt_k(h["topk"], h["n_queries"])))
    ln += ["", "## Same-person vs different-person cosine", "",
           "Pairs of gallery faces from different exclusion groups. Pairs are not independent; intervals on pair rates are indicative only.", "",
           "| pair type | n pairs | mean | p5 | p50 | p95 | p99 |", "|---|---|---|---|---|---|---|",
           pct_row("same person", ev["_same"]), pct_row("different person", ev["_diff"]), "",
           "Histogram: `%s`" % n["hist"], ""]
    ln += ["## Threshold (selected on validation people, reported on test people)", "",
           "Gallery people were split into validation and test halves (seed %d, saved in linking_split.json). The threshold for false-accept rate %.3f was "
           "chosen on validation pairs only: **%.3f**. Validation: %d same-person / %d different-person pairs (FAR %.4f, TAR %.3f; in-sample). "
           "Test (not used to choose it): same-person accepted %s; different-person accepted %d/%d = %.4f." % (
               n["seed"], t["far"], t["value"], t["val_n_same"], t["val_n_diff"], t["val_far"], t["val_tar"],
               fmt_k(t["test_n_same_above"], t["test_n_same"]), t["test_n_diff_above"], t["test_n_diff"], t["test_far"]),
           "Run threshold used for face_links.csv: %.3f (a fixed provisional value, not the selected one)." % n["threshold"], "",
           "Caveats: filename leads can be wrong; 'different person' pairs may include one real person under two labels (inflates false accepts); "
           "near-duplicate and same-photograph groups are unconfirmed; the test half has few same-person pairs, so its rates are very uncertain.", ""]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(ln))


def count_groups(groups):
    cnt = Counter(groups.values())
    return sum(c for c in cnt.values() if c > 1), (max(cnt.values()) if cnt else 0)


def loo_variant(rows, emb, face_ids, face_images, aliases, dup_pairs, extra_pairs, k, seed):
    _, leads = P.build_people_leads(rows, aliases)
    groups = L.build_image_groups(rows, dup_pairs, extra_pairs)
    fg = [groups.get(im, im) for im in face_images]
    gal, _ = L.build_gallery(face_ids, face_images, leads)
    labels = {im: l.person_key for im, l in leads.items() if l.kind == "single"}
    return L.evaluate_weak(emb, face_images, fg, gal, labels, k, seed)["loo"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    d = ROOT / "data/private"
    v = ROOT / "var/outputs"
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--embeddings", default=str(v / "embeddings.npy"))
    ap.add_argument("--index", default=str(v / "embeddings_index.csv"))
    ap.add_argument("--detections", default=str(v / "detections"), help="per-image JSON (landmarks)")
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--source-groups", default=str(d / "source_groups.csv"))
    ap.add_argument("--aliases", default=str(d / "person_aliases.csv"), help="curator-edited alias_key,canonical_key,note")
    ap.add_argument("--out-dir", default=str(d))
    ap.add_argument("--report", default=str(ROOT / "docs/results/poc_linking_report.md"))
    ap.add_argument("--hist", default=str(v / "linking_cosine_hist.png"))
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help="cosine for face_links.csv")
    ap.add_argument("--far", type=float, default=0.01, help="target false-accept rate for the validation-selected threshold")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--max-hops", type=int, default=2)
    ap.add_argument("--graph-min-score", type=float, default=None, help="default: --threshold")
    ap.add_argument("--same-photo-cos", type=float, default=L.SAME_PHOTO_COS)
    ap.add_argument("--same-photo-geom", type=float, default=L.SAME_PHOTO_GEOM)
    ap.add_argument("--adjacent-cos", type=float, default=L.ADJACENT_COS)
    ap.add_argument("--adjacent-geom", type=float, default=L.ADJACENT_GEOM)
    ap.add_argument("--alias-min-cos", type=float, default=0.6)
    ap.add_argument("--conflict-max-mean", type=float, default=0.35)
    ap.add_argument("--keep-same-group-links", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    gmin = a.threshold if a.graph_min_score is None else a.graph_min_score

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = L.read_rows(a.manifest)
    aliases_path = Path(a.aliases)
    if not aliases_path.exists():  # empty, curator-edited file; never auto-filled
        aliases_path.parent.mkdir(parents=True, exist_ok=True)
        aliases_path.write_text(",".join(P.ALIAS_COLUMNS) + "\n")
    aliases = P.load_aliases(a.aliases)
    face_ids, face_images, emb = L.load_faces(a.embeddings, a.index)
    _, image_leads = P.build_people_leads(rows, aliases)
    dup_pairs = L.read_dup_pairs(a.dup_candidates, a.dup_decisions)
    sg_pairs = L.read_source_groups(a.source_groups)

    # same-photograph pairs (crop-aware); exclusion applied via image groups
    lms = L.load_landmarks(a.detections, face_ids, face_images)
    sp = L.find_same_photo_pairs(emb, face_images, lms, a.same_photo_cos, a.same_photo_geom, a.adjacent_cos, a.adjacent_geom)
    sp_groups, sp_img_pairs = L.same_photo_groups(sp)
    adj_img_pairs = [(r["image_a"], r["image_b"]) for r in sp if r["kind"] == "adjacent_exposure"]
    L.write_csv(out / "same_photo_pairs.csv",
                ["face_a", "face_b", "image_a", "image_b", "cosine", "geometry_diff", "kind", "applied_as_exclusion", "group_id"],
                [(face_ids[r["face_a"]], face_ids[r["face_b"]], r["image_a"], r["image_b"], "%.4f" % r["cosine"],
                  "%.4f" % r["geom_diff"], r["kind"], int(r["kind"] == "same_photo"),
                  sp_groups.get(r["image_a"], "") if r["kind"] == "same_photo" else "") for r in sp])
    n_sp = sum(1 for r in sp if r["kind"] == "same_photo")

    res = L.run_link_pipeline(emb, face_ids, face_images, rows, image_leads, dup_pairs, sg_pairs + sp_img_pairs,
                              a.threshold, a.k, a.keep_same_group_links)
    res0 = L.run_link_pipeline(emb, face_ids, face_images, rows, image_leads, dup_pairs, sg_pairs,
                               a.threshold, a.k, a.keep_same_group_links)  # without same-photograph rule
    sug, gallery = res["suggestions"], res["gallery"]
    sug_rows = []
    for q in sorted(sug):
        for r, (pk, sc, sup) in enumerate(sug[q], 1):
            sug_rows.append((face_ids[q], r, pk, "%.4f" % sc, face_ids[sup], face_images[sup]))
    L.write_csv(out / "face_suggestions.csv",
                ["face_id", "rank", "person_key", "score", "supporting_face_id", "supporting_image_id"], sug_rows)
    L.write_csv(out / "face_links.csv", ["face_a", "face_b", "cosine", "rank_note"],
                [(face_ids[x], face_ids[y], "%.4f" % c, note) for x, y, c, note in res["links"]])
    nfaces = Counter(face_images)
    edges = res["edges"]
    small_edges = L.image_edges(res["links"], face_images, SMALL_IMAGE_FACES)
    L.write_csv(out / "link_edges.csv", ["image_a", "image_b", "score", "max_faces_in_pair"],
                [(x, y, "%.4f" % s, max(nfaces[x], nfaces[y])) for (x, y), s in sorted(edges.items(), key=lambda t: (-t[1], t[0]))])
    all_images = sorted({r["image_id"] for r in rows})
    comp = L.components(edges, all_images, gmin)
    sizes = Counter(comp.values())
    L.write_csv(out / "link_components.csv", ["image_id", "component", "size"],
                [(i, comp[i], sizes[comp[i]]) for i in all_images])

    # label quality + alias suggestions (private, for the curator; never applied)
    conflicts = L.label_conflicts(emb, gallery, res["face_group"], a.conflict_max_mean)
    L.write_csv(out / "label_conflicts.csv", ["person_key", "n_gallery_faces", "mean_cosine", "min_cosine", "max_cosine", "flag"],
                [(p, n, "%.3f" % m, "%.3f" % lo_, "%.3f" % hi, "label_conflict") for p, n, m, lo_, hi in conflicts])
    sugg_rows = [(al, cn, "reviewer_L1", "", "", "from independent L1 review; check before applying") for al, cn in sorted(REVIEWER_ALIASES.items())]
    seen = {(r[0], r[1]) for r in sugg_rows}
    for r in L.suggest_aliases(emb, gallery, res["face_group"], a.alias_min_cos):
        if (r["alias_key"], r["canonical_key"]) in seen or (r["canonical_key"], r["alias_key"]) in seen:
            continue
        sugg_rows.append((r["alias_key"], r["canonical_key"], "embedding_name_overlap", "%.3f" % r["cosine"], r["shared_tokens"],
                          "gallery faces cosine>=%.2f in different images; share name token(s)" % a.alias_min_cos))
    L.write_csv(out / "person_alias_suggestions.csv",
                ["alias_key", "canonical_key", "source", "cosine", "shared_tokens", "note"], sugg_rows)

    image_labels = {im: l.person_key for im, l in image_leads.items() if l.kind == "single"}
    split = L.make_split(gallery, a.seed)
    (out / "linking_split.json").write_text(json.dumps(split, indent=1, sort_keys=True))
    ev = L.evaluate_weak(emb, face_images, res["face_group"], gallery, image_labels, a.k, a.seed, a.far, split=split)
    Path(a.hist).parent.mkdir(parents=True, exist_ok=True)
    hist_png(ev["_same"], ev["_diff"], ev["threshold"]["value"], a.hist)

    # sensitivity (leave-one-image-out)
    rev_aliases = dict(REVIEWER_ALIASES)
    sens = [("raw (L2 exclusion groups, no same-photograph rule, no aliases)", loo_variant(rows, emb, face_ids, face_images, {}, dup_pairs, sg_pairs, a.k, a.seed)),
            ("same-photograph pairs excluded", loo_variant(rows, emb, face_ids, face_images, {}, dup_pairs, sg_pairs + sp_img_pairs, a.k, a.seed)),
            ("same-photograph + adjacent exposures excluded", loo_variant(rows, emb, face_ids, face_images, {}, dup_pairs, sg_pairs + sp_img_pairs + adj_img_pairs, a.k, a.seed)),
            ("same-photograph excluded + person_aliases.csv applied (%d aliases; the reported primary result)" % len(aliases),
             ev["loo"]),
            ("same-photograph excluded + reviewer-suggested aliases applied (sensitivity only, not applied in outputs)",
             loo_variant(rows, emb, face_ids, face_images, {**rev_aliases, **aliases}, dup_pairs, sg_pairs + sp_img_pairs, a.k, a.seed))]

    # link-graph reports
    mss = sorted({gmin} | {m for m in (0.4, 0.5, 0.6, 0.7) if m >= a.threshold})
    fedges = L.face_edges(res["links"])
    comp_all = [(ms, L.component_sizes(L.components(edges, all_images, ms))) for ms in mss]
    comp_small = [(ms, L.component_sizes(L.components(small_edges, all_images, ms))) for ms in mss]
    comp_face = [(ms, L.component_sizes(L.components(fedges, range(len(face_ids)), ms))) for ms in mss]
    hoods = [len(L.neighbourhood(edges, i, a.max_hops, gmin)) for i in {x for e in edges for x in e}] or [0]
    hoods_s = [len(L.neighbourhood(small_edges, i, a.max_hops, gmin)) for i in {x for e in small_edges for x in e}] or [0]
    lead_kinds = Counter(l.kind for l in image_leads.values())
    n_grouped, largest = count_groups(res["groups"])
    ctx = dict(n_faces=len(face_ids), n_images=len(rows), n_images_with_faces=len(set(face_images)),
               lead_images_per_kind=dict(lead_kinds), n_gallery=len(gallery),
               n_gallery_people=len({g[1] for g in gallery}), n_image_level=len(res["image_level"]),
               n_grouped_images=n_grouped, largest_group=largest, max_stem_group=D.MAX_STEM_GROUP,
               dup_used="%d pairs" % len(dup_pairs) if dup_pairs else "absent/empty",
               sg_used="%d pairs" % len(sg_pairs) if sg_pairs else "absent/empty",
               n_same_photo_pairs=n_sp, n_same_photo_groups=len(set(sp_groups.values())), n_same_photo_images=len(sp_groups),
               n_adjacent_pairs=len(sp) - n_sp, sp_cos=a.same_photo_cos, sp_geom=a.same_photo_geom,
               adj_cos=a.adjacent_cos, adj_geom=a.adjacent_geom, n_conflicts=len(conflicts),
               n_alias_sugg=len(sugg_rows), n_aliases=len(aliases),
               n_faces_with_sug=sum(1 for q in sug if sug[q]), k=a.k, threshold=a.threshold, seed=a.seed,
               n_links=len(res["links"]), n_links_no_sp=len(res0["links"]), n_edges=len(edges), n_edges_small=len(small_edges),
               comp_all=comp_all, comp_small=comp_small, comp_face=comp_face,
               max_hops=a.max_hops, graph_min_score=gmin, hood_median=float(np.median(hoods)), hood_max=int(max(hoods)),
               hood_median_small=float(np.median(hoods_s)), hood_max_small=int(max(hoods_s)),
               hist=str(Path(a.hist).relative_to(ROOT)) if str(a.hist).startswith(str(ROOT)) else a.hist)
    write_report(a.report, ctx, ev, [(nm, e) for nm, e in sens])
    cfg = dict(task="L2-build-links", args=vars(a), n_faces=len(face_ids), n_gallery=len(gallery),
               n_links=len(res["links"]), validation_threshold=ev["threshold"]["value"],
               n_same_photo_pairs=n_sp, n_adjacent_pairs=len(sp) - n_sp,
               note="suggestions only; weak filename-lead labels")
    (out / "face_links.config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True, default=str))
    print(json.dumps(dict(faces=len(face_ids), gallery=len(gallery), people=ctx["n_gallery_people"],
                          grouped_images=n_grouped, largest_group=largest, links=len(res["links"]),
                          links_without_same_photo_rule=len(res0["links"]), edges=len(edges), same_photo_pairs=n_sp,
                          same_photo_groups=ctx["n_same_photo_groups"], adjacent=len(sp) - n_sp, loo=ev["loo"]["top1_rate"],
                          validation_threshold=ev["threshold"]["value"]), default=float))


if __name__ == "__main__":
    main()
