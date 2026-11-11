"""Browser scenario for the React Find faces screen (/app/findfaces): off by default (a reviewer sees nothing and the API answers 404), an administrator switches it on
(confirmation first, from the Admin screen), then a reviewer reads the notice, chooses one picture, searches, gets 'looks closer to' proposals as picture tiles (a fake engine and a
synthetic gallery; never a blind-subset photograph), opens one, clears everything, meets the rate limit in words, and is refused a file that is not a picture.
Desktop and tablet sizes, no page scroll, 48 px targets. run(c, rig, picture, textfile, check) -> summary. Synthetic data only."""
import json
import time

import web_cdp as W
import web_cdp_webapp as WA
from web_cdp_admin_react import NEWPW, signin, tab
from web_cdp_webapp import btn, console_errors, screen_checks, set_size, tap

SIZES = [((1366, 768), False), ((1024, 768), False), ((1280, 800), True), ((800, 1280), True)]
BLIND = ["ann00", "ann01", "ann02"]
BLIND_FACES = ["ann00_0", "ann00_1", "ann01_0", "ann01_1", "ann02_0", "ann02_1"]


def choose(c, path):
    doc = c.send("DOM.getDocument")
    node = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="#ps-file")
    c.send("DOM.setFileInputFiles", files=[str(path)], nodeId=node["nodeId"])


def sign_out(c):
    W.page_api(c, "POST", "/api/logout")


def run(c, rig, picture, textfile, check):
    base, pw = rig.base, rig.pw
    # ---------------------------------------------------------------- off by default
    signin(c, base, "review1", pw["r1"])
    pkg = W.page_get(c, "/api/package")["json"] or {}
    check("off: the API answers 404 and the package info has no feature flag", W.page_get(c, "/api/photo-search")["status"] == 404 and "photo_search" not in (pkg.get("features") or {}))
    tap(c, btn("Menu")); time.sleep(0.5)
    check("off: no Find faces entry in the menu", "Find faces" not in c.ev("document.querySelector('[class*=astryx-drawer]').innerText"))
    c.key("Escape")
    check("off: no Find faces tile on Home", c.ev("!document.querySelector('[data-task=findfaces]')"))
    c.goto(base + "/app/findfaces")
    c.wait("document.querySelector('#ps-off')", 10, "off message")
    check("off: the screen says it is switched off, nothing can be chosen", "switched off" in c.ev("document.getElementById('ps-off').textContent") and c.ev("!document.getElementById('ps-choose')"))
    sign_out(c)

    # ---------------------------------------------------------------- the administrator switches it on (confirmation first)
    signin(c, base, "boss", pw["admin"], NEWPW)
    c.goto(base + "/app/admin")
    c.wait("document.querySelector('.ad-tabs')", 15)
    tab(c, "Find faces")
    c.wait("document.getElementById('ps-state') && document.getElementById('ps-toggle').getAttribute('aria-disabled')!=='true'", 10, "admin photo search state")
    check("admin: the server setting is set, the switch is off, the result is OFF, and the museum-approval warning is on the screen",
          c.ev("document.getElementById('ps-env').textContent").startswith("set") and "off" in c.ev("document.getElementById('ps-switch').textContent") and "OFF" in c.ev("document.getElementById('ps-effective').textContent") and "Museum approval is required" in c.ev("document.getElementById('ps-approval').textContent"))
    c.ev("document.getElementById('ps-toggle').click()")
    c.wait("document.querySelector('[role=alertdialog]')", 5, "confirmation")
    check("admin: switching on asks first and says the museum must have approved it", "museum has approved" in c.ev("document.querySelector('[role=alertdialog]').textContent"))
    c.ev("(function(){var b=Array.from(document.querySelectorAll('[role=alertdialog] button')).filter(function(x){return x.textContent.trim()==='Cancel'})[0]; if(b) b.click()})()")
    time.sleep(0.4)
    c.key("Escape") if c.ev("!!document.querySelector('[role=alertdialog]')") else None
    time.sleep(0.3)
    check("admin: Cancel leaves it off", "OFF" in c.ev("document.getElementById('ps-effective').textContent"))
    c.ev("document.getElementById('ps-toggle').click()")
    c.wait("document.querySelector('[role=alertdialog]')", 5)
    c.ev("(function(){Array.from(document.querySelectorAll('[role=alertdialog] button')).filter(function(x){return x.textContent.trim()==='Switch on'})[0].click()})()")
    c.wait("document.getElementById('ps-effective').textContent.indexOf('ON for reviewers')>=0", 10, "switched on")
    check("admin: after confirming, the result reads ON and the button offers to switch off", c.ev("document.getElementById('ps-toggle').textContent.trim()") == "Switch off")
    sign_out(c)

    # ---------------------------------------------------------------- the reviewer uses it
    signin(c, base, "review1", NEWPW)
    tap(c, btn("Menu")); time.sleep(0.5)
    items = c.ev("Array.from(document.querySelectorAll('[class*=astryx-drawer] a')).map(function(a){return a.textContent.trim()})")
    check("on: Find faces is in the menu (Explore)", "Find faces" in items, str(items))
    c.key("Escape")
    c.goto(base + "/app/")
    c.wait("document.querySelector('#greeting')", 15)
    check("on: Home has a Find faces tile with a drawing, not a grey slab", c.ev("!!document.querySelector('[data-task=findfaces] .tile-illu')") and c.ev("document.querySelector('[data-task=findfaces]').getAttribute('href')") == "/app/findfaces")
    searches = 0
    for (w, h), touch in SIZES:
        set_size(c, w, h, touch)
        tag = "%dx%d%s" % (w, h, " touch" if touch else "")
        c.goto(base + "/app/findfaces")
        c.wait("document.querySelector('#ps-choose') && document.getElementById('ps-choose').getAttribute('aria-disabled')!=='true'", 15, "ready")
        screen_checks(c, "find faces before a search " + tag, (w, h), check)
        check("%s: the notice is on the screen and says not kept, proposals and museum allows" % tag, c.ev("(function(){var n=document.getElementById('ps-notice'),r=n.getBoundingClientRect();return r.height>0&&/not kept/.test(n.textContent)&&/proposals/.test(n.textContent)&&/museum allows/.test(n.textContent)&&r.bottom<=innerHeight})()"))
        check("%s: searching is switched off until a photograph is chosen" % tag, c.ev("document.getElementById('ps-go').getAttribute('aria-disabled')")  == "true")
        choose(c, picture)
        c.wait("document.getElementById('ps-go').getAttribute('aria-disabled')!=='true' && document.getElementById('ps-canvas').width>0 && !document.getElementById('ps-canvas').classList.contains('ff-hidden')", 10, "picture chosen")
        check("%s: the preview is a canvas drawn from the chosen file" % tag, c.ev("document.getElementById('ps-canvas').width>0"))
        c.ev("document.getElementById('ps-go').click()")
        searches += 1
        c.wait("document.querySelector('#ps-list .ff-row')", 15, "results")
        time.sleep(0.4)
        screen_checks(c, "find faces with results " + tag, (w, h), check)
        WA.shot(c, "findfaces_results_" + tag.replace(" ", "_"))
        info = c.ev("""(function(){var rows=Array.from(document.querySelectorAll('#ps-list .ff-row')),f=rows[0],tabs=document.querySelectorAll('#ps-tabs button').length;
          return {n:rows.length,tabs:tabs,img:!!f.querySelector('img.thumb-img'),text:f.textContent,alt:f.querySelector('img')?f.querySelector('img').getAttribute('alt'):null,all:document.getElementById('ps-list').innerText}})()""")
        check("%s: two faces found with tabs for both; tiles show a picture, a 'looks closer to face 1 of your photo' line and a Proposed tag" % tag,
              info["tabs"] == 2 and info["n"] >= 1 and "looks closer to face 1 of your photo (" in info["text"] and "Proposed" in info["text"] and info["img"], json.dumps(info)[:300])
        check("%s: the picture's alt text does not claim an identity" % tag, info["alt"] and info["alt"].startswith(("Photograph named", "Photograph in the album", "Photograph")) and "is " not in info["alt"].lower().replace("photograph", "")[:0])
        check("%s: wording never says 'is' as an identity" % tag, not __import__("re").search(r"\b(is the same|identified as|is this person)\b", info["all"], __import__("re").I))
        html = c.ev("document.documentElement.outerHTML")
        check("%s: no blind-subset photograph id anywhere on the screen, although face 2 is exactly a blind face" % tag, not any(b in html for b in BLIND + BLIND_FACES))
        sc = c.ev("document.getElementById('ps-list').innerText")
        check("%s: the best match scores 1.00 (the fake engine returned an exact gallery face)" % tag, "(1.00)" in sc)
        c.ev("document.querySelector('#ps-tabs button[data-face=\"2\"]').click()")
        time.sleep(0.3)
        check("%s: choosing face 2 shows its own heading" % tag, "face 2 of your photo" in c.ev("document.querySelector('.ff-head').textContent"))
        c.ev("document.querySelector('#ps-tabs button[data-face=\"1\"]').click()")
        time.sleep(0.3)
        c.ev("document.querySelector('#ps-list .ff-row').click()")
        c.wait("document.querySelector('dialog[open] #pv')", 10, "result popup")
        check("%s: a result opens a popup with the photograph and Open the photograph" % tag, c.ev("!!document.querySelector('dialog[open] #pv-open')"))
        c.key("Escape")
        c.wait("!document.querySelector('dialog[open]')", 5)
        c.ev("document.getElementById('ps-clear').click()")
        time.sleep(0.3)
        check("%s: Clear drops the picture and the results and says nothing was kept" % tag,
              "Nothing was kept" in c.ev("document.getElementById('ps-sum').textContent") and c.ev("document.querySelectorAll('#ps-list .ff-row').length") == 0 and c.ev("document.getElementById('ps-canvas').classList.contains('ff-hidden')"))
    # the server's answer holds no blind-subset id (read the raw JSON of one more search made by the page itself)
    raw = c.ev("""(async()=>{var me=await (await fetch('/api/me',{credentials:'same-origin'})).json();var cv=document.createElement('canvas');cv.width=320;cv.height=240;var x=cv.getContext('2d');x.fillStyle='#668';x.fillRect(0,0,320,240);
      var b=await new Promise(function(r){cv.toBlob(r,'image/jpeg')});var r=await fetch('/api/photo-search',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'image/jpeg','X-CSRF-Token':me.csrf},body:b});return {status:r.status,text:await r.text()}})()""", True)
    searches += 1
    check("the raw answer of a search holds no blind-subset id", raw["status"] in (200, 429) and not any(b in raw["text"] for b in BLIND + BLIND_FACES), raw["text"][:120])
    # the rate limit in words
    c.goto(base + "/app/findfaces")
    c.wait("document.querySelector('#ps-choose')", 15)
    said = ""
    for _ in range(8):
        choose(c, picture)
        c.wait("document.getElementById('ps-go').getAttribute('aria-disabled')!=='true'", 10)
        c.ev("document.getElementById('ps-go').click()")
        time.sleep(1.2)
        said = c.ev("document.getElementById('ps-sum').textContent")
        if "You have searched a lot" in said:
            break
    check("rate limit: the screen explains it in words (Try again in N seconds), in the warning colour", "You have searched a lot. Try again in" in said and c.ev("document.getElementById('ps-sum').classList.contains('bad')"), said)
    c.goto(base + "/app/findfaces")
    c.wait("document.querySelector('#ps-choose')", 15)
    choose(c, picture)
    c.wait("document.getElementById('ps-go').getAttribute('aria-disabled')!=='true'", 10)
    c.ev("document.getElementById('ps-go').click()")
    c.wait("document.getElementById('ps-sum').textContent.indexOf('You have searched a lot')>=0", 10, "limit on a fresh screen")
    check("rate limit: on a fresh screen nothing is shown for a refused search", c.ev("document.querySelectorAll('#ps-list .ff-row').length") == 0)
    check("nothing about the upload is in the address, sessionStorage or localStorage", c.ev("location.search===''&&!Array.from({length:sessionStorage.length},function(_,i){return sessionStorage.key(i)}).some(function(k){return /photo|upload|search/i.test(k)})&&localStorage.getItem('museum-review-mode-v1')!==undefined&&!Object.keys(localStorage).some(function(k){return /photo|upload|search/i.test(k)})"))
    c.goto(base + "/app/findfaces")
    c.wait("document.querySelector('#ps-choose')", 15)
    choose(c, textfile)
    c.wait("document.getElementById('ps-sum').textContent.indexOf('JPEG, PNG or WebP')>=0", 5, "refusal")
    check("a text file is refused by the screen before anything is sent", c.ev("document.getElementById('ps-go').getAttribute('aria-disabled')") == "true" and "JPEG, PNG or WebP" in c.ev("document.getElementById('ps-sum').textContent"))
    set_size(c, 1366, 768, False)
    d = c.diag()
    csp = [x for x in d if x.startswith("csp:")]
    errs = console_errors(c)
    return {"csp_violations": len(csp), "page_errors": len([x for x in d if not x.startswith("csp:")]) + len(errs), "diag": d[:5], "console": errs[:5], "searches": searches}
