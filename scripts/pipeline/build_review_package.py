#!/usr/bin/env python
"""Build the private team review package: a self-contained folder (index.html + thumbs + face crops +
data.js), a README for reviewers and a zip. Works from file:// in Chrome, no server, no network.
Never modifies the museum image folder (read only). Everything in the output is private museum data:
do not commit it, do not upload it.

Usage: .venv/bin/python scripts/pipeline/build_review_package.py [--seed 0] [--date YYYYMMDD]
Writes var/outputs/review_package/, var/outputs/museum-review-<date>.zip and
var/outputs/review_package.config.json (version record kept OUTSIDE the zipped folder).

Small first package (a short first ask; docs/reference/REVIEW_WORKFLOW.md, "Small first package"):
  .venv/bin/python scripts/pipeline/build_review_package.py --small-first-ask [--seed 0] [--date YYYYMMDD]
or the individual limits --pairs-limit N [--pair-strategy informative|random] --labels-limit N --dups-limit N --aliases-limit N --groups-limit N.
A limited build writes to NEW names (var/outputs/review_package_small_<date>/, museum-review-small-<date>.zip,
review_package_small_<date>.config.json) and refuses to overwrite any of them. Without limits the behaviour is unchanged.

Neighbours (Browse, Photo page, Graph): add --neighbors [--neighbors-k 8] to write neighbors.json (for each face its most similar faces
in OTHER photographs: cosine + ids only, never embeddings; the blind subset is excluded as source and target). Such a build also goes to
NEW names (review_package_[small_]nb_<date>/, museum-review-[small-]nb-<date>.zip, ...config.json) and refuses to overwrite.
"""
import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
import zipfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import annotate as ANN  # noqa: E402
from cv_experiments import annotate_pkg as AP  # noqa: E402
from cv_experiments import caption_pkg as CP  # noqa: E402
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import name_cleanup as NC  # noqa: E402
from cv_experiments import people as P  # noqa: E402
from cv_experiments import review_build as RB  # noqa: E402
from cv_experiments import suggest_pkg as SP  # noqa: E402

JS_DIR = ROOT / "cv_experiments" / "js"
ZIP_BUDGET_MB = 200
NEIGHBORS_FILE = "neighbors.json"

README = """MUSEUM PHOTO REVIEW - INSTRUCTIONS FOR REVIEWERS
==================================================

PRIVATE: this folder contains photographs from the museum collection and names taken from
file names. Do not share it, post it, or copy it outside the team. Delete it when the project
lead tells you the review is finished.

1. OPEN IT
   Unzip the folder, then open the file index.html in Google Chrome (double-click, or drag it
   onto a Chrome window). You do not need internet. Nothing is uploaded anywhere.

2. TYPE YOUR NAME
   Enter your first and last name in the box at the top. The page remembers it. Please always
   use the same spelling: your answers are kept under that name.

3. THE FIVE TABS (do them in this order; you do not have to finish a tab)
   Same person?        Two faces are shown side by side. Press Same person, Different people,
                       Can't tell, or Skip. "Can't tell" is a good answer when it is hard. You
                       can open the full photos with "Show full photos". Please do not open
                       "Details": answers given after opening it are set aside.
   Is the name right?  (Only in the web app.) A name the computer read off the picture is shown
                       with the caption itself. Say whether the reading is right.
   Same photograph?    Two images: are they the same picture (copy, scan, crop), a different
                       frame from the same sitting, or different photos?
   Same name?          Two spellings of a name: same person or not?
   Browse and comment  Look around, search, and leave a comment on any photo or flag a problem
                       (a face the computer missed, a box in the wrong place). Do this tab last,
                       because it shows computer guesses that could influence your other answers.

   The computer's guesses are only guesses. Some pairs are deliberately unrelated so we can check
   how reliable the guesses are; just answer honestly from what you see. If you are unsure,
   say so. Wrong answers hurt more than "Can't tell".

4. KEYBOARD
   S same, D different, C can't tell, K skip, U unsure, Y name correct, W name wrong,
   E same exposure, T same sitting, P photos, N note, Z undo, left/right arrows to move.
   The "Undo last decision" button also works. Shortcuts pause while you type in a box.

5. SAVING AND SENDING YOUR ANSWERS
   Your answers are saved automatically in this browser. Click "Export my progress" whenever you
   stop (and at the end): it downloads two files, review_<your-name>_<date>.csv and .json.
   Send them (either one is enough) to the project lead by the channel they told you to use,
   not by public email lists or shared drives. You can export again later; only the latest answer
   for each item counts. If you switch computer or clear Chrome's data, use "Load progress file"
   to bring your last export back before carrying on.
   If the page says it cannot save automatically, it downloads a progress file every 25 answers:
   keep those files.

6. WORKLOAD
   Plan on about 25 seconds per decision (one person measured 27). A tab does not need to be
   finished; the order of items is shuffled per reviewer, so stopping early is fine. The counts on
   each tab show your progress.

Thank you.
"""


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, next((ROOT / "scripts").glob("*/" + name + ".py")))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def process_image(job):
    """One image: write its thumbnail (max edge) and the face crops requested. Returns (image_id, ok, failed_faces)."""
    from PIL import Image, ImageOps
    src, image_id, out_dir, thumb_edge, thumb_q, crops, crop_px, margin, mw, mh = job
    failed = []
    try:
        with Image.open(src) as im0:
            im = ImageOps.exif_transpose(im0)
            if getattr(im0, "n_frames", 1) > 1:
                im0.seek(0)
                im = ImageOps.exif_transpose(im0)
            im = im.convert("RGB")
        sx, sy = im.width / float(mw), im.height / float(mh)
        for face_id, (x, y, w, h) in crops:
            try:
                x, y, w, h = x * sx, y * sy, w * sx, h * sy
                side = max(w, h) * (1 + 2 * margin)
                cx, cy = x + w / 2, y + h / 2
                l, t = int(round(cx - side / 2)), int(round(cy - side / 2))
                s = max(2, int(round(side)))
                canvas = Image.new("RGB", (s, s), (127, 127, 127))
                il, it_, ir, ib = max(l, 0), max(t, 0), min(l + s, im.width), min(t + s, im.height)
                if ir > il and ib > it_:
                    canvas.paste(im.crop((il, it_, ir, ib)), (il - l, it_ - t))
                canvas.resize((crop_px, crop_px), Image.LANCZOS).save(Path(out_dir) / "crops" / (face_id + ".jpg"), "JPEG", quality=88)
            except Exception:
                failed.append(face_id)
        th = im.copy()
        th.thumbnail((thumb_edge, thumb_edge))
        th.save(Path(out_dir) / "thumbs" / (image_id + ".jpg"), "JPEG", quality=thumb_q)
        return image_id, True, failed
    except Exception as e:  # report, keep going
        return image_id, False, [f for f, _ in crops] + [repr(e)]


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_zip(folder, zip_path, prefix="museum-review"):
    folder = Path(folder)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                zi = zipfile.ZipInfo(prefix + "/" + p.relative_to(folder).as_posix(), date_time=(2020, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_STORED if p.suffix.lower() in (".jpg", ".png") else zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                z.writestr(zi, p.read_bytes())


def face_group_of_image(groups, image_id):
    """Same-photograph group id of an image (images in one group are the same photograph or near-duplicates)."""
    return groups.get(image_id, image_id)


def assemble(args):
    """Build everything except images. Returns (data dict, need_crops {image_id: [(face_id, box)]}, need_big set, info)."""
    rr = load_script("render_links")
    rows = L.read_rows(args.manifest)
    if args.limit:
        rows = rows[:args.limit]
    nc_report = None
    if args.name_cleanup:  # safe name fixes (docs/reference/NAME_CLEANUP.md): name_lead is replaced in memory, the original goes to name_lead_raw
        nc_report = NC.apply_to_rows(rows, NC.load_mapping(args.name_cleanup), NC.load_meta(args.name_cleanup))
    valid = {r["image_id"] for r in rows}
    rowmap = {r["image_id"]: r for r in rows}
    # images kept out of every review task: the blind annotation subset must not be seen with model output (crops, boxes) in
    # the pair/label/same-photograph/alias tasks before it is annotated blind. They stay in Browse; the server hides their boxes.
    exclude = set(AP.read_ids(args.exclude_images)) & valid if args.exclude_images and Path(args.exclude_images).exists() else set()
    valid_tasks = valid - exclude
    for r in rows:  # blind-subset photographs get no name metadata (the name itself is handled by the server's blind rules)
        if r["image_id"] in exclude:
            r.pop("name_meta", None)
    det = RB.load_detections(args.detections)
    face_ids, face_images, emb = L.load_faces(args.embeddings, args.index)
    keep = [i for i, im in enumerate(face_images) if im in valid_tasks]
    if len(keep) != len(face_ids):
        face_ids = [face_ids[i] for i in keep]
        face_images = [face_images[i] for i in keep]
        emb = emb[keep]
    box_of = {f["face_id"]: f["box"] for faces in det.values() for f in faces}
    face_width = [float(box_of[f][2]) if f in box_of else 0.0 for f in face_ids]
    aliases = P.load_aliases(args.person_aliases)
    people_rows, image_leads = P.build_people_leads(rows, aliases)
    gallery, _ = L.build_gallery(face_ids, face_images, image_leads)
    face_key = [None] * len(face_ids)
    for fi, pk in gallery:
        face_key[fi] = pk
    face_cat = [rowmap[im]["category"] for im in face_images]
    dup_pairs = L.read_dup_pairs(args.dup_candidates, args.dup_decisions)
    sp_rows = L.read_rows(args.same_photo) if Path(args.same_photo).exists() else []
    _, group_pairs = L.same_photo_groups(sp_rows)
    groups = L.build_image_groups(rows, dup_pairs, group_pairs)
    face_group = [groups.get(im, im) for im in face_images]
    sug_rows = L.read_rows(args.suggestions)
    alias_rows = L.read_rows(args.alias_suggestions) if Path(args.alias_suggestions).exists() else []
    alias_pairs = P.load_alias_pairs(args.alias_suggestions, args.person_aliases)
    cfg = dict(seed=args.seed, n_unid_top=args.n_unid_top, n_unid_deep=args.n_unid_deep, n_ident_top=args.n_ident_top,
               n_ident_deep=args.n_ident_deep, control_frac=args.control_frac, dbl_frac=args.dbl_frac,
               min_face_px=args.min_face_px, n_adjacent=args.n_adjacent)
    pairs = RB.build_pair_pool(face_ids, face_images, face_group, emb, face_width, face_cat, face_key, sug_rows, alias_pairs, cfg)
    neighbors = None
    if getattr(args, "neighbors", False):
        # 'looks like' neighbours for Browse / Photo page / Graph. The blind subset is removed from sources AND targets (the face arrays above
        # already leave out `exclude`; the blind file is added in case --exclude-images was pointed elsewhere).
        blind_all = exclude | (set(AP.read_ids(args.blind_file)) if Path(args.blind_file).exists() else set())
        neigh = RB.build_neighbors(face_ids, face_images, face_group, emb, face_width, args.neighbors_k, args.neighbors_min_face_px, blind_all)
        neighbors = RB.neighbors_section(neigh, args.neighbors_k, args.neighbors_min_face_px)
        assert not any(f.rsplit("_", 1)[0] in blind_all or n.rsplit("_", 1)[0] in blind_all for f, v in neigh.items() for n, _ in v)
    faces_by_image = {im: faces for im, faces in det.items()}
    # A name from a file name was written on purpose by the museum: it is accepted and never asked again, so no file-name item goes into the
    # package. "Is the name right?" is made by the server from the names READ OFF THE PICTURE (typed captions) in the face-labelling section.
    # --legacy-filename-labels brings the retired file-name items back (only for the offline review page's own tests and for old comparisons).
    labels = RB.build_label_items(rows, faces_by_image, args.dbl_frac, args.seed, exclude) if getattr(args, "legacy_filename_labels", False) else []
    dup_cands = L.read_rows(args.dup_candidates) if Path(args.dup_candidates).exists() else []
    dup_dec = L.read_rows(args.dup_decisions) if Path(args.dup_decisions).exists() else []
    dups = RB.build_dup_items(dup_cands, dup_dec, sp_rows, valid_tasks, args.n_adjacent, args.dbl_frac, args.seed)
    alias_items = RB.build_alias_items(alias_rows, people_rows, 4, args.dbl_frac, args.seed, exclude)
    RB.add_album_context(pairs, dups, alias_items, lambda i: (rowmap[i].get("album") or "") if i in rowmap else "")
    selection = {}
    if getattr(args, "pairs_limit", 0):
        pairs, selection["pairs"] = RB.select_small_pairs(
            pairs, args.pairs_limit, args.cutoff, args.seed, args.pair_strategy, args.anchors, args.anchor_margin,
            same_group=lambda p: face_group_of_image(groups, p["ia"]) == face_group_of_image(groups, p["ib"]), blocked_images=exclude)
        assert not any(p["ia"] in exclude or p["ib"] in exclude for p in pairs)
    if getattr(args, "labels_limit", 0):   # easiest first: one clear name, one detected face, name not marked uncertain
        labels, selection["labels"] = RB.select_small_items(
            labels, args.labels_limit, args.seed, "label", prefer=lambda x: 0 if (x["kind"] == "single" and not x["unc"] and x["nf"] == 1) else (1 if x["nf"] >= 1 else 2))
    if getattr(args, "dups_limit", 0):     # a mix of the kinds of candidate (duplicate candidates / same photograph / adjacent exposure)
        dups, selection["dups"] = RB.select_small_items(dups, args.dups_limit, args.seed, "dup", family=lambda x: x["src"].split(":")[0])
    if getattr(args, "aliases_limit", 0):  # pairs where both spellings have photographs to look at first
        alias_items, selection["aliases"] = RB.select_small_items(
            alias_items, args.aliases_limit, args.seed, "alias", prefer=lambda x: 0 if (x["ia"] and x["ib"]) else 1)

    # browse data (existing link viewer logic)
    names = {r["person_key"]: r["display_name"] for r in people_rows}
    sugs = defaultdict(list)
    for r in sug_rows:
        sugs[r["face_id"]].append((int(r["rank"]), r["person_key"], float(r["score"]), r["supporting_image_id"]))
    sugs = {k: [(pk, sc, im) for _, pk, sc, im in sorted(v)] for k, v in sugs.items()}
    edges = {}
    if Path(args.edges).exists():
        for r in L.read_rows(args.edges):
            edges[(r["image_a"], r["image_b"])] = float(r["score"])
    bd = rr.build_data(rows, args.detections, sugs, edges, names, image_leads, args.max_hops, args.min_score, 5, args.weak_below)
    for im in bd["images"]:
        r = rowmap[im["id"]]
        im["w"], im["h"] = int(float(r["width"])), int(float(r["height"]))
        if r.get("album"):
            im["album"] = r["album"]

    # which images / faces need files
    need_big = set()
    for p in pairs:
        need_big.update((p["ia"], p["ib"]))
    need_big.update(x["id"] for x in labels)
    for x in dups:
        need_big.update((x["a"], x["b"]))
    for x in alias_items:
        need_big.update(x["ia"] + x["ib"])
    need_crops = defaultdict(list)
    for p in pairs:
        for f in (p["fa"], p["fb"]):
            im = f.rsplit("_", 1)[0]
            need_crops[im].append((f, box_of[f]))
    info_nc = nc_report
    info = dict(name_cleanup=info_nc, selection=selection, neighbors=neighbors, n_faces=len(face_ids), n_images=len(rows), n_gallery=len(gallery), n_groups=len(set(face_group)), excluded_from_tasks=len(exclude),
                ctx=dict(image_groups=groups, people_rows=people_rows, image_leads=image_leads, sug_rows=sug_rows, box_of=box_of))
    data = dict(format=RB.FORMAT, built=args.date, seed=args.seed, images=bd["images"], pairs=pairs, labels=labels,
                dups=dups, aliases=alias_items,
                params=dict(max_hops=args.max_hops, min_score=args.min_score, weak_below="%.2f" % args.weak_below,
                            bin_edges=RB.DEFAULTS["bin_edges"], dbl_frac=args.dbl_frac, control_frac=args.control_frac))
    return data, dict(need_crops), need_big, rowmap, info, [r for r in rows]


def build_caption_crops(args, rowmap, pilot_ids, groups_ids, detections, out):
    """Caption crops (task A6): for every captioned face of the annotate images (any text class, any link status: typed, light region,
    unlabelled handwriting, ambiguous links) one JPEG of the caption block (+ small margin, <= 700 px wide) in out/annotate/captions/<key>.jpg
    from the EXIF-oriented original. Returns ({face_id: {key, link, cls, ...}}, stats). A caption whose crop could not be made is left out
    (it is never shown without its picture, and a name is never shown without its crop)."""
    if not args.captions or not Path(args.caption_leads).is_file():
        return {}, None
    faces = {f["face_id"] for iid in list(pilot_ids) + list(groups_ids) for f in detections.get(iid, [])}
    cap_faces = CP.captioned_faces(CP.read_rows(args.caption_leads), faces)
    cap_faces = {f: c for f, c in cap_faces.items() if c["image_id"] in rowmap}
    cdir = out / "annotate" / "captions"
    written, failed = CP.write_crops(cap_faces, lambda i: Path(args.root) / rowmap[i]["path"], cdir,
                                     lambda i: (int(float(rowmap[i]["width"])), int(float(rowmap[i]["height"]))))
    cap_faces = {f: c for f, c in cap_faces.items() if c["key"] in set(written)}
    stats = dict(faces=len(cap_faces), crop_files=len(written), failed=len(failed), images=len({c["image_id"] for c in cap_faces.values()}),
                 by_link={k: sum(1 for c in cap_faces.values() if c["link"] == k) for k in CP.CAP_LINKS},
                 by_class={k: sum(1 for c in cap_faces.values() if c["cls"] == k) for k in CP.CAP_CLASSES},
                 bytes=sum((cdir / (k + ".jpg")).stat().st_size for k in written),
                 sha256=hashlib.sha256(b"".join(sha256_file(cdir / (k + ".jpg")).encode() for k in written)).hexdigest())
    return cap_faces, stats


def build_suggestions(args, ctx, pilot_ids, groups_ids, blind_ids, detections, cap_faces=None):
    """'Looks like' section for every model face of the annotate images (cv_experiments/suggest_pkg.py). Returns (section, crop face ids,
    {face_id: box in manifest pixels}). Reference crops never come from a blind-subset image. cap_faces: build_caption_crops() result;
    the typed caption names (data/private/caption_names.csv, typed-class captions only) are kept only for faces that have a caption crop."""
    face_ids, face_images, emb = L.load_faces(args.embeddings, args.index)  # ALL faces: blind-subset faces are queries too
    image_leads = ctx["image_leads"]
    gallery, _ = L.build_gallery(face_ids, face_images, image_leads)
    face_group = [ctx["image_groups"].get(im, im) for im in face_images]
    ann_ids = list(pilot_ids) + list(groups_ids)
    annotate_faces = {f["face_id"]: iid for iid in ann_ids for f in detections.get(iid, [])}
    face_index = {fid: i for i, fid in enumerate(face_ids)}
    queries = sorted(face_index[f] for f in annotate_faces if f in face_index)
    blind = set(blind_ids)
    pool = SP.weak_pool(emb, face_ids, face_images, face_group, gallery, queries, blind)
    names = {r["person_key"]: r["display_name"] for r in ctx["people_rows"]}
    lead_keys = {im: {ld.person_key} for im, ld in image_leads.items()}
    single_lead = {im: ld.person_key for im, ld in image_leads.items() if ld.kind == "single"}
    page_id = ANN.page_id(ann_ids)
    section, crops = SP.build_suggest(annotate_faces, ctx["sug_rows"], names, lead_keys, single_lead, blind, pool, face_index, args.seed, page_id,
                                      args.suggest_control_frac, SP.read_caption_names(args.caption_names), captions=cap_faces)
    return section, crops, {f: ctx["box_of"][f] for f in crops if f in ctx["box_of"]}


def finalize(data, out, annotate_bytes=b""):
    """Write data.json / data.js / index.html / README into out. package_id = hash of the data (and of the annotate section,
    which lives in annotate/annotate.json and is deliberately NOT part of data.js: the offline page never carries it)."""
    body = json.dumps(data, sort_keys=True, separators=(",", ":"))
    data["package_id"] = hashlib.sha1(body.encode() + annotate_bytes).hexdigest()[:12]
    body = json.dumps(data, sort_keys=True, separators=(",", ":")).replace("</", "<\\/")
    (out / "data.json").write_text(json.dumps(data, sort_keys=True, indent=0))
    (out / "data.js").write_text("window.REVIEW_DATA=" + body + ";\n")
    tpl = (JS_DIR / "review_template.html").read_text()
    logic = (JS_DIR / "reviewlogic.js").read_text()
    app = (JS_DIR / "review_app.js").read_text()
    for s in (logic, app):
        assert "</script" not in s.lower()
    html = tpl.replace("/*__LOGIC__*/", logic).replace("/*__APP__*/", app)
    (out / "index.html").write_text(html)
    (out / "README_FOR_REVIEWERS.txt").write_text(README)
    return data["package_id"]


def main(argv=None):
    d = ROOT / "data/private"
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT), help="project root that manifest paths are relative to (read only)")
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--detections", default=str(ROOT / "var/outputs/detections"))
    ap.add_argument("--embeddings", default=str(ROOT / "var/outputs/embeddings.npy"))
    ap.add_argument("--index", default=str(ROOT / "var/outputs/embeddings_index.csv"))
    ap.add_argument("--suggestions", default=str(d / "face_suggestions.csv"))
    ap.add_argument("--edges", default=str(d / "link_edges.csv"))
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--same-photo", default=str(d / "same_photo_pairs.csv"))
    ap.add_argument("--alias-suggestions", default=str(d / "person_alias_suggestions.csv"))
    ap.add_argument("--person-aliases", default=str(d / "person_aliases.csv"))
    ap.add_argument("--out", default=str(ROOT / "var/outputs/review_package"))
    ap.add_argument("--zip-dir", default=str(ROOT / "var/outputs"))
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    ap.add_argument("--seed", type=int, default=0)
    d0 = RB.DEFAULTS
    ap.add_argument("--n-unid-top", type=int, default=d0["n_unid_top"])
    ap.add_argument("--n-unid-deep", type=int, default=d0["n_unid_deep"])
    ap.add_argument("--n-ident-top", type=int, default=d0["n_ident_top"])
    ap.add_argument("--n-ident-deep", type=int, default=d0["n_ident_deep"])
    ap.add_argument("--control-frac", type=float, default=d0["control_frac"])
    ap.add_argument("--dbl-frac", type=float, default=d0["dbl_frac"])
    ap.add_argument("--min-face-px", type=int, default=d0["min_face_px"])
    ap.add_argument("--n-adjacent", type=int, default=d0["n_adjacent"])
    ap.add_argument("--max-hops", type=int, default=d0["max_hops"])
    ap.add_argument("--min-score", type=float, default=d0["min_score"])
    ap.add_argument("--weak-below", type=float, default=d0["weak_below"])
    ap.add_argument("--thumb-max", type=int, default=800, help="max edge for photos used in review tasks")
    ap.add_argument("--browse-thumb-max", type=int, default=480, help="max edge for browse-only photos")
    ap.add_argument("--thumb-quality", type=int, default=72)
    ap.add_argument("--crop-px", type=int, default=160)
    ap.add_argument("--crop-margin", type=float, default=0.3, help="context added around the box on each side, as a fraction of the box size")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="debug: only first N manifest rows")
    ap.add_argument("--no-zip", action="store_true")
    ap.add_argument("--exclude-images", default=str(d / "blind_subset.csv"),
                    help="CSV with image_id column: these images are left out of the pair/label/same-photograph/alias tasks (default: the blind annotation subset)")
    ap.add_argument("--annotate", action=argparse.BooleanOptionalAction, default=None,
                    help="add the face-labelling section (annotate/) for the hosted server (default: when every pilot image is in the manifest and has "
                         "a display copy; --annotate makes missing inputs an error). The zip then must not go to offline reviewers")
    ap.add_argument("--pilot", default=str(d / "pilot_v1_frozen.csv"))
    ap.add_argument("--blind-file", default=str(d / "blind_subset.csv"))
    ap.add_argument("--annotate-images", default=str(ROOT / "var/outputs/annotate/images"), help="display copies from scripts/pipeline/build_annotation_page.py")
    ap.add_argument("--groups", default=str(d / "groups_set.csv"),
                    help="CSV with image_id column: the second annotate set 'groups' (scripts/pipeline/build_groups_set.py); used when the file exists")
    ap.add_argument("--suggest", action=argparse.BooleanOptionalAction, default=True, help="embed the 'looks like' suggestions (only with the annotate section)")
    ap.add_argument("--suggest-control-frac", type=float, default=0.15, help="fraction of faces whose top suggestion is replaced by a deliberately weak one")
    ap.add_argument("--caption-names", default=str(d / "caption_names.csv"),
                    help="optional OCR hook: image_id,face_id,caption_name = typed-class captions only (scripts/pipeline/build_caption_names.py)")
    ap.add_argument("--caption-leads", default=str(d / "caption_leads.csv"), help="scripts/pipeline/link_captions.py output: every captioned face gets a caption crop")
    ap.add_argument("--captions", action=argparse.BooleanOptionalAction, default=True, help="embed caption crops (only with the 'looks like' section)")
    ap.add_argument("--policy", default=str(ANN.POLICY_PATH))
    ap.add_argument("--leads", default=str(d / "people_leads.csv"))
    ap.add_argument("--name-cleanup", default=None, help="mapping.json from scripts/pipeline/name_cleanup.py: safe raw->clean name fixes applied to name_lead in memory "
                    "(the manifest file is not touched; pass the matching --leads from scripts/pipeline/normalize_leads.py --name-cleanup)")
    nb = ap.add_argument_group("neighbours (Browse, Photo page and Graph)")
    nb.add_argument("--neighbors", action="store_true",
                    help="add neighbors.json: for each face its most similar faces in OTHER photographs (cosine and rounded score only, no embeddings); "
                         "the blind subset is left out completely. The package goes to NEW names (...-nb-...) and never overwrites an existing one")
    nb.add_argument("--neighbors-k", type=int, default=RB.NEIGHBORS_K, help="neighbours kept per face (default %(default)s)")
    nb.add_argument("--neighbors-min-face-px", type=int, default=d0["min_face_px"],
                    help="faces narrower than this are not sources or targets (default: the pair tasks' %(default)s px)")
    sm = ap.add_argument_group("small first package (default: everything, unchanged)")
    sm.add_argument("--small-first-ask", action="store_true",
                    help="preset for a first short ask: pairs %(p)d (informative), name check %(l)d, same photograph %(d)d, same name %(a)d, groups images %(g)d; "
                         "explicit limits below override it" % dict(p=RB.SMALL_FIRST_ASK["pairs"], l=RB.SMALL_FIRST_ASK["labels"], d=RB.SMALL_FIRST_ASK["dups"],
                                                                    a=RB.SMALL_FIRST_ASK["aliases"], g=RB.SMALL_FIRST_ASK["groups"]))
    sm.add_argument("--pairs-limit", type=int, default=0, help="keep about N 'Same person?' pairs (0 = all)")
    sm.add_argument("--pair-strategy", choices=("informative", "random"), default="informative",
                    help="informative: pairs nearest the held-out cutoff first plus clear-positive and clear-negative anchors; random: seeded sample")
    sm.add_argument("--cutoff", type=float, default=RB.HELD_OUT_CUTOFF, help="cosine decision cutoff chosen on validation people (docs/results/poc_linking_report.md)")
    sm.add_argument("--anchors", type=int, default=10, help="clear positives and clear negatives each (informative strategy)")
    sm.add_argument("--anchor-margin", type=float, default=0.10, help="a clear positive scores at least cutoff + margin")
    sm.add_argument("--legacy-filename-labels", action="store_true", help="RETIRED: also write file-name 'Is the name right?' items (the museum wrote those names on purpose, "
                    "so they are accepted and not asked again; the web app does not show them)")
    sm.add_argument("--labels-limit", type=int, default=0, help="keep N name-check items, clearest first (0 = all)")
    sm.add_argument("--dups-limit", type=int, default=0, help="keep N 'Same photograph?' items, a mix of kinds (0 = all)")
    sm.add_argument("--aliases-limit", type=int, default=0, help="keep N 'Same name?' items (0 = all)")
    sm.add_argument("--groups-limit", type=int, default=0, help="keep N images of the groups set (0 = all); the pilot set is never reduced")
    args = ap.parse_args(argv)
    if args.small_first_ask:
        for k, field in (("pairs", "pairs_limit"), ("labels", "labels_limit"), ("dups", "dups_limit"), ("aliases", "aliases_limit"), ("groups", "groups_limit")):
            if not getattr(args, field):
                setattr(args, field, RB.SMALL_FIRST_ASK[k])
    small = any((args.pairs_limit, args.labels_limit, args.dups_limit, args.aliases_limit, args.groups_limit))
    zip_path_small = cfg_path_small = None
    if small or args.neighbors:   # a limited or neighbour package goes to NEW names and never replaces an existing package, its folder or its version record
        tag = ("small_" if small else "") + ("nb_" if args.neighbors else "") + args.date
        ztag = ("small-" if small else "") + ("nb-" if args.neighbors else "") + args.date
        if args.out == str(ROOT / "var/outputs/review_package"):
            args.out = str(ROOT / "var/outputs" / ("review_package_" + tag))
        zip_path_small = Path(args.zip_dir) / ("museum-review-%s.zip" % ztag)
        cfg_path_small = Path(args.zip_dir) / ("review_package_%s.config.json" % tag)
        clash = [str(p) for p in (Path(args.out), zip_path_small, cfg_path_small) if p.exists()]
        if clash:
            ap.error("refusing to overwrite an existing package: %s (use another --date or --out)" % ", ".join(clash))

    data, need_crops, need_big, rowmap, info, manifest_rows = assemble(args)
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "thumbs").mkdir(parents=True)
    (out / "crops").mkdir()
    # ---- the annotate section is decided BEFORE the images are processed: reference crops of the suggestions are made in the same pass
    section = files = None
    sug_stats = cap_stats = None
    caption_digest = b""
    pilot_ids = AP.read_ids(args.pilot) if Path(args.pilot).is_file() else []
    groups_ids = AP.read_ids(args.groups) if Path(args.groups).is_file() else []
    if args.groups_limit and groups_ids:
        info["selection"]["groups"] = dict(limit=args.groups_limit, pool=len(groups_ids), seed=args.seed)
        groups_ids = RB.select_small_ids(groups_ids, args.groups_limit, args.seed, "groups")
        info["selection"]["groups"]["selected"] = len(groups_ids)
    inputs_ok = False
    if pilot_ids and Path(args.annotate_images).is_dir():
        have = {r["image_id"] for r in manifest_rows}
        inputs_ok = all(i in have and (Path(args.annotate_images) / (i + ".jpg")).is_file() for i in pilot_ids + groups_ids)
    if args.annotate is None and not inputs_ok:
        print("NOTE: no annotate section (the pilot/groups images or their display copies are not all available); build with --annotate to make that an error", file=sys.stderr)
    if args.annotate or (args.annotate is None and inputs_ok):
        blind_ids = AP.read_ids(args.blind_file) if Path(args.blind_file).exists() else []
        suggest = None
        if args.suggest and Path(args.suggestions).is_file():
            dets = RB.load_detections(args.detections)
            cap_faces, cap_stats = build_caption_crops(args, rowmap, pilot_ids, groups_ids, dets, out)
            suggest, crop_ids, crop_boxes = build_suggestions(args, info["ctx"], pilot_ids, groups_ids, blind_ids, dets, cap_faces)
            sug_stats = SP.section_stats(suggest)
            for fid, box in crop_boxes.items():
                lst = need_crops.setdefault(fid.rsplit("_", 1)[0], [])
                if all(x[0] != fid for x in lst):
                    lst.append((fid, box))
        section, files = AP.build_section(pilot_ids, manifest_rows, args.detections, args.annotate_images, blind_ids, args.policy, args.leads,
                                          groups_ids=groups_ids, suggest=suggest)
    jobs = []
    for iid, r in sorted(rowmap.items()):
        edge = args.thumb_max if iid in need_big else args.browse_thumb_max
        jobs.append((str(Path(args.root) / r["path"]), iid, str(out), edge, args.thumb_quality, need_crops.get(iid, []),
                     args.crop_px, args.crop_margin, r["width"], r["height"]))
    failed_images, failed_faces = [], set()
    if args.workers > 1 and len(jobs) > 8:
        with ProcessPoolExecutor(args.workers) as ex:
            results = list(ex.map(process_image, jobs, chunksize=16))
    else:
        results = [process_image(j) for j in jobs]
    for iid, ok, failed in results:
        if not ok:
            failed_images.append(iid)
        failed_faces.update(f for f in failed if "_" in f and f.startswith(iid))
    if failed_faces:  # drop pairs whose crops could not be made
        data["pairs"] = [p for p in data["pairs"] if p["fa"] not in failed_faces and p["fb"] not in failed_faces]
    data["images"] = [im for im in data["images"] if im["id"] not in set(failed_images)] if failed_images else data["images"]
    annotate_bytes, ann_summary = b"", None
    if section is not None:
        if section.get("suggest") and failed_faces:  # a candidate without its reference crop is dropped (never shown without the picture)
            for fe in section["suggest"]["faces"].values():
                fe["c"] = [c for c in fe["c"] if c["crop"] not in failed_faces]
            section["suggest"]["faces"] = {k: v for k, v in section["suggest"]["faces"].items() if v["c"] or v["file"] or v["caption_name"] or v.get("cap")}
            section["suggest"]["controls"] = [c for c in section["suggest"]["controls"] if c in section["suggest"]["faces"]]
        annotate_bytes = AP.section_bytes(section)
        caption_digest = cap_stats["sha256"].encode() if cap_stats else b""
        (out / "annotate" / "images").mkdir(parents=True)
        for rel, src in files:
            shutil.copyfile(src, out / rel)
        (out / AP.SECTION_FILE).write_bytes(annotate_bytes)
        sets = {s: sum(1 for i in section["images"] if i["set"] == s) for s in ("pilot", "groups")}
        ann_summary = dict(images=len(section["images"]), sets=sets, blind=sum(1 for i in section["images"] if i["blind"]),
                           model_boxes=sum(len(i["faces"]) for i in section["images"]), policy_sha256=section["policy"]["sha256"],
                           detections_fingerprint=section["detections_fingerprint"], groups_fingerprint=section["groups_fingerprint"],
                           names=len(section["names"]), suggestions=SP.section_stats(section["suggest"]) if section.get("suggest") else None,
                           captions=cap_stats)
    nb_bytes, nb_summary = b"", None
    if info["neighbors"] is not None:
        if failed_images:   # an image that could not be made into a thumbnail is not in the package: no link may point at it
            bad = set(failed_images)
            nf0 = info["neighbors"]["faces"]
            info["neighbors"]["faces"] = {f: [x for x in v if x[0].rsplit("_", 1)[0] not in bad] for f, v in nf0.items() if f.rsplit("_", 1)[0] not in bad}
            info["neighbors"]["faces"] = {f: v for f, v in info["neighbors"]["faces"].items() if v}
        nb_bytes = RB.neighbors_bytes(info["neighbors"])
        (out / NEIGHBORS_FILE).write_bytes(nb_bytes)
        nf = info["neighbors"]["faces"]
        nb_summary = dict(k=info["neighbors"]["k"], min_face_px=info["neighbors"]["min_face_px"], source_faces=len(nf), links=sum(len(v) for v in nf.values()),
                          bytes=len(nb_bytes), sha256=hashlib.sha256(nb_bytes).hexdigest())
    pkg_id = finalize(data, out, annotate_bytes + caption_digest + nb_bytes)  # the id covers the caption crops and the neighbours too

    counts = dict(pairs=len(data["pairs"]), labels=len(data["labels"]), dups=len(data["dups"]), aliases=len(data["aliases"]))
    prov = {k: sum(1 for p in data["pairs"] if p["prov"] == k) for k in RB.PAIR_KINDS}
    dbl = {k: sum(1 for x in data[k2] if x["dbl"]) for k, k2 in (("pairs", "pairs"), ("labels", "labels"), ("dups", "dups"), ("aliases", "aliases"))}
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    zip_path = None
    if not args.no_zip:
        Path(args.zip_dir).mkdir(parents=True, exist_ok=True)
        zip_path = zip_path_small if zip_path_small else Path(args.zip_dir) / ("museum-review-%s.zip" % args.date)
        make_zip(out, zip_path)
    summary = dict(package_id=pkg_id, folder_mb=round(size / 1e6, 1), zip=str(zip_path) if zip_path else None,
                   zip_mb=round(zip_path.stat().st_size / 1e6, 1) if zip_path else None, items=counts, pair_kinds=prov,
                   doubly_reviewed=dbl, minutes_if_all_items_at_25s=RB.workload_estimate(counts, 25.0),
                   thumbs=len(list((out / "thumbs").glob("*.jpg"))), crops=len(list((out / "crops").glob("*.jpg"))),
                   failed_images=len(failed_images), failed_faces=len(failed_faces), annotate=ann_summary,
                   excluded_blind_from_tasks=info["excluded_from_tasks"], name_cleanup=info.get("name_cleanup"), neighbors=nb_summary, small=small, selection=info["selection"] or None,
                   shared_core_items_per_task={t: min(20, max(1, n // 2)) if n else 0 for t, n in counts.items()})
    cfg = dict(args={k: v for k, v in vars(args).items()}, summary=summary,
               inputs={k: sha256_file(getattr(args, k)) for k in ("manifest", "suggestions", "dup_candidates", "same_photo", "alias_suggestions", "pilot", "blind_file", "policy", "leads", "groups", "caption_names", "caption_leads", "name_cleanup")
                       if getattr(args, k) and Path(getattr(args, k)).exists()})
    Path(args.zip_dir).mkdir(parents=True, exist_ok=True)
    (cfg_path_small if cfg_path_small else Path(args.zip_dir) / "review_package.config.json").write_text(json.dumps(cfg, indent=1, default=str))
    print(json.dumps(summary, indent=1))
    if zip_path and summary["zip_mb"] > ZIP_BUDGET_MB:
        print("WARNING: zip is larger than %d MB; lower --thumb-max / --browse-thumb-max / --thumb-quality" % ZIP_BUDGET_MB, file=sys.stderr)
    return summary


if __name__ == "__main__":
    main()
