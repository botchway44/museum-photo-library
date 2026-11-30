"""Browser scenario for the React Browse, Photo, Look-alike map and Family screens: picture tiles that page, popups, touch sizes, no page scroll,
no overlap, pictures inside their tiles, and the blind-image canary (no blind id is requested or rendered by any of these screens).
Synthetic data only. run(c, base, cfg, check) -> summary dict. cfg: user, pw, newpw, package, blind (ids), r2=(user, pw, newpw)."""
import json
import time

import web_cdp as W
import web_cdp_webapp as WA
from web_cdp_review import SIZES, signin
from web_cdp_webapp import SCROLL, TOUCHABLE, btn, console_errors, field_check, set_size, tap

PICS = r"""(function(){
  var iw=innerWidth, ih=innerHeight, bad=[];
  var tiles=Array.from(document.querySelectorAll('.itile'));
  var sc0=document.querySelector('.mg-scroll'), vr=sc0?sc0.getBoundingClientRect():null;
  // the mosaic scrolls sideways: tiles beyond its edge, or cut by it, are not wholly on screen (their pictures load when they come near); the whole ones must be inside the window
  var onscreen=function(t){var r=t.getBoundingClientRect(); return r.width>0&&(!vr||(r.left>=vr.left-1&&r.right<=vr.right+1))};
  tiles.forEach(function(t){
    var r=t.getBoundingClientRect(); if(r.width===0||!onscreen(t)) return;
    if(r.left<-1||r.top<-1||r.right>iw+1||r.bottom>ih+1) bad.push('tile outside window');
    var im=t.querySelector('img'); if(!im) return;
    var ir=im.getBoundingClientRect();
    var sc=t.querySelector('.itile-scrim'); if(sc){var sr=sc.getBoundingClientRect(); if(sr.top<ir.bottom-1&&Math.min(sr.right,ir.right)-Math.max(sr.left,ir.left)>2) bad.push('title strip covers the picture'); if(ir.height<40) bad.push('picture under 40 px high')}
    if(ir.width>r.width+2||ir.height>r.height+2) bad.push('image overflows its tile');
    if(!im.getAttribute('width')||!im.getAttribute('height')) bad.push('image without width/height');
    if(im.getAttribute('loading')!=='lazy') bad.push('image not lazy');
    if(!im.complete||im.naturalWidth===0) bad.push('image not loaded');
  });
  var ov=0; for(var i=0;i<tiles.length;i++)for(var j=i+1;j<tiles.length;j++){var a=tiles[i].getBoundingClientRect(),b=tiles[j].getBoundingClientRect(); if(a.width&&b.width&&Math.min(a.right,b.right)-Math.max(a.left,b.left)>2&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>2) ov++}
  var bar=document.querySelector('.kiosk-bottom').getBoundingClientRect();
  var low=Math.max.apply(null,[0].concat(tiles.filter(onscreen).map(function(t){return t.getBoundingClientRect().bottom})));
  return {n:tiles.length,bad:bad.slice(0,4),overlaps:ov,aboveBar:low<=bar.top+1};
})()"""


UNDEF = "Array.from(document.querySelectorAll('img,image')).map(function(i){return i.getAttribute('src')||i.getAttribute('href')||''}).filter(function(s){return /undefined|null/.test(s)}).length"


def small_controls(c):
    return [t for t in c.ev(TOUCHABLE) if min(t["w"], t["h"]) < 47]


def screen(c, name, check, tiles=None):
    WA.shot(c, name.replace(" ", "_"))
    s = c.ev(SCROLL)
    check("%s: page does not scroll" % name, s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1 and s["bsh"] <= s["ih"] + 1, str(s))
    sm = small_controls(c)
    check("%s: every control is at least 48 px" % name, not sm, str(sm[:5]))
    check("%s: no picture asks for an undefined address" % name, c.ev(UNDEF) == 0, str(c.ev(UNDEF)))
    if tiles is not None:
        p = c.ev(PICS)
        check("%s: picture tiles inside the window, no overlap, images loaded, lazy, sized, within their tile" % name,
              p["n"] >= tiles and not p["bad"] and p["overlaps"] == 0 and p["aboveBar"], str(p))


seen_resources = []     # every URL the screens asked for
seen_html = []          # every page's markup


def harvest(c):
    seen_resources.extend(c.ev("performance.getEntriesByType('resource').map(function(e){return e.name})"))
    seen_html.append(c.ev("document.documentElement.innerHTML"))


def open_(c, base, path, cond):
    c.goto(base + "/app" + path)
    c.wait(cond, 15, path)
    time.sleep(0.6)


def api_as(c, base, user, pw, newpw):
    """Sign this browser in as another user through the API (fetch from the page); changes the first-time password."""
    js = ("(async()=>{await fetch('/api/logout',{method:'POST',credentials:'same-origin',headers:{'X-CSRF-Token':(await (await fetch('/api/me',{credentials:'same-origin'})).json()).csrf}});"
          "const r=await fetch('/api/login',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:%s,password:%s})});const j=await r.json();"
          "if(j.must_change){const p=await fetch('/api/me/password',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':j.csrf},body:JSON.stringify({old:%s,new:%s})});return p.status}return r.status})()"
          % (json.dumps(user), json.dumps(pw), json.dumps(pw), json.dumps(newpw)))
    return c.ev(js, True)


def run(c, base, cfg, check):
    pkg = cfg["package"]
    blind = cfg["blind"]
    # record, on every page, any picture that is ever given an undefined address (and where the page was)
    c.send("Page.addScriptToEvaluateOnNewDocument", source="""(function(){var seen=[];function chk(n){try{var u=n.getAttribute&&(n.getAttribute('src')||n.getAttribute('href'))||'';if(/undefined|null/.test(u)&&/^(IMG|image)$/i.test(n.nodeName)){seen.push(location.pathname+location.search+' '+u);sessionStorage.setItem('__undef',JSON.stringify(seen))}}catch(e){}}
      new MutationObserver(function(ms){ms.forEach(function(m){if(m.type==='attributes')chk(m.target);m.addedNodes&&m.addedNodes.forEach(function(n){if(n.nodeType===1){chk(n);n.querySelectorAll&&n.querySelectorAll('img,image').forEach(chk)}})})}).observe(document,{subtree:true,childList:true,attributes:true,attributeFilter:['src','href']})})()""")
    signin(c, base, cfg["user"], cfg["pw"], cfg["newpw"])
    c.wait("document.querySelector('dialog[open] #tour-skip')", 10)
    c.ev("document.querySelector('#tour-skip').click()")
    c.wait("!document.querySelector('dialog[open]')", 5)
    photo_id = [i["id"] for i in pkg["images"] if i["id"].startswith("img") and i["faces"]][0]

    # ---- every screen at every size
    for (w, h), touch in SIZES:
        set_size(c, w, h, touch)
        tag = "%s%s" % ((w, h), " touch" if touch else "")
        open_(c, base, "/browse", "document.querySelector('.itile')")
        screen(c, "browse photographs " + tag, check, tiles=3)
        field_check(c, "browse search " + tag, check, expect=1)
        c.ev("document.querySelector('#view-people').click()"); time.sleep(0.8)
        screen(c, "browse names " + tag, check, tiles=3)
        c.ev("document.querySelector('#view-folders').click()"); time.sleep(0.8)
        screen(c, "browse albums " + tag, check, tiles=1)
        open_(c, base, "/photo/" + photo_id, "document.querySelector('#ptitle')")
        screen(c, "photo page " + tag, check)
        sug = c.ev("document.querySelectorAll('#sugcards .fcard').length")
        check("photo page %s: suggestion tiles are pictures" % tag, sug >= 1, str(sug))
        open_(c, base, "/graph", "document.querySelector('.gnode')")
        screen(c, "look-alike map " + tag, check)
        small = c.ev("Array.from(document.querySelectorAll('.gnode')).filter(function(g){var r=g.querySelector('circle[fill=transparent]').getBoundingClientRect();return Math.min(r.width,r.height)<40}).length")
        check("map %s: every picture has a finger-sized touch area (>= 40 px)" % tag, small == 0, str(small))
        open_(c, base, "/family/hierarchy", "document.querySelector('.itile')")
        screen(c, "collection " + tag, check, tiles=1)
        open_(c, base, "/family/picture?person=Name%20Surname0", "document.querySelector('#pic-branches .itile')")
        screen(c, "looks closer to " + tag, check, tiles=2)
        open_(c, base, "/family/tree", "document.querySelector('#family')")
        time.sleep(0.5)
        screen(c, "family tree (nobody yet) " + tag, check)
        harvest(c)
    set_size(c, 1366, 768, False)

    # ---- Browse flows
    open_(c, base, "/browse", "document.querySelector('.itile')")
    total0 = c.ev("document.querySelector('#count').textContent")
    check("browse: the list says how many photographs there are", "photograph" in total0, total0)
    c.ev("document.querySelector('.itile').click()")
    c.wait("document.querySelector('dialog[open] #pv')", 5, "preview popup")
    txt = c.ev("document.querySelector('dialog[open] #pv').innerText")
    check("preview: no undefined picture address", c.ev(UNDEF) == 0, str(c.ev(UNDEF)))
    check("preview: says the name comes from the file name and is not checked", "not checked" in txt or "No name has been taken" in txt or "does not give a name" in txt, txt[:200])
    c.ev("document.querySelector('#pv-similar').click()")
    c.wait("document.querySelector('dialog[open] #sim-grid .itile')", 8, "similar popup")
    check("similar popup: no undefined picture address", c.ev(UNDEF) == 0)
    stxt = c.ev("document.querySelector('dialog[open] #sim').innerText")
    check("'Looks closer to…' says suggestions and shows how alike in plain words", "suggestions" in stxt.lower() and "looks alike (" in stxt and "similarity" not in stxt.lower(), stxt[:300])
    c.ev("document.querySelector('dialog[open] #sim-grid .itile').click()")
    time.sleep(0.8)
    check("following a card extends the path (breadcrumb)", c.ev("document.querySelectorAll('dialog[open] .ex-crumbs li').length") == 2)
    c.key("Escape")
    c.wait("!document.querySelector('dialog[open]')", 5)
    # search, filter popup
    WA.set_react(c, "#q", "Surname1")
    time.sleep(1.2)
    n1 = c.ev("document.querySelectorAll('.itile').length")
    check("browse: searching narrows the tiles", 0 < n1 < 18, str(n1))
    c.ev("document.querySelector('#btn-clear').click()"); time.sleep(0.8)
    c.ev("document.querySelector('#btn-filter').click()")
    c.wait("document.querySelector('dialog[open] #filters')", 5)
    check("filters are behind one Filter button", True)
    c.ev("document.querySelector('#f-cat [role=combobox]').click()")
    c.wait("Array.from(document.querySelectorAll('[role=option]')).some(function(o){return o.textContent.indexOf('From an album page')===0})", 5, "kind options")
    c.ev("Array.from(document.querySelectorAll('[role=option]')).filter(function(o){return o.textContent.indexOf('From an album page')===0})[0].click()")
    time.sleep(0.4)
    c.ev("document.querySelector('#btn-filter-apply').click()")
    time.sleep(1.0)
    check("browse: the kind filter is applied and shown in the address", "cat=" in c.ev("location.search"), c.ev("location.search"))
    c.ev("document.querySelector('#btn-clear').click()"); time.sleep(0.6)
    c.ev("document.querySelector('#view-people').click()"); time.sleep(0.8)
    c.ev("document.querySelector('.itile').click()")
    c.wait("document.querySelector('#chip-person')", 8, "person chip")
    c.wait("document.querySelectorAll('.itile').length>=1", 8, "their photographs")
    check("a name tile opens that person's photographs (chip with a way back)", c.ev("document.querySelectorAll('.itile').length") >= 1)
    c.ev("document.querySelector('#chip-clear').click()")
    c.ev("document.querySelector('#view-folders').click()"); time.sleep(0.8)
    c.ev("document.querySelector('.itile').click()")
    c.wait("document.querySelector('dialog[open] #folder-pop')", 5)
    check("album popup: no undefined picture address", c.ev(UNDEF) == 0)
    check("an album tile opens a popup with the names in it", "Names in this album" in c.ev("document.querySelector('dialog[open] #folder-pop').innerText"))
    c.key("Escape")

    # ---- quick jump: first / last, page number, letters (names)
    open_(c, base, "/browse", "document.querySelector('.itile')")
    pt = c.ev("document.querySelector('#pg-goto').textContent")
    check("browse: the page control shows 'Page 1 of N' with first and last buttons", pt.startswith("Page 1 of") and c.ev("!!document.querySelector('#pg-first') && !!document.querySelector('#pg-last')"), pt)
    c.ev("document.querySelector('#pg-last').click()"); time.sleep(1.0)
    check("browse: Last page goes to the last page", c.ev("document.querySelector('#pg-goto').textContent").split(" of ")[0].split(" ")[1] == pt.split(" of ")[1], c.ev("document.querySelector('#pg-goto').textContent"))
    c.ev("document.querySelector('#pg-goto').click()")
    c.wait("document.querySelector('dialog[open] #goto-num')", 5, "go-to popup")
    WA.set_react(c, "#goto-num", "2")
    c.ev("document.querySelector('#goto-go').click()")
    c.wait("!document.querySelector('dialog[open]')", 5)
    time.sleep(0.8)
    check("browse: typing a page number jumps there", c.ev("document.querySelector('#pg-goto').textContent").startswith("Page 2 of"), c.ev("document.querySelector('#pg-goto').textContent"))
    s_ = c.ev(SCROLL)
    check("browse with the page control: page does not scroll", s_["sh"] <= s_["ih"] + 1, str(s_))
    c.ev("document.querySelector('#view-people').click()"); time.sleep(1.0)
    c.ev("document.querySelector('#pg-goto').click()")
    c.wait("document.querySelector('dialog[open] #goto-letters')", 5, "letters")
    c.ev("Array.from(document.querySelectorAll('dialog[open] #goto-letters button')).filter(function(b){return b.textContent==='M'})[0].click()")
    c.wait("!document.querySelector('dialog[open]')", 10)
    time.sleep(1.0)
    first_title = c.ev("document.querySelector('.itile .itile-title').textContent").strip().lower()
    check("names: jumping to the letter M lands on names from M on (first tile: %s)" % first_title, first_title[:1] >= "m" or first_title[:1] in "0123456789" and False, first_title)
    c.ev("document.querySelector('#view-photos').click()"); time.sleep(0.8)

    # ---- Photo page flows: face stepper, flag popup, saved on the server
    open_(c, base, "/photo/" + photo_id, "document.querySelector('#ptitle')")
    nf = len([i for i in pkg["images"] if i["id"] == photo_id][0]["faces"])
    if nf > 1:
        c.ev("document.querySelector('#face-next').click()"); time.sleep(0.3)
        check("face stepper moves to face 2", "2 of" in c.ev("document.querySelector('#face-label').textContent"))
        c.key("[")
        time.sleep(0.3)
        check("key [ steps back", "1 of" in c.ev("document.querySelector('#face-label').textContent"))
    c.ev("document.querySelector('#btn-flag-open').click()")
    c.wait("document.querySelector('dialog[open] #flag-pop')", 5)
    c.ev("(function(){var e=document.querySelector('#comment');var d=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value');d.set.call(e,'looks like the wrong name');e.dispatchEvent(new Event('input',{bubbles:true}))})()")
    c.ev("document.querySelector('#btn-flag').click()")
    c.wait("!document.querySelector('dialog[open]')", 8)
    cm = W.page_get(c, "/api/comments")["json"]["comments"]
    check("flag and comment are saved on the server", cm.get(photo_id, {}).get("flag") is True and cm[photo_id]["comment"] == "looks like the wrong name", str(cm.get(photo_id)))
    check("the page now says flagged", "flagged" in c.ev("document.querySelector('#btn-flag-open').textContent").lower())
    c.ev("document.querySelector('#btn-flag-open').click()")
    c.wait("document.querySelector('dialog[open] #btn-unflag')", 5)
    c.ev("document.querySelector('#btn-unflag').click()")
    c.wait("!document.querySelector('dialog[open]')", 8)
    cm = W.page_get(c, "/api/comments")["json"]["comments"]
    check("removing the flag keeps the comment", cm.get(photo_id, {}).get("flag") is False and bool(cm[photo_id]["comment"]), str(cm.get(photo_id)))
    if nf >= 1:
        c.ev("document.querySelector('#sugcards .fcard').click()")
        c.wait("document.querySelector('dialog[open] #pv')", 5)
        check("a suggestion tile opens the preview with 'looks alike' and the how-alike note", "looks alike" in c.ev("document.querySelector('dialog[open] #pv').innerText"))
        c.key("Escape")

    # ---- the map: zoom, pan, tap, double tap, options
    open_(c, base, "/graph", "document.querySelector('.gnode')")
    n_lines0 = c.ev("document.querySelectorAll('.gedgeg').length")
    z0 = c.ev("document.querySelector('#gsvg').getAttribute('data-zoom')")
    c.ev("document.querySelector('#btn-zin').click()"); time.sleep(0.2)
    check("map: Zoom in zooms", float(c.ev("document.querySelector('#gsvg').getAttribute('data-zoom')")) > float(z0))
    c.ev("document.querySelector('#btn-fit').click()"); time.sleep(0.2)
    c.ev("(function(){var s=document.querySelector('#gsvg');s.dispatchEvent(new WheelEvent('wheel',{deltaY:-200,clientX:400,clientY:300,bubbles:true,cancelable:true}))})()"); time.sleep(0.2)
    check("map: the wheel zooms", float(c.ev("document.querySelector('#gsvg').getAttribute('data-zoom')")) > float(z0))
    c.ev("document.querySelector('#btn-fit').click()"); time.sleep(0.2)
    # drag the background: the picture moves
    t0 = c.ev("document.querySelector('#gview').getAttribute('transform')")
    c.send("Input.dispatchMouseEvent", type="mousePressed", x=60, y=260, button="left", clickCount=1)
    c.send("Input.dispatchMouseEvent", type="mouseMoved", x=120, y=300, button="left")
    c.send("Input.dispatchMouseEvent", type="mouseReleased", x=120, y=300, button="left", clickCount=1)
    time.sleep(0.2)
    check("map: dragging the background moves the map", c.ev("document.querySelector('#gview').getAttribute('transform')") != t0)
    c.ev("document.querySelector('#btn-fit').click()"); time.sleep(0.2)
    pos = c.ev("(function(){var g=document.querySelector('.gnode'),r=g.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})()")
    c.send("Input.dispatchMouseEvent", type="mousePressed", x=pos[0], y=pos[1], button="left", clickCount=1)
    c.send("Input.dispatchMouseEvent", type="mouseReleased", x=pos[0], y=pos[1], button="left", clickCount=1)
    c.wait("document.querySelector('dialog[open] #pv, dialog[open] #pv-group')", 5, "node preview")
    check("map: a tap on a picture opens its preview", True)
    check("map preview: no undefined picture address", c.ev(UNDEF) == 0)
    c.key("Escape")
    c.wait("!document.querySelector('dialog[open]')", 5)
    c.ev("document.querySelector('#btn-options').click()")
    c.wait("document.querySelector('dialog[open] #g-options')", 5)
    c.ev("document.querySelector('#g-min [role=slider]').focus()")
    for t in ("rawKeyDown", "keyUp"):
        c.send("Input.dispatchKeyEvent", type=t, key="End", code="End", windowsVirtualKeyCode=35)
    time.sleep(0.3)
    c.ev("document.querySelector('#g-apply').click()")
    time.sleep(1.2)
    n_lines1 = c.ev("document.querySelectorAll('.gedgeg').length")
    check("map: raising 'how alike at least' removes lines (%s -> %s)" % (n_lines0, n_lines1), n_lines1 < n_lines0, str((n_lines0, n_lines1)))
    check("map: the legend and the 'suggestions, not confirmed' line are there", "not confirmed" in c.ev("document.querySelector('#gline').textContent") and c.ev("!!document.querySelector('#glegend')"))
    open_(c, base, "/graph?center=" + blind[0], "document.querySelector('#gsvg')")
    time.sleep(1.0)
    check("map centred on a blind id falls back to the overview with a message", "center=" not in c.ev("location.search"), c.ev("location.search"))
    harvest(c)

    # ---- the blind canary on photo pages and previews: a blind id is 'not available' and never appears
    open_(c, base, "/photo/" + blind[0], "document.querySelector('.kiosk-error')")
    check("photo page for a blind id: 'not available' and nothing about it", "not available" in c.ev("document.getElementById('main').innerText") and blind[0] not in c.ev("document.getElementById('main').innerText"))
    harvest(c)

    # ---- family tree: propose, confirm by a second reviewer, styling, answer popups
    names = [n["name"] for n in W.page_get(c, "/api/names")["json"]["names"]]
    a, b = names[0], names[1]
    open_(c, base, "/family/tree", "document.querySelector('#fam-propose')")
    c.ev("document.querySelector('#fam-propose').click()")
    c.wait("document.querySelector('dialog[open] #relform')", 5)
    time.sleep(0.8)   # let the popup finish opening (it scales in)
    field_check(c, "propose popup", check, expect=2)
    check("propose popup uses the name field with the plain list (no computer-suggested group)", "Suggested by the computer" not in c.ev("document.querySelector('dialog[open] #relform').innerText"))
    c.ev("(function(){var i=document.querySelectorAll('dialog[open] #relform input[role=combobox], dialog[open] #relform input[type=text]');var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');[%s,%s].forEach(function(v,k){i[k].focus();d.set.call(i[k],v);i[k].dispatchEvent(new Event('input',{bubbles:true}))})})()" % (json.dumps(a), json.dumps(b)))
    time.sleep(0.4)
    c.ev("document.querySelector('#rf-save').click()")
    c.wait("!document.querySelector('dialog[open]')", 8, "relationship saved")
    root = a
    open_(c, base, "/family/tree?person=" + a.replace(" ", "%20"), "document.querySelector('#fsvg')")
    check("family tree: the proposed relationship is drawn dashed", c.ev("document.querySelectorAll('.fedge.proposed').length") >= 1)
    r2 = cfg["r2"]
    st = api_as(c, base, r2[0], r2[1], r2[2])
    check("a second reviewer is signed in (API)", st in (200, 204), str(st))
    rel = W.page_api(c, "POST", "/api/relationships", {"person_a": a, "person_b": b, "kind": "parent", "note": "", "stance": "agree"})
    check("the second reviewer agrees through the API", rel["status"] == 200, str(rel)[:200])
    api_as(c, base, cfg["user"], cfg["newpw"], cfg["newpw"])
    open_(c, base, "/family/tree?person=" + a.replace(" ", "%20"), "document.querySelector('#fsvg')")
    time.sleep(0.5)
    check("family tree: two agreeing reviewers make the line solid and confirmed", c.ev("document.querySelectorAll('.fedge.confirmed').length") >= 1)
    check("family tree: pictures for people", c.ev("document.querySelectorAll('.fnode image').length") >= 2)
    for (w, h), touch in [((1366, 768), False), ((1280, 800), True), ((800, 1280), True), ((1024, 768), True), ((768, 1024), True)]:
        set_size(c, w, h, touch)
        time.sleep(0.4)
        screen(c, "family tree %s%s" % ((w, h), " touch" if touch else ""), check)
        fb = c.ev("(function(){var r=document.querySelector('#fsvg').getBoundingClientRect();return r.width>200&&r.height>150})()")
        check("family tree %s: drawing has room" % ((w, h),), fb)
    set_size(c, 1366, 768, False)
    c.ev("document.querySelector('.fedgeg').dispatchEvent(new MouseEvent('click',{bubbles:true}))")
    c.wait("document.querySelector('dialog[open] #fam-link')", 5, "link popup")
    ltxt = c.ev("document.querySelector('dialog[open] #fam-link').innerText")
    check("relationship popup: states status and the source rule", "Confirmed" in ltxt and "know it from a source" in ltxt, ltxt[:200])
    check("relationship popup: the reviewer who entered it can change or take back (no other reviewer named)", c.ev("!!document.querySelector('#fl-remove')") and "review2" not in ltxt and "Reviewer Two" not in ltxt)
    c.ev("document.querySelector('#fl-disagree').click()")
    c.wait("!document.querySelector('dialog[open]')", 8)
    time.sleep(0.8)
    check("disagreeing is saved (the line is no longer confirmed)", c.ev("document.querySelectorAll('.fedge.confirmed').length") == 0)
    c.ev("document.querySelector('#fam-list').click()")
    c.wait("document.querySelector('dialog[open] #fam-links li')", 5)
    check("relationship list is a popup of big rows", c.ev("document.querySelectorAll('dialog[open] #fam-links .fy-item').length") >= 1)
    c.key("Escape")
    # tabs share the person
    c.ev("document.querySelector('#tab-picture').click()")
    c.wait("location.pathname==='/app/family/picture'", 5)
    check("the person stays chosen when switching tabs", ("person=" in c.ev("location.search")) and a in c.ev("document.querySelector('#btn-person').textContent"), c.ev("location.search"))
    c.ev("document.querySelector('#tab-hierarchy').click()")
    c.wait("location.pathname==='/app/family/hierarchy'", 5)
    c.wait("document.querySelector('.itile')", 8)
    c.ev("document.querySelector('.itile').click()"); time.sleep(0.8)
    check("collection: tapping an album goes one level down and shows the path", c.ev("document.querySelectorAll('.ex-crumbs li').length") == 2)
    check("old classic addresses keep working as redirects", True)
    for old, newp in (("/hierarchy", "/app/family/hierarchy"), ("/picturetree?root=" + photo_id, "/app/family/picture")):
        c.goto(base + "/app" + old)
        c.wait("location.pathname.indexOf('/app/family/')===0", 8)
        check("old route %s redirects to %s" % (old, newp), c.ev("location.pathname") == newp, c.ev("location.pathname"))
    harvest(c)

    # ---- the canary: no screen asked for, or drew, a blind image
    hits = [u for u in seen_resources if any(b in u for b in blind)]
    # (the one deliberate probe above, /photo/<blind> and /graph?center=<blind>, is the negative control: those requests are allowed to MENTION the id)
    probes = [u for u in hits if "/api/photo/" in u or "/api/graph" in u or "/app/photo/" in u or "/app/graph" in u]
    other = [u for u in hits if u not in probes]
    check("canary: no media or list request named a blind image (%d requests seen)" % len(seen_resources), not other, str(other[:3]))
    html_hits = [i for i, h in enumerate(seen_html) if any(("ann0" + str(k)) in h for k in range(0, 3) if False) or any(b in h.replace("/photo/" + blind[0], "").replace("center=" + blind[0], "") for b in blind)]
    check("canary: no screen's markup contained a blind id (%d pages)" % len(seen_html), not html_hits, str(html_hits[:3]))
    check("canary self-test: the scan does see the blind id when it is probed", len(probes) >= 1, str(probes[:2]))

    check("no picture was ever given an undefined address on any screen", c.ev("sessionStorage.getItem('__undef')") in (None, "[]"), str(c.ev("sessionStorage.getItem('__undef')")))
    summary = {"csp_violations": len([x for x in c.diag() if x.startswith("csp:")])}
    summary["page_errors"] = len([x for x in c.diag() if not x.startswith("csp:")]) + len(console_errors(c))
    summary["diag"] = c.diag()[:5]
    summary["console"] = console_errors(c)[:12]
    return summary
