"""Browse, photo detail, 'more like this' and the 'looks like' graph. Read-only, signed-in reviewers only.

Everything here is a PROPOSAL: a link means "the computer found these two faces similar" (cosine similarity from the pretrained
model), never "these are the same person" and never a family relationship. A link is shown as confirmed or rejected only when
reviewers answered the matching 'Same person?' pair (at least CONFIRM_MIN different reviewers who agree, nobody disagreeing).

The blind annotation subset is invisible here: its photographs are never listed, counted, named, linked, offered as a suggestion or
mentioned (an id of one is answered with the same 404 as an unknown id). The importer already refuses a neighbours file that mentions
one; the filters below make the same guarantee for old packages and for 'sug' entries copied from the browse data.

Nothing is written. GET requests are not rate limited by the app (like every other GET); the index is cached per package so a request
costs a few milliseconds.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from review_server import repo
from review_server.album_names import album_label, album_meta, meta_field, metas_field
from review_server.deps import Auth, get_conn, reviewer
from review_server.errors import ApiError

router = APIRouter()

NAME_NOTE = "file name says (provisional)"
SIMILAR_NOTE = ("Similarity (cosine) compares two faces with a pretrained model. It is not a probability and not an identity: "
                "two different people can score high, and the same person can score low (age, pose, print quality).")
GRAPH_NOTE = "Lines are the computer's suggestions that two faces look similar. They are not confirmed identities."
CONFIRM_MIN = 2            # reviewers who must agree (and nobody disagrees) for a link to count as confirmed / rejected
MAX_NODES = 150
MIN_NODES = 5
MAX_EDGES = 1500
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
STATUSES = ("proposed", "confirmed", "rejected")


# ---------------------------------------------------------------- the cached index (static part of the package)

def _norm(text):
    return " ".join(str(text or "").lower().split())


_META_PERSON = ("name", "title", "role_or_relation", "maiden_or_other_name", "position")


def _clean_name_meta(v):
    """`name_meta` of a photograph payload: the structured record of the file name (people[] with title, relation, other name and position,
    is_group, group_label, event_or_subject, place, dates, catalog_ids, counters, folder_codes, notes, confidence). Returned as a small, typed
    dict with only non-empty fields and short strings; {} when there is nothing. The earlier typed list [{type, text}] is migrated."""
    if isinstance(v, list):
        old, v = v, {}
        for m in old[:8]:
            if isinstance(m, dict) and isinstance(m.get("text"), str) and m["text"].strip():
                key = {"catalog_id": "catalog_ids", "counter": "counters", "folder_code": "folder_codes"}.get(m.get("type"))
                if key:
                    v.setdefault(key, []).append(m["text"])
                elif m.get("type") == "year":
                    v.setdefault("dates", []).append({"text": m["text"], "kind": "year"})
                else:
                    v["notes"] = m["text"]
    if not isinstance(v, dict):
        return {}
    t = lambda x: x.strip()[:120] if isinstance(x, str) else ""      # noqa: E731
    out = {}
    people = []
    for p in (v.get("people") if isinstance(v.get("people"), list) else [])[:12]:
        if isinstance(p, dict):
            q = {k: t(p.get(k)) for k in _META_PERSON if t(p.get(k))}
            if p.get("uncertain") is True:
                q["uncertain"] = True
            if q:
                people.append(q)
    if people:
        out["people"] = people
    for k in ("group_label", "event_or_subject", "place", "notes", "variant_of"):
        if t(v.get(k)):
            out[k] = t(v[k])
    if v.get("is_group") is True:
        out["is_group"] = True
    if v.get("confidence") in ("medium", "low"):
        out["confidence"] = v["confidence"]
    ds = [{"text": t(d.get("text")), "kind": d.get("kind") if d.get("kind") in ("year", "range", "date") else "date"} for d in (v.get("dates") if isinstance(v.get("dates"), list) else [])[:8] if isinstance(d, dict) and t(d.get("text"))]
    if ds:
        out["dates"] = ds
    for k in ("catalog_ids", "counters", "folder_codes"):
        xs = [t(x) for x in (v.get(k) if isinstance(v.get(k), list) else [])[:8] if t(x)]
        if xs:
            out[k] = xs
    return out


class Index:
    """What does not change while a package is active: photographs (without the blind subset), face lookups, undirected photo links
    built from the neighbours table, and the 'group' (person by file name / album folder) of each photograph."""

    def __init__(self, conn, pid):
        self.pid = pid
        blind = {r["image_id"] for r in conn.execute("SELECT image_id FROM annotate_images WHERE package_id=? AND blind=1", (pid,))}
        self.images, self.face_image, self.face_box = {}, {}, {}
        for r in conn.execute("SELECT item_id, payload_json FROM items WHERE package_id=? AND task='image'", (pid,)):
            if r["item_id"] in blind:
                continue
            p = json.loads(r["payload_json"])
            iid = r["item_id"]
            faces = []
            for f in p.get("faces") or []:
                if isinstance(f, dict) and isinstance(f.get("id"), str):
                    faces.append(f)
                    self.face_image[f["id"]] = iid
                    self.face_box[f["id"]] = [f.get("x", 0), f.get("y", 0), f.get("w", 0), f.get("h", 0)]
            lead = str(p.get("lead") or "").strip()
            self.images[iid] = dict(sug_imgs={s.get("img") for f in faces for s in (f.get("sug") or []) if isinstance(s, dict)}, id=iid, file=str(p.get("file") or ""), lead=lead, album=str(p.get("album") or ""), album_label=album_label(str(p.get("album") or "")), album_meta=album_meta(str(p.get("album") or "")), name_meta=_clean_name_meta(p.get("name_meta")) if lead else {}, cat=str(p.get("cat") or ""),
                                    w=p.get("w"), h=p.get("h"), faces=faces, search=_norm(" ".join([str(p.get("search") or ""), str(p.get("file") or ""), lead, str(p.get("album") or ""), album_label(str(p.get("album") or ""))])))
        self.blind = blind
        for im in self.images.values():      # a suggestion that points only at a blind-subset photograph is not a suggestion here
            im["has_sug"] = any(i in self.images for i in im.pop("sug_imgs"))
        # undirected photo links; adj[a][b] = [(face_in_a, face_in_b, cos)] best first
        self.adj = defaultdict(lambda: defaultdict(list))
        seen = set()
        self.has_neighbors = False
        for r in conn.execute("SELECT face_id, nb_face_id, image_id, nb_image_id, cos FROM neighbors WHERE package_id=? ORDER BY cos DESC, face_id, nb_face_id", (pid,)):
            a, b = r["image_id"], r["nb_image_id"]
            self.has_neighbors = True
            if a not in self.images or b not in self.images or a == b:
                continue
            key = (r["face_id"], r["nb_face_id"]) if r["face_id"] < r["nb_face_id"] else (r["nb_face_id"], r["face_id"])
            if key in seen:
                continue
            seen.add(key)
            self.adj[a][b].append((r["face_id"], r["nb_face_id"], r["cos"]))
            self.adj[b][a].append((r["nb_face_id"], r["face_id"], r["cos"]))
        for a in self.adj:
            for b in self.adj[a]:
                self.adj[a][b].sort(key=lambda t: (-t[2], t[0], t[1]))
        self.sourced = {im for im in self.adj}      # photographs that have at least one link
        # groups: a person (same file-name lead) or, without a name, the album folder; nothing for photographs with neither
        self.group_of, self.groups = {}, {}
        for iid in sorted(self.images):
            im = self.images[iid]
            if im["lead"]:
                gid, kind, label = "p:" + _norm(im["lead"]), "person", im["lead"]
            elif im["album"]:
                gid, kind, label = "a:" + im["album"], "album", im["album_label"]
            else:
                continue
            g = self.groups.setdefault(gid, dict(id=gid, kind=kind, label=label, photos=[], albums=set()))
            g["photos"].append(iid)
            if im["album"]:
                g["albums"].add(im["album"])
            self.group_of[iid] = gid
        for g in self.groups.values():          # where the first photograph's largest face is, for a picture crop (read from the same non-blind images)
            g["focus"] = _focus(self.images[g["photos"][0]])
        self.gadj = defaultdict(lambda: defaultdict(list))
        for a, row in self.adj.items():
            ga = self.group_of.get(a)
            if ga is None:
                continue
            for b, links in row.items():
                gb = self.group_of.get(b)
                if gb is None or gb == ga or a > b:
                    continue
                lst = self.gadj[ga][gb]
                lst.extend(links)
                self.gadj[gb][ga] = lst              # same list object: the cosine is symmetric, only the face order differs
        for row in self.gadj.values():
            for lst in row.values():
                lst.sort(key=lambda t: (-t[2], t[0], t[1]))
        # known names for the name combobox: file-name leads exactly as written (whitespace normalised only; spelling variants stay separate
        # entries, aliases are decided by reviewers), counted over non-blind photographs only
        cnt = defaultdict(int)
        for im in self.images.values():
            nm = " ".join(im["lead"].split())
            if nm:
                cnt[nm] += 1
        self.names = [{"name": n, "count": c} for n, c in sorted(cnt.items(), key=lambda kv: (kv[0].lower(), kv[0]))]
        self.names_etag = '"%s"' % hashlib.sha256(json.dumps([self.pid, self.names], sort_keys=True).encode("utf-8")).hexdigest()[:24]
        # alphabetical order used by Browse
        self.order = sorted(self.images, key=lambda i: (self._sortkey(i), i))

    def _sortkey(self, iid):
        im = self.images[iid]
        return _norm(im["lead"] or im["file"])


def _index(request, conn, pkg):
    cache = getattr(request.app.state, "explore_cache", None)
    key = (pkg["package_id"], pkg["imported_at"], conn.execute("SELECT COUNT(*) AS n FROM neighbors WHERE package_id=?", (pkg["package_id"],)).fetchone()["n"])
    if cache is None or cache[0] != key:
        cache = (key, Index(conn, pkg["package_id"]))
        request.app.state.explore_cache = cache
    return cache[1]


def _package(conn):
    pkg = repo.active_package(conn)
    if pkg is None:
        raise ApiError(404, "no_package", "No review package has been imported.")
    return pkg


# ---------------------------------------------------------------- reviewers' answers to 'Same person?' pairs (per request)

class Answers:
    """{frozenset(face_a, face_b): {same: {user ids}, different: {...}, unsure: {...}}} over every reviewer."""

    def __init__(self, conn, pid):
        self.rec = {}
        rows = conn.execute("""SELECT json_extract(i.payload_json,'$.fa') AS fa, json_extract(i.payload_json,'$.fb') AS fb, d.decision AS dec, d.user_id AS uid
                               FROM decisions d JOIN items i ON i.package_id=d.package_id AND i.task=d.task AND i.item_id=d.item_id
                               WHERE d.package_id=? AND d.task='pair'""", (pid,)).fetchall()
        for r in rows:
            if not r["fa"] or not r["fb"] or r["dec"] == "skip":
                continue
            kind = r["dec"] if r["dec"] in ("same", "different") else "unsure"
            self.rec.setdefault(frozenset((r["fa"], r["fb"])), {"same": set(), "different": set(), "unsure": set()})[kind].add(r["uid"])

    def status(self, fa, fb):
        r = self.rec.get(frozenset((fa, fb)))
        if not r:
            return "proposed"
        s, d = len(r["same"]), len(r["different"])
        if s >= CONFIRM_MIN and d == 0:
            return "confirmed"
        if d >= CONFIRM_MIN and s == 0:
            return "rejected"
        return "proposed"

    def answer(self, fa, fb):
        return {"confirmed": "same", "rejected": "different"}.get(self.status(fa, fb), "none")

    def mine(self, fa, fb, uid):
        r = self.rec.get(frozenset((fa, fb)))
        if r:
            for k in ("same", "different", "unsure"):
                if uid in r[k]:
                    return "unsure" if k == "unsure" else k
        return "none"

    def link_status(self, links):
        """confirmed when any link is; rejected when none is confirmed and the strongest link is rejected; else proposed."""
        if not self.rec or not links:
            return "proposed"
        sts = [self.status(a, b) for a, b, _ in links]
        if "confirmed" in sts:
            return "confirmed"
        return "rejected" if sts[0] == "rejected" else "proposed"       # links are sorted best first

    def extra_links(self, conn, pid, idx):
        """Confirmed / rejected pairs that the neighbours table does not contain (the reviewers saw them in the 'Same person?' task)."""
        out = []
        for key, r in self.rec.items():
            if len(key) != 2:
                continue
            fa, fb = sorted(key)
            a, b = idx.face_image.get(fa), idx.face_image.get(fb)
            if a is None or b is None or a == b or self.status(fa, fb) == "proposed":
                continue
            if any(x[0] == fa and x[1] == fb or x[0] == fb and x[1] == fa for x in idx.adj.get(a, {}).get(b, [])):
                continue
            out.append((a, b, fa, fb))
        if not out:
            return out
        score = {}
        for r in conn.execute("SELECT json_extract(payload_json,'$.fa') AS fa, json_extract(payload_json,'$.fb') AS fb, json_extract(payload_json,'$.score') AS s FROM items WHERE package_id=? AND task='pair'", (pid,)):
            score[frozenset((r["fa"], r["fb"]))] = r["s"] if isinstance(r["s"], (int, float)) else 0.0
        return [(a, b, fa, fb, float(score.get(frozenset((fa, fb)), 0.0))) for a, b, fa, fb in out]


def _r2(x):
    return round(float(x) + 1e-9, 2)


# ---------------------------------------------------------------- shared small pieces

def _thumb(iid):
    return "/media/thumb/" + iid


def _name_fields(im):
    return {"name": im["lead"], "name_note": NAME_NOTE if im["lead"] else "", "file": im["file"], **({"name_meta": im["name_meta"]} if im["name_meta"] else {})}


def _face_focus(f):
    """Centre of one face box (percent of the picture) as {x, y}, or None."""
    try:
        x, y, w, h = float(f["x"]), float(f["y"]), float(f["w"]), float(f["h"])
    except (KeyError, TypeError, ValueError):
        return None
    return {"x": round(max(0.0, min(100.0, x + w / 2)), 1), "y": round(max(0.0, min(100.0, y + h / 2)), 1)}


def _focus(im):
    """Centre of the largest detected face as percentages of the picture ({x, y}), or None. Read from the same non-blind Index as every list, so it never
    describes a blind photograph; a picture grid uses it to crop around a person instead of a chair."""
    best = None
    for f in im.get("faces") or []:
        try:
            x, y, w, h = float(f["x"]), float(f["y"]), float(f["w"]), float(f["h"])
        except (KeyError, TypeError, ValueError):
            continue
        if w > 0 and h > 0 and (best is None or w * h > best[0]):
            best = (w * h, x + w / 2, y + h / 2)
    return None if best is None else {"x": round(max(0.0, min(100.0, best[1])), 1), "y": round(max(0.0, min(100.0, best[2])), 1)}


def _photo_summary(im):
    return {"id": im["id"], **_name_fields(im), "album": im["album"], "album_label": im["album_label"], **meta_field(im["album_meta"]), "thumb": _thumb(im["id"]), "focus": _focus(im)}


def _image_or_404(idx, image_id):
    im = idx.images.get(image_id[:100])
    if im is None:
        raise ApiError(404)          # unknown ids and blind-subset ids answer identically
    return im


# ---------------------------------------------------------------- browse

@router.get("/api/browse")
def browse(request: Request, q: str = Query("", max_length=100), album: str = Query("", max_length=200), cat: str = Query("", max_length=20),
           person: str = Query("", max_length=200), has_suggestions: int = Query(0, ge=0, le=1), offset: int = Query(0, ge=0, le=1000000),
           limit: int = Query(60, ge=1, le=200), conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    toks = _norm(q).split()[:8]
    pk = _norm(person)
    ids = []
    for iid in idx.order:
        im = idx.images[iid]
        if album and im["album"] != album:
            continue
        if cat and im["cat"] != cat:
            continue
        if pk and _norm(im["lead"]) != pk:
            continue
        if toks and not all(t in im["search"] for t in toks):
            continue
        if has_suggestions and not (iid in idx.sourced or im["has_sug"]):
            continue
        ids.append(iid)
    items = []
    for iid in ids[offset:offset + limit]:
        im = idx.images[iid]
        items.append({**_photo_summary(im), "cat": im["cat"], "n_faces": len(im["faces"]),
                      "has_suggestions": iid in idx.sourced or im["has_sug"]})
    albums, cats = defaultdict(int), defaultdict(int)
    n_no_album = 0
    for im in idx.images.values():
        if im["album"]:
            albums[im["album"]] += 1
        else:
            n_no_album += 1
        cats[im["cat"]] += 1
    return {"total": len(ids), "offset": offset, "limit": limit, "items": items, "has_similar": idx.has_neighbors, "name_note": NAME_NOTE,
            "albums": [{"name": k, "label": album_label(k), **meta_field(album_meta(k)), "count": v} for k, v in sorted(albums.items())], "no_album_count": n_no_album,
            "cats": [{"name": k, "count": v} for k, v in sorted(cats.items()) if k]}


@router.get("/api/browse/people")
def browse_people(request: Request, q: str = Query("", max_length=100), offset: int = Query(0, ge=0, le=1000000), limit: int = Query(60, ge=1, le=200),
                  conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """Names as they appear in file names (provisional), A to Z, with how many photographs carry each."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    toks = _norm(q).split()[:8]
    groups = [g for g in idx.groups.values() if g["kind"] == "person" and all(t in g["id"] for t in toks)]
    groups.sort(key=lambda g: (g["id"], g["id"]))
    out = []
    for g in groups[offset:offset + limit]:
        out.append({"key": g["id"][2:], "name": g["label"], "name_note": NAME_NOTE, "count": len(g["photos"]), "thumb": _thumb(g["photos"][0]), "focus": _focus(idx.images[g["photos"][0]]), "albums": sorted(g["albums"])[:3], "album_labels": [album_label(a) for a in sorted(g["albums"])[:3]], **metas_field([album_meta(a) for a in sorted(g["albums"])[:3]])})
    return {"total": len(groups), "offset": offset, "limit": limit, "items": out, "name_note": NAME_NOTE}


@router.get("/api/names")
def known_names(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """Display names with photograph counts for the name combobox. Read-only; names that occur only on blind-subset photographs are not
    listed and blind photographs are not counted. Variants of one spelling are NOT merged here. Revalidated with an ETag (304 without body);
    `private, no-cache` keeps it out of shared caches and makes the browser ask again each time."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    headers = {"Cache-Control": "private, no-cache", "Vary": "Cookie", "ETag": idx.names_etag}
    if idx.names_etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    body = json.dumps({"names": idx.names, "total": len(idx.names), "note": NAME_NOTE}, separators=(",", ":"))
    return Response(content=body, media_type="application/json", headers=headers)


@router.get("/api/browse/albums")
def browse_albums(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """'Family folders': the album folders of the collection and the names that appear in each. Context only: being in one folder does not
    say that people are related, or who they are."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    by = defaultdict(lambda: {"photos": [], "people": defaultdict(int)})
    for iid in idx.order:
        im = idx.images[iid]
        if not im["album"]:
            continue
        e = by[im["album"]]
        e["photos"].append(iid)
        if im["lead"]:
            e["people"][im["lead"]] += 1
    items = []
    for name in sorted(by):
        e = by[name]
        people = sorted(e["people"].items(), key=lambda kv: (_norm(kv[0]), kv[0]))
        items.append({"name": name, "label": album_label(name), **meta_field(album_meta(name)), "count": len(e["photos"]), "thumb": _thumb(e["photos"][0]), "focus": _focus(idx.images[e["photos"][0]]), "n_people": len(people),
                      "people": [{"name": n, "key": _norm(n), "count": c} for n, c in people[:60]], "people_truncated": len(people) > 60})
    n_in = sum(len(e["photos"]) for e in by.values())
    n_out = len(idx.images) - n_in
    return {"items": items, "name_note": NAME_NOTE, "in_album_count": n_in, "no_album_count": n_out,
            "note": "Photographs in one album folder were filed together. That is context only: it does not say the people are related or who they are.",
            "no_album_note": "%d of the %d photographs are not in any album folder." % (n_out, len(idx.images))}


# ---------------------------------------------------------------- photo detail

@router.get("/api/photo/{image_id}")
def photo(request: Request, image_id: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = _package(conn)
    pid = pkg["package_id"]
    idx = _index(request, conn, pkg)
    im = _image_or_404(idx, image_id)
    faces = []
    for f in im["faces"]:
        sugs = []
        for s in f.get("sug") or []:
            tgt = idx.images.get(s.get("img")) if isinstance(s, dict) else None
            if tgt is None:                 # a blind-subset or unknown supporting photograph is dropped, never named
                continue
            try:
                sc = _r2(float(s.get("score")))
            except (TypeError, ValueError):
                continue
            sugs.append({"image": _photo_summary(tgt), "person": str(s.get("name") or ""), "score": sc})
        n_sim = sum(1 for b in idx.adj.get(im["id"], {}).values() for l in b if l[0] == f["id"])
        faces.append({"id": f["id"], "x": f.get("x"), "y": f.get("y"), "w": f.get("w"), "h": f.get("h"), "detector_score": f.get("score"), "suggestions": sugs, "n_similar": n_sim})
    c = conn.execute("SELECT comment, flag, flag_note, flag_extra FROM comments WHERE user_id=? AND package_id=? AND image_id=?", (auth.uid, pid, im["id"])).fetchone()
    return {"id": im["id"], **_name_fields(im), "album": im["album"], "album_label": im["album_label"], **meta_field(im["album_meta"]), "cat": im["cat"], "w": im["w"], "h": im["h"], "thumb": _thumb(im["id"]),
            "faces": faces, "n_similar": len(idx.adj.get(im["id"], {})), "has_similar": idx.has_neighbors,
            "mine": {"comment": c["comment"], "flag": bool(c["flag"]), "flag_note": c["flag_note"], "flag_extra": c["flag_extra"]} if c else None,
            "similarity_note": SIMILAR_NOTE}


@router.get("/api/photo/{image_id}/similar")
def similar(request: Request, image_id: str, face: str = Query("", max_length=80), limit: int = Query(12, ge=1, le=40),
            conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """'More like this': the nearest faces in OTHER photographs, best first. A photograph is listed once (its best face pair) unless one face is asked for."""
    pkg = _package(conn)
    pid = pkg["package_id"]
    idx = _index(request, conn, pkg)
    im = _image_or_404(idx, image_id)
    own_faces = {f["id"] for f in im["faces"]}
    if face and face not in own_faces:
        raise ApiError(404)
    ans = Answers(conn, pid)
    cand = []                                    # (cos, source face, target face, target image)
    for b, links in idx.adj.get(im["id"], {}).items():
        for fa, fb, cos in links:
            if face and fa != face:
                continue
            cand.append((cos, fa, fb, b))
    for a, b, fa, fb, sc in ans.extra_links(conn, pid, idx):    # answered pairs the neighbours table does not hold
        for x, y, tgt in ((fa, fb, b), (fb, fa, a)):
            if x in own_faces and (not face or x == face) and tgt in idx.images and not any(c[1] == x and c[2] == y for c in cand):
                cand.append((sc, x, y, tgt))
    cand.sort(key=lambda c: (-c[0], c[1], c[2]))
    out, seen = [], set()
    for cos, fa, fb, b in cand:
        if not face:
            if b in seen:
                continue
            seen.add(b)
        tgt = idx.images.get(b)
        if tgt is None:
            continue
        out.append({"face_id": fa, "match_face_id": fb, "image": _photo_summary(tgt), "box": idx.face_box.get(fb), "score": _r2(cos), "cos": round(float(cos), 4),
                    "answer": ans.answer(fa, fb), "mine": ans.mine(fa, fb, auth.uid), "n_reviewers": _n_reviewers(ans, fa, fb)})
        if len(out) >= limit:
            break
    return {"image": _photo_summary(im), "face": face, "available": idx.has_neighbors, "items": out, "similarity_note": SIMILAR_NOTE, "name_note": NAME_NOTE}


def _n_reviewers(ans, fa, fb):
    r = ans.rec.get(frozenset((fa, fb)))
    return len(r["same"] | r["different"] | r["unsure"]) if r else 0


# ---------------------------------------------------------------- graph

class _View:
    """Adjacency of one level (photograph or group) with the reviewers' extra links laid over it."""

    def __init__(self, base, extra):
        self.base, self.extra = base, extra

    def nbrs(self, x):
        b = self.base.get(x)
        e = self.extra.get(x)
        if not e:
            return b or {}
        m = dict(b or {})
        for y, links in e.items():
            m[y] = sorted(list(m.get(y, [])) + links, key=lambda t: (-t[2], t[0], t[1]))
        return m


def extra_views(conn, pid, idx, ans):
    """(photograph level, group level) adjacency of the answered pairs that the neighbours table does not hold, for _View. Used by the graph
    and by the picture tree."""
    extra_p, extra_g = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(list))
    for a, b, fa, fb, sc in ans.extra_links(conn, pid, idx):
        extra_p[a][b].append((fa, fb, sc))
        extra_p[b][a].append((fb, fa, sc))
        ga, gb = idx.group_of.get(a), idx.group_of.get(b)
        if ga and gb and ga != gb:
            extra_g[ga][gb].append((fa, fb, sc))
            extra_g[gb][ga].append((fb, fa, sc))
    return extra_p, extra_g


def _edge_ok(ans, links, min_score, show):
    st = ans.link_status(links)
    if st not in show:
        return None
    best = links[0][2] if links else 0.0
    if st == "proposed" and best < min_score:
        return None
    return st


def _ego(view, ans, center, depth, min_score, show, allowed, cap):
    """Breadth-first neighbourhood of `center`. Returns (depth of each node, omitted count). Candidates are taken strongest link first."""
    seen = {center: 0}
    frontier = [center]
    omitted = 0
    for d in range(1, depth + 1):
        cand = {}
        for a in frontier:
            for b, links in view.nbrs(a).items():
                if b in seen or (allowed is not None and b not in allowed) or _edge_ok(ans, links, min_score, show) is None:
                    continue
                cand[b] = max(cand.get(b, -9.0), links[0][2])
        room = cap - len(seen)
        if depth == 2 and d == 1:
            room = min(room, max(MIN_NODES, cap // 3))      # keep room for the second ring
        ranked = sorted(cand, key=lambda b: (-cand[b], b))
        omitted += max(0, len(ranked) - max(0, room))
        take = ranked[:max(0, room)]
        for b in take:
            seen[b] = d
        frontier = take
        if not frontier:
            break
    return seen, omitted


def _edges(view, ans, nodes, min_score, show):
    out, ids = [], sorted(nodes)
    inn = set(ids)
    for a in ids:
        for b, links in view.nbrs(a).items():
            if b not in inn or a >= b:
                continue
            st = _edge_ok(ans, links, min_score, show)
            if st is None:
                continue
            out.append({"a": a, "b": b, "score": _r2(links[0][2]), "cos": round(float(links[0][2]), 4), "status": st, "n": len(links)})
    out.sort(key=lambda e: (e["status"] == "proposed", -e["score"], e["a"], e["b"]))     # reviewers' answers first: they survive the cap on lines
    return out


def _photo_node(im, depth, center):
    return {"id": im["id"], "kind": "photo", "label": im["lead"] or im["file"], "named": bool(im["lead"]), "name_note": NAME_NOTE if im["lead"] else "", "file": im["file"],
            "album": im["album"], "album_label": im["album_label"], **meta_field(im["album_meta"]), "thumb": _thumb(im["id"]), "focus": _focus(im), "n_faces": len(im["faces"]), "depth": depth, "center": center}


def _group_node(g, depth, center):
    return {"id": g["id"], "kind": g["kind"], "label": g["label"], "named": g["kind"] == "person", "name_note": NAME_NOTE if g["kind"] == "person" else "",
            "count": len(g["photos"]), "albums": sorted(g["albums"])[:3], "album_labels": [album_label(a) for a in sorted(g["albums"])[:3]], **metas_field([album_meta(a) for a in sorted(g["albums"])[:3]]), "thumb": _thumb(g["photos"][0]), "focus": g.get("focus"), "depth": depth, "center": center}


@router.get("/api/graph")
def graph(request: Request, center: str = Query("", max_length=220), depth: int = Query(1, ge=1, le=2), min_score: float = Query(0.0, ge=-1.0, le=1.0),
          album: str = Query("", max_length=200), show: str = Query("proposed,confirmed,rejected", max_length=60), limit: int = Query(MAX_NODES, ge=MIN_NODES, le=MAX_NODES),
          conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """center = a photograph id (photograph level), 'p:<name key>' or 'a:<album>' (group level), or empty (overview of groups).
    depth 1 or 2 rings around the centre; min_score hides weak PROPOSED lines (confirmed and rejected lines are always shown); album keeps
    to one album folder; show = comma list of proposed, confirmed, rejected. At most `limit` (<= 150) nodes; `truncated` says when more existed."""
    pkg = _package(conn)
    pid = pkg["package_id"]
    idx = _index(request, conn, pkg)
    ans = Answers(conn, pid)
    shown = {s for s in show.split(",") if s in STATUSES}
    if not shown:
        raise ApiError(422, "invalid_input", "show must name proposed, confirmed or rejected.")
    extra_p, extra_g = extra_views(conn, pid, idx, ans)
    out = {"center": center, "depth": depth, "min_score": min_score, "album": album, "show": sorted(shown), "available": idx.has_neighbors,
           "note": GRAPH_NOTE, "similarity_note": SIMILAR_NOTE, "name_note": NAME_NOTE, "max_nodes": limit}
    if center and ID_RE.match(center):
        im = _image_or_404(idx, center)
        view = _View(idx.adj, extra_p)
        allowed = {i for i, x in idx.images.items() if x["album"] == album} | {im["id"]} if album else None
        seen, omitted = _ego(view, ans, im["id"], depth, min_score, shown, allowed, limit)
        nodes = [_photo_node(idx.images[i], d, i == im["id"]) for i, d in sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))]
        edges = _edges(view, ans, seen, min_score, shown)
        level, total_avail = "photo", None
    else:
        view = _View(idx.gadj, extra_g)
        allowed = {gid for gid, g in idx.groups.items() if album in g["albums"]} if album else None
        if center:
            if center not in idx.groups or not (center.startswith("p:") or center.startswith("a:")):
                raise ApiError(404)
            seen, omitted = _ego(view, ans, center, depth, min_score, shown, (allowed | {center}) if allowed is not None else None, limit)
        else:
            degree = {}
            for gid in idx.groups:
                if allowed is not None and gid not in allowed:
                    continue
                n = sum(1 for o, links in view.nbrs(gid).items() if (allowed is None or o in allowed) and _edge_ok(ans, links, min_score, shown) is not None)
                if n:
                    degree[gid] = n
            ranked = sorted(degree, key=lambda g: (-degree[g], -len(idx.groups[g]["photos"]), g))
            omitted = max(0, len(ranked) - limit)
            seen = {g: 0 for g in ranked[:limit]}
        edges = _edges(view, ans, seen, min_score, shown)
        if not center:   # overview: a group that lost every line to the cap is not drawn on its own
            linked = {e["a"] for e in edges} | {e["b"] for e in edges}
            seen = {g: d for g, d in seen.items() if g in linked}
        nodes = [_group_node(idx.groups[g], d, g == center) for g, d in sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))]
        level = "group"
    truncated = omitted > 0 or len(edges) > MAX_EDGES
    if len(edges) > MAX_EDGES:
        edges = edges[:MAX_EDGES]
    by = {s: sum(1 for e in edges if e["status"] == s) for s in STATUSES}
    out.update(level=level, nodes=nodes, edges=edges, truncated=truncated, omitted_nodes=omitted,
               counts={"nodes": len(nodes), "edges": len(edges), "by_status": by}, confirm_min=CONFIRM_MIN)
    return out
