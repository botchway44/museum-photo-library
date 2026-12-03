"""Real-package check of the photo search (review_server/routes_photosearch.py), same pattern as var/outputs/verify/explore_real.py.

Imports the package into an EMPTY scratch data dir, builds the face gallery from the real embeddings (read only), switches the feature on and:
  A. queries with every one of the real faces (visible AND blind-subset ones) through POST /api/photo-search, five faces per request, with a fake
     engine that returns the real embedding, and scans every response for the blind subset (ids; file names, names and albums that belong ONLY to
     blind photographs). A negative control proves the scan sees a known leak and that the queries do hit blind faces when nothing filters them.
  B. (--real-engine) uploads the package's own annotate display pictures (blind ones too) as real JPEG files through the real insightface engine and
     scans those responses the same way; counts how often the best match is the picture's own photograph.
Only counts are printed: no name, file name, path or picture is written anywhere except the scratch data dir (gallery and database).
Usage: .venv/bin/python scripts/experiments/verify_photo_search_real.py <package zip or folder> <empty scratch dir> [--real-engine] [--limit N]
"""
import argparse
import csv
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from PIL import Image  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from review_server import db, packages, photosearch as PS, repo  # noqa: E402
from review_server.app import create_app  # noqa: E402
from review_server.routes_explore import Index  # noqa: E402
from review_server.security import Hasher  # noqa: E402
from server_helpers import BASE, Clock, PW, test_settings  # noqa: E402


class ReplayEngine:
    """Returns the embeddings it was handed (real gallery embeddings), as if the detector had found those faces."""

    def __init__(self):
        self.queue = []

    def faces(self, rgb):
        return [{"box": [5.0 + 20 * k, 5.0, 16.0, 16.0], "score": 0.99 - k / 100, "emb": e} for k, e in enumerate(self.queue)]


def strings(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from strings(v)
    elif isinstance(o, str):
        yield o


def tiny_jpeg():
    b = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 130, 140)).save(b, "JPEG")
    return b.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("package")
    ap.add_argument("scratch")
    ap.add_argument("--embeddings", default=str(ROOT / "var" / "outputs" / "embeddings.npy"))
    ap.add_argument("--index", default=str(ROOT / "var" / "outputs" / "embeddings_index.csv"))
    ap.add_argument("--blind", default=str(ROOT / "data" / "private" / "blind_subset.csv"))
    ap.add_argument("--real-engine", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="only the first N query faces / pictures (debug)")
    a = ap.parse_args()
    data_dir = Path(a.scratch)
    assert "local_demo" not in str(data_dir) and (not data_dir.exists() or not any(data_dir.iterdir())), "use an empty scratch directory"
    clock = Clock()
    s = test_settings(data_dir, clock)
    s.photo_search_env = True
    s.write_limit_per_min = s.write_limit_per_hour = 10 ** 9          # the general write limit would stop thousands of check requests; the photo-search limiter is replaced below
    app = create_app(s)
    h = Hasher(s)
    print("import:", packages.import_package(s, Path(a.package), "verify")["counts"])
    conn = db.connect(app.state.db_path)
    repo.create_user(conn, clock, "zoe", "Zoe", "reviewer", h.hash(PW), False)
    repo.create_user(conn, clock, "root", "Root", "admin", h.hash(PW), False)
    pkg = repo.active_package(conn)
    idx = Index(conn, pkg["package_id"])
    rows = {r["item_id"]: json.loads(r["payload_json"]) for r in conn.execute("SELECT item_id, payload_json FROM items WHERE task='image'")}
    blind = [r["image_id"] for r in csv.DictReader(open(a.blind))]
    bs = set(blind)
    assert bs == set(idx.blind), "the blind subset in the database differs from data/private/blind_subset.csv"
    non = [p for i, p in rows.items() if i not in bs]
    non_leads = {(p.get("lead") or "").strip().lower() for p in non} | {""}
    non_albums = {p.get("album") or "" for p in non} | {""}
    non_files = {p.get("file") for p in non}
    words = set()
    for i in blind:
        p = rows[i]
        if p.get("file") not in non_files:
            words.add(p["file"])
        ld = (p.get("lead") or "").strip()
        if ld and ld.lower() not in non_leads:
            words.add(ld)
        al = p.get("album") or ""
        if al and al not in non_albums:
            words.add(al)
    print("blind images: %d | words used only by blind photographs (files, names, albums): %d" % (len(blind), len(words)))

    # ---- the gallery, built the way an administrator builds it
    emb = np.load(a.embeddings)
    with open(a.index, newline="") as fh:
        index_rows = [(r["face_id"], r["image_id"]) for r in sorted(csv.DictReader(fh), key=lambda r: int(r["embedding_index"]))]
    meta = PS.build_gallery(data_dir, pkg["package_id"], idx.face_image, bs, a.embeddings, index_rows, repo.iso(clock()))
    print("gallery: %d faces in %d photographs; %d blind-subset faces and %d faces outside the package left out" % (meta["n_faces"], meta["n_images"], meta["dropped_blind_subset"], meta["dropped_not_in_package"]))
    g = PS.load_gallery(data_dir)
    assert not (set(g.image_ids) & bs), "the gallery file holds a blind-subset photograph"
    conn.close()

    app.state.photo_limiter = PS.RateLimit(10 ** 9, 10 ** 9)
    app.state.photo_sem = __import__("threading").Lock()
    cl = TestClient(app, base_url=BASE)
    assert cl.post("/api/login", json={"username": "zoe", "password": PW}).status_code == 200
    adm = TestClient(app, base_url=BASE)
    r = adm.post("/api/login", json={"username": "root", "password": PW})
    assert r.status_code == 200
    # off by default: 404 for a reviewer, no flag
    csrf = cl.get("/api/me").json()["csrf"]
    off = cl.get("/api/photo-search").status_code, cl.post("/api/photo-search", content=tiny_jpeg(), headers={"Content-Type": "image/jpeg", "X-CSRF-Token": csrf}).status_code
    print("switched off (default): reviewer GET/POST answers", off, "| features in /api/package:", "features" in cl.get("/api/package").json())
    assert off == (404, 404)
    r = adm.put("/api/admin/photo-search", json={"enabled": True}, headers={"X-CSRF-Token": adm.get("/api/me").json()["csrf"]})
    assert r.status_code == 200 and r.json()["effective"], r.text
    H = {"X-CSRF-Token": csrf, "Content-Type": "image/jpeg"}

    leaks, n_resp, n_blind_ids = [], 0, 0
    img_bytes = tiny_jpeg()

    def scan(tag, r):
        nonlocal n_resp, n_blind_ids
        n_resp += 1
        if r.status_code != 200:
            return
        t = r.text
        vals = {x.lower() for x in strings(r.json())}
        for w in blind:
            if w in t:
                leaks.append((tag, w))
        for w in words:
            if w.lower() in vals:
                leaks.append((tag, w[:40]))
        for f in r.json()["faces"]:
            for m in f["matches"]:
                if m["image"]["id"] in bs:
                    n_blind_ids += 1

    # ---- A: every real face as a query
    eng = ReplayEngine()
    app.state.photo_engine = eng
    order = list(range(len(index_rows)))
    if a.limit:
        order = order[:a.limit]
    self_top = vis_queries = blind_queries = bad_status = empty = 0
    for start in range(0, len(order), PS.MAX_FACES):
        chunk = order[start:start + PS.MAX_FACES]
        eng.queue = [emb[i] for i in chunk]
        r = cl.post("/api/photo-search", content=img_bytes, headers=H)
        if r.status_code != 200:
            bad_status += 1
            continue
        scan("POST /api/photo-search (replay)", r)
        faces = r.json()["faces"]
        for k, i in enumerate(chunk):
            fid, iid = index_rows[i]
            f = faces[k] if k < len(faces) else None
            if iid in bs:
                blind_queries += 1
                if f is not None and not f["matches"]:
                    empty += 1
            else:
                vis_queries += 1
                if f and f["matches"] and f["matches"][0]["face_id"] == fid and f["matches"][0]["score"] == 1.0:
                    self_top += 1
    print("A. query faces: %d (visible %d, blind-subset %d) in %d requests, %d requests not 200" % (len(order), vis_queries, blind_queries, (len(order) + PS.MAX_FACES - 1) // PS.MAX_FACES, bad_status))
    print("   visible faces whose best match is the face itself (score 1.00): %d of %d | blind-subset queries with an empty answer: %d" % (self_top, vis_queries, empty))

    # negative controls
    before = len(leaks)

    class Fake:
        status_code = 200
        text = ""

        def __init__(self, o):
            self.o, self.text = o, json.dumps(o)

        def json(self):
            return self.o
    scan("CONTROL id", Fake({"faces": [{"matches": [{"image": {"id": blind[0], "name": "x"}}]}]}))
    ctl_word = sorted(words)[:1] or ["x"]
    scan("CONTROL name", Fake({"faces": [{"matches": [{"image": {"id": "zz", "name": ctl_word[0]}}]}]}))
    ctl_hits = len(leaks) - before
    del leaks[before:]
    n_blind_ids -= 1                                           # the control with a blind id above was counted once
    full_ids = [i for _, i in index_rows]
    full_emb = emb
    unfiltered_hits = 0
    q = [i for i, (_, iid) in enumerate(index_rows) if iid in bs][:200]
    for i in q:
        res = PS.search([{"box": [0, 0, 1, 1], "score": 0.99, "emb": emb[i]}], (full_emb, [f for f, _ in index_rows], full_ids))
        if any(m["image_id"] in bs for m in res[0]["matches"]):
            unfiltered_hits += 1
    print("negative control: the scan flags a blind id and a blind-only name:", ctl_hits >= 2, "(%d hits)" % ctl_hits)
    print("negative control: with NO blind filter, %d of %d blind-face queries return a blind photograph (so the filter is doing real work)" % (unfiltered_hits, len(q)))
    assert ctl_hits >= 2 and (unfiltered_hits > 0 or not q), "negative control failed"

    # ---- B: real pictures through the real engine
    if a.real_engine:
        ok, why = PS.engine_status(s)
        if not ok:
            print("B. real engine NOT run:", why)
        else:
            app.state.photo_engine = None                       # the server builds its own InsightEngine from settings.photo_search_model_dir
            zf = zipfile.ZipFile(a.package) if Path(a.package).is_file() else None
            names = sorted(n for n in (zf.namelist() if zf else []) if "/annotate/images/" in n and n.endswith(".jpg"))
            if a.limit:
                names = names[:a.limit]
            tried = found = own_top = blind_q = status_bad = 0
            for n in names:
                iid = Path(n).stem
                r = cl.post("/api/photo-search", content=zf.read(n), headers=H)
                tried += 1
                if r.status_code != 200:
                    status_bad += 1
                    continue
                scan("POST /api/photo-search (real engine)", r)
                j = r.json()
                if j["faces"]:
                    found += 1
                if iid in bs:
                    blind_q += 1
                elif j["faces"] and j["faces"][0]["matches"] and j["faces"][0]["matches"][0]["image"]["id"] == iid:
                    own_top += 1
            print("B. real engine: %d display pictures uploaded (%d of them blind-subset), %d had a face found, %d non-blind pictures whose face 1 best match is their own photograph, %d requests not 200"
                  % (tried, blind_q, found, own_top, status_bad))
    print("responses scanned:", n_resp)
    print("blind photographs returned in any match:", n_blind_ids)
    print("LEAKS:", len(leaks), leaks[:5])
    return 1 if leaks or n_blind_ids or bad_status else 0


if __name__ == "__main__":
    sys.exit(main())
