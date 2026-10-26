#!/usr/bin/env python
"""Task L1: gallery, suggestions, face links, link graph, weak-label evaluation + report.
SUGGESTIONS ONLY; leads are filename text, not ground truth.
Usage: .venv/bin/python scripts/build_links.py [--threshold 0.40] [--far 0.01] ...
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import people as P  # noqa: E402

DEFAULT_THRESHOLD = 0.40  # provisional; reported FAR-based value from the weak-label eval is printed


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


def write_report(path, ctx, ev):
    n = ctx
    lines = ["# POC person-linking report (task L1)", "",
             "**WEAK-LABEL EVALUATION.** Labels are provisional filename leads, not ground truth; "
             "near-duplicate groups are candidates not yet curator-confirmed. Scores are cosine "
             "similarities, not probabilities. All outputs are suggestions, never confirmed identities. "
             "Aggregate numbers only.", "",
             "## Inputs", "",
             "- Faces: %d in %d images (%d images with >=1 face)" % (n["n_faces"], n["n_images"], n["n_images_with_faces"]),
             "- Lead kinds (images): %s" % json.dumps(n["lead_images_per_kind"], sort_keys=True),
             "- Gallery: %d faces, %d people (single-kind leads on single-face images)" % (n["n_gallery"], n["n_gallery_people"]),
             "- Image-level leads not in gallery (multi-face or no face): %d" % n["n_image_level"],
             "- Exclusion groups: %d images in a multi-image group (dup candidates %s, source groups %s)" % (n["n_grouped_images"], n["dup_used"], n["sg_used"]),
             "- Suggestions: %d faces have >=1 suggestion; top-%d distinct people, max similarity per person" % (n["n_faces_with_sug"], n["k"]),
             "- Link threshold: %.3f (cosine); face links: %d; image-level edges: %d" % (n["threshold"], n["n_links"], n["n_edges"]), ""]
    lines += ["## Link graph (union-find on image edges)", "",
              "| min score | components with >=2 images | largest | sizes of top 5 |", "|---|---|---|---|"]
    for ms, sizes in n["component_table"]:
        multi = [s for s in sizes if s >= 2]
        lines.append("| %.2f | %d | %d | %s |" % (ms, len(multi), multi[0] if multi else 0, ", ".join(map(str, multi[:5])) or "-"))
    lines += ["", "Hop-limited neighbourhood (max_hops=%d, min_score=%.2f): median %.0f, max %d photos reachable per photo." %
              (n["max_hops"], n["graph_min_score"], n["hood_median"], n["hood_max"]), ""]
    lo = ev["loo"]
    lines += ["## Leave-one-image-out retrieval (weak labels)", "",
              "Queries: gallery faces of people with >=2 labelled images; the query's own image/near-duplicate group is removed from the gallery. "
              "Conditional on successful detection of exactly one face in the labelled image. Distractor people in gallery: %d." % (lo["n_gallery_people"] - 0),
              "", "| metric | value | Wilson 95% | cluster bootstrap 95% (by person) |", "|---|---|---|---|",
              "| queries / people | %d / %d | | |" % (lo["n_queries"], lo["n_people"]),
              "| top-1 | %d/%d = %.3f | %s | %s |" % (lo["top1"], lo["n_queries"], lo["top1_rate"], fmt_ci(lo["top1_wilson"]), fmt_ci(lo["top1_boot"])),
              "| top-%d | %d/%d = %.3f | %s | %s |" % (n["k"], lo["topk"], lo["n_queries"], lo["topk_rate"], fmt_ci(lo["topk_wilson"]), fmt_ci(lo["topk_boot"])), "",
              "## Hide-the-lead test (weak labels)", "",
              "For each person with >=2 labelled images, one image's label is withheld and all its detected faces are queried; recovered if the person is in the top suggestions of any face.", "",
              "| image type | images / people | top-1 | top-%d |" % n["k"], "|---|---|---|---|"]
    for name, key in (("single-face image", "hide_single"), ("multi-face image (any face)", "hide_multi")):
        h = ev[key]
        lines.append("| %s | %d / %d | %d/%d = %.3f %s | %d/%d = %.3f %s |" % (
            name, h["n_queries"], h["n_people"], h["top1"], h["n_queries"], h["top1_rate"] if h["n_queries"] else float("nan"), fmt_ci(h["top1_wilson"]),
            h["topk"], h["n_queries"], h["topk_rate"] if h["n_queries"] else float("nan"), fmt_ci(h["topk_wilson"])))
    lines += ["", "(single-face rows overlap with leave-one-image-out by construction.)", "",
              "## Same-person vs different-person cosine", "",
              "Pairs of gallery faces from different source groups. Pairs are not independent; intervals on pair rates are indicative only.", "",
              "| pair type | n pairs | mean | p5 | p50 | p95 | p99 |", "|---|---|---|---|---|---|---|",
              pct_row("same person", ev["_same"]), pct_row("different person", ev["_diff"]), "",
              "Histogram: `%s`" % n["hist"], ""]
    t = ev["threshold"]
    lines += ["## Suggested threshold", "",
              "Threshold giving false-accept rate %.3f on different-person pairs: **%.3f** (check: %d/%d = %.4f of different-person pairs at or above). "
              "At that threshold, same-person pairs accepted: %d/%d = %.3f %s." % (
                  t["far"], t["value"], t["n_diff_above"], ev["pairs"]["n_diff"], t["far_check"],
                  t["n_same_above"], ev["pairs"]["n_same"], t["tar"], fmt_ci(L.wilson(t["n_same_above"], ev["pairs"]["n_same"]))),
              "Run threshold used for face_links.csv: %.3f." % n["threshold"], "",
              "Caveats: filename leads can be wrong; 'different person' pairs may include the same real person under different labels (inflates false accepts); near-duplicate groups are unconfirmed; all counts are small.", ""]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser()
    d = ROOT / "data/private"
    v = ROOT / "var/outputs"
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--embeddings", default=str(v / "embeddings.npy"))
    ap.add_argument("--index", default=str(v / "embeddings_index.csv"))
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--source-groups", default=str(d / "source_groups.csv"))
    ap.add_argument("--out-dir", default=str(d))
    ap.add_argument("--report", default=str(ROOT / "docs/results/poc_linking_report.md"))
    ap.add_argument("--hist", default=str(v / "linking_cosine_hist.png"))
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help="cosine for face_links.csv")
    ap.add_argument("--far", type=float, default=0.01, help="target false-accept rate for suggested threshold")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--max-hops", type=int, default=2)
    ap.add_argument("--graph-min-score", type=float, default=None, help="default: --threshold")
    ap.add_argument("--keep-same-group-links", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    gmin = a.threshold if a.graph_min_score is None else a.graph_min_score

    rows = L.read_rows(a.manifest)
    _, image_leads = P.build_people_leads(rows)
    face_ids, face_images, emb = L.load_faces(a.embeddings, a.index)
    dup_pairs = L.read_dup_pairs(a.dup_candidates, a.dup_decisions)
    sg_pairs = L.read_source_groups(a.source_groups)
    res = L.run_link_pipeline(emb, face_ids, face_images, rows, image_leads, dup_pairs, sg_pairs,
                              a.threshold, a.k, a.keep_same_group_links)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sug, gallery = res["suggestions"], res["gallery"]
    sug_rows = []
    for q in sorted(sug):
        for r, (pk, sc, sup) in enumerate(sug[q], 1):
            sug_rows.append((face_ids[q], r, pk, "%.4f" % sc, face_ids[sup], face_images[sup]))
    L.write_csv(out / "face_suggestions.csv",
                ["face_id", "rank", "person_key", "score", "supporting_face_id", "supporting_image_id"], sug_rows)
    L.write_csv(out / "face_links.csv", ["face_a", "face_b", "cosine", "rank_note"],
                [(face_ids[x], face_ids[y], "%.4f" % c, note) for x, y, c, note in res["links"]])
    edges = res["edges"]
    L.write_csv(out / "link_edges.csv", ["image_a", "image_b", "score"],
                [(x, y, "%.4f" % s) for (x, y), s in sorted(edges.items(), key=lambda t: (-t[1], t[0]))])
    all_images = sorted({r["image_id"] for r in rows})
    comp = L.components(edges, all_images, gmin)
    sizes = {}
    for r in comp.values():
        sizes[r] = sizes.get(r, 0) + 1
    L.write_csv(out / "link_components.csv", ["image_id", "component", "size"],
                [(i, comp[i], sizes[comp[i]]) for i in all_images])

    image_labels = {im: l.person_key for im, l in image_leads.items() if l.kind == "single"}
    ev = L.evaluate_weak(emb, face_images, res["face_group"], gallery, image_labels, a.k, a.seed, a.far)
    Path(a.hist).parent.mkdir(parents=True, exist_ok=True)
    hist_png(ev["_same"], ev["_diff"], ev["threshold"]["value"], a.hist)
    comp_table = []
    for ms in sorted({gmin} | {m for m in (0.4, 0.5, 0.6, 0.7) if m >= a.threshold}):
        c = L.components(edges, all_images, ms)
        comp_table.append((ms, L.component_sizes(c)))
    hoods = [len(L.neighbourhood(edges, i, a.max_hops, gmin)) for i in {x for e in edges for x in e}] or [0]
    lead_kinds = Counter(l.kind for l in image_leads.values())
    grouped = Counter(res["groups"].values())
    ctx = dict(n_faces=len(face_ids), n_images=len(rows), n_images_with_faces=len(set(face_images)),
               lead_images_per_kind=dict(lead_kinds), n_gallery=len(gallery),
               n_gallery_people=len({g[1] for g in gallery}), n_image_level=len(res["image_level"]),
               n_grouped_images=sum(c for c in grouped.values() if c > 1),
               dup_used="%d pairs" % len(dup_pairs) if dup_pairs else "absent/empty",
               sg_used="%d pairs" % len(sg_pairs) if sg_pairs else "absent/empty",
               n_faces_with_sug=sum(1 for q in sug if sug[q]), k=a.k, threshold=a.threshold,
               n_links=len(res["links"]), n_edges=len(edges), component_table=comp_table,
               max_hops=a.max_hops, graph_min_score=gmin, hood_median=float(np.median(hoods)),
               hood_max=int(max(hoods)), hist=str(Path(a.hist).relative_to(ROOT)) if str(a.hist).startswith(str(ROOT)) else a.hist)
    write_report(a.report, ctx, ev)
    cfg = dict(task="L1-build-links", args=vars(a), n_faces=len(face_ids), n_gallery=len(gallery),
               n_links=len(res["links"]), suggested_threshold=ev["threshold"]["value"],
               note="suggestions only; weak filename-lead labels")
    (out / "face_links.config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True, default=str))
    print(json.dumps(dict(faces=len(face_ids), gallery=len(gallery), people=ctx["n_gallery_people"],
                          links=len(res["links"]), edges=len(edges), loo=ev["loo"]["top1_rate"],
                          suggested_threshold=ev["threshold"]["value"]), default=float))


if __name__ == "__main__":
    main()
