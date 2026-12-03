#!/usr/bin/env python
"""Build the PRIVATE picture guide (data/private/guide/GUIDE.pdf) from real screenshots in data/private/guide/screens/.

The screenshots show real museum photographs: they stay under data/private/ (git-ignored) and go to teammates only inside the starter kit
(as the PDF). Needs Google Chrome (headless, no network). Usage: python scripts/owner/build_private_guide.py
"""
from __future__ import annotations

import base64
import html
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "data" / "private" / "guide"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
MARK = "PRIVATE - museum photographs, team only"

# (file, title, what it is / what to do / suggestion note)
PAGES = [
    ("sign_in", "1. Open the app and sign in",
     ["Open the address your project lead gave you (for the local copy: http://localhost:18080/app/). Type the username and password you were given and click Sign in. The first time you choose your own password.",
      "Nothing here is automatic: you can only see what you are allowed to see."]),
    ("home", "2. Home: where you start",
     ["Home is a set of picture tiles. Click Tasks (the big tile) or the blue Up next button to start answering questions. The other tiles are for looking around.",
      "The bar at the bottom has Back, Home, the bell (what is waiting), Help, Settings and Sign out. The three lines at the top left open the menu."]),
    ("tasks", "3. Tasks: pick a question set",
     ["One tile per task, each with your own progress bar. Pick any, in any order, and stop whenever you like. Answers are saved as you go.",
      "Click the small i on a tile to read what the task asks."]),
    ("pair", "4. Same person?",
     ["Two faces are shown. Click Same person, Different people, Not sure, or Skip for now. Use the + and - buttons to zoom. If you cannot tell, say Not sure.",
      "The album folder under a face is only where the museum filed it. It does not say who the person is. Your answer is what counts, never the computer's guess."]),
    ("browse", "5. Browse: photographs",
     ["Look through every photograph, or type in the search box (name, file or album). Click a tile to open that photograph. Use the arrow at the right edge or the page buttons to move on.",
      "Nothing you do here changes any data."]),
    ("browse_names", "6. Browse: names",
     ["The Names tab lists the cleaned-up names, one tile each. The number of photographs is under the name.",
      "Names come from museum file names and a computer clean-up. They may be wrong and say nothing about who is in the picture."]),
    ("browse_albums", "7. Browse: albums",
     ["The Albums tab shows the museum's folders. A year or a folder code in the name (for example 1918, 5465, 50) comes from the museum's own folder name.",
      "Click an album to see its photographs."]),
    ("photo", "8. A photograph and its look-alikes",
     ["One photograph with its faces numbered on the picture. Use the arrows next to Face 1 of 1 to switch faces. Under 'This face looks closer to' are other faces the computer finds alike.",
      "These are suggestions only. A higher number means the faces look more alike. It does not say they are the same person. Flag or comment lets you tell the team about a problem."]),
    ("graph", "9. Look-alike map",
     ["Each dot is a name or an album; lines join faces the computer finds alike. Use Zoom in, Zoom out, Fit and Reset, and Options to show fewer lines.",
      "Lines are the computer's suggestions and are not confirmed."]),
    ("family", "10. Family: the collection",
     ["The Collection tab lists the albums with their counts. Click an album to go deeper. The other tabs are 'Looks closer to' and the Family tree, which only holds what reviewers have entered.",
      "Albums and names say nothing about who is in a photograph or who is related."]),
]


def build() -> Path:
    shots = GUIDE / "screens"
    for n, _, _ in PAGES:
        if not (shots / (n + ".png")).is_file():
            raise SystemExit("missing screenshot: %s" % (shots / (n + ".png")))
    css = ("@page{size:1280px 900px;margin:0}body{margin:0;font-family:-apple-system,Helvetica,Arial,sans-serif;color:#111}"
           ".p{width:1280px;height:900px;box-sizing:border-box;padding:14px 24px 0;page-break-after:always;position:relative;overflow:hidden}"
           ".m{position:absolute;top:0;left:0;right:0;background:#b00020;color:#fff;text-align:center;font:bold 13px sans-serif;padding:3px}"
           ".p h1{font-size:26px;margin:18px 0 4px}.p p{font-size:16px;margin:2px 0;line-height:1.35}"
           "img{display:block;margin-top:8px;width:1280px;height:800px;margin-left:-24px;border-top:1px solid #ccc;position:absolute;top:100px}"
           ".t{padding-top:60px}.t li{font-size:18px;margin:8px 0;line-height:1.4}")
    parts = ["<!doctype html><meta charset=utf-8><title>Museum review app: picture guide</title><style>%s</style>" % css]
    parts.append('<div class="p t"><div class="m">%s</div><h1 style="font-size:34px">Museum photo review: picture guide</h1>'
                 "<p>A short walk through the app for a new reviewer, with real screenshots. The photographs are the museum's: do not share this file.</p>"
                 "<ol><li>Open the app in a web browser and sign in with the login you were given.</li><li>On Home, click Tasks (or Up next).</li>"
                 "<li>Pick a task. Read the question, answer, and move on. Answers save by themselves.</li>"
                 "<li>Use Browse, the Look-alike map and Family to look around. They never change anything.</li>"
                 "<li>When in doubt, choose Not sure. When you are done, click Sign out.</li></ol>"
                 "<p><b>Everything the computer shows is only a suggestion.</b> Only what people confirm counts as true.</p></div>" % MARK)
    for n, title, lines in PAGES:
        b64 = base64.b64encode((shots / (n + ".png")).read_bytes()).decode()
        parts.append('<div class="p"><div class="m">%s</div><h1>%s</h1>%s<img src="data:image/png;base64,%s"></div>'
                     % (MARK, html.escape(title), "".join("<p>%s</p>" % html.escape(x) for x in lines), b64))
    h = GUIDE / "GUIDE.html"
    h.write_text("".join(parts), encoding="utf-8")
    pdf = GUIDE / "GUIDE.pdf"
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer", "--print-to-pdf=" + str(pdf), h.as_uri()],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    h.unlink()
    return pdf


if __name__ == "__main__":
    print("wrote", build())
