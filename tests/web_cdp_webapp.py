"""Browser scenario for the React front end (webapp/dist served at /app/): sign-in, forced password change, Home, the section menu, the bottom bar,
settings, sign-out, Help, on desktop and tablet window sizes (landscape and portrait, mouse and touch). Synthetic data only.
Driven with web_cdp.Chrome. run(c, base, cfg, check) -> summary dict; check(name, ok, detail='') records an assertion.

Measured, not assumed:
  * the page never scrolls (documentElement.scrollHeight/Width <= window size) on every screen at every size;
  * every visible button, link and text input is at least 48 px on both sides; bottom-bar buttons do not overlap and sit inside the window;
  * body text is at least 16 px, nothing readable is smaller than 14 px;
  * no CSP violation (a canary proves the listener sees one), no page error, no unhandled rejection, no console error;
  * the viewport allows pinch zoom (no maximum-scale / user-scalable=no).
"""
import json
import time

import web_cdp as W

DESKTOP = [(1366, 768), (1024, 768)]
TABLETS = [(1280, 800), (800, 1280), (1024, 768), (768, 1024)]

SCROLL = "(function(){var d=document.documentElement;return {sh:d.scrollHeight,ih:innerHeight,sw:d.scrollWidth,iw:innerWidth,bsh:document.body.scrollHeight}})()"

TOUCHABLE = r"""(function(){
  function vis(e){var r=e.getBoundingClientRect(),cs=getComputedStyle(e);return r.width>2&&r.height>0&&cs.visibility!=='hidden'&&cs.display!=='none'&&r.bottom>0&&r.right>0&&r.left<innerWidth&&r.top<innerHeight}
  var out=[];
  Array.from(document.querySelectorAll('button, a[href], input:not([type=radio]):not([type=checkbox]), label[class*=astryx]')).forEach(function(e){
    if(e.closest('.kiosk-skip')||!vis(e)) return;
    var r=e.getBoundingClientRect(); out.push({n:(e.getAttribute('aria-label')||e.textContent||e.id||e.tagName).trim().slice(0,30), w:Math.round(r.width), h:Math.round(r.height)});
  });
  return out;
})()"""

FONTS = r"""(function(){
  var min=99,small=[],body=0;
  var w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  while(w.nextNode()){var t=w.currentNode, s=t.textContent.trim(); if(!s) continue; var e=t.parentElement;
    var r=e.getBoundingClientRect(), cs=getComputedStyle(e); if(r.width===0||r.height===0||cs.visibility==='hidden'||cs.display==='none') continue;
    if(e.closest('[aria-hidden=true],.kiosk-skip')) continue;
    var f=parseFloat(cs.fontSize); if(f<min)min=f; if(f<14)small.push(s.slice(0,25)+':'+f);
    if(e.tagName==='P'&&e.className.indexOf('kiosk-soft')>=0){body=f}}
  return {min:min,small:small.slice(0,6),soft:body};
})()"""

BAR = r"""(function(){
  var bar=document.querySelector('.kiosk-bottom'); if(!bar) return null;
  var iw=innerWidth, ih=innerHeight, R=function(e){var r=e.getBoundingClientRect();return {l:r.left,r:r.right,t:r.top,b:r.bottom}};
  var bs=Array.from(bar.querySelectorAll('button')).map(function(b){var r=R(b);r.n=b.getAttribute('aria-label');return r});
  var overlaps=[]; for(var i=0;i<bs.length;i++)for(var j=i+1;j<bs.length;j++){var a=bs[i],b=bs[j];
    if(Math.min(a.r,b.r)-Math.max(a.l,b.l)>1&&Math.min(a.b,b.b)-Math.max(a.t,b.t)>1)overlaps.push(a.n+' x '+b.n)}
  var main=R(document.getElementById('main')), br=R(bar);
  return {n:bs.map(function(x){return x.n}), overlaps:overlaps, inside:bs.every(function(a){return a.l>=0&&a.r<=iw&&a.t>=0&&a.b<=ih}),
          barAtBottom:Math.abs(br.b-ih)<=1, mainAboveBar:main.b<=br.t+1, left:bs.filter(function(x){return x.l<iw/2}).length, right:bs.filter(function(x){return x.l>=iw/2}).length};
})()"""


# the palette as it is painted: computed colours of the main surfaces, and the contrast of the text that sits on them (WCAG relative luminance)
COLOURS = r"""(function(){
  function rgb(s){var m=/rgba?\((\d+), (\d+), (\d+)/.exec(s);return m?[+m[1],+m[2],+m[3]]:null}
  function L(c){var f=function(v){v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4)};return 0.2126*f(c[0])+0.7152*f(c[1])+0.0722*f(c[2])}
  function cr(a,b){var x=L(a),y=L(b);if(x<y){var t=x;x=y;y=t}return (x+0.05)/(y+0.05)}
  function cs(sel){var e=document.querySelector(sel);return e?getComputedStyle(e):null}
  var top=cs('.kiosk-top'), bot=cs('.kiosk-bottom'), tile=cs('.tile'), title=cs('.tile-title'), primary=cs('.astryx-button[data-variant=primary]'), ratios={}, out={};
  out.topBg=top&&top.backgroundColor; out.botBg=bot&&bot.backgroundColor; out.tileBg=tile&&tile.backgroundColor; out.tileInk=title&&title.color; out.primaryBg=primary&&primary.backgroundColor; out.primaryFg=primary&&primary.color;
  out.bodyImage=getComputedStyle(document.body).backgroundImage.slice(0,40);
  if(top) ratios['top bar title']=cr(rgb(cs('.kiosk-screen').color),rgb(top.backgroundColor));
  if(tile&&title) ratios['tile title on its strip']=cr(rgb(title.color),rgb(cs('.tile-scrim').backgroundColor));
  if(primary) ratios['primary button text']=cr(rgb(primary.color),rgb(primary.backgroundColor));
  var h=cs('#greeting'); if(h) ratios['page heading on the page']=cr(rgb(h.color),[251,251,252]);
  var ti=cs('.tile-sub'); if(ti) ratios['tile line on its strip']=cr(rgb(ti.color),rgb(cs('.tile-scrim').backgroundColor));
  out.ratios=ratios;
  out.pageBg=getComputedStyle(document.body).backgroundColor;
  out.ok=out.topBg==='rgb(255, 255, 255)'&&out.botBg==='rgb(255, 255, 255)'&&(!tile||out.tileBg==='rgb(255, 255, 255)')&&(!primary||(out.primaryBg==='rgb(26, 68, 189)'&&out.primaryFg==='rgb(255, 255, 255)'))&&out.pageBg==='rgb(251, 251, 252)'&&out.bodyImage==='none';
  return out;
})()"""


# every text field: ONE pill border (the wrapper's), the inner native input borderless, transparent, inside the wrapper, with >= 1 rem left padding on the wrapper,
# the caret button (combobox) inside the wrapper and centred vertically, and the wrapper at least 48 px high. Only fields that are on screen (or in the open popup).
FIELDS = r"""(function(){
  function vis(e){var r=e.getBoundingClientRect(),cs=getComputedStyle(e);return r.width>0&&r.height>0&&cs.visibility!=='hidden'&&!e.closest('dialog:not([open])')}
  var out=[];
  Array.from(document.querySelectorAll('[class*="astryx-text-input"], [class*="astryx-text-area"]')).forEach(function(w){
    if(w.tagName==='INPUT'||w.tagName==='TEXTAREA'||!vis(w)) return;
    var i=w.querySelector('input,textarea'); if(!i) return;
    var wr=w.getBoundingClientRect(), ir=i.getBoundingClientRect(), wc=getComputedStyle(w), ic=getComputedStyle(i), p=[];
    if(ir.left<wr.left-1||ir.right>wr.right+1||ir.top<wr.top-1||ir.bottom>wr.bottom+1) p.push('input sticks out of its wrapper');
    if(parseFloat(ic.borderTopWidth)>0||parseFloat(ic.borderLeftWidth)>0) p.push('inner input has its own border');
    if(ic.backgroundColor!=='rgba(0, 0, 0, 0)'&&ic.backgroundColor!=='transparent') p.push('inner input has a background');
    if(!(parseFloat(wc.borderTopWidth)>0)) p.push('wrapper has no border');
    if(parseFloat(wc.paddingLeft)<15.5) p.push('left padding '+wc.paddingLeft);
    if(wr.height<47.5&&w.className.indexOf('text-area')<0) p.push('wrapper only '+Math.round(wr.height)+' px high');
    var f=w.closest('.nc-field'); if(f){var b=f.querySelector('.nc-toggle button'); if(b){var br=b.getBoundingClientRect(); if(br.top<wr.top-0.5||br.bottom>wr.bottom+0.5||br.right>wr.right+0.5||br.left<wr.left) p.push('caret sticks out'); if(Math.abs((br.top+br.bottom)/2-(wr.top+wr.bottom)/2)>1.5) p.push('caret not centred'); if(br.width<47.5||br.height<47.5) p.push('caret target under 48 px'); if(parseFloat(getComputedStyle(b).borderRadius)<20) p.push('caret shape not round')}}
    if(wc.overflow==='visible'&&false) p.push('');
    out.push({n:(i.getAttribute('aria-label')||i.id||i.placeholder||'field').slice(0,24),problems:p});
  });
  return out;
})()"""


def field_check(c, name, check, expect=1):
    """Geometry + style check of every visible text field (see FIELDS)."""
    r = c.ev(FIELDS)
    bad = [x for x in r if x["problems"]]
    check("%s: text fields have one pill border, inner input inside and borderless, caret inside and centred (%d fields)" % (name, len(r)), len(r) >= expect and not bad, str(bad[:3]) if bad else "found %d" % len(r))


def tap(c, sel_js):
    """A real touch tap at the centre of the element found by the JS expression (touchStart/touchEnd, so the browser makes the click)."""
    p = c.ev("(function(){var e=%s; if(!e) return null; e.scrollIntoView({block:'nearest',inline:'nearest'}); var r=e.getBoundingClientRect(); return [r.left+r.width/2, r.top+r.height/2]})()" % sel_js)
    assert p, "nothing to tap: " + sel_js
    c.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": p[0], "y": p[1]}])
    c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    time.sleep(0.25)


def btn(text, scope="document"):
    """JS expression: the visible button/link whose aria-label or text is `text` (optionally inside `scope`)."""
    return ("Array.from(%s.querySelectorAll('button, a[href]')).filter(function(e){var r=e.getBoundingClientRect();return r.width>0&&r.height>0&&"
            "((e.getAttribute('aria-label')||e.textContent).trim()===%s)})[0]" % (scope, json.dumps(text)))


def shot(c, name):
    """Visual audit: with AUDIT_SHOTS=<folder> in the environment, save a PNG of the screen (synthetic data only; the folder is outside the repository)."""
    import base64
    import os
    d = os.environ.get("AUDIT_SHOTS")
    if not d:
        return
    os.makedirs(d, exist_ok=True)
    time.sleep(0.5)
    open(os.path.join(d, name + ".png"), "wb").write(base64.b64decode(c.send("Page.captureScreenshot", format="png")["data"]))


def set_size(c, w, h, touch):
    # switch touch emulation off first: after a two-finger gesture Chrome otherwise drops the first touches of the next page (a test-driver quirk, not the app)
    c.send("Emulation.setTouchEmulationEnabled", enabled=False)
    time.sleep(0.2)
    c.send("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=bool(touch))
    c.send("Emulation.setTouchEmulationEnabled", enabled=bool(touch), maxTouchPoints=5)
    time.sleep(0.4)


def set_react(c, sel, text):
    """Type into a React-controlled input the way a browser does (native setter + input event)."""
    c.ev("(function(){var e=document.querySelector(%s);var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');d.set.call(e,%s);e.dispatchEvent(new Event('input',{bubbles:true}))})()" % (json.dumps(sel), json.dumps(text)))


def field(label):
    return "[aria-label=%s], input[id]" % json.dumps(label)


def fill_by_label(c, label, text):
    c.ev("(function(){var l=Array.from(document.querySelectorAll('label')).filter(function(x){return x.textContent.trim().indexOf(%s)===0})[0];"
         "var e=document.getElementById(l.getAttribute('for'))||l.querySelector('input');var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');"
         "d.set.call(e,%s);e.dispatchEvent(new Event('input',{bubbles:true}))})()" % (json.dumps(label), json.dumps(text)))


# the browser logs every non-2xx response as a console error; these 401s are the app's own, deliberate probes (am I signed in? wrong password,
# is the session really gone after sign-out) and are not page errors
EXPECTED_401 = ("/api/me", "/api/login", "/api/overview")
# deliberate probes in the blind-canary scenarios: a blind id must answer 404 (the screens then say "not available" / fall back to the overview)
EXPECTED_404_PROBES = ("/api/photo/ann00", "center=ann00")


def console_errors(c):
    c.pump(0.2)
    bad = []
    for ev in c.events:
        m = ev.get("method")
        if m == "Log.entryAdded" and ev["params"]["entry"].get("level") == "error":
            e = ev["params"]["entry"]
            if "status of 401" in e.get("text", "") and e.get("url", "").endswith(EXPECTED_401):
                continue
            if "status of 404" in e.get("text", "") and any(x in e.get("url", "") for x in EXPECTED_404_PROBES):
                continue
            if "status of 422" in e.get("text", "") and "/api/annotate/images/" in e.get("url", ""):
                continue   # the deliberate refused-save scenario
            if any("status of %d" % n in e.get("text", "") for n in (403, 409, 422)) and "/api/admin/" in e.get("url", ""):
                continue   # deliberate refusals in the Team / Admin scenario (a reviewer opening admin data, a duplicate name, a bad package)
            if any("status of %d" % n in e.get("text", "") for n in (404, 429)) and e.get("url", "").endswith("/api/photo-search"):
                continue   # Find faces: off (404) before an administrator switches it on, and the deliberate rate limit (429)
            if "ERR_INTERNET_DISCONNECTED" in e.get("text", ""):
                continue   # the deliberate offline scenario
            if "status of 409" in e.get("text", "") and "/api/annotate/images/" in e.get("url", ""):
                continue   # the deliberate conflict scenario (a second device saved the same image first)
            if "status of 403" in e.get("text", "") and "?mode=assisted" in e.get("url", ""):
                continue   # the deliberate blind probe: the server must refuse the assisted view of a locked blind image
            if "status of 404" in e.get("text", "") and "/media/caption/" in e.get("url", ""):
                continue   # the deliberate probe of the caption crop of a locked blind image
            if "status of 404" in e.get("text", "") and e.get("url", "").endswith("/favicon.ico"):
                continue   # the classic pages (opened once, from the menu) have no icon link; not this app's page
            bad.append("log: %s %s" % (ev["params"]["entry"].get("text", "")[:120], ev["params"]["entry"].get("url", "")))
        if m == "Runtime.consoleAPICalled" and ev["params"].get("type") == "error":
            bad.append("console.error")
        if m == "Runtime.exceptionThrown":
            bad.append("exception")
    return bad


def screen_checks(c, name, size, check, tiles=None):
    s = c.ev(SCROLL)
    check("%s %s: page does not scroll" % (name, size), s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1 and s["bsh"] <= s["ih"] + 1, str(s))
    small = [t for t in c.ev(TOUCHABLE) if min(t["w"], t["h"]) < 47]
    check("%s %s: every button, link and input is at least 48 px" % (name, size), not small, str(small[:5]))
    f = c.ev(FONTS)
    check("%s %s: no text under 14 px, supporting text 16 px or more" % (name, size), f["min"] >= 14 and not f["small"] and (f["soft"] == 0 or f["soft"] >= 16), str(f))


def run(c, base, cfg, check):
    app = base + "/app/"
    summary = {}
    # ---- the canary: the CSP listener must see an inline script and an inline style attribute, or "0 violations" would mean nothing
    c.goto(app + "login")
    c.wait("document.querySelector('#login-h')", 15)
    c.ev("(function(){var s=document.createElement('script');s.textContent='window.__inline_ran=1';document.body.appendChild(s);var d=document.createElement('div');d.setAttribute('style','color:red');document.body.appendChild(d);var st=document.createElement('style');st.textContent='body{color:red}';document.head.appendChild(st)})()")
    time.sleep(0.3)
    d = c.diag()
    check("canary: inline script blocked", c.ev("window.__inline_ran===undefined"))
    check("canary: listener sees script, style attribute and style element", any(x.startswith("csp: script-src") for x in d) and any("style-src-attr" in x for x in d) and any("style-src-elem" in x for x in d), str(d))
    c.ev("sessionStorage.removeItem('__diag')")
    c.events.clear()

    # ---- the app is reachable and shaped right before anyone signs in
    vp = c.ev("document.querySelector('meta[name=viewport]').content")
    check("viewport allows pinch zoom and covers safe areas", "maximum-scale" not in vp and "user-scalable" not in vp and "viewport-fit=cover" in vp, vp)
    bare = c.ev("fetch('/app',{redirect:'manual'}).then(function(r){return r.type})", True)
    check("bare /app does not 404", bare in ("opaqueredirect", "basic"), str(bare))

    # ---- sign-in screen at every size (logged out)
    for (w, h), touch in [(s, False) for s in DESKTOP] + [(s, True) for s in TABLETS]:
        set_size(c, w, h, touch)
        c.goto(app + "login")
        c.wait("document.querySelector('#login-h')", 15)
        screen_checks(c, "sign-in", (w, h), check)
        cols = c.ev("(function(){var a=document.querySelector('.kiosk-pane').getBoundingClientRect(),b=document.querySelector('.kiosk-pane-info').getBoundingClientRect();return {sideBySide:b.left>=a.right-1,stacked:b.top>=a.bottom-1,iw:innerWidth}})()")
        check("sign-in %s: two panes side by side from 900 px wide, stacked below" % ((w, h),), cols["sideBySide"] if w >= 900 else cols["stacked"], str(cols))
        lay = c.ev("(function(){var a=document.querySelector('.kiosk-pane').getBoundingClientRect(),b=document.querySelector('.kiosk-pane-info').getBoundingClientRect(),t=getComputedStyle(document.querySelector('#login-h')).fontSize;return {title:parseFloat(t),leftGap:Math.min(a.left,b.left),rightGap:innerWidth-Math.max(a.right,b.right)}})()")
        check("sign-in %s: title is modest (<= 34 px) and the two columns are centred" % ((w, h),), lay["title"] <= 34 and abs(lay["leftGap"] - lay["rightGap"]) <= 3, str(lay))
        # ONE pill-matched focus ring on the text field: the inner <input> draws no square outline, and focus is still visible (the field wrapper ring)
        c.ev("document.querySelector('input').focus()")
        c.key("Shift") if False else None
        ring = c.ev("(function(){var i=document.activeElement,cs=getComputedStyle(i);var best=null;for(var e=i.parentElement,n=0;e&&n<4;e=e.parentElement,n++){var p=getComputedStyle(e);if((p.boxShadow&&p.boxShadow!=='none')||(p.outlineStyle!=='none'&&parseFloat(p.outlineWidth)>0)){best={radius:p.borderRadius,shadow:p.boxShadow.slice(0,60),outline:p.outlineStyle};break}}return {inputOutline:cs.outlineStyle,wrapper:best}})()")
        check("sign-in %s: the focused field has no square outline of its own and still shows a visible ring" % ((w, h),), ring["inputOutline"] == "none" and ring["wrapper"] is not None, str(ring))
        field_check(c, "sign-in %s" % ((w, h),), check, expect=2)
    set_size(c, 1366, 768, False)

    # ---- wrong password, then the forced first-time password change
    c.goto(app)
    c.wait("location.pathname==='/app/login' && location.search.indexOf('next')<0 && document.querySelector('#login-h')", 15)
    fill_by_label(c, "Username", cfg["user"])
    fill_by_label(c, "Password", "wrong-password-1")
    c.click("button[type=submit]")
    c.wait("document.querySelector('[role=alert]').textContent.indexOf('not correct')>=0", 10, "wrong password message")
    check("wrong password: the password field is cleared", c.ev("document.querySelector('input[type=password]').value===''"))
    fill_by_label(c, "Username", cfg["user"])
    fill_by_label(c, "Password", cfg["pw"])
    c.click("button[type=submit]")
    c.wait("location.pathname==='/app/password'", 15)
    c.wait("document.querySelector('#forced')", 5)
    held = c.ev("JSON.stringify({bar:!!document.querySelector('.kiosk-bottom'), btns:Array.from(document.querySelectorAll('button')).map(function(b){return (b.getAttribute('aria-label')||b.textContent).trim()})})")
    check("first sign-in is held on the password screen: no menu, no tools, no cancel", json.loads(held)["bar"] is False and not {"Menu", "Cancel"} & set(json.loads(held)["btns"]), held)
    c.goto(app + "help")
    c.wait("location.pathname==='/app/password'", 10, "help redirects to password while forced")
    screen_checks(c, "change-password", (1366, 768), check)
    fill_by_label(c, "Current password", cfg["pw"])
    fill_by_label(c, "New password", "short")
    fill_by_label(c, "New password again", "short")
    c.click("button[type=submit]")
    c.wait("document.querySelector('[role=alert]').textContent.indexOf('at least 12')>=0", 5)
    fill_by_label(c, "Current password", cfg["pw"])
    fill_by_label(c, "New password", cfg["newpw"])
    fill_by_label(c, "New password again", cfg["newpw"])
    c.click("button[type=submit]")
    c.wait("location.pathname==='/app/help'", 15, "the screen the person was sent away from (next=/help)")
    check("after the change the person lands where they were heading (Help), signed in", c.ev("!!document.querySelector('.kiosk-bottom')"))
    c.goto(app)
    c.wait("document.querySelector('dialog[open] #tour-skip')", 15, "first visit opens the quick tour")
    c.ev("document.querySelector('#tour-skip').click()")
    c.wait("!document.querySelector('dialog[open]')", 5)
    c.wait("document.querySelector('#greeting')", 15)

    # ---- Home at every size
    c.ev("window.__marker=1")
    for (w, h), touch in [(s, False) for s in DESKTOP] + [(s, True) for s in TABLETS]:
        set_size(c, w, h, touch)
        c.wait("document.querySelector('.mg .tile')", 10)
        screen_checks(c, "Home", (w, h), check)
        vis = c.ev("Array.from(document.querySelectorAll('.mg .tile')).filter(function(t){var r=t.getBoundingClientRect();return r.width>40&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1}).length")
        check("Home %s: at least 3 tiles on the first screen of the mosaic" % ((w, h),), vis >= 3, str(vis))
        big = c.ev("(function(){var a=Array.from(document.querySelectorAll('.mg .tile')).map(function(t){var r=t.getBoundingClientRect();return [t.getAttribute('data-task'),r.width*r.height]});a.sort(function(x,y){return y[1]-x[1]});return a[0][0]})()")
        check("Home %s: the Tasks tile is the large feature tile" % ((w, h),), big == "tasks", str(big))
        tiles = c.ev("Array.from(document.querySelectorAll('.mg .tile')).map(function(t){return t.getAttribute('data-task')})")
        check("Home %s: features only: Tasks first, then Browse, the map, Family and Help last (no task tiles)" % ((w, h),), tiles[:4] == ["tasks", "browse", "graph", "family"] and tiles[-1] == "help" and not any(t in tiles for t in ("pair", "label", "dup", "alias", "annotate")), str(tiles))
        pics = c.ev("""Array.from(document.querySelectorAll('.mg .tile')).map(function(t){var im=t.querySelector('img.thumb-img'),a=t.querySelector('.tile-art'),r=a.getBoundingClientRect();
          return {task:t.getAttribute('data-task'), inview:r.left>=-1&&r.right<=innerWidth+1&&r.top>=-1&&r.bottom<=innerHeight+1, img:im?(im.complete&&im.naturalWidth>0):null, w:Math.round(r.width), h:Math.round(r.height), lazy:im?im.getAttribute('loading'):null, dims:im?(im.getAttribute('width')&&im.getAttribute('height')):null,
                  alt:im?im.getAttribute('alt'):null, ring:!!t.querySelector('svg.tile-ring, .tile-ringbox'), strip:t.querySelector('.tile-scrim').getBoundingClientRect().top>=a.getBoundingClientRect().bottom-1}})""")
        shown = [x for x in pics if x["w"] > 0 and x["inview"]]
        check("Home %s: the first page of tiles is in view" % ((w, h),), len(shown) >= 2, str(pics)[:200])
        check("Home %s: every task and explore tile with a photograph shows it (loaded, lazy, with width and height, a neutral alt text); the others show a drawing, not a grey slab" % ((w, h),),
              all(x["img"] in (True, None) for x in shown) and all(x["lazy"] == "lazy" and x["dims"] for x in shown if x["img"] is not None) and all(x["alt"] == "A photograph from the museum collection" for x in shown if x["img"] is not None)
              and all(c.ev("!!document.querySelector('[data-task=%s] .tile-illu')" % x["task"]) for x in shown if x["img"] is None), str(shown)[:400])
        check("Home %s: no progress ring any more, and the title strip sits below the picture" % ((w, h),), not any(x["ring"] for x in pics) and all(x["strip"] for x in shown), str(pics)[:200])
        bar = c.ev(BAR)
        check("bottom bar %s: back, home | tasks bell, help, settings, sign out; inside the window, no overlap, above nothing else" % ((w, h),),
              bar and bar["n"] == ["Back", "Home", c.ev("document.querySelector('.kiosk-bell button').getAttribute('aria-label')"), "Help", "Settings", None] and bar["left"] == 2 and bar["right"] == 4
              and not bar["overlaps"] and bar["inside"] and bar["barAtBottom"] and bar["mainAboveBar"], str(bar))

    # ---- paging: the round arrows move the mosaic one screen (tap on touch); Browse has the most tiles
    set_size(c, 1024, 768, True)
    c.goto(app + "browse")
    c.wait("document.querySelector('.mg-item') && document.querySelector('#pg-goto')", 15)
    first = c.ev("document.querySelector('#pg-goto').textContent")
    check("paging: Previous arrow is disabled on the first screen", c.ev("document.querySelector('#mg-prev').getAttribute('aria-disabled')==='true'"))
    tap(c, "document.querySelector('#mg-next')")
    c.wait("document.querySelector('#pg-goto').textContent!==%s" % json.dumps(first), 5, "page changed")
    check("paging: the Next arrow moves the mosaic, the Previous arrow is enabled", c.ev("document.querySelector('.mg-scroll').scrollLeft>100") and not c.ev("document.querySelector('#mg-prev').getAttribute('aria-disabled')==='true'"))
    tap(c, "document.querySelector('#mg-prev')")
    c.wait("document.querySelector('#pg-goto').textContent===%s" % json.dumps(first), 5, "back to the first page")
    c.goto(app)
    c.wait("document.querySelector('#greeting')", 15)
    c.ev("window.__marker=1")

    # ---- the section menu: tap the hamburger, sections, classic badge, in-app link keeps the page (no reload), Escape returns focus
    tap(c, btn("Menu"))
    c.wait("document.querySelector('.astryx-drawer, [class*=astryx-drawer]')", 5, "drawer")
    time.sleep(0.4)
    drawer = c.ev("(function(){var d=document.querySelector('[class*=astryx-drawer]');return {text:d.innerText, items:Array.from(d.querySelectorAll('a')).map(function(a){return a.textContent.trim()})}})()")
    for it in ("Home", "Tasks", "Browse", "Look-alike map", "Family", "Help"):
        check("menu has the entry %s" % it, it in drawer["items"], str(drawer["items"]))
    check("menu: one flat list with no section headers, Home first and Help last, nothing is marked Classic, no Admin or Team entry for a reviewer", "Classic" not in drawer["text"] and drawer["items"][:1] == ["Home"] and drawer["items"][-1:] == ["Help"] and "Face labelling" not in drawer["items"] and not any(i.startswith(("Team", "Admin", "Hierarchy", "Picture tree")) for i in drawer["items"]) and not any(h in drawer["text"].split("\n") for h in ("Review", "Explore")), str(drawer["items"]))
    s = c.ev(SCROLL)
    check("menu open: page still does not scroll", s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1, str(s))
    small = [t for t in c.ev(TOUCHABLE) if min(t["w"], t["h"]) < 47]
    check("menu open: items are at least 48 px", not small, str(small[:5]))
    c.key("Escape")
    c.wait("!document.querySelector('[class*=astryx-drawer][open]') && document.activeElement && document.activeElement.getAttribute('aria-label')==='Menu'", 5, "escape closes and focus returns")
    check("Escape closes the menu and focus returns to the Menu button", True)
    c.key("Escape"); time.sleep(0.4)
    tap(c, btn("Help"))
    c.wait("location.pathname==='/app/help'", 5)
    check("Help opens inside the app without a page load", c.ev("window.__marker===1"))
    c.wait("document.querySelector('.kiosk-prose')", 5)
    for (w, h), touch in [(s, False) for s in DESKTOP] + [(s, True) for s in TABLETS]:
        set_size(c, w, h, touch)
        screen_checks(c, "Help", (w, h), check)
    topics = c.ev("Array.from(document.querySelectorAll('.kiosk-topics button')).length")
    tap(c, btn("Saving and undo"))
    check("Help: a topic button shows that topic", c.ev("document.querySelector('#help-topic').textContent")=="Saving and undo" and topics == 9, str(topics))
    tap(c, btn("Words we use"))
    check("Help: the glossary lists the words used on screen, with plain meanings", c.ev("document.querySelectorAll('#glossary dt').length")>=10 and "First pass" in c.ev("document.getElementById('glossary').textContent") and "Looks closer to" in c.ev("document.getElementById('glossary').textContent"))
    c.goto(app + "help#photosearch")
    c.wait("document.querySelector('#help-topic')", 10)
    check("Help: a link such as /app/help#photosearch opens that topic", c.ev("document.querySelector('#help-topic').textContent")=="Find faces")
    c.ev("window.__marker=1")
    # Tasks is in the menu; its Face labelling tile navigates without a page load
    tap(c, btn("Menu")); time.sleep(0.4)
    tap(c, "Array.from(document.querySelectorAll('[class*=astryx-drawer] a')).filter(function(a){return a.textContent.indexOf('Tasks')===0})[0]")
    c.wait("location.pathname==='/app/tasks' && document.querySelector('[data-task=annotate]')", 15, "Tasks opens in the app")
    tap(c, "document.querySelector('[data-task=annotate]')")
    c.wait("location.pathname==='/app/annotate' && document.querySelector('.an')", 15, "Face labelling opens in the app")
    check("Face labelling opens inside the app (no page load)", c.ev("window.__marker===1"))
    c.goto(app)
    c.wait("document.querySelector('#greeting')", 15)

    # ---- keyboard: Tab reaches Menu, Enter opens, Escape closes
    c.ev("document.querySelector('.kiosk-skip').focus()")
    c.key("Tab")
    check("keyboard: after the skip link, Tab lands on Menu", c.ev("document.activeElement.getAttribute('aria-label')")=="Menu")
    ring = c.ev("(function(){var cs=getComputedStyle(document.activeElement);return cs.outlineStyle!=='none'&&parseFloat(cs.outlineWidth)>=2})()")
    check("keyboard: the focused control shows a focus ring", ring)

    # ---- settings: ONE theme. No colour-mode control, nothing stored, the system's dark / light setting changes nothing
    set_size(c, 1366, 768, False)
    c.ev("(function(){var b=%s;b.click()})()" % btn("Settings"))
    c.wait("document.querySelector('dialog[open] #nav-tour')", 5, "settings dialog")
    check("settings: no light / dark / automatic control any more (no radio group, no Colours heading)", c.ev("document.querySelectorAll('dialog[open] [role=radio]').length") == 0 and "Colours" not in c.ev("document.querySelector('dialog[open]').innerText"))
    check("settings: still offers Change password, the quick tour and the shortcuts", all(t in c.ev("document.querySelector('dialog[open]').innerText") for t in ("Change password", "Show the quick tour", "Keyboard shortcuts")))
    check("settings: no colour-mode preference is stored in this browser", c.ev("localStorage.getItem('museum-review-mode-v1')") is None)
    s = c.ev(SCROLL)
    check("settings open: page does not scroll", s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1, str(s))
    pop = c.ev("(function(){var d=getComputedStyle(document.querySelector('dialog[open]'));return {bg:d.backgroundColor,fg:d.color}})()")
    check("settings: the popup is white paper with near-black text", pop["bg"] == "rgb(255, 255, 255)" and pop["fg"] == "rgb(17, 20, 24)", str(pop))
    c.key("Escape")
    c.wait("!document.querySelector('dialog[open]')", 5)
    look = lambda: c.ev(COLOURS)
    base_look = look()
    for scheme in ("dark", "light"):
        c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        time.sleep(0.3)
        check("one theme: the system setting '%s' changes no colour on screen" % scheme, look() == base_look, str((look(), base_look)))
    c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": ""}])
    gear = c.ev("(function(){var b=Array.from(document.querySelectorAll('.kiosk-bottom button')).filter(function(x){return x.getAttribute('aria-label')==='Settings'})[0];return {has:!!(b&&b.querySelector('path.icon-gear')), rays:b?b.querySelectorAll('svg path').length:0}})()")
    check("the Settings button in the bottom bar is a gear (cog), not a sun", gear["has"], str(gear))
    badge = c.ev("(function(){var e=document.querySelector('.kiosk-count');return e?getComputedStyle(e).backgroundColor:null})()")
    check("the notification count badge is solid ink (no yellow anywhere)", badge in (None, "rgb(17, 20, 24)"), str(badge))
    here = c.ev("(function(){var e=document.querySelector('.kiosk-tool.here');return e?getComputedStyle(e,'::after').backgroundColor:null})()")
    check("the active bottom-bar tool has a near-black underline (not blue, not gold)", here in (None, "rgb(17, 20, 24)"), str(here))
    check("the palette is on screen: near-white page, white bars and tiles, near-black text, ONE blue primary pill with white text", base_look["ok"], str(base_look))
    for name, ratio in base_look["ratios"].items():
        check("live contrast %s is at least 7:1 (%.2f)" % (name, ratio), ratio >= 7, str(ratio))

    # ---- reduced motion
    c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
    time.sleep(0.2)
    check("reduced motion: transitions are effectively off", c.ev("parseFloat(getComputedStyle(document.querySelector('.kiosk')).transitionDuration)<=0.001"))
    c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}])

    # ---- sign out (confirm dialog), then a deep link is held at sign-in and remembered
    c.ev("(function(){%s.click()})()" % btn("Sign out"))
    c.wait("document.querySelector('[role=alertdialog]')", 5, "sign-out confirmation")
    c.ev("(function(){Array.from(document.querySelectorAll('[role=alertdialog] button')).filter(function(b){return b.textContent.trim()==='Sign out'})[0].click()})()")
    c.wait("location.pathname==='/app/login'", 10, "back at sign-in")
    c.goto(app + "help")
    c.wait("location.pathname==='/app/login' && location.search.indexOf('next=%2Fhelp')>=0", 10, "deep link remembered")
    check("signed out: a deep link goes to sign-in with the target remembered", True)
    r = c.ev("fetch('/api/overview',{credentials:'same-origin'}).then(function(r){return r.status})", True)
    check("sign-out really ended the session (API says 401)", r == 401, str(r))

    # ---- administrator: Team entry and Admin section
    fill_by_label(c, "Username", cfg["admin"][0])
    fill_by_label(c, "Password", cfg["admin"][1])
    c.click("button[type=submit]")
    c.wait("location.pathname==='/app/password' || location.pathname==='/app/help'", 15)
    if c.ev("location.pathname") == "/app/password":
        fill_by_label(c, "Current password", cfg["admin"][1])
        fill_by_label(c, "New password", cfg["newpw"])
        fill_by_label(c, "New password again", cfg["newpw"])
        c.click("button[type=submit]")
        c.wait("location.pathname==='/app/help'", 15)
    c.goto(app)
    c.wait("document.querySelector('#greeting')", 15)
    check("administrator: Home has Team and Admin tiles that open the React screens", c.ev("!!document.querySelector('[data-task=team]')") and c.ev("document.querySelector('[data-task=team]').getAttribute('href')")=="/app/team" and c.ev("document.querySelector('[data-task=admin]').getAttribute('href')")=="/app/admin")
    c.ev("(function(){%s.click()})()" % btn("Menu"))
    time.sleep(0.5)
    adm = c.ev("document.querySelector('[class*=astryx-drawer]').innerText")
    check("administrator: menu has the Admin section with Team and Admin, no Classic badge", "Admin" in adm and "Team" in adm and "Classic" not in adm, adm[:300])
    c.ev("window.__marker=2")
    tap(c, "Array.from(document.querySelectorAll('[class*=astryx-drawer] a')).filter(function(a){return a.textContent.trim()==='Team'})[0]")
    c.wait("location.pathname==='/app/team' && document.querySelector('#team-content')", 15, "team screen")
    check("administrator: Team opens inside the app (no page load)", c.ev("window.__marker===2"))
    screen_checks(c, "team", (1366, 768), check)
    c.key("Escape")

    summary["csp_violations"] = len([x for x in c.diag() if x.startswith("csp:")])
    summary["page_errors"] = len([x for x in c.diag() if not x.startswith("csp:")]) + len(console_errors(c))
    summary["diag"] = c.diag()[:5]
    summary["console"] = console_errors(c)[:12]
    return summary
