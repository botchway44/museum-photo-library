"""Automatic detection of provisional person-name aliases (task A8). No network, no LLM.

Two person keys ('capt wm symonds', 'william symonds') may be one person written differently.
Evidence, all local and deterministic:
  (a) a curated historical nickname/diminutive dictionary (Gracie/Grace, Will/William, ...),
  (b) string similarity (Damerau-Levenshtein <= 1 on longer names) on given names and surnames,
  (c) face evidence: cosine between the gallery faces of the two keys in DIFFERENT photographs
      (same image / same-photograph / near-duplicate groups are excluded by the caller's face_group).

Tiers
  auto    name evidence strong and faces do not contradict (or very strong faces plus a plausible
          name relation, or an explicit married-woman pattern with supporting faces)
  review  some name evidence but faces weak/conflicting/none, or the name evidence is only weak
  reject  surname differs (outside the married-woman pattern), title/sex clash, or faces clearly differ
'auto' merges are PROVISIONAL: applied by default but listed in the 'Same name?' review task, and a
reviewer rejection always wins (see people.resolve_aliases).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

# ------------------------------------------------------------------ thresholds
FACE_SUPPORT = 0.50       # max cosine across different photographs
FACE_STRONG = 0.65
FACE_CONTRADICT = 0.25    # max cosine below this with >= MIN_CONTRA_PAIRS face pairs
MIN_CONTRA_PAIRS = 2
FUZZY_MIN_LEN = 5         # edit-distance-1 matching only on tokens at least this long

# ------------------------------------------------------------------ dictionary
# formal name -> variants (nicknames, diminutives, period abbreviations, spelling variants).
# Matching is via a shared formal name, which is NOT transitive: ed~edward and ed~edwin, but
# edward is not equal to edwin.
FEMALE_FORMAL = {
    "grace": "gracie", "lillian": "lillie lily lilly lil lilian lillias lilla", "susan": "sue susie susy suzy sukey susanna susannah suzanne",
    "susanna": "sue susie susan susannah", "katherine": "kate katie kathy kitty catherine katharine cathy kay kathleen",
    "catherine": "kate katie kitty katherine", "kathleen": "kate katie",
    "anna": "annie ann anne nan nannie", "ann": "annie anna anne nan nannie nancy", "hannah": "annie hanna nan",
    "mary": "mamie molly polly may maria mae minnie marie mollie", "margaret": "maggie meg peggy madge margie may greta marge mamie",
    "harriet": "hattie hatty hetty harriett harriette", "elizabeth": "eliza lizzie lizzy liz betsy betty bessie bess beth libby lisbeth elsie elsa lib",
    "alice": "allie alicia ally", "abigail": "abbie abby nabby gail", "adelaide": "addie adela adele",
    "adeline": "addie ada adela", "amelia": "amy millie mellie", "emily": "emmie emmy em millie", "emma": "emmie emmy em emeline emmeline",
    "emeline": "emma emmie emmeline", "caroline": "carrie callie cally carolyn lina caddie", "charlotte": "lottie lotta lotty",
    "clara": "clarie clare", "cornelia": "nelly nellie corny", "cynthia": "cynthie cintha", "deborah": "debbie deb debby debra",
    "dorothy": "dolly dot dottie dora", "edith": "edie edyth edythe", "eleanor": "nellie nell nelly ellen elinor eleanora",
    "ellen": "nellie nell nelly helen", "helen": "nellie nell nelly lena ellen", "ethel": "ethie", "eunice": "nicey",
    "florence": "flora flossie florrie flo", "frances": "fannie fanny frankie fran", "gertrude": "gertie trudy trudie",
    "isabella": "belle bella isabel isabelle izzy", "jane": "janie jennie jenny jeannie", "jennifer": "jennie jenny",
    "julia": "julie juliet", "juliana": "julia julie", "laura": "lollie laurie", "lavinia": "vina vinnie",
    "louisa": "louie lou lulu louise", "louise": "louie lou lulu louisa", "lucy": "lucia lulu", "lucinda": "lucy lucia",
    "lydia": "liddy", "mabel": "mae maybelle", "martha": "mattie patty marty", "matilda": "tillie mattie tilda",
    "mehitable": "hitty hetty", "melvina": "vina melvin", "minerva": "minnie", "nancy": "nan nannie ann anne",
    "olive": "olivia ollie livie", "pamela": "pam pamelia", "phoebe": "phebe", "rebecca": "becky becca reba beckie",
    "rosa": "rosie rose", "rosanna": "rosie rose", "sarah": "sally sallie sadie sara sarey sally", "sophia": "sophie sofia sophy",
    "sylvia": "silvia", "theodora": "dora theo", "victoria": "vicky vickie tory", "virginia": "ginny ginnie jennie",
    "winifred": "winnie freddie win", "wilhelmina": "mina minnie willa", "antoinette": "nettie netta toni",
    "henrietta": "nettie netta hettie hetty", "jeanette": "nettie netta", "annette": "nettie netta", "louisiana": "lousiana",
    "honor": "honora nora", "ruth": "ruthie", "stella": "stelle", "ida": "idie", "edna": "eddie", "ivy": "ivie",
    "josephine": "josie jo josey", "eliza": "lizzie liza", "bertha": "bertie", "clarissa": "clara clarie",
}
MALE_FORMAL = {
    "william": "wm will willie willy bill billy wills", "frederick": "fred freddie freddy fredrick fredk", "edward": "ed eddie eddy ned ted edw",
    "edwin": "ed eddie", "edmund": "ed eddie ned", "charles": "chas charlie charley carl", "george": "geo georgie geroge",
    "james": "jas jim jimmy jamie", "thomas": "thos tom tommy", "nathaniel": "nat nate nathan nath", "robert": "rob robt bob bobby robbie bert",
    "john": "jno jack johnny jon", "joseph": "jos joe joey", "henry": "hal harry hank hen", "harold": "harry hal",
    "daniel": "dan danny", "benjamin": "ben benj benny", "samuel": "sam saml sammy", "richard": "dick rick rich richd ricky",
    "walter": "walt wat", "alexander": "alex sandy alec", "augustus": "august gus gustus", "albert": "al bert", "alfred": "alf alfie",
    "arthur": "art", "francis": "frank fran", "ernest": "ernie", "lawrence": "larry laurence", "leonard": "len lenny",
    "lewis": "lew louis", "louis": "louie lou lewis", "stephen": "steve", "theodore": "ted theo", "timothy": "tim",
    "joshua": "josh", "jonathan": "jon", "josiah": "joe", "nicholas": "nick", "peter": "pete", "philip": "phil phill",
    "sidney": "sid sydney", "sylvester": "vester", "zachariah": "zach", "christopher": "chris kit", "gilbert": "gil bert",
    "herbert": "bert herb", "hiram": "hi", "isaac": "ike", "jeremiah": "jerry jere", "michael": "mike", "ebenezer": "eben eb",
    "ephraim": "eph", "andrew": "andy drew", "anthony": "tony", "bartholomew": "bart", "cornelius": "con neil",
    "ivory": "ivery", "horace": "hor", "mark": "marc", "ralph": "raph", "roscoe": "ros", "silas": "si", "stillman": "still",
    "franklin": "frank franky", "gustavus": "gus", "jacob": "jake jacob", "levi": "lev", "oliver": "ollie", "orren": "orrin oren",
    "vincent": "vince", "wilfred": "will wilf", "reuben": "rube", "elijah": "eli", "abraham": "abe", "obadiah": "obed",
}
KIN = {"aunt", "auntie", "uncle", "grandma", "grandpa", "grandmother", "grandfather", "cousin", "granny", "gramp", "grandmama",
       "mother", "father", "mama", "papa"}
TITLES_M = {"mr", "capt", "captain", "judge", "rev", "col", "colonel", "sgt", "lt", "gen", "hon", "esq"}
TITLES_F = {"mrs", "miss", "ms"}
TITLES_N = {"dr", "prof"}
ALL_TITLES = TITLES_M | TITLES_F | TITLES_N | KIN
SUFFIX = {"jr": "j", "junior": "j", "2nd": "j", "ii": "j", "sr": "s", "senior": "s", "3rd": "3", "iii": "3"}


def _build_dict():
    forms = defaultdict(set)
    gender = defaultdict(set)
    for table, g in ((FEMALE_FORMAL, "f"), (MALE_FORMAL, "m")):
        for formal, variants in table.items():
            for t in [formal] + variants.split():
                forms[t].add(formal)
                gender[formal].add(g)
    return dict(forms), dict(gender)


_FORMS, _FGENDER = _build_dict()


def formal_names(tok):
    """set of formal names a given-name token can stand for (the token itself if unknown)."""
    return _FORMS.get(tok, {tok})


def token_gender(tok):
    """'f', 'm' or '' (unknown / ambiguous) from the dictionary."""
    gs = set()
    for f in formal_names(tok):
        gs |= _FGENDER.get(f, set())
    return gs.pop() if len(gs) == 1 else ""


def nickname_equivalent(a, b):
    """True when two given names share a formal name (gracie~grace, nat~nathaniel). Equal strings are not 'nickname'."""
    return a != b and bool(formal_names(a) & formal_names(b)) and (a in _FORMS or b in _FORMS)


def dl_distance(a, b):
    """Damerau-Levenshtein (optimal string alignment) distance."""
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            c = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


def jaro_winkler(a, b):
    """Jaro-Winkler similarity (reported as evidence; the decision rules use edit distance)."""
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    rng = max(max(la, lb) // 2 - 1, 0)
    ma, mb = [False] * la, [False] * lb
    m = 0
    for i in range(la):
        for j in range(max(0, i - rng), min(lb, i + rng + 1)):
            if not mb[j] and a[i] == b[j]:
                ma[i] = mb[j] = True
                m += 1
                break
    if not m:
        return 0.0
    t, k = 0, 0
    for i in range(la):
        if ma[i]:
            while not mb[k]:
                k += 1
            if a[i] != b[k]:
                t += 1
            k += 1
    jaro = (m / la + m / lb + (m - t / 2) / m) / 3
    p = 0
    while p < min(4, la, lb) and a[p] == b[p]:
        p += 1
    return jaro + p * 0.1 * (1 - jaro)


# ------------------------------------------------------------------ key parsing
@dataclass
class Parsed:
    key: str
    title: str = ""
    given: list = field(default_factory=list)
    surname: str = ""
    suffix: str = ""
    maiden_given: list = field(default_factory=list)     # from '(olive jefferds)'
    maiden_surname: str = ""
    husband_given: list = field(default_factory=list)    # from '(mrs edward morton)'
    husband_surname: str = ""
    wife_form: bool = False   # 'mrs <husband's given> <surname>': the key names the husband

    @property
    def sex(self):
        if self.title in TITLES_F:
            return "f"
        if self.title in TITLES_M:
            return "m"
        if self.wife_form:
            return "f"
        return token_gender(self.given[0]) if self.given else ""


def _split_tokens(s):
    toks = [t for t in re.sub(r"[^\w\s']", " ", s.lower()).replace("_", " ").split() if t]
    title, suffix, out = "", "", []
    for i, t in enumerate(toks):
        t = t.strip("'")
        if not t:
            continue
        if i == 0 and t in ALL_TITLES and len(toks) > 1:
            title = t
            continue
        if t in SUFFIX and i == len(toks) - 1 and out:
            suffix = SUFFIX[t]
            continue
        out.append(t)
    return title, out, suffix


def parse_key(key: str) -> Parsed:
    key = (key or "").strip().lower()
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", key)
    main, inner = (m.group(1), m.group(2)) if m else (key, "")
    title, toks, suffix = _split_tokens(main)
    p = Parsed(key=key, title=title, suffix=suffix)
    if toks:
        p.surname = toks[-1]
        p.given = toks[:-1]
    if inner:
        t2, tk2, _ = _split_tokens(inner)
        if tk2:
            if t2 == "mrs":
                p.husband_surname, p.husband_given = tk2[-1], tk2[:-1]
            elif len(tk2) >= 2:
                p.maiden_surname, p.maiden_given = tk2[-1], tk2[:-1]
    if p.title == "mrs" and p.given:
        g = token_gender(p.given[0])
        # 'mrs sidney fuller' names the husband; 'mrs elsa hanson' is her own name. Unknown given: treated as own name.
        p.wife_form = g == "m"
    return p


# ------------------------------------------------------------------ name comparison
def _tok_match(a, b):
    """equal / initial / nickname relation of two given-name tokens -> '', 'eq', 'init', 'nick'."""
    if a == b:
        return "eq"
    if (len(a) == 1 or len(b) == 1) and a[0] == b[0]:
        return "init"
    if nickname_equivalent(a, b):
        return "nick"
    return ""


def _fuzzy(a, b):
    return min(len(a), len(b)) >= FUZZY_MIN_LEN and a != b and dl_distance(a, b) <= 1


def _rest_compatible(ra, rb):
    """Non-first given tokens: the shorter list must match, in order, inside the longer (omitted middle names allowed)."""
    short, long_ = (ra, rb) if len(ra) <= len(rb) else (rb, ra)
    j = 0
    for t in short:
        while j < len(long_) and not _tok_match(t, long_[j]):
            j += 1
        if j == len(long_):
            return False
        j += 1
    return True


@dataclass
class NameRel:
    relation: str = ""    # '' = no relation
    strength: str = ""    # S strong | M nickname/swap | W weak | '' none
    married: bool = False  # explicit married-woman pattern (surnames differ by marriage)
    clash: str = ""        # reason a merge is impossible (title/sex)
    rest_conflict: bool = False  # same first name + surname but incompatible middle names (cannot-link)
    jw: float = 0.0
    exact: bool = False   # differs only by title, case or an initial standing for the same name
    needs_face: bool = False  # relation is only the shared surname of a 'Mrs <husband>' form: listed only with supporting faces


def _compare_core(ga, sa, gb, sb, sufa, sufb, sex_a="", sex_b=""):
    """Compare (given list, surname) pairs of two plain names."""
    r = NameRel()
    if not ga or not gb or not sa or not sb:
        return r
    if sa == sb:
        sur = "eq"
    elif _fuzzy(sa, sb):
        sur = "fuzzy"
    elif sorted(ga + [sa]) == sorted(gb + [sb]) and len(ga + [sa]) >= 2:
        sur = "swap"
    else:
        return r
    if sur == "swap":
        r.relation, r.strength = "swapped given/surname", "M"
        return r
    r.jw = jaro_winkler(ga[0], gb[0])
    fm = _tok_match(ga[0], gb[0])
    fuzzy_given = False
    if not fm:
        gx, gy = token_gender(ga[0]), token_gender(gb[0])
        if _fuzzy(ga[0], gb[0]) and not (gx and gy and gx != gy):
            fuzzy_given = True
        else:
            return r
    rest_ok = _rest_compatible(ga[1:], gb[1:])
    if not rest_ok:
        r.rest_conflict = fm in ("eq", "init") and sur == "eq"
        return r
    gen_mismatch = sufa != sufb and (sufa or sufb)
    omitted = len(ga) != len(gb)
    rel = []
    if fm == "nick":
        rel.append("nickname")
    if fm == "init":
        rel.append("initial")
    if fuzzy_given:
        rel.append("given spelling")
    if sur == "fuzzy":
        rel.append("surname spelling")
    if omitted:
        rel.append("middle name omitted/abbreviated")
    if gen_mismatch:
        rel.append("generation suffix differs")
    r.relation = ", ".join(rel) or "same name (title/punctuation only)"
    r.exact = not (fm == "nick" or fuzzy_given or sur == "fuzzy" or omitted or gen_mismatch)
    if fuzzy_given or sur == "fuzzy" or gen_mismatch:
        r.strength = "W"
    elif fm == "nick":
        r.strength = "M"
    else:
        r.strength = "S"
    return r


def compare_names(pa: Parsed, pb: Parsed) -> NameRel:
    """Name evidence between two keys (title/kin stripped, married-woman patterns recognised)."""
    # title / sex clashes ('mrs george little', the wife, is not 'mr george little'); only when the plain names relate
    sa, sb = pa.sex, pb.sex
    plain = _compare_core(pa.given, pa.surname, pb.given, pb.surname, pa.suffix, pb.suffix)
    if plain.strength:
        if (pa.wife_form and not pb.wife_form and sb == "m") or (pb.wife_form and not pa.wife_form and sa == "m"):
            return NameRel(clash="wife-of form vs male name")
        if (pa.title in TITLES_F and pb.title in TITLES_M) or (pb.title in TITLES_F and pa.title in TITLES_M):
            return NameRel(clash="title sex clash")
        if sa and sb and sa != sb:
            return NameRel(clash="given-name sex clash")

    best = NameRel()

    def consider(r):
        nonlocal best
        order = {"S": 3, "M": 2, "W": 1, "": 0}
        if order[r.strength] > order[best.strength] or (r.rest_conflict and not best.relation):
            best = r

    def variants(p):
        out = []  # (given, surname, married_flag)
        if p.wife_form:
            if p.maiden_surname:
                out.append((p.maiden_given, p.maiden_surname, True))
            return out
        out.append((p.given, p.surname, False))
        if p.husband_surname:     # 'olive lord (mrs edward morton)': also known as <given> <husband's surname>
            out.append((p.given, p.husband_surname, True))
        if p.maiden_surname:
            out.append((p.maiden_given, p.maiden_surname, True))
        return out

    for ga, sa_, ma in variants(pa):
        for gb, sb_, mb in variants(pb):
            r = _compare_core(ga, sa_, gb, sb_, pa.suffix, pb.suffix)
            if r.strength and (ma or mb):
                r.married = True
                r.relation = "married-woman pattern (" + r.relation + ")"
                if r.strength == "M" and "swapped" in r.relation:
                    continue
            consider(r)
    # wife-of forms: 'mrs william lord' vs a woman with the same surname -> weak relation only
    for w, o in ((pa, pb), (pb, pa)):
        if w.wife_form and not best.strength:
            if o.surname == w.surname and o.sex != "m" and not o.wife_form:
                best = NameRel("wife-of form (husband's name) vs same surname", "W", married=True, needs_face=True)
            elif o.wife_form and o.surname == w.surname and w.given and o.given:
                r = _compare_core(w.given, w.surname, o.given, o.surname, w.suffix, o.suffix)
                if r.strength:
                    best = r
    # 'mrs X Y (husband form)' pair: husband name embedded
    for a_, b_ in ((pa, pb), (pb, pa)):
        if a_.husband_surname and b_.wife_form and not best.strength:
            r = _compare_core(a_.husband_given, a_.husband_surname, b_.given, b_.surname, "", "")
            if r.strength:
                best = NameRel("married-woman pattern (" + r.relation + ")", r.strength, married=True)
    return best


# ------------------------------------------------------------------ face evidence
@dataclass
class FaceEvidence:
    n_faces_a: int = 0
    n_faces_b: int = 0
    n_pairs: int = 0
    max_cos: float = float("nan")
    mean_cos: float = float("nan")
    state: str = "none"   # none | contradict | weak_low | weak | support | strong


def face_evidence(emb, faces_a, faces_b, face_group) -> FaceEvidence:
    """Cosines between gallery faces of two keys, skipping pairs in the same exclusion group
    (same image, same photograph, near-duplicate, same source)."""
    ev = FaceEvidence(n_faces_a=len(faces_a), n_faces_b=len(faces_b))
    vals = []
    for fa in faces_a:
        for fb in faces_b:
            if fa == fb or face_group[fa] == face_group[fb]:
                continue
            vals.append(float(emb[fa] @ emb[fb]))
    ev.n_pairs = len(vals)
    if not vals:
        return ev
    ev.max_cos, ev.mean_cos = max(vals), float(np.mean(vals))
    if ev.max_cos >= FACE_STRONG:
        ev.state = "strong"
    elif ev.max_cos >= FACE_SUPPORT:
        ev.state = "support"
    elif ev.max_cos < FACE_CONTRADICT and ev.n_pairs >= MIN_CONTRA_PAIRS:
        ev.state = "contradict"
    elif ev.max_cos < FACE_CONTRADICT:
        ev.state = "weak_low"  # a single lone pair of faces that look different: not a contradiction, but not a basis for auto
    else:
        ev.state = "weak"
    return ev


# ------------------------------------------------------------------ tiering
def decide_tier(name: NameRel, face: FaceEvidence):
    """-> (tier, reason)."""
    if name.clash:
        return "reject", name.clash
    if not name.strength:
        return "reject", "surname differs / no name relation"
    if face.state == "contradict":
        return "reject", "faces clearly differ (max cos %.2f over %d pairs)" % (face.max_cos, face.n_pairs)
    if face.state == "strong":
        return "auto", "very strong faces + name relation"
    if name.married:
        if face.state == "support":
            return "auto", "married-woman pattern + supporting faces"
        return "review", "married-woman pattern, faces %s" % face.state
    if name.strength in ("S", "M"):
        if face.state == "weak_low" and not name.exact:
            return "review", "name variant but the only pair of faces looks different (max cos %.2f)" % face.max_cos
        return "auto", "strong name evidence, faces %s" % face.state
    return "review", "weak name evidence, faces %s" % face.state


@dataclass
class Candidate:
    a: str
    b: str
    tier: str
    reason: str
    name: NameRel
    face: FaceEvidence
    alias_key: str = ""
    canonical_key: str = ""
    source: str = ""
    cannot_link: bool = False


def choose_canonical(a, b, n_images):
    """Canonical = more images, then more name tokens without title, then no title, then alphabetical."""
    def score(k):
        p = parse_key(k)
        return (-n_images.get(k, 0), -(len(p.given) + 1), 1 if p.title else 0, k)
    first, second = sorted((a, b), key=score)
    return second, first  # (alias_key, canonical_key)


def detect(keys, n_images, key_faces, emb, face_group, external_pairs=(), decided_reject=(), decided_confirm=(),
           max_diff_surname=True):
    """keys: single-kind person keys. n_images: key -> number of images. key_faces: key -> [face indexes] of the gallery.
    external_pairs: [(a,b,source)] earlier suggestions to evaluate even without name relation (reported, e.g. reject).
    decided_reject / decided_confirm: sets of frozenset({a,b}) already decided by reviewers: not re-evaluated.
    Returns a list of Candidate sorted deterministically. Pure function; no I/O."""
    keys = sorted(set(keys))
    parsed = {k: parse_key(k) for k in keys}
    ext = {}
    for a, b, src in external_pairs:
        if a in parsed and b in parsed and a != b:
            ext.setdefault(frozenset((a, b)), src)
    out = {}
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            fs = frozenset((a, b))
            if fs in decided_reject or fs in decided_confirm:
                continue
            nm = compare_names(parsed[a], parsed[b])
            if nm.needs_face and fs not in ext:
                fe0 = face_evidence(emb, key_faces.get(a, []), key_faces.get(b, []), face_group)
                if fe0.state not in ("support", "strong"):
                    continue
            if not nm.strength and not nm.clash and fs not in ext:
                # interesting different-surname pairs: same first name AND faces that look alike
                pa, pb = parsed[a], parsed[b]
                if not (pa.given and pb.given and _tok_match(pa.given[0], pb.given[0]) in ("eq", "nick")):
                    continue
                fe = face_evidence(emb, key_faces.get(a, []), key_faces.get(b, []), face_group)
                if fe.state not in ("support", "strong"):
                    continue
            fe = face_evidence(emb, key_faces.get(a, []), key_faces.get(b, []), face_group)
            tier, reason = decide_tier(nm, fe)
            ak, ck = choose_canonical(a, b, n_images)
            out[fs] = Candidate(a=min(a, b), b=max(a, b), tier=tier, reason=reason, name=nm, face=fe,
                                alias_key=ak, canonical_key=ck, source=ext.get(fs, ""),
                                cannot_link=(tier == "reject") or nm.rest_conflict)
    cands = [out[k] for k in sorted(out, key=lambda s: tuple(sorted(s)))]
    # incompatible-middle-name pairs that were not otherwise listed still block chains
    cl = {frozenset((c.a, c.b)) for c in cands if c.cannot_link}
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            fs = frozenset((a, b))
            if fs in out or fs in cl or fs in decided_confirm:
                continue
            if fs in decided_reject:
                cl.add(fs)
                continue
            nm = compare_names(parsed[a], parsed[b])
            if nm.rest_conflict:
                cl.add(fs)
    cl |= set(decided_reject)
    _demote_chain_conflicts(cands, cl)
    return cands


def _demote_chain_conflicts(cands, cannot_link):
    """If the auto edges connect two keys that must not be one person (rejected, faces differ, incompatible
    middle names), every auto edge of that component is demoted to 'review' (the choice would be arbitrary)."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    # ambiguity: 'charles barry' fits both 'charles dummer barry' and 'charles edward barry', which cannot be one
    # person. Unless faces support the pair, such edges are not merged automatically.
    partners = defaultdict(list)
    for c in cands:
        if c.tier in ("auto", "review") and c.name.strength in ("S", "M") and not c.name.married:
            partners[c.a].append(c)
            partners[c.b].append(c)
    for k, cs in partners.items():
        for i, c1 in enumerate(cs):
            for c2 in cs[i + 1:]:
                o1 = c1.b if c1.a == k else c1.a
                o2 = c2.b if c2.a == k else c2.a
                if frozenset((o1, o2)) in cannot_link:
                    for c in (c1, c2):
                        if c.tier == "auto" and c.face.state not in ("support", "strong"):
                            c.tier = "review"
                            c.reason = "ambiguous: %r also fits a different person (%s)" % (k, c.reason)
    autos = [c for c in cands if c.tier == "auto"]
    for c in autos:
        parent[find(c.a)] = find(c.b)
    bad = set()
    for fs in cannot_link:
        a, b = tuple(fs)
        if a in parent and b in parent and find(a) == find(b):
            bad.add(find(a))
    for c in autos:
        if find(c.a) in bad:
            c.tier = "review"
            c.reason = "chain of automatic merges would join keys that cannot be one person (" + c.reason + ")"


def candidates_to_auto_rows(cands, status="provisional"):
    rows = []
    for c in cands:
        if c.tier != "auto":
            continue
        rows.append(dict(
            alias_key=c.alias_key, canonical_key=c.canonical_key, note=c.reason, tier="auto",
            name_relation=c.name.relation, name_strength=c.name.strength, face_state=c.face.state,
            face_pairs=c.face.n_pairs, face_max=_f(c.face.max_cos), face_mean=_f(c.face.mean_cos),
            n_faces_a=c.face.n_faces_a, n_faces_b=c.face.n_faces_b, status=status))
    rows.sort(key=lambda r: (r["alias_key"], r["canonical_key"]))
    return rows


AUTO_COLUMNS = ["alias_key", "canonical_key", "note", "tier", "name_relation", "name_strength", "face_state",
                "face_pairs", "face_max", "face_mean", "n_faces_a", "n_faces_b", "status"]
CAND_COLUMNS = ["key_a", "key_b", "alias_key", "canonical_key", "tier", "reason", "name_relation", "name_strength",
                "married_pattern", "face_state", "face_pairs", "face_max", "face_mean", "n_faces_a", "n_faces_b", "prior_source"]
DETECT_SOURCE = "alias_detect"


def candidates_to_rows(cands):
    rows = []
    for c in cands:
        rows.append(dict(key_a=c.a, key_b=c.b, alias_key=c.alias_key, canonical_key=c.canonical_key, tier=c.tier, reason=c.reason,
                         name_relation=c.name.relation, name_strength=c.name.strength, married_pattern=int(c.name.married),
                         face_state=c.face.state, face_pairs=c.face.n_pairs, face_max=_f(c.face.max_cos),
                         face_mean=_f(c.face.mean_cos), n_faces_a=c.face.n_faces_a, n_faces_b=c.face.n_faces_b,
                         prior_source=c.source))
    return rows


def suggestion_rows(cands, existing_pairs=()):
    """Rows for person_alias_suggestions.csv: all 'review' and 'auto' pairs not already listed (unordered)."""
    seen = {frozenset(p) for p in existing_pairs}
    rows = []
    for c in cands:
        if c.tier not in ("auto", "review") or frozenset((c.alias_key, c.canonical_key)) in seen:
            continue
        rows.append(dict(alias_key=c.alias_key, canonical_key=c.canonical_key, source="%s_%s" % (DETECT_SOURCE, c.tier),
                         cosine=_f(c.face.max_cos), shared_tokens=c.name.relation,
                         note=("PROVISIONALLY MERGED automatically; " if c.tier == "auto" else "") + c.reason))
    rows.sort(key=lambda r: (r["alias_key"], r["canonical_key"]))
    return rows


def _f(x):
    return "" if x != x else "%.3f" % x
