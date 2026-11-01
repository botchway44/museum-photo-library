"""End-to-end: headless Chrome (CDP) against the REAL review_server (fake face engine, synthetic package, see tests/photosearch_server.py).
Photo search is OFF by default: no navigation entry, the page says it is switched off, the API answers 404. An administrator switches it on from the Admin
page (confirmation popup); then a reviewer sees the entry, reads the notice, chooses a synthetic picture, searches, gets 'looks closer to' proposals with
names and thumbnails (never a blind-subset photograph), opens a popup, and clears everything. The page must fit 1366x768 and 1024x768 in the light and the
dark scheme without page scrolling, and must cause no CSP violation. The Team page has the relationships download button. Synthetic data only."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    import websocket  # noqa: F401
    import fastapi, uvicorn, argon2  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False
import web_cdp as W
if HAVE:
    from explore_helpers import CANARY_LEAD, make_visual_package
    import web_cdp_layout as WL
    from web_cdp_explore import SCHEMES, SIZES, close_with_esc, measure, open_popup_ok, problems


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome, Pillow and websocket-client")
class TestPhotoSearchEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.data_dir, cls.pkg = t / "data", t / "pkg"
        cls.data, cls.blind = make_visual_package(cls.pkg, n_extra=40)
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data_dir), REVIEW_ENV="dev", REVIEW_PHOTO_SEARCH="1", PS_PER_MIN="4")
        cls.pw = dict(r1="Initial-pass-1234", admin="Violet-tractor-lantern-9")

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data_dir)] + list(args), cwd=ROOT, env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=cls.pw["admin"])
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw["r1"])
        cli("import-package", str(cls.pkg))
        from PIL import Image
        cls.picture = t / "upload-test.jpg"
        im = Image.new("RGB", (480, 320), (80, 120, 160))
        for x in range(0, 480, 9):
            for y in range(0, 320, 7):
                im.putpixel((x, y), ((x * 2) % 256, (y * 3) % 256, 200))
        im.save(cls.picture, "JPEG")
        port = free_port()
        cls.base = "http://127.0.0.1:%d" % port
        cls.log = t / "server.log"
        cls.srv = subprocess.Popen([sys.executable, str(ROOT / "tests" / "photosearch_server.py"), str(port)], cwd=ROOT, env=cls.env, stdout=subprocess.DEVNULL,
                                   stderr=open(cls.log, "wb"))
        for _ in range(150):
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start: " + cls.log.read_text()[-600:])
        cls.chrome = W.Chrome(size=(1366, 768))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def choose_file(self, c):
        doc = c.send("DOM.getDocument")
        node = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="#ps-file")
        c.send("DOM.setFileInputFiles", files=[str(self.picture)], nodeId=node["nodeId"])

    def test_off_then_on_then_search(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        c, base = self.chrome, self.base
        canary, blind_ids = CANARY_LEAD, sorted(self.blind)
        try:
            W.csp_canary(c, base, check)
            # ---------------------------------------------------------- off by default, for a reviewer
            W.login_home(c, base, "review1", self.pw["r1"], "Brand-new-passphrase-77")
            W.dismiss_tour(c)
            check("off: the API answers 404 and the package info has no feature flag",
                  W.page_get(c, "/api/photo-search")["status"] == 404 and "features" not in (W.page_get(c, "/api/package")["json"] or {}))
            check("off: no 'Find faces' entry in the top bar", c.ev("!Array.from(document.querySelectorAll('#appnav a')).some(function(a){return /photosearch/.test(a.getAttribute('href'))})"))
            c.goto(base + "/photosearch.html")
            c.wait("document.getElementById('ps-off')", 10, "off message")
            check("off: the page says the feature is switched off and has no upload control", c.ev("/switched off/.test(document.getElementById('ps-off').textContent) && document.querySelector('#ps-choose').offsetParent===null"))
            W.page_api(c, "POST", "/api/logout")
            # ---------------------------------------------------------- the administrator switches it on
            W.login_home(c, base, "boss", self.pw["admin"], "Admin-new-passphrase-88")
            W.dismiss_tour(c)
            c.goto(base + "/admin.html")
            c.wait("document.querySelector('#ps-state .stat') && !document.getElementById('ps-toggle').disabled", 10, "admin photo search state")
            check("admin: shows server setting set, switch off, result OFF; museum approval warning is on the page",
                  c.ev("document.getElementById('ps-env').textContent.indexOf('set')===0 && /off/.test(document.getElementById('ps-switch').textContent) && /OFF/.test(document.getElementById('ps-effective').textContent) && /Museum approval is required/.test(document.getElementById('ps-approval').textContent)"))
            c.click("#ps-toggle")
            c.wait("document.getElementById('ps-confirm-yes')", 5, "confirmation popup")
            open_popup_ok(c, check, "admin confirmation")
            c.click("#ps-confirm-no")
            c.wait("!document.querySelector('.overlay')", 5)
            check("admin: Cancel leaves it off", c.ev("/OFF/.test(document.getElementById('ps-effective').textContent)"))
            c.click("#ps-toggle")
            c.wait("document.getElementById('ps-confirm-yes')", 5)
            c.click("#ps-confirm-yes")
            c.wait("/ON for reviewers/.test(document.getElementById('ps-effective').textContent)", 10, "switched on")
            check("admin: after confirming, the result reads ON and the button offers to switch off", c.ev("document.getElementById('ps-toggle').textContent==='Switch off'"))
            c.goto(base + "/team.html")
            c.wait("document.getElementById('btn-rel')", 10, "team page")
            c.wait("!document.getElementById('team-content').classList.contains('hidden')", 10)
            rel = W.page_get(c, "/api/admin/relationships.csv")
            check("team: relationships download button exists and the endpoint answers an Excel-safe CSV", c.ev("!!document.getElementById('btn-rel') && !document.getElementById('btn-rel').disabled")
                  and rel["status"] == 200 and rel["text"].startswith("# excel_safe=1\nperson_a,person_b,kind,status"), rel["text"][:80])
            W.page_api(c, "POST", "/api/logout")
            # ---------------------------------------------------------- the reviewer uses it
            W.login(c, base, "review1", "Brand-new-passphrase-77")
            c.wait("location.pathname.endsWith('home.html')", 15)
            c.wait("window.__home && window.__home.overview()", 15)
            check("on: 'Find faces' appears in the top bar", c.ev("Array.from(document.querySelectorAll('#appnav a')).some(function(a){return a.getAttribute('href')==='photosearch.html'})"))
            for scheme in SCHEMES:
                WL.set_scheme(c, scheme)
                for (w, h) in SIZES:
                    WL.set_size(c, w, h)
                    tag = "%dx%d %s" % (w, h, scheme)
                    c.goto(base + "/photosearch.html")
                    c.wait("window.__psearch && window.__psearch.ready()", 15, "status loaded")
                    WL.settle(c, 0.3)
                    bad = problems(measure(c))
                    check("fits %s before a search (page does not scroll)" % tag, not bad, "; ".join(bad))
                    check("%s: the notice is prominent, on the page, and says not kept / proposals / museum allows" % tag,
                          c.ev("(function(){var n=document.getElementById('ps-notice');var r=n.getBoundingClientRect();return r.height>0&&/not kept/.test(n.textContent)&&/proposals/.test(n.textContent)&&/museum allows/.test(n.textContent)&&r.bottom<=innerHeight})()"))
                    check("%s: search is disabled until a photograph is chosen" % tag, c.ev("document.getElementById('ps-go').disabled===true"))
                    self.choose_file(c)
                    c.wait("window.__psearch.hasPicture() && !document.getElementById('ps-go').disabled", 10, "picture chosen")
                    check("%s: the preview is a canvas drawn from the chosen file" % tag, c.ev("(function(){var cv=document.getElementById('ps-canvas');return !cv.classList.contains('hidden')&&cv.width>0&&cv.height>0})()"))
                    c.click("#ps-go")
                    c.wait("window.__psearch.result()", 15, "results")
                    WL.settle(c, 0.4)
                    bad = problems(measure(c))
                    check("fits %s with results (page does not scroll)" % tag, not bad, "; ".join(bad))
                    if os.environ.get("PS_SHOTS"):          # PS_SHOTS=<folder>: screenshots of this synthetic page (no real data)
                        Path(os.environ["PS_SHOTS"]).mkdir(parents=True, exist_ok=True)
                        WL.screenshot(c, str(Path(os.environ["PS_SHOTS"]) / ("photosearch-%s.png" % tag.replace(" ", "-"))))
                    check("%s: two faces found, tabs for both, rows with thumbnail, provisional name, 'looks closer to' line and a Proposed tag" % tag,
                          c.ev("(function(){var t=document.querySelectorAll('#ps-tabs .xtab').length,r=document.querySelectorAll('#ps-list .psrow');var f=r[0];return t===2&&r.length>=3&&!!f.querySelector('img.tthumb')&&/looks closer to face 1 of your photo \\(\\d\\.\\d\\d\\)/.test(f.querySelector('.tcloser').textContent)&&/Proposed/.test(f.textContent)&&/provisional/.test(f.textContent)})()"),
                          c.ev("document.getElementById('ps-list').innerText.slice(0,300)"))
                    check("%s: the best match scores 1.00 (the fake engine returned an exact gallery face)" % tag, c.ev("window.__psearch.result().faces[0].matches[0].score===1"))
                    check("%s: wording never says 'is' as an identity" % tag, c.ev("!/\\b(is the same|identified as|is this person)\\b/i.test(document.getElementById('ps-list').innerText)"))
                    html = c.ev("document.documentElement.outerHTML")
                    check("%s: no blind-subset name or id anywhere, although face 2 is exactly a blind face" % tag, canary not in html and not any(b in html for b in blind_ids))
                    shown = c.ev("JSON.stringify(window.__psearch.result())")
                    check("%s: the response holds no blind-subset name or id" % tag, canary not in shown and not any(b in shown for b in blind_ids))
                    c.click("#ps-tabs .xtab:nth-child(2)")
                    check("%s: choosing face 2 shows its own list" % tag, c.ev("window.__psearch.face()===2 && /face 2 of your photo/.test(document.querySelector('.pshead').textContent)"))
                    c.click("#ps-tabs .xtab:nth-child(1)")
                    c.ev("document.querySelector('#ps-list .psrow').focus()")
                    c.click("#ps-list .psrow")
                    open_popup_ok(c, check, "result popup " + tag)
                    check("%s: the popup offers Open full page" % tag, c.ev("!!document.getElementById('pv-open')"))
                    c.click("#pv-close")
                    c.wait("!document.querySelector('.overlay')", 5)
                    c.click("#ps-clear")
                    check("%s: Clear drops the picture, the results and says nothing was kept" % tag,
                          c.ev("!window.__psearch.hasPicture() && !window.__psearch.result() && document.getElementById('ps-canvas').classList.contains('hidden') && document.querySelectorAll('#ps-list .psrow').length===0 && /Nothing was kept/.test(document.getElementById('ps-sum').textContent) && document.getElementById('ps-go').disabled"))
            # the fifth search within a minute meets the strict limit and the page says so in words
            c.goto(base + "/photosearch.html")
            c.wait("window.__psearch && window.__psearch.ready()", 15)
            self.choose_file(c)
            c.wait("window.__psearch.hasPicture() && !document.getElementById('ps-go').disabled", 10)
            c.click("#ps-go")
            c.wait("/You have searched a lot\\. Try again in \\d+ seconds?/.test(document.getElementById('ps-sum').textContent)", 10, "rate limit text")
            check("fifth search in a minute: the page explains the limit and nothing is shown", c.ev("!window.__psearch.result() && document.getElementById('ps-sum').classList.contains('bad')"))
            # nothing in browser storage
            check("nothing about the upload is in sessionStorage or localStorage", c.ev("!Array.from({length:sessionStorage.length},function(_,i){return sessionStorage.key(i)}).some(function(k){return /photo|upload|search/i.test(k)}) && localStorage.length===0"))
            # a bad file is refused politely by the page
            self.choose_bad(c, check)
            d = c.diag()
            check("zero CSP violations and no page errors", not [x for x in d if x.startswith(("csp", "error", "rejection"))], str(d)[:300])
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1800:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", r[2][:400])
        print("\nreal-server Chrome photo-search scenario: %d checks, %d failed" % (len(results), len(bad)))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad[:5], self.log.read_text()[-800:] if bad else ""))

    def choose_bad(self, c, check):
        t = Path(self.tmp.name) / "notes.txt"
        t.write_text("not a picture")
        c.goto(self.base + "/photosearch.html")
        c.wait("window.__psearch && window.__psearch.ready()", 15)
        doc = c.send("DOM.getDocument")
        node = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector="#ps-file")
        c.send("DOM.setFileInputFiles", files=[str(t)], nodeId=node["nodeId"])
        c.wait("/JPEG, PNG or WebP/.test(document.getElementById('ps-sum').textContent)", 5, "refusal text")
        check("a text file is refused by the page before anything is sent", c.ev("document.getElementById('ps-go').disabled===true && !window.__psearch.hasPicture()"))


if __name__ == "__main__":
    unittest.main()
