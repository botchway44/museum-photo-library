"""End-to-end: headless Chrome (CDP, real mouse and key events) against the REAL review_server (python -m review_server serve) with a
synthetic package that has an annotate section. Covers login, blind annotation (draw, name, done), assisted unlock, skip with
reason, undo, reload restore, conflict handling, offline saving, XSS-hostile text, admin progress, export and scoring with the
unchanged scripts/score_annotations.py. Skipped when Chrome or the server dependencies are missing."""
import contextlib
import importlib.util
import io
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
    from annotate_helpers import POLICY, annotate_images, make_annotate_package
    import web_cdp_annotate as WA
    from cv_experiments import annotate


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def load_suggest_scorer():
    spec = importlib.util.spec_from_file_location("score_suggestions", ROOT / "scripts" / "score_suggestions.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_scorer():
    spec = importlib.util.spec_from_file_location("score_annotations", ROOT / "scripts" / "score_annotations.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome and websocket-client")
class TestAnnotateEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.t = t
        cls.data = t / "data"
        cls.pkg = t / "pkg"
        cls.hostile_name = "Sven <b>Thirdman</b><script>window.__xss=4</script>"
        imgs = annotate_images(3, 3, None, 2)
        cls.control_face = "ann03_0"   # first candidate of this face is the deliberately weak one
        cls.package, cls.section = make_annotate_package(
            cls.pkg, imgs, suggest={"controls": [cls.control_face], "file_faces": {"ann05_0": "fiona file"}, "caption": {"ann05_1": "Cora Caption"},
                     "caption_crops": {"ann04_0": ("linked", "unlabelled"), "ann04_1": ("ambiguous", "unlabelled"),     # handwriting; unsure link
                                       "ann00_0": ("linked", "light_region"), "ann01_0": ("linked", "unlabelled")}},    # blind images (ann00 gets unlocked)
            section_mutator=lambda s: s["suggest"]["people"].__setitem__("sven third", cls.hostile_name))
        cls.blind = [i["id"] for i in cls.section["images"] if i["blind"]]
        cls.plain = [i["id"] for i in cls.section["images"] if not i["blind"] and i["set"] == "pilot"]
        cls.groups = [i["id"] for i in cls.section["images"] if i["set"] == "groups"]
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data), REVIEW_ENV="dev")
        cls.pw = dict(admin="Violet-tractor-lantern-9", r1="Initial-pass-1234", r2="Second-initial-1234")

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data)] + list(args), cwd=ROOT,
                               env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
            return r.stdout
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=cls.pw["admin"])
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw["r1"])
        cli("create-user", "review2", "--display-name", W.HOSTILE, REVIEW_USER_PASSWORD=cls.pw["r2"])
        cls.import_out = cli("import-package", str(cls.pkg))
        port = free_port()
        cls.base = "http://127.0.0.1:%d" % port
        cls.log = t / "server.log"
        cls.srv = subprocess.Popen([sys.executable, "-m", "review_server", "--data-dir", str(cls.data), "serve", "--port", str(port)],
                                   cwd=ROOT, env=cls.env, stdout=subprocess.DEVNULL, stderr=open(cls.log, "wb"))
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start")
        cls.chrome = W.Chrome(size=(1400, 1000))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_full_scenario(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        c = self.chrome
        cfg = dict(r1=("review1", self.pw["r1"]), newpw="Brand-new-passphrase-77", hostile=W.HOSTILE, blind=self.blind, plain=self.plain)
        summary = None
        try:
            W.csp_canary(c, self.base, check)
            summary = WA.run(c, self.base, cfg, check)
            cfg.update(groups=self.groups, control_face=self.control_face, hostile_name=self.hostile_name)
            summary2 = WA.run_suggest(c, self.base, cfg, check)
            summary["csp_violations"] += summary2["csp_violations"]
            self.second_user(c, check)
            self.admin_and_scoring(c, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1500:])
        bad = [r for r in results if not r[1]]
        print("\nreal-server Chrome annotate scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad, self.log.read_text()[-1500:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)

    # ---------------------------------------------------------------- a second account sees none of this and no model boxes
    def second_user(self, c, check):
        W.page_api(c, "POST", "/api/logout")
        W.login_through(c, self.base, "review2", self.pw["r2"], "Another-new-passphrase-88")
        WA.open_annotate(c, self.base)
        b0 = self.blind[0]
        check("user 2: sees only blind images first, nothing of user 1's work", c.ev("__annotate.entries().every(function(e){return !e.blind_status && !e.assisted_status})") and c.ev("__annotate.current()") == b0 and c.ev("__annotate.mode()") == "blind")
        check("user 2: display name is shown as text (no markup executed)", c.ev("window.__xss") is None and W.HOSTILE in c.ev("document.getElementById('who').textContent"))
        check("user 2: blind boxes of user 1 not visible", c.ev("document.querySelectorAll('#overlay g').length") == 0 and c.ev("__annotate.state().images[%s]" % WA.js(b0)) is not None and c.ev("__annotate.state().images[%s].faces.length" % WA.js(b0)) == 0)
        check("user 2: assisted view of the blind image refused although user 1 unlocked it", W.page_get(c, "/api/annotate/images/%s?mode=assisted" % b0)["status"] == 403)
        r = W.page_get(c, "/api/browse/images/" + b0)
        check("user 2: browse hides the boxes of a blind image", r["json"]["image"]["faces"] == [] and r["json"]["image"]["blind_locked"] is True)
        check("user 2: browse shows no 'looks like' data for it", "ann00_0" not in r["text"])
        W.page_api(c, "POST", "/api/logout")

    # ---------------------------------------------------------------- admin page, exports, unchanged scorer
    def admin_and_scoring(self, c, check):
        W.login_through(c, self.base, "boss", self.pw["admin"], "Admin-new-passphrase-99")
        c.goto(self.base + "/admin.html")
        c.wait("document.querySelector('#ann-progress tr[data-user=review1]')", 15, "admin annotate progress")
        row = c.ev("(function(){var r=document.querySelector('#ann-progress tr[data-user=review1]');return {blind:r.querySelector('.ann-blind').textContent,assisted:r.querySelector('.ann-assisted').textContent,unlocked:r.querySelector('.ann-unlocked').textContent,btn:r.querySelectorAll('button').length}})()")
        check("admin: per-user annotation progress", row["blind"] == "1/3" and row["assisted"].startswith("2/4") and "(2 skipped)" in row["assisted"] and row["unlocked"] == "1" and row["btn"] == 6, str(row))  # blind / assisted / groups, each as Excel-safe and raw
        row2 = c.ev("document.querySelector('#ann-progress tr[data-user=review2]').querySelector('.ann-blind').textContent")
        check("admin: other user has no progress", row2 == "0/3")
        check("admin: the Excel-safe download is the primary export button",
              c.ev("(function(){var b=document.getElementById('btn-export');return b.textContent+'|'+b.className})()") == "Download for Excel (safe)|b good"
              and c.ev("document.getElementById('btn-export-raw').textContent") == "Download raw CSV (for scripts)")
        c.click("#ann-progress tr[data-user=review1] .ann-dl-blind")
        c.wait("document.querySelector('#msg').textContent==='Exported blind annotations of review1.'", 10)
        check("admin: per-user Excel-safe button downloads", True)
        c.click("#btn-ann-combined")
        c.wait("document.querySelector('#msg').textContent==='Exported.'", 10)
        check("admin: combined Excel-safe button downloads", True)
        # the files the admin gets from the primary (safe) buttons are what gets scored; the raw files must decode to the same rows
        texts = {}
        for mode in ("assisted", "blind"):
            r = W.page_get(c, "/api/admin/annotate/export.csv?safe=1&user=review1&mode=" + mode)
            check("admin: export %s (Excel safe)" % mode, r["status"] == 200 and "# excel_safe=1" in r["text"].split("image_id,face_id")[0], r["text"][:100])
            texts[mode] = r["text"]
            raw = W.page_get(c, "/api/admin/annotate/export.csv?user=review1&mode=" + mode)
            check("admin: raw export %s decodes to the same rows" % mode, raw["status"] == 200 and "excel_safe" not in raw["text"]
                  and annotate.decode_csv(raw["text"])[1] == annotate.decode_csv(r["text"])[1])
        comb = W.page_get(c, "/api/admin/annotate/export-combined.csv")
        check("admin: combined export", comb["status"] == 200 and "# kind=combined" in comb["text"] and "review1" in comb["text"])
        check("admin: combined export has no blind model rows of the other user", "review2" not in comb["text"].split("image_id,face_id")[1])
        # ---- scoring with the unchanged script (hand-computed from what the browser user did)
        d = self.t / "score"
        (d / "det").mkdir(parents=True)
        for im in self.section["images"]:
            (d / "det" / (im["id"] + ".json")).write_text(json.dumps({"image_id": im["id"], "model": {"name": "m"}, "det_size": 640,
                                                                       "faces": [{"face_id": f["id"], "box": f["box"], "score": f["score"]} for f in im["faces"]]}))
        ids = [i["id"] for i in self.section["images"]]
        pilot_ids = [i["id"] for i in self.section["images"] if i["set"] == "pilot"]
        (d / "manifest.csv").write_text("image_id,category\n" + "".join("%s,album\n" % i for i in ids))
        (d / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join("%s,s,r\n" % i for i in pilot_ids))
        (d / "groups.csv").write_text("image_id,category,lead_kind,n_faces\n" + "".join("%s,album,group,2\n" % i for i in self.groups))
        (d / "blind_subset.csv").write_text("image_id,seed,n\n" + "".join("%s,0,3\n" % i for i in self.blind))
        (d / "policy.md").write_text(POLICY, encoding="utf-8")
        grp = W.page_get(c, "/api/admin/annotate/export.csv?safe=1&user=review1&mode=assisted&set=groups")
        check("admin: groups export is its own file (set header, groups fingerprint, only groups images)", grp["status"] == 200 and "# set=groups" in grp["text"]
              and {r["image_id"] for r in annotate.decode_csv(grp["text"])[1]} == {self.groups[0]}, grp["text"][:200])
        (d / "groups_assisted.csv").write_bytes(grp["text"].encode("utf-8"))
        files = []
        for mode in ("assisted", "blind"):
            (d / (mode + ".csv")).write_bytes(texts[mode].encode("utf-8"))
            files.append(str(d / (mode + ".csv")))
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = load_scorer().main(files + [str(d / "groups_assisted.csv"), "--groups-file", str(d / "groups.csv"), "--detections", str(d / "det"), "--manifest", str(d / "manifest.csv"), "--pilot", str(d / "pilot.csv"),
                                             "--blind-file", str(d / "blind_subset.csv"), "--policy", str(d / "policy.md"), "--out", str(d / "r.md"), "--n-boot", "20", "--min-done", "1"])
        check("scoring: scorer ran on the exports unchanged", rc == 0, se.getvalue())
        text = (d / "r.md").read_text()

        def row_of(name):
            for ln in text.splitlines():
                cells = [x.strip() for x in ln.strip().strip("|").split("|")]
                if ln.startswith("|") and cells[0].startswith(name):
                    return tuple(int(x) for x in cells[1:5])
        # the user finished ann00 (blind: drew M0 only; assisted: accepted M0, rejected M1, drew an extra face) and ann05 (accepted both),
        # skipped ann03 and ann04. Both detections per image: M0 (0.9) and M1 (0.8).
        #   assisted GT: ann00 {M0, extra} -> TP1 FP1 FN1 | ann05 {M0, M1} -> TP2          => 2 images, TP3 FP1 FN1
        #   blind GT of ann00 {drawn ~ M0}                 -> TP1 FP1 FN0
        check("scoring: groups set reported separately (1 image, TP 2)", "## Groups set (reported separately" in text and row_of("groups set") == (1, 2, 0, 0), str(row_of("groups set")))
        # ---- the suggestion log (controls, bands) as the admin gets it, evaluated by scripts/score_suggestions.py
        sl = W.page_get(c, "/api/admin/annotate/suggestions.csv")
        check("admin: suggestion log export", sl["status"] == 200 and "suggested_keys,filename_key" in sl["text"], sl["text"][:200])
        SS = load_suggest_scorer()
        (d / "sug.csv").write_text(sl["text"], encoding="utf-8")
        rows = SS.read_log(d / "sug.csv")[1]
        by = {r["face_id"]: r for r in rows}
        check("admin: control face accepted = rubber-stamp row (control 1, weak shown first, band <0.20)",
              by[self.control_face]["control"] == "1" and by[self.control_face]["action"] == "accepted" and by[self.control_face]["suggested_keys"].startswith("wanda weak|")
              and by[self.control_face]["score_band"] == "<0.20", str(by.get(self.control_face)))
        check("admin: every answer type is in the log", {r["action"] for r in rows} == {"accepted", "rejected_all", "typed"}
              and {r["accepted_source"] for r in rows if r["action"] == "accepted"} == {"looks_like", "filename"}, str(sorted({(r["action"], r["accepted_source"]) for r in rows})))
        s = SS.summarise(rows)
        check("scoring: suggestion numbers (controls 1 of 1 accepted)", s["controls"] == {"n": 1, "accepted": 1, "skipped": 0} and s["sets"]["groups"]["n"] == 1, json.dumps(s)[:300])
        check("scoring: all assisted images (2, 3, 1, 1)", row_of("all assisted images") == (2, 3, 1, 1), str(row_of("all assisted images")))
        check("scoring: non-blind images (1, 2, 0, 0)", row_of("non-blind images only") == (1, 2, 0, 0), str(row_of("non-blind images only")))
        check("scoring: blind-subset, assisted GT (1, 1, 1, 1)", row_of("blind-subset images, assisted") == (1, 1, 1, 1), str(row_of("blind-subset images, assisted")))
        check("scoring: blind GT (1, 1, 1, 0)", row_of("blind-subset images, BLIND") == (1, 1, 1, 0), str(row_of("blind-subset images, BLIND")))
        check("scoring: accepted without edit 3 of 3, 1 rejected", "- all images: 3 of 3 accepted model boxes were left unedited (100.0%); 1 model boxes rejected." in text)
        check("scoring: skips counted with reasons", "- assisted: 2 skipped of 4 finished (50.0%); reasons: hard: 1, no-faces-visible: 1." in text, [l for l in text.splitlines() if "skipped of" in l].__str__())
        check("scoring: no refusal (fingerprints and policy hash verified)", "REFUSING" not in se.getvalue() and "different annotation_policy" not in se.getvalue(), se.getvalue())
        W.page_api(c, "POST", "/api/logout")


if __name__ == "__main__":
    unittest.main()
