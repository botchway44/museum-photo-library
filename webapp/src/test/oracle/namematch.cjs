/* Name matching for the name combobox (pure, no DOM; node tests in tests/js/namematch.test.js).
 *  fold(s)            case, accent and punctuation insensitive key ("Zoe  O'Neil-Smith" -> "zoe oneil smith")
 *  tidy(s)            trims and collapses whitespace only; the spelling is kept exactly as typed
 *  prepare(list)      [{name, count}] -> entries with a folded key and words
 *  rank(entries, q, limit)   typeahead: prefix matches first, then word-start matches, then other substring matches; ties by number of
 *                     photographs (most first), then alphabetical. An empty query lists everything (most photographs first).
 *  status(entries, typed)    {state: 'empty'|'known'|'new', hint: {name,count}|null}; 'known' = in the list exactly (whitespace normalised);
 *                     hint = a near match (case/accents/punctuation/title, nickname, one edit) from nearScore, never applied automatically.
 *  nearScore(a, b)    port of cv_experiments/namehint.py near_score (parity test: tests/test_namematch_parity.py)
 * Nothing here corrects or merges names.
 */
(function (root) {
  'use strict';
  var T = (typeof module !== 'undefined' && module.exports) ? require('./nicknames.cjs') : root.NameTables;

  function stripAccents(s) { return String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
  function fold(s) { return stripAccents(s).toLowerCase().replace(/['\u2019]/g, '').replace(/[^a-z0-9\u0370-\uffff]+/g, ' ').trim().replace(/\s+/g, ' '); }
  function tidy(s) { return String(s || '').replace(/\s+/g, ' ').trim(); }
  function plural(n) { return n + ' photograph' + (n === 1 ? '' : 's'); }

  function prepare(list) {
    return (list || []).map(function (n) {
      var f = fold(n.name);
      return { name: n.name, count: n.count | 0, fold: f, words: f ? f.split(' ') : [] };
    });
  }

  function cmp(a, b) {
    if (a.kind !== b.kind) return a.kind - b.kind;
    if (a.e.count !== b.e.count) return b.e.count - a.e.count;
    if (a.e.fold !== b.e.fold) return a.e.fold < b.e.fold ? -1 : 1;
    return a.e.name < b.e.name ? -1 : (a.e.name > b.e.name ? 1 : 0);
  }
  /* kind 0 = whole name starts with the query, 1 = every query word starts some word of the name, 2 = every query word occurs inside the name */
  function kindOf(e, qf, qw) {
    if (!qf) return 2;
    if (e.fold.indexOf(qf) === 0) return 0;
    var wordOk = qw.every(function (t) { return e.words.some(function (w) { return w.indexOf(t) === 0; }); });
    if (wordOk) return 1;
    if (e.fold.indexOf(qf) >= 0 || qw.every(function (t) { return e.fold.indexOf(t) >= 0; })) return 2;
    return -1;
  }
  function rank(entries, q, limit) {
    var qf = fold(q), qw = qf ? qf.split(' ') : [], out = [];
    entries.forEach(function (e) { var k = kindOf(e, qf, qw); if (k >= 0) out.push({ e: e, kind: k }); });
    out.sort(cmp);
    var total = out.length;
    if (limit) out = out.slice(0, limit);
    var res = out.map(function (o) { return { name: o.e.name, count: o.e.count, kind: o.kind }; });
    res.total = total;
    return res;
  }

  // ---- near match (port of cv_experiments/namehint.py and the helpers of cv_experiments/aliases.py it uses)
  var TITLES = {}; T.titles.forEach(function (t) { TITLES[t] = 1; });
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function dl(a, b) {
    var la = a.length, lb = b.length, d = [], i, j;
    for (i = 0; i <= la; i++) { d.push([]); for (j = 0; j <= lb; j++) d[i].push(0); d[i][0] = i; }
    for (j = 0; j <= lb; j++) d[0][j] = j;
    for (i = 1; i <= la; i++) for (j = 1; j <= lb; j++) {
      var c = a[i - 1] === b[j - 1] ? 0 : 1;
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
    return d[la][lb];
  }
  function formal(tok) { return has(T.forms, tok) ? T.forms[tok] : [tok]; }
  function nickEq(a, b) {
    if (a === b) return false;
    var fa = formal(a), fb = formal(b), shared = fa.some(function (x) { return fb.indexOf(x) >= 0; });
    return shared && (has(T.forms, a) || has(T.forms, b));
  }
  function tokMatch(a, b) {
    if (a === b) return 'eq';
    if ((a.length === 1 || b.length === 1) && a[0] === b[0]) return 'init';
    if (nickEq(a, b)) return 'nick';
    return '';
  }
  function fuzzy(a, b) { return Math.min(a.length, b.length) >= T.fuzzy_min_len && a !== b && dl(a, b) <= 1; }
  function restCompatible(ra, rb) {
    var short = ra.length <= rb.length ? ra : rb, long_ = ra.length <= rb.length ? rb : ra, j = 0;
    for (var i = 0; i < short.length; i++) {
      while (j < long_.length && !tokMatch(short[i], long_[j])) j++;
      if (j === long_.length) return false;
      j++;
    }
    return true;
  }
  function parts(s) {
    var key = stripAccents(s).toLowerCase().split(/\s+/).filter(Boolean).join(' ');
    var m = /^(.*?)\s*\(([^()]*)\)\s*$/.exec(key);
    var main = m ? m[1] : key;
    var toks = main.replace(/[^\w\s']/g, ' ').replace(/_/g, ' ').split(/\s+/).filter(Boolean);
    var suffix = '', out = [];
    for (var i = 0; i < toks.length; i++) {
      var t = toks[i].replace(/^'+|'+$/g, '');
      if (!t) continue;
      if (i === 0 && has(TITLES, t) && toks.length > 1) continue;
      if (has(T.suffix, t) && i === toks.length - 1 && out.length) { suffix = T.suffix[t]; continue; }
      out.push(t);
    }
    return { toks: out, suffix: suffix };
  }
  function nearScore(typed, known) {
    var a = parts(typed), b = parts(known);
    if (a.toks.length < 2 || b.toks.length < 2 || (a.suffix && b.suffix && a.suffix !== b.suffix)) return null;
    var ga = a.toks.slice(0, -1), gb = b.toks.slice(0, -1), sa = a.toks[a.toks.length - 1], sb = b.toks[b.toks.length - 1], score = 0;
    if (sa !== sb) { if (!fuzzy(sa, sb)) return null; score += 1; }
    if (ga[0] !== gb[0]) { if (!(tokMatch(ga[0], gb[0]) || fuzzy(ga[0], gb[0]))) return null; score += 1; }
    if (!restCompatible(ga.slice(1), gb.slice(1))) return null;
    if (ga.length !== gb.length) score += 1;
    return score;
  }

  function status(entries, typed) {
    var t = tidy(typed);
    if (!t) return { state: 'empty', hint: null };
    var exact = entries.some(function (e) { return e.name === t; });
    var best = null;
    if (t.length >= 4) entries.forEach(function (e) {
      if (e.name === t) return;
      var s = nearScore(t, e.name);
      if (s === null) return;
      if (!best || s < best.s || (s === best.s && (e.count > best.e.count || (e.count === best.e.count && e.name < best.e.name)))) best = { s: s, e: e };
    });
    return { state: exact ? 'known' : 'new', hint: !exact && best ? { name: best.e.name, count: best.e.count } : null };
  }

  var api = { fold: fold, tidy: tidy, plural: plural, prepare: prepare, rank: rank, status: status, nearScore: nearScore };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.NameMatch = api;
})(typeof window !== 'undefined' ? window : this);
