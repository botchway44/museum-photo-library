"""Synthetic package for Browse / Photo / More like this / Graph tests: an annotate package (ann00..ann02 are the blind subset, with canary
names) plus names, albums and a neighbors.json. Built on annotate_helpers; synthetic data only."""
import json
from pathlib import Path

from annotate_helpers import AnnotateCase, annotate_images, make_annotate_package
from server_helpers import ServerCase

CANARY_LEAD, CANARY_FILE, CANARY_ALBUM = "Secret Canary Name", "canary-secret-file.jpg", "Secret Canary Album"

# lead and album of the plain photographs (img00..img11); everything else keeps the fixture's name
PEOPLE = {"img00": ("Ada Lovelace", "Album A"), "img01": ("Ada Lovelace", "Album A"), "img02": ("Grace Hopper", "Album B"), "img03": ("Grace Hopper", "Album B"),
          "img04": ("", "Album A"), "img05": ("Alan Turing", ""), "img06": ("Alan Turing", "Album C"), "img07": ("Mary Seacole", "Album C"),
          "img08": ("", ""), "img09": ("Zed Last", "Album B"), "img10": ("Ada Lovelace", ""), "img11": ("", "")}

# face -> [(neighbour face, cosine)], best first. img00/img01 and img00/img10 share a name (same group), img02/img03 too.
NEIGHBORS = {
    "img00_0": [("img01_0", 0.8), ("img02_0", 0.6), ("ann03_0", 0.5), ("img05_0", 0.4)],
    "img01_0": [("img00_0", 0.8), ("img03_0", 0.55)],
    "img02_0": [("img00_0", 0.6), ("img03_0", 0.5), ("img07_0", 0.35)],
    "img03_0": [("img01_0", 0.55), ("img02_0", 0.5), ("img04_0", 0.3)],
    "img06_0": [("img07_0", 0.7), ("img05_0", 0.45)],
    "ann03_0": [("img00_0", 0.5), ("ann04_0", 0.45)],
    "ann03_1": [("img09_0", 0.33)],
}


def neighbors_doc(neigh=None, k=8):
    return {"format": "museum-neighbors-v1", "k": k, "min_face_px": 0, "faces": {f: [list(x) for x in v] for f, v in (neigh or NEIGHBORS).items()}}


def decorate(folder, blind_ids, neigh=None):
    """Names/albums for the plain photographs, canary names for the blind ones, and neighbors.json. Edits data.json in place."""
    folder = Path(folder)
    data = json.loads((folder / "data.json").read_text())
    for im in data["images"]:
        if im["id"] in blind_ids:
            im.update(lead=CANARY_LEAD, file=CANARY_FILE, album=CANARY_ALBUM, search=(CANARY_FILE + " " + CANARY_LEAD).lower(),
                      name_meta={"people": [{"name": "canary person"}], "catalog_ids": ["canary-code-77"], "notes": "canary"})
        elif im["id"] in PEOPLE:
            lead, album = PEOPLE[im["id"]]
            im.update(lead=lead, album=album, file="%s %s.jpg" % (im["id"], lead or "unnamed"), search=("%s %s %s" % (im["id"], lead, album)).lower())
            if not album:
                im.pop("album", None)
    img00 = [i for i in data["images"] if i["id"] == "img00"][0]
    [i for i in data["images"] if i["id"] == "img09"][0]["name_meta"] = {"people": [{"name": "Zed Last", "title": "Mr.", "position": "left"}, {"name": "Pat Test", "role_or_relation": "brother of Zed Last"}], "is_group": True, "event_or_subject": "holding pail", "place": "Test House", "dates": [{"text": "1898", "kind": "year"}], "catalog_ids": ["89.I.12.1"], "confidence": "medium", "junk": "x"}
    img00["faces"][0]["sug"].append({"name": "Grace Hopper", "score": "0.42", "img": "img02"})   # the fixture's first suggestion points at blind ann02
    img11 = [i for i in data["images"] if i["id"] == "img11"][0]
    img11["faces"][0]["sug"] = [{"name": "Blind Only", "score": "0.5", "img": "ann01"}]            # its only suggestion points at a blind photograph
    (folder / "data.json").write_text(json.dumps(data))
    (folder / "neighbors.json").write_text(json.dumps(neighbors_doc(neigh)))
    return data


class ExploreCase(AnnotateCase):
    """AnnotateCase with names, albums, neighbours and chains/suggestions that point at blind images (add_chains)."""
    chains = True
    neigh = None          # override the neighbours document (dict face -> [(face, cos)])

    def setUp(self):
        ServerCase.setUp(self)
        from review_server import packages
        self.images = annotate_images(self.n_blind, self.n_plain, self.face_boxes, self.n_groups)
        self.data, self.section = make_annotate_package(self.tmp / "apkg", self.images, chains=self.chains, suggest=self.suggest)
        self.blind = [i["id"] for i in self.images if i["blind"]]
        self.plain = [i["id"] for i in self.images if not i["blind"] and i["set"] == "pilot"]
        self.groups = [i["id"] for i in self.images if i["set"] == "groups"]
        self.data = decorate(self.tmp / "apkg", set(self.blind), self.neigh)
        self.summary = packages.import_package(self.settings, self.tmp / "apkg", "test")

    def relink_pair(self, pair_id, fa, fb, score=0.81):
        """Point an existing 'Same person?' item of the fixture at two faces of the neighbours fixture (items are immutable for reviewers, not for a test)."""
        c = self.conn()
        try:
            row = c.execute("SELECT payload_json FROM items WHERE task='pair' AND item_id=?", (pair_id,)).fetchone()
            p = json.loads(row["payload_json"])
            p.update(fa=fa, fb=fb, ia=fa.rsplit("_", 1)[0], ib=fb.rsplit("_", 1)[0], score=score)
            c.execute("UPDATE items SET payload_json=? WHERE task='pair' AND item_id=?", (json.dumps(p), pair_id))
        finally:
            c.close()

    def leak_words(self):
        return [CANARY_LEAD, CANARY_FILE, CANARY_ALBUM, "canary", "Secret", "Only Blind", "Blind Only", "Zelda", "Via Blind"] + self.blind


# ---------------------------------------------------------------- a package that looks like something in a browser (Chrome tests, screenshots)

FIRST = ["Ada", "Grace", "Alan", "Mary", "Edith", "Ruth", "Hugh", "Nora", "Otto", "Lena", "Cora", "Dana", "Evan", "Faye", "Gus", "Hana"]
LAST = ["Lovelace", "Hopper", "Turing", "Seacole", "Wharton", "Bader", "Lowell", "Weiss", "Brandt", "Marsh", "Quincy", "Rowe"]
ALBUMS = ["Bourne Family 1918", "Dudley Family Collection 50", "Lord Family album, third floor, with a rather long folder name", "Summer picnic, 1923"]
SHAPES = [(1000, 800), (600, 900), (1200, 500), (800, 800), (900, 600)]


def make_visual_package(folder, n_extra=60, seed=3):
    """Annotate package (blind ann00..ann02 with canary names) whose plain photographs have shapes, names, albums, 1 to 3 faces with real-looking boxes,
    'looks like' suggestions and neighbours (about 8 per face), and n_extra more photographs. Returns (data, blind ids)."""
    import random
    from PIL import Image, ImageDraw
    folder = Path(folder)
    rng = random.Random(seed)
    images = annotate_images(3, 3, None, 0)
    data, section = make_annotate_package(folder, images)
    blind = {i["id"] for i in images if i["blind"]}

    def pattern(path, w, h, k):
        im = Image.new("RGB", (w, h))
        px = im.load()
        for y in range(h):
            for x in range(w):
                px[x, y] = ((x * 255 // max(1, w - 1) + k * 40) % 256, (y * 255 // max(1, h - 1)) % 256, (120 + k * 25) % 256)
        d = ImageDraw.Draw(im)
        d.rectangle([2, 2, w - 3, h - 3], outline=(255, 255, 255), width=3)
        d.ellipse([w * 0.3, h * 0.15, w * 0.7, h * 0.75], outline=(255, 255, 255), width=3)
        im.save(path, "JPEG", quality=80)

    by = {i["id"]: i for i in data["images"]}
    for k in range(n_extra):
        iid = "xtra%03d" % k
        data["images"].append(dict(id=iid, file="", cat="identified", lead="", w=100, h=80, search="", chain=[], faces=[]))
        by[iid] = data["images"][-1]
        (folder / "thumbs" / (iid + ".jpg")).write_bytes(b"")
    plain = [i for i in data["images"] if i["id"] not in blind]
    all_faces = []
    for k, im in enumerate(plain):
        w, h = SHAPES[k % len(SHAPES)]
        im["w"], im["h"] = w, h
        big = k < 20
        scale = (480 if big else 200) / max(w, h)
        pattern(folder / "thumbs" / (im["id"] + ".jpg"), max(8, int(w * scale)), max(8, int(h * scale)), k)
        if im["id"].startswith(("img", "xtra")):
            lead = "%s %s" % (FIRST[(k * 5) % len(FIRST)], LAST[(k * 7 + k // 5) % len(LAST)]) if k % 5 != 4 else ""
            album = ALBUMS[k % len(ALBUMS)] if k % 3 != 2 else ""
            nfaces = 1 + k % 3
            im["faces"] = [dict(id="%s_%d" % (im["id"], j), x=12 + 28 * j, y=18 + 4 * j, w=16, h=24, score=round(0.92 - j / 10, 2), sug=[]) for j in range(nfaces)]
            im.update(lead=lead, file=("%04d %s.jpg" % (1000 + k, lead or "scan")), search=("%s %s %s" % (im["id"], lead, album)).lower())
            if album:
                im["album"] = album
            else:
                im.pop("album", None)
            if lead and k % 3 == 0:     # a structured name record on some photographs (the worst case: every labelled line is present)
                im["name_meta"] = {"people": [{"name": lead, "title": "Mrs.", "position": "back row, 1st on the left", "role_or_relation": "sister of a family friend"}, {"name": "Second Person"}],
                                   "is_group": True, "group_label": "Town selectmen", "event_or_subject": "Wedding Photo", "place": "Sample Family's House",
                                   "dates": [{"text": "1898", "kind": "year"}], "catalog_ids": ["89.I.12.1"], "counters": ["42"], "notes": "a long note about this name", "confidence": "low"}
            if k % 4 == 0 and k:
                im["file"] = "A very long file name for a scanned photograph from the museum collection %d, box 7, folder 12.jpg" % k
        all_faces.extend(f["id"] for f in im["faces"])
    for im in plain:
        for f in im["faces"]:
            picks = rng.sample([g for g in all_faces if not g.startswith(im["id"] + "_")], 3)
            f["sug"] = [dict(name=by[g.rsplit("_", 1)[0]].get("lead") or "Unnamed", score="%.2f" % (0.45 - j * 0.07), img=g.rsplit("_", 1)[0]) for j, g in enumerate(picks)]
    neigh = {}
    for f in all_faces:
        img = f.rsplit("_", 1)[0]
        pool = [g for g in all_faces if g.rsplit("_", 1)[0] != img]
        picks = rng.sample(pool, 8)
        neigh[f] = [(g, round(0.62 - 0.045 * j - rng.random() * 0.02, 4)) for j, g in enumerate(picks)]
    for f, v in neigh.items():
        v.sort(key=lambda x: -x[1])
    for im in data["images"]:
        if im["id"] in blind:
            im.update(lead=CANARY_LEAD, file=CANARY_FILE, album=CANARY_ALBUM, search=(CANARY_FILE + " " + CANARY_LEAD).lower())
    (folder / "data.json").write_text(json.dumps(data))
    (folder / "neighbors.json").write_text(json.dumps(neighbors_doc(neigh)))
    return data, blind
