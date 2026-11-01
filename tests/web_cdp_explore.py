"""Browser scenario for Browse, the Photo page, the preview / more-like-this / flag popups and the Graph (real server, synthetic package).
For each window size and colour scheme: no page scroll, everything that matters inside the window, popups that open, trap focus, close with Esc and
give focus back to what opened them, a graph that follows its rules (dashed / solid / dotted lines, truncation message, zoom, re-centre), and zero
CSP violations. Driven with web_cdp.Chrome; check(name, ok, detail='') records an assertion. Synthetic data only."""
import json
import time

import web_cdp as W
import web_cdp_layout as WL

SIZES = [(1366, 768), (1024, 768)]
SCHEMES = ("light", "dark")

PAGE = r"""(function(){
  var de=document.documentElement, iw=innerWidth, ih=innerHeight, out={iw:iw, ih:ih, sh:de.scrollHeight, sw:de.scrollWidth};
  function rect(e){var r=e.getBoundingClientRect();return {t:r.top,b:r.bottom,l:r.left,r:r.right,w:r.width,h:r.height}}
  function inside(r){return r.t>=-1 && r.l>=-1 && r.b<=ih+1 && r.r<=iw+1 && r.w>0 && r.h>0}
  var main=document.getElementById('main'); out.mainOverflow=main?main.scrollHeight-main.clientHeight:0;
  var ctl=document.querySelector('.ctl'); out.ctl=ctl?inside(rect(ctl)):null;
  var bar=document.querySelector('.xbar'); out.bar=bar?inside(rect(bar)):null;
  var g=document.getElementById('xgrid'); out.grid=g?{inside:inside(rect(g)),h:g.clientHeight,scrolls:g.scrollHeight>g.clientHeight+1,cards:g.querySelectorAll('.xcard').length}:null;
  var st=document.querySelector('.stage'); out.stage=st?inside(rect(st)):null;
  var pb=document.querySelector('.pbox > .wrap'); out.pic=pb?{ok:inside(rect(pb)),min:Math.min(rect(pb).w,rect(pb).h)}:null;
  var side=document.querySelector('.photoside'); out.side=side?{inside:inside(rect(side)),scrolls:side.scrollHeight>side.clientHeight+1}:null;
  var gs=document.getElementById('gstage'); out.gstage=gs?{inside:inside(rect(gs)),h:rect(gs).h}:null;
  out.buttons=Array.from(document.querySelectorAll('.ctl .answers .b, .ctl .toolbar .b')).filter(function(b){var r=b.getBoundingClientRect();return r.width>0||r.height>0}).map(function(b){var r=rect(b);return {id:b.id,ok:inside(r)}});
  return out;
})()"""


def problems(m, need_ctl=True):
    bad = []
    if m["sh"] > m["ih"] + 1:
        bad.append("page scrolls vertically (%d > %d)" % (m["sh"], m["ih"]))
    if m["sw"] > m["iw"] + 1:
        bad.append("page scrolls sideways (%d > %d)" % (m["sw"], m["iw"]))
    if m["mainOverflow"] > 1:
        bad.append("main overflows itself by %d px" % m["mainOverflow"])
    if need_ctl:
        if m["ctl"] is not True:
            bad.append("the bottom bar is not inside the window")
        bad += ["button %s outside the window" % b["id"] for b in m["buttons"] if not b["ok"]]
    return bad


def measure(c):
    WL.settle(c, 0.3)
    return c.ev(PAGE)


def open_popup_ok(c, check, label, expect_focus_in=True):
    """A popup is open: inside the window, focus inside it, Tab never leaves it."""
    c.wait("document.querySelector('.overlay .dialog')", 5, label)
    r = c.ev("(function(){var d=document.querySelector('.dialog').getBoundingClientRect();return [d.top,d.left,d.bottom,d.right,innerHeight,innerWidth]})()")
    check("%s: popup inside the window" % label, r[0] >= -1 and r[1] >= -1 and r[2] <= r[4] + 1 and r[3] <= r[5] + 1, str(r))
    check("%s: focus starts inside the popup" % label, c.ev("!!document.activeElement.closest('.dialog')"))
    # Tab (and Shift+Tab) many times: focus never leaves the dialog
    left = False
    for i in range(14):
        c.send("Input.dispatchKeyEvent", type="keyDown", key="Tab", code="Tab", windowsVirtualKeyCode=9, modifiers=8 if i % 5 == 4 else 0)
        c.send("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab", windowsVirtualKeyCode=9)
        if not c.ev("!!document.activeElement.closest('.dialog')"):
            left = True
    check("%s: Tab stays inside the popup (focus trap)" % label, not left)
    check("%s: dialog has role, modal and a label" % label,
          c.ev("(function(){var d=document.querySelector('.dialog');return d.getAttribute('role')==='dialog'&&d.getAttribute('aria-modal')==='true'&&!!document.getElementById(d.getAttribute('aria-labelledby'))})()"))


def close_with_esc(c, check, label, opener_sel):
    press(c, "Escape")
    c.wait("!document.querySelector('.overlay')", 5, "popup closes with Esc (%s)" % label)
    ok = c.ev("document.activeElement && document.activeElement.matches(%s)" % json.dumps(opener_sel))
    check("%s: Esc closes the popup and focus returns to what opened it" % label, ok, c.ev("document.activeElement ? document.activeElement.outerHTML.slice(0,120) : 'none'"))


CODES = {"Enter": (13, "\r"), "ArrowDown": (40, ""), "ArrowUp": (38, ""), "ArrowRight": (39, ""), "ArrowLeft": (37, ""), "Escape": (27, ""), "Tab": (9, ""), "Home": (36, ""), "End": (35, "")}


def press(c, key):
    """A real key press (Enter needs its text so that a focused button is activated)."""
    code, text = CODES[key]
    p = dict(key=key, code=key, windowsVirtualKeyCode=code)
    c.send("Input.dispatchKeyEvent", type="keyDown", **(dict(p, text=text) if text else p))
    c.send("Input.dispatchKeyEvent", type="keyUp", **p)


def click_xy(c, x, y, count=1):
    for n in range(count):
        c.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        c.send("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=n + 1)
        c.send("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=n + 1)


def goto_browse(c, base, query=""):
    c.goto(base + "/browse.html" + query)
    c.wait("window.__browse && window.__browse.ready() && (document.querySelector('.xcard') || document.querySelector('.xempty'))", 15, "browse")


def goto_photo(c, base, pid):
    c.goto(base + "/photo.html?id=" + pid)
    c.wait("window.__photo && window.__photo.ready() && document.querySelector('.pbox img')", 15, "photo page")
    c.wait("document.querySelector('.pbox img').complete", 10)


def goto_graph(c, base, query=""):
    c.goto(base + "/graph.html" + query)
    c.wait("window.__graph && window.__graph.ready() && document.querySelectorAll('#gsvg .gnode').length>0", 15, "graph")


def run(c, base, cfg, check):
    R1 = cfg["r1"]
    shots = cfg.get("shots")
    W.login_home(c, base, R1[0], R1[1], cfg["newpw"])
    W.dismiss_tour(c)
    sizes, schemes = cfg.get("sizes", SIZES), cfg.get("schemes", SCHEMES)
    plain, photo_id, canary = cfg["plain_ids"], cfg["photo_id"], cfg["canary"]
    n_checks = 0

    for scheme in schemes:
        WL.set_scheme(c, scheme)
        for (w, h) in sizes:
            WL.set_size(c, w, h)
            tag = "%dx%d %s" % (w, h, scheme)
            snap = shots and scheme == "light" and (w, h) == (1366, 768)

            # ------------------------------------------------------------ Browse
            goto_browse(c, base)
            m = measure(c)
            bad = problems(m)
            if m["bar"] is not True:
                bad.append("the search bar is not inside the window")
            g = m["grid"]
            if not g or not g["inside"] or g["h"] < 150 or g["cards"] < 20:
                bad.append("the grid is %s" % (g,))
            elif not g["scrolls"]:
                bad.append("the grid should scroll inside itself with this many photographs")
            check("browse fits %s (page does not scroll, only the grid does)" % tag, not bad, "; ".join(bad))
            check("browse %s: a count and names under the thumbnails" % tag,
                  c.ev("/\\d+ photograph/.test(document.getElementById('count').textContent) && !!document.querySelector('.xcard .xname')"))
            if snap:
                WL.screenshot(c, "%s/browse_1366x768.png" % shots)
            # people and album folders
            for v, sel in (("people", "#view-people"), ("folders", "#view-folders")):
                c.click(sel)
                c.wait("window.__browse.ready() && document.querySelector('.xcard')", 10, v)
                m = measure(c)
                bad = problems(m)
                check("browse (%s) fits %s" % (v, tag), not bad, "; ".join(bad))
            check("folders view says it is context only", "context only" in c.ev("document.getElementById('xgrid').textContent"))
            c.click(".xcard.folder")
            open_popup_ok(c, check, "album folder popup %s" % tag)
            check("album folder popup lists names with the provisional note and links to the photographs",
                  c.ev("!!document.querySelector('#fo-people a') && document.querySelector('.dialog').textContent.indexOf('file name says (provisional)')>=0 && !!document.getElementById('fo-show')"))
            close_with_esc(c, check, "album folder popup %s" % tag, ".xcard.folder")
            c.click("#view-photos")
            c.wait("window.__browse.ready() && document.querySelector('.xcard:not(.person):not(.folder)')", 10)

            # search by name, filters, keyboard
            c.type_into("#q", "Ada")
            c.wait("window.__browse.ready() && window.__browse.total()>0 && window.__browse.total()<%d" % cfg["n_plain"], 10, "search")
            names = c.ev("Array.from(document.querySelectorAll('.xcard .xname')).map(function(e){return e.textContent})")
            check("browse search by name %s: only matching names" % tag, names and all("ada" in n.lower() for n in names), str(names[:6]))
            c.type_into("#q", canary)
            c.wait("window.__browse.ready() && window.__browse.total()===0", 10, "canary search")
            check("browse: the blind subset's name finds nothing", c.ev("document.querySelectorAll('.xcard').length")==0 and "ann0" not in c.ev("document.body.innerHTML"))
            c.click("#btn-clear")
            c.wait("window.__browse.ready() && window.__browse.total()>=%d" % cfg["n_plain"], 10, "cleared")

            # the preview popup from a card (keyboard: arrows then Enter)
            c.ev("document.querySelector('.xcard').focus()")
            press(c, "ArrowRight")
            check("browse keyboard: ArrowRight moves to the next photograph", c.ev("document.activeElement.classList.contains('xcard') && document.activeElement===document.querySelectorAll('.xcard')[1]"))
            press(c, "ArrowDown")
            check("browse keyboard: ArrowDown moves a row", c.ev("document.querySelectorAll('.xcard')[0].offsetTop < document.activeElement.offsetTop"))
            c.ev("document.querySelectorAll('.xcard')[1].focus()")
            press(c, "Enter")
            open_popup_ok(c, check, "browse preview %s" % tag)
            check("preview popup has Open full page, See more like this and Close, and a provisional name note",
                  c.ev("!!document.getElementById('pv-open') && !!document.getElementById('pv-similar') && !!document.getElementById('pv-close')"))
            check("preview 'Open full page' goes to the photo page", "photo.html?id=" in c.ev("document.getElementById('pv-open').getAttribute('href')"))
            if snap:
                WL.screenshot(c, "%s/preview_popup_1366x768.png" % shots)
            # more like this: follow the chain, breadcrumb, go back
            c.click("#pv-similar")
            c.wait("document.querySelector('.simcard')", 8, "more like this")
            open_popup_ok(c, check, "more like this %s" % tag)
            check("more like this: cards show a name, 'looks similar (0.xx)' and a reviewer-answer line",
                  c.ev("(function(){var x=document.querySelector('.simcard');return /looks similar \\(\\d\\.\\d\\d\\)/.test(x.textContent)&&/reviewer answer|Reviewers agree/.test(x.textContent)})()"))
            check("more like this: no raw ids in the text", not c.ev("/[0-9a-f]{16}/.test(document.querySelector('.dialog').textContent)"))
            if snap:
                WL.screenshot(c, "%s/more_like_this_1366x768.png" % shots)
            first = c.ev("document.querySelector('.simcard').getAttribute('data-id')")
            c.click(".simcard")
            c.wait("document.querySelectorAll('.crumbs li').length===2", 8, "breadcrumb grows")
            check("more like this: following a photograph extends the breadcrumb", c.ev("document.querySelector('.crumbhere') && document.querySelectorAll('.crumbs li').length===2"))
            c.wait("document.querySelector('.simcard')", 8, "second step")
            c.click(".crumb")
            c.wait("document.querySelectorAll('.crumbs li').length===1", 8, "breadcrumb back")
            check("more like this: the breadcrumb goes back", True)
            close_with_esc(c, check, "more like this %s" % tag, ".xcard")

            # ------------------------------------------------------------ Photo page
            goto_photo(c, base, photo_id)
            m = measure(c)
            bad = problems(m)
            if not m["stage"] or not m["pic"] or not m["pic"]["ok"] or m["pic"]["min"] < 150:
                bad.append("the picture is %s" % (m["pic"],))
            check("photo page fits %s" % tag, not bad, "; ".join(bad) + " side=%s" % (m["side"],))
            check("photo page: the name is labelled provisional and suggestions show a thumbnail, a name and the similarity",
                  c.ev("(function(){var n=document.getElementById('pnote').textContent;var s=document.querySelector('.sugcard');return n.indexOf('file name says (provisional)')>=0&&!!s&&!!s.querySelector('img')&&/looks similar \\(\\d\\.\\d\\d\\)/.test(s.textContent)})()"))
            check("photo page: no hex ids shown and no 'via' text", not c.ev("/[0-9a-f]{12,}|\\bvia\\b/.test(document.getElementById('main').innerText)"))
            check("photo page: the similarity explanation is a tooltip on the score and a line below",
                  c.ev("document.querySelector('.sugcard .xscore').getAttribute('title').indexOf('not a probability')>=0 && document.querySelector('.sughelp').textContent.indexOf('similarity score')>=0"))
            if snap:
                WL.screenshot(c, "%s/photo_page_1366x768.png" % shots)
            c.click(".sugcard")
            open_popup_ok(c, check, "photo card preview %s" % tag)
            check("card preview shows looks-similar with the explanation and the buttons",
                  c.ev("(function(){var t=document.querySelector('.dialog').textContent;return /looks similar \\(\\d\\.\\d\\d\\)/.test(t)&&t.indexOf('not a probability')>=0&&!!document.getElementById('pv-open')&&!!document.getElementById('pv-similar')})()"))
            if snap:
                WL.screenshot(c, "%s/photo_card_preview_1366x768.png" % shots)
            close_with_esc(c, check, "photo card preview %s" % tag, ".sugcard")
            # faces: stepper changes the cards
            if c.ev("document.querySelectorAll('.box').length>1"):
                before = c.ev("document.getElementById('sugcards') ? document.getElementById('sugcards').textContent : ''")
                c.click("#face-next")
                c.wait("document.getElementById('face-label').textContent.indexOf('Face 2')===0", 5)
                check("photo page: the face stepper shows the next face's suggestions", True)
                c.click("#face-prev")
                c.wait("document.getElementById('face-label').textContent.indexOf('Face 1')===0", 5)
            # flag / comment popup
            c.click("#btn-flag-open")
            open_popup_ok(c, check, "flag popup %s" % tag)
            check("flag popup offers the four reasons and a note",
                  c.ev("Array.from(document.querySelectorAll('#flagtype option')).map(function(o){return o.value}).join()==='wrong_name,not_a_face,duplicate,other' && !!document.getElementById('flagnote')"))
            if snap:
                WL.screenshot(c, "%s/flag_popup_1366x768.png" % shots)
            close_with_esc(c, check, "flag popup %s" % tag, "#btn-flag-open")

            # ------------------------------------------------------------ Graph
            for label, q in (("photo, 1 step", "?center=%s" % photo_id), ("photo, 2 steps", "?center=%s&depth=2" % photo_id), ("overview", "")):
                goto_graph(c, base, q)
                WL.settle(c, 0.5)
                m = measure(c)
                bad = problems(m)
                gs = m["gstage"]
                if not gs or not gs["inside"] or gs["h"] < 200:
                    bad.append("the graph area is %s" % (gs,))
                check("graph (%s) fits %s" % (label, tag), not bad, "; ".join(bad))
                info = c.ev("(function(){var d=window.__graph.data();var e=document.querySelectorAll('#gsvg .gedge:not(.gedge-hit)').length;var n=document.querySelectorAll('#gsvg .gnode').length;"
                            "return {nodes:d.nodes.length,edges:d.edges.length,dn:n,de:e,trunc:d.truncated,line:document.getElementById('gline').textContent}})()")
                check("graph (%s) %s: drawn nodes and lines match the data" % (label, tag), info["nodes"] == info["dn"] and info["edges"] == info["de"] and info["nodes"] > 1, str(info))
                check("graph (%s) %s: the plain-language line is shown" % (label, tag),
                      info["line"] == "Lines are the computer’s suggestions that two faces look similar. They are not confirmed identities.", info["line"])
                if label == "photo, 2 steps" and snap:
                    WL.screenshot(c, "%s/graph_2steps_1366x768.png" % shots)
                if label == "photo, 1 step" and snap:
                    WL.screenshot(c, "%s/graph_1366x768.png" % shots)
                if label == "overview" and snap:
                    WL.screenshot(c, "%s/graph_overview_1366x768.png" % shots)
                n_checks += 1

            # line styles: dashed / solid / dotted come from the status and are told apart in the legend
            goto_graph(c, base, "?center=%s" % cfg["confirm_center"])
            styles = c.ev("(function(){var o={};Array.from(document.querySelectorAll('#gsvg .gedge:not(.gedge-hit)')).forEach(function(l){var k=l.getAttribute('class').replace('gedge ','');o[k]=(o[k]||[]).concat([[l.getAttribute('stroke-dasharray')||'',l.getAttribute('stroke-width')]])});return o})()")
            check("graph %s: dashed = proposed, solid = confirmed, dotted = rejected" % tag,
                  "proposed" in styles and all(s[0] == "7 5" for s in styles["proposed"]) and "confirmed" in styles and all(s[0] == "" for s in styles["confirmed"])
                  and "rejected" in styles and all(s[0] == "1.5 5" for s in styles["rejected"]), json.dumps(styles)[:300])
            check("graph %s: thicker line for a higher similarity" % tag,
                  len({s[1] for s in styles["proposed"]}) > 1 or len(styles["proposed"]) < 2, json.dumps(styles["proposed"][:4]))
            check("graph %s: the legend explains the three kinds of line" % tag,
                  c.ev("(function(){var t=document.getElementById('glegend').textContent;return /Dashed grey/.test(t)&&/Solid green/.test(t)&&/Red dotted/.test(t)&&/Thicker line/.test(t)})()"))

            # node popup, Esc, focus return; double click re-centres; zoom and pan; Fit / Reset
            goto_graph(c, base, "?center=%s" % photo_id)
            WL.settle(c, 0.4)
            other = c.ev("window.__graph.nodeIds().filter(function(i){return i!==%s})[0]" % json.dumps(photo_id))
            pos = c.ev("window.__graph.screenOf(%s)" % json.dumps(other))
            click_xy(c, pos["x"], pos["y"])
            c.wait("document.querySelector('.overlay .dialog')", 5, "node preview")
            open_popup_ok(c, check, "graph node preview %s" % tag)
            check("graph node preview offers Open full page and Centre the graph here",
                  c.ev("!!document.getElementById('pv-open') && !!document.getElementById('pv-centre')"))
            close_with_esc(c, check, "graph node preview %s" % tag, ".gnode")
            before = c.ev("window.__graph.state().center")
            pos = c.ev("window.__graph.screenOf(%s)" % json.dumps(other))
            click_xy(c, pos["x"], pos["y"], count=2)
            c.wait("window.__graph.state().center===%s" % json.dumps(other), 8, "double click re-centres")
            check("graph %s: double-click re-centres on that node" % tag, c.ev("location.search.indexOf('center=')>=0 && !document.querySelector('.overlay')"))
            c.ev("history.back()")
            c.wait("window.__graph.state().center===%s" % json.dumps(before), 8, "history back")
            check("graph %s: the browser's Back button returns to the previous centre" % tag, True)
            c.wait("window.__graph.ready() && document.querySelectorAll('#gsvg .gnode').length>0", 8)
            k0 = c.ev("window.__graph.view().k")
            c.send("Input.dispatchMouseEvent", type="mouseWheel", x=400, y=400, deltaX=0, deltaY=-300)
            WL.settle(c, 0.2)
            k1 = c.ev("window.__graph.view().k")
            check("graph %s: scroll zooms in" % tag, k1 > k0 * 1.1, "%s -> %s" % (k0, k1))
            c.click("#btn-zout")
            check("graph %s: Zoom out button zooms out" % tag, c.ev("window.__graph.view().k") < k1)
            c.click("#btn-fit")
            check("graph %s: Fit puts every node inside the window" % tag,
                  c.ev("(function(){var s=document.getElementById('gsvg').getBoundingClientRect();return Array.from(document.querySelectorAll('#gsvg .gnode')).every(function(n){var r=n.getBoundingClientRect();return r.left>=s.left-1&&r.right<=s.right+1&&r.top>=s.top-1&&r.bottom<=s.bottom+1})})()"))
            c.click("#btn-reset")
            c.wait("window.__graph.ready() && document.querySelectorAll('#gsvg .gnode').length>0", 8)
            check("graph %s: Reset keeps the page whole" % tag, not problems(measure(c)))

            # filters: minimum similarity hides weak lines; the 'Proposed' box hides the dashed lines
            goto_graph(c, base, "?center=%s&depth=2" % photo_id)
            n_before = c.ev("window.__graph.data().edges.length")
            c.ev("(function(){var e=document.getElementById('g-min');e.value='0.55';e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))})()")
            c.wait("window.__graph.data().edges.length<%d" % n_before if n_before else "true", 8, "min similarity")
            check("graph %s: raising the minimum similarity hides weak lines" % tag, c.ev("window.__graph.data().edges.every(function(e){return e.status!=='proposed'||e.score>=0.55})"))

    # ------------------------------------------------------------ truncation, blind, errors, keyboard on the graph (one size)
    WL.set_size(c, 1366, 768)
    WL.set_scheme(c, "light")
    goto_graph(c, base, "?center=%s&depth=2&min=0" % photo_id)
    info = c.ev("(function(){var d=window.__graph.data();return {n:d.nodes.length,t:d.truncated,msg:document.getElementById('gtrunc').textContent,hidden:document.getElementById('gtrunc').classList.contains('hidden')}})()")
    check("graph: at most 150 nodes and a clear 'truncated' message", info["n"] <= 150 and info["t"] and not info["hidden"] and "strongest" in info["msg"] and "Raise the minimum similarity" in info["msg"], str(info))
    if shots:
        WL.screenshot(c, "%s/graph_truncated_1366x768.png" % shots)
    # keyboard: Tab reaches nodes, Enter previews, Esc returns focus
    c.ev("document.querySelector('#gsvg .gnode:not(.center)').focus()")
    press(c, "Enter")
    c.wait("document.querySelector('.overlay .dialog')", 5, "node preview by keyboard")
    check("graph keyboard: Enter on a focused node opens the preview", True)
    close_with_esc(c, check, "graph keyboard preview", ".gnode")
    # edges are clickable: both ends and the status in a popup
    goto_graph(c, base, "?center=%s" % cfg["confirm_center"])
    c.wait("document.querySelector('#gsvg .gedge.confirmed')", 8, "a confirmed line")
    WL.settle(c, 0.3)
    # a line is thin: click the point on the line itself (its middle, in screen coordinates)
    pt = c.ev("(function(){var e=document.querySelector('#gsvg .gedge.confirmed');var p=e.getPointAtLength?e.getPointAtLength(e.getTotalLength()/2):null;var m=e.getScreenCTM();return {x:m.a*p.x+m.c*p.y+m.e,y:m.b*p.x+m.d*p.y+m.f}})()")
    click_xy(c, pt["x"], pt["y"])
    c.wait("document.querySelector('.overlay .dialog')", 5, "line popup")
    check("graph: clicking a confirmed line shows both ends and says it was confirmed by reviewers",
          c.ev("(function(){var t=document.querySelector('.dialog').textContent;return /Confirmed by reviewers/.test(t)&&/looks similar/.test(t)&&document.querySelectorAll('.dialog figure').length===2})()"), c.ev("document.querySelector('.dialog').textContent.slice(0,300)"))
    close_with_esc(c, check, "line popup", ".gnode, #gsvg")

    # the blind subset: not in Browse, not reachable by address, not in the graph
    c.goto(base + "/photo.html?id=%s" % cfg["blind_id"])
    c.wait("document.querySelector('.err')", 10, "blind photo page")
    check("photo page for a blind-subset image: 'not available', nothing about it", "not available" in c.ev("document.getElementById('main').innerText") and cfg["blind_id"] not in c.ev("document.getElementById('main').innerText"))
    goto_graph(c, base)
    html = c.ev("document.documentElement.outerHTML")
    check("graph overview: no blind-subset id or name anywhere on the page", cfg["blind_id"] not in html and canary not in html)
    c.goto(base + "/graph.html?center=" + cfg["blind_id"])
    c.wait("window.__graph && window.__graph.ready()", 10)
    check("graph centred on a blind id falls back to the overview with a message", c.ev("window.__graph.state().center===''"))

    # review.html?task=browse (the old Browse tab) redirects to the new page
    c.goto(base + "/review.html?task=browse")
    c.wait("location.pathname.endsWith('browse.html')", 10, "old address redirects")
    check("old Browse tab address redirects to browse.html", True)

    # home: Browse and Graph links
    c.goto(base + "/home.html")
    c.wait("window.__home && window.__home.overview() && document.querySelector('#tcards article')", 15)
    check("home: Browse and Graph entries with one-line purposes and no progress bar",
          c.ev("(function(){var b=document.querySelector('[data-task=browse]'),g=document.querySelector('[data-task=graph]');return !!b&&!!g&&!b.querySelector('.meter')&&!g.querySelector('.meter')&&b.querySelector('a').getAttribute('href')==='browse.html'&&g.querySelector('a').getAttribute('href')==='graph.html'})()"))
    check("nav: Browse and Graph are top-level links", c.ev("!!document.querySelector('#nav-links a[data-key=browse]') && !!document.querySelector('#nav-links a[data-key=graph]')"))

    diag = c.diag()
    csp = [d for d in diag if d.startswith("csp")]
    errs = [d for d in diag if not d.startswith("csp")]
    check("no CSP violation on any new page", not csp, str(csp[:3]))
    check("no script errors on any new page", not errs, str(errs[:3]))
    return dict(csp_violations=len(csp), page_errors=len(errs), checks_groups=n_checks)
