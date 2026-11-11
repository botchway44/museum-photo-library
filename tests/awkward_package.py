"""Synthetic, awkward review package for the browser tests (shared by tests/webapp_rig.py): portrait, wide and square photographs, long names and album
folders, several faces, an alias with many photographs, 'looks like' neighbours, and a few photographs no question refers to (the Home tile covers).
Synthetic data only."""
import json
import socket
from pathlib import Path

from PIL import Image, ImageDraw

SHAPES = [(100, 80), (600, 900), (1200, 500), (800, 800), (900, 600)]   # w, h of the synthetic photographs


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def pattern(path, w, h, k):
    """A recognisable synthetic picture of the right shape (a coloured gradient with a frame and a cross), so screenshots are readable."""
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = ((x * 255 // max(1, w - 1) + k * 40) % 256, (y * 255 // max(1, h - 1)) % 256, (120 + k * 25) % 256)
    d = ImageDraw.Draw(im)
    d.rectangle([2, 2, w - 3, h - 3], outline=(255, 255, 255), width=3)
    d.line([0, 0, w, h], fill=(255, 255, 255), width=2)
    d.line([0, h, w, 0], fill=(255, 255, 255), width=2)
    im.save(path, "JPEG", quality=80)


def make_awkward_package(pkg):
    """Edit the synthetic package in place: varied photograph shapes, 3 faces on some, long strings, a many-photograph alias."""
    data = json.loads((pkg / "data.json").read_text())
    for k, im in enumerate(data["images"]):
        if not im["id"].startswith("img"):
            continue
        w, h = SHAPES[k % len(SHAPES)]
        im["w"], im["h"] = w, h
        if k % 2 == 0:
            im["faces"] = [dict(id="%s_%d" % (im["id"], j), x=8 + 30 * j, y=15 + 5 * j, w=18, h=24, score=0.9 - j / 10, sug=[]) for j in range(3)]
        scale = 480 / max(w, h)
        pattern(pkg / "thumbs" / (im["id"] + ".jpg"), max(8, int(w * scale)), max(8, int(h * scale)), k)
        for f in im["faces"]:
            pattern(pkg / "crops" / (f["id"] + ".jpg"), 160, 160, k + 3)
    n = len([i for i in data["images"] if i["id"].startswith("img")])
    ids = ["img%02d" % i for i in range(n)]
    for p in data["pairs"]:
        a = [i for i in data["images"] if i["id"] == p["ia"]][0]["faces"][0]["id"]
        b = [i for i in data["images"] if i["id"] == p["ib"]][0]["faces"][0]["id"]
        p["fa"], p["fb"] = a, b
        p["aa"] = "An album folder with a rather long name, 1923-1931 (box 4)"
    data["pairs"][0]["id"] = "P000"
    data["labels"][0]["name"] = "Alexandrina Victoria Montgomery-Fitzwilliam the Third, with a long caption, and others"
    data["labels"][0]["album"] = "Family albums, Brick Store Museum collection, third floor"
    data["aliases"][0].update(ia=ids[0:6], ib=ids[6:7], aa=["Album A"] * 6, ab=["Album B"])
    data["aliases"][1].update(ia=ids[0:12], ib=ids[1:4], na="Gracie Nightingale-Whitcombe", nb="Grace Whitcombe")
    (pkg / "data.json").write_text(json.dumps(data))
    return data


def add_neighbors(pkg, data):
    """'Looks like' neighbours for the new pages: every face of the photographs img00.. is similar to the next faces (blind ann* images are left out)."""
    faces = [f["id"] for im in data["images"] if im["id"].startswith("img") for f in im["faces"]]
    neigh = {}
    for k, f in enumerate(faces):
        picks = [g for g in (faces[(k + j) % len(faces)] for j in (1, 2, 3, 5, 8)) if g.rsplit("_", 1)[0] != f.rsplit("_", 1)[0]]
        neigh[f] = [(g, round(0.6 - 0.05 * i, 4)) for i, g in enumerate(picks)]
    (pkg / "neighbors.json").write_text(json.dumps({"format": "museum-neighbors-v1", "k": 8, "min_face_px": 0, "faces": {f: [list(x) for x in v] for f, v in neigh.items()}}))


def add_cover_photos(pkg, data, n=10):
    """Photographs with a face that no review question and no face-labelling image refers to: the only candidates for the Home task-tile covers."""
    proto = [i for i in data["images"] if i["id"].startswith("img")][0]
    for k in range(n):
        iid = "cov%02d" % k
        w, h = SHAPES[(k + 1) % len(SHAPES)]
        im = dict(proto, id=iid, file="zz Cover %02d.jpg" % k, lead="", album="zz Cover album", w=w, h=h, search="cover %02d" % k, chain=[],
                  faces=[dict(id=iid + "_0", x=30, y=20, w=24, h=30, score=0.9, sug=[])])
        data["images"].append(im)
        scale = 480 / max(w, h)
        pattern(pkg / "thumbs" / (iid + ".jpg"), max(8, int(w * scale)), max(8, int(h * scale)), k + 7)
        pattern(pkg / "crops" / (iid + "_0.jpg"), 160, 160, k + 9)
    (pkg / "data.json").write_text(json.dumps(data))
    return data
