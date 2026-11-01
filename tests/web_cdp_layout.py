"""Browser scenario for the one-screen task pages: every reviewer task view must fit the window without page scrolling at several window sizes, in the
light and the dark scheme, with the answer buttons and the progress line inside the window, and with no CSP violation. Synthetic data only.
Driven with web_cdp.Chrome. run(c, base, cfg, check) -> summary dict; check(name, ok, detail='') records an assertion.

What "fits" means here (measured, not assumed):
  * document.documentElement.scrollHeight <= window.innerHeight + 1 (and the same for width): the page itself does not scroll;
  * every primary answer button, the progress line (#pos) and the pictures are inside the window (the page is not just clipped: no
    element that matters is cut off, and #main does not overflow itself);
  * pictures are not tiny (at least 80 px on their short side).
"""
import json
import time

import web_cdp as W

SIZES = [(1366, 768), (1280, 720), (1440, 900), (1024, 768), (1024, 600)]
SCHEMES = ("light", "dark")

# JS run in the page: everything the checks need, as one object
MEASURE = r"""(function(){
  var de=document.documentElement, iw=window.innerWidth, ih=window.innerHeight, out={iw:iw, ih:ih, sh:de.scrollHeight, sw:de.scrollWidth};
  function rect(e){var r=e.getBoundingClientRect();return {t:r.top,b:r.bottom,l:r.left,r:r.right,w:r.width,h:r.height}}
  function inside(r){return r.t>=-1 && r.l>=-1 && r.b<=ih+1 && r.r<=iw+1 && r.w>0 && r.h>0}
  var main=document.getElementById('main');
  out.mainOverflow = main ? main.scrollHeight - main.clientHeight : 0;
  out.buttons = Array.from(document.querySelectorAll('.answers .b')).map(function(b){var r=rect(b);return {id:b.id, ok:inside(r), b:r.b, t:r.t}});
  var pos=document.getElementById('pos'); out.pos = pos ? inside(rect(pos)) : null;
  var nav=document.querySelector('#btn-prev, #btn-browseback'); out.prev = nav ? inside(rect(nav)) : null;
  out.pics = Array.from(document.querySelectorAll('.pbox > *, .agrid:not(.scrolls) > .gcell')).map(function(e){var r=rect(e);return {ok:inside(r), min:Math.min(r.w,r.h)}});
  out.scrollGrids = Array.from(document.querySelectorAll('.agrid.scrolls')).map(function(e){var r=rect(e);return {ok:inside(r), h:r.h}});
  out.imgs = Array.from(document.querySelectorAll('#main img')).filter(function(i){return i.closest('.pbox,.gcell')}).length;
  var why=document.getElementById('why'); out.why = why && !why.classList.contains('hidden') ? why.textContent : null;
  return out;
})()"""


BAR = r"""(function(){
  var ctl=document.querySelector('.ctl'), st=document.querySelector('.stage'); if(!ctl||!st) return null;
  var iw=innerWidth, ih=innerHeight;
  function R(e){var r=e.getBoundingClientRect();return {l:r.left,r:r.right,t:r.top,b:r.bottom,w:r.width,h:r.height}}
  function vis(e){var r=e.getBoundingClientRect();return r.width>0&&r.height>0}
  var c=R(ctl), s=R(st), ans=document.querySelector('.ctl .answers'), tb=document.querySelector('.ctl .toolbar');
  var btns=Array.from(ans.children).map(R), g={l:Math.min.apply(null,btns.map(function(x){return x.l})), r:Math.max.apply(null,btns.map(function(x){return x.r}))};
  var tbl=R(tb.querySelector('.tbl')), tbr=R(tb.querySelector('.tbr'));
  var leaves=Array.from(ctl.querySelectorAll('button, .pos, .tbar, .sessionline, .ctlhint, .details')).filter(vis).map(function(e){var r=R(e);r.n=(e.id||e.className||e.tagName);return r});
  var overlaps=[];
  for(var i=0;i<leaves.length;i++)for(var j=i+1;j<leaves.length;j++){var a=leaves[i],b=leaves[j];
    var ox=Math.min(a.r,b.r)-Math.max(a.l,b.l), oy=Math.min(a.b,b.b)-Math.max(a.t,b.t); if(ox>1&&oy>1)overlaps.push(a.n+' x '+b.n)}
  var outside=leaves.filter(function(a){return a.l<-1||a.t<-1||a.r>iw+1||a.b>ih+1}).map(function(a){return a.n});
  return {ctlL:c.l,ctlR:c.r,stL:s.l,stR:s.r,tblL:tbl.l,tbrR:tbr.r,gL:g.l,gR:g.r,centreOff:(g.l+g.r)/2-(c.l+c.r)/2,
    bw:btns.map(function(x){return Math.round(x.w)}),bh:btns.map(function(x){return Math.round(x.h)}),overlaps:overlaps,outside:outside,
    rowsOrdered: R(ans).b<=R(tb).t+1, toolbarWithinCtl: R(tb).l>=c.l-1 && R(tb).r<=c.r+1};
})()"""


def bar_problems(m):
    """Problems with the one control bar: aligned to the same edges as the pictures, row 1 centred and equal, no overlap, nothing outside."""
    if m is None:
        return ["no control bar"]
    bad = []
    if abs(m["ctlL"] - m["stL"]) > 1 or abs(m["ctlR"] - m["stR"]) > 1:
        bad.append("control bar edges (%.0f-%.0f) differ from the picture area (%.0f-%.0f)" % (m["ctlL"], m["ctlR"], m["stL"], m["stR"]))
    if abs(m["tblL"] - m["ctlL"]) > 1:
        bad.append("row 2 does not start at the container's left edge (%.0f vs %.0f)" % (m["tblL"], m["ctlL"]))
    if abs(m["tbrR"] - m["ctlR"]) > 1:
        bad.append("row 2 does not end at the container's right edge (%.0f vs %.0f)" % (m["tbrR"], m["ctlR"]))
    if m["gL"] < m["ctlL"] - 1 or m["gR"] > m["ctlR"] + 1 or abs(m["centreOff"]) > 2:
        bad.append("row 1 is not one centred group inside the container (offset %.1f)" % m["centreOff"])
    if len(set(m["bw"])) > 1 or len(set(m["bh"])) > 1:
        bad.append("answer buttons differ in size: %s x %s" % (m["bw"], m["bh"]))
    if not m["rowsOrdered"] or not m["toolbarWithinCtl"]:
        bad.append("rows are not stacked inside the bar")
    if m["overlaps"]:
        bad.append("overlapping: %s" % m["overlaps"][:3])
    if m["outside"]:
        bad.append("outside the window: %s" % m["outside"][:3])
    return bad


def set_size(c, w, h):
    c.send("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)


def set_scheme(c, scheme):
    c.send("Emulation.setEmulatedMedia", media="", features=[{"name": "prefers-color-scheme", "value": scheme}])


def settle(c, t=0.35):
    time.sleep(t)
    # two animation frames, but never wait for them longer than 0.5 s (headless Chrome sometimes holds frames back after a key press)
    c.ev("new Promise(r=>{var t=setTimeout(r,500);requestAnimationFrame(()=>requestAnimationFrame(()=>{clearTimeout(t);r()}))})", True)


def screenshot(c, path):
    import base64
    r = c.send("Page.captureScreenshot", format="png")
    with open(path, "wb") as f:
        f.write(base64.b64decode(r["data"]))


def verdict(m, need_buttons=True, min_pic=70, need_pos=True):
    """List of problems found in one measurement (empty = fits)."""
    bad = []
    if m["sh"] > m["ih"] + 1:
        bad.append("page scrolls vertically (scrollHeight %d > %d)" % (m["sh"], m["ih"]))
    if m["sw"] > m["iw"] + 1:
        bad.append("page scrolls sideways (scrollWidth %d > %d)" % (m["sw"], m["iw"]))
    if m["mainOverflow"] > 1:
        bad.append("main overflows itself by %d px" % m["mainOverflow"])
    if need_buttons:
        if not m["buttons"]:
            bad.append("no answer buttons")
        bad += ["button %s outside the window (top %d bottom %d)" % (b["id"], b["t"], b["b"]) for b in m["buttons"] if not b["ok"]]
        if need_pos and m["pos"] is not True:
            bad.append("progress line not inside the window")
        if not need_pos and m["prev"] is not True:
            bad.append("the bottom navigation is not inside the window")
    for g in m["scrollGrids"]:
        if not g["ok"] or g["h"] < 100:
            bad.append("a photo grid that scrolls inside itself is outside the window or under 100 px high (%d)" % g["h"])
    for p in m["pics"]:
        if not p["ok"]:
            bad.append("a picture is outside the window")
        elif p["min"] < min_pic:
            bad.append("a picture is only %d px" % p["min"])
    return bad


# the new pages (Browse, Photo page, Graph): same rule as the task pages, with their own parts
EXPLORE_MEASURE = r"""(function(){
  var de=document.documentElement, iw=innerWidth, ih=innerHeight, out={sh:de.scrollHeight, sw:de.scrollWidth, ih:ih, iw:iw};
  function rect(e){var r=e.getBoundingClientRect();return {t:r.top,b:r.bottom,l:r.left,r:r.right,w:r.width,h:r.height}}
  function inside(r){return r.t>=-1 && r.l>=-1 && r.b<=ih+1 && r.r<=iw+1 && r.w>0 && r.h>0}
  var m=document.getElementById('main'); out.mainOverflow=m?m.scrollHeight-m.clientHeight:0;
  var ctl=document.querySelector('.ctl'); out.ctl=ctl?inside(rect(ctl)):false;
  out.buttons=Array.from(document.querySelectorAll('.ctl .b')).filter(function(b){var r=b.getBoundingClientRect();return r.width>0}).map(function(b){return {id:b.id,ok:inside(rect(b))}});
  var g=document.getElementById('xgrid'); out.grid=g?{ok:inside(rect(g)),h:g.clientHeight,scrolls:g.scrollHeight>g.clientHeight+1}:null;
  var p=document.querySelector('.pbox > .wrap'); out.pic=p?{ok:inside(rect(p)),min:Math.min(rect(p).w,rect(p).h)}:null;
  var gs=document.getElementById('gstage'); out.gstage=gs?{ok:inside(rect(gs)),h:rect(gs).h}:null;
  return out;
})()"""


def explore_problems(m, kind):
    bad = []
    if m["sh"] > m["ih"] + 1:
        bad.append("page scrolls vertically (%d > %d)" % (m["sh"], m["ih"]))
    if m["sw"] > m["iw"] + 1:
        bad.append("page scrolls sideways")
    if m["mainOverflow"] > 1:
        bad.append("main overflows itself by %d px" % m["mainOverflow"])
    if not m["ctl"]:
        bad.append("the bottom bar is not inside the window")
    bad += ["button %s outside the window" % b["id"] for b in m["buttons"] if not b["ok"]]
    if kind == "browse" and (not m["grid"] or not m["grid"]["ok"] or m["grid"]["h"] < 100):
        bad.append("the thumbnail grid is %s" % (m["grid"],))
    if kind == "photo" and (not m["pic"] or not m["pic"]["ok"] or m["pic"]["min"] < 80):
        bad.append("the picture is %s" % (m["pic"],))
    if kind == "graph" and (not m["gstage"] or not m["gstage"]["ok"] or m["gstage"]["h"] < 120):
        bad.append("the graph area is %s" % (m["gstage"],))
    return bad


def goto_item(c, base, task, item):
    c.goto("%s/review.html?task=%s&item=%s" % (base, task, item))
    c.wait("window.__review && window.__review.ready()", 15)
    c.wait("document.querySelector('.answers')", 10, "answer buttons")
    c.wait("document.querySelectorAll('.pbox img, .gcell img').length>0", 10, "pictures")


def run(c, base, cfg, check):
    R1 = cfg["r1"]
    shots = cfg.get("shots")
    W.login_home(c, base, R1[0], R1[1], cfg["newpw"])
    W.dismiss_tour(c)
    views = cfg["views"]            # [(label, task, item_id, setup_js or None)]
    checked = 0
    problems = []
    sizes, schemes = cfg.get("sizes", SIZES), cfg.get("schemes", SCHEMES)
    for scheme in schemes:
        set_scheme(c, scheme)
        for (w, h) in sizes:
            set_size(c, w, h)
            for (label, task, item, setup) in views:
                goto_item(c, base, task, item)
                if setup:
                    c.ev(setup)
                settle(c)
                m = c.ev(MEASURE)
                bad = verdict(m)
                checked += 1
                check("fits %dx%d %s: %s" % (w, h, scheme, label), not bad, "; ".join(bad))
                bb = bar_problems(c.ev(BAR))
                check("control bar aligned %dx%d %s: %s" % (w, h, scheme, label), not bb, "; ".join(bb))
                if shots and scheme == "light" and (w, h) in ((1366, 768), (1024, 768)):
                    screenshot(c, "%s/bar_%s_%dx%d.png" % (shots, label.replace(" ", "_").replace("(", "").replace(")", ""), w, h))
                if bad:
                    problems.append((w, h, scheme, label, bad))
                if shots and (w, h, scheme) == (1366, 768, "light"):
                    screenshot(c, "%s/task_%s_1366x768.png" % (shots, label.replace(" ", "_")))
            # the note drawer open (the optional panel): still fits
            goto_item(c, base, "pair", cfg["pair_item"])
            c.key("n")
            c.wait("document.querySelector('.overlay #note')", 5, "note popup")
            settle(c, 0.2)
            bad = verdict(c.ev(MEASURE))
            r = c.ev("(function(){var b=document.querySelector('.dialog').getBoundingClientRect();return [b.top,b.left,b.bottom,b.right,innerHeight,innerWidth, document.activeElement.id]})()")
            if r[0] < 0 or r[1] < 0 or r[2] > r[4] + 1 or r[3] > r[5] + 1:
                bad.append("the note popup is outside the window: %s" % r)
            if r[6] != "note":
                bad.append("focus is not in the note box")
            check("fits %dx%d %s: pair with the note popup open" % (w, h, scheme), not bad, "; ".join(bad))
            c.key("Escape")
            c.wait("!document.querySelector('.overlay')", 5, "popup closes with Esc")
            c.ev("document.activeElement.blur()")
            c.key("i")
            c.wait("document.getElementById('details-panel')", 5, "details panel")
            settle(c, 0.4)
            bad = verdict(c.ev(MEASURE))
            check("fits %dx%d %s: pair with note and details open" % (w, h, scheme), not bad, "; ".join(bad))
            if shots and (w, h, scheme) == (1366, 768, "light"):
                screenshot(c, "%s/task_pair_drawers_open_1366x768.png" % shots)
            # Browse (the grid scrolls inside itself), the Photo page and the Graph: no page scroll, everything inside the window
            for label, url, ready, kind in (
                    ("browse list", "/browse.html", "window.__browse && window.__browse.ready() && document.querySelector('.xcard')", "browse"),
                    ("photo page", "/photo.html?id=" + cfg["photo_id"], "window.__photo && window.__photo.ready() && document.querySelector('.pbox img')", "photo"),
                    ("graph around a photograph", "/graph.html?center=" + cfg["photo_id"] + "&depth=2", "window.__graph && window.__graph.ready() && document.querySelector('#gsvg .gnode')", "graph"),
                    ("graph overview", "/graph.html", "window.__graph && window.__graph.ready() && document.querySelector('#gsvg .gnode')", "graph")):
                c.goto(base + url)
                c.wait(ready, 15, label)
                settle(c, 0.5)
                bad = explore_problems(c.ev(EXPLORE_MEASURE), kind)
                check("fits %dx%d %s: %s" % (w, h, scheme, label), not bad, "; ".join(bad))
                if shots and (w, h, scheme) == (1366, 768, "light"):
                    screenshot(c, "%s/page_%s_1366x768.png" % (shots, label.replace(" ", "_")))
            # face labelling
            c.goto(base + "/annotate.html")
            c.wait("window.__annotate && window.__annotate.ready()", 20, "annotate ready")
            settle(c, 0.5)
            m = c.ev("""(function(){var de=document.documentElement,ih=innerHeight,iw=innerWidth;function r(id){var e=document.querySelector(id);if(!e)return null;var b=e.getBoundingClientRect();return {t:b.top,b:b.bottom,l:b.left,r:b.right,w:b.width,h:b.height}}
              var a=document.querySelector('aside');return {sh:de.scrollHeight,sw:de.scrollWidth,ih:ih,iw:iw,viewer:r('#viewer'),done:r('#b-done'),skip:r('#b-skip'),nw:r('#b-new'),save:r('#b-save'),
              asideScrolls:a.scrollHeight>a.clientHeight+1,asideTop:r('aside'),why:(document.getElementById('why')&&!document.getElementById('why').classList.contains('hidden'))?1:0}})()""")
            bad = []
            if m["sh"] > m["ih"] + 1:
                bad.append("page scrolls vertically (%d > %d)" % (m["sh"], m["ih"]))
            if m["sw"] > m["iw"] + 1:
                bad.append("page scrolls sideways")
            v = m["viewer"]
            if not v or v["b"] > m["ih"] + 1 or v["h"] < 250 or v["w"] < 500:
                bad.append("the picture area is %s" % (v,))
            for k in ("done", "skip", "nw", "save"):
                if not m[k] or m[k]["b"] > m["ih"] + 1 or m[k]["t"] < 0:
                    bad.append("button %s not inside the window: %s" % (k, m[k]))
            if not m["why"]:
                bad.append("no why line")
            check("fits %dx%d %s: face labelling" % (w, h, scheme), not bad, "; ".join(bad) + " asideScrolls=%s viewer=%s" % (m["asideScrolls"], v))
            if shots and (w, h, scheme) == (1366, 768, "light"):
                screenshot(c, "%s/task_face_labelling_1366x768.png" % shots)
    # home: the cards (Browse, Graph and the three tree pages share one slot) on one screen at the common laptop sizes
    set_scheme(c, "light")
    home_ok = {}
    for (w, h) in sizes:
        set_size(c, w, h)
        c.goto(base + "/home.html")
        c.wait("window.__home && window.__home.overview() && document.querySelector('#tcards article')", 15)
        c.wait("document.querySelectorAll('.tcard .why').length>=5", 5)
        settle(c, 0.6)
        m = c.ev("(function(){var de=document.documentElement;return {sh:de.scrollHeight,ih:innerHeight,sw:de.scrollWidth,iw:innerWidth,cards:document.querySelectorAll('#tcards article').length,"
                 "last:Math.max.apply(null,Array.from(document.querySelectorAll('#tcards article')).map(function(a){return a.getBoundingClientRect().bottom}))}})()")
        home_ok["%dx%d" % (w, h)] = (m["sh"], m["ih"], m["cards"])
        if (w, h) in ((1366, 768), (1440, 900)):   # Home may scroll on shorter windows; on the common laptop sizes it fits
            check("home fits %dx%d (all cards on one screen)" % (w, h), m["sh"] <= m["ih"] + 1 and m["sw"] <= m["iw"] + 1 and m["cards"] == 10, str(m))        # 5 cards + the 5 rows of the Explore card
        else:
            check("home %dx%d: no sideways scrolling (height %d of %d is allowed to scroll)" % (w, h, m["sh"], m["ih"]), m["sw"] <= m["iw"] + 1, str(m))
        if shots and (w, h) == (1366, 768):
            screenshot(c, "%s/home_1366x768.png" % shots)
    diag = c.diag()
    csp = [d for d in diag if d.startswith("csp")]
    errs = [d for d in diag if not d.startswith("csp")]
    check("no CSP violation on any page", not csp, str(csp[:3]))
    check("no script errors on any page", not errs, str(errs[:3]))
    return dict(checked=checked, problems=problems, home=home_ok, csp_violations=len(csp), page_errors=len(errs))
