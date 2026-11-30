"""Tree views: the collection hierarchy, the 'looks closer to' picture tree and the family tree built only from reviewer-entered relationships.

GET    /api/hierarchy                 Collection > album folder > person (by file name) > photograph > face, one level per request (lazy), with counts.
GET    /api/tree/similar              'Looks closer to': the strongest similar photographs (or people) of a root, up to two levels, from the neighbours table.
GET    /api/tree/family               The family tree around one person: ONLY relationships that reviewers entered (confirmed or proposed).
GET    /api/relationships/people      People that have at least one entered relationship (a way to start the family tree page).
POST   /api/relationships             Enter (or change) MY statement about a relationship, or say that someone else's statement is wrong.
DELETE /api/relationships/{id}        Take back MY entry.

Rules that hold for every response here:
  * The blind annotation subset is invisible: the same Index as Browse is used (no blind photograph, no name, file name or album that exists only on
    blind photographs). A relationship that names a person who has no ordinary photograph is not shown and cannot be entered, and a note that
    mentions something that exists only on blind photographs is replaced before it is echoed.
  * Nothing here says who anyone is. A 'looks closer to' branch is the computer's proposal. A family link exists only because a reviewer entered
    it; it is 'confirmed' only when CONFIRM_MIN different reviewers agree and nobody disagrees (the rule of 'Same person?' answers), else 'proposed'.
    A relationship is NEVER inferred from face similarity, from a shared album folder or from a shared file name.
  * Other reviewers' source notes and names are never shown (counts only); the author sees their own note.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import Field

from cv_experiments import csvsafe
from review_server import repo
from review_server.album_names import album_label, album_meta, meta_field, metas_field
from review_server.db import tx
from review_server.deps import Auth, Model, admin, body, get_conn, reviewer
from review_server.errors import ApiError
from review_server.routes_explore import (CONFIRM_MIN, ID_RE, NAME_NOTE, SIMILAR_NOTE, Answers, _View, _edge_ok, _group_node, _image_or_404, _index,
                                          _norm, _package, _photo_node, _photo_summary, _thumb, extra_views)
from review_server.routes_explore import _focus, _face_focus

router = APIRouter()
admin_router = APIRouter(prefix="/api/admin")

TREE_NOTE = ("'Looks closer to' is the computer's proposal from how two faces look. It does not say who anyone is, and it says nothing about families. "
             "Names come from file names and are provisional.")
FAMILY_NOTE = ("Only relationships that reviewers entered are drawn here. They are never worked out from how faces look, from a shared album folder or from "
               "a shared file name. A line is 'confirmed' only when at least %d reviewers agree and nobody disagrees; until then it is 'proposed'." % CONFIRM_MIN)
HIER_NOTE = "Names come from file names (provisional). Album folders and names are context only: they do not say who is in a photograph or who is related."
KINDS = ("parent", "child", "spouse", "sibling")
MAX_PER_USER = 500          # relationships one reviewer may hold (their own rows: entries and disagreements)
MAX_FAMILY_NODES = 60
SHOW = ("proposed", "confirmed", "rejected")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
HIDDEN_NOTE = "(hidden: this note mentions something that is not available on this site)"


# ---------------------------------------------------------------- hierarchy (built once per package, from the same Index as Browse)

class Hier:
    """album folder -> person key -> photographs, all over non-blind photographs only (the Index never holds a blind one)."""

    def __init__(self, idx):
        self.idx = idx
        self.pos = {iid: n for n, iid in enumerate(idx.order)}
        self.albums = {}              # album name ('' = no folder) -> {'photos': [...], 'people': {key ('' = no name): [photos]}}
        for iid in idx.order:
            im = idx.images[iid]
            a = self.albums.setdefault(im["album"], {"photos": [], "people": {}})
            a["photos"].append(iid)
            a["people"].setdefault(_norm(im["lead"]), []).append(iid)
        self.n_people = len({k for a in self.albums.values() for k in a["people"] if k})
        self.n_faces = sum(len(im["faces"]) for im in idx.images.values())

    def faces(self, photos):
        return sum(len(self.idx.images[i]["faces"]) for i in photos)

    def album_names(self):
        return sorted((k for k in self.albums if k), key=lambda k: (_norm(k), k)) + ([""] if "" in self.albums else [])

    def person_label(self, key):
        g = self.idx.groups.get("p:" + key)
        return g["label"] if g else ""


def _hier(idx):
    h = getattr(idx, "_hier", None)
    if h is None:
        h = idx._hier = Hier(idx)
    return h


def _sample(h, photos, n=12):
    return [_photo_summary(h.idx.images[i]) for i in photos[:n]]


def _folder_node(h, name):
    a = h.albums[name]
    named = [k for k in a["people"] if k]
    return {"kind": "folder" if name else "nofolder", "key": "f:" + name, "label": album_label(name) or "(no album folder)", "album": name, "album_label": album_label(name), **meta_field(album_meta(name)),
            "count_people": len(named), "count_photos": len(a["photos"]), "count_faces": h.faces(a["photos"]),
            "count_unnamed": len(a["people"].get("", [])), "thumb": _thumb(a["photos"][0]), "focus": _focus(h.idx.images[a["photos"][0]]), "sample": _sample(h, a["photos"]),
            "query": {"level": "album", **({"album": name} if name else {"nofolder": 1})}}


def _person_node(h, album, key):
    photos = h.albums[album]["people"][key]
    label = h.person_label(key) if key else ""
    q = {"level": "person", **({"album": album} if album else {"nofolder": 1}), **({"person": key} if key else {"unnamed": 1})}
    return {"kind": "person" if key else "unnamed", "key": "p:%s␟%s" % (album, key), "label": label or "(no name in the file name)", "person": key, "album": album, "album_label": album_label(album), **meta_field(album_meta(album)),
            "named": bool(key), "name_note": NAME_NOTE if key else "", "count_photos": len(photos), "count_faces": h.faces(photos), "thumb": _thumb(photos[0]), "focus": _focus(h.idx.images[photos[0]]),
            "sample": _sample(h, photos), "query": q, "graph_id": "p:" + key if key else ""}


def _photo_child(h, iid):
    im = h.idx.images[iid]
    return {"kind": "photo", "key": iid, "id": iid, "label": im["file"] or iid, "name": im["lead"], "name_note": NAME_NOTE if im["lead"] else "", "file": im["file"], **({"name_meta": im["name_meta"]} if im["name_meta"] else {}),
            "album": im["album"], "album_label": im["album_label"], **meta_field(im["album_meta"]), "count_faces": len(im["faces"]), "thumb": _thumb(iid), "focus": _focus(im), "query": {"level": "photo", "image": iid}}


def _face_child(h, im, n, f):
    n_sim = sum(1 for b in h.idx.adj.get(im["id"], {}).values() for l in b if l[0] == f["id"])
    return {"kind": "face", "key": f["id"], "id": f["id"], "image": im["id"], "index": n + 1, "label": "Face %d" % (n + 1), "leaf": True,
            "box": {"x": f.get("x"), "y": f.get("y"), "w": f.get("w"), "h": f.get("h")}, "n_similar": n_sim, "thumb": _thumb(im["id"]), "focus": _face_focus(f)}


@router.get("/api/hierarchy")
def hierarchy(request: Request, level: Literal["root", "album", "person", "photo"] = Query("root"), album: str = Query("", max_length=200),
              nofolder: int = Query(0, ge=0, le=1), person: str = Query("", max_length=200), unnamed: int = Query(0, ge=0, le=1),
              image: str = Query("", max_length=100), offset: int = Query(0, ge=0, le=100000), limit: int = Query(200, ge=1, le=500),
              conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """One level of the tree: `node` (the parent with its counts) and `children` (with counts and a `query` that opens the next level).
    Order is A to Z (no-folder and no-name last); photographs follow the Browse order. An unknown folder, name or photograph (a blind one too)
    answers 404."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    h = _hier(idx)
    out = {"level": level, "note": HIER_NOTE, "name_note": NAME_NOTE, "offset": offset, "limit": limit}
    if level == "root":
        names = h.album_names()
        node = {"kind": "root", "key": "root", "label": "Collection", "count_folders": len([n for n in names if n]), "count_people": h.n_people,
                "count_photos": len(idx.images), "count_faces": h.n_faces, "has_nofolder": "" in h.albums,
                "count_nofolder_photos": len(h.albums[""]["photos"]) if "" in h.albums else 0}
        kids = [_folder_node(h, n) for n in names[offset:offset + limit]]
        total = len(names)
    elif level == "album":
        if not album and not nofolder:
            raise ApiError(404)
        name = "" if nofolder else album
        if name not in h.albums:
            raise ApiError(404)
        node = _folder_node(h, name)
        keys = sorted((k for k in h.albums[name]["people"] if k), key=lambda k: (k, k)) + ([""] if "" in h.albums[name]["people"] else [])
        kids = [_person_node(h, name, k) for k in keys[offset:offset + limit]]
        total = len(keys)
    elif level == "person":
        if not album and not nofolder:
            raise ApiError(404)
        name = "" if nofolder else album
        key = "" if unnamed else _norm(person)
        if name not in h.albums or key not in h.albums[name]["people"] or (not key and not unnamed):
            raise ApiError(404)
        node = _person_node(h, name, key)
        photos = h.albums[name]["people"][key]
        kids = [_photo_child(h, i) for i in photos[offset:offset + limit]]
        total = len(photos)
    else:
        if not ID_RE.match(image):
            raise ApiError(404)
        im = _image_or_404(idx, image)
        node = _photo_child(h, im["id"])
        kids = [_face_child(h, im, n, f) for n, f in enumerate(im["faces"])][offset:offset + limit]
        total = len(im["faces"])
    out.update(node=node, children=kids, total=total)
    return out


# ---------------------------------------------------------------- 'looks closer to' (picture tree)

def _norm_root(idx, root):
    """('photo', image id) or ('person', 'p:<key>'); ApiError 404 for anything else (a blind photograph too)."""
    root = root.strip()
    if root[:2].lower() == "p:":
        gid = "p:" + _norm(root[2:])
        g = idx.groups.get(gid)
        if g is None or g["kind"] != "person":
            raise ApiError(404)
        return "person", gid
    if not ID_RE.match(root):
        raise ApiError(404)
    return "photo", _image_or_404(idx, root)["id"]


def _link_info(ans, links):
    st = ans.link_status(links)
    return {"score": round(float(links[0][2]) + 1e-9, 2), "cos": round(float(links[0][2]), 4), "status": st, "n": len(links)}


@router.get("/api/tree/similar")
def tree_similar(request: Request, root: str = Query("", max_length=220), branches: int = Query(5, ge=1, le=8), sub: int = Query(3, ge=0, le=5),
                 depth: int = Query(2, ge=1, le=2), min_score: float = Query(0.0, ge=-1.0, le=1.0), rejected: int = Query(0, ge=0, le=1),
                 conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """Root = a photograph id or 'p:<name>'. Each branch is one of the strongest similar photographs (or people), strongest first, with the
    similarity as a PROPOSAL (`link.score`, `link.status`). Level two follows the same rule below each branch (`sub` per branch). A node appears
    once in the whole tree, and a root is never offered as its own branch. Photographs of the same-photograph / near-duplicate groups are not
    in the neighbours table at all (excluded when it is built); pairs reviewers marked 'different' are left out unless `rejected=1`."""
    pkg = _package(conn)
    pid = pkg["package_id"]
    idx = _index(request, conn, pkg)
    kind, rid = _norm_root(idx, root)
    ans = Answers(conn, pid)
    extra_p, extra_g = extra_views(conn, pid, idx, ans)
    shown = {"proposed", "confirmed"} | ({"rejected"} if rejected else set())
    if kind == "photo":
        view = _View(idx.adj, extra_p)
        mk = lambda i: _photo_node(idx.images[i], 0, False)
        ok = lambda i: i in idx.images
    else:
        view = _View(idx.gadj, extra_g)
        mk = lambda i: _group_node(idx.groups[i], 0, False)
        ok = lambda i: idx.groups[i]["kind"] == "person"
    seen = {rid}

    def grow(parent_id, n, level):
        cand = []
        for b, links in view.nbrs(parent_id).items():
            if b in seen or not ok(b) or _edge_ok(ans, links, min_score, shown) is None:
                continue
            cand.append((links[0][2], b, links))
        cand.sort(key=lambda t: (-t[0], t[1]))
        out = []
        for cos, b, links in cand[:n]:
            seen.add(b)
            node = mk(b)
            node.update(depth=level, link=_link_info(ans, links), children=[])
            out.append(node)
        return out

    top = grow(rid, branches, 1)
    if depth >= 2 and sub:
        for node in top:
            node["children"] = grow(node["id"], sub, 2)
    rn = mk(rid)
    rn.update(depth=0, center=True, children=top)
    return {"root": rn, "kind": kind, "depth": depth, "branches": branches, "sub": sub, "available": idx.has_neighbors, "count": len(seen),
            "note": TREE_NOTE, "similarity_note": SIMILAR_NOTE, "name_note": NAME_NOTE, "confirm_min": CONFIRM_MIN}


# ---------------------------------------------------------------- relationships

def canonical(kind, a, b):
    """A child entry is the parent entry the other way round; spouse and sibling do not have a direction. Returns (kind, a, b)."""
    if kind == "child":
        return "parent", b, a
    if kind in ("spouse", "sibling") and a > b:
        return kind, b, a
    return kind, a, b


def canon_str(kind, a, b):
    return json.dumps([kind, a, b], ensure_ascii=False, separators=(",", ":"))


def link_id(canon):
    return hashlib.sha1(canon.encode("utf-8")).hexdigest()[:16]


def rel_status(n_agree, n_disagree):
    """The 'Same person?' rule: confirmed with at least CONFIRM_MIN agreeing reviewers and nobody disagreeing; rejected the other way round."""
    if n_agree >= CONFIRM_MIN and n_disagree == 0:
        return "confirmed"
    if n_disagree >= CONFIRM_MIN and n_agree == 0:
        return "rejected"
    return "proposed"


class Rels:
    """Every entered relationship, grouped by canon, with each viewer-independent count; `visible` limits to people with an ordinary photograph."""

    def __init__(self, conn, idx, uid):
        self.idx, self.uid = idx, uid
        self.by = {}
        for r in conn.execute("SELECT id, key_a, key_b, kind, canon, stance, entered_by, source_note FROM relationships ORDER BY id"):
            kind, a, b = canonical(r["kind"], r["key_a"], r["key_b"])
            e = self.by.setdefault(r["canon"], {"canon": r["canon"], "kind": kind, "a": a, "b": b, "agree": {}, "disagree": {}})
            e["agree" if r["stance"] == "agree" else "disagree"][r["entered_by"]] = r

    def known(self, key):
        g = self.idx.groups.get("p:" + key)
        return g is not None and g["kind"] == "person"

    def label(self, key):
        return self.idx.groups["p:" + key]["label"]

    def links(self):
        """Visible links, stable order (kind, then names)."""
        out = []
        for e in self.by.values():
            if not (self.known(e["a"]) and self.known(e["b"])):
                continue
            out.append(self.describe(e))
        out.sort(key=lambda d: (d["kind"], d["a"], d["b"]))
        return out

    def describe(self, e, hidden_words=()):
        na, nd = len(e["agree"]), len(e["disagree"])
        mine = e["agree"].get(self.uid) or e["disagree"].get(self.uid)
        note = mine["source_note"] if mine else ""
        if note and any(w in note.lower() for w in hidden_words):
            note = HIDDEN_NOTE
        others = sum(1 for u, r in e["agree"].items() if u != self.uid and r["source_note"])
        return {"id": link_id(e["canon"]), "a": e["a"], "b": e["b"], "a_label": self.label(e["a"]), "b_label": self.label(e["b"]), "kind": e["kind"],
                "status": rel_status(na, nd), "n_agree": na, "n_disagree": nd, "need": CONFIRM_MIN,
                "mine": ("agree" if self.uid in e["agree"] else "disagree") if mine else "none", "my_id": mine["id"] if mine else None, "my_note": note, "other_notes": others}


def _blind_words(conn, idx):
    """Lower-case ids, file names, names and albums that belong ONLY to blind photographs (kept on the cached Index)."""
    w = getattr(idx, "_blind_words", None)
    if w is None:
        non_files = {im["file"] for im in idx.images.values()}
        non_leads = {_norm(im["lead"]) for im in idx.images.values()}
        non_albums = {im["album"] for im in idx.images.values()}
        w = set()
        for iid in idx.blind:
            w.add(iid.lower())
            row = conn.execute("SELECT payload_json FROM items WHERE package_id=? AND task='image' AND item_id=?", (idx.pid, iid)).fetchone()
            if row is None:
                continue
            p = json.loads(row["payload_json"])
            f, ld, al = str(p.get("file") or ""), _norm(p.get("lead")), str(p.get("album") or "")
            if f and f not in non_files:
                w.add(f.lower())
            if ld and ld not in non_leads:
                w.add(ld)
            if al and al not in non_albums:
                w.add(al.lower())
        w = idx._blind_words = frozenset(x for x in w if len(x) >= 3)
    return w


def _person_key(idx, name, rels):
    key = _norm(name)
    if not key or not rels.known(key):
        raise ApiError(422, "unknown_person", "Choose a name from the list of known names.")
    return key


def _person_node_fam(rels, h, key, gen, root):
    g = rels.idx.groups["p:" + key]
    return {"key": key, "id": "p:" + key, "label": g["label"], "name_note": NAME_NOTE, "count": len(g["photos"]), "thumb": _thumb(g["photos"][0]), "focus": _focus(rels.idx.images[g["photos"][0]]),
            "generation": gen, "root": root}


@router.get("/api/relationships/people")
def relationship_people(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    rels = Rels(conn, idx, auth.uid)
    cnt = defaultdict(lambda: {"confirmed": 0, "proposed": 0})
    for d in rels.links():
        if d["status"] in ("confirmed", "proposed"):
            for k in (d["a"], d["b"]):
                cnt[k][d["status"]] += 1
    items = [{"key": k, "id": "p:" + k, "name": rels.label(k), "name_note": NAME_NOTE, "thumb": _thumb(idx.groups["p:" + k]["photos"][0]), "focus": _focus(idx.images[idx.groups["p:" + k]["photos"][0]]), **v}
             for k, v in sorted(cnt.items(), key=lambda kv: (kv[0], kv[0]))]
    return {"items": items[:300], "total": len(items), "note": FAMILY_NOTE, "confirm_min": CONFIRM_MIN, "name_note": NAME_NOTE}


@router.get("/api/tree/family")
def tree_family(request: Request, root: str = Query("", max_length=220), depth: int = Query(3, ge=1, le=4), show: str = Query("proposed,confirmed", max_length=60),
                conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """The people connected to `root` (a name, as written in the list of known names) by entered relationships, at most `depth` steps away.
    `generation` is relative to the root (parents -1, children +1); `conflict` marks a link that does not fit the generations of the others."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    rels = Rels(conn, idx, auth.uid)
    shown = {s for s in show.split(",") if s in SHOW}
    if not shown:
        raise ApiError(422, "invalid_input", "show must name proposed, confirmed or rejected.")
    key = _norm(root[2:] if root[:2].lower() == "p:" else root)
    if not key or not rels.known(key):
        raise ApiError(404)
    words = _blind_words(conn, idx)
    links = [d for d in (rels.describe(e, words) for e in rels.by.values() if rels.known(e["a"]) and rels.known(e["b"])) if d["status"] in shown]
    links.sort(key=lambda d: (d["status"] != "confirmed", d["kind"], d["a"], d["b"]))
    adj = defaultdict(list)
    for d in links:
        adj[d["a"]].append(d)
        adj[d["b"]].append(d)
    gen, order, frontier, omitted = {key: 0}, [key], [key], 0
    for _ in range(depth):
        nxt = []
        for u in frontier:
            for d in adj.get(u, []):
                v = d["b"] if d["a"] == u else d["a"]
                if v in gen:
                    continue
                if len(gen) >= MAX_FAMILY_NODES:
                    omitted += 1
                    continue
                step = 0 if d["kind"] != "parent" else (1 if u == d["a"] else -1)       # a is the parent of b: the child is one generation later
                gen[v] = gen[u] + step
                order.append(v)
                nxt.append(v)
        frontier = nxt
        if not frontier:
            break
    out_links = []
    for d in links:
        if d["a"] in gen and d["b"] in gen:
            expect = {"parent": 1}.get(d["kind"], 0)
            d = dict(d, conflict=gen[d["b"]] - gen[d["a"]] != expect)
            out_links.append(d)
    nodes = [_person_node_fam(rels, _hier(idx), k, gen[k], k == key) for k in order]
    by = {s: sum(1 for d in out_links if d["status"] == s) for s in SHOW}
    return {"root": "p:" + key, "depth": depth, "show": sorted(shown), "people": nodes, "links": out_links, "truncated": omitted > 0, "omitted_people": omitted,
            "counts": {"people": len(nodes), "links": len(out_links), "by_status": by}, "note": FAMILY_NOTE, "confirm_min": CONFIRM_MIN, "name_note": NAME_NOTE}


class RelIn(Model):
    person_a: str = Field(min_length=1, max_length=200)
    person_b: str = Field(min_length=1, max_length=200)
    kind: Literal["parent", "child", "spouse", "sibling"]
    note: str = Field("", max_length=300)
    stance: Literal["agree", "disagree"] = "agree"


@router.post("/api/relationships")
def put_relationship(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer), data: RelIn = Depends(body(RelIn))):
    """'Person A is the <kind> of person B' (a parent entry: A is the parent of B; a child entry: A is the child of B). Both names must be known names
    (people with an ordinary photograph). One entry per reviewer and relationship: entering it again changes the note or the stance. 'disagree' is
    only possible when someone else has entered the same relationship."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    rels = Rels(conn, idx, auth.uid)
    a, b = _person_key(idx, data.person_a, rels), _person_key(idx, data.person_b, rels)
    if a == b:
        raise ApiError(422, "same_person", "Choose two different people.")
    if _CTRL.search(data.note) or "\n" in data.note or "\r" in data.note:
        raise ApiError(422, "invalid_input", "Invalid characters in the note.")
    note = " ".join(data.note.split())
    ck, ca, cb = canonical(data.kind, a, b)
    canon = canon_str(ck, ca, cb)
    now = repo.iso(auth.clock())
    with tx(conn):
        mine = conn.execute("SELECT id FROM relationships WHERE entered_by=? AND canon=?", (auth.uid, canon)).fetchone()
        if mine is None and conn.execute("SELECT COUNT(*) AS n FROM relationships WHERE entered_by=?", (auth.uid,)).fetchone()["n"] >= MAX_PER_USER:
            raise ApiError(422, "limit_reached", "You have entered the most relationships allowed. Remove some first.")
        if data.stance == "disagree":
            others = conn.execute("SELECT COUNT(*) AS n FROM relationships WHERE canon=? AND stance='agree' AND entered_by<>?", (canon, auth.uid)).fetchone()["n"]
            if not others:
                raise ApiError(422, "nothing_to_disagree_with", "Nobody has entered that relationship, so there is nothing to disagree with.")
        if mine is None:
            conn.execute("""INSERT INTO relationships(key_a, key_b, kind, canon, stance, entered_by, source_note, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                         (a, b, data.kind, canon, data.stance, auth.uid, note, now, now))
            rid = conn.execute("SELECT last_insert_rowid() AS n").fetchone()["n"]
        else:
            rid = mine["id"]
            conn.execute("UPDATE relationships SET key_a=?, key_b=?, kind=?, stance=?, source_note=?, updated_at=? WHERE id=?", (a, b, data.kind, data.stance, note, now, rid))
        repo.audit(conn, auth.clock, auth.username, "relationship_set", {"id": rid, "kind": data.kind, "stance": data.stance}, auth.ip)
    rels = Rels(conn, idx, auth.uid)
    return {"link": rels.describe(rels.by[canon], _blind_words(conn, idx))}


@router.delete("/api/relationships/{rel_id}")
def delete_relationship(rel_id: int, request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """Take back my own entry (another reviewer's entry, or an unknown id, answers 404)."""
    if rel_id < 1 or rel_id > 2 ** 62:
        raise ApiError(404)
    with tx(conn):
        row = conn.execute("SELECT id FROM relationships WHERE id=? AND entered_by=?", (rel_id, auth.uid)).fetchone()
        if row is None:
            raise ApiError(404)
        conn.execute("DELETE FROM relationships WHERE id=?", (rel_id,))
        repo.audit(conn, auth.clock, auth.username, "relationship_removed", {"id": rel_id}, auth.ip)
    return {"ok": True, "id": rel_id}


# ---------------------------------------------------------------- admin export of the entered relationships

REL_COLUMNS = ["person_a", "person_b", "kind", "status", "agree", "disagree", "stance", "entered_by", "created_at", "note"]
_STATUS_ORDER = {"confirmed": 0, "proposed": 1, "rejected": 2}


def relationship_rows(conn, idx):
    """One row per ENTRY (one reviewer's statement or disagreement), carrying the relationship's status and counts. Admin export only.
    Same visibility rule as every other response: a row that names a person without an ordinary photograph (a name that exists only on
    blind photographs, or an old row) is left out, and a note that mentions something that exists only on blind photographs is replaced.
    A `child` entry is shown as the parent link the other way round (person_a is the parent), like the family tree draws it."""
    rels = Rels(conn, idx, 0)
    words = _blind_words(conn, idx)
    rows = []
    q = """SELECT r.id, r.key_a, r.key_b, r.kind, r.canon, r.stance, r.source_note, r.created_at, u.username
           FROM relationships r JOIN users u ON u.id=r.entered_by ORDER BY r.id"""
    for r in conn.execute(q):
        kind, a, b = canonical(r["kind"], r["key_a"], r["key_b"])
        e = rels.by.get(r["canon"])
        if e is None or not (rels.known(a) and rels.known(b)):
            continue
        note = r["source_note"]
        if note and any(w in note.lower() for w in words):
            note = HIDDEN_NOTE
        rows.append({"person_a": rels.label(a), "person_b": rels.label(b), "kind": kind, "status": rel_status(len(e["agree"]), len(e["disagree"])),
                     "agree": len(e["agree"]), "disagree": len(e["disagree"]), "stance": r["stance"], "entered_by": r["username"],
                     "created_at": r["created_at"], "note": note, "_id": r["id"]})
    rows.sort(key=lambda d: (_STATUS_ORDER[d["status"]], d["kind"], _norm(d["person_a"]), _norm(d["person_b"]), d["created_at"], d["_id"]))
    return rows


def relationships_csv(rows):
    """Always the Excel-safe variant (cv_experiments/csvsafe.py): first line `# excel_safe=1`, every cell that starts with = + - @ TAB CR LF or a quote
    gets one leading quote. There is no raw variant: nothing reads this file but a person with a spreadsheet."""
    buf = io.StringIO()
    buf.write(csvsafe.MARKER + "\n")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(REL_COLUMNS)
    for d in rows:
        w.writerow(csvsafe.protect_row(d[c] for c in REL_COLUMNS))
    return buf.getvalue()


@admin_router.get("/relationships.csv")
def export_relationships(request: Request, conn=Depends(get_conn), auth: Auth = Depends(admin)):
    """Admins only. Columns: person_a, person_b, kind, status (confirmed|proposed|rejected), agree, disagree, stance, entered_by (username),
    created_at, note. Contains usernames and what reviewers typed: keep it private. Audited (row count only)."""
    pkg = _package(conn)
    idx = _index(request, conn, pkg)
    rows = relationship_rows(conn, idx)
    with tx(conn):
        repo.audit(conn, auth.clock, auth.username, "relationships_export", {"rows": len(rows), "package_id": pkg["package_id"]}, auth.ip)
    return Response(relationships_csv(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="relationships-%s-excel-safe.csv"' % pkg["package_id"], "Cache-Control": "no-store"})
