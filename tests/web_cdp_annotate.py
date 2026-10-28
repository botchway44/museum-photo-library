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


def intercept_puts(c, status, message, seconds=1.5, enable=True):
    """Answer every PUT /api/annotate/images/* with `status` for a short while (Chrome's Fetch domain); everything else passes through.
    status=None: let the PUTs through and only count them. Returns the number of PUTs seen."""
    import base64
    if enable:
        c.send("Fetch.enable", patterns=[{"urlPattern": "*/api/annotate/images/*", "requestStage": "Request"}])
    refused = 0
    t0 = time.time()
    while time.time() - t0 < seconds:
        c.pump(0.2)
        evs, c.events = c.events, []
        for e in evs:
            if e.get("method") != "Fetch.requestPaused":
                c.events.append(e)
                continue
            rid = e["params"]["requestId"]
            if e["params"]["request"]["method"] == "PUT" and status is None:
                refused += 1
                c.send("Fetch.continueRequest", requestId=rid)
            elif e["params"]["request"]["method"] == "PUT":
                body = json.dumps({"error": {"code": "invalid_input", "message": message}}).encode()
                c.send("Fetch.fulfillRequest", requestId=rid, responseCode=status, responseHeaders=[{"name": "Content-Type", "value": "application/json"}],
                       body=base64.b64encode(body).decode())
                refused += 1
            else:
                c.send("Fetch.continueRequest", requestId=rid)
    return refused


def stop_intercept(c):
    c.send("Fetch.disable")


def run(c, base, cfg, check):
    """cfg: r1=(user, pw), newpw, hostile (name text), blind (ids), plain (ids), M0/M1 model boxes of every image (original px). Returns a summary."""
    R1 = cfg["r1"]
    blind, plain = cfg["blind"], cfg["plain"]
    b0, b1 = blind[0], blind[1]
    p0, p1, p2 = plain[0], plain[1], plain[2]
    W.login_through(c, base, R1[0], R1[1], cfg["newpw"])
    c.wait("document.querySelector('#nav-links [data-key=annotate]')", 10, "navigation")
    check("review page: face labelling link visible in the navigation", c.ev("!!document.querySelector('#nav-links [data-key=annotate]')"))
    c.click("#nav-links [data-key=annotate]")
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
    check("xss: face list shows the name as text", cfg["hostile"] in c.ev("document.querySelector('#facelist li').textContent") and c.ev("document.querySelectorAll('#facelist img, #panel img:not(#cap-img), #facelist script').length") == 0)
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

    # ---------------------------------------------------------------- never lose work: flag, loud failure with Retry, bounded request rate
    goto(c, p2)
    check("flag: a finished image is not flagged", c.ev("document.getElementById('started').hidden") and "not marked done" not in c.ev("document.getElementById('progress').textContent"))
    c.ev("document.activeElement.blur()")
    c.key("o")                                                                      # re-open: boxes remain, decision gone
    saved(c)
    check("flag: boxes without done are flagged in the progress line, the list and the decision text",
          "with boxes not marked done" in c.ev("document.getElementById('progress').textContent") and not c.ev("document.getElementById('started').hidden")
          and p2[:10] in c.ev("document.getElementById('started-list').textContent") and "has boxes" in c.ev("document.getElementById('decision').textContent"),
          c.ev("document.getElementById('started').textContent"))
    set_select(c, "#filter", "started")
    check("flag: the 'Boxes, not marked done' filter lists it", c.ev("__annotate.current()") == p2)
    set_select(c, "#filter", "all")
    # a refused save is loud, Retry sends it again
    c.ev("document.activeElement.blur()")
    c.key("d")
    refused = intercept_puts(c, 422, "Refused for the test")
    check("failure: the server refusal reached the page", refused >= 1, str(refused))
    check("failure: indicator says Failed - retry", c.ev("document.getElementById('savebox').textContent").startswith("Failed - ") and c.ev("document.getElementById('savebox').className").endswith("failed"), c.ev("document.getElementById('savebox').textContent"))
    check("failure: loud red bar with the Retry button", not c.ev("document.getElementById('savefail').classList.contains('hidden')") and "NOT SAVED" in c.ev("document.getElementById('savefail-text').textContent"))
    check("failure: leaving the page is warned about", c.ev("(function(){var e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented})()"))
    stop_intercept(c)
    c.click("#b-retry")
    saved(c, 20)
    check("failure: Retry saved the image", record(c, p2, "assisted")["image_decision"] == "done")
    check("failure: bar hidden again and leaving is no longer blocked", c.ev("document.getElementById('savefail').classList.contains('hidden')") and not c.ev("(function(){var e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented})()"))
    # typing is debounced: 60 keystrokes in about a second must not become 60 requests (the server allows 240 writes a minute per user)
    select_face(c, 0)
    c.send("Fetch.enable", patterns=[{"urlPattern": "*/api/annotate/images/*", "requestStage": "Request"}])
    c.ev("(function(){var e=document.getElementById('f-name');e.focus();var i=0;window.__typed=0;var t=setInterval(function(){e.value='Typing Person '+i;e.dispatchEvent(new Event('input',{bubbles:true}));i++;window.__typed=i;if(i>=60)clearInterval(t)},20)})()")
    puts = intercept_puts(c, None, "", seconds=3, enable=False)
    stop_intercept(c)
    c.ev("document.activeElement.blur()")
    saved(c, 20)
    check("debounce: the typed name was saved", record(c, p2, "assisted")["faces"][0]["person_name"] == "Typing Person 59")
    check("debounce: 60 keystrokes in ~1.2 s caused at most 4 save requests (limit is 240 a minute)", 1 <= puts <= 4, str(puts))
    diag = [x for x in c.diag() if x.startswith("csp")]
    check("no CSP violations on the annotate page", diag == [], str(diag))
    c.ev("sessionStorage.removeItem('__diag')")
    return {"csp_violations": len(diag)}


def sug_state(c):
    """What the suggestion panel of the selected face shows: list of rows {text, img_ok}, and visibility."""
    c.wait("[].every.call(document.querySelectorAll('#sug-list img'), function(im){return im.complete})", 10, "reference crops loaded")
    return c.ev("""(function(){var rows=[].map.call(document.querySelectorAll('#sug-list .sugrow'),function(r){var im=r.querySelector('img');
        return {text:r.textContent,img:im?(im.complete&&im.naturalWidth>0):null,chosen:!!r.querySelector('button.chosen')}});
        return {hidden:document.getElementById('sug').hidden,rows:rows,answer:document.getElementById('sug-answer').textContent,text:document.getElementById('sug').textContent}})()""")


def cap_state(c):
    """What the 'Caption on the photo' panel of the selected face shows."""
    c.wait("(function(){var i=document.getElementById('cap-img');return document.getElementById('cap').hidden||(i.complete&&i.naturalWidth>0)})()", 10, "caption crop loaded")
    return c.ev("""(function(){var b=document.getElementById('cap'),i=document.getElementById('cap-img');
        return {hidden:b.hidden,kind:b.getAttribute('data-kind'),title:b.querySelector('.captitle').textContent,note:document.getElementById('cap-note').textContent,
        src:i.getAttribute('src'),loaded:i.complete&&i.naturalWidth>0,href:document.getElementById('cap-open').getAttribute('href'),text:b.textContent}})()""")


def select_face(c, i):
    c.click("#facelist li:nth-child(%d)" % (i + 1))
    c.wait("document.getElementById('panel').hidden===false", 5)


def run_suggest(c, base, cfg, check):
    """'Looks like' suggestions and the groups set, as the already signed-in first reviewer (call after run()). cfg: blind, plain, groups (ids),
    control_face (a face id whose first candidate is the deliberately weak one), hostile_name (the 3rd candidate of every face)."""
    blind, plain, groups = cfg["blind"], cfg["plain"], cfg["groups"]
    b1, p0, p1, p2 = blind[1], plain[0], plain[1], plain[2]
    g0, g1 = groups[0], groups[1]
    c.ev("window.__xss=undefined")

    # ---------------------------------------------------------------- locked blind image: no suggestions anywhere
    goto(c, b1)
    check("suggest: blind pass shows no suggestion panel and holds no names",
          c.ev("document.getElementById('sug').hidden") and c.ev("Object.keys(__annotate.suggestions()).length") == 0
          and "Quentin" not in c.ev("document.documentElement.innerHTML + JSON.stringify(__annotate.meta()) + JSON.stringify(__annotate.state())"))
    r = W.page_get(c, "/api/annotate/images/%s?mode=assisted" % b1)
    check("suggest: server refuses the assisted view of the locked blind image and sends no names", r["status"] == 403 and "Quentin" not in r["text"] and "uggest" not in r["text"], r["text"][:200])
    r = W.page_get(c, "/api/annotate/images/%s?mode=blind" % b1)
    check("suggest: blind mode response carries an empty suggestion map", r["status"] == 200 and r["json"]["image"]["suggestions"] == {})

    r = W.page_get(c, "/media/caption/%s_cap0" % blind[1])
    check("caption: the crop of a LOCKED blind image is refused by the media route (404) and the page shows none",
          r["status"] == 404 and c.ev("document.getElementById('cap').hidden") and "_cap0" not in c.ev("document.documentElement.innerHTML + JSON.stringify(__annotate.suggestions())"))
    goto(c, blind[0])   # unlocked by this reviewer earlier in the scenario
    select_face(c, 0)
    cs = cap_state(c)
    check("caption: after the unlock the caption crop of that blind image is shown, loaded, with its label", not cs["hidden"] and cs["loaded"] and cs["title"] == "Caption on the photo"
          and cs["src"] == "/media/caption/%s_cap0" % blind[0], json.dumps(cs)[:300])

    # ---------------------------------------------------------------- a control face: the panel looks like any other
    goto(c, p0)
    select_face(c, 0)
    st = sug_state(c)
    check("suggest: panel shown with three candidates, each with a loaded reference crop", not st["hidden"] and len(st["rows"]) == 3 and all(r["img"] for r in st["rows"]), json.dumps(st)[:300])
    check("suggest: first candidate of the control face is the weak one, shown like any other",
          st["rows"][0]["text"] == "Yes, Wanda Weakling" and "control" not in st["text"].lower() and "deliberate" not in st["text"].lower(), st["rows"][0]["text"])
    check("suggest: no digit-bearing score text (0.xx) in the panel", "0." not in st["text"] and "-0" not in st["text"])
    check("suggest: hostile candidate name is text (no markup, no script)", cfg["hostile_name"] in st["text"] and c.ev("document.querySelectorAll('#sug-list b, #sug-list script, #sug-list .sugname img').length") == 0 and c.ev("window.__xss") is None)
    page_json = c.ev("JSON.stringify(__annotate.suggestions())")
    check("suggest: browser holds neither control flag nor scores", "control" not in page_json and "score" not in page_json and '"s"' not in page_json and "-0.05" not in page_json, page_json[:200])
    c.click("#sug-list .sugrow:nth-child(1) button")
    check("suggest: one click on a candidate sets the name and the answer",
          c.ev("__annotate.state().images[%s].faces[0].person_name" % js(p0)) == "Wanda Weakling"
          and c.ev("__annotate.state().images[%s].faces[0].sg.accepted_key" % js(p0)) == "wanda weak"
          and c.ev("document.getElementById('f-name').value") == "Wanda Weakling")
    check("suggest: chosen button is marked and the answer is described", sug_state(c)["rows"][0]["chosen"] and "that is Wanda Weakling" in sug_state(c)["answer"])
    saved(c)
    rec = record(c, p0, "assisted")
    s0 = rec["faces"][0]["suggest"]
    check("suggest: answer stored on the server", s0 == {"action": "accepted", "accepted_key": "wanda weak", "accepted_source": "looks_like", "typed_name": ""} and rec["faces"][0]["person_name"] == "Wanda Weakling", json.dumps(rec)[:300])
    select_face(c, 1)
    c.click("#sug-not")
    saved(c)
    rec = record(c, p0, "assisted")
    check("suggest: Not them is stored as rejected_all", rec["faces"][1]["suggest"]["action"] == "rejected_all" and rec["faces"][1]["person_name"] == "")
    r = W.page_get(c, "/api/annotate/images/%s?mode=assisted" % p0)
    check("suggest: reviewer responses never contain control flag, score or band",
          not any(w in r["text"] for w in ("control", "top_score", "score_band", "-0.0517", '"s":')), r["text"][:200])

    # ---------------------------------------------------------------- filename / caption rows, typed answer, autocomplete
    goto(c, p2)
    select_face(c, 0)
    st = sug_state(c)
    check("suggest: 'From filename' row for a single clean lead", any("From filename: Fiona Filename" in r["text"] for r in st["rows"]), json.dumps(st["rows"])[:300])
    c.click("#sug-list .sug-file")
    check("suggest: filename suggestion confirmed with one click", c.ev("__annotate.state().images[%s].faces[0].sg.accepted_source" % js(p2)) == "filename"
          and c.ev("__annotate.state().images[%s].faces[0].person_name" % js(p2)) == "Fiona Filename")
    select_face(c, 1)
    st = sug_state(c)
    check("suggest: 'From caption' hook row shows the caption name", any("From caption: Cora Caption" in r["text"] for r in st["rows"]), json.dumps(st["rows"])[:300])
    cs = cap_state(c)
    check("caption: typed caption shows the crop (loaded, labelled 'Caption on the photo') and a machine-reading note",
          not cs["hidden"] and cs["loaded"] and cs["title"] == "Caption on the photo" and cs["kind"] == "typed" and "machine reading" in cs["note"]
          and cs["src"] == "/media/caption/%s_cap1" % p2 and cs["href"] == cs["src"], json.dumps(cs)[:300])
    cap_row = [r for r in st["rows"] if "From caption" in r["text"]][0]
    check("caption: the typed name is labelled as a machine reading next to its button, with the Yes button", "Machine reading of the typed caption" in cap_row["text"]
          and "Yes, that's them" in cap_row["text"])
    check("caption: Not them / Someone else / Skip are available for it as for the other suggestions", c.ev("['sug-not','sug-else','sug-skip'].every(function(i){return !document.getElementById(i).disabled})"))
    c.click("#sug-list .sug-caption")
    check("caption: one click on 'From caption' sets the name and the caption answer", c.ev("__annotate.state().images[%s].faces[1].sg.accepted_source" % js(p2)) == "caption"
          and c.ev("__annotate.state().images[%s].faces[1].person_name" % js(p2)) == "Cora Caption")
    saved(c)
    rec = record(c, p2, "assisted")
    check("caption: accepted caption answer stored on the server", rec["faces"][1]["suggest"] == {"action": "accepted", "accepted_key": "", "accepted_source": "caption", "typed_name": ""}, json.dumps(rec)[:300])
    select_face(c, 0)
    check("caption: a face without a caption shows no caption panel", cap_state(c)["hidden"])
    select_face(c, 1)
    # handwriting (p1 face 0): the crop for the reviewer to read, no machine text at all
    goto(c, p1)
    select_face(c, 0)
    cs, st1 = cap_state(c), sug_state(c)
    check("caption: handwritten caption shows the crop with a 'read it yourself' note", not cs["hidden"] and cs["loaded"] and cs["kind"] == "read" and "Read the caption yourself" in cs["note"], json.dumps(cs)[:300])
    check("caption: handwriting has NO text suggestion (no 'From caption' row, no caption name in the page)", not any("From caption" in r["text"] for r in st1["rows"])
          and "caption_name\":\"\"" in c.ev("JSON.stringify(__annotate.suggestions())") and "Cora" not in c.ev("document.getElementById('panel').textContent"))
    select_face(c, 1)
    cs = cap_state(c)
    check("caption: ambiguous link shows the crop with the neighbouring-face note and no name", not cs["hidden"] and cs["kind"] == "ambiguous" and "neighbouring face" in cs["note"]
          and not any("From caption" in r["text"] for r in sug_state(c)["rows"]), json.dumps(cs)[:300])
    select_face(c, 0)
    r = W.page_get(c, "/media/caption/%s_cap0" % p1)
    check("caption: the crop is a served JPEG for the signed-in reviewer", r["status"] == 200)
    goto(c, p2)
    select_face(c, 1)
    c.click("#sug-else")
    check("suggest: Someone else opens a name box with autocomplete from the leads", c.ev("!document.getElementById('sug-typed-row').hidden") and c.ev("document.getElementById('sug-typed').getAttribute('list')") == "names"
          and c.ev("document.querySelectorAll('#names option').length") > 0)
    c.type_into("#sug-typed", "Zed Typed")
    c.click("#sug-typed-ok")
    check("suggest: typed name becomes the answer and the face's name", c.ev("__annotate.state().images[%s].faces[1].sg.action" % js(p2)) == "typed"
          and c.ev("__annotate.state().images[%s].faces[1].person_name" % js(p2)) == "Zed Typed")
    saved(c)
    rec = record(c, p2, "assisted")
    check("suggest: filename answer and typed answer stored", [f["suggest"]["accepted_source"] for f in rec["faces"]] == ["filename", ""] and rec["faces"][1]["suggest"]["typed_name"] == "Zed Typed", json.dumps(rec)[:300])

    # ---------------------------------------------------------------- reload and undo
    open_annotate(c, base, "#img=" + p0)
    select_face(c, 0)
    st = sug_state(c)
    check("suggest: reload restores the answer and the chosen button", st["rows"][0]["chosen"] and "that is Wanda Weakling" in st["answer"], json.dumps(st)[:200])
    c.click("#sug-skip")
    check("suggest: Skip withdraws a name that came from a suggestion", c.ev("__annotate.state().images[%s].faces[0].sg.action" % js(p0)) == "skipped"
          and c.ev("__annotate.state().images[%s].faces[0].person_name" % js(p0)) == "")
    c.click("#b-undo")
    check("suggest: undo restores the previous answer and name", c.ev("__annotate.state().images[%s].faces[0].sg.action" % js(p0)) == "accepted"
          and c.ev("__annotate.state().images[%s].faces[0].person_name" % js(p0)) == "Wanda Weakling")
    saved(c)
    check("suggest: restored answer saved", record(c, p0, "assisted")["faces"][0]["suggest"]["action"] == "accepted")
    select_face(c, 0)    # undo cleared the selection
    c.ev("document.getElementById('f-name').focus()")
    c.type_into("#f-name", "Wanda W Edited")
    saved(c)
    check("suggest: editing the name field turns the answer into a typed one", record(c, p0, "assisted")["faces"][0]["suggest"] == {"action": "typed", "accepted_key": "", "accepted_source": "", "typed_name": "Wanda W Edited"})
    c.type_into("#f-name", "")
    saved(c)
    check("suggest: clearing the name withdraws the answer", record(c, p0, "assisted")["faces"][0]["suggest"] is None)
    c.click("#sug-list .sugrow:nth-child(1) button")   # leave the rubber-stamp answer in place for the admin checks
    saved(c)

    # ---------------------------------------------------------------- groups set: own list, own progress, same suggestions
    check("groups: the set switch offers both sets", c.ev("!document.getElementById('set-switch').hidden") and c.ev("document.getElementById('set-switch').options.length") == 2)
    set_select(c, "#set-switch", "groups")
    c.wait("window.__annotate && window.__annotate.ready() && __annotate.set()==='groups'", 15, "groups set")
    check("groups: list holds only the groups images, none is blind", c.ev("__annotate.entries().map(function(e){return e.id})") == groups and c.ev("__annotate.entries().every(function(e){return !e.blind})"))
    check("groups: own progress text and marker", c.ev("document.getElementById('progress').textContent").startswith("Groups set: Assisted 0/2")
          and "GROUPS SET" in c.ev("document.getElementById('info').textContent") and c.ev("__annotate.mode()") == "assisted")
    select_face(c, 0)
    st = sug_state(c)
    check("groups: suggestions shown for a groups image", not st["hidden"] and len(st["rows"]) == 3)
    c.click("#sug-list .sugrow:nth-child(2) button")
    c.ev("document.activeElement.blur()")
    c.key("1"); c.key("a"); c.key("2"); c.key("a"); c.key("d")
    saved(c)
    rec = record(c, g0, "assisted")
    check("groups: image done with an accepted suggestion", rec["image_decision"] == "done" and rec["faces"][0]["suggest"]["accepted_key"] == "rosa cand", json.dumps(rec)[:300])
    check("groups: progress counts the groups image", c.ev("document.getElementById('progress').textContent").startswith("Groups set: Assisted 1/2"))
    open_annotate(c, base, "#set=pilot")
    check("groups: pilot progress untouched by the groups image", c.ev("__annotate.set()") == "pilot" and "Assisted 2/4" in c.ev("document.getElementById('progress').textContent"), c.ev("document.getElementById('progress').textContent"))
    diag = [x for x in c.diag() if x.startswith("csp")]
    check("suggest: no CSP violations", diag == [], str(diag))
    check("suggest: no script from any name ran", c.ev("window.__xss") is None)
    return {"csp_violations": len(diag)}
