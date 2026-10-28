"""Minimal Chrome DevTools Protocol driver (headless Chrome + the `websocket` package) and the browser scenario shared by
tests/test_web_chrome_fake.py (fake API server) and tests/test_web_e2e.py (real review_server).
Why CDP and not the dump-dom harness used for the offline page: the web pages run under a strict CSP (no inline script), so
a harness cannot be injected into the page; CDP drives the real page from outside and listens for securitypolicyviolation."""
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
HOSTILE = '<img src=x onerror="window.__xss=1">'
HOSTILE2 = '"><script>window.__xss=2</script>'

# installed before any page script runs, on every navigation; results kept in sessionStorage so they survive page changes
INIT_JS = r"""
(function(){
  function add(kind, msg){ try { var a = JSON.parse(sessionStorage.getItem('__diag')||'[]'); a.push(kind+': '+msg); sessionStorage.setItem('__diag', JSON.stringify(a)); } catch(e){} }
  document.addEventListener('securitypolicyviolation', function(e){ add('csp', e.violatedDirective+' '+e.blockedURI); });
  window.addEventListener('error', function(e){ add('error', e.message); });
  window.addEventListener('unhandledrejection', function(e){ add('rejection', String(e.reason && e.reason.message || e.reason)); });
})();
"""


class Chrome:
    def __init__(self, size=(1200, 900), profile=None):
        import websocket  # websocket-client
        self._tmp = tempfile.TemporaryDirectory()
        prof = profile or self._tmp.name
        self.proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--remote-debugging-port=0", "--remote-allow-origins=*",
                                      "--user-data-dir=" + str(prof), "--window-size=%d,%d" % size, "--hide-scrollbars", "--no-first-run", "about:blank"],
                                     stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
        port = None
        t0 = time.time()
        while time.time() - t0 < 30:
            line = self.proc.stderr.readline()
            m = re.search(r"ws://127\.0\.0\.1:(\d+)/", line or "")
            if m:
                port = m.group(1)
                break
        if port is None:
            raise RuntimeError("Chrome did not start")
        targets = json.loads(urllib.request.urlopen("http://127.0.0.1:%s/json/list" % port).read())
        page = [t for t in targets if t["type"] == "page"][0]
        self.ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=60, max_size=None)
        self.n = 0
        self.events = []
        for m in ("Page.enable", "Runtime.enable", "Network.enable", "Log.enable"):
            self.send(m)
        self.send("Page.addScriptToEvaluateOnNewDocument", source=INIT_JS)

    def send(self, method, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("%s: %s" % (method, msg["error"]))
                return msg.get("result", {})
            self.events.append(msg)

    def pump(self, seconds=0.0):
        """Read pending events for a short while."""
        self.ws.settimeout(max(seconds, 0.01))
        try:
            while True:
                self.events.append(json.loads(self.ws.recv()))
        except Exception:
            pass
        finally:
            self.ws.settimeout(60)

    def ev(self, expr, await_=False):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=await_)
        if "exceptionDetails" in r:
            raise RuntimeError("JS error in %r: %s" % (expr[:80], json.dumps(r["exceptionDetails"])[:300]))
        return r["result"].get("value")

    def goto(self, url, wait=True):
        self.send("Page.navigate", url=url)
        if wait:
            self.wait("document.readyState==='complete'", 20)
            time.sleep(0.15)

    def wait(self, cond, timeout=10, msg=None):
        t0 = time.time()
        last = None
        while time.time() - t0 < timeout:
            try:
                last = self.ev("(function(){try{return !!(%s)}catch(e){return false}})()" % cond)
            except RuntimeError:
                last = False
            if last:
                return True
            time.sleep(0.05)
        try:
            ctx = "url=%s text=%r diag=%s" % (self.ev("location.href"), self.ev("document.body.innerText.slice(-300)"), self.diag()[-5:])
        except Exception:
            ctx = ""
        raise AssertionError("timeout waiting for: %s %s %s" % (msg or "", cond, ctx))

    def key(self, k):
        text = k if len(k) == 1 else ""
        code = {"ArrowRight": 39, "ArrowLeft": 37}.get(k, ord(k.upper()) if len(k) == 1 else 0)
        for t in ("keyDown", "keyUp"):
            p = dict(type=t, key=k, windowsVirtualKeyCode=code)
            if t == "keyDown" and text:
                p["text"] = text
            self.send("Input.dispatchKeyEvent", **p)

    def type_into(self, sel, text):
        self.ev("(function(){var e=document.querySelector(%s);e.focus();e.value=%s;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));})()" % (json.dumps(sel), json.dumps(text)))

    def click(self, sel):
        self.ev("document.querySelector(%s).click()" % json.dumps(sel))

    def set_offline(self, off):
        self.send("Network.emulateNetworkConditions", offline=off, latency=0, downloadThroughput=-1, uploadThroughput=-1)

    def diag(self):
        v = self.ev("sessionStorage.getItem('__diag')")
        return json.loads(v) if v else []

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except Exception:
            self.proc.kill()
        self._tmp.cleanup()


def page_api(c, method, path, body=None):
    """Call the API from inside the page with its own cookies and CSRF token (what the page itself would do)."""
    js = ("(async()=>{const me=await (await fetch('/api/me',{credentials:'same-origin'})).json();"
          "const r=await fetch(%s,{method:%s,credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':me.csrf},body:%s});"
          "const t=await r.text();let j=null;try{j=JSON.parse(t)}catch(e){}return {status:r.status,json:j,text:t.slice(0,2000)};})()"
          % (json.dumps(path), json.dumps(method), json.dumps(json.dumps(body)) if body is not None else "undefined"))
    return c.ev(js, True)


def page_get(c, path):
    return c.ev("(async()=>{const r=await fetch(%s,{credentials:'same-origin'});const t=await r.text();let j=null;try{j=JSON.parse(t)}catch(e){}return {status:r.status,json:j,text:t};})()" % json.dumps(path), True)


def login(c, base, user, pw, expect_forced=False):
    c.goto(base + "/login.html")
    c.type_into("#username", user)
    c.type_into("#password", pw)
    c.click("#login-submit")


def login_home(c, base, user, pw, newpw):
    """Sign in; if the account must change its password first (as on a fresh account), do that. Ends on home.html, loaded."""
    login(c, base, user, pw)
    c.wait("location.pathname.endsWith('home.html') || location.pathname.endsWith('password.html')", 15)
    if c.ev("location.pathname").endswith("password.html"):
        c.wait("!document.getElementById('forced').classList.contains('hidden')", 10)
        c.type_into("#old", pw); c.type_into("#new1", newpw); c.type_into("#new2", newpw); c.click("#pw-submit")
        c.wait("location.pathname.endsWith('home.html')", 15)
    c.wait("window.__home && window.__home.overview()", 15)


def dismiss_tour(c):
    """The first visit to Home opens the quick tour; close it the way a person would."""
    if c.ev("!!document.querySelector('.overlay')"):
        c.click("#tour-skip")
        c.wait("!document.querySelector('.overlay')", 5)


def login_through(c, base, user, pw, newpw):
    """Sign in (see login_home), then open the review page. Ends on review.html, ready."""
    login_home(c, base, user, pw, newpw)
    dismiss_tour(c)
    c.goto(base + "/review.html")
    c.wait("window.__review && window.__review.ready()", 15)


def saved_ok(c, timeout=10):
    c.wait("document.querySelector('#savebox') && document.querySelector('#savebox').textContent==='All answers saved'", timeout, "saved indicator")


def csp_canary(c, base, check):
    """Proves the violation listener works: an inline script must be blocked and counted; then the counter is reset."""
    c.goto(base + "/login.html")
    c.ev("(function(){var s=document.createElement('script');s.textContent='window.__inline_ran=1';document.body.appendChild(s);var d=document.createElement('div');d.setAttribute('style','color:red');document.body.appendChild(d);})()")
    time.sleep(0.3)
    d = c.diag()
    check("canary: inline script blocked by CSP", c.ev("window.__inline_ran===undefined"))
    check("canary: violation listener sees it", any(x.startswith("csp: script-src") for x in d), str(d))
    c.ev("sessionStorage.removeItem('__diag')")


def run_scenario(c, base, cfg, check):
    """cfg: admin=(user,pw), r1=(user,initial_pw), r2=(user,pw_or_None), newpw, hostile_display (bool: some user has a hostile display name),
    expect_multi (bool). check(name, ok, detail='') records an assertion."""
    A, R1 = cfg["admin"], cfg["r1"]
    newpw = cfg["newpw"]

    # ---- login page: wrong password, generic message, field cleared
    c.goto(base + "/login.html")
    check("login: banner on page", "Private museum collection - do not share outside the team." in c.ev("document.getElementById('banner').textContent"))
    login(c, base, R1[0], "wrong-password-xyz")
    c.wait("document.querySelector('#login-error').textContent.length>0")
    check("login: wrong password message", c.ev("document.querySelector('#login-error').textContent") == "Username or password is not correct.")
    check("login: still on login page, password cleared", c.ev("location.pathname").endswith("login.html") and c.ev("document.querySelector('#password').value") == "")
    check("login: no secret in URL", "wrong-password" not in c.ev("location.href"))
    # unauthenticated target is kept
    c.goto(base + "/review.html")
    c.wait("location.pathname.endsWith('login.html')")
    check("401 redirect keeps next", "next=%2Freview.html" in c.ev("location.search"), c.ev("location.search"))

    # ---- forced password change
    login(c, base, R1[0], R1[1])
    c.wait("location.pathname.endsWith('password.html')", 15)
    check("forced change: lands on password page", True)
    c.wait("!document.getElementById('forced').classList.contains('hidden')")
    check("forced change: notice shown, no cancel", c.ev("document.getElementById('pw-cancel').classList.contains('hidden')"))
    c.type_into("#old", R1[1]); c.type_into("#new1", "short"); c.type_into("#new2", "short"); c.click("#pw-submit")
    check("password: too short rejected", "12" in c.ev("document.querySelector('#pw-error').textContent"))
    c.type_into("#old", R1[1]); c.type_into("#new1", newpw); c.type_into("#new2", newpw + "x"); c.click("#pw-submit")
    check("password: mismatch rejected", "not the same" in c.ev("document.querySelector('#pw-error').textContent"))
    c.type_into("#old", "not-my-old-password-1"); c.type_into("#new1", newpw); c.type_into("#new2", newpw); c.click("#pw-submit")
    c.wait("document.querySelector('#pw-error').textContent.length>0 && document.querySelector('#pw-error').textContent.indexOf('not the same')<0 && document.querySelector('#pw-error').textContent.indexOf('12')<0", 10)
    check("password: wrong current password message", "incorrect" in c.ev("document.querySelector('#pw-error').textContent").lower(), c.ev("document.querySelector('#pw-error').textContent"))
    c.type_into("#old", R1[1]); c.type_into("#new1", newpw); c.type_into("#new2", newpw); c.click("#pw-submit")
    c.wait("location.pathname.endsWith('home.html')", 15)
    check("password: changed, continues to the home page", True)
    c.wait("window.__home && window.__home.overview()", 15)
    c.wait("document.querySelector('.overlay')", 10, "quick tour on the first visit")
    check("home: the quick tour opens on the first visit", c.ev("document.querySelector('.overlay h2').textContent") == "Welcome")
    c.click("#tour-skip")
    c.wait("!document.querySelector('.overlay')", 5)
    for _ in range(50):  # the preference is saved in the background
        if page_get(c, "/api/overview")["json"]["prefs"]["intro_done"]:
            break
        time.sleep(0.1)
    check("home: the tour was dismissed on the server", page_get(c, "/api/overview")["json"]["prefs"]["intro_done"] is True)

    # ---- review page
    c.goto(base + "/review.html")
    c.wait("window.__review && window.__review.ready()", 15)
    c.wait("document.getElementById('nav-user')", 10, "navigation")
    tabs = c.ev("Array.from(document.querySelectorAll('.tab')).map(t=>t.textContent)")
    check("review: 4 task tabs (Browse and Graph have their own pages)", len(tabs) == 4, str(tabs))
    check("review: no admin link for reviewer", c.ev("!document.querySelector('[data-key=admin]') && !document.querySelector('[data-key=team]')"))
    check("review: the current task is highlighted in the navigation", c.ev("document.querySelector('#nav-links a[aria-current=page]').textContent") == "Same person?")
    check("review: banner", "do not share" in c.ev("document.getElementById('banner').textContent"))
    c.wait("document.querySelector('.pairrow img')")
    check("pair: default view shows no score/provenance", c.ev("!/score|sug_|control/i.test(document.getElementById('main').innerText)"))
    check("pair: two face crops", c.ev("document.querySelectorAll('.pairrow img').length") == 2)
    ids = []
    for k, want in (("s", "same"), ("d", "different"), ("c", "cant_tell"), ("k", "skip")):
        cur = c.ev("(function(){var r=__review;return r.queue('pair')[r.cur().pair]})()")
        ids.append(cur)
        c.key(k)
        c.wait("__review.state().decisions['pair|%s'] && __review.state().decisions['pair|%s'].decision==%s" % (cur, cur, json.dumps(want)), 5, "decision " + want)
        c.wait("document.querySelector('.pairrow img') && __review.cur().pair!==undefined", 5)
        time.sleep(0.1)
    saved_ok(c)
    q = page_get(c, "/api/tasks/pair/queue")["json"]
    check("pair: 4 decisions on the server", [q["decisions"][i]["decision"] for i in ids] == ["same", "different", "cant_tell", "skip"], str(q["decisions"]))
    # note with hostile text + undo
    nid = c.ev("(function(){var r=__review;return r.queue('pair')[r.cur().pair]})()")
    c.key("n")
    c.wait("document.getElementById('note') && document.querySelector('.overlay')", 5, "note popup")
    c.type_into("#note", HOSTILE)
    c.key("Escape")
    c.wait("!document.querySelector('.overlay')", 5, "note popup closed by Escape")
    check("note: text kept after the popup closed", c.ev("(function(){var r=__review;return document.getElementById('btn-note').textContent})()") == "Note")
    c.click("#btn-different")
    saved_ok(c)
    q = page_get(c, "/api/tasks/pair/queue")["json"]
    check("pair: hostile note stored verbatim", q["decisions"][nid]["note"] == HOSTILE)
    c.key("z")
    c.wait("!__review.state().decisions['pair|%s']" % nid)
    saved_ok(c)
    q = page_get(c, "/api/tasks/pair/queue")["json"]
    check("undo: decision removed on the server", nid not in q["decisions"])
    check("undo: back on that item", c.ev("(function(){var r=__review;return r.queue('pair')[r.cur().pair]})()") == nid)
    # details toggle logs details_used
    c.key("i")
    c.wait("document.querySelector('.details')")
    c.wait("/score|Similarity/i.test(document.querySelector('.details').innerText)", 5, "details lines")
    check("details: shown on demand", True)
    c.key("s")
    saved_ok(c)
    q = page_get(c, "/api/tasks/pair/queue")["json"]
    check("details: details_used recorded", q["decisions"][nid]["details_used"] in (1, True), str(q["decisions"][nid]))
    # label
    c.click("#tab-label")
    c.wait("document.querySelector('.bigname')")
    lab = c.ev("__review.queue('label')")
    nm = c.ev("document.querySelector('.bigname b').textContent")
    check("label: file name shown as text", len(nm) > 0)
    c.type_into("#corrected", HOSTILE2)
    c.click("#btn-wrong")
    c.wait("Object.keys(__review.state().decisions).some(k=>k.indexOf('label|')===0)")
    saved_ok(c)
    q = page_get(c, "/api/tasks/label/queue")["json"]
    wrongs = [v for v in q["decisions"].values() if v["decision"] == "wrong"]
    check("label: wrong + hostile corrected name stored verbatim", len(wrongs) == 1 and wrongs[0]["corrected_name"] == HOSTILE2, str(wrongs))
    c.key("y")  # next item: correct
    c.wait("Object.values(__review.state().decisions).some(d=>d.task==='label' && d.decision==='correct') || document.querySelector('#msg').className.indexOf('bad')>=0", 5)
    if cfg.get("expect_multi"):
        # find a multi-face label item and require a face pick
        multi = [i for i in lab if len(page_get(c, "/api/browse/images/" + i)["json"]["image"]["faces"]) > 1]
        check("label: a multi-face item exists", len(multi) >= 1)
        c.ev("(function(){var r=__review;r.cur().label=r.queue('label').indexOf(%s);r.setTab('label');})()" % json.dumps(multi[0]))
        c.wait("document.querySelectorAll('.single .box').length>1")
        c.key("y")
        check("label: multi-face 'correct' needs a face", c.ev("document.querySelector('#msg').className.indexOf('bad')>=0"))
        c.key("2")
        check("label: key 2 selects face 2", c.ev("document.querySelectorAll('.single .box.sel').length") == 1)
        c.ev("document.querySelector('.single .box').click()")
        check("label: click selects box 1", c.ev("document.querySelector('.single .box.sel span').textContent") == "1")
        c.key("y")
        c.wait("document.querySelector('#msg').className.indexOf('bad')<0")
    # dup + alias
    c.click("#tab-dup")
    c.wait("document.querySelector('.photos.big img')")
    check("dup: two large photos", c.ev("document.querySelectorAll('.photos.big img').length") == 2)
    for k in ("e", "t"):
        before = c.ev("Object.keys(__review.state().decisions).length")
        c.key(k)
        c.wait("Object.keys(__review.state().decisions).length==%d" % (before + 1), 5, "dup key " + k)
        c.wait("document.querySelector('.photos.big img')", 5)
        time.sleep(0.1)
    c.click("#tab-alias")
    c.wait("document.querySelector('.cols')")
    c.key("s")
    c.wait("Object.values(__review.state().decisions).some(d=>d.task==='alias')")
    saved_ok(c)
    saved_ok(c)
    before = c.ev("(function(){var d=__review.state().decisions,o={};Object.keys(d).forEach(k=>o[k]=d[k].decision+'|'+d[k].note+'|'+d[k].face_id+'|'+d[k].corrected_name);return o})()")
    # photo page: comment and flag popup with hostile text (the old Browse tab is now browse.html and photo.html)
    c.goto(base + "/browse.html")
    c.wait("window.__browse && window.__browse.ready() && document.querySelectorAll('.xcard').length>0", 15)
    c.type_into("#q", cfg.get("search", "img"))
    time.sleep(0.6)
    check("browse: search runs", c.ev("document.querySelectorAll('.xcard').length") >= 1)
    c.ev("document.querySelector('.xcard').click()")
    c.wait("document.getElementById('pv-open')", 10)
    check("browse: a click previews first, 'Open full page' goes on", c.ev("!!document.querySelector('.overlay') && document.getElementById('pv-open').getAttribute('href').indexOf('photo.html?id=')===0"))
    c.click("#pv-open")
    c.wait("window.__photo && window.__photo.ready()", 15)
    c.click("#btn-flag-open")
    c.wait("document.getElementById('comment')", 10)
    c.type_into("#comment", HOSTILE)
    c.click("#btn-comment")
    c.wait("!document.querySelector('.overlay')", 8)
    c.click("#btn-flag-open")
    c.wait("document.getElementById('flagnote')", 10)
    c.type_into("#flagnote", HOSTILE2)
    c.click("#btn-flag")
    c.wait("!document.querySelector('.overlay')", 8)
    cm = page_get(c, "/api/comments")["json"]["comments"]
    check("browse: comment and flag stored verbatim", any(v["comment"] == HOSTILE and v["flag"] and v["flag_note"] == HOSTILE2 for v in cm.values()), str(cm))
    # XSS inert so far
    check("xss: nothing executed", c.ev("window.__xss===undefined"))
    check("xss: hostile text shown as text only", c.ev("document.querySelectorAll('img[src=x], script:not([src])').length") == 0)
    c.click("#btn-flag-open")
    c.wait("document.getElementById('comment')", 10)
    check("xss: comment box shows literal text", c.ev("document.getElementById('comment').value") == HOSTILE)
    c.key("Escape")
    c.wait("!document.querySelector('.overlay')", 5)

    # ---- reload: everything restored
    c.goto(base + "/review.html")
    c.wait("window.__review && window.__review.ready()", 15)
    after = c.ev("(function(){var d=__review.state().decisions,o={};Object.keys(d).forEach(k=>o[k]=d[k].decision+'|'+d[k].note+'|'+d[k].face_id+'|'+d[k].corrected_name);return o})()")
    check("reload: decisions restored identically", before == after and len(before) >= 8, "%d vs %d" % (len(before), len(after)))
    label_t = c.ev("document.getElementById('tab-pair').textContent")
    check("reload: progress shown in tab", re.search(r"\d+/\d+", label_t) is not None and "0/" != label_t.split()[-1][:2], label_t)

    # ---- offline: answers are kept, banner shown, delivered after reconnect
    c.click("#tab-pair")
    c.wait("document.querySelector('.pairrow img')")
    oid = c.ev("(function(){var r=__review;return r.queue('pair')[r.cur().pair]})()")
    c.set_offline(True)
    time.sleep(0.2)
    c.key("d")
    c.wait("__review.state().decisions['pair|%s']" % oid, 5)
    c.wait("document.querySelector('#savebox').textContent.indexOf('Not saved yet')===0", 10, "offline indicator")
    check("offline: banner visible", c.ev("!document.getElementById('offline').classList.contains('hidden')"))
    check("offline: answer kept on screen", c.ev("__review.state().decisions['pair|%s'].decision" % oid) == "different")
    check("offline: pending answer mirrored to sessionStorage", oid in (c.ev("sessionStorage.getItem('museum-review-pending-v1')") or ""))
    check("offline: nothing in localStorage", c.ev("Object.keys(localStorage).length") == 0)
    c.set_offline(False)
    saved_ok(c, 30)
    check("offline: banner gone after reconnect", c.ev("document.getElementById('offline').classList.contains('hidden')"))
    q = page_get(c, "/api/tasks/pair/queue")["json"]
    check("offline: answer delivered after reconnect", q["decisions"].get(oid, {}).get("decision") == "different")
    check("storage: no password or csrf anywhere", not re.search(r"csrf|password|" + re.escape(newpw), c.ev("JSON.stringify([sessionStorage,localStorage])"), re.I))

    # ---- non-admin cannot see admin controls
    c.goto(base + "/admin.html")
    c.wait("!document.getElementById('denied').classList.contains('hidden')", 10)
    check("admin page: denied for reviewer, no controls", c.ev("document.getElementById('admin-content').classList.contains('hidden')") and c.ev("document.getElementById('users').children.length") == 0)
    check("admin API: 403 for reviewer", page_get(c, "/api/admin/users")["status"] == 403)

    # ---- logout
    c.goto(base + "/review.html")
    c.wait("window.__review && window.__review.ready()", 15)
    c.click("#nav-logout")
    c.wait("location.pathname.endsWith('login.html')", 10)
    check("logout: back on login page", True)
    c.goto(base + "/review.html")
    c.wait("location.pathname.endsWith('login.html')", 10)
    check("logout: session really gone", page_get(c, "/api/me")["status"] == 401)

    # ---- reviewer 2 with hostile display name sees it escaped
    if cfg.get("r2"):
        u2, p2 = cfg["r2"]
        login_through(c, base, u2, p2, newpw)
        who = c.ev("document.getElementById('who').textContent")
        if cfg.get("hostile_display"):
            check("xss: hostile display name rendered as text", "<" in who and c.ev("window.__xss===undefined") and c.ev("document.querySelectorAll('#who *').length") == 0, who)
        check("reviewer 2 sees none of reviewer 1's answers", len(c.ev("Object.keys(__review.state().decisions)")) == 0)
        c.click("#nav-logout")
        c.wait("location.pathname.endsWith('login.html')", 10)

    # ---- admin
    login_through(c, base, A[0], A[1], newpw + "-admin")
    c.wait("document.getElementById('nav-user')", 10, "navigation")
    check("admin: sees the Admin and Team links", c.ev("!!document.querySelector('[data-key=admin]') && !!document.querySelector('[data-key=team]')"))
    c.goto(base + "/admin.html")
    c.wait("document.querySelectorAll('#users tbody tr').length>0", 10)
    rows = c.ev("Array.from(document.querySelectorAll('#users tbody tr')).map(r=>r.innerText)")
    check("admin: user list shown", len(rows) >= 3, str(rows))
    r1row = c.ev("(function(){var r=document.querySelector('#users tr[data-user=%s]');return r&&Array.from(r.querySelectorAll('td')).map(t=>t.innerText)})()" % json.dumps(R1[0]))
    check("admin: per-user progress visible", r1row and any(re.match(r"[1-9]\d*/\d+", x) for x in r1row), str(r1row))
    # create user -> password shown once
    c.type_into("#nu-username", "newperson"); c.type_into("#nu-display", HOSTILE); c.click("#nu-submit")
    c.wait("!document.getElementById('secret-box').classList.contains('hidden')", 10)
    secret = c.ev("document.getElementById('secret-value').textContent")
    check("admin: initial password generated (>=12 chars) and shown", len(secret) >= 12, secret[:3] + "...")
    c.click("#secret-close")
    check("admin: password hidden after close", c.ev("document.getElementById('secret-value').textContent") == "")
    c.wait("document.querySelector('#users tr[data-user=newperson]')", 10)
    check("admin: hostile display name inert", c.ev("window.__xss===undefined && document.querySelectorAll('#users img').length")  == 0)
    check("admin: new user must change password", "must change" in c.ev("document.querySelector('#users tr[data-user=newperson]').innerText"))
    dup = c.ev("(async()=>{return 1})()", True)
    c.ev("window.confirm=function(){return true}")
    c.ev("Array.from(document.querySelectorAll('#users tr[data-user=newperson] button')).filter(b=>b.textContent==='Reset password')[0].click()")
    c.wait("!document.getElementById('secret-box').classList.contains('hidden') && document.getElementById('secret-title').textContent.indexOf('New initial password')===0", 10)
    check("admin: reset shows a new password", len(c.ev("document.getElementById('secret-value').textContent")) >= 12)
    c.click("#secret-close")
    c.ev("Array.from(document.querySelectorAll('#users tr[data-user=newperson] button')).filter(b=>b.textContent==='Disable')[0].click()")
    c.wait("document.querySelector('#users tr[data-user=newperson]').innerText.indexOf('disabled')>=0", 10)
    c.ev("Array.from(document.querySelectorAll('#users tr[data-user=newperson] button')).filter(b=>b.textContent==='Enable')[0].click()")
    c.wait("document.querySelector('#users tr[data-user=newperson]').innerText.indexOf('active')>=0", 10)
    check("admin: disable then enable works", True)
    check("admin: agreement section present", c.ev("document.getElementById('agreement').children.length") > 0)
    # export CSV (the same call the button makes)
    csv_ = page_get(c, "/api/admin/export.csv")
    head = csv_["text"].splitlines()[0]
    check("admin: export CSV has merge columns", head == "ts,reviewer,task,item_id,decision,note,face_id,corrected_name,extra,details_used,ref_a,ref_b,package_id", head)
    check("admin: export CSV has the reviewer's rows", csv_["text"].count("\n") >= 9 and R1[0] in csv_["text"])
    c.click("#btn-export")
    c.wait("document.querySelector('#msg').textContent==='Exported.'", 10)
    check("admin: export button works", True)
    # package import refuses to replace a package with decisions unless forced
    if cfg.get("zip"):
        c.send("DOM.enable")
        doc = c.send("DOM.getDocument")
        node = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="#pkg-file")
        c.send("DOM.setFileInputFiles", files=[cfg["zip"]], nodeId=node["nodeId"])
        c.click("#pkg-submit")
        c.wait("document.getElementById('pkg-result').textContent.indexOf('Import failed')===0", 30)
        check("admin: import refused while decisions exist", True, c.ev("document.getElementById('pkg-result').textContent"))
        c.ev("document.getElementById('pkg-force').click()")
        c.click("#pkg-submit")
        c.wait("document.getElementById('pkg-result').textContent.indexOf('Imported package')===0", 60)
        check("admin: forced import succeeds", True, c.ev("document.getElementById('pkg-result').textContent"))
    if cfg.get("big_zip"):  # real-size package through the admin page (the browser streams the multipart body)
        t0 = time.time()
        doc = c.send("DOM.getDocument")
        node = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="#pkg-file")
        c.send("DOM.setFileInputFiles", files=[cfg["big_zip"]], nodeId=node["nodeId"])
        check("admin: big file chosen", c.ev("document.getElementById('pkg-file').files[0].size") >= 60 * 1024 * 1024, str(c.ev("document.getElementById('pkg-file').files[0].size")))
        c.click("#pkg-submit")
        c.wait("document.getElementById('pkg-result').textContent.indexOf('Imported package')===0 || document.getElementById('pkg-result').textContent.indexOf('Import failed')===0", 180)
        res = c.ev("document.getElementById('pkg-result').textContent")
        check("admin: 60+ MB package imported through the page", res.startswith("Imported package") and cfg.get("big_id", "") in res, "%s (%.1f s)" % (res, time.time() - t0))
        info = page_get(c, "/api/package")
        check("admin: the big package is the active one", info["status"] == 200 and json.loads(info["text"])["package_id"] == cfg.get("big_id", ""), info["text"][:120])
    c.click("#nav-logout")
    c.wait("location.pathname.endsWith('login.html')", 10)

    # ---- global checks
    c.pump(0.2)
    diag = c.diag()
    csp = [d for d in diag if d.startswith("csp")]
    errs = [d for d in diag if not d.startswith("csp")]
    check("CSP violations: zero", len(csp) == 0, str(csp))
    check("page errors: zero", len(errs) == 0, str(errs))
    return {"csp_violations": len(csp), "page_errors": len(errs)}
