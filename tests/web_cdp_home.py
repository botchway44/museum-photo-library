"""Browser scenario for the home page, shared navigation, review feel, help and team pages (real server, synthetic package with a face-labelling
section). Driven with web_cdp.Chrome. check(name, ok, detail='') records an assertion; run() returns a summary dict."""
import json
import re
import time

import web_cdp as W
from annotate_helpers import AnnotateCase


def qfirst(c, task):
    return c.ev("(function(){var r=__review;return r.queue(%s)[r.cur()[%s]]})()" % (json.dumps(task), json.dumps(task)))


def home_card(c, task):
    return c.ev("(function(){var a=document.querySelector('article[data-task=%s]');if(!a)return null;"
                "var ans=a.querySelector('.ans'),pct=a.querySelector('.pct'),cta=a.querySelector('[data-cta]'),m=a.querySelector('.meter');"
                "return {answered:ans?ans.textContent:null,pct:pct?pct.textContent:null,cta:cta?cta.textContent:null,href:cta?cta.getAttribute('href'):null,"
                "now:m?m.getAttribute('aria-valuenow'):null,done:a.classList.contains('done'),text:a.innerText}})()" % task)


def open_home(c, base):
    c.goto(base + "/home.html")
    c.wait("window.__home && window.__home.overview()", 15)
    c.wait("document.querySelector('#tcards')", 10)



def nav_current(c):
    """Text of the highlighted navigation entry. The navigation is built after two requests (who am I, which tasks exist), a moment after the page's
    own script, so wait for it instead of racing it (this raced on a busy machine in the full suite)."""
    c.wait("document.querySelector('#nav-links a[aria-current=page]')", 10, "navigation built")
    return c.ev("document.querySelector('#nav-links a[aria-current=page]').textContent")

def run(c, base, cfg, check):
    R1, R2, A = cfg["r1"], cfg["r2"], cfg["admin"]
    newpw = cfg["newpw"]

    # ---------------------------------------------------------------- first sign-in: home page and the guided tour
    W.login_home(c, base, R1[0], R1[1], newpw)
    c.wait("document.querySelector('.overlay')", 10, "tour")
    steps = []
    for k in range(4):
        steps.append(c.ev("document.querySelector('.overlay h2').textContent"))
        if k < 3:
            check("tour: step %d has a Next button and a way out" % (k + 1), c.ev("!!document.getElementById('tour-next') && !!document.getElementById('tour-skip')"))
            c.click("#tour-next")
            c.wait("document.querySelector('.overlay h2').textContent!==%s" % json.dumps(steps[-1]), 5)
    check("tour: four short steps", steps == ["Welcome", "Start from Home", "There are no wrong answers", "Your answers are saved as you go"], str(steps))
    check("tour: dialog is labelled and modal", c.ev("(function(){var d=document.querySelector('.dialog');return d.getAttribute('role')==='dialog'&&d.getAttribute('aria-modal')==='true'&&!!document.getElementById(d.getAttribute('aria-labelledby'))})()"))
    check("tour: focus is inside the dialog", c.ev("document.querySelector('.dialog').contains(document.activeElement)"))
    c.key("Escape")
    c.wait("!document.querySelector('.overlay')", 5)
    check("tour: Escape closes it", True)
    time.sleep(0.4)
    open_home(c, base)
    time.sleep(0.5)
    check("tour: not shown again after it was closed", c.ev("!document.querySelector('.overlay')"))

    # ---------------------------------------------------------------- home page content
    check("home: greeting uses the display name", "Reviewer One" in c.ev("document.getElementById('greeting').textContent"))
    cards = c.ev("Array.from(document.querySelectorAll('#tcards article')).map(a=>a.getAttribute('data-task'))")
    check("home: a card per task, face labelling, and Browse, Graph and the three tree pages in one Explore card (no team card for a reviewer)",
          cards == ["pair", "label", "dup", "alias", "annotate", "browse", "graph", "hierarchy", "picturetree", "family"], str(cards))
    pair = home_card(c, "pair")
    check("home: purpose sentence, progress bar and estimate on a card", "same person" in pair["text"].lower() and pair["now"] == "0" and "left" in pair["text"], pair["text"][:200])
    check("home: first card says Start", pair["cta"] == "Start" and pair["answered"] == "0")
    ann = c.ev("document.querySelector('article[data-task=annotate]').innerText")
    check("home: face labelling lists first pass without suggestions, second pass, group photographs",
          "First pass, without suggestions" in ann and "Second pass, with suggestions" in ann and "Group photographs" in ann, ann)
    check("home: no jargon on the page", c.ev("!/blind|embedding|IoU|cosine|kappa/i.test(document.getElementById('main').innerText)"))
    check("home: Home is the highlighted navigation entry", nav_current(c) == "Home")
    nav = c.ev("Array.from(document.querySelectorAll('#nav-links a, #nav-links button')).map(a=>a.textContent.trim())")
    check("home: navigation has Home, Tasks, Help and the user menu, no Team or Admin for a reviewer",
          nav[0] == "Home" and any(x.startswith("Tasks") for x in nav) and "Help" in nav and "Team" not in nav and "Admin" not in nav, str(nav))
    first_pair = c.ev("document.getElementById('btn-continue').getAttribute('href')")
    q = W.page_get(c, "/api/tasks/pair/queue")["json"]["item_ids"]
    check("home: the big button jumps to the first unanswered item in the person's own order", first_pair == "review.html?task=pair&item=%s" % q[0], first_pair)
    check("home: button says Up next before anything is answered", c.ev("document.getElementById('btn-continue').textContent").startswith("Up next"))

    # ---------------------------------------------------------------- continue -> a task -> answers -> back
    c.click("#btn-continue")
    c.wait("location.pathname.endsWith('review.html')", 10)
    c.wait("window.__review && window.__review.ready()", 15)
    check("task: opened on exactly that item", qfirst(c, "pair") == q[0] and "task=pair" in c.ev("location.search"))
    check("task: navigation highlights the task", nav_current(c) == "Same person?")
    check("task: Not sure and Skip are always on the screen", c.ev("!!document.getElementById('btn-cant_tell') && !!document.getElementById('btn-skip')"))
    c.wait("document.querySelector('.zoomfig')", 5)
    # zoom and pan
    c.ev("document.querySelector('.zoomfig .zbtn').click()")
    check("zoom: the + button zooms the face crop", float(c.ev("document.querySelector('.zoomfig').getAttribute('data-zoom')")) > 1 and c.ev("document.querySelector('.zoomfig').classList.contains('zoomed')"))
    check("zoom: the picture is moved with a transform", "scale(" in c.ev("document.querySelector('.zoomfig .zoominner').style.transform"))
    c.key("0")
    check("zoom: 0 shows the whole picture again", float(c.ev("document.querySelector('.zoomfig').getAttribute('data-zoom')")) == 1.0)
    c.key("+")
    check("zoom: the + key zooms too", float(c.ev("document.querySelector('.zoomfig').getAttribute('data-zoom')")) > 1)
    c.key("0")
    r = c.ev("(function(){var b=document.querySelector('.zoomfig').getBoundingClientRect();return {x:b.left+b.width/2,y:b.top+b.height/2}})()")
    c.send("Input.dispatchMouseEvent", type="mouseWheel", x=r["x"], y=r["y"], deltaX=0, deltaY=-200, modifiers=2)  # Ctrl + wheel
    c.wait("parseFloat(document.querySelector('.zoomfig').getAttribute('data-zoom'))>1", 5, "ctrl+wheel zoom")
    check("zoom: Ctrl + wheel zooms at the pointer (plain scrolling is left alone)", True)
    c.key("0")
    c.ev("document.querySelector('.zoomfig').dispatchEvent(new MouseEvent('dblclick',{bubbles:true,clientX:%f,clientY:%f}))" % (r["x"], r["y"]))
    check("zoom: double-click zooms in", float(c.ev("document.querySelector('.zoomfig').getAttribute('data-zoom')")) > 1)
    c.ev("document.querySelector('.zoomfig').dispatchEvent(new MouseEvent('dblclick',{bubbles:true,clientX:%f,clientY:%f}))" % (r["x"], r["y"]))
    check("zoom: double-click again fits", float(c.ev("document.querySelector('.zoomfig').getAttribute('data-zoom')")) == 1.0)
    # cheat sheet
    c.key("?")
    c.wait("document.querySelector('.overlay #keys-title')", 5)
    check("cheat sheet: ? opens the shortcut list for this task", "Same person" in c.ev("document.querySelector('.overlay').innerText") and "Undo your last answer" in c.ev("document.querySelector('.overlay').innerText"))
    c.key("Escape")
    c.wait("!document.querySelector('.overlay')", 5)
    check("cheat sheet: Escape closes it", True)
    # answers: same, different, skip
    got = []
    for key, dec in (("s", "same"), ("d", "different"), ("k", "skip")):
        cur = qfirst(c, "pair")
        got.append(cur)
        c.key(key)
        c.wait("__review.state().decisions['pair|%s'] && __review.state().decisions['pair|%s'].decision==%s" % (cur, cur, json.dumps(dec)), 5)
        c.wait("document.querySelector('.pairrow img')", 5)
        time.sleep(0.1)
    c.wait("document.querySelector('#rtoast.show') && document.querySelector('#rtoast').innerText.indexOf('Saved')>=0", 10, "Saved feedback")
    check("feedback: a 'Saved' message appears after an answer, with an Undo button", c.ev("!!document.querySelector('#rtoast #toast-undo')"))
    W.saved_ok(c)
    check("feedback: session line counts the answers", "3 answers this session" in c.ev("document.getElementById('sessionline').textContent"), c.ev("document.getElementById('sessionline').textContent"))
    c.click("#toast-undo")
    c.wait("!__review.state().decisions['pair|%s']" % got[2], 5)
    W.saved_ok(c)
    check("undo: the toast button takes back the last answer and returns to that item", qfirst(c, "pair") == got[2])
    check("undo: session line goes down", "2 answers this session" in c.ev("document.getElementById('sessionline').textContent"))
    ov = W.page_get(c, "/api/overview")["json"]
    check("overview: server agrees (2 answered, next item is the undone one)", ov["tasks"]["pair"]["answered"] == 2 and ov["tasks"]["pair"]["next_item_id"] == got[2] and ov["last_task"] == "pair")

    # back to home through the navigation: progress updated
    c.click("#nav-links a[data-key=home]")
    c.wait("location.pathname.endsWith('home.html')", 10)
    c.wait("window.__home && window.__home.overview()", 10)
    c.wait("document.querySelector('article[data-task=pair] .ans')", 10)
    pair = home_card(c, "pair")
    total = ov["tasks"]["pair"]["total"]
    check("home: progress for the task went up after answering", pair["answered"] == "2" and pair["cta"] == "Continue" and pair["done"] is False, str(pair))
    check("home: percent matches the counts", pair["pct"] == "%d%%" % (100 * 2 // total) and pair["now"] == str(100 * 2 // total), str(pair))
    check("home: the big button now says Continue where you left off and points at the next unanswered item",
          c.ev("document.getElementById('btn-continue').textContent").startswith("Continue where you left off") and c.ev("document.getElementById('btn-continue').getAttribute('href')") == "review.html?task=pair&item=%s" % got[2])
    check("home: this session is remembered", "2 answers this session" in c.ev("(document.getElementById('sessionline')||{textContent:''}).textContent"))
    check("home: other tasks untouched", home_card(c, "dup")["answered"] == "0")

    # remembered last task: plain review.html opens on it
    ov_dup = W.page_get(c, "/api/tasks/dup/queue")["json"]["item_ids"]
    W.page_api(c, "PUT", "/api/decisions/dup/%s" % ov_dup[0], {"decision": "unsure"})
    c.goto(base + "/review.html")
    c.wait("window.__review && window.__review.ready()", 15)
    check("remembered: review.html without a task reopens the task worked on last", c.ev("__review.tab()") == "dup", c.ev("__review.tab()"))
    W.page_api(c, "DELETE", "/api/decisions/dup/%s" % ov_dup[0])

    # ---------------------------------------------------------------- finishing a task: done state and milestone note
    c.goto(base + "/review.html?task=alias")
    c.wait("window.__review && window.__review.ready()", 15)
    c.wait("document.querySelector('.cols')", 10)
    n_alias = c.ev("__review.queue('alias').length")
    for i in range(n_alias):
        cur = qfirst(c, "alias")
        c.key("u" if i == 0 else "s")
        c.wait("__review.state().decisions['alias|%s']" % cur, 5)
        if i == 0:
            c.wait("document.getElementById('milestone')", 5, "milestone note")
            check("celebration: a quiet note at the first quarter", "A quarter" in c.ev("document.getElementById('milestone').textContent"), c.ev("document.getElementById('milestone').textContent"))
        if i < n_alias - 1:
            c.wait("document.querySelector('.cols') && __review.queue('alias')[__review.cur().alias]!==%s" % json.dumps(cur), 5)
        time.sleep(0.15)
    c.wait("document.getElementById('donecard')", 5, "done card")
    t = c.ev("document.getElementById('donecard').innerText")
    check("done: friendly 'you have finished' state with a way home", "You have finished" in t and c.ev("document.getElementById('btn-home').getAttribute('href')") == "home.html", t[:160])
    check("done: says how many were marked not sure", "1 of them marked" in t, t[:300])
    check("done: offers the next task and a look back", c.ev("!!document.getElementById('btn-next-task') && !!document.getElementById('btn-lookback')"))
    W.saved_ok(c)
    c.click("#btn-lookback")
    c.wait("document.querySelector('.cols')", 5)
    check("done: 'look back' returns to the items", c.ev("!document.getElementById('donecard')"))
    c.goto(base + "/home.html")
    c.wait("window.__home && window.__home.overview()", 10)
    c.wait("document.querySelector('article[data-task=alias].done')", 10)
    al = home_card(c, "alias")
    check("home: a finished task is marked done and says so", al["done"] and al["cta"] == "Look back at your answers" and al["pct"] == "100%", str(al))
    check("home: the continue button moves on to another task", "task=alias" not in c.ev("document.getElementById('btn-continue').getAttribute('href')"))

    # ---------------------------------------------------------------- face labelling progress (blind rule: counts only)
    img = cfg["control_face"].split("_")[0]
    faces = [dict(AnnotateCase.model(img, 0), suggest=dict(action="accepted", accepted_key="wanda weak", accepted_source="looks_like")), AnnotateCase.model(img, 1)]
    r = W.page_api(c, "PUT", "/api/annotate/images/" + img, dict(mode="assisted", base_updated_at="", image_decision="", skip_reason="", faces=faces))
    check("setup: review1 accepted the weak suggestion on a control face", r["status"] == 200, r["text"][:200])
    ann_cards = c.ev("document.querySelector('article[data-task=annotate]').innerText")
    check("home: face labelling card shows counts of images", "0 of 8 images finished" in ann_cards, ann_cards)
    ovj = W.page_get(c, "/api/overview")
    check("home: the overview carries no boxes, names or suggestions", not re.search(r"box|suggest|faces|person_name|41\.5", ovj["text"]), ovj["text"][:300])

    # ---------------------------------------------------------------- help page
    c.click("#nav-links a[data-key=help]")
    c.wait("location.pathname.endsWith('help.html')", 10)
    c.wait("document.getElementById('help-tour')", 5)
    check("help: Help is highlighted in the navigation", nav_current(c) == "Help")
    ht = c.ev("document.querySelector('main').innerText")
    check("help: says there are no wrong answers, what happens to answers, who to contact",
          "no wrong answers" in ht and "What happens to your answers" in ht and "Who to contact" in ht)
    check("help: explains the first pass without suggestions", "First pass without suggestions" in ht)
    check("help: no jargon", not re.search(r"embedding|IoU|cosine|ArcFace", ht, re.I))
    check("help: shows the contact the project lead set", "Pat Example" in c.ev("document.getElementById('contact-line').textContent"), c.ev("document.getElementById('contact-line').textContent"))
    c.click("#help-tour")
    c.wait("document.querySelector('.overlay h2')", 5)
    check("help: the tour can be reopened", c.ev("document.querySelector('.overlay h2').textContent") == "Welcome")
    c.click("#tour-skip")
    c.wait("!document.querySelector('.overlay')", 5)

    # ---------------------------------------------------------------- dark mode and tablet width
    c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
    open_home(c, base)
    time.sleep(0.2)
    dark = c.ev("getComputedStyle(document.body).backgroundColor")
    c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
    time.sleep(0.2)
    light = c.ev("getComputedStyle(document.body).backgroundColor")
    check("dark mode: follows the system setting", dark != light and dark == "rgb(21, 23, 26)" and light == "rgb(246, 245, 241)", "%s / %s" % (dark, light))
    c.send("Emulation.setEmulatedMedia", features=[])
    c.send("Emulation.setDeviceMetricsOverride", width=820, height=1180, deviceScaleFactor=1, mobile=False)
    try:
        for page in ("/home.html", "/help.html", "/review.html?task=pair"):
            c.goto(base + page)
            c.wait("document.getElementById('nav-user')", 10)
            time.sleep(0.3)
            check("tablet: no sideways scroll on %s" % page, c.ev("document.documentElement.scrollWidth") <= c.ev("window.innerWidth"), "%s > %s" % (c.ev("document.documentElement.scrollWidth"), c.ev("window.innerWidth")))
        c.goto(base + "/home.html")
        c.wait("document.getElementById('nav-toggle')", 10)
        check("tablet: navigation is collapsed behind a Menu button", c.ev("getComputedStyle(document.getElementById('nav-toggle')).display") != "none" and c.ev("getComputedStyle(document.getElementById('nav-links')).display") == "none")
        c.click("#nav-toggle")
        time.sleep(0.2)
        check("tablet: Menu opens every link as a list", c.ev("getComputedStyle(document.getElementById('nav-links')).display") != "none" and c.ev("document.getElementById('nav-toggle').getAttribute('aria-expanded')") == "true"
              and c.ev("getComputedStyle(document.querySelector('#nav-links a[data-key=help]')).display") != "none")
        check("tablet: touch targets are at least 44 px", c.ev("document.querySelector('#nav-links a[data-key=help]').getBoundingClientRect().height") >= 44 and c.ev("document.getElementById('btn-continue').getBoundingClientRect().height") >= 44)
    finally:
        c.send("Emulation.clearDeviceMetricsOverride")

    # ---------------------------------------------------------------- reviewer 2 sees only their own progress; no team page
    c.click("#nav-logout")
    c.wait("location.pathname.endsWith('login.html')", 10)
    W.login_home(c, base, R2[0], R2[1], newpw)
    W.dismiss_tour(c)
    check("isolation: another reviewer starts from zero", home_card(c, "pair")["answered"] == "0" and home_card(c, "alias")["answered"] == "0")
    c.goto(base + "/team.html")
    c.wait("!document.getElementById('denied').classList.contains('hidden')", 10)
    check("team page: refused for a reviewer, nothing rendered", c.ev("document.getElementById('team-content').classList.contains('hidden')") and W.page_get(c, "/api/admin/team")["status"] == 403)
    c.goto(base + "/home.html")
    c.wait("window.__home && window.__home.overview()", 10)
    c.click("#nav-logout")
    c.wait("location.pathname.endsWith('login.html')", 10)

    # ---------------------------------------------------------------- admin: home has the team card; team page
    W.login_home(c, base, A[0], A[1], newpw + "-admin")
    W.dismiss_tour(c)
    check("admin: home has the team card and the nav has Team and Admin",
          c.ev("!!document.querySelector('article[data-task=team]') && !!document.querySelector('#nav-links a[data-key=team]') && !!document.querySelector('#nav-links a[data-key=admin]')"))
    c.click("#nav-links a[data-key=team]")
    c.wait("location.pathname.endsWith('team.html')", 10)
    c.wait("document.querySelectorAll('#progress tbody tr').length>0", 10)
    check("team: Team is highlighted in the navigation", nav_current(c) == "Team")
    rows = c.ev("Array.from(document.querySelectorAll('#progress tbody tr')).map(r=>r.getAttribute('data-user'))")
    check("team: one row per account", sorted(rows) == ["boss", "review1", "review2"], str(rows))
    r1 = c.ev("(function(){var r=document.querySelector('#progress tr[data-user=review1]');return {pair:r.querySelector('.task-pair').innerText,alias:r.querySelector('.task-alias').innerText,last:r.querySelector('.lastactive').innerText}})()")
    check("team: review1's answers are counted", r1["pair"].startswith("2 /") and r1["alias"].startswith("%d / %d" % (cfg["n_alias"], cfg["n_alias"])), str(r1))
    check("team: last active is shown in plain words", r1["last"] == "just now" or r1["last"].endswith(" ago"), r1["last"])
    r2 = c.ev("document.querySelector('#progress tr[data-user=review2] .lastactive').innerText")
    check("team: someone who never answered shows 'never'", r2 == "never", r2)
    check("team: overview tiles", c.ev("document.getElementById('st-answers').querySelector('b').textContent") != "0")
    check("team: agreement explained in plain words", "not a score for any person" in c.ev("document.getElementById('agree-explain').innerText"))
    check("team: with no shared items the page says there is nothing to compare yet", c.ev("!!document.getElementById('agree-none')") or c.ev("document.querySelectorAll('.agreement-table tbody tr').length") > 0)
    ctl = c.ev("(function(){var r=document.querySelector('#controls tr[data-user=review1]');return r&&Array.from(r.querySelectorAll('td')).map(t=>t.innerText)})()")
    check("team: control results per reviewer (1 control face answered, 1 accepted)", ctl and ctl[1] == "1" and ctl[2] == "1" and ctl[3].startswith("100"), str(ctl))
    check("team: control items explained", "deliberately a weak match" in c.ev("document.getElementById('ctl-explain').innerText"))
    check("team: no photographs, notes or item ids on the page", c.ev("document.querySelectorAll('main img').length") == 0 and not re.search(r"NOTE-SECRET|ann0\d|img0\d|P0\d\d", c.ev("document.querySelector('main').innerText")))
    c.click("#btn-export")
    c.wait("document.querySelector('#msg').textContent==='Exported.'", 10)
    check("team: the export button downloads the Excel-safe answers", True)
    c.ev("document.querySelector('#msg').textContent=''")
    c.click("#btn-sug")
    c.wait("document.querySelector('#msg').textContent==='Exported.'", 10)
    check("team: the suggestion-log export works", True)
    exp = W.page_get(c, "/api/admin/export.csv?safe=1")
    check("team: the export it uses starts with the Excel-safe marker", exp["text"].startswith("# excel_safe=1"))
    check("team: hostile display name stays text", c.ev("window.__xss===undefined") and c.ev("document.querySelectorAll('#progress img').length") == 0)
    c.click("#nav-logout")
    c.wait("location.pathname.endsWith('login.html')", 10)

    c.pump(0.2)
    diag = c.diag()
    csp = [d for d in diag if d.startswith("csp")]
    errs = [d for d in diag if not d.startswith("csp")]
    check("CSP violations: zero", len(csp) == 0, str(csp))
    check("page errors: zero", len(errs) == 0, str(errs))
    return {"csp_violations": len(csp), "page_errors": len(errs)}
