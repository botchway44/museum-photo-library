"""Browser scenario for the face-labelling page, driven over CDP with real mouse and key events (tests/web_cdp.py provides the driver).
Used by tests/test_web_annotate_e2e.py against the REAL review_server."""
import json
import time

import web_cdp as W

HOSTILE_EVIDENCE = '"><script>window.__xss=2</script>\nsecond line'


def js(v):
    return json.dumps(v)


def mouse(c, typ, x, y, buttons=0):
    c.send("Input.dispatchMouseEvent", type=typ, x=x, y=y, button="none" if typ == "mouseMoved" else "left", buttons=buttons, clickCount=0 if typ == "mouseMoved" else 1)


def screen_of(c, ox, oy):
    """viewport coordinates of the ORIGINAL-pixel point (ox, oy) of the current image."""
    v = c.ev("(function(){var r=document.getElementById('overlay').getBoundingClientRect(),vp=__annotate.view().vp;return [r.left,r.top,vp.s,vp.pan.x,vp.pan.y]})()")
    return v[0] + ox * v[2] + v[3], v[1] + oy * v[2] + v[4]


def draw(c, a, b):
    """drag a new box from original point a to original point b with the mouse."""
    x0, y0 = screen_of(c, *a)
    x1, y1 = screen_of(c, *b)
    mouse(c, "mouseMoved", x0, y0)
    mouse(c, "mousePressed", x0, y0, 1)
    for k in range(1, 6):
        mouse(c, "mouseMoved", x0 + (x1 - x0) * k / 5, y0 + (y1 - y0) * k / 5, 1)
    mouse(c, "mouseReleased", x1, y1)
    time.sleep(0.1)


def saved(c, timeout=10):
    c.wait("document.querySelector('#savebox') && document.querySelector('#savebox').textContent==='All answers saved' && __annotate.saveStatus().pending===0", timeout, "annotate saved indicator")


def open_annotate(c, base, hash_=""):
    c.goto("about:blank")  # a real page load (navigating from annotate.html to annotate.html#x would only change the hash)
    c.goto(base + "/annotate.html" + hash_)
    c.wait("window.__annotate && window.__annotate.ready()", 15, "annotate ready")


def record(c, iid, mode):
    r = W.page_get(c, "/api/annotate/images/%s?mode=%s" % (iid, mode))
    return r["json"]["record"] if r["status"] == 200 else r


def goto(c, iid):
    c.ev("__annotate.gotoId(%s)" % js(iid))
    c.wait("__annotate.current()===%s && __annotate.ready()" % js(iid), 10, "goto " + iid)


def set_select(c, sel, value):
    c.ev("(function(){var e=document.querySelector(%s);e.value=%s;e.dispatchEvent(new Event('change',{bubbles:true}));})()" % (js(sel), js(value)))


def run(c, base, cfg, check):
    """cfg: r1=(user, pw), newpw, hostile (name text), blind (ids), plain (ids), M0/M1 model boxes of every image (original px). Returns a summary."""
    R1 = cfg["r1"]
    blind, plain = cfg["blind"], cfg["plain"]
    b0, b1 = blind[0], blind[1]
    p0, p1, p2 = plain[0], plain[1], plain[2]
    W.login_through(c, base, R1[0], R1[1], cfg["newpw"])
    check("review page: face labelling link visible", c.ev("!document.getElementById('link-annotate').classList.contains('hidden')"))
    c.click("#link-annotate")
    c.wait("location.pathname.endsWith('annotate.html')", 10)
    c.wait("window.__annotate && window.__annotate.ready()", 15, "annotate ready")

    # ---------------------------------------------------------------- blind image first, clearly marked, no model boxes
    check("annotate: banner and policy line", "do not share" in c.ev("document.getElementById('banner').textContent") and "Tight box" in c.ev("document.getElementById('policy-text').textContent"))
    check("annotate: policy link goes to the policy page", c.ev("document.getElementById('policy-link').getAttribute('href')") == "/api/annotate/policy")
    check("annotate: blind images come first", [e["id"] for e in c.ev("__annotate.entries()")][:3] == blind, str(c.ev("__annotate.entries().map(function(e){return e.id})")))
    check("annotate: starts on the first blind image in blind mode", c.ev("__annotate.current()") == b0 and c.ev("__annotate.mode()") == "blind")
    check("annotate: mode bar says Blind: no model boxes", "Blind: no model boxes" in c.ev("document.getElementById('modebar').textContent") and c.ev("document.getElementById('modebar').className") == "blind")
    check("annotate: no model boxes in the page's data or overlay", c.ev("__annotate.meta().faces.length")== 0 and c.ev("document.querySelectorAll('#overlay g').length") == 0)
    page_text = c.ev("document.documentElement.innerHTML + JSON.stringify(__annotate.meta()) + JSON.stringify(__annotate.state('blind'))")
    check("annotate: model box numbers absent from the blind page", "203.75" not in page_text and b0 + "_0" not in page_text)
    check("annotate: server refuses the assisted view of a blind image", W.page_get(c, "/api/annotate/images/%s?mode=assisted" % b0)["status"] == 403)
    check("annotate: display image served to the signed-in user", c.ev("(async()=>{const r=await fetch('/media/display/%s',{credentials:'same-origin'});return r.status+' '+r.headers.get('content-type')})()" % b0, True) == "200 image/jpeg")
    check("annotate: image element loaded", c.ev("document.getElementById('pic').complete && document.getElementById('pic').naturalWidth>0"))

    # draw (real mouse), name, certainty, evidence
    draw(c, (45, 45), (120, 120))
    check("blind: box drawn with the mouse", c.ev("__annotate.state().images[%s].faces.length" % js(b0)) == 1 and c.ev("__annotate.state().images[%s].faces[0].source" % js(b0)) == "manual")
    check("blind: manual id pattern", c.ev("__annotate.state().images[%s].faces[0].face_id" % js(b0)) == b0 + "_m1")
    box = c.ev("(function(){var f=__annotate.state().images[%s].faces[0];return [f.x,f.y,f.w,f.h]})()" % js(b0))
    check("blind: box is in ORIGINAL pixels (near 45,45 .. 120,120)", abs(box[0] - 45) < 4 and abs(box[1] - 45) < 4 and abs(box[2] - 75) < 6 and abs(box[3] - 75) < 6, str(box))
    c.type_into("#f-name", cfg["hostile"])
    set_select(c, "#f-cert", "probable")
    c.type_into("#f-evid", HOSTILE_EVIDENCE)
    check("xss: hostile name/evidence did not execute", c.ev("window.__xss") is None)
    check("xss: face list shows the name as text", cfg["hostile"] in c.ev("document.querySelector('#facelist li').textContent") and c.ev("document.querySelectorAll('#facelist img, #panel img, #facelist script').length") == 0)
    # shortcuts are off while typing: k (skip) typed into the evidence box must not skip the image
    c.ev("document.getElementById('f-evid').focus()")
    c.key("k")
    check("keys: shortcut inactive while typing in a field", c.ev("__annotate.state().images[%s].decision" % js(b0)) == "")
    c.type_into("#f-evid", HOSTILE_EVIDENCE)
    c.key("Escape")
    c.ev("document.activeElement.blur()")
    c.key("d")
    check("blind: image done with d", c.ev("__annotate.state().images[%s].decision" % js(b0)) == "done")
    saved(c)
    rec = record(c, b0, "blind")
    check("blind: saved on the server verbatim", rec["image_decision"] == "done" and rec["faces"][0]["person_name"] == cfg["hostile"] and rec["faces"][0]["evidence"] == HOSTILE_EVIDENCE and rec["faces"][0]["certainty"] == "probable", json.dumps(rec)[:300])

    # ---------------------------------------------------------------- assisted unlock
    check("unlock: control offered after done", c.ev("!document.getElementById('unlock-area').hidden"))
    c.click("#b-unlock")
    check("unlock: asks for confirmation (blind pass freezes)", c.ev("!document.getElementById('unlock-confirm').hidden") and "frozen" in c.ev("document.getElementById('unlock-confirm').textContent"))
    c.click("#b-unlock-yes")
    c.wait("__annotate.mode()==='assisted' && __annotate.ready() && __annotate.meta().faces.length===2", 10, "assisted pass after unlock")
    check("assisted: mode bar", "Assisted: model boxes shown" in c.ev("document.getElementById('modebar').textContent"))
    check("assisted: two model boxes drawn", c.ev("document.querySelectorAll('#overlay g').length") == 2)
    fr = W.page_api(c, "PUT", "/api/annotate/images/" + b0, dict(mode="blind", base_updated_at=rec["updated_at"], image_decision="", skip_reason="", faces=[]))
    check("assisted: blind pass is frozen server side", fr["status"] == 409 and fr["json"]["error"]["code"] == "blind_frozen", fr["text"][:200])
    c.ev("document.activeElement.blur()")
    c.key("d")
    check("assisted: done is refused while model boxes are pending", (c.ev("(__annotate.state().images[%s]||{}).decision||''" % js(b0)) == "") and "pending" in c.ev("document.getElementById('pending').textContent"))
    c.key("1"); c.key("a")
    c.key("2"); c.key("r")
    check("assisted: accept / reject keys", c.ev("__annotate.state().images[%s].faces.map(function(f){return f.status}).join()" % js(b0)) == "accepted,rejected")
    draw(c, (250, 200), (300, 250))
    check("assisted: extra manual box", c.ev("__annotate.state().images[%s].faces.length" % js(b0)) == 3)
    c.ev("document.activeElement.blur()")
    c.key("d")
    saved(c)
    rec2 = record(c, b0, "assisted")
    check("assisted: saved separately from the blind pass", rec2["image_decision"] == "done" and [f["status"] for f in rec2["faces"]] == ["accepted", "rejected", "accepted"] and [f["edited"] for f in rec2["faces"]] == [0, 0, 1], json.dumps(rec2)[:300])
    check("blind: its own record unchanged", record(c, b0, "blind")["updated_at"] == rec["updated_at"])
    check("progress text", "Blind 1/3" in c.ev("document.getElementById('progress').textContent"), c.ev("document.getElementById('progress').textContent"))

    # ---------------------------------------------------------------- undo (client side, 50 steps) and a skip with a reason
    goto(c, p0)
    check("plain image opens in assisted mode", c.ev("__annotate.mode()") == "assisted" and "Assisted" in c.ev("document.getElementById('modebar').textContent"))
    c.ev("document.activeElement.blur()")
    c.key("k")
    check("skip: image marked skipped, reason still to pick", c.ev("__annotate.state().images[%s].decision" % js(p0)) == "skip")
    set_select(c, "#skip-reason", "hard")
    check("skip: reason chosen", c.ev("__annotate.state().images[%s].skip_reason" % js(p0)) == "hard")
    saved(c)
    r = record(c, p0, "assisted")
    check("skip: saved with reason", r["image_decision"] == "skip" and r["skip_reason"] == "hard")
    c.ev("document.activeElement.blur()")
    n_hist = c.ev("__annotate.history('assisted').stack.length")
    c.key("o")                       # re-open, then undo it with the button
    check("skip: re-open clears the decision", c.ev("__annotate.state().images[%s].decision" % js(p0)) == "")
    c.click("#b-undo")
    check("undo: skip restored", c.ev("__annotate.state().images[%s].decision" % js(p0)) == "skip" and c.ev("__annotate.history('assisted').stack.length") == n_hist)
    saved(c)
    check("undo: restored state saved", record(c, p0, "assisted")["image_decision"] == "skip")

    # ---------------------------------------------------------------- reload restore
    open_annotate(c, base, "#img=" + b0)
    check("reload: back on the same image, assisted pass restored", c.ev("__annotate.current()") == b0 and c.ev("__annotate.mode()") == "assisted")
    check("reload: decisions and box statuses restored from the server", c.ev("__annotate.state().images[%s].faces.map(function(f){return f.status}).join()" % js(b0)) == "accepted,rejected,accepted")
    check("reload: progress restored", "Blind 1/3" in c.ev("document.getElementById('progress').textContent") and c.ev("__annotate.entries().filter(function(e){return e.unlocked}).length") == 1)
    c.click("#b-pass")
    c.wait("__annotate.mode()==='blind' && __annotate.ready()", 10)
    check("reload: frozen blind pass viewable and read-only", cfg["hostile"] in c.ev("document.querySelector('#facelist li').textContent") and "read-only" in c.ev("document.getElementById('lock-note').textContent") and c.ev("document.getElementById('b-done').disabled"))
    c.ev("document.activeElement.blur()")
    c.key("d")
    check("reload: read-only pass ignores edits", c.ev("__annotate.saveStatus().pending") == 0)
    c.click("#b-pass")
    c.wait("__annotate.mode()==='assisted' && __annotate.ready()", 10)
    goto(c, p0)
    check("reload: skip with reason restored", c.ev("__annotate.state().images[%s].decision" % js(p0)) == "skip" and c.ev("document.getElementById('skip-reason').value") == "hard")

    # ---------------------------------------------------------------- conflict handling (a second device saves the same image)
    goto(c, p1)
    other = W.page_api(c, "PUT", "/api/annotate/images/" + p1, dict(mode="assisted", base_updated_at="", image_decision="skip", skip_reason="other", faces=[]))
    check("conflict: other device saved first", other["status"] == 200, other["text"][:200])
    c.ev("document.activeElement.blur()")
    c.key("k")                       # local: skipped without reason -> differs from the saved version
    c.wait("Object.keys(__annotate.conflicts()).length===1", 10, "conflict detected")
    c.wait("!document.getElementById('conflict').hidden", 5)
    check("conflict: panel shows the saved version and mine", "skip (other)" in c.ev("document.getElementById('conflict-theirs').textContent") and c.ev("document.getElementById('conflict-mine').textContent").startswith("skip"), c.ev("document.getElementById('conflict').textContent"))
    check("conflict: indicator says so", "saved elsewhere" in c.ev("document.getElementById('savebox').textContent"))
    c.click("#conflict-theirs-btn")
    check("conflict: saved version taken", c.ev("document.getElementById('conflict').hidden") and c.ev("__annotate.state().images[%s].skip_reason" % js(p1)) == "other")
    saved(c)
    # second round: the other device changes it again; this time keep mine
    cur = record(c, p1, "assisted")
    W.page_api(c, "PUT", "/api/annotate/images/" + p1, dict(mode="assisted", base_updated_at=cur["updated_at"], image_decision="skip", skip_reason="hard", faces=[]))
    set_select(c, "#skip-reason", "no-faces-visible")
    c.wait("Object.keys(__annotate.conflicts()).length===1", 10, "second conflict")
    check("conflict: edits blocked while undecided", c.ev("document.getElementById('b-done').disabled"))
    c.click("#conflict-mine-btn")
    saved(c)
    final = record(c, p1, "assisted")
    check("conflict: keep mine overwrote the other version", final["image_decision"] == "skip" and final["skip_reason"] == "no-faces-visible", json.dumps(final)[:200])
    check("conflict: no conflicts left", c.ev("Object.keys(__annotate.conflicts()).length") == 0)

    # ---------------------------------------------------------------- offline: saves wait, indicator says so, then catch up
    goto(c, p2)
    c.set_offline(True)
    c.ev("document.activeElement.blur()")
    c.key("1"); c.key("a")
    c.key("2"); c.key("a")
    c.key("d")
    c.wait("document.getElementById('savebox').className.indexOf('retrying')>=0 || document.getElementById('savebox').className.indexOf('failed')>=0", 10, "not-saved indicator")
    check("offline: indicator shows work is waiting", "Not saved" in c.ev("document.getElementById('savebox').textContent"), c.ev("document.getElementById('savebox').textContent"))
    c.set_offline(False)
    saved(c, 30)
    r = record(c, p2, "assisted")
    check("offline: work saved after the connection returned", r["image_decision"] == "done" and [f["status"] for f in r["faces"]] == ["accepted", "accepted"], json.dumps(r)[:200])
    diag = [x for x in c.diag() if x.startswith("csp")]
    check("no CSP violations on the annotate page", diag == [], str(diag))
    c.ev("sessionStorage.removeItem('__diag')")
    return {"csp_violations": len(diag)}
