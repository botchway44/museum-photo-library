"""Browser scenario for the three tree pages (Hierarchy, Picture tree, Family tree), the relationship popup form and the Home / nav entries
(real server, synthetic package, see tests/test_web_tree_e2e.py). For each window size and colour scheme: no page scroll, everything that matters inside
the window, popups that open, trap focus and give focus back; the tree keyboard pattern; 'looks closer to' wording; confirmed and proposed family
lines that differ in style; the form to propose a relationship; no blind-subset name or id anywhere; zero CSP violations. Synthetic data only."""
import json

import web_cdp as W
import web_cdp_layout as WL
from web_cdp_explore import SIZES, SCHEMES, click_xy, close_with_esc, measure, open_popup_ok, press, problems


def row_xy(c, sel):
    return c.ev("(function(){var e=document.querySelector(%s);if(!e)return null;e.scrollIntoView({block:'nearest'});var r=e.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2}})()" % json.dumps(sel))


def mouse(c, sel):
    p = row_xy(c, sel)
    assert p, "nothing to click: " + sel
    click_xy(c, p["x"], p["y"])


def goto(c, base, path, ready):
    c.goto(base + path)
    c.wait(ready, 15, path)
    WL.settle(c, 0.3)


def inside(c, sel):
    return c.ev("(function(){var e=document.querySelector(%s);if(!e)return null;var r=e.getBoundingClientRect();return r.top>=-1&&r.left>=-1&&r.bottom<=innerHeight+1&&r.right<=innerWidth+1&&r.width>0&&r.height>0})()" % json.dumps(sel))


def set_value(c, sel, text):
    c.ev("(function(){var e=document.querySelector(%s);e.focus();e.value=%s;e.dispatchEvent(new Event('input',{bubbles:true}))})()" % (json.dumps(sel), json.dumps(text)))


def run(c, base, cfg, check):
    R1 = cfg["r1"]
    shots = cfg.get("shots")
    W.login_home(c, base, R1[0], R1[1], cfg["newpw"])
    W.dismiss_tour(c)
    sizes, schemes = cfg.get("sizes", SIZES), cfg.get("schemes", SCHEMES)
    canary, blind_id, blind_ids = cfg["canary"], cfg["blind_id"], cfg["blind_ids"]
    people = cfg["people"]                     # known names; people[0] has confirmed and proposed relationships, people[-1] has none
    state = {"mutated": False}

    def leak_free(label):
        html = c.ev("document.documentElement.outerHTML")
        check("%s: no blind-subset name or id anywhere on the page" % label, canary not in html and not any(b in html for b in blind_ids))

    for scheme in schemes:
        WL.set_scheme(c, scheme)
        for (w, h) in sizes:
            WL.set_size(c, w, h)
            tag = "%dx%d %s" % (w, h, scheme)
            snap = shots and scheme == "light" and (w, h) == (1366, 768)

            # ------------------------------------------------------------ nav and Home entries
            goto(c, base, "/home.html", "window.__home && window.__home.overview() && document.querySelector('#tcards article')")
            m = c.ev("(function(){var de=document.documentElement;return {sh:de.scrollHeight,ih:innerHeight}})()")
            if (w, h) == (1366, 768):
                check("home still fits 1366x768 with the tree entries %s" % tag, m["sh"] <= m["ih"] + 1, str(m))
            check("home %s: one Explore card with Hierarchy, Picture tree and Family tree rows and no progress bar" % tag,
                  c.ev("(function(){var ids=['hierarchy','picturetree','family'],ok=true;ids.forEach(function(i){var r=document.querySelector('[data-task='+i+']');ok=ok&&!!r&&!r.querySelector('.meter')&&r.querySelector('a').getAttribute('href')===i+'.html'});return ok&&document.querySelectorAll('.tcard.explore').length===1})()"))
            c.ev("document.getElementById('nav-trees').focus()")
            c.click("#nav-trees")
            check("nav %s: the Trees menu opens and lists the three pages" % tag,
                  c.ev("document.getElementById('nav-trees').getAttribute('aria-expanded')==='true' && document.querySelectorAll('#nav-trees-panel a').length===3 && !document.getElementById('nav-trees-panel').classList.contains('hidden')"))
            press(c, "Escape")
            check("nav %s: Esc closes the Trees menu" % tag, c.ev("document.getElementById('nav-trees').getAttribute('aria-expanded')==='false'"))

            # ------------------------------------------------------------ hierarchy
            c.goto(base + "/hierarchy.html")
            c.ev("sessionStorage.removeItem('museum-hierarchy-v1')")
            goto(c, base, "/hierarchy.html", "window.__hier && window.__hier.ready() && document.querySelector('.trow.k-folder')")
            m = measure(c)
            bad = problems(m)
            if not inside(c, ".tpane") or not inside(c, ".hpanel"):
                bad.append("the tree and its preview are not both inside the window")
            check("hierarchy fits %s (page does not scroll)" % tag, not bad, "; ".join(bad))
            check("hierarchy %s: tree roles, levels and counts at the top level" % tag,
                  c.ev("(function(){var t=document.querySelector('[role=tree]'),r=t.querySelectorAll('[role=treeitem]');return !!t&&r.length>=3&&r[0].getAttribute('aria-level')==='1'&&r[0].getAttribute('aria-expanded')==='true'&&r[1].getAttribute('aria-level')==='2'&&/\\d+ photographs?, \\d+ faces?/.test(r[1].textContent)&&/\\d+ album folders?, \\d+ people, \\d+ photographs/.test(document.getElementById('hcount').textContent)})()"),
                  c.ev("document.getElementById('htree').innerText.slice(0,300)"))
            leak_free("hierarchy %s" % tag)
            # the preview panel follows the selection; counts in the panel equal the counts on the row
            mouse(c, ".trow.k-folder")
            WL.settle(c, 0.3)
            check("hierarchy %s: clicking a folder selects it and the preview shows the same counts" % tag,
                  c.ev("(function(){var s=document.querySelector('.trow.sel');return !!s&&s.classList.contains('k-folder')&&s.getAttribute('aria-selected')==='true'&&document.getElementById('hp-counts').textContent===s.querySelector('.tcount').textContent&&!!document.getElementById('hp-browse')})()"),
                  c.ev("document.getElementById('hpanel').innerText.slice(0,200)"))
            # keyboard: open (right), move into (right), down, open the person, move into the photographs
            press(c, "ArrowRight")
            c.wait("document.querySelector('.trow.k-person')", 8, "folder opened by ArrowRight")
            check("hierarchy keyboard %s: ArrowRight opens a folder (aria-expanded=true)" % tag, c.ev("document.activeElement.getAttribute('aria-expanded')==='true' && document.activeElement.classList.contains('k-folder')"))
            press(c, "ArrowRight")
            check("hierarchy keyboard %s: ArrowRight again moves to the first child" % tag, c.ev("document.activeElement.classList.contains('k-person')"))
            press(c, "ArrowLeft")
            check("hierarchy keyboard %s: ArrowLeft from a closed row goes to its parent" % tag, c.ev("document.activeElement.classList.contains('k-folder')"))
            press(c, "ArrowDown")
            check("hierarchy keyboard %s: ArrowDown moves to the next visible row" % tag, c.ev("document.activeElement.classList.contains('k-person')"))
            press(c, "Home")
            check("hierarchy keyboard %s: Home goes to the first row" % tag, c.ev("document.activeElement.getAttribute('data-key')==='root'"))
            press(c, "End")
            check("hierarchy keyboard %s: End goes to the last row" % tag, c.ev("document.activeElement===document.querySelector('.trow:last-child')"))
            press(c, "Home")
            press(c, "ArrowDown")      # first folder, open, its first person
            press(c, "ArrowDown")
            check("hierarchy keyboard %s: exactly one row is in the tab order" % tag, c.ev("document.querySelectorAll('.trow[tabindex=\"0\"]').length===1"))
            # a person: open it, go to its first photograph, open the faces
            c.ev("document.querySelector('.trow.k-person').focus()")
            press(c, "ArrowRight")
            c.wait("document.querySelector('.trow.k-photo')", 8, "person opened")
            press(c, "ArrowRight")
            check("hierarchy keyboard %s: a person opens to its photographs, then focus moves to the first one" % tag, c.ev("document.activeElement.classList.contains('k-photo')"))
            press(c, "ArrowRight")
            c.wait("document.querySelector('.trow.k-face')", 8, "photograph opened")
            press(c, "ArrowRight")
            check("hierarchy keyboard %s: a photograph opens to its faces" % tag, c.ev("document.activeElement.classList.contains('k-face') && /Face \\d/.test(document.activeElement.textContent)"))
            WL.settle(c, 0.4)
            check("hierarchy %s: a selected face is drawn on its photograph in the preview" % tag, c.ev("!!document.querySelector('#hpanel .fbox') && !!document.querySelector('#hpanel .hpimg')"))
            if snap:
                WL.screenshot(c, "%s/hierarchy_face_1366x768.png" % shots)
            press(c, "ArrowLeft")      # back to the photograph
            WL.settle(c, 0.3)
            check("hierarchy keyboard %s: ArrowLeft from a face goes to its photograph" % tag, c.ev("document.activeElement.classList.contains('k-photo')"))
            press(c, "Enter")
            open_popup_ok(c, check, "hierarchy photo preview %s" % tag)
            check("hierarchy photo preview: Open full page (back to the hierarchy), More like this, Close",
                  c.ev("(function(){var o=document.getElementById('pv-open');return !!o&&/photo\\.html\\?id=.*back=hierarchy\\.html/.test(o.getAttribute('href'))&&!!document.getElementById('pv-similar')&&!!document.getElementById('pv-close')})()"))
            close_with_esc(c, check, "hierarchy photo preview %s" % tag, ".trow.k-photo")
            # a person's popup, with the relationship form
            c.ev("document.querySelector('.trow.k-person').focus()")
            press(c, "Enter")
            open_popup_ok(c, check, "hierarchy person preview %s" % tag)
            check("hierarchy person preview: provisional note, counts, links to the trees and the relationship form",
                  c.ev("(function(){var t=document.querySelector('.dialog').textContent;return /file name says \\(provisional\\)/.test(t)&&/\\d+ photographs?, \\d+ faces?/.test(t)&&!!document.getElementById('hd-tree')&&!!document.getElementById('hd-family')&&!!document.getElementById('hd-rel')&&!!document.getElementById('hd-browse')})()"))
            c.click("#hd-rel")
            c.wait("document.getElementById('rf-a')", 5, "relationship form")
            open_popup_ok(c, check, "relationship form %s" % tag)
            check("relationship form %s: person A is filled in, name fields are comboboxes, the rule is explained" % tag,
                  c.ev("(function(){var a=document.getElementById('rf-a'),b=document.getElementById('rf-b');return a.value.length>0&&a.getAttribute('role')==='combobox'&&b.getAttribute('role')==='combobox'&&/at least 2 reviewers agree/.test(document.querySelector('.dialog').textContent)&&/Never guess from how faces look/.test(document.querySelector('.dialog').textContent)&&document.querySelectorAll('#rf-kind option').length===4})()"))
            if snap:
                WL.screenshot(c, "%s/relationship_form_1366x768.png" % shots)
            press(c, "Escape")
            c.wait("!document.querySelector('.overlay')", 5, "form closed")
            # state is kept for this tab: out to the photograph page and back
            sel_before = c.ev("window.__hier.selected()")
            c.ev("document.querySelector('.trow.k-photo').focus()")
            press(c, "Enter")
            c.wait("document.getElementById('pv-open')", 5)
            c.goto(base + "/" + c.ev("document.getElementById('pv-open').getAttribute('href')"))
            c.wait("window.__photo && window.__photo.ready()", 15, "photo page")
            check("photo page opened from the hierarchy has a Back link to the hierarchy", c.ev("document.getElementById('btn-back').getAttribute('href')==='hierarchy.html'"))
            c.click("#btn-back")
            c.wait("window.__hier && window.__hier.ready()", 15, "back on hierarchy")
            WL.settle(c, 0.4)
            check("hierarchy %s: coming back restores the open rows and the selection" % tag, c.ev("window.__hier.selected()") not in ("", "root") and c.ev("document.querySelector('.trow.k-photo, .trow.k-person')!==null"), "%s vs %s" % (sel_before, c.ev("window.__hier.selected()")))

            # ------------------------------------------------------------ picture tree
            goto(c, base, "/picturetree.html", "window.__ptree && window.__ptree.ready()")
            m = measure(c)
            bad = problems(m)
            if not inside(c, ".ptstage") or not inside(c, ".pbar"):
                bad.append("the bar or the tree area is outside the window")
            check("picture tree (empty) fits %s" % tag, not bad, "; ".join(bad))
            check("picture tree %s: says to choose a person or a photograph" % tag, "Choose a person or a photograph" in c.ev("document.getElementById('ptmsg').textContent"))
            set_value(c, "#pt-person", people[0])
            c.click("#pt-go")
            c.wait("document.querySelectorAll('#pttree .trow').length>1", 10, "picture tree rows")
            WL.settle(c, 0.4)
            m = measure(c)
            bad = problems(m)
            if not inside(c, ".ptstage"):
                bad.append("tree area outside the window")
            check("picture tree fits %s (the tree scrolls inside its own area)" % tag, not bad, "; ".join(bad))
            rows = c.ev("Array.from(document.querySelectorAll('#pttree .trow')).map(function(r){return {lv:r.getAttribute('aria-level'),t:r.textContent,key:r.getAttribute('data-key')}})")
            n_rows = len(rows)
            check("picture tree %s: root, at most 5 branches and 3 below each (at most 21 rows), each node once" % tag, 1 < n_rows <= 21 and len({r["key"] for r in rows}) == n_rows, str(n_rows))
            check("picture tree %s: every branch says 'looks closer to <the one above> (0.xx)' and has a Proposed/Confirmed tag" % tag,
                  all(("looks closer to" in r["t"] and ("Proposed" in r["t"] or "Confirmed" in r["t"])) for r in rows[1:]) and "Start of the tree" in rows[0]["t"], str(rows[:2]))
            check("picture tree %s: names are provisional, never 'is' or 'related'" % tag,
                  c.ev("(function(){var t=document.getElementById('pttree').innerText;return /file name says \\(provisional\\)/.test(t)&&!/\\b(is the same person|is related|are related)\\b/i.test(t)})()") and "proposals" in c.ev("document.getElementById('ptline').textContent"))
            check("picture tree %s: thumbnails with the names" % tag, c.ev("document.querySelectorAll('#pttree .tthumb').length===%d" % n_rows))
            leak_free("picture tree %s" % tag)
            if snap:
                WL.screenshot(c, "%s/picture_tree_1366x768.png" % shots)
            mouse(c, "#pttree .trow:nth-child(2)")
            open_popup_ok(c, check, "picture tree preview %s" % tag)
            check("picture tree preview: Make this the root of the tree, the trees of this person, the relationship form, Close",
                  c.ev("document.getElementById('pv-centre').textContent==='Make this the root of the tree' && !!document.getElementById('pv-family') && !!document.getElementById('pv-rel') && !!document.getElementById('pv-close') && /file name says \\(provisional\\)/.test(document.querySelector('.dialog').textContent)"),
                  c.ev("document.querySelector('.dialog').textContent.slice(0,300)"))
            old_root = c.ev("window.__ptree.state().root")
            c.click("#pv-centre")
            c.wait("window.__ptree.state().root!==%s && document.querySelectorAll('#pttree .trow').length>1" % json.dumps(old_root), 10, "re-rooted")
            check("picture tree %s: 'Make this the root' re-roots the tree and the address" % tag, c.ev("location.search.indexOf('root=')>=0 && window.__ptree.data().root.center===true"))
            # keyboard
            c.ev("document.querySelector('#pttree .trow').focus()")
            press(c, "ArrowDown")
            check("picture tree keyboard %s: ArrowDown moves to the next branch" % tag, c.ev("document.activeElement.getAttribute('aria-level')==='2'"))
            press(c, "ArrowLeft")
            check("picture tree keyboard %s: ArrowLeft closes a branch or goes to its parent" % tag, c.ev("document.activeElement.getAttribute('aria-level')==='1' || document.activeElement.getAttribute('aria-expanded')==='false'"))
            # a photograph as the root
            c.click("#pt-mode-photo")
            set_value(c, "#pt-photo", cfg["photo_lead"].split()[0])
            c.wait("document.querySelector('.pickitem')", 10, "photo search results")
            check("picture tree %s: photograph search lists thumbnails with names" % tag, c.ev("document.querySelectorAll('.pickitem .pickimg').length>0 && !document.getElementById('pt-results').classList.contains('hidden')"))
            c.click(".pickitem")
            c.wait("window.__ptree.data() && window.__ptree.data().kind==='photo' && document.querySelectorAll('#pttree .trow').length>1", 10, "photo root")
            check("picture tree %s: a photograph as root gives photographs" % tag, c.ev("window.__ptree.data().kind==='photo' && window.__ptree.data().root.children.every(function(x){return x.kind==='photo'})"))
            c.goto(base + "/picturetree.html?root=" + blind_id)
            c.wait("window.__ptree && window.__ptree.ready() && !document.getElementById('ptmsg').classList.contains('hidden')", 10, "blind root")
            check("picture tree for a blind-subset id: 'not available', nothing about it", "not available" in c.ev("document.getElementById('ptmsg').textContent") and blind_id not in c.ev("document.body.innerText"))

            # ------------------------------------------------------------ family tree
            goto(c, base, "/family.html", "window.__family && window.__family.ready()")
            m = measure(c)
            bad = problems(m)
            if not inside(c, ".fampane") or not inside(c, ".famside"):
                bad.append("the picture or the list is outside the window")
            check("family overview fits %s" % tag, not bad, "; ".join(bad))
            check("family overview %s: says relationships are entered by reviewers and never worked out from faces" % tag,
                  "never worked out from how faces look" in c.ev("document.getElementById('famline').textContent") and c.ev("document.querySelectorAll('#fam-people button').length")>=3)
            goto(c, base, "/family.html?root=" + people[0].replace(" ", "%20"), "window.__family && window.__family.ready() && document.querySelector('#fsvg .fnode')")
            m = measure(c)
            bad = problems(m)
            if not inside(c, "#fsvg") or not inside(c, ".famside"):
                bad.append("the picture or the list is outside the window")
            check("family tree fits %s" % tag, not bad, "; ".join(bad))
            check("family tree %s: confirmed and proposed lines are drawn differently (solid vs dashed, tag and label)" % tag,
                  c.ev("(function(){var c=document.querySelector('#fsvg .fedge.confirmed'),p=document.querySelector('#fsvg .fedge.proposed');return !!c&&!!p&&!c.getAttribute('stroke-dasharray')&&!!p.getAttribute('stroke-dasharray')&&c.getAttribute('stroke-width')>p.getAttribute('stroke-width')&&document.querySelector('.flink.confirmed .chip.confirmed').textContent==='Confirmed'&&document.querySelector('.flink.proposed .chip.proposed').textContent==='Proposed'&&/proposed/.test(document.querySelector('.fedgeg.proposed text').textContent)})()"),
                  c.ev("document.getElementById('fsvg').innerHTML.slice(0,300)"))
            check("family tree %s: every line is also in the list and has an accessible name" % tag,
                  c.ev("(function(){var l=document.querySelectorAll('.flink').length,g=document.querySelectorAll('#fsvg .fedgeg');return l===g.length&&l>=3&&Array.from(g).every(function(x){return /is (a|the) (parent|child|spouse|sibling) of/.test(x.getAttribute('aria-label'))})})()"))
            check("family tree %s: generations are rows (a parent is above their child)" % tag,
                  c.ev("(function(){var d=window.__family.data(),y={};document.querySelectorAll('#fsvg .fnode').forEach(function(n){y[n.getAttribute('data-key')]=n.getBoundingClientRect().top});return d.links.filter(function(l){return l.kind==='parent'&&y[l.a]!==undefined&&y[l.b]!==undefined}).every(function(l){return y[l.a]<y[l.b]})})()"))
            check("family tree %s: the note says relationships are never worked out from faces" % tag, "never worked out from how faces look" in c.ev("document.getElementById('famline').textContent"))
            leak_free("family tree %s" % tag)
            if snap:
                WL.screenshot(c, "%s/family_tree_1366x768.png" % shots)
            # a line opens a popup with the status and who agrees
            c.ev("document.querySelector('.flink.proposed').focus()")
            press(c, "Enter")
            open_popup_ok(c, check, "family link popup %s" % tag)
            check("family link popup %s: sentence, status, what is needed, agree / disagree" % tag,
                  c.ev("(function(){var t=document.querySelector('.dialog').textContent;return /is (a|the) (parent|child|spouse|sibling) of/.test(document.getElementById('fl-title').textContent)&&/Proposed/.test(t)&&/needs 2 agreeing reviewers/.test(t)&&!!document.getElementById('fl-close')&&(!!document.getElementById('fl-agree')||!!document.getElementById('fl-remove'))})()"),
                  c.ev("document.querySelector('.dialog').textContent.slice(0,300)"))
            if snap:
                WL.screenshot(c, "%s/family_link_popup_1366x768.png" % shots)
            close_with_esc(c, check, "family link popup %s" % tag, ".flink")
            # a person in the picture
            c.ev("document.querySelector('#fsvg .fnode:not(.root)').focus()")
            press(c, "Enter")
            open_popup_ok(c, check, "family person popup %s" % tag)
            check("family person popup: provisional note and the ways on", c.ev("/file name says \\(provisional\\)/.test(document.querySelector('.dialog').textContent) && !!document.getElementById('fp-centre') && !!document.getElementById('fp-rel')"))
            close_with_esc(c, check, "family person popup %s" % tag, "#fsvg .fnode")

            if not state["mutated"]:
                state["mutated"] = True
                # agree with a relationship that review2 entered: two reviewers agree, so it is confirmed
                before = c.ev("document.querySelectorAll('.flink.confirmed').length")
                c.ev("document.querySelector('.flink.proposed[data-id]').focus()")
                target = c.ev("document.querySelector('.flink.proposed').getAttribute('data-id')")
                press(c, "Enter")
                c.wait("document.getElementById('fl-agree')", 5, "agree button")
                c.click("#fl-agree")
                c.wait("!document.querySelector('.overlay') && document.querySelectorAll('.flink.confirmed').length>%d" % before, 10, "confirmed after agreeing")
                check("family tree: agreeing with another reviewer's proposal confirms it (2 reviewers) and the line turns solid",
                      c.ev("document.querySelector('.flink[data-id=%s]').classList.contains('confirmed')" % json.dumps(target)) and c.ev("document.querySelector('.fedgeg[data-id=%s]').classList.contains('confirmed')" % json.dumps(target)))
                # propose a new relationship with the form
                n_links = c.ev("document.querySelectorAll('.flink').length")
                c.click("#fam-propose")
                c.wait("document.getElementById('rf-a')", 5, "form")
                check("family form: person A is the person whose tree this is", c.ev("document.getElementById('rf-a').value===%s" % json.dumps(people[0])))
                set_value(c, "#rf-b", people[-1])
                c.ev("document.getElementById('rf-kind').value='child'")
                set_value(c, "#rf-note", "family bible")
                c.click("#rf-save")
                c.wait("!document.querySelector('.overlay')", 10, "form saved")
                c.wait("document.querySelectorAll('.flink').length===%d" % (n_links + 1), 10, "new line in the list")
                check("family form: the new relationship is shown as proposed with 1 agreeing reviewer, in the list and in the picture",
                      c.ev("(function(){var l=Array.from(document.querySelectorAll('.flink.proposed')).filter(function(x){return x.textContent.indexOf(%s)>=0});return l.length===1&&/1 agree/.test(l[0].textContent)&&/you entered it/.test(l[0].textContent)&&document.querySelectorAll('#fsvg .fedgeg.proposed').length>=2})()" % json.dumps(people[-1])))
                # an unknown name is refused with a plain message and nothing is saved
                c.click("#fam-propose")
                c.wait("document.getElementById('rf-a')", 5, "form")
                set_value(c, "#rf-b", "Nobody Atall")
                c.click("#rf-save")
                c.wait("/not one of the known names/.test(document.getElementById('rf-status').textContent)", 5, "refused")
                check("family form: a name that is not in the list is refused", c.ev("!!document.querySelector('.overlay')"))
                press(c, "Escape")
                c.wait("!document.querySelector('.overlay')", 5)
                # take back my own entry
                c.ev("Array.from(document.querySelectorAll('.flink')).filter(function(x){return x.textContent.indexOf(%s)>=0})[0].focus()" % json.dumps(people[-1]))
                press(c, "Enter")
                c.wait("document.getElementById('fl-remove')", 5, "remove button")
                c.click("#fl-remove")
                c.wait("!document.querySelector('.overlay') && document.querySelectorAll('.flink').length===%d" % n_links, 10, "removed")
                check("family tree: taking back my entry removes the proposal", True)

            # nothing is inferred: a person with strong 'looks closer to' links but no entered relationship has an empty tree
            goto(c, base, "/family.html?root=" + people[-1].replace(" ", "%20"), "window.__family && window.__family.ready() && document.querySelector('#fsvg .fnode')")
            check("family tree %s: a person without entered relationships shows one person, no lines and says nothing is guessed" % tag,
                  c.ev("document.querySelectorAll('#fsvg .fnode').length===1 && document.querySelectorAll('#fsvg .fedgeg').length===0 && /Nothing is guessed from faces/.test(document.getElementById('fam-empty').textContent)"))
            m = measure(c)
            check("family tree (one person) fits %s" % tag, not problems(m), "; ".join(problems(m)))
            c.goto(base + "/family.html?root=" + canary.replace(" ", "%20"))
            c.wait("/not one of the known names/.test(document.getElementById('famover').textContent)", 10, "unknown family root")
            check("family tree for a name that exists only on blind photographs: 'not one of the known names'", "not one of the known names" in c.ev("document.getElementById('famover').textContent") and canary not in c.ev("document.getElementById('famover').textContent + document.getElementById('famside').textContent"))

    diag = c.diag()
    csp = [d for d in diag if d.startswith("csp")]
    errs = [d for d in diag if not d.startswith("csp")]
    check("no CSP violation on any tree page", not csp, str(csp[:3]))
    check("no script errors on any tree page", not errs, str(errs[:3]))
    return dict(csp_violations=len(csp), page_errors=len(errs))
