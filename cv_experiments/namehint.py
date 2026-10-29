"""Reference rule for the 'Did you mean ...?' hint of the name combobox (review_server/static/js/namematch.js is a port of this file).

A typed name is 'near' a known name when, ignoring case, accents, punctuation and a leading title (Mr, Mrs, Capt, Dr, ...):
  - both have a given name and a surname,
  - the surname is equal or one edit apart (Damerau-Levenshtein <= 1, only for surnames of 5+ letters),
  - the FIRST given name is equal, an initial of the other, a nickname of it (cv_experiments/aliases: Gracie/Grace, Wm/William) or one edit
    apart (5+ letters),
  - the other given names of the shorter name appear, in order, in the longer one (a missing middle name is fine),
  - the Jr/Sr style suffixes are not both present and different.
It only ever produces a hint: nothing is merged or corrected. Score 0 = same tokens (case, accent, punctuation or title differs), higher = further.
Uses the nickname table and edit distance of cv_experiments/aliases.py (the same logic the alias detector uses) but none of its face evidence.
"""
from __future__ import annotations

import re
import unicodedata

from cv_experiments import aliases as A


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "")) if not unicodedata.combining(c))


def parts(s):
    """(title, tokens, suffix) of a name, parenthetical part ignored."""
    key = " ".join(strip_accents(s).lower().split())
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", key)
    return A._split_tokens(m.group(1) if m else key)


def near_score(typed, known):
    """None when not near, else a small int (0 = identical tokens, larger = looser)."""
    _, xa, sa = parts(typed)
    _, xb, sb = parts(known)
    if len(xa) < 2 or len(xb) < 2 or (sa and sb and sa != sb):
        return None
    ga, gb = xa[:-1], xb[:-1]
    score = 0
    if xa[-1] != xb[-1]:
        if not A._fuzzy(xa[-1], xb[-1]):
            return None
        score += 1
    if ga[0] != gb[0]:
        if not (A._tok_match(ga[0], gb[0]) or A._fuzzy(ga[0], gb[0])):
            return None
        score += 1
    if not A._rest_compatible(ga[1:], gb[1:]):
        return None
    if len(ga) != len(gb):
        score += 1
    return score


def nickname_table():
    """The data the JS port needs: token -> sorted formal names, titles, suffix map."""
    return {"forms": {k: sorted(v) for k, v in sorted(A._FORMS.items())}, "titles": sorted(A.ALL_TITLES), "suffix": dict(sorted(A.SUFFIX.items())),
            "fuzzy_min_len": A.FUZZY_MIN_LEN}
