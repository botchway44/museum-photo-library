"""Browser scenario for the React Face labelling screen (/app/annotate), driven over CDP with real mouse, touch and key events (web_cdp.Chrome).
Covers the blind and assisted passes, drawing / moving / resizing with a mouse and with fingers, pinch zoom, undo, the finishing steps, the name combobox
and the 'looks like' answers, conflicts, offline, a refused save, and the blind rules in the browser (no model box, no suggestion, no assisted request for a
locked blind image anywhere in the markup, the requests or the screen). Synthetic data only (tests/webapp_rig.py).
run(c, base, cfg, check) -> summary. cfg: user, pw, newpw, blind (ids), plain (ids), groups (ids)."""
import json
import time

import web_cdp as W
import web_cdp_webapp as WA
from web_cdp_webapp import SCROLL, TOUCHABLE, btn, console_errors, set_size, set_react, shot, tap

HOSTILE_EVIDENCE = '"><script>window.__xss=2</script>\nsecond line'
HOSTILE_NAME = '<img src=x onerror="window.__xss=1"> Hostile'
IW, IH = 400, 300      # original pixels of the synthetic annotate images
MODEL_BOX_NUMBERS = ("203.75", "41.5,", "83.0")


def js(v):
    return json.dumps(v)


def screen_of(c, ox, oy):
    """viewport coordinates of the ORIGINAL-pixel point (ox, oy) of the current image (from the picture's own on-screen rectangle)."""
    r = c.ev("(function(){var r=document.getElementById('pic').getBoundingClientRect();return [r.left,r.top,r.width,r.height]})()")
    return r[0] + ox / IW * r[2], r[1] + oy / IH * r[3]


def mouse(c, typ, x, y, buttons=0):
    c.send("Input.dispatchMouseEvent", type=typ, x=x, y=y, button="none" if typ == "mouseMoved" else "left", buttons=buttons, clickCount=0 if typ == "mouseMoved" else 1)


def drag_mouse(c, a, b, steps=6):
    x0, y0 = screen_of(c, *a)
    x1, y1 = screen_of(c, *b)
    mouse(c, "mouseMoved", x0, y0)
    mouse(c, "mousePressed", x0, y0, 1)
    for k in range(1, steps):
        mouse(c, "mouseMoved", x0 + (x1 - x0) * k / (steps - 1), y0 + (y1 - y0) * k / (steps - 1), 1)
    mouse(c, "mouseReleased", x1, y1)
    time.sleep(0.15)


def drag_touch(c, a, b, steps=6):
    """One finger from original point a to original point b."""
    x0, y0 = screen_of(c, *a)
    x1, y1 = screen_of(c, *b)
    c.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x0, "y": y0, "id": 1}])
    for k in range(1, steps):
        c.send("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x0 + (x1 - x0) * k / (steps - 1), "y": y0 + (y1 - y0) * k / (steps - 1), "id": 1}])
    c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    time.sleep(0.2)


def stage_rect(c):
    return c.ev("(function(){var r=document.getElementById('stage').getBoundingClientRect();return [r.left,r.top,r.width,r.height]})()")


def pinch(c, d0, d1, steps=6):
    """Two fingers around the centre of the stage, moving apart (d1 > d0) or together."""
    l, t, w, h = stage_rect(c)
    cx, cy = l + w / 2, t + h / 2
    pts = lambda d: [{"x": cx - d / 2, "y": cy, "id": 1}, {"x": cx + d / 2, "y": cy, "id": 2}]
    c.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=pts(d0))
    for k in range(1, steps):
        c.send("Input.dispatchTouchEvent", type="touchMove", touchPoints=pts(d0 + (d1 - d0) * k / (steps - 1)))
    # lift both fingers one after the other (a real hand does), so the browser's touch state is clean for the next gesture
    c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[pts(d1)[1]])
    c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    time.sleep(0.25)


def saved(c, timeout=10):
    c.wait("document.querySelector('#savebox') && document.querySelector('#savebox').textContent==='All answers saved'", timeout, "annotate saved indicator")


def open_annotate(c, base, query=""):
    c.goto("about:blank")
    c.goto(base + "/app/annotate" + query)
    c.wait("document.querySelector('.an[data-ready=\"1\"]')", 15, "annotate ready")
    time.sleep(0.3)


def record(c, iid, mode):
    r = W.page_get(c, "/api/annotate/images/%s?mode=%s" % (iid, mode))
    return r["json"]["record"] if r["status"] == 200 else r


def current(c):
    return c.ev("document.querySelector('.an').getAttribute('data-image')")


def mode(c):
    return c.ev("document.querySelector('.an').getAttribute('data-mode')")


def chips(c):
    return c.ev("Array.from(document.querySelectorAll('.an-chip')).map(function(b){return b.getAttribute('aria-label')})")


def off(c, sel):
    """Is the control switched off? (Astryx marks it aria-disabled)"""
    return c.ev("(function(){var e=document.querySelector(%s);return !!e && (e.disabled || e.getAttribute('aria-disabled')==='true')})()" % js(sel))


def select_face(c, i):
    c.ev("(function(){var b=document.querySelector('.an-chip[data-i=\"%d\"]'); if(b.getAttribute('aria-pressed')!=='true') b.click()})()" % i)
    c.wait("document.getElementById('panel')", 5)


def decision_text(c):
    return c.ev("document.getElementById('decision').textContent")


def press(c, label):
    c.ev("(function(){var b=%s; if(!b) throw new Error('no button %s'); b.click()})()" % (btn(label), label))


def blur(c):
    c.ev("document.activeElement && document.activeElement.blur()")


def page_text(c):
    return c.ev("document.documentElement.outerHTML")


def requested(c, needle):
    """Has this page asked the server for a URL containing `needle` (Resource Timing lists every fetch)?"""
    return c.ev("performance.getEntriesByType('resource').some(function(e){return e.name.indexOf(%s)>=0})" % js(needle))


def intercept_puts(c, status, message, seconds=1.5, enable=True):
    """Answer every PUT /api/annotate/images/* with `status` for a short while (Chrome's Fetch domain); status=None only counts them."""
    import base64
    if enable:
        c.send("Fetch.enable", patterns=[{"urlPattern": "*/api/annotate/images/*", "requestStage": "Request"}])
    n, t0 = 0, time.time()
    while time.time() - t0 < seconds:
        c.pump(0.2)
        evs, c.events = c.events, []
        for e in evs:
            if e.get("method") != "Fetch.requestPaused":
                c.events.append(e)
                continue
            rid = e["params"]["requestId"]
            if e["params"]["request"]["method"] == "PUT" and status is not None:
                body = json.dumps({"error": {"code": "invalid_input", "message": message}}).encode()
                c.send("Fetch.fulfillRequest", requestId=rid, responseCode=status, responseHeaders=[{"name": "Content-Type", "value": "application/json"}], body=base64.b64encode(body).decode())
                n += 1
            else:
                if e["params"]["request"]["method"] == "PUT":
                    n += 1
                c.send("Fetch.continueRequest", requestId=rid)
    return n


def layout(c, name, check, hint=""):
    s = c.ev(SCROLL)
    check("%s: page does not scroll" % name, s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1 and s["bsh"] <= s["ih"] + 1, str(s))
    small = [t for t in c.ev(TOUCHABLE) if min(t["w"], t["h"]) < 47]
    check("%s: every button, link and input is at least 48 px" % name, not small, str(small[:5]))
    g = c.ev("""(function(){var iw=innerWidth,ih=innerHeight;function R(e){var r=e.getBoundingClientRect();return {l:r.left,r:r.right,t:r.top,b:r.bottom,w:r.width,h:r.height}}
      var st=R(document.getElementById('stage')), bar=R(document.querySelector('.kiosk-bottom')), acts=document.querySelector('.an-actions'), nav=document.querySelector('.an-bar');
      var ctl=Array.from(document.querySelectorAll('.an-actions button, .an-bar button, .an-zctl button')).map(R), over=0;
      for(var i=0;i<ctl.length;i++)for(var j=i+1;j<ctl.length;j++){var a=ctl[i],b=ctl[j];if(Math.min(a.r,b.r)-Math.max(a.l,b.l)>1&&Math.min(a.b,b.b)-Math.max(a.t,b.t)>1)over++}
      var pic=document.getElementById('pic'), p=pic?R(pic):null;
      return {stage:st, over:over, inside:ctl.every(function(a){return a.l>=-1&&a.r<=iw+1&&a.t>=-1&&a.b<=ih+1}), aboveBar:ctl.every(function(a){return a.b<=bar.t+1}), pic:p}})()""")
    check("%s: stage is big (>= 300 x 200), controls inside the window, none overlapping, all above the bottom bar" % name,
          g["stage"]["w"] >= 300 and g["stage"]["h"] >= 200 and g["over"] == 0 and g["inside"] and g["aboveBar"], str(g)[:300])
    f = c.ev(WA.FONTS)
    check("%s: no text under 14 px" % name, f["min"] >= 14 and not f["small"], str(f))


def run(c, base, cfg, check):
    blind, plain, groups = cfg["blind"], cfg["plain"], cfg["groups"]
    b0, b1, b2 = blind
    p0, p1, p2 = plain
    summary = {}
    set_size(c, 1366, 768, False)
    import web_cdp_review as WR
    WR.signin(c, base, cfg["user"], cfg["pw"], cfg["newpw"])
    c.wait("document.querySelector('dialog[open] #tour-skip') || document.querySelector('#greeting')", 15)
    if c.ev("!!document.querySelector('dialog[open] #tour-skip')"):
        c.ev("document.querySelector('#tour-skip').click()")
        time.sleep(0.4)

    # ---------------------------------------------------------------- the menu and the Home tile open the React screen
    tap(c, btn("Menu")); time.sleep(0.5)
    items = c.ev("Array.from(document.querySelectorAll('[class*=astryx-drawer] a')).map(function(a){return a.textContent.trim()})")
    check("menu: Review has the one entry Tasks, nothing is marked Classic any more", any(i.startswith("Tasks") for i in items) and not any(i.startswith("Face labelling") for i in items) and not any("Classic" in i for i in items), str(items))
    c.ev("window.__marker=1")
    tap(c, "Array.from(document.querySelectorAll('[class*=astryx-drawer] a')).filter(function(a){return a.textContent.indexOf('Tasks')===0})[0]")
    c.wait("location.pathname==='/app/tasks' && document.querySelector('[data-task=annotate]')", 15, "tasks page")
    check("menu: Tasks opens inside the app (no page load)", c.ev("window.__marker===1"))
    check("Tasks: the Face labelling tile links to the React screen", c.ev("document.querySelector('[data-task=annotate]').getAttribute('href')").startswith("/app/annotate"), c.ev("document.querySelector('[data-task=annotate]').getAttribute('href')"))
    open_annotate(c, base)

    # ---------------------------------------------------------------- blind image first: no model boxes, no suggestions, nothing from the computer
    check("annotate: starts on the first blind image, in the blind (first) pass", current(c) == b0 and mode(c) == "blind")
    check("annotate: the mode bar says the computer's boxes are hidden", "boxes are hidden" in c.ev("document.getElementById('modebar').textContent") and c.ev("document.getElementById('modebar').getAttribute('data-mode')") == "blind")
    check("annotate: the rules link goes to the policy page of the app (same tab)", c.ev("document.querySelector('.an-rules').getAttribute('href')") == "/app/policy" and c.ev("document.querySelector('.an-rules').target") == "")
    # the rules page and back: same tab, no page load, the same photograph afterwards
    c.ev("window.__marker=7")
    tap(c, "document.querySelector('.an-rules')")
    c.wait("location.pathname==='/app/policy' && document.querySelector('.pol-body')", 15, "rules page")
    check("rules page: opened inside the app (no page load), one h1, a table, the version (the test policy has one h2: no table of contents, covered by Vitest)",
          c.ev("window.__marker===7") and c.ev("document.querySelectorAll('h1').length")==1 and c.ev("!!document.querySelector('.pol table')") and "Version of the rules" in c.ev("document.getElementById('pol-version').textContent"))
    check("rules page: the policy text is text (the angle brackets of the test policy are visible, no <b> element made)", "<b>profiles</b>" in c.ev("document.querySelector('.pol-body').textContent") and c.ev("document.querySelector('.pol-body b')") is None)
    check("rules page: the page itself does not scroll, the content area does", c.ev("document.documentElement.scrollHeight<=document.documentElement.clientHeight+1"))
    for w, h in ((1024, 768), (768, 1024)):
        set_size(c, w, h, True)
        time.sleep(0.3)
        check("rules page %dx%d: no sideways page scroll, back button at least 48 px high, the table scrolls inside its own box" % (w, h),
              c.ev("document.documentElement.scrollWidth<=document.documentElement.clientWidth+1") and c.ev("document.getElementById('pol-back').getBoundingClientRect().height>=47.5") and c.ev("document.querySelector('.pol-tablewrap').getAttribute('tabindex')==='0'"))
        shot(c, "policy-%dx%d" % (w, h))
    set_size(c, 1366, 768, False)
    tap(c, "document.getElementById('pol-back')")
    c.wait("location.pathname==='/app/annotate' && document.querySelector('.an[data-ready=\"1\"]')", 15, "back to face labelling")
    check("rules page: Back returns to the same photograph in the same mode", current(c) == b0 and mode(c) == "blind" and c.ev("window.__marker===7"), current(c))
    check("annotate: no box on the picture and none in the list", c.ev("document.querySelectorAll('#overlay g').length") == 0 and chips(c) == [])
    html = page_text(c)
    check("blind: no model box number and no model face id anywhere in the markup", not any(n in html for n in MODEL_BOX_NUMBERS) and (b0 + "_0") not in html)
    check("blind: this page never asked for the assisted view of a blind image (Resource Timing lists every request)", not requested(c, "mode=assisted") and requested(c, "/api/annotate/images/%s?mode=blind" % b0))
    check("blind: the server refuses the assisted view of a blind image", W.page_get(c, "/api/annotate/images/%s?mode=assisted" % b0)["status"] == 403)
    c.ev("performance.clearResourceTimings()")
    check("annotate: the picture is shown (served to the signed-in user)", c.ev("document.getElementById('pic').complete && document.getElementById('pic').naturalWidth>0"))
    check("annotate: the save indicator starts calm", c.ev("document.getElementById('savebox').textContent") == "All answers saved")
    layout(c, "annotate blind 1366x768", check)

    # ---------------------------------------------------------------- draw with the mouse, name, certainty, evidence
    drag_mouse(c, (45, 45), (120, 120))
    WA.shot(c, "annotate_blind_box_synthetic")
    check("blind: a box was drawn (one chip, one box on the picture, selected)", len(chips(c)) == 1 and c.ev("document.querySelectorAll('#overlay g').length") == 1 and c.ev("document.querySelector('#overlay g').getAttribute('data-sel')") == "1")
    check("blind: the panel opens with Delete and without Accept / Reject (a box you drew needs no answer)", c.ev("!!document.getElementById('f-del') && !document.getElementById('b-accepted')"))
    set_react(c, ".an-panel .nc-field input", HOSTILE_NAME)
    check("blind: the name box lists known names only, no 'looks like' group (independence)", c.ev("!document.querySelector('#sug') && !Array.from(document.querySelectorAll('.nc-gh')).some(function(e){return e.textContent.indexOf('Suggested by the computer')>=0})"))
    c.ev("document.querySelector('[data-cert=probable]').click()")
    set_react(c, "#f-evid", HOSTILE_EVIDENCE) if c.ev("document.querySelector('#f-evid').tagName") == "INPUT" else c.ev("(function(){var e=document.querySelector('#f-evid');var d=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value');d.set.call(e,%s);e.dispatchEvent(new Event('input',{bubbles:true}))})()" % js(HOSTILE_EVIDENCE))
    check("xss: a hostile name and evidence did not run", c.ev("window.__xss") is None)
    check("xss: no element was created from the name or evidence", c.ev("document.querySelectorAll('.an-panel img:not(#cap-img), .an-panel script, .an-chips img').length") == 0)
    c.ev("document.getElementById('f-evid').focus()")
    c.key("k")
    check("keys: a shortcut is off while typing in a field (k typed into the evidence box did not open Skip)", not c.ev("!!document.querySelector('dialog[open]')") and decision_text(c).startswith("Not finished"))
    c.ev("(function(){var e=document.querySelector('#f-evid');var d=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value');d.set.call(e,%s);e.dispatchEvent(new Event('input',{bubbles:true}))})()" % js(HOSTILE_EVIDENCE))
    blur(c)
    time.sleep(0.8)
    c.key("Escape")
    c.key("d")
    check("blind: Image done (key d) finishes the image", decision_text(c).startswith("Finished"))
    saved(c)
    rec = record(c, b0, "blind")
    check("blind: saved on the server verbatim", rec["image_decision"] == "done" and rec["faces"][0]["person_name"] == HOSTILE_NAME and rec["faces"][0]["evidence"] == HOSTILE_EVIDENCE and rec["faces"][0]["certainty"] == "probable", json.dumps(rec["faces"][0])[-300:])
    check("blind: the box is in original pixels (near 45,45 to 120,120)", abs(rec["faces"][0]["x"] - 45) < 4 and abs(rec["faces"][0]["y"] - 45) < 4 and abs(rec["faces"][0]["w"] - 75) < 6, json.dumps(rec["faces"][0]))
    check("blind: its face id follows the manual pattern", rec["faces"][0]["face_id"] == b0 + "_m1")

    # ---------------------------------------------------------------- move, resize, undo (mouse), then finger drawing is checked later
    drag_mouse(c, (200, 100), (260, 170))
    n = len(chips(c))
    check("blind: a second box", n == 2)
    f0 = c.ev("(function(){var r=document.querySelector('#overlay g[data-sel=\"1\"] rect');return [parseFloat(r.getAttribute('x')),parseFloat(r.getAttribute('y')),parseFloat(r.getAttribute('width')),parseFloat(r.getAttribute('height'))]})()")
    cx, cy = screen_of(c, 230, 135)
    mouse(c, "mouseMoved", cx, cy); mouse(c, "mousePressed", cx, cy, 1)
    for k in range(1, 5):
        mouse(c, "mouseMoved", cx + 10 * k, cy + 6 * k, 1)
    mouse(c, "mouseReleased", cx + 40, cy + 24)
    time.sleep(0.15)
    f1 = c.ev("(function(){var r=document.querySelector('#overlay g[data-sel=\"1\"] rect');return [parseFloat(r.getAttribute('x')),parseFloat(r.getAttribute('y')),parseFloat(r.getAttribute('width')),parseFloat(r.getAttribute('height'))]})()")
    check("blind: dragging inside a box moves it (size unchanged)", abs(f1[0] - f0[0] - 40) < 2 and abs(f1[1] - f0[1] - 24) < 2 and abs(f1[2] - f0[2]) < 1 and abs(f1[3] - f0[3]) < 1, "%s -> %s" % (f0, f1))
    hx, hy = f1[0] + f1[2], f1[1] + f1[3]
    ox = c.ev("document.getElementById('stage').getBoundingClientRect().left"); oy = c.ev("document.getElementById('stage').getBoundingClientRect().top")
    mouse(c, "mouseMoved", ox + hx, oy + hy); mouse(c, "mousePressed", ox + hx, oy + hy, 1)
    for k in range(1, 5):
        mouse(c, "mouseMoved", ox + hx + 8 * k, oy + hy + 6 * k, 1)
    mouse(c, "mouseReleased", ox + hx + 32, oy + hy + 24)
    time.sleep(0.15)
    f2 = c.ev("(function(){var r=document.querySelector('#overlay g[data-sel=\"1\"] rect');return [parseFloat(r.getAttribute('x')),parseFloat(r.getAttribute('y')),parseFloat(r.getAttribute('width')),parseFloat(r.getAttribute('height'))]})()")
    check("blind: dragging the corner handle resizes it (top-left stays)", abs(f2[0] - f1[0]) < 1.5 and abs(f2[1] - f1[1]) < 1.5 and f2[2] - f1[2] > 20 and f2[3] - f1[3] > 14, "%s -> %s" % (f1, f2))
    for k in range(3):
        press(c, "Undo"); time.sleep(0.15)
    check("undo: resize, move and the second box were taken back one by one", len(chips(c)) == 1)
    check("undo: the first box is untouched", abs(rec["faces"][0]["x"] - 45) < 4)
    saved(c)
    check("undo: the undone state was saved", len(record(c, b0, "blind")["faces"]) == 1)
    rec = record(c, b0, "blind")

    # ---------------------------------------------------------------- the unlock: confirm, freeze, second pass
    check("unlock: offered only after the image is finished", c.ev("!!document.getElementById('b-unlock')"))
    press(c, "Show the computer’s boxes")
    c.wait("document.querySelector('[role=alertdialog]')", 5, "confirm")
    check("unlock: asks for confirmation and says the first pass freezes", "locked" in c.ev("document.querySelector('[role=alertdialog]').textContent"))
    press(c, "Cancel") if c.ev("!!%s" % btn("Cancel")) else c.key("Escape")
    time.sleep(0.4)
    check("unlock: Cancel changes nothing", mode(c) == "blind" and not requested(c, "/api/annotate/images/%s?mode=assisted" % b0))
    press(c, "Show the computer’s boxes")
    c.wait("document.querySelector('[role=alertdialog]')", 5)
    c.ev("(function(){Array.from(document.querySelectorAll('[role=alertdialog] button')).filter(function(b){return b.textContent.trim()==='Yes, show them'})[0].click()})()")
    c.wait("document.querySelector('.an')&&document.querySelector('.an').getAttribute('data-mode')==='assisted'&&document.querySelector('.an[data-ready=\"1\"]')&&document.querySelectorAll('#overlay g').length>=2", 15, "second pass")
    check("assisted: the mode bar says the computer's boxes are shown", "boxes are shown" in c.ev("document.getElementById('modebar').textContent"))
    check("assisted: the computer's two boxes are drawn (the first pass is a separate record)", c.ev("document.querySelectorAll('#overlay g').length") == 2 and all("computer box" in l for l in chips(c)), str(chips(c)))
    fr = W.page_api(c, "PUT", "/api/annotate/images/" + b0, dict(mode="blind", base_updated_at=rec["updated_at"], image_decision="", skip_reason="", faces=[]))
    c.ev("performance.clearResourceTimings()")
    check("assisted: the first pass is frozen on the server", fr["status"] == 409 and fr["json"]["error"]["code"] == "blind_frozen", fr["text"][:200])
    c.key("d")
    check("assisted: Image done is refused while computer boxes still wait for an answer", decision_text(c).startswith("Not finished") and "still to answer" in c.ev("document.getElementById('pending').textContent"))
    select_face(c, 0)
    press(c, "Accept")
    select_face(c, 1)
    press(c, "Reject")
    check("assisted: Accept and Reject set the box state", "accepted" in chips(c)[0] and "rejected" in chips(c)[1], str(chips(c)))
    drag_mouse(c, (250, 200), (300, 250))
    check("assisted: a face the computer missed can be added", len(chips(c)) == 3)
    blur(c)
    c.key("d")
    saved(c)
    rec2 = record(c, b0, "assisted")
    check("assisted: saved separately from the first pass", rec2["image_decision"] == "done" and sorted(f["status"] for f in rec2["faces"]) == ["accepted", "accepted", "rejected"], json.dumps(rec2)[:300])
    check("blind: its own record is unchanged", record(c, b0, "blind")["updated_at"] == rec["updated_at"])
    check("progress line counts the pass of the current image", "Second pass 1/4" in c.ev("document.getElementById('progress').textContent"), c.ev("document.getElementById('progress').textContent"))

    # ---------------------------------------------------------------- skip with a reason, 'no faces visible', re-open
    open_annotate(c, base, "?img=" + p0)
    check("ordinary image opens in the second pass with the computer's boxes", mode(c) == "assisted" and len(chips(c)) == 2)
    blur(c)
    c.key("k")
    c.wait("document.querySelector('dialog[open] #skip-pop')", 5, "skip popup")
    check("skip: Skip asks for a reason first (four plain choices)", c.ev("Array.from(document.querySelectorAll('dialog[open] #skip-pop [data-reason]')).map(function(b){return b.getAttribute('data-reason')})") == ["hard", "ambiguous", "no-faces-visible", "other"])
    c.ev("document.querySelector('dialog[open] #skip-pop [data-reason=hard]').click()")
    time.sleep(0.3)
    check("skip: the image is marked skipped with that reason", "Skipped: Too hard" in decision_text(c), decision_text(c))
    saved(c)
    r = record(c, p0, "assisted")
    check("skip: saved with its reason", r["image_decision"] == "skip" and r["skip_reason"] == "hard")
    press(c, "Change the reason")
    c.wait("document.querySelector('dialog[open] #skip-pop')", 5)
    c.ev("document.querySelector('dialog[open] #skip-pop [data-reason=other]').click()")
    saved(c)
    check("skip: the reason can be changed after the fact", record(c, p0, "assisted")["skip_reason"] == "other")
    press(c, "No faces visible")
    saved(c)
    r = record(c, p0, "assisted")
    check("no faces visible: one tap = skipped with the reason no-faces-visible", r["image_decision"] == "skip" and r["skip_reason"] == "no-faces-visible", json.dumps(r)[:200])
    press(c, "Open again")
    check("re-open: clears the decision", decision_text(c).startswith("Not finished"))
    press(c, "Undo")
    check("undo: the skip is back", "Skipped" in decision_text(c))
    saved(c)
    check("undo: restored state saved", record(c, p0, "assisted")["image_decision"] == "skip")

    # ---------------------------------------------------------------- reload restore and the frozen pass
    open_annotate(c, base, "?set=pilot&img=" + b0)
    check("reload: back on the same image in the second pass", current(c) == b0 and mode(c) == "assisted")
    check("reload: box answers restored from the server", sorted("accepted" if "accepted" in l else "rejected" if "rejected" in l else "x" for l in chips(c)).count("rejected") == 1)
    press(c, "See my locked first pass")
    c.wait("document.querySelector('.an').getAttribute('data-mode')==='blind' && document.querySelector('.an[data-ready=\"1\"]')", 10)
    check("frozen: the first pass is viewable, says read only, and its buttons are off", "locked" in c.ev("document.getElementById('modebar').textContent").lower() and off(c, "#b-done") and off(c, "#b-undo"), c.ev("document.getElementById('modebar').textContent"))
    p = c.ev("document.getElementById('stage').getBoundingClientRect().left+60"), c.ev("document.getElementById('stage').getBoundingClientRect().top+60")
    before = len(chips(c))
    mouse(c, "mouseMoved", p[0], p[1]); mouse(c, "mousePressed", p[0], p[1], 1); mouse(c, "mouseMoved", p[0] + 90, p[1] + 90, 1); mouse(c, "mouseReleased", p[0] + 90, p[1] + 90)
    c.key("d")
    time.sleep(0.4)
    check("frozen: drawing and keys change nothing, nothing is waiting to be saved", len(chips(c)) == before and c.ev("document.getElementById('savebox').textContent") == "All answers saved")
    press(c, "Back to the second pass")
    c.wait("document.querySelector('.an').getAttribute('data-mode')==='assisted' && document.querySelector('.an[data-ready=\"1\"]')", 10)

    # ---------------------------------------------------------------- conflict (a second device saves the same image)
    open_annotate(c, base, "?img=" + p1)
    other = W.page_api(c, "PUT", "/api/annotate/images/" + p1, dict(mode="assisted", base_updated_at="", image_decision="skip", skip_reason="other", faces=[]))
    check("conflict: the other device saved first", other["status"] == 200, other["text"][:200])
    blur(c)
    c.key("k"); c.wait("document.querySelector('dialog[open] #skip-pop')", 5)
    c.ev("document.querySelector('dialog[open] #skip-pop [data-reason=hard]').click()")
    c.wait("document.querySelector('dialog[open] #conflict')", 10, "conflict dialog")
    check("conflict: both versions are shown", "skip (other)" in c.ev("document.getElementById('conflict-theirs').textContent") and c.ev("document.getElementById('conflict-mine').textContent").startswith("skip"), c.ev("document.getElementById('conflict').textContent"))
    check("conflict: the indicator says so and editing is blocked", "saved elsewhere" in c.ev("document.getElementById('savebox').textContent") and off(c, "#b-done"), c.ev("document.getElementById('savebox').textContent"))
    c.ev("document.getElementById('conflict-theirs-btn').click()")
    c.wait("!document.querySelector('dialog[open] #conflict')", 5)
    check("conflict: the saved version was taken", "Something else" in decision_text(c), decision_text(c))
    saved(c)
    cur = record(c, p1, "assisted")
    W.page_api(c, "PUT", "/api/annotate/images/" + p1, dict(mode="assisted", base_updated_at=cur["updated_at"], image_decision="skip", skip_reason="hard", faces=[]))
    press(c, "Change the reason"); c.wait("document.querySelector('dialog[open] #skip-pop')", 5)
    c.ev("document.querySelector('dialog[open] #skip-pop [data-reason=no-faces-visible]').click()")
    c.wait("document.querySelector('dialog[open] #conflict')", 10, "second conflict")
    c.ev("document.getElementById('conflict-mine-btn').click()")
    saved(c)
    final = record(c, p1, "assisted")
    check("conflict: keeping mine overwrote the other version", final["image_decision"] == "skip" and final["skip_reason"] == "no-faces-visible", json.dumps(final)[:200])

    # ---------------------------------------------------------------- offline, then a refused save with Retry, then the typing debounce
    open_annotate(c, base, "?img=" + p2)
    c.set_offline(True)
    select_face(c, 0); press(c, "Accept")
    select_face(c, 1); press(c, "Accept")
    blur(c)
    c.key("d")
    c.wait("document.getElementById('offline') || document.getElementById('savebox').className.indexOf('retrying')>=0", 10, "offline notice")
    check("offline: a bar says the work is kept and the indicator says it is waiting", "kept on this page" in (c.ev("(document.getElementById('offline')||{}).textContent") or "") and "Not saved" in c.ev("document.getElementById('savebox').textContent"), c.ev("document.getElementById('savebox').textContent"))
    c.set_offline(False)
    saved(c, 30)
    r = record(c, p2, "assisted")
    check("offline: the work was saved when the connection came back", r["image_decision"] == "done" and [f["status"] for f in r["faces"]] == ["accepted", "accepted"], json.dumps(r)[:200])
    press(c, "Open again")
    saved(c)
    check("flag: boxes without Done are flagged in the progress line and the decision text", "not marked done" in c.ev("document.getElementById('progress').textContent") and "Has boxes" in decision_text(c), c.ev("document.getElementById('progress').textContent"))
    press(c, "More"); c.wait("document.querySelector('dialog[open] #started-list')", 5)
    check("flag: More lists the image with boxes that is not marked done", p2[:10] in c.ev("document.getElementById('started-list').textContent"))
    check("rules: More carries the one-line reminder of the labelling rules and its version", "Tight box" in c.ev("document.getElementById('policy-line').textContent") and "(version " in c.ev("document.getElementById('policy-line').textContent"), c.ev("document.getElementById('policy-line').textContent"))
    c.ev("document.querySelector('[data-filter=started]').click()")
    time.sleep(0.4)
    check("flag: the 'Boxes, not marked done' filter keeps it", current(c) == p2)
    press(c, "More"); c.ev("document.querySelector('[data-filter=all]').click()"); time.sleep(0.3)
    blur(c)
    c.send("Fetch.enable", patterns=[{"urlPattern": "*/api/annotate/images/*", "requestStage": "Request"}])
    c.key("d")
    refused = intercept_puts(c, 422, "Refused for the test", enable=False)
    check("failure: the refusal reached the page", refused >= 1, str(refused))
    check("failure: the indicator says Failed and a red bar offers Retry", c.ev("document.getElementById('savebox').textContent").startswith("Failed - ") and "NOT SAVED" in c.ev("(document.getElementById('savefail')||{}).textContent||''"))
    check("failure: leaving the page is warned about", c.ev("(function(){var e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented})()"))
    c.send("Fetch.disable")
    press(c, "Retry")
    saved(c, 20)
    check("failure: Retry saved the image and the bar is gone", record(c, p2, "assisted")["image_decision"] == "done" and c.ev("!document.getElementById('savefail')"))
    select_face(c, 0)
    c.send("Fetch.enable", patterns=[{"urlPattern": "*/api/annotate/images/*", "requestStage": "Request"}])
    c.ev("(function(){var e=document.querySelector('.an-panel .nc-field input');e.focus();var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');var i=0;var t=setInterval(function(){d.set.call(e,'Typing Person '+i);e.dispatchEvent(new Event('input',{bubbles:true}));i++;if(i>=60)clearInterval(t)},20)})()")
    puts = intercept_puts(c, None, "", seconds=3, enable=False)
    c.send("Fetch.disable")
    blur(c)
    saved(c, 20)
    check("debounce: the typed name was saved", record(c, p2, "assisted")["faces"][0]["person_name"] == "Typing Person 59")
    check("debounce: 60 keystrokes in about 1.2 s made at most 4 save requests (the limit is 240 a minute)", 1 <= puts <= 4, str(puts))
    return summary


def run_suggest(c, base, cfg, check):
    """The 'looks like' suggestions, captions and the groups set as the already signed-in first reviewer (call after run())."""
    blind, plain, groups = cfg["blind"], cfg["plain"], cfg["groups"]
    b1 = blind[1]
    p0, p1, p2 = plain
    g0 = groups[0]
    c.ev("window.__xss=undefined")
    open_annotate(c, base, "?img=" + b1)
    check("suggest: a locked blind image shows no suggestion panel and holds no names", c.ev("!document.getElementById('sug')") and "Quentin" not in page_text(c) and mode(c) == "blind")
    check("suggest: this page made no assisted request for a locked blind image", not requested(c, "/api/annotate/images/%s?mode=assisted" % b1))
    c.ev("performance.clearResourceTimings()")
    r = W.page_get(c, "/api/annotate/images/%s?mode=assisted" % b1)
    check("suggest: the server refuses the assisted view of the locked blind image and sends no names", r["status"] == 403 and "Quentin" not in r["text"] and "uggest" not in r["text"], r["text"][:200])
    r = W.page_get(c, "/api/annotate/images/%s?mode=blind" % b1)
    check("suggest: the blind response carries an empty suggestion map", r["status"] == 200 and r["json"]["image"]["suggestions"] == {})
    r = W.page_get(c, "/media/caption/%s_cap0" % b1)
    check("caption: the crop of a LOCKED blind image is refused by the media route and the page shows none", r["status"] == 404 and not c.ev("!!document.getElementById('cap')"))

    open_annotate(c, base, "?img=" + p0)
    # a face that carries the control flag: the panel looks like any other
    ci = [i for i, l in enumerate(chips(c))][0]
    select_face(c, ci)
    c.wait("[].every.call(document.querySelectorAll('#sug img'), function(im){return im.complete})", 10, "reference crops")
    st = c.ev("(function(){var rows=[].map.call(document.querySelectorAll('#sug .sugrow'),function(r){var im=r.querySelector('img');return {text:r.textContent,img:im?(im.complete&&im.naturalWidth>0):null}});return {rows:rows,text:document.getElementById('sug').textContent}})()")
    check("suggest: the panel shows its candidates, each with a loaded reference crop", len(st["rows"]) >= 3 and all(x["img"] for x in st["rows"] if x["img"] is not None), json.dumps(st)[:300])
    check("suggest: nothing says 'control', 'deliberate' or shows a score", all(w not in st["text"].lower() for w in ("control", "deliberate", "score")) and "0." not in st["text"])
    WA.shot(c, "annotate_suggestions_synthetic")
    yes0 = c.ev("document.querySelector('#sug .sugrow button').textContent")
    c.ev("document.querySelector('#sug .sugrow button').click()")
    name = yes0[len("Yes, "):]
    check("suggest: one tap on a candidate sets the face's name", c.ev("document.querySelector('.an-panel .nc-field input').value") == name, name)
    check("suggest: the chosen button is marked and the answer is described", c.ev("document.querySelector('#sug .sugrow button').getAttribute('aria-pressed')") == "true" and ("that is " + name) in c.ev("document.getElementById('sug-answer').textContent"))
    saved(c)
    rec = record(c, p0, "assisted")
    faces = [f for f in rec["faces"] if f["suggest"]]
    check("suggest: the answer is stored on the server", len(faces) == 1 and faces[0]["suggest"]["action"] == "accepted" and faces[0]["suggest"]["accepted_source"] == "looks_like" and faces[0]["person_name"] == name, json.dumps(rec)[:300])
    select_face(c, 1)
    c.ev("document.getElementById('sug-not').click()")
    saved(c)
    rec = record(c, p0, "assisted")
    check("suggest: Not them is stored as rejected_all", rec["faces"][1]["suggest"]["action"] == "rejected_all" and rec["faces"][1]["person_name"] == "")
    r = W.page_get(c, "/api/annotate/images/%s?mode=assisted" % p0)
    check("suggest: reviewer responses never carry the control flag, a score or a band", not any(w in r["text"] for w in ("control", "top_score", "score_band", "-0.0517", '"s":')), r["text"][:200])
    # independence, positive control: in the second pass the name box offers the computer's names in their own labelled group, never ranked into the plain list
    c.ev("document.querySelector('.an-panel .nc-toggle button').click()")
    c.wait("document.querySelector('.an-panel .nc-pop')", 5, "name list")
    grp = c.ev("(function(){var p=document.querySelector('.an-panel .nc-pop');return {heads:Array.from(p.querySelectorAll('.nc-gh')).map(function(e){return e.textContent}),sug:Array.from(p.querySelectorAll('[aria-label=\"Suggested by the computer\"] .nc-n')).map(function(e){return e.textContent})}})()")
    check("independence: in the second pass the name list has a separate group 'Suggested by the computer (not confirmed)' above 'All known names'", grp["heads"][:2] == ["Suggested by the computer (not confirmed)", "All known names"] and len(grp["sug"]) >= 3, str(grp))
    check("independence: the suggested names are exactly the 'Yes' candidates of this box", sorted(grp["sug"]) == sorted(x[5:] for x in c.ev("Array.from(document.querySelectorAll('#sug .sug-yes')).map(function(b){return b.textContent})")), str(grp))
    c.ev("document.querySelector('.an-panel .nc-toggle button').click()")
    c.wait("!document.querySelector('.an-panel .nc-pop')", 5, "name list closed")
    # Someone else: a name box with the plain list only (no computer group)
    c.ev("document.getElementById('sug-else').click()")
    c.wait("document.getElementById('sug-typed-row')", 5)
    set_react(c, "#sug-typed-row .nc-field input", "Zed Typed")
    check("independence: 'Someone else' offers the plain list of known names, never the computer's group", c.ev("!Array.from(document.querySelectorAll('.nc-gh')).some(function(e){return e.textContent.indexOf('Suggested by the computer')>=0})"))
    c.ev("document.getElementById('sug-typed-ok').click()")
    check("suggest: the typed name becomes the answer and the name", "Zed Typed" == c.ev("document.querySelector('.an-panel .nc-field input').value") and "different name: Zed Typed" in c.ev("document.getElementById('sug-answer').textContent"))
    saved(c)
    check("suggest: a typed answer is stored", record(c, p0, "assisted")["faces"][1]["suggest"] == {"action": "typed", "accepted_key": "", "accepted_source": "", "typed_name": "Zed Typed"})
    c.ev("document.getElementById('sug-skip').click()")
    check("suggest: Skip keeps a name that was typed by the person", c.ev("document.querySelector('.an-panel .nc-field input').value") == "Zed Typed")
    press(c, "Undo")
    saved(c)
    check("suggest: Undo restores the previous answer", record(c, p0, "assisted")["faces"][1]["suggest"]["action"] == "typed")

    # filename, caption and handwriting
    open_annotate(c, base, "?img=" + p2)
    select_face(c, 0)
    t = c.ev("document.getElementById('sug').textContent")
    check("suggest: a 'From the file name' row for a single clean lead", "From the file name: Fiona Filename" in t, t[:200])
    c.ev("document.querySelector('#sug .sug-file').click()")
    check("suggest: the file-name answer sets the name", c.ev("document.querySelector('.an-panel .nc-field input').value") == "Fiona Filename")
    select_face(c, 1)
    c.wait("document.getElementById('cap-img') && document.getElementById('cap-img').complete && document.getElementById('cap-img').naturalWidth>0", 10, "caption crop")
    cs = c.ev("(function(){var b=document.getElementById('cap');return {kind:b.getAttribute('data-kind'),note:document.getElementById('cap-note').textContent,href:document.getElementById('cap-open').getAttribute('href'),src:document.getElementById('cap-img').getAttribute('src'),title:b.querySelector('.kiosk-label').textContent}})()")
    check("caption: a typed caption shows its crop, labelled, with a machine-reading note", cs["kind"] == "typed" and cs["title"] == "Caption on the photograph" and "machine reading" in cs["note"] and cs["src"] == "/media/caption/%s_cap1" % p2 and cs["href"] == cs["src"], json.dumps(cs))
    t = c.ev("document.getElementById('sug').textContent")
    check("caption: the machine reading is labelled as such next to its button", "From the caption: Cora Caption" in t and "can be wrong" in t)
    c.ev("document.querySelector('#sug .sug-caption').click()")
    check("caption: one tap sets the name and the caption answer", c.ev("document.querySelector('.an-panel .nc-field input').value") == "Cora Caption")
    saved(c)
    rec = record(c, p2, "assisted")
    check("caption: the caption answer is stored", rec["faces"][1]["suggest"]["accepted_source"] == "caption" and rec["faces"][0]["suggest"]["accepted_source"] == "filename", json.dumps(rec)[:300])
    open_annotate(c, base, "?img=" + p0)
    select_face(c, 0)
    check("suggest: reload restores the answer and the chosen button", c.ev("document.querySelector('#sug .sugrow button').getAttribute('aria-pressed')") == "true" and "that is" in c.ev("document.getElementById('sug-answer').textContent"))
    # groups set
    press(c, "More"); c.wait("document.querySelector('[data-set=groups]')", 5)
    c.ev("document.querySelector('[data-set=groups]').click()")
    c.wait("location.search.indexOf('set=groups')>=0 && document.querySelector('.an[data-ready=\"1\"]')", 15, "groups set")
    check("groups: the list holds only the groups images and none is blind", current(c) == g0 and mode(c) == "assisted")
    check("groups: own progress text", c.ev("document.getElementById('progress').textContent").startswith("Groups 0/2"), c.ev("document.getElementById('progress').textContent"))
    select_face(c, 0)
    check("groups: suggestions are shown for a groups image", c.ev("!!document.getElementById('sug')"))
    c.ev("document.querySelector('#sug .sugrow:nth-child(3) button, #sug .sugrow button').click()")
    for i in (0, 1):
        select_face(c, i); press(c, "Accept")
    blur(c)
    c.key("d")
    saved(c)
    rec = record(c, g0, "assisted")
    check("groups: the image is done with an accepted suggestion", rec["image_decision"] == "done" and rec["faces"][0]["suggest"]["action"] == "accepted", json.dumps(rec)[:300])
    open_annotate(c, base, "?set=pilot")
    check("groups: the main set's progress is untouched by the groups image", not c.ev("document.getElementById('progress').textContent").startswith("Groups set"), c.ev("document.getElementById('progress').textContent"))
    return {}


def run_touch(c0, base, cfg, check):
    """Fingers: draw, move, resize with 48 px handles, pinch zoom, move the picture, on tablet sizes. As the first reviewer (after run()).
    Each size gets a fresh Chrome: after a two-finger gesture Chrome's touch emulation drops the first touches of the next page (a CDP quirk), and a fresh
    browser is the clean way to start every size with untouched input state."""
    blind = cfg["blind"]
    b2 = blind[2]
    sizes = [((1024, 768), "landscape"), ((1280, 800), "landscape"), ((800, 1280), "portrait"), ((768, 1024), "portrait")]
    import web_cdp_review as WR
    for (w, h), kind in sizes:
        c = W.Chrome(size=(w, h))
        try:
            WR.signin(c, base, cfg["user"], cfg["newpw"], cfg["newpw"])
            _touch_size(c, base, cfg, check, w, h, b2)
            csp = [x for x in c.diag() if x.startswith("csp:")]
            check("annotate touch %dx%d: no CSP violation" % (w, h), not csp, str(csp[:3]))
            errs = [x for x in c.diag() if not x.startswith("csp:")] + console_errors(c)
            check("annotate touch %dx%d: no page error" % (w, h), not errs, str(errs[:3]))
        finally:
            c.close()
    return {}


def _touch_size(c, base, cfg, check, w, h, b2):
    if True:
        set_size(c, w, h, True)
        open_annotate(c, base, "?img=" + b2)
        name = "annotate touch %dx%d" % (w, h)
        layout(c, name, check)
        # draw with one finger
        n0 = len(chips(c))
        drag_touch(c, (30, 30), (110, 100))
        check("%s: one finger draws a box" % name, len(chips(c)) == n0 + 1, str(chips(c)))
        layout(c, name + " with a box selected", check)
        # handles are finger sized: the grab square (48 px) around each visible handle does not overlap another
        hs = c.ev("Array.from(document.querySelectorAll('#overlay g[data-sel=\"1\"] circle')).map(function(e){var r=e.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2,r.width]})")
        close = [(a, b) for i, a in enumerate(hs) for b in hs[i + 1:] if ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 < 47]
        check("%s: handles are visible and their 48 px grab squares do not overlap" % name, len(hs) in (4, 8) and not close, "%d handles, close pairs %d" % (len(hs), len(close)))
        # resize by the north-west handle, a small box handle sits OUTSIDE the corner
        nw = c.ev("(function(){var e=document.querySelector('#overlay g[data-sel=\"1\"] circle[data-handle=nw]');var r=e.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})()")
        before = c.ev("(function(){var r=document.querySelector('#overlay g[data-sel=\"1\"] rect');return [parseFloat(r.getAttribute('x')),parseFloat(r.getAttribute('y')),parseFloat(r.getAttribute('width')),parseFloat(r.getAttribute('height'))]})()")
        c.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": nw[0] + 6, "y": nw[1] + 5, "id": 1}])
        for k in range(1, 5):
            c.send("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": nw[0] + 6 - 6 * k, "y": nw[1] + 5 - 5 * k, "id": 1}])
        c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        time.sleep(0.2)
        after = c.ev("(function(){var r=document.querySelector('#overlay g[data-sel=\"1\"] rect');return [parseFloat(r.getAttribute('x')),parseFloat(r.getAttribute('y')),parseFloat(r.getAttribute('width')),parseFloat(r.getAttribute('height'))]})()")
        check("%s: dragging the corner handle with a finger makes the box bigger" % name, after[2] > before[2] + 8 and after[3] > before[3] + 8, "%s -> %s" % (before, after))
        # move: finger inside the box
        mx, my = after[0] + after[2] / 2, after[1] + after[3] / 2
        ox = c.ev("document.getElementById('stage').getBoundingClientRect().left"); oy = c.ev("document.getElementById('stage').getBoundingClientRect().top")
        c.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": ox + mx, "y": oy + my, "id": 1}])
        for k in range(1, 5):
            c.send("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": ox + mx + 12 * k, "y": oy + my + 8 * k, "id": 1}])
        c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        time.sleep(0.2)
        moved = c.ev("(function(){var r=document.querySelector('#overlay g[data-sel=\"1\"] rect');return [parseFloat(r.getAttribute('x')),parseFloat(r.getAttribute('y')),parseFloat(r.getAttribute('width')),parseFloat(r.getAttribute('height'))]})()")
        check("%s: a finger inside the box moves it" % name, moved[0] > after[0] + 30 and moved[1] > after[1] + 20 and abs(moved[2] - after[2]) < 1, "%s -> %s" % (after, moved))
        # pinch zoom of the photo: two fingers apart zoom in, together zoom out; boxes are not drawn or moved by it
        nb = len(chips(c))
        z0 = float(c.ev("document.getElementById('stage').getAttribute('data-zoom')"))
        pinch(c, 120, 300)
        z1 = float(c.ev("document.getElementById('stage').getAttribute('data-zoom')"))
        check("%s: pinching apart zooms the photo in" % name, z1 > z0 * 1.5, "%s -> %s" % (z0, z1))
        check("%s: a pinch draws or moves no box" % name, len(chips(c)) == nb)
        pinch(c, 300, 100)
        z2 = float(c.ev("document.getElementById('stage').getAttribute('data-zoom')"))
        check("%s: pinching together zooms out" % name, z2 < z1, "%s -> %s" % (z1, z2))
        # move the picture while zoomed: the Move button, then drag; the boxes stay put in the picture
        for _ in range(2):
            tap(c, btn("Zoom in"))
        rect0 = c.ev("(function(){var r=document.getElementById('pic').getBoundingClientRect();return [r.left,r.top]})()")
        tap(c, btn("Move the picture"))
        l, t, sw, sh = stage_rect(c)
        c.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": l + sw / 2, "y": t + sh / 2, "id": 1}])
        for k in range(1, 5):
            c.send("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": l + sw / 2 - 20 * k, "y": t + sh / 2 - 10 * k, "id": 1}])
        c.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        time.sleep(0.2)
        rect1 = c.ev("(function(){var r=document.getElementById('pic').getBoundingClientRect();return [r.left,r.top]})()")
        check("%s: in Move mode a finger drag moves the picture, and draws nothing" % name, rect1[0] < rect0[0] - 30 and len(chips(c)) == nb, "%s -> %s" % (rect0, rect1))
        tap(c, btn("Move the picture"))
        tap(c, btn("Show the whole picture"))
        check("%s: the whole picture button resets the zoom" % name, abs(float(c.ev("document.getElementById('stage').getAttribute('data-zoom')")) - 1) < 0.01)
        layout(c, name + " after zoom", check)
        # leave the image as it was: delete the box (two taps) so the next size starts clean
        c.ev("(function(){var b=document.getElementById('f-del'); if(b){b.click(); b.click()}})()")
        time.sleep(0.4)
        check("%s: Delete (two taps) removes the box you drew" % name, len(chips(c)) == 0, str(chips(c)))
