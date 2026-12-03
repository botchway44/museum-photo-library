#!/usr/bin/env python
"""Task L1: static HTML viewer of faces, suggestions and 'looks like' chains.
Writes var/outputs/linkview/index.html + thumbs/ (max 400px). Never modifies originals.
All suggestions are marked 'suggestion, not confirmed'; scores are similarities, not probabilities.
Usage: .venv/bin/python scripts/analysis/render_links.py
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import people as P  # noqa: E402

THUMB = 400

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Looks-like link viewer</title>
<style>
body{font:14px system-ui,sans-serif;margin:0;background:#f4f4f2;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ccc;padding:8px 12px;z-index:5}
header input{width:min(420px,60vw);padding:6px;font-size:14px}
.note{color:#8a3b00;font-size:12px;margin-top:4px}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;padding:12px}
.card{background:#fff;border:1px solid #ddd;cursor:pointer;padding:4px;font-size:11px;word-break:break-word}
.card img{width:100%;height:120px;object-fit:cover;display:block}
#detail{padding:12px;display:none}
.wrap{position:relative;display:inline-block;max-width:100%}
.wrap img{max-width:min(100%,640px);display:block}
.box{position:absolute;border:2px solid #e63946;box-sizing:border-box}
.box span{position:absolute;top:-1.4em;left:0;background:#e63946;color:#fff;font-size:11px;padding:0 3px}
.sug{margin:3px 0}.tag{font-size:11px;color:#8a3b00}
a{color:#0b5cad;cursor:pointer;text-decoration:underline}
.chain a{margin-right:10px}
.weak{color:#b00020;font-weight:600}
</style></head><body>
<header><input id="q" placeholder="search by name or file name"> <span id="count"></span>
<div class="note">All matches are <b>suggestions, not confirmed</b>. Scores are cosine similarity, not probability. Names come from filename leads (provisional).</div></header>
<div id="grid"></div><div id="detail"></div>
<script>
const DATA=__DATA__;
const byId={};DATA.images.forEach(i=>byId[i.id]=i);
const $=s=>document.querySelector(s);
function el(t,a,txt){const e=document.createElement(t);if(a)Object.assign(e,a);if(txt!==undefined)e.textContent=txt;return e}
function link(id,label){const a=el('a',{href:'#img='+id},label||byId[id].file);return a}
function renderGrid(){
  const q=$('#q').value.toLowerCase().trim(),g=$('#grid');g.replaceChildren();let n=0;
  for(const i of DATA.images){
    if(q&&!i.search.includes(q))continue;n++;if(n>600)continue;
    const c=el('div',{className:'card'});c.append(el('img',{src:'thumbs/'+i.id+'.jpg',loading:'lazy'}));
    c.append(el('div',0,i.file));if(i.lead)c.append(el('div',{className:'tag'},'lead: '+i.lead));
    c.append(el('div',{className:'tag'},i.faces.length+' face(s)'));
    c.onclick=()=>{location.hash='img='+i.id};g.append(c)}
  $('#count').textContent=n+' photos'+(n>600?' (showing 600; refine search)':'')}
function renderDetail(id){
  const i=byId[id],d=$('#detail');d.replaceChildren();if(!i){d.style.display='none';$('#grid').style.display='grid';return}
  d.style.display='block';$('#grid').style.display='none';
  d.append(el('a',{href:'#'},'< back to all photos'));d.append(el('h3',0,i.file));
  d.append(el('div',{className:'tag'},'category: '+i.cat+(i.lead?' | filename lead (provisional): '+i.lead:'')));
  const w=el('div',{className:'wrap'});w.append(el('img',{src:'thumbs/'+i.id+'.jpg'}));
  i.faces.forEach((f,k)=>{const b=el('div',{className:'box'});b.style.cssText='left:'+f.x+'%;top:'+f.y+'%;width:'+f.w+'%;height:'+f.h+'%';b.append(el('span',0,'face '+(k+1)));w.append(b)});
  d.append(w);
  if(!i.faces.length)d.append(el('p',0,'No faces detected.'));
  i.faces.forEach((f,k)=>{
    d.append(el('h4',0,'Face '+(k+1)+' (detector score '+f.score+')'));
    if(!f.sug.length)d.append(el('div',0,'No suggestions.'));
    f.sug.forEach(s=>{const p=el('div',{className:'sug'});
      p.append(el('span',0,'looks like '+s.name+' ('+s.score+') - via '));p.append(link(s.img));
      p.append(el('span',{className:'tag'},'  suggestion, not confirmed; similarity, not probability'));d.append(p)})});
  d.append(el('h4',0,'Photos connected by "looks like" hops (max '+DATA.max_hops+', similarity >= '+DATA.min_score+')'));
  if(!i.chain.length)d.append(el('div',0,'None.'));
  const c=el('div',{className:'chain'});
  i.chain.forEach(h=>{const s=el('span');s.append(link(h.img));s.append(el('span',{className:'tag'},' hop '+h.hop+' sim '+h.score+(h.via?' via ':'')));
    if(h.weak)s.append(el('span',{className:'weak'},' [weak: a link on this chain scores below '+DATA.weak_below+']'));
    if(h.via)s.append(link(h.via));s.append(el('br'));c.append(s)});
  d.append(c);window.scrollTo(0,0)}
function route(){const m=location.hash.match(/img=([0-9a-f]+)/);renderDetail(m?m[1]:null);if(!m)renderGrid()}
$('#q').oninput=renderGrid;window.onhashchange=route;route();
</script></body></html>"""


def make_thumb(src, dst):
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im.draft("RGB", (THUMB * 2, THUMB * 2))
        im = ImageOps.exif_transpose(im)
        if getattr(im, "n_frames", 1) > 1:
            im.seek(0)
        im = im.convert("RGB")
        im.thumbnail((THUMB, THUMB))
        im.save(dst, "JPEG", quality=80)


def build_data(rows, det_dir, sugs, edges, people_names, image_leads, max_hops, min_score, sug_k, weak_below=0.5):
    """Pure: assemble the JSON blob embedded in the page."""
    rowmap = {r["image_id"]: r for r in rows}
    imgs = []
    for r in rows:
        iid = r["image_id"]
        faces = []
        dp = Path(det_dir) / (iid + ".json")
        if dp.exists():
            det = json.loads(dp.read_text())
            w, h = float(r["width"]), float(r["height"])
            for f in det.get("faces", []):
                x, y, bw, bh = f["box"]
                faces.append(dict(id=f["face_id"], x=round(100 * x / w, 2), y=round(100 * y / h, 2),
                                  w=round(100 * bw / w, 2), h=round(100 * bh / h, 2),
                                  score=round(float(f.get("score", 0)), 2),
                                  sug=[dict(name=people_names.get(pk, pk), score="%.2f" % sc, img=simg)
                                       for pk, sc, simg in sugs.get(f["face_id"], [])][:sug_k]))
        lead = image_leads.get(iid)
        file = Path(r["path"]).name
        chain = []
        if edges:
            for n, (hop, sc, via, weakest) in sorted(L.neighbourhood(edges, iid, max_hops, min_score).items(),
                                            key=lambda t: (t[1][0], -t[1][1], t[0])):
                if n in rowmap:
                    chain.append(dict(img=n, hop=hop, score="%.2f" % sc, via=via if hop > 1 else None,
                                      weak=bool(weakest < weak_below)))
        search = (file + " " + (r.get("name_lead") or "") + " " + (lead.display_name if lead else "")).lower()
        imgs.append(dict(id=iid, file=file, cat=r["category"], lead=r.get("name_lead") or "",
                         faces=faces, chain=chain, search=search, **({"name_meta": r["name_meta"]} if r.get("name_meta") else {})))
    return dict(images=imgs, max_hops=max_hops, min_score=min_score, weak_below="%.2f" % weak_below)


def main(argv=None):
    ap = argparse.ArgumentParser()
    d = ROOT / "data/private"
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--detections", default=str(ROOT / "var/outputs/detections"))
    ap.add_argument("--suggestions", default=str(d / "face_suggestions.csv"))
    ap.add_argument("--edges", default=str(d / "link_edges.csv"))
    ap.add_argument("--people", default=str(d / "people_leads.csv"))
    ap.add_argument("--out", default=str(ROOT / "var/outputs/linkview"))
    ap.add_argument("--max-hops", type=int, default=2)
    ap.add_argument("--min-score", type=float, default=0.4)
    ap.add_argument("--weak-below", type=float, default=0.5, help="chains containing a link below this score are labelled weak")
    ap.add_argument("--edge-max-faces", type=int, default=0, help="only use edges between images with <= N faces (0 = all)")
    ap.add_argument("--sug-k", type=int, default=5)
    ap.add_argument("--limit", type=int, default=0, help="debug: only first N manifest rows")
    ap.add_argument("--skip-thumbs", action="store_true")
    a = ap.parse_args(argv)
    rows = L.read_rows(a.manifest)
    if a.limit:
        rows = rows[:a.limit]
    names = {}
    if Path(a.people).exists():
        for r in L.read_rows(a.people):
            names[r["person_key"]] = r["display_name"]
    sugs = defaultdict(list)
    for r in L.read_rows(a.suggestions):
        sugs[r["face_id"]].append((int(r["rank"]), r["person_key"], float(r["score"]), r["supporting_image_id"]))
    sugs = {k: [(pk, sc, im) for _, pk, sc, im in sorted(v)] for k, v in sugs.items()}
    edges = {}
    if Path(a.edges).exists():
        for r in L.read_rows(a.edges):
            edges[(r["image_a"], r["image_b"])] = float(r["score"])
    if a.edge_max_faces:
        keep = {(r["image_a"], r["image_b"]) for r in L.read_rows(a.edges) if int(r.get("max_faces_in_pair") or 0) <= a.edge_max_faces}
        edges = {k: v for k, v in edges.items() if k in keep}
    _, leads = P.build_people_leads(rows)
    data = build_data(rows, a.detections, sugs, edges, names, leads, a.max_hops, a.min_score, a.sug_k, a.weak_below)
    out = Path(a.out)
    (out / "thumbs").mkdir(parents=True, exist_ok=True)
    failed = []
    if not a.skip_thumbs:
        for r in rows:
            dst = out / "thumbs" / (r["image_id"] + ".jpg")
            if dst.exists():
                continue
            try:
                make_thumb(Path(a.root) / r["path"], dst)
            except Exception as e:  # keep going; report at the end
                failed.append((r["path"], str(e)))
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    (out / "index.html").write_text(PAGE.replace("__DATA__", blob))
    print(json.dumps(dict(images=len(rows), with_faces=sum(1 for i in data["images"] if i["faces"]),
                          thumbs_failed=len(failed), out=str(out / "index.html"))))
    for p, e in failed[:10]:
        print("thumb failed:", p, e, file=sys.stderr)


if __name__ == "__main__":
    main()
