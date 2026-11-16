"""Synthetic world for the review-package tests: planted identities, tiny JPEGs, all input files the
builder reads. No real data. Import as `import review_synth` (tests/ is on sys.path under unittest discover)."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from cv_experiments import linking as L
from cv_experiments import people as P

DIM = 32


def iid(name):
    return hashlib.sha1(name.encode()).hexdigest()[:16]


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def make_world(root, n_people=12, seed=0):
    """Returns dict of arg overrides for build_review_package.main plus metadata."""
    root = Path(root)
    rng = np.random.RandomState(seed)
    imgdir = root / "imgs"
    imgdir.mkdir(parents=True)
    det_dir = root / "det"
    det_dir.mkdir()
    ident = [unit(rng.randn(DIM)) for _ in range(n_people)]
    rows, faces = [], []  # faces: (face_id, image_id, embedding, box)
    names = {}
    pof = {}  # face_id -> planted person index (None for the planted same-photograph copies)

    def add_image(name, category, nfaces, person_idx, lead=None, size=(240, 180), pairs_emb=None):
        i = iid(name)
        path = imgdir / (name + ".jpg")
        im = Image.new("RGB", size, (rng.randint(60, 200),) * 3)
        d = ImageDraw.Draw(im)
        fl = []
        for k in range(nfaces):
            box = [20 + 100 * k, 30, 80, 90]
            d.rectangle([box[0], box[1], box[0] + box[2], box[1] + box[3]], outline=(255, 255, 255))
            e = pairs_emb[k] if pairs_emb is not None else unit(ident[person_idx[k]] + 0.35 * rng.randn(DIM))
            faces.append(("%s_%d" % (i, k), i, e, box))
            pof["%s_%d" % (i, k)] = None if person_idx is None else person_idx[k]
            fl.append(dict(face_id="%s_%d" % (i, k), box=[float(b) for b in box], score=0.9, landmarks=[[0, 0]] * 5, embedding_index=len(faces) - 1))
        im.save(path, quality=85)
        (det_dir / (i + ".json")).write_text(json.dumps(dict(image_id=i, faces=fl)))
        rel = "imgs/%s.jpg" % name
        rows.append(dict(image_id=i, sha256=i * 4, path=rel, aliases=json.dumps([rel]), category=category, album="",
                         width=size[0], height=size[1], format="JPEG", frames=1, name_lead=lead or "", name_lead_uncertain=0))
        return i

    for p in range(n_people):
        nm = "Firstname%c Lastname%c" % (65 + p, 65 + p)
        names[p] = nm
        for k in range(3):
            add_image("%d id%d %s" % (1000 + 10 * p + k, p, nm), "identified", 1, [p], lead=nm)
    add_image("3001 Big Wide Person", "identified", 1, [4], lead="Big Person", size=(1600, 1000))  # thumbnail wider than the page column
    multi = add_image("2001 Multi Face Ann Example", "identified", 2, [0, 1], lead="Ann Example")
    group = add_image("2002 Smith family group", "identified", 2, [2, 3], lead="Smith family")
    un = []
    for k in range(30):
        n = 2 if k % 6 == 0 else 1
        un.append(add_image("unid%02d" % k, "unidentified", n, [(k + j) % n_people for j in range(n)]))
    for k in range(6):
        add_image("album%d" % k, "album", 1, [k % n_people])
    # planted same photograph: two unidentified images carrying the identical face embedding
    sp_emb = [unit(rng.randn(DIM))]
    spa = add_image("copyA", "unidentified", 1, None, pairs_emb=sp_emb)
    spb = add_image("copyB", "unidentified", 1, None, pairs_emb=sp_emb)

    mpath = root / "manifest.csv"
    cols = ["image_id", "sha256", "path", "aliases", "category", "album", "width", "height", "format", "frames", "name_lead", "name_lead_uncertain"]
    write_csv(mpath, cols, [[r[c] for c in cols] for r in rows])
    emb = np.stack([f[2] for f in faces]).astype(np.float32)
    np.save(root / "emb.npy", emb)
    write_csv(root / "emb_index.csv", ["embedding_index", "face_id", "image_id"], [[i, f[0], f[1]] for i, f in enumerate(faces)])
    face_ids = [f[0] for f in faces]
    face_images = [f[1] for f in faces]
    rowobjs = L.read_rows(mpath)
    _, leads = P.build_people_leads(rowobjs)
    groups = L.build_image_groups(rowobjs)  # NOTE: without the same-photograph pair: suggestions may contain it
    fg = [groups[im] for im in face_images]
    gallery, _ = L.build_gallery(face_ids, face_images, leads)
    sug = L.suggest(L.l2norm(emb), fg, gallery, k=5)
    srows = []
    for q, lst in sug.items():
        for rk, (pk, sc, sup) in enumerate(lst, 1):
            srows.append([face_ids[q], rk, pk, "%.4f" % sc, face_ids[sup], face_images[sup]])
    # planted bad row: the same-photograph copy suggested as rank 1 for its twin
    srows.append(["%s_0" % spa, 1, "planted", "0.9900", "%s_0" % spb, spb])
    write_csv(root / "sugg.csv", ["face_id", "rank", "person_key", "score", "supporting_face_id", "supporting_image_id"], srows)
    # dup candidates: copy pair + a stem-less hash pair; same photo pairs: spa/spb + adjacent exposures
    write_csv(root / "dupc.csv", ["image_id_a", "image_id_b", "phash_dist", "dhash_dist", "reason", "hash_match", "stem_match"],
              [[un[0], un[1], 3, 4, "hash", 1, 0], [un[2], un[3], 0, 0, "exact", 1, 0]])
    write_csv(root / "dupd.csv", ["image_id_a", "image_id_b", "decision"], [[un[2], un[3], "confirm"]])
    sp = [[spa + "_0", spb + "_0", spa, spb, "1.0000", "0.0000", "same_photo", 1, "", 1, spa]]
    for k in range(8):
        sp.append(["x%d" % k, "y%d" % k, un[4 + k], un[13 + k], "0.8000", "0.0500", "adjacent_exposure", "", "", 0, ""])
    write_csv(root / "spp.csv", ["face_a", "face_b", "image_a", "image_b", "cosine", "geometry_diff", "kind", "criterion", "repro_evidence", "applied_as_exclusion", "group_id"], sp)
    keys = sorted({v.person_key for v in leads.values() if v.kind == "single"})
    write_csv(root / "alias_sug.csv", ["alias_key", "canonical_key", "source", "cosine", "shared_tokens", "note"],
              [[keys[0], keys[1], "t", "", "", ""], [keys[2], keys[3], "t", "", "", ""], ["ann example", keys[4], "t", "", "", ""]])
    write_csv(root / "pal.csv", ["alias_key", "canonical_key", "note"], [])
    write_csv(root / "edges.csv", ["image_a", "image_b", "score", "max_faces_in_pair"], [[un[5], un[6], "0.62", 1], [un[6], un[7], "0.45", 1]])
    args = ["--root", str(root), "--manifest", str(mpath), "--detections", str(det_dir), "--embeddings", str(root / "emb.npy"),
            "--index", str(root / "emb_index.csv"), "--suggestions", str(root / "sugg.csv"), "--edges", str(root / "edges.csv"),
            "--dup-candidates", str(root / "dupc.csv"), "--dup-decisions", str(root / "dupd.csv"), "--same-photo", str(root / "spp.csv"),
            "--alias-suggestions", str(root / "alias_sug.csv"), "--person-aliases", str(root / "pal.csv"),
            "--n-unid-top", "20", "--n-unid-deep", "6", "--n-ident-top", "10", "--n-ident-deep", "4", "--n-adjacent", "5",
            "--workers", "1", "--date", "20260101",
            "--legacy-filename-labels"]   # the offline page's own label tab is still tested; the default build writes NO file-name items (see test_review_small)
    return dict(args=args, manifest=rowobjs, spa=spa, spb=spb, un=un, multi=multi, group=group, root=root, names=names,
                face_ids=face_ids, face_images=face_images, pof=pof, emb=L.l2norm(emb), imgdir=imgdir)
