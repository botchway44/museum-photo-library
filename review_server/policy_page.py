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


def render_body(text):
    out, para, i = [], [], 0
    lines = text.splitlines()

    def flush():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            flush()
        elif s.startswith("#"):
            flush()
            level = min(len(s) - len(s.lstrip("#")), 3) + 1  # '#' -> h2 (the page title is the h1)
            out.append("<h%d>%s</h%d>" % (level, _inline(s.lstrip("#").strip()), level))
        elif s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            i -= 1
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) or c == "" for c in r)]
            if rows:
                out.append("<div class=\"tablewrap\"><table><thead><tr>" + "".join("<th scope=\"col\">%s</th>" % _inline(c) for c in rows[0]) + "</tr></thead><tbody>")
                for r in rows[1:]:
                    out.append("<tr>" + "".join("<td>%s</td>" % _inline(c) for c in r) + "</tr>")
                out.append("</tbody></table></div>")
        elif re.match(r"^(\d+\.|[-*])\s+", s):
            flush()
            tag = "ol" if s[0].isdigit() else "ul"
            items = []
            while i < len(lines) and re.match(r"^(\d+\.|[-*])\s+", lines[i].strip()):
                items.append(re.sub(r"^(\d+\.|[-*])\s+", "", lines[i].strip()))
                i += 1
            i -= 1
            out.append("<%s>%s</%s>" % (tag, "".join("<li>%s</li>" % _inline(x) for x in items), tag))
        else:
            para.append(s)
        i += 1
    flush()
    return "\n".join(out)


def render_page(text, sha256):
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            "<meta name=\"referrer\" content=\"no-referrer\">\n<title>Face annotation policy</title>\n"
            "<link rel=\"stylesheet\" href=\"/css/app.css\">\n</head><body>\n"
            "<div id=\"banner\" role=\"note\">Private museum collection - do not share outside the team.</div>\n"
            "<header class=\"top\"><h1>Face annotation policy</h1><div class=\"topbtns\"><a class=\"b ghost\" href=\"/annotate.html\">Back to face labelling</a></div></header>\n"
            "<main class=\"wide\"><p class=\"help\">Policy file SHA-256: <code>" + html.escape(sha256) + "</code> (recorded with every export).</p>\n"
            + render_body(text) + "\n</main></body></html>\n")
