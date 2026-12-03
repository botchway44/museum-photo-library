"""Verified labels (task A7): ONE answer key from all reviewer output (pure logic, no I/O except the readers/writers named below).

Inputs (all optional): review exports (pairs, 'Is the name right?', aliases, same-photograph), face-labelling exports of the web app
(per-user annotation CSVs, the combined CSV, the suggestion log), filename leads (people_leads.csv) and typed captions
(caption_names.csv). Rules, in one place (docs/reference/VERIFIED_LABELS.md repeats them in plain language):

* A vote = one reviewer's identity for one face: a name typed in a face annotation (annotation_typed), an accepted suggestion
  (annotation_accepted), 'Is the name right?' confirm/correct (reviewer_label), or a 'Same person?' answer against a face whose
  identity is known (reviewer_pair, second pass, one round only). One reviewer = one vote per face; votes with certainty 'uncertain' are ignored.
* verified: >= 2 DISTINCT reviewers give the same person after aliases. verified_by_source: exactly 1 reviewer plus an agreeing file-name
  or typed-caption name, none contradicting, and the agreement does not depend on an auto (provisional) alias.
  conflict: reviewers name different people (never used). single_reviewer: one vote, nothing agrees. unverified: only a lead, no vote.
  flagged_reviewer: the only support is accepted-suggestion answers of a reviewer who accepted a CONTROL suggestion (weight 0).
* museum_filename (decision of the project owner): a person name read from a photograph's FILE NAME was written on purpose by the museum, so it is an
  ACCEPTED label with its own provenance ("filename, by the museum"), never presented as reviewer-verified and never as model output. It applies to a
  clean single-person lead only (an ambiguous 'Possibly' / '?' / 'or' lead is never accepted), to the only face of a photograph or to the face a reviewer
  chose in Face labelling by accepting the file-name suggestion on it (that tap picks the face; it is NOT an identity vote), and never to a blind-subset
  image. A reviewer's own different name or a 'wrong' answer on it keeps the face out. No claim is made that the name is correct: it is museum-written and
  unchecked by us. ACCEPTED = GOOD + museum_filename; the `label_source` column says which.
* Faces any reviewer marked unassessable are left out of the table. Blind-mode annotations never carry suggestion answers.
* Aliases: rejected pair > confirmed > manual > auto (provisional). An auto alias alone never makes verified_by_source.
* independent_status: the same decision using only evidence that does not come from the model (accepted 'looks_like' suggestions and
  'Same person?' answers about model suggestions are excluded). Recognition accuracy is evaluated on those faces only (otherwise circular).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

from cv_experiments import csvsafe
from cv_experiments import linking as L
from cv_experiments import people as P
from cv_experiments import review_merge as RM
from cv_experiments.review_build import reviewer_key

VERSION = "verified-labels-v1"
EVIDENCE = ("filename", "caption_typed", "reviewer_label", "reviewer_pair", "annotation_typed", "annotation_accepted")
STATUSES = ("verified", "verified_by_source", "museum_filename", "conflict", "single_reviewer", "flagged_reviewer", "unverified")
GOOD = ("verified", "verified_by_source")                 # reviewer-involved
ACCEPTED = GOOD + ("museum_filename",)                      # every face that counts as labelled; museum_filename = museum-written from the file name, unchecked by us
LABEL_SOURCES = ("museum_filename", "reviewer+museum_filename", "reviewer")
CERT_RANK = {"uncertain": 0, "probable": 1, "certain": 2}
ALIAS_RANK = {"none": 0, "manual": 1, "confirmed": 2, "auto": 3}  # 'worst case' reliance, reported per face
CONTROL_PROVS = ("ctrl_low", "ctrl_name")
SUGGESTION_PROVS = ("sug_unid", "sug_ident")
PROTECTED_NAMES = {"person_aliases.csv", "person_aliases_confirmed.csv", "person_aliases_auto.csv", "person_aliases_rejected.csv", "dup_decisions.csv",
                   "same_photo_pairs.csv", "same_photo_confirmed.csv", "people_leads.csv", "caption_names.csv", "manifest.csv", "face_suggestions.csv",
                   "dup_candidates.csv", "embeddings.npy", "embeddings_index.csv"}

FACE_COLUMNS = ["face_id", "image_id", "person_key", "display_name", "evidence_sources", "n_reviewers", "n_agree", "n_disagree", "status", "certainty",
                "set", "first_ts", "last_ts", "independent_status", "alias_status", "pair_anchor", "n_flagged", "filename_key", "caption_key", "candidate_keys", "label_source"]
PAIR_COLUMNS = ["pair_id", "face_a", "face_b", "image_a", "image_b", "group_a", "group_b", "verdict", "status", "basis", "n_reviewers", "n_same",
                "n_different", "person_key", "prov", "rank", "score", "score_bin", "n_collapsed"]
RELIABILITY_COLUMNS = ["reviewer_id", "flagged", "n_face_votes", "n_label_judgments", "n_pair_judgments", "n_pair_control_judged", "n_pair_control_same",
                       "n_suggestion_answers", "n_control_answers", "n_control_accepted", "control_accept_rate", "n_overlap_faces", "n_agree_faces",
                       "pct_agree_faces", "n_kappa_pairs_computed", "n_kappa_pairs_refused", "mean_kappa"]
AGREEMENT_COLUMNS = ["reviewer_a", "reviewer_b", "items", "n_overlap", "n_agree", "pct_agreement", "kappa", "note"]
ANSWER_COLUMNS = ["reviewer_id", "flagged", "set", "image_id", "face_id", "shown_keys", "accepted_key", "accepted_source", "action", "control",
                  "top_score", "score_band", "has_filename_lead"]
GALLERY_COLUMNS = ["person_key", "display_name", "kind", "image_ids", "source", "album", "face_ids", "n_faces", "n_independent_faces"]


# ---------------------------------------------------------------- aliases

def _read_pairs(path):
    out = []
    if path and Path(path).exists():
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                a, c = (r.get("alias_key") or "").strip().lower(), (r.get("canonical_key") or "").strip().lower()
                st = (r.get("status") or "").strip().lower()
                if a and c and a != c:
                    out.append((a, c, st))
    return out


class AliasMap:
    """Precedence: rejected pair > confirmed > manual > auto. resolve(key) -> (canonical, status) where status is the WORST
    (auto > confirmed > manual > none) status of the edges followed. allow_auto=False ignores the auto layer."""

    def __init__(self, manual=(), confirmed=(), auto=(), rejected=()):
        self.rejected = {frozenset(p) for p in rejected}
        self.edges, self.dropped = {}, Counter()
        for status, layer in (("confirmed", confirmed), ("manual", manual), ("auto", auto)):
            for a, c in layer:
                if frozenset((a, c)) in self.rejected:
                    self.dropped["rejected_" + status] += 1
                elif a in self.edges:
                    self.dropped["shadowed_" + status] += 1
                else:
                    self.edges[a] = (c, status)

    def resolve(self, key, allow_auto=True):
        key = (key or "").strip().lower()
        seen, status = {key}, "none"
        while key in self.edges:
            nxt, st = self.edges[key]
            if st == "auto" and not allow_auto:
                break
            if nxt in seen:  # cycle: stop, do not loop
                self.dropped["cycle"] += 1
                break
            seen.add(nxt)
            key = nxt
            if ALIAS_RANK[st] > ALIAS_RANK[status]:
                status = st
        return key, status


def load_alias_map(manual=None, confirmed=None, auto=None, rejected=None, use_confirmed=True, use_auto=True):
    """-> (AliasMap, report). report lists which file was used, how many rows, so the output can say it."""
    rep = {}
    def rows(name, path, take=True):
        pr = _read_pairs(path) if take else []
        rep[name] = dict(path=str(path) if path else "", exists=bool(path and Path(path).exists()), used=bool(take and path and Path(path).exists()), rows=len(pr))
        return pr
    man = rows("person_aliases", manual)
    con = rows("person_aliases_confirmed", confirmed, use_confirmed)
    aut_all = rows("person_aliases_auto", auto, use_auto)
    aut = [(a, c) for a, c, st in aut_all if st in ("", "provisional")]
    rep["person_aliases_auto"]["rows_provisional"] = len(aut)
    rej = [(a, c) for a, c, _ in rows("person_aliases_rejected", rejected)]
    m = AliasMap([(a, c) for a, c, _ in man], [(a, c) for a, c, _ in con], aut, rej)
    rep["dropped"] = dict(m.dropped)
    return m, rep


# ---------------------------------------------------------------- readers

def read_wide(path):
    """Any CSV of this project -> (meta, fieldnames, rows); leading '# k=v' lines honoured, Excel-safe quotes removed only when declared."""
    text = Path(path).read_text(encoding="utf-8-sig")
    meta, body = csvsafe.split_header(text)
    fix = csvsafe.unprotect if csvsafe.is_safe(meta) else (lambda v: v)
    rd = csv.DictReader(io.StringIO(body, newline=""))
    rows = [{k: fix(v) if isinstance(v, str) else "" for k, v in r.items() if k is not None} for r in rd]
    return meta, list(rd.fieldnames or []), rows


def classify(path):
    p = Path(path)
    if p.suffix.lower() == ".json":
        return "review"
    meta, fields, _ = read_wide(p)
    f = set(fields)
    if meta.get("kind") == "suggestions":
        return "suggestions"
    if meta.get("kind") == "combined":
        return "combined"
    if {"task", "item_id", "decision", "reviewer", "ts"} <= f:
        return "review"
    if {"image_id", "face_id", "person_name", "status"} <= f:
        return "annotation"
    return "unknown"


@dataclass
class Inputs:
    review: list = field(default_factory=list)       # deduped latest review records (RM format)
    ann: list = field(default_factory=list)          # annotation rows: reviewer, mode, set, image_id, face_id, source, status, person_name, certainty, updated_at
    answers: list = field(default_factory=list)      # suggestion answers
    files: list = field(default_factory=list)        # (name, kind, n_rows)
    skipped: list = field(default_factory=list)
    anomalies: Counter = field(default_factory=Counter)


def _latest_by(rows, group_key, ts_key="updated_at"):
    """Keep, per group, only the rows whose timestamp equals the group's maximum (a later snapshot replaces the whole image state)."""
    best = {}
    for r in rows:
        k = group_key(r)
        best[k] = max(best.get(k, ""), r[ts_key])
    return [r for r in rows if r[ts_key] == best[group_key(r)]]


def read_exports(folder):
    inp = Inputs()
    raw_review, ann, sug, comb = [], [], [], []
    d = Path(folder) if folder else None
    if d is None or not d.is_dir():
        return inp
    for p in sorted(d.iterdir()):
        if p.suffix.lower() not in (".csv", ".json") or p.name.startswith("."):
            continue
        try:
            kind = classify(p)
            if kind == "review":
                recs, info = RM.parse_export(p)
                raw_review += recs
                inp.files.append((p.name, kind, info["n"]))
            elif kind in ("annotation", "suggestions", "combined"):
                meta, _, rows = read_wide(p)
                inp.files.append((p.name, kind, len(rows)))
                for r in rows:
                    rev = (r.get("reviewer") or meta.get("reviewer") or "").strip()
                    if not rev:
                        inp.anomalies["row_without_reviewer"] += 1
                        continue
                    if kind == "suggestions":
                        sug.append(dict(r, reviewer=rev, updated_at=r.get("updated_at", ""), set=r.get("set") or "pilot"))
                        continue
                    mode = (r.get("mode") or meta.get("mode") or "assisted").strip()
                    a = dict(reviewer=rev, mode=mode, set=(r.get("set") or meta.get("set") or "pilot").strip(), image_id=r.get("image_id", ""),
                             face_id=r.get("face_id", ""), source=r.get("source", ""), status=(r.get("status") or "").strip(),
                             person_name=(r.get("person_name") or "").strip(), certainty=(r.get("certainty") or "").strip().lower(),
                             updated_at=r.get("updated_at", ""))
                    ann.append(a)
                    if kind == "combined" and (r.get("action") or "").strip():
                        if mode == "blind":
                            inp.anomalies["blind_row_with_suggestion_answer_ignored"] += 1
                        else:
                            comb.append(dict(reviewer=rev, set=a["set"], image_id=a["image_id"], face_id=a["face_id"], suggested_keys=r.get("suggested_keys", ""),
                                             filename_key="", caption_name="", accepted_key=r.get("accepted_key", ""), accepted_source="", typed_name="",
                                             action=r["action"].strip(), control=(r.get("control") or "").strip(), top_score="", score_band="",
                                             updated_at=a["updated_at"], _combined=True))
            else:
                inp.skipped.append((p.name, "unrecognised format"))
        except Exception as e:  # a file that is not ours: report it, never fail silently
            inp.skipped.append((p.name, str(e)))
    inp.review, _ = RM.dedupe_latest(raw_review)
    snap = _latest_by([a for a in ann if a["face_id"] or a["image_id"]], lambda r: (reviewer_key(r["reviewer"]), r["mode"], r["image_id"]))
    seen_rows, inp.ann = set(), []
    for a in snap:  # the same row can arrive in a per-user file AND the combined file: count it once
        k = (reviewer_key(a["reviewer"]), a["mode"], a["image_id"], a["face_id"])
        if k not in seen_rows:
            seen_rows.add(k)
            inp.ann.append(a)
    allsug = _latest_by(sug + comb, lambda r: (reviewer_key(r["reviewer"]), r["image_id"]))
    chosen = {}
    for r in allsug:  # one answer per (reviewer, face); the suggestion log (richer) beats the combined file
        k = (reviewer_key(r["reviewer"]), r["face_id"])
        if k not in chosen or (chosen[k].get("_combined") and not r.get("_combined")):
            chosen[k] = r
    inp.answers = [chosen[k] for k in sorted(chosen)]
    return inp


# ---------------------------------------------------------------- data classes

@dataclass
class Key:
    key: str
    key_na: str      # resolved WITHOUT the auto layer
    status: str      # alias status relied on (none|manual|confirmed|auto)


@dataclass
class Vote:
    reviewer: str    # reviewer key (lower-case)
    face: str
    key: Key
    source: str
    certainty: str = ""
    ts: str = ""
    model_derived: bool = False
    flagged: bool = False
    anchor: str = ""  # reviewer_pair only: 'verified' | 'source'


class KeyMaker:
    def __init__(self, aliases):
        self.a = aliases
        self.display = defaultdict(Counter)

    def of_key(self, k):
        k = (k or "").strip().lower()
        if not k or k.startswith(RM.NON_SINGLE_PREFIXES):
            return None
        c, st = self.a.resolve(k)
        return Key(c, self.a.resolve(k, False)[0], st)

    def of_name(self, name):
        name = (name or "").strip()
        if not name:
            return None
        lead = P.normalize_lead(name, 0)
        if lead.kind != "single":
            return None
        k = self.of_key(lead.person_key)
        if k:
            self.display[k.key][lead.display_name] += 1
        return k

    def display_of(self, key, leads_display):
        if key in leads_display:
            return leads_display[key]
        c = self.display.get(key)
        return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if c else key


# ---------------------------------------------------------------- decision for one face

def decide(votes, fn, cap, refuted, against, min_reviewers=2):
    """votes: [Vote]; fn/cap: Key or None (file name / typed caption); refuted: set of keys a reviewer called wrong;
    against: [(reviewer, key)] 'Different' answers against a verified identity. Returns a dict (status, key, counts, ...)."""
    counted = [v for v in votes if not v.flagged and v.certainty != "uncertain"]
    flagged = [v for v in votes if v.flagged and v.certainty != "uncertain"]
    byrev = defaultdict(set)
    for v in counted:
        byrev[v.reviewer].add(v.key.key)
    supp = defaultdict(set)
    for r, ks in byrev.items():
        for k in ks:
            supp[k].add(r)
    out = dict(status="unverified", key="", n_reviewers=len(byrev), n_agree=0, n_disagree=0, n_flagged=len({v.reviewer for v in flagged}),
               candidate_keys="", sources=[], alias_status="none", certainty="", anchor="")
    if counted:
        selfcontra = [r for r, ks in byrev.items() if len(ks) > 1]
        if len(supp) > 1 or selfcontra:
            top = max(len(s) for s in supp.values())
            out.update(status="conflict", n_agree=top, n_disagree=len(byrev) - top, candidate_keys="|".join(sorted(supp)))
            return out
        k = next(iter(supp))
        R = supp[k]
        dissent = {r for r, kk in against if kk == k and r not in R}
        if dissent:
            out.update(status="conflict", n_agree=len(R), n_disagree=len(dissent), candidate_keys=k)
            return out
        sv = [v for v in counted if v.key.key == k]
        out.update(key=k, n_agree=len(R), candidate_keys=k)
        st = "single_reviewer"
        srcs = {v.source for v in sv}
        if len(R) >= min_reviewers:
            st = "verified"
        else:
            vk = sv[0].key
            others = [s for s in (fn, cap) if s is not None]
            agree = [s for s in others if s.key == k and s.key_na == vk.key_na and k not in refuted and s.key_na == s.key]
            contra = [s for s in others if s.key != k]
            if agree and not contra:
                st = "verified_by_source"
                for s, name in ((fn, "filename"), (cap, "caption_typed")):
                    if s is not None and s in agree:
                        srcs.add(name)
                out["alias_status"] = max([s.status for s in agree], key=ALIAS_RANK.get)
        for s, name in ((fn, "filename"), (cap, "caption_typed")):
            if s is not None and s.key == k:
                srcs.add(name)
        out["status"] = st
        out["sources"] = sorted(srcs)
        out["alias_status"] = max([out["alias_status"]] + [v.key.status for v in sv], key=ALIAS_RANK.get)
        certs = [v.certainty for v in sv if v.certainty in CERT_RANK]
        out["certainty"] = min(certs, key=CERT_RANK.get) if certs else ""
        anchors = {v.anchor for v in sv if v.source == "reviewer_pair"}
        out["anchor"] = "source" if "source" in anchors else ("verified" if anchors else "")
        return out
    if flagged:
        c = Counter(v.key.key for v in flagged)
        k = sorted(c, key=lambda x: (-c[x], x))[0]
        out.update(status="flagged_reviewer", key=k, candidate_keys="|".join(sorted(c)), sources=["annotation_accepted"],
                   alias_status=max((v.key.status for v in flagged), key=ALIAS_RANK.get))
        return out
    out["sources"] = sorted(n for s, n in ((fn, "filename"), (cap, "caption_typed")) if s is not None)
    if fn is not None and fn.key not in refuted and fn.key_na == fn.key:     # the museum's own file-name name, nobody disagrees: accepted with provenance
        out.update(status="museum_filename", key=fn.key, candidate_keys=fn.key, alias_status=fn.status)
    return out


def _indep_status(ind, d):
    """Status from model-independent evidence only; a face whose independent identity disagrees with the full evidence is a conflict."""
    if not ind:
        return "unverified"
    if ind["status"] in GOOD and not (d["status"] in GOOD and d["key"] == ind["key"]):
        return "conflict"
    return ind["status"]


def _kappa_summary(vals):
    ks = [k for k in vals if k is not None]
    return (sum(ks) / len(ks)) if ks else None


# ---------------------------------------------------------------- source groups

def image_groups(manifest_rows, dup_pairs=(), same_photo_rows=(), same_photo_confirmed_rows=(), extra_images=()):
    """image_id -> exclusion group, the linking.py rules (same source, near-duplicate candidates not rejected, shared file-name stem, same-photograph pairs)
    plus reviewer-confirmed same exposures. Without a manifest only the same-photograph pairs are known."""
    _, gp = L.same_photo_groups(list(same_photo_rows))
    gp = list(gp) + [(r["image_id_a"], r["image_id_b"]) for r in same_photo_confirmed_rows if (r.get("decision") or "") == "confirm"]
    if manifest_rows:
        return L.build_image_groups(manifest_rows, dup_pairs, gp)
    uf = L.UnionFind(set(extra_images))
    for a, b in list(dup_pairs) + gp:
        uf.union(a, b)
    return {x: uf.find(x) for x in list(uf.p)}


# ---------------------------------------------------------------- the build

def _ts_min(a, b):
    return b if not a else (a if not b else min(a, b))


def build(inp, aliases, people_leads=(), caption_names=(), face_image=None, faces_of_image=None, pair_meta=None, groups=None,
          min_reviewers=2, flag_min_control_accepts=1, emit_all_different=False, blind_images=()):
    """Returns dict(faces, pairs, reliability, agreement, answers, reviewer_map, gallery, report)."""
    km = KeyMaker(aliases)
    pair_meta = pair_meta or {}
    face_image = dict(face_image or {})
    faces_of_image = {k: set(v) for k, v in (faces_of_image or {}).items()}
    groups = groups or {}
    rep = Counter()
    rep.update(inp.anomalies)

    # reviewers -> pseudonyms
    rkeys = {reviewer_key(r["reviewer"]) for r in inp.review} | {reviewer_key(r["reviewer"]) for r in inp.ann} | {reviewer_key(r["reviewer"]) for r in inp.answers}
    rkeys.discard("")
    rid = {k: "reviewer_%02d" % (i + 1) for i, k in enumerate(sorted(rkeys))}
    rep["n_reviewers"] = len(rid)

    # leads
    leads_display = {}
    img_lead = {}
    for r in people_leads:
        if r.get("kind") == "single":
            leads_display[r["person_key"]] = r.get("display_name", "")
            for im in json.loads(r.get("image_ids") or "[]"):
                img_lead[im] = r["person_key"]

    def sole_face(im):
        fs = faces_of_image.get(im)
        return next(iter(fs)) if fs and len(fs) == 1 else None

    blind_images = set(blind_images or ())
    rep["ambiguous_leads_not_accepted"] = sum(1 for r in people_leads if r.get("kind") == "uncertain")
    fn_key, cap_key = {}, {}
    if faces_of_image:
        for im, k in img_lead.items():
            f = sole_face(im)
            kk = km.of_key(k)
            if im in blind_images:
                rep["blind_image_filename_lead_withheld"] += 1
                continue
            if f and kk:
                fn_key[f] = kk
                face_image.setdefault(f, im)
    else:
        rep["filename_leads_skipped_no_face_index"] = len(img_lead)
    for r in caption_names:
        name = r.get("caption_name", "")
        f = (r.get("face_id") or "").strip() or sole_face(r.get("image_id", ""))
        kk = km.of_name(name)
        if f and kk:
            cap_key[f] = kk
            face_image.setdefault(f, r.get("image_id", ""))
        elif name.strip():
            rep["caption_names_unusable"] += 1

    # reliability of annotation controls
    answers = {(reviewer_key(a["reviewer"]), a["face_id"]): a for a in inp.answers}
    ctrl_n, ctrl_acc, sug_n = Counter(), Counter(), Counter()
    for (rk, f), a in answers.items():
        sug_n[rk] += 1
        if a.get("control") == "1" and a["action"] != "skipped":
            ctrl_n[rk] += 1
            ctrl_acc[rk] += a["action"] == "accepted"
    flagged_rev = {rk for rk in rid if ctrl_acc[rk] >= flag_min_control_accepts > 0}
    answers_available = bool(answers)

    votes = defaultdict(list)
    setpri = defaultdict(set)
    refuted = defaultdict(set)
    unassess = set()
    n_votes = Counter()

    def vid(a):
        return "%s@%s" % (a["face_id"], rid[reviewer_key(a["reviewer"])]) if a["source"] == "manual" else a["face_id"]

    for a in inp.ann:
        if not a["face_id"]:
            continue
        rk = reviewer_key(a["reviewer"])
        f = vid(a)
        face_image.setdefault(f, a["image_id"])
        setpri[f].add(a["set"] if a["set"] in ("pilot", "groups") else "pilot")
        if a["status"] == "unassessable":
            unassess.add(f)
            continue
        if a["status"] != "accepted":
            continue
        sg = answers.get((rk, a["face_id"])) if a["mode"] == "assisted" and a["source"] != "manual" else None
        v = None
        pn = a["person_name"]
        if sg is not None and sg["action"] == "accepted":
            if sg.get("control") == "1":
                continue  # a suggestion accepted on a control is a reliability failure, never evidence
            src = sg.get("accepted_source") or ""
            k = km.of_name(sg.get("caption_name", "")) if src == "caption" else km.of_key(sg.get("accepted_key", ""))
            if k is None:
                rep["accepted_answer_unusable"] += 1
                continue
            if src == "filename":     # the tap only picked the face the museum's name belongs to; it is not a vote for who it is
                if a["image_id"] in blind_images:
                    rep["blind_image_filename_lead_withheld"] += 1
                else:
                    fn_key.setdefault(f, k)
                    face_image.setdefault(f, a["image_id"])
                    rep["filename_face_chosen_by_reviewer"] += 1
                continue
            dn = leads_display.get(k.key, "")
            typed_over = bool(pn) and not ((dn and pn.lower() == dn.lower()) or (km.of_name(pn) and km.of_name(pn).key == k.key) or not dn)
            if not typed_over:
                v = Vote(rk, f, k, "annotation_accepted", a["certainty"], a["updated_at"], model_derived=src in ("looks_like", ""), flagged=rk in flagged_rev)
        elif sg is not None and sg["action"] == "typed" and sg.get("typed_name"):
            pn = sg["typed_name"]
        if v is None and pn:
            k = km.of_name(pn)
            if k is None:
                rep["typed_name_unusable"] += 1
                continue
            unknown = not answers_available and a["mode"] == "assisted" and a["source"] != "manual"
            rep["assisted_votes_without_suggestion_log"] += int(unknown)
            v = Vote(rk, f, k, "annotation_typed", a["certainty"], a["updated_at"], model_derived=unknown)  # may be an accepted suggestion: provenance unknown
        if v is not None:
            votes[f].append(v)
            n_votes[rk] += 1

    # 'Is the name right?'
    n_label = Counter()
    for r in inp.review:
        if r["task"] != "label" or not RM.is_judged(r) or r["decision"] == "unsure":
            continue
        rk = reviewer_key(r["reviewer"])
        im = r["ref_a"]
        f = r["face_id"].strip() or sole_face(im)
        if not f:
            rep["label_without_face"] += 1
            continue
        face_image.setdefault(f, im)
        setpri[f].add("review")
        n_label[rk] += 1
        lk = km.of_key(r["ref_b"]) if (r["extra"] in ("", "single")) else None
        if r["decision"] == "correct":
            if lk is None:
                rep["label_confirm_not_single"] += 1
                continue
            votes[f].append(Vote(rk, f, lk, "reviewer_label", "", r["ts"]))
            n_votes[rk] += 1
        else:
            k = km.of_name(r["corrected_name"])
            if k is not None:
                votes[f].append(Vote(rk, f, k, "reviewer_label", "", r["ts"]))
                n_votes[rk] += 1
            elif lk is not None:
                refuted[f].add(lk.key)
            else:
                rep["label_wrong_without_usable_name"] += 1
            if lk is not None:
                refuted[f].add(lk.key)

    face_ids_all = set(votes) | set(fn_key) | set(cap_key)

    def run(vote_filter=None, extra_votes=None, against=None):
        res = {}
        for f in sorted(face_ids_all | set(extra_votes or {})):
            if f in unassess:
                continue
            vs = list(votes.get(f, [])) + list((extra_votes or {}).get(f, []))
            if vote_filter:
                vs = [v for v in vs if vote_filter(v)]
            res[f] = decide(vs, fn_key.get(f), cap_key.get(f), refuted.get(f, set()), (against or {}).get(f, []), min_reviewers)
        return res

    pass1 = run()

    # second pass: 'Same person?' answers about a face whose identity is known (one round, no chaining)
    gmap = lambda im: groups.get(im, im)  # noqa: E731
    pair_votes, against = defaultdict(list), defaultdict(list)
    pair_judged = defaultdict(dict)  # item -> {rk: decision}
    n_pair, n_pair_ctrl, n_pair_ctrl_same = Counter(), Counter(), Counter()
    items = {}
    for r in inp.review:
        if r["task"] != "pair" or not RM.is_judged(r) or r["decision"] not in ("same", "different", "cant_tell"):
            continue
        rk = reviewer_key(r["reviewer"])
        m = pair_meta.get(r["item_id"], {})
        fa, fb = r["ref_a"], r["ref_b"]
        if m:
            face_image.setdefault(fa, m.get("ia", ""))
            face_image.setdefault(fb, m.get("ib", ""))
        else:
            rep["pair_judgments_without_package_meta"] += 1
        prov = m.get("prov", "")
        n_pair[rk] += 1
        if prov in CONTROL_PROVS:
            n_pair_ctrl[rk] += 1
            n_pair_ctrl_same[rk] += r["decision"] == "same"
            continue
        pair_judged[r["item_id"]][rk] = r["decision"]
        items[r["item_id"]] = dict(fa=fa, fb=fb, meta=m)
        if r["decision"] == "cant_tell":
            continue
        ia, ib = face_image.get(fa, ""), face_image.get(fb, "")
        if ia and ia == ib or (ia and ib and gmap(ia) == gmap(ib)):
            rep["pair_judgments_same_source_ignored"] += 1
            continue

        def anchor(f):
            p = pass1.get(f)
            if p and p["status"] in GOOD:
                return Key(p["key"], p["key"], p["alias_status"]), "verified"
            s = fn_key.get(f) or cap_key.get(f)
            if fn_key.get(f) and cap_key.get(f) and fn_key[f].key != cap_key[f].key:
                return None, ""
            if s is not None and s.key not in refuted.get(f, set()):
                return s, "source"
            return None, ""
        (ka, ta), (kb, tb) = anchor(fa), anchor(fb)
        for kx, tx, other, other_type in ((ka, ta, fb, tb), (kb, tb, fa, ta)):
            if kx is None or other in unassess or other_type == "verified":
                continue
            if r["decision"] == "same":
                pair_votes[other].append(Vote(rk, other, Key(kx.key, kx.key_na, kx.status), "reviewer_pair", "", r["ts"], model_derived=True, anchor=tx))
                n_votes[rk] += 1
            elif tx == "verified":
                against[other].append((rk, kx.key))
        if r["decision"] == "same" and ka is not None and kb is not None and ka.key != kb.key:
            rep["pair_same_but_anchors_differ"] += 1
        for f in (fa, fb):
            setpri[f].add("review")

    final = run(extra_votes=pair_votes, against=against)
    indep = run(vote_filter=lambda v: not v.model_derived and v.source != "reviewer_pair")
    for f in list(final):
        if f not in face_image:
            face_image[f] = f.rsplit("_", 1)[0]

    # table
    face_rows = []
    allv = {f: list(votes.get(f, [])) + list(pair_votes.get(f, [])) for f in final}
    for f in sorted(final):
        d = final[f]
        vs = allv[f]
        if not vs and f not in fn_key and f not in cap_key:
            continue
        tss = [v.ts for v in vs if v.ts]
        setv = setpri.get(f, {"review"})
        face_rows.append(dict(
            face_id=f, image_id=face_image.get(f, ""), person_key=d["key"] if d["status"] != "unverified" else "",
            display_name=km.display_of(d["key"], leads_display) if d["key"] and d["status"] != "unverified" else "",
            evidence_sources="|".join(d["sources"]), n_reviewers=d["n_reviewers"], n_agree=d["n_agree"], n_disagree=d["n_disagree"],
            status=d["status"], certainty=d["certainty"], set="pilot" if "pilot" in setv else "groups" if "groups" in setv else "review",
            first_ts=min(tss) if tss else "", last_ts=max(tss) if tss else "",
            independent_status=_indep_status(indep.get(f), d),
            alias_status=d["alias_status"], pair_anchor=d["anchor"], n_flagged=d["n_flagged"],
            filename_key=fn_key[f].key if f in fn_key else "", caption_key=cap_key[f].key if f in cap_key else "", candidate_keys=d["candidate_keys"],
            label_source=("museum_filename" if d["status"] == "museum_filename" else
                          "reviewer+museum_filename" if d["status"] in GOOD and "filename" in d["sources"] else "reviewer" if d["status"] in GOOD else "")))
        if d["status"] == "museum_filename" and f in cap_key and cap_key[f].key != d["key"]:
            rep["filename_caption_conflict_kept_filename"] += 1
    rep["n_unassessable_faces_excluded"] = len(unassess)

    # reviewer reliability
    final_votes = {}  # (rk, face) -> key, counted votes only
    for f, vs in allv.items():
        for v in vs:
            if not v.flagged and v.certainty != "uncertain" and f in final:
                final_votes.setdefault((v.reviewer, f), set()).add(v.key.key)
    by_face = defaultdict(dict)
    for (rk, f), ks in final_votes.items():
        if len(ks) == 1:
            by_face[f][rk] = next(iter(ks))
    pair_items = defaultdict(dict)
    for item, d in pair_judged.items():
        for rk, dec in d.items():
            if dec in ("same", "different"):
                pair_items[item][rk] = dec
    agr_rows, per_rev_kappa = [], defaultdict(list)
    for ra, rb in combinations(sorted(rid), 2):
        for name, table in (("faces", by_face), ("pairs", pair_items)):
            a = [table[k][ra] for k in sorted(table) if ra in table[k] and rb in table[k]]
            b = [table[k][rb] for k in sorted(table) if ra in table[k] and rb in table[k]]
            if not a:
                continue
            kap, note = RM.cohen_kappa(a, b)
            ag = sum(x == y for x, y in zip(a, b))
            agr_rows.append(dict(reviewer_a=rid[ra], reviewer_b=rid[rb], items=name, n_overlap=len(a), n_agree=ag, pct_agreement=round(100.0 * ag / len(a), 1),
                                 kappa="" if kap is None else round(kap, 3), note=note))
            per_rev_kappa[ra].append(kap)
            per_rev_kappa[rb].append(kap)
    rel = []
    for rk in sorted(rid):
        ov = ag = 0
        for f, d in by_face.items():
            if rk in d and len(d) > 1:
                ov += 1
                ag += all(v == d[rk] for r2, v in d.items() if r2 != rk)
        ks = per_rev_kappa[rk]
        mk = _kappa_summary(ks)
        rel.append(dict(reviewer_id=rid[rk], flagged=int(rk in flagged_rev), n_face_votes=n_votes[rk], n_label_judgments=n_label[rk], n_pair_judgments=n_pair[rk],
                        n_pair_control_judged=n_pair_ctrl[rk], n_pair_control_same=n_pair_ctrl_same[rk], n_suggestion_answers=sug_n[rk],
                        n_control_answers=ctrl_n[rk], n_control_accepted=ctrl_acc[rk],
                        control_accept_rate="" if not ctrl_n[rk] else round(ctrl_acc[rk] / ctrl_n[rk], 4), n_overlap_faces=ov, n_agree_faces=ag,
                        pct_agree_faces="" if not ov else round(100.0 * ag / ov, 1), n_kappa_pairs_computed=sum(k is not None for k in ks),
                        n_kappa_pairs_refused=sum(k is None for k in ks), mean_kappa="" if mk is None else round(mk, 3)))

    # answers table (assisted only; blind never has suggestion answers)
    ans_rows = []
    for (rk, f), a in sorted(answers.items()):
        ans_rows.append(dict(reviewer_id=rid.get(rk, ""), flagged=int(rk in flagged_rev), set=a.get("set", ""), image_id=a.get("image_id", ""), face_id=f,
                             shown_keys=a.get("suggested_keys", ""), accepted_key=a.get("accepted_key", ""), accepted_source=a.get("accepted_source", ""),
                             action=a["action"], control=a.get("control", ""), top_score=a.get("top_score", ""), score_band=a.get("score_band", ""),
                             has_filename_lead=int(f in fn_key)))

    # pairs
    gid = lambda f: gmap(face_image.get(f, f.rsplit("_", 1)[0]))  # noqa: E731
    indep_good = {r["face_id"]: r["person_key"] for r in face_rows if r["independent_status"] in GOOD}
    pair_rows = []
    seen_pairs = set()
    for item in sorted(pair_judged):
        d = pair_judged[item]
        it = items[item]
        fa, fb = sorted((it["fa"], it["fb"]))
        m = it["meta"]
        cnt = Counter(d.values())
        if len(d) < min_reviewers:
            st, verdict = "single_reviewer", ""
        elif len(cnt) > 1:
            st, verdict = "conflict", ""
        elif "cant_tell" in cnt:
            st, verdict = "undecided", ""
        else:
            st, verdict = "verified", next(iter(cnt))
        fv = ""
        if fa in indep_good and fb in indep_good:
            fv = "same" if indep_good[fa] == indep_good[fb] else "different"
        basis = "reviewers"
        if fv and st == "verified":
            basis, st = ("both", "verified") if fv == verdict else ("both", "conflict")
        elif fv and st in ("single_reviewer", "undecided"):
            basis, st, verdict = "faces", "verified", fv
        elif fv and st == "conflict":
            basis = "both"
        seen_pairs.add((fa, fb))
        pair_rows.append(dict(pair_id=item, face_a=fa, face_b=fb, image_a=face_image.get(fa, ""), image_b=face_image.get(fb, ""), group_a=gid(fa), group_b=gid(fb),
                              verdict=verdict, status=st, basis=basis, n_reviewers=len(d), n_same=cnt["same"], n_different=cnt["different"],
                              person_key=indep_good.get(fa, "") if verdict == "same" else "", prov=m.get("prov", ""), rank=m.get("rank", ""), score=m.get("score", ""),
                              score_bin=m.get("bin", ""), n_collapsed=1))
    byk = defaultdict(list)
    for f, k in indep_good.items():
        byk[k].append(f)
    for k in sorted(byk):
        fs = sorted(byk[k])
        for fa, fb in combinations(fs, 2):
            if (fa, fb) in seen_pairs or gid(fa) == gid(fb):
                continue
            pair_rows.append(dict(pair_id="", face_a=fa, face_b=fb, image_a=face_image.get(fa, ""), image_b=face_image.get(fb, ""), group_a=gid(fa), group_b=gid(fb),
                                  verdict="same", status="verified", basis="faces", n_reviewers=0, n_same=0, n_different=0, person_key=k, prov="", rank="",
                                  score="", score_bin="", n_collapsed=1))
    if emit_all_different:
        ks = sorted(byk)
        for ka, kb in combinations(ks, 2):
            for fa in sorted(byk[ka]):
                for fb in sorted(byk[kb]):
                    x, y = sorted((fa, fb))
                    if (x, y) in seen_pairs or gid(x) == gid(y):
                        continue
                    pair_rows.append(dict(pair_id="", face_a=x, face_b=y, image_a=face_image.get(x, ""), image_b=face_image.get(y, ""), group_a=gid(x), group_b=gid(y),
                                          verdict="different", status="verified", basis="faces", n_reviewers=0, n_same=0, n_different=0, person_key="", prov="",
                                          rank="", score="", score_bin="", n_collapsed=1))
    # source-group exclusion and collapse of duplicate photographs
    out_pairs, firsts = [], {}
    for r in pair_rows:
        if r["group_a"] == r["group_b"]:
            r["status"] = "excluded_same_source"
            out_pairs.append(r)
            continue
        if r["status"] == "verified":
            k = (tuple(sorted((r["group_a"], r["group_b"]))), r["verdict"], r["person_key"] if r["verdict"] == "same" else "")
            if k in firsts:
                firsts[k]["n_collapsed"] += 1
                continue
            firsts[k] = r
        out_pairs.append(r)
    out_pairs.sort(key=lambda r: (r["face_a"], r["face_b"], r["pair_id"]))

    # gallery leads in the people_leads format (+ face columns)
    gal = defaultdict(lambda: dict(images=set(), faces=[], indep=0))
    for r in face_rows:
        if r["status"] in GOOD:
            g = gal[r["person_key"]]
            g["images"].add(r["image_id"])
            g["faces"].append(r["face_id"])
            g["indep"] += r["independent_status"] in GOOD
    gallery = [dict(person_key=k, display_name=km.display_of(k, leads_display), kind="single", image_ids=json.dumps(sorted(g["images"])), source="verified", album="",
                    face_ids=json.dumps(sorted(g["faces"])), n_faces=len(g["faces"]), n_independent_faces=g["indep"]) for k, g in sorted(gal.items())]
    rep["flagged_reviewers"] = len(flagged_rev)
    return dict(faces=face_rows, pairs=out_pairs, reliability=rel, agreement=agr_rows, answers=ans_rows, gallery=gallery,
                reviewer_map=[dict(reviewer_id=rid[k], reviewer=k) for k in sorted(rid)], report=dict(rep), face_image=face_image)


# ---------------------------------------------------------------- output safety

def sha256_file(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() and p.is_file() else None


def check_outputs(outputs, inputs):
    """Refuse to write onto an input file or a protected curated file (aliases, same-photograph, leads, manifest ...)."""
    ins = {str(Path(p).resolve()) for p in inputs if p}
    for o in outputs:
        o = Path(o)
        if o.name in PROTECTED_NAMES or str(o.resolve()) in ins:
            raise ValueError("refusing to write %s: it is an input or a protected curated file" % o)


def relative_args(args, root):
    """Argument dict for the config record with the project root removed from paths (no home directory in committed records)."""
    pre = str(root).rstrip("/") + "/"
    def rel(v):
        if isinstance(v, list):
            return [rel(x) for x in v]
        return v[len(pre):] if isinstance(v, str) and v.startswith(pre) else v
    return {k: rel(v) for k, v in args.items()}


def write_csv(path, columns, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
