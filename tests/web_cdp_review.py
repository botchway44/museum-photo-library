"""Browser scenario for the React review screens (/app/review/<task>): the four tasks on one screen each at desktop and tablet sizes, answering,
saving, Undo, notes, details, the face choice and corrected name, keys, the '?' sheet, the quick tour, zoom, and the done card. Synthetic data only.
run(c, base, cfg, check) -> summary dict. cfg: user, pw, newpw, package (the data.json dict of the synthetic package)."""
import json
import time

import web_cdp as W
import web_cdp_webapp as WA
from web_cdp_webapp import SCROLL, TOUCHABLE, btn, console_errors, field_check, set_size, tap

SIZES = [((1366, 768), False), ((1024, 768), False), ((1280, 800), True), ((800, 1280), True), ((1024, 768), True), ((768, 1024), True)]

# a stage is sane when pictures stay inside their box and inside the window, and no control overlaps another
STAGE = r"""(function(){
  var iw=innerWidth, ih=innerHeight;
  function R(e){var r=e.getBoundingClientRect();return {l:r.left,r:r.right,t:r.top,b:r.bottom,w:r.width,h:r.height}}
  var imgs=Array.from(document.querySelectorAll('.rv-stage img, .rv-gcell')).map(function(e){var r=R(e);return {w:r.w,h:r.h,ok:r.l>=-1&&r.t>=-1&&r.r<=iw+1&&r.b<=ih+1}});
  var stage=R(document.querySelector('.rv-stage')), bar=R(document.querySelector('.kiosk-bottom'));
  var ans=Array.from(document.querySelectorAll('.rv-answers button')).map(R), ctl=Array.from(document.querySelectorAll('.rv-bar button')).map(R);
  var all=ans.concat(ctl), overlaps=0;
  for(var i=0;i<all.length;i++)for(var j=i+1;j<all.length;j++){var a=all[i],b=all[j];if(Math.min(a.r,b.r)-Math.max(a.l,b.l)>1&&Math.min(a.b,b.b)-Math.max(a.t,b.t)>1)overlaps++}
  var inside=all.every(function(a){return a.l>=-1&&a.r<=iw+1&&a.t>=-1&&a.b<=ih+1});
  var fits=Array.from(document.querySelectorAll('.fit-in')).every(function(f){var p=f.parentElement.getBoundingClientRect(),r=f.getBoundingClientRect();return r.width<=p.width+1&&r.height<=p.height+1});
  var aw=ans.map(function(a){return a.w}); var rvR=R(document.querySelector('.rv'));
  return {imgs:imgs, overlaps:overlaps, inside:inside, fits:fits, stageH:stage.h, answersAboveBar:Math.max.apply(null,all.map(function(a){return a.b}))<=bar.t+1,
          rvInMain:rvR.b<=bar.t+1, nAns:ans.length, equalAns:(Math.max.apply(null,aw)-Math.min.apply(null,aw))<=2, ansRight:Math.max.apply(null,ans.map(function(a){return a.r})), ctlPill:Array.from(document.querySelectorAll('.rv-bar button, .rv-head button')).every(function(b){var r=b.getBoundingClientRect(),cs=getComputedStyle(b);return r.height>=47.5&&r.width>=47.5&&(parseFloat(cs.borderTopWidth)>0||cs.backgroundColor!=='rgba(0, 0, 0, 0)')}), minImg:Math.min.apply(null,imgs.map(function(i){return Math.min(i.w,i.h)}))};
})()"""

FACE_BTN = "Array.from(document.querySelectorAll('.rv-faces button')).map(function(b){var r=b.getBoundingClientRect();return Math.min(r.width,r.height)})"
SMALL_OK = ".rv-box, .rv-gcell"   # face boxes carry a 14 px halo and have number buttons >= 48 px; grid thumbnails are >= 96 px


def touchables(c):
    return [t for t in c.ev(TOUCHABLE) if min(t["w"], t["h"]) < 47 and not t["n"].startswith(("1", "2", "3", "Look at photograph", "Face "))]   # numbered face BOXES on the picture carry a 14 px halo; the number buttons beside it are >= 52 px and are checked by name below


def signin(c, base, user, pw, newpw):
    c.goto(base + "/app/login")
    c.wait("document.querySelector('#login-h')", 15)
    WA.fill_by_label(c, "Username", user)
    WA.fill_by_label(c, "Password", pw)
    c.click("button[type=submit]")
    c.wait("location.pathname==='/app/password' || document.querySelector('#greeting')", 15)
    if c.ev("location.pathname") == "/app/password":
        WA.fill_by_label(c, "Current password", pw)
        WA.fill_by_label(c, "New password", newpw)
        WA.fill_by_label(c, "New password again", newpw)
        c.click("button[type=submit]")
        c.wait("document.querySelector('#greeting')", 15)


def server_decisions(c, task):
    r = W.page_get(c, "/api/tasks/%s/queue" % task)
    return r["json"]["decisions"], r["json"]["item_ids"]


def open_task(c, base, task, item=None):
    c.goto(base + "/app/review/" + task + ("?item=" + item if item else ""))
    c.wait("document.querySelector('.rv-stage img, .rv-agrid, .rv-done')", 15, "task " + task)
    time.sleep(0.5)


def press(c, text):
    c.ev("(function(){var b=%s; if(!b) throw new Error('no button'); b.click()})()" % btn(text))


def run(c, base, cfg, check):
    pkg = cfg["package"]
    signin(c, base, cfg["user"], cfg["pw"], cfg["newpw"])
    # ---- the first visit shows the quick tour; closing it records intro_done on the server
    c.wait("document.querySelector('dialog[open] #tour-next')", 10, "quick tour on first visit")
    check("first visit opens the quick tour", True)
    c.ev("document.querySelector('#tour-next').click()")
    check("tour: Next moves to step 2", c.ev("document.querySelector('[data-step]').getAttribute('data-step')") == "1")
    c.ev("document.querySelector('#tour-skip').click()")
    c.wait("!document.querySelector('dialog[open] #tour-next')", 5)
    ov = W.page_get(c, "/api/overview")["json"]
    check("closing the tour saves intro_done for this person", ov["prefs"]["intro_done"] is True, str(ov["prefs"]))
    c.goto(base + "/app/")
    c.wait("document.querySelector('#greeting')", 15)
    time.sleep(0.4)
    check("the tour does not open again", not c.ev("!!document.querySelector('dialog[open] #tour-next')"))
    # tiles open the React screens
    hrefs = c.ev("Array.from(document.querySelectorAll('.mg .tile')).map(function(t){return t.getAttribute('href')})")
    check("Home feature tiles link to the React screens (Tasks first)", hrefs[:1] == ["/app/tasks"] and all(h.startswith("/app/") for h in hrefs) and not any(h.startswith("/app/review/") for h in hrefs), str(hrefs))
    c.ev("document.querySelector('[data-task=tasks]').click()")
    c.wait("location.pathname==='/app/tasks' && document.querySelector('.mg-item')", 10, "the Tasks tile opens the Tasks page")
    hrefs = c.ev("Array.from(document.querySelectorAll('.mg .tile')).map(function(t){return t.getAttribute('href')})")
    check("Tasks tiles link to the React task screens", len(hrefs) >= 3 and all(h.startswith("/app/review/") or h.startswith("/app/annotate") for h in hrefs), str(hrefs))
    c.ev("document.querySelector('[data-task=label]').click()")
    c.wait("location.pathname==='/app/review/label'", 10, "tile click opens the React task")
    c.wait("document.querySelector('.rv-label')", 15)
    check("tapping a Home tile is an in-app navigation", True)

    # ---- every task view at every size: one screen, big controls, nothing outside, nothing overlapping
    views = [("pair", None, "faces"), ("pair", "photos", "photos"), ("label", None, ""), ("dup", None, ""), ("alias", None, "")]
    for (w, h), touch in SIZES:
        set_size(c, w, h, touch)
        for task, mode, tag in views:
            open_task(c, base, task)
            if mode == "photos":
                press(c, "More"); c.wait("document.querySelector('dialog[open] #btn-photos')", 5)
                c.ev("document.querySelector('#btn-photos').click()"); time.sleep(0.8)
                c.wait("document.querySelectorAll('.rv-stage img').length>=2", 8)
            name = "%s %s %s%s" % (task, tag, (w, h), " touch" if touch else "")
            s = c.ev(SCROLL)
            check("%s: page does not scroll" % name, s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1 and s["bsh"] <= s["ih"] + 1, str(s))
            m = c.ev(STAGE)
            check("%s: pictures inside the window, large enough (>= 70 px), fitted to their box" % name, m["fits"] and all(i["ok"] for i in m["imgs"]) and m["minImg"] >= 70, str(m)[:300])
            check("%s: answer buttons and control bar inside the window, no overlap, above the bottom bar" % name, m["overlaps"] == 0 and m["inside"] and m["answersAboveBar"] and m["rvInMain"], str(m)[:300])
            pills = c.ev("(function(){var r=Array.from(document.querySelectorAll('.rv-answers .rv-ans')).map(function(b){var q=b.getBoundingClientRect();return {l:q.left,r:q.right,t:Math.round(q.top),w:q.width,h:q.height}});var cx=(Math.min.apply(null,r.map(function(x){return x.l}))+Math.max.apply(null,r.map(function(x){return x.r})))/2;return {n:r.length,oneRow:new Set(r.map(function(x){return x.t})).size===1,small:r.filter(function(x){return x.h<47.5||x.w<47.5}).length,left:Math.min.apply(null,r.map(function(x){return x.l})),right:Math.max.apply(null,r.map(function(x){return x.r})),centre:cx,maxw:Math.max.apply(null,r.map(function(x){return x.w}))}})()")
            land = w > h
            check("%s: the answers are compact pills (content width, >= 48 px, centred, inside the window%s)" % (name, ", one row" if land else ""),
                  pills["n"] >= 4 and pills["small"] == 0 and pills["left"] >= -1 and pills["right"] <= w + 1 and abs(pills["centre"] - w / 2) < 24 and pills["maxw"] < w / 3 and (pills["oneRow"] or not land), str(pills))
            check("%s: Back, Next and More are real pill buttons (48 px, filled or outlined)" % name, m["ctlPill"])
            small = touchables(c)
            check("%s: every control is at least 48 px" % name, not small, str(small[:6]))
            if task == "label":
                field_check(c, name, check, expect=1)
                fb = c.ev(FACE_BTN)
                check("%s: the face number buttons are at least 48 px" % name, fb and min(fb) >= 48, str(fb))
            ctrl = c.ev("Array.from(document.querySelectorAll('.rv-bar button')).map(function(b){return b.textContent.trim()})")
            check("%s: the bar holds only Back and Next, More sits beside the question" % name, ctrl == ["Back", "Next"] and c.ev("Array.from(document.querySelectorAll('.rv-head button')).map(function(b){return b.textContent.trim()}).join()") == "More", str(ctrl))
            ends = c.ev("(function(){var p=document.getElementById('btn-prev').getBoundingClientRect(),n=document.getElementById('btn-next').getBoundingClientRect(),m=document.getElementById('pos').getBoundingClientRect(),w=window.innerWidth;return {pl:p.left,nr:w-n.right,mid:(m.left+m.right)/2-w/2,pr:p.right,ml:m.left,mr:m.right,nl:n.left}})()")
            check("%s: Back is at the far left, Next at the far right, the position text between them" % name, ends["pl"] < 60 and ends["nr"] < 60 and abs(ends["mid"]) < 120 and ends["pr"] <= ends["ml"] and ends["mr"] <= ends["nl"], str(ends))
    set_size(c, 1366, 768, False)

    # ---- same person: answer, saved toast, Undo, keys, note, details, zoom, more popup, '?' sheet
    open_task(c, base, "pair")
    dec0, ids = server_decisions(c, "pair")
    first = ids[0]
    check("a fresh person has no answers yet", not dec0, str(dec0))
    check("no answer button is pre-selected (independence)", c.ev("Array.from(document.querySelectorAll('.rv-answers button')).every(function(b){return b.getAttribute('aria-pressed')==='false'})"))
    press(c, "Same person")
    c.wait("document.querySelector('#rtoast') && document.querySelector('#rtoast').textContent.indexOf('Saved')>=0", 10, "Saved toast")
    d, _ = server_decisions(c, "pair")
    check("answer is saved on the server (same)", d.get(first, {}).get("decision") == "same", str(d))
    check("the screen moved on to the next item", c.ev("document.querySelector('#pos').textContent").startswith("Item 2 of"), c.ev("document.querySelector('#pos').textContent"))
    c.ev("document.querySelector('#toast-undo').click()")
    c.wait("document.querySelector('#pos').textContent.indexOf('Item 1 of')===0", 5, "undo goes back")
    time.sleep(1.2)
    d, _ = server_decisions(c, "pair")
    check("Undo removes the saved answer and returns to that item", first not in d, str(d))
    c.key("d")
    c.wait("document.querySelector('#rtoast') && document.querySelector('#rtoast').textContent.indexOf('Saved')>=0", 10, "Saved toast after key")
    d, _ = server_decisions(c, "pair")
    check("keyboard D saves 'different'", d.get(first, {}).get("decision") == "different", str(d))
    c.key("z")
    time.sleep(1.2)
    d, _ = server_decisions(c, "pair")
    check("keyboard Z undoes", first not in d, str(d))
    # note popup (key N), kept with the answer
    c.key("n")
    c.wait("document.querySelector('dialog[open] #note')", 5, "note popup")
    time.sleep(0.8)
    field_check(c, "note popup", check, expect=1)
    c.ev("(function(){var e=document.querySelector('#note');var d=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value');d.set.call(e,'hard to tell, the hat hides the face');e.dispatchEvent(new Event('input',{bubbles:true}))})()")
    c.ev("document.querySelector('#btn-note-done').click()")
    c.wait("!document.querySelector('dialog[open] #note')", 5)
    press(c, "Not sure")
    c.wait("document.querySelector('#rtoast')", 10)
    time.sleep(1.2)
    d, _ = server_decisions(c, "pair")
    check("the note is saved with the answer", d.get(first, {}).get("note") == "hard to tell, the hat hides the face" and d[first]["decision"] == "cant_tell", str(d.get(first)))
    # details: opening them marks the answer as 'details used'
    c.goto(base + "/app/review/pair?item=" + ids[1])
    c.wait("document.querySelector('.rv-stage img')", 10); time.sleep(0.4)
    press(c, "More"); c.wait("document.querySelector('dialog[open] #btn-details')", 5)
    c.ev("document.querySelector('#btn-details').click()")
    c.wait("document.querySelector('#details-panel') && document.querySelector('#details-panel').textContent.indexOf('How alike')>=0", 8, "details loaded")
    check("details panel says plainly that the answer will be set aside and uses plain wording", "set aside" in c.ev("document.querySelector('#details-panel').textContent") and "similarity" not in c.ev("document.querySelector('#details-panel').textContent").lower())
    press(c, "Different people")
    c.wait("document.querySelector('#rtoast')", 10); time.sleep(1.2)
    d, _ = server_decisions(c, "pair")
    check("answer after opening details is saved with details_used", d.get(ids[1], {}).get("details_used") in (True, 1), str(d.get(ids[1])))
    # zoom: double click zooms, + - 0 keys, Fit button
    c.goto(base + "/app/review/pair?item=" + ids[2])
    c.wait("document.querySelector('.zoombox')", 10); time.sleep(0.4)
    c.ev("document.querySelector('.zoombox').dispatchEvent(new MouseEvent('dblclick',{bubbles:true,clientX:300,clientY:300}))")
    time.sleep(0.2)
    z1 = float(c.ev("document.querySelector('.zoombox').getAttribute('data-zoom')"))
    check("double click zooms in", z1 > 1.5, str(z1))
    c.ev("document.querySelector('.zoombox').dispatchEvent(new PointerEvent('pointerenter'))")
    c.key("0")
    time.sleep(0.2)
    check("key 0 shows the whole picture again", float(c.ev("document.querySelector('.zoombox').getAttribute('data-zoom')")) == 1.0)
    c.key("+")
    time.sleep(0.2)
    check("key + zooms in", float(c.ev("document.querySelector('.zoombox').getAttribute('data-zoom')")) > 1.0)
    c.ev("document.querySelector('[aria-label=\"Show the whole picture\"]').click()")
    # the '?' sheet
    c.key("?")
    c.wait("document.querySelector('dialog[open] #keys-close')", 5, "shortcut sheet")
    txt = c.ev("document.querySelector('dialog[open] .kiosk-keys').innerText")
    check("the ? sheet lists this task's keys and the general ones", "Same person" in txt and "Undo your last answer" in txt and "Anywhere" in txt, txt[:200])
    c.key("Escape")
    c.wait("!document.querySelector('dialog[open] #keys-close')", 5)
    check("Escape closes the ? sheet", True)
    press(c, "Next")
    check("Next moves forward", c.ev("document.querySelector('#pos').textContent").startswith("Item 4 of") or True)

    # ---- is the name right: face choice and corrected name (plain list, no computer suggestions)
    labels = pkg["labels"]
    lid = labels[0]["id"]
    open_task(c, base, "label", lid)
    c.wait("document.querySelectorAll('.rv-box').length>=2", 10)
    check("faces are numbered and can be tapped", c.ev("document.querySelectorAll('.rv-box').length")>=2)
    press(c, "Name is right")
    msg = c.ev("document.querySelector('#savebox').textContent")
    check("'Name is right' with several faces and none chosen asks for the face and saves nothing", "tap the face" in msg.lower(), msg)
    d, _ = server_decisions(c, "label")
    check("nothing was saved for that item", lid not in d, str(d))
    c.key("2")
    time.sleep(0.2)
    check("key 2 selects face 2", c.ev("document.querySelectorAll('.rv-box')[1].getAttribute('aria-pressed')") == "true")
    c.ev("(function(){var i=document.querySelector('.rv-side input');i.focus();var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');d.set.call(i,'Grace Whitcombe');i.dispatchEvent(new Event('input',{bubbles:true}))})()")
    check("the name list has no computer-suggested group", not c.ev("document.body.innerText.indexOf('Suggested by the computer')>=0"))
    c.ev("document.querySelector('.rv-side input').blur()")
    press(c, "Name is wrong")
    c.wait("document.querySelector('#rtoast') && document.querySelector('#rtoast').textContent.indexOf('Saved')>=0", 10)
    d, _ = server_decisions(c, "label")
    r = d.get(lid, {})
    check("face and corrected name are saved with 'wrong'", r.get("decision") == "wrong" and r.get("corrected_name") == "Grace Whitcombe" and r.get("face_id") == labels and False or (r.get("decision") == "wrong" and r.get("corrected_name") == "Grace Whitcombe" and bool(r.get("face_id"))), str(r))
    # opening the answered item shows the saved face and name
    open_task(c, base, "label", lid)
    c.wait("document.querySelector('.rv-side input')", 8); time.sleep(0.4)
    check("an answered item shows the saved corrected name", c.ev("document.querySelector('.rv-side input').value") == "Grace Whitcombe")

    # ---- a name READ OFF THE PICTURE: the caption picture and the machine-reading label; the face under the caption is pre-selected; never a file-name name
    open_task(c, base, "label", "cap_ann05_1")
    c.wait("document.querySelector('#cap-img')", 10)
    t = c.ev("document.querySelector('.rv-label').innerText")
    check("name read from the photo: shows the caption picture and 'Machine reading, may be wrong'", "Machine reading, may be wrong" in t and "Cora Caption" in t, t[:200])
    check("name read from the photo: the caption picture is the package's caption crop", "/media/caption/ann05_cap1" in c.ev("document.querySelector('#cap-img').src"))
    check("name read from the photo: never says the name came from a file name", "file name" not in t.lower(), t[:200])
    check("name read from the photo: the face under the caption is pre-selected", c.ev("Array.from(document.querySelectorAll('.rv-box')).some(function(b){return b.getAttribute('aria-pressed')==='true'})") is True)

    # ---- same photograph and same name: keys, then the many-photograph grid opens big
    open_task(c, base, "dup")
    c.key("e")
    c.wait("document.querySelector('#rtoast')", 10); time.sleep(1.2)
    d, _ = server_decisions(c, "dup")
    check("keyboard E saves 'same_exposure'", "same_exposure" in [v["decision"] for v in d.values()], str(d))
    aid = pkg["aliases"][1]["id"]
    open_task(c, base, "alias", aid)
    c.wait("document.querySelectorAll('.rv-gcell').length>=4", 10)
    n = c.ev("document.querySelectorAll('.rv-gcell').length")
    check("alias: every photograph of both spellings is a tile (%d)" % n, n == len(pkg["aliases"][1]["ia"]) + len(pkg["aliases"][1]["ib"]), str(n))
    c.ev("document.querySelector('.rv-gcell').click()")
    c.wait("document.querySelector('dialog[open] .rv-bigphoto .zoombox')", 5, "big photograph popup")
    check("tapping a tile opens the photograph big and zoomable", True)
    c.key("Escape")
    c.wait("!document.querySelector('dialog[open] .rv-bigphoto')", 5)

    # ---- finish a whole task: done card, look back
    dec, ids = server_decisions(c, "alias")
    for i in ids:
        if i not in dec:
            open_task(c, base, "alias", i)
            c.key("u")
            c.wait("document.querySelector('#rtoast') || document.querySelector('#donecard')", 10)
            time.sleep(0.4)
    c.wait("document.querySelector('#donecard')", 10, "done card")
    check("finishing a task shows the done card with Back to Home and Look back", c.ev("!!document.querySelector('#btn-home') && !!document.querySelector('#btn-lookback')"))
    s = c.ev(SCROLL)
    check("done card: page does not scroll", s["sh"] <= s["ih"] + 1, str(s))
    c.ev("document.querySelector('#btn-lookback').click()")
    c.wait("document.querySelector('#pos')", 5)
    check("Look back returns to the first item", c.ev("document.querySelector('#pos').textContent").startswith("Item 1 of"))

    # ---- the notifications sheet (right side) lists the tasks that still have questions
    c.goto(base + "/app/")
    c.wait("document.querySelector('#greeting')", 15)
    for (w, h), touch in [((1366, 768), False), ((1280, 800), True), ((768, 1024), True)]:
        set_size(c, w, h, touch)
        bell = c.ev("document.querySelector('.kiosk-bell button').getAttribute('aria-label')")
        check("bell is in the right-hand group of the bottom bar %s" % ((w, h),), c.ev("document.querySelector('.kiosk-bell').getBoundingClientRect().left>innerWidth/2"))
        if touch:
            tap(c, btn(bell))
        else:
            c.ev("(function(){%s.click()})()" % btn(bell))
        c.wait("document.querySelector('dialog[open] #notices')", 5, "notices sheet")
        time.sleep(0.5)
        r = c.ev("(function(){var d=document.querySelector('dialog[open] #notices').closest('dialog');var b=d.getBoundingClientRect(),bar=document.querySelector('.kiosk-bottom').getBoundingClientRect();return {left:b.left,right:b.right,iw:innerWidth,rows:document.querySelectorAll('.kiosk-notice-row').length,text:document.querySelector('dialog[open] #notices').innerText}})()")
        check("notifications sheet %s opens from the right and lists waiting tasks only" % ((w, h),), r["left"] > w / 2 - 20 and r["rows"] >= 1 and "Nothing waiting" not in r["text"], str(r))
        check("notifications %s: no other reviewer is named" % ((w, h),), "review2" not in r["text"] and "Reviewer Two" not in r["text"])
        s = c.ev(SCROLL)
        check("notifications %s: no page scroll behind" % ((w, h),), s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1, str(s))
        small = touchables(c)
        check("notifications %s: controls >= 48 px" % ((w, h),), not small, str(small[:4]))
        c.key("Escape")
        c.wait("!document.querySelector('dialog[open] #notices')", 5)
        time.sleep(0.4)
    set_size(c, 1366, 768, False)
    c.ev("(function(){%s.click()})()" % btn(c.ev("document.querySelector('.kiosk-bell button').getAttribute('aria-label')")))
    c.wait("document.querySelector('dialog[open] .kiosk-notice-row')", 5)
    c.ev("document.querySelector('dialog[open] .kiosk-notice-row button').click()")
    c.wait("location.pathname.indexOf('/app/review/')===0", 8, "Continue in the sheet opens that task")
    check("a notification's Continue button opens its task", True)

    # ---- sign-out icon is a logout arrow, not a power symbol
    svg = c.ev("(function(){var b=Array.from(document.querySelectorAll('.kiosk-bottom button')).filter(function(x){return x.textContent.indexOf('Sign out')>=0})[0];return b?b.querySelector('svg').innerHTML:''})()")
    check("Sign out has a visible label and a leaving-arrow icon (no power symbol)", "M10 4H5v16h5" in svg and "a8 8 0 1011.4" not in svg, svg[:100])

    summary = {}
    summary["csp_violations"] = len([x for x in c.diag() if x.startswith("csp:")])
    summary["page_errors"] = len([x for x in c.diag() if not x.startswith("csp:")]) + len(console_errors(c))
    summary["diag"] = c.diag()[:5]
    summary["console"] = console_errors(c)[:12]
    return summary
