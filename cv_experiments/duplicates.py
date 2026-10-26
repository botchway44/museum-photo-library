"""Near-duplicate candidate search (task A2).

Hashes: imagehash.phash and imagehash.dhash, each with hash_size=8 (64 bits, packed
into one uint64 per image). Hashes are computed on the EXIF-oriented first frame,
converted to RGB and downscaled so the longest edge is at most MAX_EDGE (JPEGs are
decoded at reduced size via PIL draft mode). Hash distances are Hamming distances
(0..64). Filenames are leads, never ground truth; every candidate needs user review.
"""
from __future__ import annotations

import csv
import html
import json
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

HASH_SIZE = 8
MAX_EDGE = 256
DEFAULT_PHASH_MAX = 8
DEFAULT_DHASH_MAX = 10
MAX_STEM_GROUP = 8  # larger stem groups are too generic to trust; skipped
CANDIDATE_COLUMNS = ["image_id_a", "image_id_b", "phash_dist", "dhash_dist", "reason",
                     "hash_match", "stem_match"]
DECISION_COLUMNS = ["image_id_a", "image_id_b", "decision"]
PAGE_SIZE = 30


# ---------------------------------------------------------------- hashing
def load_oriented(path, max_edge=MAX_EDGE):
    """EXIF-oriented first frame as RGB, longest edge <= max_edge."""
    Image.MAX_IMAGE_PIXELS = None  # trusted local collection
    with Image.open(path) as im:
        if im.format == "JPEG":
            im.draft("RGB", (max_edge * 2, max_edge * 2))
        im.seek(0)
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        im.thumbnail((max_edge, max_edge), Image.BILINEAR)
        return im.copy()


def _pack(bits):
    return int(np.packbits(np.asarray(bits, dtype=bool).ravel()).view(">u8")[0])


def hash_image(path, hash_size=HASH_SIZE, max_edge=MAX_EDGE):
    """Return (phash_uint64, dhash_uint64) or None on failure."""
    import imagehash
    try:
        im = load_oriented(path, max_edge)
        return (_pack(imagehash.phash(im, hash_size=hash_size).hash),
                _pack(imagehash.dhash(im, hash_size=hash_size).hash))
    except Exception:
        return None


def hash_paths(paths, workers=1):
    paths = [str(p) for p in paths]
    if workers > 1 and len(paths) > 8:
        with ProcessPoolExecutor(workers) as ex:
            return list(ex.map(hash_image, paths, chunksize=16))
    return [hash_image(p) for p in paths]


# ---------------------------------------------------------------- hamming search
def _popcount(x):
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x)
    b = np.unpackbits(np.ascontiguousarray(x).view(np.uint8), axis=None)
    return b.reshape(*x.shape, 64).sum(-1)


def hash_pairs(phash, dhash, phash_max=DEFAULT_PHASH_MAX, dhash_max=DEFAULT_DHASH_MAX, chunk=512):
    """All index pairs i<j with phash dist <= phash_max AND dhash dist <= dhash_max.

    Bit-packed XOR + popcount, one row-chunk against all rows at a time (vectorised;
    memory chunk*N uint64). Returns sorted list of (i, j, pd, dd).
    """
    p = np.asarray(phash, dtype=np.uint64)
    d = np.asarray(dhash, dtype=np.uint64)
    n = len(p)
    out = []
    for s in range(0, n, chunk):
        e = min(s + chunk, n)
        pd = _popcount(p[s:e, None] ^ p[None, :]).astype(np.int16)
        ok = pd <= phash_max
        ok &= np.arange(n)[None, :] > np.arange(s, e)[:, None]  # i<j only
        ri, cj = np.nonzero(ok)
        if len(ri) == 0:
            continue
        dd = _popcount(d[s + ri] ^ d[cj]).astype(np.int16)
        keep = dd <= dhash_max
        for a, b, x, y in zip(ri[keep] + s, cj[keep], pd[ri[keep], cj[keep]], dd[keep]):
            out.append((int(a), int(b), int(x), int(y)))
    out.sort()
    return out


def hamming(a, b):
    return bin(int(a) ^ int(b)).count("1")


# ---------------------------------------------------------------- filename stems
_RES = re.compile(r"\s*[\(\[]\s*\d{2,5}\s*[x×]\s*\d{2,5}\s*[\)\]]")
_ACC = re.compile(r"^(?:(?:19|20)(\d{2})|(\d{2}))[._](\d{1,4})(?![\d])")
_GENERIC = re.compile(r"^(image|img|scan|photo|dsc|page|untitled|unknown|album|copy)\d*$")
_EXT = re.compile(r"\.(jpe?g|tiff?|png|bmp|gif|webp)$", re.I)


def normalise_stem(filename):
    """Conservative stem key, or '' if too generic to use.

    Strips extension and '(WxH)' resolution suffix; lowercases; splits separators.
    A leading accession id is normalised only for the forms 'YYYY.NNN' / 'YY_NNN' /
    'YY.NNN' (-> 'acc:YY.NNN'); other ids (e.g. 1978.M.d.52) are left as written.
    Stems with no descriptive word (alphabetic, length >= 3) are rejected: a bare
    number would match unrelated photos.
    """
    name = Path(str(filename)).name
    name = _EXT.sub("", name)
    name = _RES.sub("", name)
    name = name.strip()
    m = _ACC.match(name)
    acc = ""
    if m:
        acc = "acc:%s.%s" % (m.group(1) or m.group(2), m.group(3))
        name = name[m.end():]
    words = re.findall(r"[a-z0-9]+", name.lower())
    descriptive = [w for w in words if len(w) >= 3 and not w.isdigit() and not _GENERIC.match(w)]
    if not descriptive:
        return ""
    return (acc + " " + " ".join(words)).strip()


def stem_pairs(rows, max_group=MAX_STEM_GROUP):
    """rows: dicts with image_id, aliases(list of paths) -> set of (id_a,id_b) sorted."""
    groups = defaultdict(set)
    for r in rows:
        for pth in r["aliases"]:
            k = normalise_stem(pth)
            if k:
                groups[k].add(r["image_id"])
    pairs = set()
    for ids in groups.values():
        if 1 < len(ids) <= max_group:
            pairs.update(combinations(sorted(ids), 2))
    return pairs


# ---------------------------------------------------------------- manifest + candidates
def read_manifest(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                al = json.loads(r.get("aliases") or "[]")
            except ValueError:
                al = []
            if not al and r.get("path"):
                al = [r["path"]]
            r["aliases"] = al
            rows.append(r)
    rows.sort(key=lambda r: r["image_id"])
    return rows


def build_candidates(rows, hashes, phash_max=DEFAULT_PHASH_MAX, dhash_max=DEFAULT_DHASH_MAX):
    """rows (manifest order) + hashes (parallel list of (p,d)|None) -> candidate dicts."""
    idx = [i for i, h in enumerate(hashes) if h is not None]
    ph = np.array([hashes[i][0] for i in idx], dtype=np.uint64)
    dh = np.array([hashes[i][1] for i in idx], dtype=np.uint64)
    found = {}
    for a, b, pd, dd in hash_pairs(ph, dh, phash_max, dhash_max):
        ia, ib = rows[idx[a]]["image_id"], rows[idx[b]]["image_id"]
        found[tuple(sorted((ia, ib)))] = (pd, dd)
    by_id = {r["image_id"]: i for i, r in enumerate(rows)}
    stems = stem_pairs(rows)
    out = []
    for key in sorted(set(found) | stems):
        a, b = key
        if key in found:
            pd, dd = found[key]
        else:
            ha, hb = hashes[by_id[a]], hashes[by_id[b]]
            pd, dd = (hamming(ha[0], hb[0]), hamming(ha[1], hb[1])) if ha and hb else ("", "")
        hm, sm = int(key in found), int(key in stems)
        ra, rb = rows[by_id[a]], rows[by_id[b]]
        same_dims = (ra.get("width"), ra.get("height")) == (rb.get("width"), rb.get("height"))
        if hm and pd == 0 and dd == 0 and same_dims:
            reason = "exact"
        elif sm:
            reason = "filename-stem"
        else:
            reason = "hash"
        out.append(dict(image_id_a=a, image_id_b=b, phash_dist=pd, dhash_dist=dd,
                        reason=reason, hash_match=hm, stem_match=sm))
    order = {"exact": 0, "hash": 1, "filename-stem": 2}
    out.sort(key=lambda c: (order[c["reason"]],
                            c["phash_dist"] if c["phash_dist"] != "" else 99,
                            c["dhash_dist"] if c["dhash_dist"] != "" else 99,
                            c["image_id_a"], c["image_id_b"]))
    return out


def refresh_decisions(existing_rows, candidates):
    """New decision rows for the current candidates without losing curator work.
    Keeps every non-blank decision (even for a pair no longer a candidate), keeps blanks only
    for pairs still present, adds blank rows for new pairs. Pair order a/b is ignored when
    matching. Returns (rows, n_stale_blank_dropped)."""
    cur = {}
    for c in candidates:
        cur[frozenset((c["image_id_a"], c["image_id_b"]))] = (c["image_id_a"], c["image_id_b"])
    kept, seen, dropped = [], set(), 0
    for r in existing_rows:
        key = frozenset((r["image_id_a"], r["image_id_b"]))
        dec = (r.get("decision") or "").strip()
        if key in seen:
            continue
        if dec:
            kept.append(dict(image_id_a=r["image_id_a"], image_id_b=r["image_id_b"], decision=r["decision"]))
        elif key in cur:
            kept.append(dict(image_id_a=r["image_id_a"], image_id_b=r["image_id_b"], decision=""))
        else:
            dropped += 1
            continue
        seen.add(key)
    for key, (a, b) in cur.items():
        if key not in seen:
            kept.append(dict(image_id_a=a, image_id_b=b, decision=""))
    kept.sort(key=lambda r: (r["decision"] == "", r["image_id_a"], r["image_id_b"]))
    return kept, dropped


def write_csv(path, columns, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in columns})


# ---------------------------------------------------------------- review sheets
def pair_thumbnail(path_a, path_b, out_path, height=240):
    ims = []
    for p in (path_a, path_b):
        try:
            im = load_oriented(p, 512)
        except Exception:
            im = Image.new("RGB", (height, height), "gray")
        w = max(1, round(im.width * height / im.height))
        ims.append(im.resize((w, height), Image.BILINEAR))
    gap = 8
    canvas = Image.new("RGB", (ims[0].width + ims[1].width + gap, height), (255, 255, 255))
    canvas.paste(ims[0], (0, 0))
    canvas.paste(ims[1], (ims[0].width + gap, 0))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, "JPEG", quality=80)


_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Duplicate review page %(page)d/%(pages)d</title>
<style>body{font-family:sans-serif;margin:16px;max-width:1100px}
.pair{border:1px solid #ccc;padding:8px;margin:8px 0}.pair img{max-width:100%%}
.names{font-size:12px;color:#333;word-break:break-all}.meta{font-size:13px;margin:4px 0}
nav a{margin-right:8px}textarea{width:100%%;height:120px}
.pair.confirm{background:#e6f6e6}.pair.reject{background:#fbe6e6}</style></head><body>
<h2>Near-duplicate candidates, page %(page)d of %(pages)d</h2>
<p>Choose confirm (same photograph, merge into one source group) or reject for each pair; leave blank to skip.
Export only lists decided pairs from THIS page: concatenate pages or pass several files to apply_dup_decisions.py.
Choices are kept in this browser (localStorage) when available.</p>
<nav>%(nav)s</nav>
%(items)s
<p><button onclick="exp()">Build CSV</button> <button onclick="copyCsv()">Copy</button>
<button onclick="dl()">Download</button></p>
<textarea id="out" readonly></textarea>
<script>
var PAIRS=%(pairs)s, KEY="dups_page_%(page)d";
var saved={};try{saved=JSON.parse(localStorage.getItem(KEY)||"{}")}catch(e){}
function setv(i,v){saved[i]=v;document.getElementById("p"+i).className="pair "+v;
 try{localStorage.setItem(KEY,JSON.stringify(saved))}catch(e){}}
PAIRS.forEach(function(p,i){var v=saved[i];if(v){var r=document.querySelector('input[name=d'+i+'][value='+v+']');if(r){r.checked=true;setv(i,v);}}});
function csv(){var l=["image_id_a,image_id_b,decision"];
 PAIRS.forEach(function(p,i){var r=document.querySelector('input[name=d'+i+']:checked');if(r&&r.value!=="blank")l.push(p[0]+","+p[1]+","+r.value);});
 return l.join("\\n")+"\\n";}
function exp(){document.getElementById("out").value=csv();}
function copyCsv(){exp();var t=document.getElementById("out");t.select();
 if(navigator.clipboard){navigator.clipboard.writeText(t.value).catch(function(){document.execCommand("copy")})}else{document.execCommand("copy")}}
function dl(){var b=new Blob([csv()],{type:"text/csv"}),a=document.createElement("a");
 a.href=URL.createObjectURL(b);a.download="dup_decisions_page%(page)d.csv";a.click();}
</script></body></html>"""


def write_contact_sheets(candidates, rows, root, out_dir, page_size=PAGE_SIZE):
    """Pair thumbnails (pairs/<a>_<b>.jpg) + sheet_NNN.html. Returns list of pages."""
    out_dir = Path(out_dir)
    root = Path(root)
    by_id = {r["image_id"]: r for r in rows}
    pages = max(1, -(-len(candidates) // page_size))
    names = []
    for pg in range(pages):
        chunk = candidates[pg * page_size:(pg + 1) * page_size]
        items = []
        for i, c in enumerate(chunk):
            a, b = by_id[c["image_id_a"]], by_id[c["image_id_b"]]
            rel = "pairs/%s_%s.jpg" % (c["image_id_a"], c["image_id_b"])
            if not (out_dir / rel).exists():
                pair_thumbnail(root / a["path"], root / b["path"], out_dir / rel)
            items.append(
                '<div class="pair" id="p%d"><div class="meta"><b>%s</b> vs <b>%s</b> | reason: %s | '
                'pHash dist %s | dHash dist %s | %sx%s vs %sx%s</div>'
                '<img loading="lazy" src="%s" alt="pair">'
                '<div class="names">A: %s<br>B: %s</div>'
                '<label><input type="radio" name="d%d" value="confirm" onclick="setv(%d,\'confirm\')"> confirm</label> '
                '<label><input type="radio" name="d%d" value="reject" onclick="setv(%d,\'reject\')"> reject</label> '
                '<label><input type="radio" name="d%d" value="blank" onclick="setv(%d,\'blank\')" checked> undecided</label></div>'
                % (i, c["image_id_a"], c["image_id_b"], c["reason"], c["phash_dist"], c["dhash_dist"],
                   a.get("width", "?"), a.get("height", "?"), b.get("width", "?"), b.get("height", "?"),
                   html.escape(rel), html.escape(" | ".join(a["aliases"])),
                   html.escape(" | ".join(b["aliases"])), i, i, i, i, i, i))
        nav = " ".join('<a href="sheet_%03d.html">%d</a>' % (p + 1, p + 1) for p in range(pages))
        pairs_js = json.dumps([[c["image_id_a"], c["image_id_b"]] for c in chunk])
        name = "sheet_%03d.html" % (pg + 1)
        (out_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (out_dir / name).write_text(_PAGE % dict(page=pg + 1, pages=pages, nav=nav,
                                                 items="\n".join(items), pairs=pairs_js),
                                    encoding="utf-8")
        names.append(name)
    return names


# ---------------------------------------------------------------- decisions / union-find
class UnionFind:
    def __init__(self, items):
        self.parent = {i: i for i in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # smaller id is the root so group ids are deterministic
            if rb < ra:
                ra, rb = rb, ra
            self.parent[rb] = ra


def read_decisions(paths):
    """Merge decision files. Returns (confirmed set, rejected set) of sorted id tuples.
    A pair with conflicting decisions across rows is treated as rejected."""
    confirmed, rejected = set(), set()
    for p in paths:
        with open(p, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                d = (r.get("decision") or "").strip().lower()
                key = tuple(sorted((r["image_id_a"].strip(), r["image_id_b"].strip())))
                if d == "confirm":
                    confirmed.add(key)
                elif d == "reject":
                    rejected.add(key)
                elif d not in ("", "blank"):
                    raise ValueError("bad decision %r for %s" % (d, key))
    return confirmed - rejected, rejected


def source_groups(image_ids, confirmed, rejected=()):
    """-> ({image_id: source_group_id}, conflicts). Conflict = rejected pair that ended
    up in the same group via transitivity (needs the user to resolve)."""
    ids = sorted(set(image_ids))
    uf = UnionFind(ids)
    for a, b in confirmed:
        if (a, b) in set(rejected):
            continue
        for x in (a, b):
            if x not in uf.parent:
                raise KeyError("decision refers to unknown image_id %s" % x)
        uf.union(a, b)
    groups = {i: uf.find(i) for i in ids}
    conflicts = sorted((a, b) for a, b in rejected
                       if a in groups and b in groups and groups[a] == groups[b])
    return groups, conflicts
