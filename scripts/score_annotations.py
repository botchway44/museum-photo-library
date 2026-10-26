#!/usr/bin/env python
"""Score detections against exported annotations (pilot). Writes docs/results/detection_baseline.md.

Inputs: the assisted CSV (index.html export) and, optionally, the blind CSV (blind.html export). Which is which is read
from the '# mode=' line of each CSV header. Reported separately: all images, non-blind images, blind subset with blind
ground truth (annotate-first), the same images with assisted ground truth, faces found blind but missed by the model,
faces found only with assist, and how many model boxes were accepted without edit.

Groups set (task A5): a CSV whose header says `# set=groups` (server export `?set=groups`) holds the images of the SECOND annotate set,
chosen by rule (multi-face identified/album photos), not sampled. Such files are scored separately in their own section and never
enter the baseline numbers; any image listed in --groups-file that appears in a pilot CSV is dropped from the baseline with a warning.

Refuses (exit 3, override with --force) when the detections on disk differ from the box fingerprint stored in the CSV header.
Refuses to write the report if fewer than --min-done images are marked done (numbers are still printed).
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import annotate, detscore  # noqa: E402


def read_ids(path):
    with open(path, newline="") as f:
        return [r["image_id"] for r in csv.DictReader(f)]


GROUPS_HEAD = "| Group | Images | TP | False detections | Misses | Precision [95% CI] | Recall [95% CI] |\n|---|---|---|---|---|---|---|"


def render_groups(gann, counts_for, summ, gfiles, listed, a):
    """Markdown section for the groups set. Empty string when no groups CSV was given."""
    if not gann:
        return ""
    g = gann["assisted"]
    done = sorted(i for i, v in g.items() if v["decision"] == "done")
    L = ["", "## Groups set (reported separately; NOT part of the baseline above)", "",
         "These images were chosen by a rule (identified or album photos with 2 or more detected faces and a file-name lead), not sampled at "
         "random, so the numbers below describe this set only and must not be read as detector performance on the collection.", "",
         f"- Images finished: {len(done)} of {len(g)} touched" + (f" ({len(listed)} in the groups list)" if listed else "") + ".", "", GROUPS_HEAD]
    s = summ(counts_for(g, g))
    L.append(detscore._row("groups set (assisted ground truth)", s) if s else "| groups set (assisted ground truth) | 0 | - | - | - | n/a | n/a |")
    ac = detscore.accept_summary(g[i] for i in done)
    L += ["", f"- Accepted without edit: {ac['unedited']} of {ac['accepted']} accepted model boxes; {ac['rejected']} model boxes rejected."]
    return "\n".join(L) + "\n"


def main(argv=None):
    d = ROOT / "data" / "private"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("annotations", nargs="+", help="CSV(s) exported from index.html and/or blind.html")
    ap.add_argument("--detections-dir", "--detections", dest="detections", default=ROOT / "var" / "outputs" / "detections",
                    help="detections directory to score (default: the baseline; or a variant dir under var/outputs/detections_variants/)")
    ap.add_argument("--manifest", default=d / "manifest.csv")
    ap.add_argument("--pilot", default=None, help="pilot CSV (default: the frozen pilot, else pilot.csv)")
    ap.add_argument("--blind-file", default=d / "blind_subset.csv")
    ap.add_argument("--groups-file", default=d / "groups_set.csv", help="image_id list of the groups set (excluded from the baseline numbers)")
    ap.add_argument("--policy", default=annotate.POLICY_PATH)
    ap.add_argument("--out", default=None, help="default: docs/results/detection_baseline.md for the baseline directory, "
                    "docs/results/detection_baseline_<dirname>.md for any other (never overwrites the baseline report)")
    ap.add_argument("--min-done", type=int, default=20)
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--iou", type=float, default=detscore.IOU_THRESHOLD)
    ap.add_argument("--max-skip-frac", type=float, default=0.10)
    ap.add_argument("--force", action="store_true", help="score even though the CSV was made against different detections")
    a = ap.parse_args(argv)

    warnings = []
    # ---- load CSVs, split by mode ----
    files, gfiles = {}, {}
    for path in a.annotations:
        meta, rows = annotate.read_annotations_with_meta(path)
        mode = meta.get("mode")
        if meta.get("set") == "groups":  # second annotate set: scored in its own section, never in the baseline
            if mode != "assisted":
                warnings.append(f"{Path(path).name}: a groups-set CSV in mode '{mode}' is ignored (the groups set has no blind pass)")
            elif mode in gfiles:
                print(f"ERROR: two groups-set {mode} CSVs given ({gfiles[mode]['path']}, {path}).", file=sys.stderr)
                return 2
            else:
                gfiles[mode] = {"path": path, "meta": meta, "rows": rows}
            continue
        if not mode:
            warnings.append(f"{Path(path).name}: no export header (legacy CSV): treated as assisted, fingerprint and policy cannot be verified")
            mode = "assisted"
        if mode in files:
            print(f"ERROR: two {mode} CSVs given ({files[mode]['path']}, {path}); pass one per mode.", file=sys.stderr)
            return 2
        files[mode] = {"path": path, "meta": meta, "rows": rows}
    if not files:
        print("ERROR: give at least one pilot CSV (assisted and/or blind); groups-set CSVs are reported in addition.", file=sys.stderr)
        return 2
    groups_listed = set(read_ids(a.groups_file)) if Path(a.groups_file).exists() else set()
    if groups_listed:  # a groups image in a pilot CSV would contaminate the baseline: remove it, say so
        for m, f in files.items():
            bad = sorted({r["image_id"] for r in f["rows"]} & groups_listed)
            if bad:
                warnings.append(f"{m} CSV contains {len(bad)} image(s) of the groups set (e.g. {bad[0]}); dropped from the baseline numbers")
                f["rows"] = [r for r in f["rows"] if r["image_id"] not in groups_listed]
    ann = {m: detscore.load_image_annotations(f["rows"], warnings) for m, f in files.items()}
    gann = {m: detscore.load_image_annotations(f["rows"], warnings) for m, f in gfiles.items()}

    # ---- stale-state checks ----
    pilot_path = Path(a.pilot) if a.pilot else (d / "pilot_v1_frozen.csv" if (d / "pilot_v1_frozen.csv").exists() else d / "pilot.csv")
    problems = []
    if "assisted" in files and files["assisted"]["meta"].get("box_set_sha256"):
        want = files["assisted"]["meta"]["box_set_sha256"]
        if not pilot_path.exists():
            problems.append(f"cannot verify the detection fingerprint: pilot file {pilot_path} not found")
        else:
            msg = detscore.stale_detection_problem(a.detections, want,
                                                   lambda dd: annotate.fingerprint_from_detection_dir(dd, read_ids(pilot_path)))
            if msg:
                problems.append(msg)
    if "blind" in files and files["blind"]["meta"].get("box_set_sha256"):
        bids = read_ids(a.blind_file) if Path(a.blind_file).exists() else None
        if bids is None:
            problems.append(f"cannot verify the blind subset: {a.blind_file} not found")
        elif annotate.blind_fingerprint(bids) != files["blind"]["meta"]["box_set_sha256"]:
            problems.append("the blind CSV was made for a different blind subset than " + str(a.blind_file) + ".")
    if "assisted" in gfiles and gfiles["assisted"]["meta"].get("box_set_sha256"):
        if not groups_listed:
            warnings.append(f"cannot verify the groups-set detection fingerprint: {a.groups_file} not found")
        else:
            msg = detscore.stale_detection_problem(a.detections, gfiles["assisted"]["meta"]["box_set_sha256"],
                                                   lambda dd: annotate.fingerprint_from_detection_dir(dd, sorted(groups_listed)))
            if msg:
                problems.append("groups set: " + msg)
    if problems:
        for p in problems:
            print(("WARNING (--force): " if a.force else "REFUSING: ") + p, file=sys.stderr)
        if not a.force:
            return 3
        warnings += ["--force used: " + p for p in problems]

    # ---- policy ----
    policy_now = annotate.file_sha256(a.policy)
    if policy_now is None:
        warnings.append(f"annotation policy file {a.policy} is missing: the annotation rules behind these numbers are undocumented")
    for m, f in list(files.items()) + [("groups " + k, v) for k, v in gfiles.items()]:
        ph = f["meta"].get("policy_sha256")
        if f["meta"] and ph in (None, "", "missing"):
            warnings.append(f"{m} CSV was exported without a policy hash (policy file was missing when the page was built)")
        elif ph and policy_now and ph != policy_now:
            warnings.append(f"{m} CSV was made under a different annotation_policy.md (hash {ph[:12]}, current {policy_now[:12]})")

    with open(a.manifest, newline="") as f:
        category = {r["image_id"]: r["category"] for r in csv.DictReader(f)}
    det_cache = {}

    def detections(iid):
        if iid not in det_cache:
            det_cache[iid] = json.loads((Path(a.detections) / f"{iid}.json").read_text())
        return det_cache[iid]

    default_dir = (ROOT / "var" / "outputs" / "detections").resolve()
    is_baseline = Path(a.detections).resolve() == default_dir
    missing = [i for i, v in ann[("assisted" if "assisted" in ann else "blind")].items()
               if v["decision"] == "done" and not (Path(a.detections) / f"{i}.json").exists()]
    if missing:
        print(f"ERROR: {len(missing)} finished image(s) have no detection JSON in {a.detections} "
              f"({detscore.describe_detections_dir(a.detections)}); cannot score a directory that does not cover them.", file=sys.stderr)
        return 2
    blind_ids = set(read_ids(a.blind_file)) if Path(a.blind_file).exists() else set()
    if "blind" in ann:
        blind_ids |= set(ann["blind"])
    primary_mode = "assisted" if "assisted" in ann else "blind"
    prim = ann[primary_mode]

    def counts_for(annset, ids):
        out = []
        for iid in sorted(ids):
            if annset.get(iid, {}).get("decision") != "done":
                continue
            det = detections(iid)
            out.append(detscore.per_image_counts(annset[iid], det, category.get(iid, "unknown"), a.iou))
        return out

    done = sorted(i for i, v in prim.items() if v["decision"] == "done")
    per_image = counts_for(prim, prim)
    model = det_size = None
    if done:
        model, det_size = detections(done[0])["model"]["name"], detections(done[0])["det_size"]
    res = detscore.evaluate(per_image, a.n_boot, a.seed)

    def summ(counts):
        return detscore.summarise(counts, a.n_boot, a.seed) if counts else None

    groups = [(f"all {primary_mode} images ({primary_mode} ground truth)", summ(per_image))]
    ex = {"groups": groups, "warnings": warnings}
    if primary_mode == "assisted":
        nb_ids = [i for i in prim if i not in blind_ids]
        groups.append(("non-blind images only (assisted ground truth)", summ(counts_for(prim, nb_ids))))
        if blind_ids:
            groups.append(("blind-subset images, assisted ground truth", summ(counts_for(prim, blind_ids))))
    blind_summary = None
    if "blind" in ann:
        groups.append(("blind-subset images, BLIND ground truth (annotate-first)", summ(counts_for(ann["blind"], ann["blind"]))))
        items = []
        for iid in sorted(i for i, v in ann["blind"].items() if v["decision"] == "done"):
            assist = prim.get(iid) if primary_mode == "assisted" and prim.get(iid, {}).get("decision") == "done" else None
            items.append(detscore.blind_comparison(ann["blind"][iid], assist, detections(iid), a.iou))
        blind_summary = detscore.sum_counts(items, detscore.BLIND_KEYS)
        blind_summary["images"] = len(items)
        blind_summary["images_with_assist"] = sum(1 for i in items if i["has_assist"])
        if blind_summary["images_with_assist"] < blind_summary["images"]:
            warnings.append(f"{blind_summary['images'] - blind_summary['images_with_assist']} blind image(s) have no finished assisted pass: "
                            "'found only with assist' and 'recall on model misses' are incomplete")
    elif blind_ids:
        warnings.append("no blind CSV supplied: anchoring (annotate-first recall) cannot be assessed")
    ex["blind"] = blind_summary
    ex["accept"] = []
    if primary_mode == "assisted":
        ex["accept"] = [("all images", detscore.accept_summary(prim[i] for i in done)),
                        ("non-blind images", detscore.accept_summary(prim[i] for i in done if i not in blind_ids)),
                        ("blind-subset images (assisted pass)", detscore.accept_summary(prim[i] for i in done if i in blind_ids))]
    ex["skips"] = [(m, detscore.skip_summary(v, a.max_skip_frac)) for m, v in sorted(ann.items())]
    for m, s in ex["skips"]:
        if s["warn"]:
            warnings.append(f"{m}: {s['skipped']} of {s['done'] + s['skipped']} finished images skipped ({100 * s['fraction']:.1f}% > {int(100 * a.max_skip_frac)}%)")
    narrow = sum(v["narrow_gt"] for v in prim.values() if v["decision"] == "done")
    if narrow:
        warnings.append(f"{narrow} accepted box(es) are narrower than {detscore.MIN_ASSESSABLE_WIDTH} px; the policy says such faces are unassessable")
    unassigned = sum(1 for m in ann for v in ann[m].values() if v["decision"] == "skip" and not v["skip_reason"])
    if unassigned:
        warnings.append(f"{unassigned} skipped image(s) have no skip reason")

    label = "baseline" if is_baseline else Path(a.detections).name
    meta = {"label": label, "detections_dir": str(a.detections), "source": detscore.describe_detections_dir(a.detections),
            "model": model, "det_size": det_size, "iou": a.iou, "n_annotated_images": len(prim),
            "n_boot": a.n_boot, "seed": a.seed}
    text = detscore.render_markdown(res, meta) + detscore.render_extras(ex) + render_groups(gann, counts_for, summ, gfiles, groups_listed, a)
    print(text)
    for w in warnings:
        print("WARNING:", w, file=sys.stderr)
    if len(done) < a.min_done:
        print(f"REFUSING to write report: only {len(done)} images marked done (< {a.min_done}).", file=sys.stderr)
        return 2
    out = Path(a.out) if a.out else ROOT / "docs" / "results" / ("detection_baseline.md" if is_baseline else f"detection_baseline_{label}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
