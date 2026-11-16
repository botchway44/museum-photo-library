"""Static policy page, rendered ONCE at package import from the policy text in the package (docs/results/annotation_policy.md).

A tiny markdown subset (headings, tables, numbered/bulleted lists, paragraphs, **bold**, `code`) is converted with every piece of
text HTML-escaped first, so the page can never contain markup from the source. The page has no script and no inline style; it
links the shared stylesheet. It is served by GET /api/annotate/policy to signed-in users only.
"""
from __future__ import annotations

import html
import re

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")


def _inline(text):
    t = html.escape(text, quote=True)
    t = _CODE.sub(lambda m: "<code>" + m.group(1) + "</code>", t)
    return _BOLD.sub(lambda m: "<strong>" + m.group(1) + "</strong>", t)


def _cells(line):
    parts = line.strip().strip("|").split("|")
    return [p.strip() for p in parts]


_LIST = re.compile(r"^(\d+\.|[-*])\s+")


def runs(text):
    """Inline text as a list of runs {"t": text, "b": True?, "c": True?}. Plain data: the text is never markup; a client shows it as text."""
    out = []
    for i, piece in enumerate(_CODE.split(text)):
        if i % 2:
            out.append({"t": piece, "c": True})
            continue
        for j, seg in enumerate(_BOLD.split(piece)):
            if seg:
                out.append({"t": seg, "b": True} if j % 2 else {"t": seg})
    return out


def parse_blocks(text):
    """The policy text as structured blocks (the one converter; render_body writes HTML from these, GET /api/annotate/policy.json sends them):
    {"type":"h","level":2-4,"id","runs"}, {"type":"p","runs"}, {"type":"ul"|"ol","items":[runs]}, {"type":"table","head":[runs],"rows":[[runs]]}."""
    out, para, i = [], [], 0
    lines = text.splitlines()

    def flush():
        if para:
            out.append({"type": "p", "runs": runs(" ".join(para))})
            para.clear()
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            flush()
        elif s.startswith("#"):
            flush()
            level = min(len(s) - len(s.lstrip("#")), 3) + 1  # '#' -> h2 (the page title is the h1)
            out.append({"type": "h", "level": level, "id": "sec-%d" % len(out), "runs": runs(s.lstrip("#").strip())})
        elif s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            i -= 1
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) or c == "" for c in r)]
            if rows:
                out.append({"type": "table", "head": [runs(c) for c in rows[0]], "rows": [[runs(c) for c in r] for r in rows[1:]]})
        elif _LIST.match(s):
            flush()
            tag = "ol" if s[0].isdigit() else "ul"
            items = []
            while i < len(lines) and _LIST.match(lines[i].strip()):
                items.append(runs(_LIST.sub("", lines[i].strip())))
                i += 1
            i -= 1
            out.append({"type": tag, "items": items})
        else:
            para.append(s)
        i += 1
    flush()
    return out


def _html_runs(rs):
    out = ""
    for r in rs:
        t = html.escape(r["t"], quote=True)
        out += "<code>%s</code>" % t if r.get("c") else "<strong>%s</strong>" % t if r.get("b") else t
    return out


def render_body(text):
    out = []
    for b in parse_blocks(text):
        k = b["type"]
        if k == "p":
            out.append("<p>" + _html_runs(b["runs"]) + "</p>")
        elif k == "h":
            out.append("<h%d>%s</h%d>" % (b["level"], _html_runs(b["runs"]), b["level"]))
        elif k in ("ul", "ol"):
            out.append("<%s>%s</%s>" % (k, "".join("<li>%s</li>" % _html_runs(x) for x in b["items"]), k))
        else:
            out.append("<div class=\"tablewrap\"><table><thead><tr>" + "".join("<th scope=\"col\">%s</th>" % _html_runs(c) for c in b["head"]) + "</tr></thead><tbody>")
            for r in b["rows"]:
                out.append("<tr>" + "".join("<td>%s</td>" % _html_runs(c) for c in r) + "</tr>")
            out.append("</tbody></table></div>")
    return "\n".join(out)


def render_page(text, sha256):
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            "<meta name=\"referrer\" content=\"no-referrer\">\n<title>Face annotation policy</title>\n"
            "<link rel=\"stylesheet\" href=\"/css/app.css\">\n</head><body>\n"
            "<div id=\"banner\" role=\"note\">Private museum collection - do not share outside the team.</div>\n"
            "<header class=\"top\"><h1>Face annotation policy</h1><div class=\"topbtns\"><a class=\"b ghost\" href=\"/app/annotate\">Back to face labelling</a></div></header>\n"
            "<main class=\"wide\"><p class=\"help\">Policy file SHA-256: <code>" + html.escape(sha256) + "</code> (recorded with every export).</p>\n"
            + render_body(text) + "\n</main></body></html>\n")
