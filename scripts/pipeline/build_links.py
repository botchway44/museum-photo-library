#!/usr/bin/env python
"""Tasks L1/L2: gallery, suggestions, face links, link graph, weak-label evaluation + report.
SUGGESTIONS ONLY; leads are filename text, not ground truth.
Usage: .venv/bin/python scripts/pipeline/build_links.py [--threshold 0.40] [--far 0.01] ...
"""
import argparse
import csv
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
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
          "- Gallery: %d faces, %d people (single-kind leads on single-face images); person keys merged by aliases: %d (%s; provisional auto merges %s)" % (
              n["n_gallery"], n["n_gallery_people"], n["n_aliases"], ", ".join("%s %d" % kv for kv in sorted(n["alias_by_status"].items())) or "none",
              "ON" if n["aliases_auto"] else "OFF (--no-aliases-auto)"),
          "- Image-level leads not in gallery (multi-face or no face): %d" % n["n_image_level"],
          "- Exclusion groups: %d images in a multi-image group, largest group %d images (dup candidates %s, source groups %s, same-photograph pairs %d). "
          "Filename stems use duplicates.normalise_stem with its generic-name filter and group cap (<=%d images)." % (
              n["n_grouped_images"], n["largest_group"], n["dup_used"], n["sg_used"], n["n_same_photo_pairs"], n["max_stem_group"]),
          "- Same-photograph exclusion (two criteria, both automatic and unconfirmed): (1) face pairs in different images with cosine >= %.2f and eye-line-normalised landmark geometry diff <= %.3f: %d pairs; "
          "(2) reproductions below that cosine: cosine >= %.2f AND geometry <= %.3f AND image aspect ratios within x%.2f AND both faces >= %d px AND (filename-stem/accession match, images with <= %d faces only, OR face-crop pHash distance <= %d of 64 bits): %d pairs, of which %d join images no other rule already grouped. "
          "Together %d pairs -> %d groups (%d images). A sample of the new criterion-2 groupings is in %s (private contact sheet). "
          "Reporting-only 'same-sitting' flag (adjacent exposure: cosine >= %.2f, geometry <= %.2f, not same-photograph): %d pairs." % (
              n["sp_cos"], n["sp_geom"], n["n_sp1"], n["repro_cos"], n["repro_geom"], n["repro_aspect"], L.REPRO_MIN_FACE, L.REPRO_STEM_MAX_FACES, n["repro_phash"], n["n_sp2"], n["n_sp2_new"],
              n["n_same_photo_pairs"], n["n_same_photo_groups"], n["n_same_photo_images"], n["review_dir"],
              n["adj_cos"], n["adj_geom"], n["n_adjacent_pairs"]),
          "- Label quality flags (not removed): %d keys with low mean intra-key cosine (label_conflicts.csv); %d alias suggestions for review (person_alias_suggestions.csv; the 'auto' ones are applied provisionally, see docs/reference/ALIASES.md)." % (n["n_conflicts"], n["n_alias_sugg"]),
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
    ba = n.get("alias_ba")
    if ba:
        b, af = ba["before"], ba["after"]
        eb, ea = b["ev"], af["ev"]

        def half(e, h):
            x = e["loo_" + h]
            return "%s (%d queries / %d people)" % (fmt_k(x["top1"], x["n_queries"]), x["n_queries"], x["n_people"])
        ln += ["## Provisional name aliases: before / after", "",
               "'Before' repeats this run without the provisional auto aliases (--no-aliases-auto); 'after' is the primary run above. Same same-photograph "
               "exclusions in both (%d same-photograph pairs, %d groups, %d images); only person keys differ. %d person keys were merged "
               "(%s). Weak-label numbers, aliases are automatic and unconfirmed; merging can only move a person's faces into one key." % (
                   n["n_same_photo_pairs"], n["n_same_photo_groups"], n["n_same_photo_images"], ba["n_merged_keys"],
                   ", ".join("%s %d" % kv for kv in sorted(ba["by_status"].items()))), "",
               "| quantity | before (no auto aliases) | after (auto aliases) |", "|---|---|---|",
               "| gallery | %d faces / %d people | %d faces / %d people |" % (b["n_gallery"], b["n_people"], af["n_gallery"], af["n_people"]),
               "| independent people with leave-one-image-out queries | %d | %d |" % (eb["loo"]["n_people"], ea["loo"]["n_people"]),
               "| leave-one-image-out queries | %d | %d |" % (eb["loo"]["n_queries"], ea["loo"]["n_queries"]),
               "| top-1 | %s | %s |" % (fmt_k(eb["loo"]["top1"], eb["loo"]["n_queries"]), fmt_k(ea["loo"]["top1"], ea["loo"]["n_queries"])),
               "| top-%d | %s | %s |" % (k, fmt_k(eb["loo"]["topk"], eb["loo"]["n_queries"]), fmt_k(ea["loo"]["topk"], ea["loo"]["n_queries"])),
               "| person units for the split | %d | %d |" % (b["n_units"], af["n_units"]),
               "| validation half, top-1 | %s | %s |" % (half(eb, "validation"), half(ea, "validation")),
               "| test half, top-1 | %s | %s |" % (half(eb, "test"), half(ea, "test")),
               "| face links at %.2f / image edges | %d / %d | %d / %d |" % (n["threshold"], b["n_links"], b["n_edges"], af["n_links"], af["n_edges"]),
               "| threshold chosen on validation people | %.3f | %.3f |" % (eb["threshold"]["value"], ea["threshold"]["value"]),
               "", "Merging keys changes which pairs count as 'same person'; more same-person queries can move top-1 either way. Reading the change as an accuracy gain would be wrong: "
               "both columns use the same provisional filename labels and the merged keys are unconfirmed. In particular the detector uses face similarity as evidence "
               "(a merge needs faces that do not contradict, and pairs with supporting faces are merged), so the merged people are by construction the ones whose faces "
               "already look alike: that is circular and raises leave-one-image-out top-1 mechanically. The table shows the effect of the merge, not an improvement of the model.", ""]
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
           "**Split by person units** (seed %d): the validation/test split is made over %d merged person units, not over raw keys. A unit is a connected component of identical person_key, "
           "possibly-same pairs (person_aliases.csv and person_alias_suggestions.csv; used only to keep such people on one side, labels are unchanged) and people whose gallery faces share an exclusion group; "
           "%d multi-person units (%d people) were kept whole and asserted not to straddle the halves." % (n["seed"], n["n_split_units_total"], n["n_units"], n["n_unit_people"]), "",
           "| half | queries | people | top-1 [Wilson] | top-1 person-cluster bootstrap | top-%d [Wilson] | top-%d cluster bootstrap |" % (k, k), "|---|---|---|---|---|---|---|"]
    for h in ("validation", "test"):
        e = ev["loo_" + h]
        ln.append("| %s | %d | %d | %s | %s | %s | %s |" % (h, e["n_queries"], e["n_people"], fmt_k(e["top1"], e["n_queries"]), fmt_ci(e["top1_boot"]),
                                                        fmt_k(e["topk"], e["n_queries"]), fmt_ci(e["topk_boot"])))
    ln += ["", "With about %d and %d people in the two halves this comparison has very little statistical power. Person-cluster intervals from so few people are wide, and a bootstrap that "
           "resamples a handful of people can degenerate (an interval of [1.000, 1.000] only says every resampled person was a hit; it is not evidence of perfection). "
           "The gap between the halves mostly reflects which people fall on which side: the person with the most queries (%d) is in the %s half. "
           "The split exists to keep the threshold selection honest (see below); it does NOT demonstrate that top-1 generalises to new people, and no claim of that kind is made." % (
               ev["loo_validation"]["n_people"], ev["loo_test"]["n_people"], n["pp"]["largest_person_queries"], n["largest_half"]), ""]
    ln += ["## Sensitivity of leave-one-image-out to the exclusion rules and labels", "",
           "All rows are weak-label numbers. 'People' is the number of independent identities contributing queries; "
           "queries from the same person are correlated, so the Wilson intervals (which treat queries as independent) are too narrow. "
           "The primary headline is the bold row; 'same-sitting' excludes adjacent exposures of the same sitter (cosine >= %.2f, geometry <= %.2f), a stricter test that removes near-neighbours taken at one sitting." % (n["adj_cos"], n["adj_geom"]), "",
           "| variant | queries | people | top-1 [Wilson] | top-%d [Wilson] |" % k, "|---|---|---|---|---|"]
    for name, e in sens:
        ln.append("| %s | %d | %d | %s | %s |" % (name, e["n_queries"], e["n_people"], fmt_k(e["top1"], e["n_queries"]), fmt_k(e["topk"], e["n_queries"])))
    pp = n["pp"]
    ln += ["", "## Per-person breakdown (primary leave-one-image-out queries)", "",
           "People are anonymised (P01 = most queries); names are in data/private/linking_per_person.csv. Queries from one person are not independent, "
           "and the largest person (%d queries of %d) carries a large share of the pooled number." % (pp["largest_person_queries"], lo["n_queries"]), "",
           "| person | queries | top-1 hits | top-%d hits |" % k, "|---|---|---|---|"]
    for i, (_, nq, h1, hk) in enumerate(pp["per_person"], 1):
        ln.append("| P%02d | %d | %d | %d |" % (i, nq, h1, hk))
    lp, wl, mc, cp = pp["leave_one_person_out"], pp["without_largest"], pp["macro"], pp["capped"]
    ln += ["", "| sensitivity | top-1 | top-%d |" % k, "|---|---|---|",
           "| pooled (primary) | %s | %s |" % (fmt_k(lo["top1"], lo["n_queries"]), fmt_k(lo["topk"], lo["n_queries"])),
           "| leave-one-person-out, range over dropping each person | %.3f to %.3f | %.3f to %.3f |" % (lp["top1"] + lp["topk"]),
           "| without the largest person (%d queries): %d queries / %d people | %s | %s |" % (
               pp["largest_person_queries"], wl["n_queries"], wl["n_people"], fmt_k(wl["top1"], wl["n_queries"]) + " cluster " + fmt_ci(wl["top1_boot"]),
               fmt_k(wl["topk"], wl["n_queries"]) + " cluster " + fmt_ci(wl["topk_boot"])),
           "| macro average over people (each person weighs 1), person bootstrap | %.3f %s | %.3f %s |" % (mc["top1"], fmt_ci(mc["top1_boot"]), mc["topk"], fmt_ci(mc["topk_boot"])),
           "| each person capped at %d queries (effective n %d) | %.3f | %.3f |" % (pp["cap"], cp["n_effective"], cp["top1"], cp["topk"]), ""]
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
           "near-duplicate and same-photograph groups are unconfirmed; same-person pairs are not independent (a person with n labelled images contributes n(n-1)/2 of them, so a few people with many images dominate the test pairs); the effective sample is the handful of test people.", ""]
    vals = [e["top1_rate"] for _, e in sens]
    npeople = sorted({e["n_people"] for _, e in sens})
    ln += ["## What may be claimed (and what may not)", "",
           "Everything below rests on WEAK labels (filename text) and on a small number of people (%d to %d contribute queries, depending on the exclusion rule and alias choice; "
           "about 20-29 people in round terms)." % (npeople[0], npeople[-1]), "",
           "May be said:", "",
           "- On weak filename labels, with same-photograph copies excluded (criteria 1 + 2), leave-one-image-out top-1 was %s and top-%d %s; person-clustered 95%% intervals %s and %s. "
           "Across the exclusion/alias variants in the sensitivity table top-1 ranged from %.3f to %.3f. These are suggestion-retrieval rates against provisional labels, not identification accuracies." % (
               fmt_k(lo["top1"], lo["n_queries"]), k, fmt_k(lo["topk"], lo["n_queries"]), fmt_ci(lo["top1_boot"]), fmt_ci(lo["topk_boot"]), min(vals), max(vals)),
           "- The same-sitting sensitivity (adjacent exposures also removed) and the per-person/leave-one-person-out rows show how far the number moves with one person or with near-neighbour photographs; the headline should be read with that spread, not as a point value.",
           "- The only held-out statement: a cosine cutoff chosen on validation people's pairs only (%.3f for target false-accept rate %.3f) accepted %d of %d same-person pairs and %d of %d different-person pairs of the test people "
           "(only %d same-person test pairs; Wilson interval for the accepted share %s). Name variants are unresolved, so some 'different-person' pairs may be one real person under two labels, and some 'same-person' pairs may be mislabelled; the rates can be off in either direction." % (
               t["value"], t["far"], t["test_n_same_above"], t["test_n_same"], t["test_n_diff_above"], t["test_n_diff"], t["test_n_same"], fmt_ci(L.wilson(t["test_n_same_above"], t["test_n_same"]))), "",
           "May not be said:", "",
           "- No identity accuracy: a top-1 hit means the nearest labelled person's filename equals another photograph's filename, not that the person is who the label says.",
           "- No claim that top-1 generalises to new people, and no claim from the validation-versus-test difference (about %d and %d people in the halves, no power)." % (ev["loo_validation"]["n_people"], ev["loo_test"]["n_people"]),
           "- No claim about the wider collection, about people with a single labelled photograph (they cannot be queried), or about crowd/multi-face photographs (the multi-face rows are not an accuracy).",
           "- Scores are cosine similarities, not probabilities; same-photograph and near-duplicate groups are automatic and not curator-confirmed.", ""]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(ln))


def write_contact_sheet(pairs, rows, boxes, root, out_dir, n=12, seed=0, per_row=2, height=240):
    """Side-by-side sheet of a deterministic sample of criterion-2 same-photograph pairs for the
    curator to eyeball (private: var/outputs only). Returns the list of sampled pairs."""
    import random
    from PIL import Image, ImageDraw, ImageOps
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    man = {r["image_id"]: r for r in rows}
    pick = random.Random(seed).sample(pairs, min(n, len(pairs))) if pairs else []

    def tile(face, im_id, cap):
        im = ImageOps.exif_transpose(Image.open(Path(root) / man[im_id]["path"])).convert("RGB")
        d = ImageDraw.Draw(im)
        if boxes[face]:
            x, y, w, h = boxes[face]
            d.rectangle([x, y, x + w, y + h], outline=(255, 0, 0), width=max(2, im.height // 150))
        sc = height / im.height
        im = im.resize((max(1, int(im.width * sc)), height))
        canvas = Image.new("RGB", (im.width, height + 16), (255, 255, 255))
        canvas.paste(im, (0, 16))
        ImageDraw.Draw(canvas).text((2, 2), cap, fill=(0, 0, 0))
        return canvas

    cells = []
    for r in pick:
        cap = "cos %.2f geom %.3f %s" % (r["cosine"], r["geom_diff"], r.get("evidence", ""))
        cells.append((tile(r["face_a"], r["image_a"], cap + " | " + r["image_a"][:6]),
                      tile(r["face_b"], r["image_b"], r["image_b"][:6])))
    rowsimg = []
    for i in range(0, len(cells), per_row):
        chunk = cells[i:i + per_row]
        w = sum(a.width + b.width + 24 for a, b in chunk)
        canvas = Image.new("RGB", (w, height + 24), (230, 230, 230))
        x = 0
        for a, b in chunk:
            canvas.paste(a, (x, 0)); x += a.width + 4
            canvas.paste(b, (x, 0)); x += b.width + 20
        rowsimg.append(canvas)
    if rowsimg:
        W = max(r.width for r in rowsimg)
        sheet = Image.new("RGB", (W, sum(r.height for r in rowsimg)), (255, 255, 255))
        y = 0
        for r in rowsimg:
            sheet.paste(r, (0, y)); y += r.height
        sheet.save(out_dir / "criterion2_sample.jpg", quality=85)
    L.write_csv(out_dir / "criterion2_sample.csv", ["image_a", "image_b", "cosine", "geometry_diff", "evidence", "adds_new_grouping"],
                [(r["image_a"], r["image_b"], "%.4f" % r["cosine"], "%.4f" % r["geom_diff"], r.get("evidence", ""), int(r.get("new", True))) for r in pick])
    return pick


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
    P.add_alias_args(ap, d)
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
    ap.add_argument("--repro-cos", type=float, default=L.REPRO_COS)
    ap.add_argument("--repro-geom", type=float, default=L.REPRO_GEOM)
    ap.add_argument("--repro-aspect", type=float, default=L.REPRO_ASPECT_MAX)
    ap.add_argument("--repro-phash", type=int, default=L.REPRO_PHASH_MAX)
    ap.add_argument("--image-root", default=str(ROOT), help="manifest paths are relative to this (for face-crop pHash)")
    ap.add_argument("--review-dir", default=str(v / "same_photo_review"))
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
    aliases, alias_status, alias_skipped = P.alias_args_to_mapping(a)  # rejected > confirmed > manual > auto (provisional)
    alias_by_status = Counter(alias_status.values())
    face_ids, face_images, emb = L.load_faces(a.embeddings, a.index)
    _, image_leads = P.build_people_leads(rows, aliases, alias_status)
    dup_pairs = L.read_dup_pairs(a.dup_candidates, a.dup_decisions)
    sg_pairs = L.read_source_groups(a.source_groups)

    # same-photograph pairs (crop-aware); exclusion applied via image groups.
    # criterion 1: cosine/geometry; criterion 2: reproductions (low cosine, tight geometry + aspect + stem/pHash)
    lms = L.load_landmarks(a.detections, face_ids, face_images)
    boxes = L.load_boxes(a.detections, face_ids, face_images)
    rc = L.ReproCheck(rows, face_images, boxes, a.image_root, a.repro_aspect, a.repro_phash)
    sp = L.find_same_photo_pairs(emb, face_images, lms, a.same_photo_cos, a.same_photo_geom, a.adjacent_cos, a.adjacent_geom,
                                 cos_repro=a.repro_cos, geom_repro=a.repro_geom, repro_check=rc)
    sp_groups, sp_img_pairs = L.same_photo_groups(sp)
    sp1_img_pairs = [(r["image_a"], r["image_b"]) for r in sp if r["kind"] == "same_photo" and r["criterion"] == 1]
    adj_img_pairs = [(r["image_a"], r["image_b"]) for r in sp if r["kind"] == "adjacent_exposure"]
    L.write_csv(out / "same_photo_pairs.csv",
                ["face_a", "face_b", "image_a", "image_b", "cosine", "geometry_diff", "kind", "criterion", "repro_evidence",
                 "applied_as_exclusion", "group_id"],
                [(face_ids[r["face_a"]], face_ids[r["face_b"]], r["image_a"], r["image_b"], "%.4f" % r["cosine"],
                  "%.4f" % r["geom_diff"], r["kind"], r["criterion"] or "", rc.why.get((r["face_a"], r["face_b"]), "") if r["criterion"] == 2 else "",
                  int(r["kind"] == "same_photo"),
                  sp_groups.get(r["image_a"], "") if r["kind"] == "same_photo" else "") for r in sp])
    n_sp = sum(1 for r in sp if r["kind"] == "same_photo")
    n_sp1 = sum(1 for r in sp if r["criterion"] == 1)
    n_sp2 = sum(1 for r in sp if r["criterion"] == 2)
    # how many criterion-2 pairs join images that no other rule (dups, stems, source groups, criterion 1) already groups
    g_wo2 = L.build_image_groups(rows, dup_pairs, sg_pairs + sp1_img_pairs)
    new2 = []
    for r in sp:
        if r["criterion"] == 2:
            r["evidence"] = rc.why.get((r["face_a"], r["face_b"]), "")
            r["new"] = g_wo2.get(r["image_a"], r["image_a"]) != g_wo2.get(r["image_b"], r["image_b"])
            if r["new"]:
                new2.append(r)
    review_sample = write_contact_sheet(new2, rows, boxes, a.image_root, a.review_dir, seed=a.seed)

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
    # rows written by detect_aliases.py (source alias_detect_*) are that script's output: keep them verbatim
    sugg_file = out / "person_alias_suggestions.csv"
    prev_rows = L.read_rows(sugg_file) if sugg_file.exists() else []
    detect_rows = [r for r in prev_rows if (r.get("source") or "").startswith("alias_detect")]
    prev_pairs = P.load_alias_pairs(sugg_file)  # earlier file, read before it is rewritten
    if not a.aliases_auto:  # --no-aliases-auto: the detector's pairs do not influence anything (old behaviour)
        dp = {(r["alias_key"].strip().lower(), r["canonical_key"].strip().lower()) for r in detect_rows}
        prev_pairs = [p for p in prev_pairs if p not in dp]
    L.write_csv(sugg_file, ["alias_key", "canonical_key", "source", "cosine", "shared_tokens", "note"],
                sugg_rows + [(r["alias_key"], r["canonical_key"], r["source"], r["cosine"], r["shared_tokens"], r["note"]) for r in detect_rows])

    image_labels = {im: l.person_key for im, l in image_leads.items() if l.kind == "single"}
    # person units for the split: identical key, possibly-same people (alias suggestions + curator aliases,
    # this run's and any earlier file), people sharing an exclusion group. Used ONLY for the split.
    alias_pairs = P.load_alias_pairs(a.aliases) + prev_pairs + [(r[0], r[1]) for r in sugg_rows] + list(aliases.items())
    units = L.person_units(gallery, res["face_group"], alias_pairs)
    split = L.make_split(gallery, a.seed, units)
    L.assert_split_respects_units(split, units)
    (out / "linking_split.json").write_text(json.dumps(split, indent=1, sort_keys=True))
    ev = L.evaluate_weak(emb, face_images, res["face_group"], gallery, image_labels, a.k, a.seed, a.far, split=split)
    alias_ba = None
    if a.aliases_auto and aliases:
        # before = the same run without the provisional auto aliases (manual/confirmed/rejected precedence unchanged)
        base_map, base_status, _ = P.load_alias_sources(a.aliases, a.aliases_confirmed, a.aliases_rejected, a.aliases_auto_file, False)
        _, leads_b = P.build_people_leads(rows, base_map, base_status)
        res_b = L.run_link_pipeline(emb, face_ids, face_images, rows, leads_b, dup_pairs, sg_pairs + sp_img_pairs,
                                    a.threshold, a.k, a.keep_same_group_links)
        dpairs = {(r["alias_key"].strip().lower(), r["canonical_key"].strip().lower()) for r in detect_rows}
        pairs_b = P.load_alias_pairs(a.aliases) + [p_ for p_ in prev_pairs if p_ not in dpairs] + \
            [(r[0], r[1]) for r in sugg_rows] + list(base_map.items())
        units_b = L.person_units(res_b["gallery"], res_b["face_group"], pairs_b)
        split_b = L.make_split(res_b["gallery"], a.seed, units_b)
        L.assert_split_respects_units(split_b, units_b)
        labels_b = {im: l.person_key for im, l in leads_b.items() if l.kind == "single"}
        ev_b = L.evaluate_weak(emb, face_images, res_b["face_group"], res_b["gallery"], labels_b, a.k, a.seed, a.far, split=split_b)
        alias_ba = dict(
            before=dict(ev=ev_b, n_gallery=len(res_b["gallery"]), n_people=len({g[1] for g in res_b["gallery"]}),
                        n_units=len({units_b[p] for p in {g[1] for g in res_b["gallery"]}}), n_links=len(res_b["links"]),
                        n_edges=len(res_b["edges"]), val_people=len(split_b["validation"]), test_people=len(split_b["test"])),
            after=dict(ev=ev, n_gallery=len(gallery), n_people=len({g[1] for g in gallery}),
                       n_units=len({units[p] for p in {g[1] for g in gallery}}), n_links=len(res["links"]),
                       n_edges=len(edges), val_people=len(split["validation"]), test_people=len(split["test"])),
            n_merged_keys=len(aliases), by_status=dict(alias_by_status), skipped=len(alias_skipped))
    Path(a.hist).parent.mkdir(parents=True, exist_ok=True)
    hist_png(ev["_same"], ev["_diff"], ev["threshold"]["value"], a.hist)

    # sensitivity (leave-one-image-out)
    rev_aliases = dict(REVIEWER_ALIASES)
    sens = [("raw (exclusion groups of L2: dups, stems; no same-photograph rule, no aliases)", loo_variant(rows, emb, face_ids, face_images, {}, dup_pairs, sg_pairs, a.k, a.seed)),
            ("same-photograph criterion 1 only (cosine >= %.2f)" % a.same_photo_cos, loo_variant(rows, emb, face_ids, face_images, {}, dup_pairs, sg_pairs + sp1_img_pairs, a.k, a.seed)),
            ("**PRIMARY: same-photograph criteria 1 + 2 excluded** (aliases applied: %d keys merged; %s)" % (len(aliases), ", ".join("%s %d" % kv for kv in sorted(alias_by_status.items())) or "none"), ev["loo"]),
            ("primary + same-sitting excluded (adjacent exposure: cosine >= %.2f and geometry <= %.2f)" % (a.adjacent_cos, a.adjacent_geom),
             loo_variant(rows, emb, face_ids, face_images, aliases, dup_pairs, sg_pairs + sp_img_pairs + adj_img_pairs, a.k, a.seed)),
            ("primary + reviewer-suggested aliases applied (sensitivity only, not applied in outputs)",
             loo_variant(rows, emb, face_ids, face_images, {**rev_aliases, **aliases}, dup_pairs, sg_pairs + sp_img_pairs, a.k, a.seed))]
    pp = L.per_person_sensitivity(ev["_loo_rows"], cap=3, seed=a.seed)
    L.write_csv(out / "linking_per_person.csv", ["person_key", "n_queries", "top1_hits", "topk_hits", "half"],
                [(pk, n_, h1, hk, "validation" if pk in set(split["validation"]) else "test") for pk, n_, h1, hk in pp["per_person"]])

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
               n_sp1=n_sp1, n_sp2=n_sp2, n_sp2_new=len(new2), n_review_sample=len(review_sample), review_dir=str(a.review_dir), pp=pp,
               repro_cos=a.repro_cos, repro_geom=a.repro_geom, repro_aspect=a.repro_aspect, repro_phash=a.repro_phash,
               largest_half="test" if pp["per_person"][0][0] in set(split["test"]) else "validation", n_units=len(split["units"]), n_split_units_total=len({units[p] for p in {g[1] for g in gallery}}), n_unit_people=sum(len(u) for u in split["units"]),
               n_same_photo_pairs=n_sp, n_same_photo_groups=len(set(sp_groups.values())), n_same_photo_images=len(sp_groups),
               n_adjacent_pairs=len(sp) - n_sp, sp_cos=a.same_photo_cos, sp_geom=a.same_photo_geom,
               adj_cos=a.adjacent_cos, adj_geom=a.adjacent_geom, n_conflicts=len(conflicts),
               n_alias_sugg=len(sugg_rows) + len(detect_rows), n_aliases=len(aliases), alias_by_status=dict(alias_by_status),
               aliases_auto=bool(a.aliases_auto), alias_ba=alias_ba, n_alias_skipped=len(alias_skipped),
               n_faces_with_sug=sum(1 for q in sug if sug[q]), k=a.k, threshold=a.threshold, seed=a.seed,
               n_links=len(res["links"]), n_links_no_sp=len(res0["links"]), n_edges=len(edges), n_edges_small=len(small_edges),
               comp_all=comp_all, comp_small=comp_small, comp_face=comp_face,
               max_hops=a.max_hops, graph_min_score=gmin, hood_median=float(np.median(hoods)), hood_max=int(max(hoods)),
               hood_median_small=float(np.median(hoods_s)), hood_max_small=int(max(hoods_s)),
               hist=str(Path(a.hist).relative_to(ROOT)) if str(a.hist).startswith(str(ROOT)) else a.hist)
    write_report(a.report, ctx, ev, [(nm, e) for nm, e in sens])
    cfg = dict(task="L2-build-links", args=vars(a), n_faces=len(face_ids), n_gallery=len(gallery),
               n_links=len(res["links"]), validation_threshold=ev["threshold"]["value"],
               n_same_photo_pairs=n_sp, n_same_photo_criterion1=n_sp1, n_same_photo_criterion2=n_sp2,
               n_same_photo_criterion2_new_groupings=len(new2), n_adjacent_pairs=len(sp) - n_sp,
               n_split_units=len(split["units"]), note="suggestions only; weak filename-lead labels")
    (out / "face_links.config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True, default=str))
    print(json.dumps(dict(faces=len(face_ids), gallery=len(gallery), people=ctx["n_gallery_people"],
                          grouped_images=n_grouped, largest_group=largest, links=len(res["links"]),
                          links_without_same_photo_rule=len(res0["links"]), edges=len(edges), same_photo_pairs=n_sp,
                          same_photo_groups=ctx["n_same_photo_groups"], adjacent=len(sp) - n_sp, loo=ev["loo"]["top1_rate"],
                          validation_threshold=ev["threshold"]["value"]), default=float))


if __name__ == "__main__":
    main()
