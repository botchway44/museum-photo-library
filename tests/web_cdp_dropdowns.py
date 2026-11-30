"""Open dropdown lists (Astryx Selector via Pick) in a real browser: one clean list, plain rows.
Regression for the bug where a broad [class*="astryx-select"] field rule gave every part of the open list (option rows, label spans, check icon, panel)
its own 2px field border. Checks, per list and per viewport (1024x768, 768x1024): no option has a border; no child of an option has a border or outline;
the option row is >= 48 px high; the panel is inside the window and either shows every option or scrolls inside itself; the closed trigger's inner
parts (icon) have no border. run(c, rig) -> list of (name, ok, detail). Synthetic data only."""
import json
import time

import web_cdp as W
import web_cdp_a11y as A

CHECK = r"""(function(){
  var opts=Array.from(document.querySelectorAll('[role=listbox] [role=option]')).filter(function(o){return o.getBoundingClientRect().height>0}); var bad=[];
  function bw(s){return ['Top','Right','Bottom','Left'].some(function(k){return s['border'+k+'Style']!=='none'&&parseFloat(s['border'+k+'Width'])>0})}
  opts.forEach(function(o){
    var s=getComputedStyle(o), r=o.getBoundingClientRect();
    if(bw(s)) bad.push('option has a border: '+o.textContent.slice(0,20));
    if(r.height<47.5) bad.push('option under 48 px: '+Math.round(r.height));
    o.querySelectorAll('*').forEach(function(x){var c=getComputedStyle(x); if(bw(c)) bad.push('child border '+x.tagName+'.'+String(x.className.baseVal===undefined?x.className:'').slice(0,30)); if(c.outlineStyle!=='none'&&parseFloat(c.outlineWidth)>0) bad.push('child outline '+x.tagName)});
  });
  var lb=opts.length?opts[0].closest('[role=listbox]'):null, pr=lb&&lb.getBoundingClientRect(), iw=innerWidth, ih=innerHeight;
  var inside=!!pr&&pr.left>=-1&&pr.top>=-1&&pr.right<=iw+1&&pr.bottom<=ih+1;
  var scrolls=!!lb&&(lb.scrollHeight<=lb.clientHeight+1||/auto|scroll/.test(getComputedStyle(lb).overflowY));
  var panels=0, e=lb; while(e&&e.tagName!=='DIALOG'&&e.tagName!=='BODY'){var s2=getComputedStyle(e); if(bw(s2)) panels++; e=e.parentElement}
  var trig=Array.from(document.querySelectorAll('.pick [class*=astryx-selector-indicator-icon]')).filter(function(i){return bw(getComputedStyle(i))}).length;
  return {n:opts.length,bad:bad.slice(0,5),inside:inside,scrolls:scrolls,panelBorders:panels,trigIconBorders:trig};
})()"""


def one_list(c, name, opener, idx, check, vp):
    c.ev("document.querySelectorAll(%s)[%d].click()" % (json.dumps(opener), idx))
    c.wait("document.querySelector('[role=listbox] [role=option]')", 5, name)
    time.sleep(0.5)
    r = c.ev(CHECK)
    tag = "%s [%s]" % (name, vp)
    check(tag + ": options are plain rows (no border on an option or inside it, rows >= 48 px)", r["n"] >= 2 and not r["bad"], str(r))
    check(tag + ": the list is one panel (one border, none on the closed field's icon), inside the window, nothing cut off", r["panelBorders"] <= 1 and r["trigIconBorders"] == 0 and r["inside"] and r["scrolls"], str(r))
    c.key("Escape")
    time.sleep(0.4)


def run(c, rig):
    res = []

    def check(n, ok, d=""):
        res.append((n, bool(ok), d))
    A.signin(c, rig.base, "review1", rig.pw["r1"])
    for vp, w, h in A.VIEWPORTS:
        A.set_viewport(c, w, h)
        c.goto(rig.base + "/app/browse")
        c.wait("document.querySelector('#btn-filter')", 15)
        time.sleep(1)
        c.ev("document.querySelector('#btn-filter').click()")
        c.wait("document.querySelector('dialog[open] #filters')", 5)
        time.sleep(0.4)
        for i, nm in enumerate(("browse filter: album", "browse filter: kind")):
            one_list(c, nm, "dialog[open] #filters [role=combobox]", i, check, vp)
        c.goto(rig.base + "/app/graph")
        c.wait("document.querySelector('#btn-options')", 15)
        time.sleep(1)
        c.ev("document.querySelector('#btn-options').click()")
        c.wait("document.querySelector('dialog[open] #g-options')", 5)
        time.sleep(0.4)
        for i, nm in enumerate(("graph options: album", "graph options: steps")):
            one_list(c, nm, "dialog[open] #g-options [role=combobox]", i, check, vp)
    # the album-folder pill on a review task is a real button that opens that album in a popup and gives focus back
    blind = [i["id"] for i in (rig.section.get("images", []) if isinstance(rig.section, dict) else []) if i.get("blind")] or ["ann00", "ann01", "ann02"]
    for vp, w, h in A.VIEWPORTS:
        A.set_viewport(c, w, h)
        c.goto(rig.base + "/app/review/pair")
        c.wait("document.querySelector('.rv-tag-btn')", 15)
        time.sleep(0.8)
        t = c.ev("(function(){var b=document.querySelector('.rv-tag-btn'),r=b.getBoundingClientRect();return {tag:b.tagName,label:b.getAttribute('aria-label'),h:r.height,w:r.width,url:location.pathname}})()")
        check("album pill [%s]: a button named 'Open album folder ...', 48 px" % vp, t["tag"] == "BUTTON" and (t["label"] or "").startswith("Open album folder ") and t["h"] >= 47.5 and t["w"] >= 47.5, str(t))
        c.ev("document.querySelector('.rv-tag-btn').focus(); document.querySelector('.rv-tag-btn').click()")
        c.wait("document.querySelector('dialog[open] #rv-album-pop .ex-note')", 8, "album popup")
        pics = c.ev("Array.from(document.querySelectorAll('dialog[open] .rv-albumpic')).map(function(i){return i.getAttribute('src')})")
        check("album pill [%s]: the popup opens (photographs of the album, or a plain note when none can be shown) and lists no blind-pass image" % vp, not any(b in p for p in pics for b in blind) and c.ev("document.querySelector('dialog[open] #rv-album-pop').innerText").count('photograph') >= 1, str(pics)[:200])
        c.key("Escape")
        c.wait("!document.querySelector('dialog[open]')", 5)
        time.sleep(0.3)
        f = c.ev("(function(){var a=document.activeElement;return {cls:String(a.className),path:location.pathname}})()")
        check("album pill [%s]: closing returns focus to the pill and keeps the place in the task" % vp, "rv-tag-btn" in f["cls"] and f["path"] == "/app/review/pair", str(f))
    return res
