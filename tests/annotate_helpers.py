"""Synthetic package with a face-labelling (annotate/) section, for tests/test_server_annotate*.py and the Chrome scenario.
Built on server_helpers.make_package. The annotate images use their own ids (`ann00`...), so no review task shows them
(a package whose tasks show a blind image is refused by the importer, see packages._check_blind_not_in_tasks)."""
import json
from pathlib import Path

from cv_experiments import annotate
from server_helpers import ServerCase, jpeg_bytes, make_package

POLICY = "# Policy (test)\n\n## One-line reminder\n\nTight box; <b>profiles</b> count.\n\n| # | Topic |\n|---|---|\n| 1 | Box extent **tight** |\n"
W, H = 400, 300
DEFAULT_FACES = [[41.5, 42.25, 83.0, 81.0], [203.75, 61.5, 57.0, 59.0]]  # model boxes, original px (distinctive numbers: the blind tests grep for them)


def annotate_images(n_blind=3, n_plain=3, faces=None, n_groups=0):
    """n_blind blind pilot images, n_plain other pilot images (ids annNN), then n_groups images of the second set (grpNN, never blind)."""
    ids = ["ann%02d" % i for i in range(n_blind + n_plain)] + ["grp%02d" % i for i in range(n_groups)]
    out = []
    for k, iid in enumerate(ids):
        fb = faces.get(iid, DEFAULT_FACES) if isinstance(faces, dict) else (faces or DEFAULT_FACES)
        out.append({"id": iid, "blind": k < n_blind, "set": "groups" if iid.startswith("grp") else "pilot", "category": "album" if k % 2 else "identified", "album": "Test Album %d" % (k % 2) if k % 2 else "",
                    "w": W, "h": H, "dw": W // 2, "dh": H // 2, "scale": 0.5, "file": "annotate/images/%s.jpg" % iid,
                    "faces": [{"id": "%s_%d" % (iid, j), "box": b, "score": round(0.9 - j / 10, 4)} for j, b in enumerate(fb)]})
    return out


def build_section(images, policy=POLICY, names=("Alma Test", "Bo Tester"), suggest=None):
    blind = sorted(i["id"] for i in images if i["blind"])
    import hashlib
    pilot = [i for i in images if i.get("set", "pilot") == "pilot"]
    groups = [i for i in images if i.get("set") == "groups"]
    fp = lambda ims: annotate.fingerprint_from_metas([{"id": i["id"], "faces": i["faces"]} for i in ims])  # noqa: E731
    sec = {"format": "museum-annotate-v1", "page_id": "pg" + hashlib.sha1(",".join(i["id"] for i in pilot).encode()).hexdigest()[:10], "images": images,
           "policy": {"text": policy, "sha256": hashlib.sha256(policy.encode("utf-8")).hexdigest(), "line": "Tight box; <b>profiles</b> count."},
           "detections_fingerprint": fp(pilot), "groups_fingerprint": fp(groups) if groups else "",
           "blind_fingerprint": annotate.blind_fingerprint(blind) if blind else "", "names": list(names)}
    if suggest is not None:
        sec["suggest"] = suggest
    return sec


PEOPLE = {"quentin sugg": "Quentin Suggested", "rosa cand": "Rosa Candidate", "sven third": "Sven Thirdman", "wanda weak": "Wanda Weakling",
          "fiona file": "Fiona Filename"}
WEAK_KEY, WEAK_SCORE = "wanda weak", -0.0517


def build_suggest(images, controls=(), file_faces=None, caption=None, seed=0, caption_crops=None):
    """'Looks like' section for every model face of `images`: candidates A, B, C (crops sup0_0..sup2_0, scores .61 .52 .43); a control face
    has the weak candidate in first place (wanda weak, score -0.0517). file_faces: {face_id: person_key} filename suggestions; caption: {face_id: name}
    (a TYPED caption: such a face also gets a linked typed_label caption crop, as the importer requires); caption_crops: {face_id: (link, cls)} a caption
    crop without a name (handwriting: ("linked", "unlabelled"); unsure link: ("ambiguous", "unlabelled")). The crop key is <image>_cap<face index>."""
    faces = {}
    for im in images:
        for f in im["faces"]:
            fid = f["id"]
            c = [{"k": "quentin sugg", "crop": "sup0_0", "s": 0.61}, {"k": "rosa cand", "crop": "sup1_0", "s": 0.52}, {"k": "sven third", "crop": "sup2_0", "s": 0.43}]
            if fid in controls:
                c = [{"k": WEAK_KEY, "crop": "sup3_0", "s": WEAK_SCORE}] + c[1:]
            faces[fid] = {"c": c, "file": (file_faces or {}).get(fid, ""), "caption_name": (caption or {}).get(fid, "")}
            cc = (caption_crops or {}).get(fid) or (("linked", "typed_label") if fid in (caption or {}) else None)
            if cc:
                faces[fid].update({"cap": "%s_cap%s" % (im["id"], fid.rsplit("_", 1)[1]), "cap_link": cc[0], "cap_cls": cc[1]})
    return {"format": "museum-suggest-v1", "seed": seed, "control_frac": 0.15, "score_bands": [0.2, 0.3, 0.4, 0.6], "people": dict(PEOPLE),
            "faces": faces, "controls": sorted(controls)}


def _hop(img, hop=1, via=None):
    return {"img": img, "hop": hop, "score": "0.81", "via": via, "weak": False}


def add_chains(data):
    """NON-EMPTY chains and 'looks like' suggestions that point at blind images (ann00..ann02 are blind with the default fixture)
    from other photos, and from a blind image to a plain one, like the real package (222 suggestion / 508 chain entries)."""
    by = {i["id"]: i for i in data["images"]}
    by["ann00"]["chain"] = [_hop("ann03"), _hop("ann04", 2, via="ann03")]
    by["ann00"]["faces"][0]["sug"] = [{"name": "Zelda Secretname", "score": "0.77", "img": "ann03"}]
    by["ann03"]["chain"] = [_hop("ann00"), _hop("ann04"), _hop("ann05", 2, via="ann01")]
    by["ann03"]["faces"][0]["sug"] = [{"name": "Via Blind", "score": "0.66", "img": "ann00"}, {"name": "Via Plain", "score": "0.65", "img": "ann04"}]
    by["img00"]["chain"] = [_hop("ann01"), _hop("img01")]
    by["img00"]["faces"][0]["sug"] = [{"name": "Only Blind", "score": "0.55", "img": "ann02"}]


def make_annotate_package(folder, images=None, section_mutator=None, package_id="abc123def456", chains=False, suggest=None, **kw):
    """Package folder with annotate/. Returns (data, section). section_mutator(section) may break it on purpose.
    suggest: dict of keyword arguments for build_suggest (controls=, file_faces=, caption=) to add the 'looks like' section, or None."""
    folder = Path(folder)
    data = make_package(folder, package_id=package_id)
    images = images or annotate_images(**kw)
    # browse entries (+ thumbs) for the annotate images: the Browse tab lists them with face boxes (percent), which must be hidden while locked
    for k, im in enumerate(images):
        data["images"].append(dict(id=im["id"], file="%s Name Test.jpg" % im["id"], cat="album", lead="Name Test", w=W, h=H, search="%s name test.jpg" % im["id"], chain=[],
                                   faces=[dict(id=f["id"], x=f["box"][0] / 4, y=f["box"][1] / 3, w=f["box"][2] / 4, h=f["box"][3] / 3, score=f["score"], sug=[]) for f in im["faces"]]))
        (folder / "thumbs" / (im["id"] + ".jpg")).write_bytes(jpeg_bytes(k + 100))
    if chains:
        add_chains(data)
    (folder / "data.json").write_text(json.dumps(data))
    sug = None
    if suggest is not None:
        sug = build_suggest(images, **suggest)
        for k in range(4):  # reference crops (faces of non-blind photos)
            (folder / "crops" / ("sup%d_0.jpg" % k)).write_bytes(jpeg_bytes(k + 300))
    section = build_section(images, suggest=sug)
    if sug:
        (folder / "annotate" / "captions").mkdir(parents=True)
        for k, key in enumerate(sorted({e["cap"] for e in sug["faces"].values() if e.get("cap")})):
            (folder / "annotate" / "captions" / (key + ".jpg")).write_bytes(jpeg_bytes(k + 400))
    if section_mutator:
        section_mutator(section)
    (folder / "annotate" / "images").mkdir(parents=True)
    for k, im in enumerate(images):
        (folder / "annotate" / "images" / (im["id"] + ".jpg")).write_bytes(jpeg_bytes(k + 200))
    (folder / "annotate" / "annotate.json").write_text(json.dumps(section))
    return data, section


class AnnotateCase(ServerCase):
    """ServerCase whose package carries an annotate section. self.images: the annotate image dicts; self.blind / self.plain: ids."""
    with_package = False
    n_blind = 3
    n_plain = 3
    face_boxes = None  # model boxes for every annotate image (default: DEFAULT_FACES)
    chains = False     # True: browse payloads carry non-empty chains / suggestions that reference blind images (add_chains)
    n_groups = 0       # images of the second annotate set (grp00..)
    suggest = None     # kwargs of build_suggest to give the package 'looks like' suggestions (e.g. {"controls": ["ann04_0"]})

    def setUp(self):
        super().setUp()
        from review_server import packages
        self.images = annotate_images(self.n_blind, self.n_plain, self.face_boxes, self.n_groups)
        self.data, self.section = make_annotate_package(self.tmp / "apkg", self.images, chains=self.chains, suggest=self.suggest)
        packages.import_package(self.settings, self.tmp / "apkg", "test")
        self.blind = [i["id"] for i in self.images if i["blind"]]
        self.plain = [i["id"] for i in self.images if not i["blind"] and i["set"] == "pilot"]
        self.groups = [i["id"] for i in self.images if i["set"] == "groups"]

    @staticmethod
    def manual(iid, n, box, **kw):
        return dict(dict(face_id="%s_m%d" % (iid, n), source="manual", model_face_id="", status="accepted", x=box[0], y=box[1], w=box[2], h=box[3]), **kw)

    @staticmethod
    def model(iid, j, status="accepted", box=None, **kw):
        b = box or DEFAULT_FACES[j]
        return dict(dict(face_id="%s_%d" % (iid, j), source="model", model_face_id="%s_%d" % (iid, j), status=status, x=b[0], y=b[1], w=b[2], h=b[3]), **kw)

    def put(self, client, iid, mode, faces=(), decision="", reason="", base="", **kw):
        body = dict(mode=mode, base_updated_at=base, image_decision=decision, skip_reason=reason, faces=list(faces))
        body.update(kw)
        return client.put("/api/annotate/images/" + iid, json=body, headers=client.h)
