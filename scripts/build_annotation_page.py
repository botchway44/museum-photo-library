#!/usr/bin/env python
"""Task B2: build the static annotation pages for the pilot images (no server, works from file://).

Writes two pages into --out-dir:
  index.html  ASSISTED page: model boxes shown. The blind-subset images are LOCKED until the blind CSV is imported.
  blind.html  BLIND page: only the blind subset (--blind N images, seeded, stored in data/private/blind_subset.csv), NO model boxes.
Both pages carry the mode and a fingerprint of the box set in their storage key and CSV header, plus the hash of the
annotation policy file. The pilot is read from the FROZEN file (pilot_v1_frozen.csv) unless --no-frozen is given.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import annotate  # noqa: E402


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def load_or_choose_blind(path, ids, n, seed, reselect):
    """Blind subset is chosen ONCE and then reused, so rebuilding the pages never reshuffles it."""
    path = Path(path)
    if n <= 0:
        return []
    if path.exists() and not reselect:
        have = [r["image_id"] for r in read_csv(path)]
        missing = [i for i in have if i not in set(ids)]
        if missing:
            raise SystemExit(f"{path} lists {len(missing)} image(s) that are not in the pilot; use --reselect-blind to replace it.")
        if len(have) != n:
            raise SystemExit(f"{path} holds {len(have)} images but --blind {n} was requested; "
                             "use --reselect-blind to replace the stored subset (only before annotating!).")
        return sorted(have)
    chosen = annotate.choose_blind(ids, n, seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["image_id", "seed", "n"])
        w.writerows([[i, seed, n] for i in chosen])
    return chosen


def main(argv=None):
    d = ROOT / "data" / "private"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pilot", default=None, help="pilot CSV (default: pilot_v1_frozen.csv, or pilot.csv with --no-frozen)")
    ap.add_argument("--frozen", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--manifest", default=d / "manifest.csv")
    ap.add_argument("--detections", default=ROOT / "var" / "outputs" / "detections")
    ap.add_argument("--leads", default=d / "people_leads.csv")
    ap.add_argument("--out-dir", default=ROOT / "var" / "outputs" / "annotate")
    ap.add_argument("--max-display", type=int, default=annotate.MAX_DISPLAY)
    ap.add_argument("--blind", type=int, default=20, help="size of the blind subset (0 = no blind page)")
    ap.add_argument("--blind-seed", type=int, default=0)
    ap.add_argument("--blind-file", default=d / "blind_subset.csv")
    ap.add_argument("--reselect-blind", action="store_true")
    ap.add_argument("--policy", default=annotate.POLICY_PATH)
    a = ap.parse_args(argv)
    pilot_path = Path(a.pilot) if a.pilot else d / ("pilot_v1_frozen.csv" if a.frozen else "pilot.csv")

    out = Path(a.out_dir)
    manifest = {r["image_id"]: r for r in read_csv(a.manifest)}
    metas = []
    for p in read_csv(pilot_path):
        iid = p["image_id"]
        row = manifest[iid]
        det = json.loads((Path(a.detections) / f"{iid}.json").read_text())
        rel = f"images/{iid}.jpg"
        size = annotate.make_display_copy(ROOT / row["path"], out / rel, a.max_display)
        if (size[0], size[1]) != (int(row["width"]), int(row["height"])):
            print(f"WARNING {iid}: oriented size {size[:2]} differs from manifest {row['width']}x{row['height']}")
        metas.append(annotate.image_meta(iid, row, det, size, rel))

    names = []
    if Path(a.leads).exists():  # autocomplete suggestions only; leads are not ground truth
        names = sorted({r["display_name"] for r in read_csv(a.leads) if r["kind"] in ("single", "uncertain")})
    ids = [m["id"] for m in metas]
    blind_ids = load_or_choose_blind(a.blind_file, ids, a.blind, a.blind_seed, a.reselect_blind)
    bset = set(blind_ids)
    policy_hash = annotate.file_sha256(a.policy)
    if policy_hash is None:
        print(f"WARNING: policy file {a.policy} is missing: pages will say so and CSV headers record 'missing'")
    common = {"names": names, "policy_sha256": policy_hash or "", "policy_line": annotate.policy_reminder(a.policy)}

    blind_hash = annotate.blind_fingerprint(blind_ids) if blind_ids else ""
    assisted = []
    for m in metas:
        m2 = dict(m)
        if m["id"] in bset:
            m2["blind"] = True  # locked in the assisted page until its blind CSV is imported
        assisted.append(m2)
    data = {"page_id": annotate.page_id(ids), "mode": "assisted", "images": assisted,
            "box_set_hash": annotate.fingerprint_from_metas(metas), "blind_box_set_hash": blind_hash, **common}
    (out / "index.html").write_text(annotate.render_page(data), encoding="utf-8")

    cfg = {"n_images": len(metas), "max_display": a.max_display, "page_id": data["page_id"],
           "n_name_suggestions": len(names), "pilot": str(pilot_path), "pilot_sha256": annotate.file_sha256(pilot_path),
           "policy_sha256": policy_hash, "assisted_box_set_sha256": data["box_set_hash"],
           "blind": {"n": len(blind_ids), "seed": a.blind_seed, "file": str(a.blind_file), "box_set_sha256": blind_hash}}
    blind_html = out / "blind.html"
    if blind_ids:
        bmetas = []
        for m in metas:
            if m["id"] in bset:
                b = dict(m)
                b["faces"] = []  # no model boxes in the blind page's data at all
                bmetas.append(b)
        bdata = {"page_id": annotate.page_id(blind_ids), "mode": "blind", "images": bmetas, "box_set_hash": blind_hash,
                 "blind_box_set_hash": blind_hash, **common}
        blind_html.write_text(annotate.render_page(bdata), encoding="utf-8")
        cfg["blind"]["page_id"] = bdata["page_id"]
    elif blind_html.exists():
        blind_html.unlink()  # stale blind page from an earlier build
    (out / "annotate.config.json").write_text(json.dumps(cfg, indent=1) + "\n")
    print(f"wrote {out / 'index.html'} ({len(metas)} images, {len(bset)} locked until blind CSV imported), "
          f"{blind_html if blind_ids else 'no blind page'}, {len(names)} name suggestions; pilot {pilot_path.name}")


if __name__ == "__main__":
    main()
