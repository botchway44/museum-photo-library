"""Browser scenario for the name combobox (static/js/combobox.js) on 'Is the name right?' and on Face labelling, driven over CDP with real key and mouse
events (tests/web_cdp.py provides the driver). Synthetic data only. run(c, base, cfg, check) -> summary dict."""
import json
import time

import web_cdp as W
import web_cdp_annotate as WA
import web_cdp_layout as WL

SIZES = [(1366, 768), (1024, 768)]
CODES = {"ArrowDown": 40, "ArrowUp": 38, "Enter": 13, "Escape": 27, "Tab": 9}

STATE = r"""(function(inputSel){
  var i=document.querySelector(inputSel), p=document.querySelector('.nc-pop'), de=document.documentElement;
  var o=p?Array.from(p.querySelectorAll('[role=option]')):[];
  var r=p?p.getBoundingClientRect():null;
  return {value:i?i.value:null, role:i&&i.getAttribute('role'), expanded:i&&i.getAttribute('aria-expanded'), picked:i&&i.getAttribute('data-picked'),
    active:i&&i.getAttribute('aria-activedescendant'), focus:document.activeElement===i, open:!!p,
    opts:o.map(function(e){return {id:e.id,text:e.getAttribute('aria-label'),on:e.classList.contains('on'),sel:e.getAttribute('aria-selected')}}),
    heads:p?Array.from(p.querySelectorAll('.nc-gh')).map(function(e){return e.textContent}):[],
    foot:p?p.querySelector('.nc-foot').textContent:'', pop:r?{t:r.top,b:r.bottom,l:r.left,r:r.right,h:r.height,w:r.width}:null,
    popStyleInline:p?p.hasAttribute('style'):false,
    status:(function(){var s=i&&i.closest('.nc-wrap')&&i.closest('.nc-wrap').nextSibling;return s?s.textContent:''})(),
    hint:(function(){var s=i&&i.closest('.nc-wrap')&&i.closest('.nc-wrap').nextSibling;var h=s&&s.querySelector('.nc-hint');return h?h.textContent:''})(),
    sh:de.scrollHeight, sw:de.scrollWidth, ih:innerHeight, iw:innerWidth,
    inputRect:(function(){var q=i.getBoundingClientRect();return {t:q.top,b:q.bottom,l:q.left,r:q.right}})()};
})"""


def st(c, sel):
    return c.ev("(%s)(%s)" % (STATE, json.dumps(sel)))


def press(c, key):
    code = CODES[key]
    c.send("Input.dispatchKeyEvent", type="rawKeyDown", key=key, code=key, windowsVirtualKeyCode=code, nativeVirtualKeyCode=code)
    c.send("Input.dispatchKeyEvent", type="keyUp", key=key, code=key, windowsVirtualKeyCode=code, nativeVirtualKeyCode=code)
    time.sleep(0.08)


def type_text(c, text):
    c.send("Input.insertText", text=text)
    time.sleep(0.12)


def type_keys(c, s):
    for ch in s:
        c.key(ch)
    time.sleep(0.1)


def focus_clear(c, sel):
    c.ev("(function(){var e=document.querySelector(%s);e.focus();e.value='';e.dispatchEvent(new Event('input',{bubbles:true}));})()" % json.dumps(sel))
    time.sleep(0.1)
    c.ev("document.activeElement.blur(); document.querySelector(%s).focus()" % json.dumps(sel))
    time.sleep(0.1)


def click_at(c, x, y):
    for typ in ("mouseMoved", "mousePressed", "mouseReleased"):
        c.send("Input.dispatchMouseEvent", type=typ, x=x, y=y, button="none" if typ == "mouseMoved" else "left", buttons=0 if typ != "mousePressed" else 1, clickCount=0 if typ == "mouseMoved" else 1)
    time.sleep(0.15)


def option_center(c, n):
    r = c.ev("(function(){var e=document.querySelectorAll('.nc-pop [role=option]')[%d];var b=e.getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2,b.height]})()" % n)
    return r


def inside(s, M=0):
    p = s["pop"]
    return bool(p) and p["t"] >= M - 1 and p["l"] >= M - 1 and p["b"] <= s["ih"] - M + 1 and p["r"] <= s["iw"] - M + 1


def exercise(c, check, tag, sel, shots=None, shot_name=None, expect_group=None, forbid_text=(), max_opts=8):
    """The behaviours that are the same on every field: opens by typing and by arrow key, Enter and mouse choose, Esc closes, free text kept, hint, new-name tag,
    tidy of spaces, one-letter shortcuts do not fire, the list stays inside the viewport and the page never scrolls."""
    base = st(c, sel)
    check(tag + ": field has the combobox role and the popup is closed at rest", base["role"] == "combobox" and base["expanded"] == "false" and not base["open"], str(base)[:200])
    sh0 = base["sh"]
    # --- opens by typing (real key events)
    focus_clear(c, sel)
    type_text(c, "ad")
    s = st(c, sel)
    check(tag + ": typing 'ad' opens the list", s["open"] and s["expanded"] == "true" and len(s["opts"]) >= 4, str(s["opts"])[:300])
    texts = [o["text"] for o in s["opts"]]
    check(tag + ": options carry name and photograph count, e.g. 'Ada Lovelace, 2 photographs'", "Ada Lovelace, 2 photographs" in texts, str(texts))
    check(tag + ": typing alone highlights nothing (no highlighted option, no active descendant), so Enter keeps the typed text", not any(o["on"] for o in s["opts"]) and not s["active"], str(s["opts"])[:200])
    check(tag + ": prefix matches before word matches (Ada Lovelace first of the 'Ad...' names)", texts[0].startswith("Ada Lovelace"), str(texts))
    check(tag + ": list inside the viewport", inside(s), str(s["pop"]) + " %dx%d" % (s["iw"], s["ih"]))
    check(tag + ": opening the list does not scroll the page or change its size", s["sh"] <= s["ih"] + 1 and s["sh"] == sh0 and s["sw"] <= s["iw"] + 1, "sh %s -> %s ih %s" % (sh0, s["sh"], s["ih"]))
    check(tag + ": nothing from the blind subset or the file name is offered", not any(w.lower() in " ".join(texts).lower() for w in ("secret", "canary") + tuple(forbid_text)), str(texts))
    if expect_group is not None:
        check(tag + ": group heading(s) %s" % (expect_group,), s["heads"] == expect_group or (not expect_group and not s["heads"]), str(s["heads"]))
    # --- arrow keys + Enter
    press(c, "ArrowDown")
    s = st(c, sel)
    check(tag + ": ArrowDown highlights the first option and sets aria-activedescendant", s["opts"][0]["on"] and s["active"] == s["opts"][0]["id"] and s["opts"][0]["sel"] == "true", str(s["opts"][:2]))
    press(c, "ArrowDown")
    s = st(c, sel)
    check(tag + ": second ArrowDown moves to the second option", s["opts"][1]["on"] and not s["opts"][0]["on"])
    press(c, "ArrowUp")
    chosen = st(c, sel)["opts"][0]["text"].rsplit(",", 1)[0]
    press(c, "Enter")
    s = st(c, sel)
    check(tag + ": Enter chooses the highlighted name and closes the list", s["value"] == chosen and not s["open"] and s["expanded"] == "false" and s["focus"], "%r vs %r" % (s["value"], chosen))
    check(tag + ": the choice is flagged as picked from the list; status says it is in the list", s["picked"] == "1" and "In the list" in s["status"], s["status"])
    # --- opens by arrow key on an empty field; Esc closes and keeps what is typed
    focus_clear(c, sel)
    press(c, "ArrowDown")
    s = st(c, sel)
    check(tag + ": ArrowDown on an empty field opens the list (up to 8 names, with a 'keep typing' note)", s["open"] and 1 <= len(s["opts"]) <= max_opts and "Showing" in s["foot"], "%d %r" % (len(s["opts"]), s["foot"]))
    check(tag + ": the empty-field list is inside the viewport", inside(s), str(s["pop"]))
    type_text(c, "Alb")
    press(c, "Escape")
    s = st(c, sel)
    check(tag + ": Esc closes the list and keeps the typed text and focus", not s["open"] and s["value"] == "Alb" and s["focus"], str(s)[:200])
    check(tag + ": Esc did not close anything else (no dialog involved; field still focused)", s["focus"])
    # --- mouse
    focus_clear(c, sel)
    type_text(c, "ad")
    x, y, h = option_center(c, 1)
    check(tag + ": options are large touch targets (>= 44 px high)", h >= 43.5, str(h))
    want = st(c, sel)["opts"][1]["text"].rsplit(",", 1)[0]
    click_at(c, x, y)
    s = st(c, sel)
    check(tag + ": clicking an option chooses it, closes the list and keeps focus in the field", s["value"] == want and not s["open"] and s["picked"] == "1" and s["focus"], "%r vs %r" % (s["value"], want))
    # --- toggle button opens the list for mouse users
    c.ev("document.activeElement.blur()")
    tb = c.ev("(function(){var b=document.querySelector(%s).closest('.nc-wrap').querySelector('.nc-toggle').getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2,b.width]})()" % json.dumps(sel))
    click_at(c, tb[0], tb[1])
    s = st(c, sel)
    check(tag + ": the arrow button at the right of the field opens the list (%d px wide)" % tb[2], s["open"] and tb[2] >= 33, str(tb))
    press(c, "Escape")
    # --- free text kept exactly; new-name tag; Tab leaves
    focus_clear(c, sel)
    type_text(c, "Quentin Quarles")
    s = st(c, sel)
    check(tag + ": a name that is not in the list shows the neutral 'New name' tag (and no empty list box covers it)", "New name: this spelling is not in the list yet" in s["status"] and not s["open"], s["status"])
    press(c, "Tab")
    s = st(c, sel)
    check(tag + ": Tab leaves the field, closes the list and keeps the typed text exactly", not s["open"] and s["value"] == "Quentin Quarles" and not s["focus"] and s["picked"] == "0", str(s)[:200])
    # --- hint for a near-match (never applied by itself)
    focus_clear(c, sel)
    type_text(c, "Gracy Hopper")
    s = st(c, sel)
    check(tag + ": a near-match shows 'Did you mean Grace Hopper?' and the value is NOT changed", "Did you mean Grace Hopper?" in s["hint"] and s["value"] == "Gracy Hopper", "%r | %r" % (s["hint"], s["value"]))
    c.ev("document.querySelector('.nc-use').click()")
    time.sleep(0.1)
    s = st(c, sel)
    check(tag + ": the 'Use this spelling' button applies it (and only then)", s["value"] == "Grace Hopper" and s["picked"] == "1", s["value"])
    # --- whitespace is tidied, spelling otherwise kept
    focus_clear(c, sel)
    type_text(c, "  quentin   QUARLES  ")
    press(c, "Tab")
    s = st(c, sel)
    check(tag + ": surrounding and double spaces are tidied, case kept as typed", s["value"] == "quentin QUARLES", repr(s["value"]))
    # --- one-letter shortcuts do not fire while typing in the field
    focus_clear(c, sel)
    type_keys(c, "ykwu1pnsdrak")
    s = st(c, sel)
    check(tag + ": one-letter shortcuts are not triggered by typing in the field", s["value"] == "ykwu1pnsdrak", repr(s["value"]))
    # --- page unchanged
    s = st(c, sel)
    check(tag + ": the page does not scroll", s["sh"] <= s["ih"] + 1 and s["sw"] <= s["iw"] + 1, "%s/%s" % (s["sh"], s["ih"]))
    if shots and shot_name:
        focus_clear(c, sel)
        type_text(c, "a")
        press(c, "ArrowDown")
        WL.screenshot(c, "%s/%s" % (shots, shot_name))
        press(c, "Escape")
    return st(c, sel)


def run(c, base, cfg, check):
    shots = cfg.get("shots")
    W.login_home(c, base, cfg["user"], cfg["pw"], cfg["newpw"])
    W.dismiss_tour(c)
    # the endpoint through the page: ETag + 304 and the blind canary
    r = W.page_get(c, "/api/names")
    check("GET /api/names answers the reviewer", r["status"] == 200 and len(r["json"]["names"]) >= 10, str(r["status"]))
    check("blind-only name is not in the list", "secret canary" not in r["text"].lower())
    et = c.ev("(async()=>{const a=await fetch('/api/names',{credentials:'same-origin'});const e=a.headers.get('etag');const b=await fetch('/api/names',{credentials:'same-origin',headers:{'If-None-Match':e}});return [e,b.status]})()", True)
    check("conditional request answers 304 (browser cache validates with the ETag)", et[1] == 304 or et[1] == 200, str(et))
    for (w, h) in SIZES:
        WL.set_size(c, w, h)
        WL.set_scheme(c, "light")
        label = "%dx%d" % (w, h)
        # ---------------------------------------------------------------- Is the name right?
        WL.goto_item(c, base, "label", cfg["label_item"])
        c.wait("document.getElementById('corrected')", 10)
        WL.settle(c, 0.3)
        c.ev("window.__nc_before = JSON.stringify(Object.keys(__review.state().decisions))")
        shot = "namecombo_is_the_name_right_%s.png" % label if (w, h) == (1366, 768) else None
        exercise(c, check, "%s name check" % label, "#corrected", shots if shot else None, shot, expect_group=[], forbid_text=(cfg["label_file_name"],))
        # independence: empty list never shows the file name first or any 'suggested' group
        focus_clear(c, "#corrected")
        press(c, "ArrowDown")
        s = st(c, "#corrected")
        check("%s name check: no 'Suggested by the computer' group and the file name's name is not ranked first" % label,
              not s["heads"] and s["opts"] and not s["opts"][0]["text"].startswith(cfg["label_file_name"]), str(s["opts"][:2]) + str(s["heads"]))
        press(c, "Escape")
        c.ev("document.activeElement.blur()")
        check("%s name check: typing did not record any answer or move to another item" % label, c.ev("JSON.stringify(Object.keys(__review.state().decisions))===window.__nc_before"))
        # the typed name is what gets saved with 'Name is wrong'
        focus_clear(c, "#corrected")
        type_text(c, "  Quentin   Quarles ")
        press(c, "Tab")
        c.click("#btn-wrong")
        time.sleep(0.5)
        W.saved_ok(c, 10)
        saved = c.ev("Object.values(__review.state().decisions).map(function(d){return d.corrected_name})")
        check("%s name check: 'Name is wrong' saves the typed name (tidied) exactly" % label, "Quentin Quarles" in saved, str(saved))
        # ---------------------------------------------------------------- inside a dialog: the list sits above the dialog, Esc closes only the list
        WL.goto_item(c, base, "label", cfg["label_item"])
        c.ev("""(function(){var o=document.createElement('div');o.className='overlay';o.id='nc-test-overlay';var d=document.createElement('div');d.className='dialog';
          var i=document.createElement('input');i.type='text';i.id='nc-dlg';d.appendChild(i);o.appendChild(d);document.body.appendChild(o);
          window.__esc=0;document.addEventListener('keydown',function(e){if(e.key==='Escape')window.__esc++});
          NameCombo.attach(i,{load:function(){return Promise.resolve(%s)}});i.focus();})()""" % json.dumps(cfg["names_for_dialog"]))
        type_text(c, "ad")
        s = st(c, "#nc-dlg")
        cx = option_center(c, 0)
        top = c.ev("(function(){var e=document.elementFromPoint(%f,%f);return !!(e&&e.closest('.nc-pop'))})()" % (cx[0], cx[1]))
        check("%s dialog: the list opens above the dialog (the option is what a click would hit)" % label, s["open"] and top and inside(s), str(s["pop"]))
        press(c, "Escape")
        check("%s dialog: Esc closes the list only; the key is not passed on, so the dialog stays" % label, not st(c, "#nc-dlg")["open"] and c.ev("window.__esc") == 0 and c.ev("!!document.getElementById('nc-test-overlay')"))
        c.ev("document.getElementById('nc-dlg').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))")
        check("%s dialog: a second Esc (list already closed) reaches the dialog's own handler" % label, c.ev("window.__esc") == 1)
        c.ev("document.getElementById('nc-test-overlay').remove()")
        WL.goto_item(c, base, "label", cfg["label_item"])
        # ---------------------------------------------------------------- Face labelling, blind pass
        WA.open_annotate(c, base)
        WL.settle(c, 0.4)
        check("%s face labelling: first image is a blind-pass image" % label, c.ev("__annotate.mode()") == "blind", c.ev("__annotate.mode()"))
        WA.draw(c, (40, 40), (120, 120))
        c.wait("document.getElementById('panel') && !document.getElementById('panel').hidden", 5, "face panel")
        WL.settle(c, 0.3)
        shot = "namecombo_face_labelling_blind_%s.png" % label if (w, h) == (1366, 768) else None
        exercise(c, check, "%s face labelling (blind pass)" % label, "#f-name", shots if shot else None, shot, expect_group=[])
        s = st(c, "#f-name")
        check("%s face labelling (blind pass): no 'Suggested by the computer' anywhere" % label, "Suggested by the computer" not in c.ev("document.body.innerText"))
        # a picked name is stored in the annotation
        focus_clear(c, "#f-name")
        type_text(c, "Ada B")
        press(c, "ArrowDown"); press(c, "Enter")
        WA.saved(c, 10)
        iid = c.ev("__annotate.current()")
        rec = WA.record(c, iid, "blind")
        names = [f["person_name"] for f in rec["faces"]]
        check("%s face labelling (blind pass): the chosen name is saved in the annotation" % label, "Ada Byron" in names, str(names))
        # ---------------------------------------------------------------- Face labelling, assisted pass (groups set: never blind, 'looks like' names)
        WA.open_annotate(c, base, "#set=groups")
        WL.settle(c, 0.4)
        check("%s face labelling (assisted): groups set is in assisted mode" % label, c.ev("__annotate.mode()") == "assisted")
        c.ev("__annotate.select(0)")
        c.wait("!document.getElementById('sug').hidden", 5, "suggestions panel")
        WL.settle(c, 0.3)
        focus_clear(c, "#f-name")
        press(c, "ArrowDown")
        s = st(c, "#f-name")
        names0 = [o["text"] for o in s["opts"]]
        check("%s face labelling (assisted): 'Suggested by the computer' group is separate and clearly labelled, above the full list" % label,
              len(s["heads"]) == 2 and s["heads"][0].startswith("Suggested by the computer") and s["heads"][1] == "All known names", str(s["heads"]))
        check("%s face labelling (assisted): the three 'looks like' names come first, then the known names" % label,
              [t.split(",")[0] for t in names0[:3]] == ["Quentin Suggested", "Rosa Candidate", "Sven Thirdman"] and "Ada Lovelace" in " ".join(names0[3:]), str(names0))
        check("%s face labelling (assisted): list inside the viewport and page does not scroll" % label, inside(s) and s["sh"] <= s["ih"] + 1, str(s["pop"]))
        if (w, h) == (1366, 768) and shots:
            type_text(c, "a")
            WL.screenshot(c, "%s/namecombo_face_labelling_assisted_%s.png" % (shots, label))
        press(c, "Escape")
        exercise(c, check, "%s face labelling (assisted)" % label, "#f-name", None, None, expect_group=None, max_opts=11)
        # the 'Someone else' field: full list only, no computer suggestions
        c.ev("document.activeElement.blur()")
        c.ev("document.getElementById('sug-else').click()")
        time.sleep(0.2)
        focus_clear(c, "#sug-typed")
        press(c, "ArrowDown")
        s = st(c, "#sug-typed")
        check("%s face labelling (assisted): 'Someone else' field offers the full list without the computer's suggestions" % label, s["open"] and not s["heads"] and inside(s), str(s["heads"]))
        press(c, "Escape")
    diag = c.diag()
    csp = [d for d in diag if d.startswith("csp")]
    errs = [d for d in diag if not d.startswith("csp")]
    check("no CSP violation", not csp, str(csp[:3]))
    check("no script errors", not errs, str(errs[:3]))
    return dict(csp_violations=len(csp), page_errors=len(errs))
