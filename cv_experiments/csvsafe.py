"""'Excel-safe' variant of the CSV exports (spreadsheet formula injection, OWASP "CSV injection").

Default exports are the unmodified machine format. The safe variant is opt-in (server `?safe=1`, CLI `--excel-safe`) and:
  * starts with the header line `# excel_safe=1` (annotation CSVs: one of their leading `# key=value` lines);
  * prefixes ONE single quote to every data cell that starts with  =  +  -  @  TAB  CR  LF  (a spreadsheet then shows the cell
    as text instead of evaluating it) and also to every cell that already starts with a single quote, so removing exactly
    one leading quote gives back the original text for every possible cell.
Readers (scripts/analysis/merge_reviews.py via cv_experiments.review_merge, scripts/analysis/score_annotations.py via cv_experiments.annotate)
remove that one quote ONLY when the file carries the header line. A file without it is read as is, so a note that really
starts with a quote is never altered.
"""
from __future__ import annotations

KEY = "excel_safe"
MARKER = "# excel_safe=1"
TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")


def protect(value) -> str:
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in TRIGGERS or s[:1] == "'" else s


def unprotect(value):
    return value[1:] if isinstance(value, str) and value.startswith("'") else value


def protect_row(row):
    return [protect(v) for v in row]


def split_header(text):
    """Leading '# key=value' lines of a CSV text -> (meta dict, remaining text). A UTF-8 BOM is dropped."""
    if text.startswith("﻿"):
        text = text[1:]
    meta, pos = {}, 0
    while text[pos:pos + 1] == "#":
        nl = text.find("\n", pos)
        line = (text[pos:] if nl < 0 else text[pos:nl]).rstrip("\r")
        if "=" in line:
            k, v = line[1:].split("=", 1)
            meta[k.strip()] = v.strip()
        pos = len(text) if nl < 0 else nl + 1
    return meta, text[pos:]


def is_safe(meta) -> bool:
    return str(meta.get(KEY, "")).strip() == "1"
