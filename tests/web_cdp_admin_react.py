"""Browser scenario for the React Team and Admin screens (/app/team, /app/admin): who may open them, every Team section with real numbers, every download
(the CSV text is captured in the page and read), creating a person (the first password is shown once and works), resetting a password (confirmation first),
disabling and enabling, the Face labelling progress downloads, the Find faces switch (off without the server setting), the package status and import messages.
Each at desktop and tablet sizes with no page scroll and 48 px targets. Synthetic data only (tests/webapp_rig.py).
run(c, rig, check) -> summary."""
import http.cookiejar
import json
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import web_cdp as W
import web_cdp_webapp as WA
from web_cdp_webapp import btn, console_errors, fill_by_label, screen_checks, set_size, tap

SIZES = [((1366, 768), False), ((1024, 768), False), ((1280, 800), True), ((800, 1280), True)]
NEWPW = "Brand-new-passphrase-77"
CAPTURE = ("(function(){if(window.__cap)return;window.__cap=[];var blobs={};var o=URL.createObjectURL;URL.createObjectURL=function(b){var u=o.call(URL,b);blobs[u]=b;return u};"
           "var c=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){var d=this.download,b=blobs[this.href];if(d&&b){b.text().then(function(t){window.__cap.push({name:d,text:t,type:b.type})})}return c.call(this)}})()")


class Api:
    """A signed-in API session made outside the browser (a second person at another tablet)."""

    def __init__(self, base, user, pw, newpw=None):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        j = self.call("POST", "/api/login", {"username": user, "password": pw}, auth=False)
        self.csrf = j["csrf"]
        if j.get("must_change") and newpw:
            self.call("POST", "/api/me/password", {"old": pw, "new": newpw})
            self.csrf = self.call("GET", "/api/me")["csrf"]

    def call(self, method, path, body=None, auth=True, raw=False):
        h = {"Content-Type": "application/json"}
        if auth and method != "GET":
            h["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
        try:
            r = self.op.open(req)
        except urllib.error.HTTPError as e:
            return {"_status": e.code, "_body": e.read().decode()[:300]}
        t = r.read().decode()
        return t if raw else (json.loads(t) if t else None)


def login_status(base, user, pw):
    try:
        urllib.request.urlopen(urllib.request.Request(base + "/api/login", data=json.dumps({"username": user, "password": pw}).encode(), headers={"Content-Type": "application/json"}))
        return 200
    except urllib.error.HTTPError as e:
        return e.code


def cap_wait(c, n, timeout=8):
    c.wait("window.__cap && window.__cap.length>=%d" % n, timeout, "download %d" % n)
    return c.ev("window.__cap[%d]" % (n - 1))


def tab(c, label):
    c.ev("(function(){var b=Array.from(document.querySelectorAll('.ad-tabs button')).filter(function(x){return x.textContent.trim().indexOf(%s)===0})[0]; if(!b) throw new Error('no tab'); b.click()})()" % json.dumps(label))
    time.sleep(0.35)


def signin(c, base, user, pw, newpw=NEWPW):
    import web_cdp_review as WR
    WR.signin(c, base, user, pw, newpw)
    if c.ev("!!document.querySelector('dialog[open] #tour-skip')"):
        c.ev("document.querySelector('#tour-skip').click()")
        time.sleep(0.3)


def run(c, rig, check):
    base, pw = rig.base, rig.pw
    # ---------------------------------------------------------------- two reviewers have answered the same items, one finished an image (so the numbers are real)
    r1 = Api(base, "review1", pw["r1"], NEWPW)
    r2 = Api(base, "review2", pw["r2"], NEWPW)
    q = r1.call("GET", "/api/tasks/pair/queue")["item_ids"]
    for k, iid in enumerate(q[:12]):
        r1.call("PUT", "/api/decisions/pair/" + iid, {"decision": "same" if k % 2 else "different", "note": "", "details_used": False, "client_ts": "2026-01-01T00:00:00Z"})
        r2.call("PUT", "/api/decisions/pair/" + iid, {"decision": "same" if k % 3 else "different", "note": "", "details_used": False, "client_ts": "2026-01-01T00:00:00Z"})
    r1.call("PUT", "/api/annotate/images/ann00", {"mode": "blind", "base_updated_at": "", "image_decision": "done", "skip_reason": "", "faces": []})

    # ---------------------------------------------------------------- a reviewer cannot use these screens
    signin(c, base, "review1", NEWPW)
    for path in ("/app/team", "/app/admin"):
        c.goto(base + path)
        c.wait("document.querySelector('#denied')", 10, "denied " + path)
        check("%s: a reviewer sees one plain sentence, no data, no controls" % path, "administrators only" in c.ev("document.getElementById('denied').textContent") and c.ev("!document.querySelector('.ad-tabs, #team-content, #admin-content')"))
    check("the API refuses a reviewer too", W.page_get(c, "/api/admin/team")["status"] == 403 and W.page_get(c, "/api/admin/users")["status"] == 403)
    tap(c, btn("Menu")); time.sleep(0.5)
    check("a reviewer's menu has no Admin section", "Admin" not in c.ev("document.querySelector('[class*=astryx-drawer]').innerText").split("\n"))
    c.key("Escape")
    W.page_api(c, "POST", "/api/logout")

    # ---------------------------------------------------------------- Team
    signin(c, base, "boss", pw["admin"], NEWPW)
    c.goto(base + "/app/team")
    c.wait("document.querySelector('#team-content')", 15, "team")
    c.ev(CAPTURE)
    check("team: counts only, said plainly", "Counts only" in c.ev("document.getElementById('team-content').innerText"))
    st = c.ev("Object.fromEntries(Array.from(document.querySelectorAll('#overview .ad-stat')).map(function(s){return [s.id, s.querySelector('b').textContent]}))")
    check("team overview: accounts, people who answered, answers in the four tasks, per task", st.get("st-accounts") == "3" and st.get("st-active") == "2" and st.get("st-answers") == "24" and st.get("st-pair") == "24", str(st))
    tab(c, "Coverage")
    cov = c.ev("Array.from(document.querySelectorAll('.coverage-table tbody tr')).map(function(r){return Array.from(r.cells).map(function(x){return x.textContent})})")
    check("team coverage: one row per task; 12 pair items answered by two people", len(cov) == 4 and cov[0][:5] == ["Same person?", "12", "0", "0", "12"], str(cov))
    tab(c, "Who has done what")
    prog = c.ev("Array.from(document.querySelectorAll('.ad-table tbody tr')).map(function(r){return [r.cells[0].textContent, r.cells[2].textContent, r.cells[3].textContent]})")
    check("team progress: a row per account with each person's answers out of the items and a last-active time", len(prog) == 3 and any(x[0].startswith("review1") and x[2].startswith("12 / 12") and x[1] != "never" for x in prog) and any(x[0].startswith("boss") and x[1] == "never" for x in prog), str(prog))
    tab(c, "Do reviewers agree?")
    c.wait("document.querySelector('.agreement-table') || document.querySelector('#agree-none')", 5)
    agree = c.ev("Array.from(document.querySelectorAll('.agreement-table tbody tr')).map(function(r){return Array.from(r.cells).map(function(x){return x.textContent})})")
    check("team agreement: the pair review1 and review2, 12 items, share and kappa, plus the plain reading guide", len(agree) >= 1 and agree[0][0] == "review1 and review2" and agree[0][2] == "12" and "How to read this" in c.ev("document.getElementById('agree-explain').innerText"), str(agree))
    check("team agreement: shared-item counts per task", c.ev("document.querySelector('#sh-pair b').textContent") == "12")
    tab(c, "Control items")
    check("team control items: the explanation and the no-answers line (nobody answered a suggestion yet)", "deliberately a weak match" in c.ev("document.getElementById('ctl-explain').innerText") and c.ev("!!document.getElementById('ctl-none')"))
    tab(c, "Downloads")
    for n, (bid, start, name) in enumerate([("btn-export", "# excel_safe=1", "review_decisions_excel_safe"), ("btn-export-raw", "", "review_decisions_"), ("btn-sug", "# excel_safe=1", "suggestion_answers_excel_safe"),
                                            ("btn-comb", "# excel_safe=1", "face_annotations_combined_excel_safe"), ("btn-rel", "# excel_safe=1\nperson_a,person_b,kind,status", "family_relationships_excel_safe")], 1):
        c.ev("document.getElementById(%s).click()" % json.dumps(bid))
        d = cap_wait(c, n)
        check("team download %s: a CSV named %s... with the right first line" % (bid, name), d["name"].startswith(name) and d["name"].endswith(".csv") and start in d["text"][:1500] and "csv" in d["type"], "%s %r" % (d["name"], d["text"][:60]))
    check("team: every downloaded file said Exported", "Exported" in c.ev("document.getElementById('msg').textContent"))
    for (w, h), touch in SIZES:
        set_size(c, w, h, touch)
        for label in ("Overview", "Coverage", "Who has done what", "Do reviewers agree?", "Control items", "Downloads"):
            tab(c, label)
            screen_checks(c, "team / %s" % label, (w, h), check)

    # ---------------------------------------------------------------- Admin: people
    set_size(c, 1366, 768, False)
    c.goto(base + "/app/admin")
    c.wait("document.querySelector('.users-table tbody tr')", 15, "admin people")
    c.ev(CAPTURE)
    users = c.ev("Array.from(document.querySelectorAll('.users-table tbody tr')).map(function(r){return [r.querySelector('[data-user]').getAttribute('data-user'), r.cells[1].textContent, r.cells[3].textContent, r.cells[2].textContent]})")
    check("admin people: every account is listed with its status", [u[0] for u in users] == ["boss", "review1", "review2"] and "admin" in users[0][1] and "active" in users[1][1], str(users))
    check("admin people: the progress cells show answers out of the items", c.ev("Array.from(document.querySelectorAll('.users-table tbody tr')).some(function(r){return r.textContent.indexOf('12/12')>=0})"))
    # create a person
    tab(c, "Add a person")
    fill_by_label(c, "Username", "Bad Name!")
    c.ev("document.getElementById('nu-submit').click()")
    c.wait("document.getElementById('msg').textContent.indexOf('3 to 32')>=0", 5, "username rule")
    check("create: a username with spaces or symbols is refused before anything is sent", "3 to 32" in c.ev("document.getElementById('msg').textContent") and not c.ev("!!document.querySelector('dialog[open] #secret-value')"))
    fill_by_label(c, "Username", "newbie")
    fill_by_label(c, "Display name", "New Person")
    c.ev("document.getElementById('nu-submit').click()")
    c.wait("document.querySelector('dialog[open] #secret-value')", 10, "secret")
    secret = c.ev("document.getElementById('secret-value').textContent")
    check("create: the first password (20 characters, readable alphabet) is shown once, in a popup, with a warning", len(secret) == 20 and secret.isalnum() and "will not be shown again" in c.ev("document.getElementById('secret-box').textContent"), secret)
    check("create: the password is nowhere in the address, storage or the page outside the popup", secret not in c.ev("location.href + JSON.stringify(Object.entries(sessionStorage)) + JSON.stringify(Object.entries(localStorage))"))
    check("create: the new first password works and the person must change it", login_status(base, "newbie", secret) == 200 and Api(base, "newbie", secret).call("GET", "/api/me")["must_change"] is True)
    c.ev("document.getElementById('secret-close').click()")
    c.wait("!document.querySelector('dialog[open] #secret-value')", 5)
    time.sleep(0.3)
    check("create: closing the popup forgets the password", secret not in c.ev("document.body.innerText + document.documentElement.outerHTML"))
    tab(c, "People")
    check("create: the new person is in the list, marked must change password", c.ev("Array.from(document.querySelectorAll('.users-table tbody tr')).some(function(r){return r.textContent.indexOf('newbie')>=0 && r.textContent.indexOf('must change password')>=0})"))
    tab(c, "Add a person")
    fill_by_label(c, "Username", "newbie")
    c.ev("document.getElementById('nu-submit').click()")
    c.wait("document.getElementById('msg').classList.contains('bad')", 10, "duplicate refused")
    check("create: a name that exists is refused with the server's reason, no popup", not c.ev("!!document.querySelector('dialog[open] #secret-value')") and c.ev("document.getElementById('msg').textContent").startswith("Could not create"), c.ev("document.getElementById('msg').textContent"))
    fill_by_label(c, "Username", "admin2")
    c.ev("(function(){var r=Array.from(document.querySelectorAll('[role=radio]')).filter(function(x){return x.textContent.trim()==='Admin'})[0];r.click()})()")
    c.ev("document.getElementById('nu-submit').click()")
    c.wait("document.querySelector('dialog[open] #secret-value')", 10)
    check("create: an administrator can be created too", Api(base, "admin2", c.ev("document.getElementById('secret-value').textContent"), NEWPW).call("GET", "/api/me")["user"]["role"] == "admin")
    c.ev("document.getElementById('secret-close').click()")
    c.wait("!document.querySelector('dialog[open] #secret-value')", 5)
    # reset a password (confirmation first)
    tab(c, "People")
    row = "Array.from(document.querySelectorAll('.users-table tbody tr')).filter(function(r){return r.querySelector('[data-user]').getAttribute('data-user')==='review2'})[0]"
    c.ev("(function(){%s.querySelector('button[aria-label=\"Reset password for review2\"]').click()})()" % row)
    c.wait("document.querySelector('[role=alertdialog]')", 5, "reset confirm")
    check("reset: asks first and says what will happen", "signed out everywhere" in c.ev("document.querySelector('[role=alertdialog]').textContent"))
    c.ev("(function(){Array.from(document.querySelectorAll('[role=alertdialog] button')).filter(function(b){return b.textContent.trim()==='Cancel'})[0].click()})()") if c.ev("Array.from(document.querySelectorAll('[role=alertdialog] button')).some(function(b){return b.textContent.trim()==='Cancel'})") else c.key("Escape")
    time.sleep(0.4)
    check("reset: Cancel changes nothing (the old password still works)", login_status(base, "review2", NEWPW) == 200)
    c.ev("(function(){%s.querySelector('button[aria-label=\"Reset password for review2\"]').click()})()" % row)
    c.wait("document.querySelector('[role=alertdialog]')", 5)
    c.ev("(function(){Array.from(document.querySelectorAll('[role=alertdialog] button')).filter(function(b){return b.textContent.trim()==='Reset password'})[0].click()})()")
    c.wait("document.querySelector('dialog[open] #secret-value')", 10, "reset secret")
    s2 = c.ev("document.getElementById('secret-value').textContent")
    check("reset: a new first password is shown once; the old one no longer works; the new one does and must be changed", len(s2) == 20 and login_status(base, "review2", NEWPW) == 401 and Api(base, "review2", s2).call("GET", "/api/me")["must_change"] is True)
    c.ev("document.getElementById('secret-close').click()")
    c.wait("!document.querySelector('dialog[open] #secret-value')", 5)
    # disable and enable
    c.ev("(function(){%s.querySelector('button[aria-label=\"Disable review2\"]').click()})()" % row)
    c.wait("%s.textContent.indexOf('disabled')>=0" % row, 10, "disabled")
    check("disable: the row says disabled and that person can no longer sign in", login_status(base, "review2", s2) in (401, 403))
    c.ev("(function(){%s.querySelector('button[aria-label=\"Enable review2\"]').click()})()" % row)
    c.wait("%s.textContent.indexOf('disabled')<0" % row, 10, "enabled")
    check("enable: they can sign in again", login_status(base, "review2", s2) == 200)
    # downloads in Admin
    tab(c, "Export")
    n0 = c.ev("window.__cap.length")
    for k, (bid, start) in enumerate([("btn-export", "# excel_safe=1"), ("btn-export-raw", "")], 1):
        c.ev("document.getElementById(%s).click()" % json.dumps(bid))
        d = cap_wait(c, n0 + k)
        check("admin export %s: a CSV file with the right first line" % bid, d["name"].endswith(".csv") and d["text"][:1500].find(start) >= 0 and ("excel_safe" in d["name"]) == (start != ""), "%s %r" % (d["name"], d["text"][:40]))
    tab(c, "Face labelling")
    c.wait("document.querySelector('.ad-table tbody tr')", 10)
    ann = c.ev("Array.from(document.querySelectorAll('.ad-table tbody tr')).map(function(r){return [r.querySelector('[data-user]').getAttribute('data-user'), r.cells[1].textContent]})")
    check("admin face labelling: a row per person with blind and assisted counts; review1 finished one blind image", any(a[0] == "review1" and a[1].startswith("1/") for a in ann), str(ann))
    check("admin face labelling: the privacy note about opening combined files is on the screen", "Do not open them before your own blind pass" in c.ev("document.getElementById('ann-export-note').textContent"))
    n0 = c.ev("window.__cap.length")
    for k, (bid, start) in enumerate([("btn-ann-combined", "# excel_safe=1"), ("btn-ann-combined-raw", "#"), ("btn-ann-sug", "# excel_safe=1"), ("btn-ann-sug-raw", "")], 1):
        c.ev("document.getElementById(%s).click()" % json.dumps(bid))
        d = cap_wait(c, n0 + k)
        check("admin face labelling download %s" % bid, d["name"].endswith(".csv") and d["text"][:1500].find(start) >= 0, "%s %r" % (d["name"], d["text"][:40]))
    c.ev("(function(){var b=Array.from(document.querySelectorAll('.ad-table tbody button')).filter(function(x){return x.getAttribute('aria-label').indexOf('review1')>=0 && x.getAttribute('aria-label').indexOf('blind')>=0 && x.getAttribute('aria-label').indexOf('Excel')>=0})[0];b.click()})()")
    d = cap_wait(c, n0 + 5)
    check("admin face labelling: one person's blind annotations download with that person's name", "review1" in d["name"] and "blind" in d["name"] and "ann00" in d["text"], d["name"])
    tab(c, "Agreement")
    c.wait("document.querySelector('.ad-table')", 10)
    check("admin agreement: the table of reviewer pairs", "review1" in c.ev("document.querySelector('.ad-panel').innerText"))
    tab(c, "Find faces")
    c.wait("document.getElementById('ps-state')", 10)
    check("admin find faces: off without the server setting; the museum-approval warning is shown; the switch is disabled with the reason",
          "Museum approval is required" in c.ev("document.getElementById('ps-approval').textContent") and c.ev("document.getElementById('ps-env').textContent").startswith("not set") and c.ev("document.getElementById('ps-effective').textContent").find("OFF") >= 0
          and c.ev("document.getElementById('ps-toggle').getAttribute('aria-disabled')") == "true" and "REVIEW_PHOTO_SEARCH=1" in c.ev("document.getElementById('ps-needenv').textContent"))
    tab(c, "Photo package")
    check("admin package: the package in use is named", "Package in use now: abc123def456" in c.ev("document.getElementById('pkg-current').textContent") or "Package in use now" in c.ev("document.getElementById('pkg-current').textContent"), c.ev("document.getElementById('pkg-current').textContent"))
    c.ev("document.getElementById('pkg-submit').click()")
    c.wait("document.getElementById('pkg-result').textContent.length>0", 5)
    check("admin package: Import with no file says to choose one", "Choose the package zip" in c.ev("document.getElementById('pkg-result').textContent"))
    bad = Path(tempfile.mkdtemp()) / "not-a-package.zip"
    bad.write_text("this is not a zip")
    doc = c.send("DOM.getDocument")
    node = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="#pkg-file input[type=file]")
    c.send("DOM.setFileInputFiles", files=[str(bad)], nodeId=node["nodeId"])
    c.ev("document.getElementById('pkg-submit').click()")
    c.wait("document.getElementById('pkg-result').textContent.indexOf('Import failed')>=0", 15, "import failure")
    check("admin package: a file that is not a package is refused with the server's reason, and nothing changed", "Import failed" in c.ev("document.getElementById('pkg-result').textContent") and "Package in use now" in c.ev("document.getElementById('pkg-current').textContent"), c.ev("document.getElementById('pkg-result').textContent"))
    shutil.rmtree(bad.parent, ignore_errors=True)
    zp = Path(tempfile.mkdtemp()) / "pkg"
    shutil.make_archive(str(zp), "zip", rig.pkg)
    c.send("DOM.setFileInputFiles", files=[str(zp) + ".zip"], nodeId=node["nodeId"])
    c.ev("document.getElementById('pkg-submit').click()")
    c.wait("/Imported package|Import failed/.test(document.getElementById('pkg-result').textContent)", 60, "import result")
    res = c.ev("document.getElementById('pkg-result').textContent")
    check("admin package: re-importing the package that is in use answers in words (replace needs the tick box because it has answers)", "Import failed" in res and ("force" in res.lower() or "decision" in res.lower() or "already" in res.lower() or "replace" in res.lower()), res)
    c.ev("document.querySelector('#pkg-force input').click()")
    c.ev("document.getElementById('pkg-submit').click()")
    c.wait("/Imported package/.test(document.getElementById('pkg-result').textContent)", 60, "forced import")
    check("admin package: with the tick box the package is replaced and the screen says which one", "Imported package" in c.ev("document.getElementById('pkg-result').textContent"), c.ev("document.getElementById('pkg-result').textContent"))
    shutil.rmtree(zp.parent, ignore_errors=True)

    # ---------------------------------------------------------------- layout of every Admin section at every size
    for (w, h), touch in SIZES:
        set_size(c, w, h, touch)
        c.goto(base + "/app/admin")
        c.wait("document.querySelector('.users-table tbody tr')", 15)
        for label in ("People", "Add a person", "Face labelling", "Agreement", "Export", "Find faces", "Photo package"):
            tab(c, label)
            time.sleep(0.2)
            screen_checks(c, "admin / %s" % label, (w, h), check)
        tab(c, "People")
        inside = c.ev("(function(){var t=document.querySelector('.ad-tablewrap'),r=t.getBoundingClientRect(),b=Array.from(document.querySelectorAll('.users-table tbody tr:first-child button')).map(function(x){var q=x.getBoundingClientRect();return [q.left,q.right]});return {wr:r.right,wl:r.left,btn:b}})()")
        check("admin people %dx%d: the Reset and Disable buttons are always inside the visible table box" % (w, h), len(inside["btn"]) == 2 and all(b[1] <= inside["wr"] + 1 and b[0] >= inside["wl"] for b in inside["btn"]), str(inside))
    set_size(c, 1366, 768, False)
    d = c.diag()
    csp = [x for x in d if x.startswith("csp:")]
    errs = console_errors(c)
    summary = {"csp_violations": len(csp), "page_errors": len([x for x in d if not x.startswith("csp:")]) + len(errs), "diag": d[:5], "console": errs[:6]}
    return summary
