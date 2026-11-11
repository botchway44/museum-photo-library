/* Pure helpers for Browse, the Photo page, "More like this" and the Graph (no DOM, no network). Unit-tested in tests/js/explorelogic.test.js.
 * Wording rule for everything here: a link is a PROPOSAL ("looks similar"), never a claim of identity, and a name from a file name is provisional. */
(function (root) {
  'use strict';
  var NAME_NOTE = 'file name says (provisional)';
  var NO_NAME = '(no name in the file name)';
  var SIMILARITY_HELP = 'A higher number means the computer finds the two faces more alike. It is a similarity score, not a probability, and it does not say they are the same person.';
  var GRAPH_LINE = 'Lines are the computer’s suggestions that two faces look similar. They are not confirmed identities.';
  var FOLDER_NOTE = 'Photographs in one album folder were filed together. That is context only: it does not say the people are related or who they are.';
  var CHAIN_MAX = 8;

  function num(v) { v = Number(v); return isFinite(v) ? v : 0; }
  function scoreText(score) { return 'looks similar (' + num(score).toFixed(2) + ')'; }
  function displayName(item) { return item && item.name ? item.name : NO_NAME; }
  function titleOf(item) { return item && (item.name || item.file || item.label) ? (item.name || item.label || item.file) : NO_NAME; }

  // what reviewers have said about a pair of faces: answer = same | different | none (agreement of at least two reviewers), mine = my own answer
  function answerText(answer, mine) {
    var a = answer === 'same' ? 'Reviewers agree: same person' : answer === 'different' ? 'Reviewers agree: different people' : 'No agreed reviewer answer yet';
    var m = mine === 'same' ? 'You said: same person' : mine === 'different' ? 'You said: different people' : mine === 'unsure' ? 'You were not sure' : '';
    return m ? a + '. ' + m + '.' : a + '.';
  }
  function statusText(status) {
    if (status === 'confirmed') return 'Confirmed by reviewers (same person)';
    if (status === 'rejected') return 'Reviewers say these are different people';
    return 'Proposed by the computer (not checked by reviewers)';
  }
  // the chain of "more like this" steps: [{id, label}]. Going back to a photo already in the chain cuts the chain there; it never grows past CHAIN_MAX.
  function chainPush(chain, entry) {
    chain = (chain || []).slice();
    for (var i = 0; i < chain.length; i++) if (chain[i].id === entry.id) return chain.slice(0, i + 1);
    chain.push({ id: entry.id, label: entry.label || entry.id });
    while (chain.length > CHAIN_MAX) chain.splice(1, 1);   // keep where you started and the latest steps
    return chain;
  }
  function chainTrim(chain, index) { return (chain || []).slice(0, Math.max(1, Math.min(chain.length, index + 1))); }

  // ---------------------------------------------------------------- Browse state <-> URL
  var VIEWS = ['photos', 'people', 'folders'];
  function parseBrowse(search) {
    var p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
    var v = p.get('view');
    return { view: VIEWS.indexOf(v) >= 0 ? v : 'photos', q: (p.get('q') || '').slice(0, 100), album: (p.get('album') || '').slice(0, 200), cat: (p.get('cat') || '').slice(0, 20),
             person: (p.get('person') || '').slice(0, 200), has: p.get('has') === '1' };
  }
  function browseQuery(s, offset, limit) {
    var o = {};
    if (s.q) o.q = s.q;
    if (s.album) o.album = s.album;
    if (s.cat) o.cat = s.cat;
    if (s.person) o.person = s.person;
    if (s.has) o.has_suggestions = 1;
    if (offset) o.offset = offset;
    if (limit) o.limit = limit;
    return o;
  }
  function browseHref(s) {
    var p = new URLSearchParams();
    if (s.view && s.view !== 'photos') p.set('view', s.view);
    if (s.q) p.set('q', s.q);
    if (s.album) p.set('album', s.album);
    if (s.cat) p.set('cat', s.cat);
    if (s.person) p.set('person', s.person);
    if (s.has) p.set('has', '1');
    var t = p.toString();
    return 'browse.html' + (t ? '?' + t : '');
  }
  function photoHref(id, back) { return 'photo.html?id=' + encodeURIComponent(id) + (back ? '&back=' + encodeURIComponent(back) : ''); }
  // a safe "back" target: only a Browse, Graph or tree page of this site
  function safeBack(v) {
    v = String(v || '');
    return /^(browse|graph|hierarchy|picturetree|family)\.html(\?[A-Za-z0-9%_.~=&+:\-]*)?$/.test(v) ? v : 'browse.html';
  }
  function graphHref(center, o) {
    o = o || {};
    var p = new URLSearchParams();
    if (center) p.set('center', center);
    if (o.depth && Number(o.depth) !== 1) p.set('depth', String(o.depth));
    if (o.album) p.set('album', o.album);
    if (o.min !== undefined && o.min !== null && o.min !== '' && num(o.min) !== GRAPH_DEFAULTS.min) p.set('min', String(num(o.min)));
    if (o.show && o.show.join(',') !== GRAPH_DEFAULTS.show.join(',')) p.set('show', o.show.join(','));
    var t = p.toString();
    return 'graph.html' + (t ? '?' + t : '');
  }
  var GRAPH_DEFAULTS = { depth: 1, min: 0.3, album: '', show: ['proposed', 'confirmed', 'rejected'] };
  function parseGraph(search) {
    var p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
    var d = Number(p.get('depth')), m = p.get('min') === null ? GRAPH_DEFAULTS.min : Number(p.get('min'));
    var show = (p.get('show') || '').split(',').filter(function (x) { return x === 'proposed' || x === 'confirmed' || x === 'rejected'; });
    return { center: (p.get('center') || '').slice(0, 220), depth: d === 2 ? 2 : 1, min: isFinite(m) ? Math.max(0, Math.min(0.95, Math.round(m * 100) / 100)) : GRAPH_DEFAULTS.min,
             album: (p.get('album') || '').slice(0, 200), show: show.length ? show : GRAPH_DEFAULTS.show.slice() };
  }
  function graphQuery(s) {
    var o = { depth: s.depth, min_score: s.min, show: s.show.join(',') };
    if (s.center) o.center = s.center;
    if (s.album) o.album = s.album;
    return o;
  }
  function isGroupId(id) { return /^[pa]:/.test(String(id || '')); }

  // ---------------------------------------------------------------- keyboard: moving through a grid, stepping through faces
  function gridMove(i, key, cols, n) {
    if (n <= 0) return -1;
    cols = Math.max(1, cols | 0);
    var j = i;
    if (key === 'ArrowRight') j = i + 1;
    else if (key === 'ArrowLeft') j = i - 1;
    else if (key === 'ArrowDown') j = i + cols;
    else if (key === 'ArrowUp') j = i - cols;
    else if (key === 'Home') j = 0;
    else if (key === 'End') j = n - 1;
    else return i;
    return Math.max(0, Math.min(n - 1, j));
  }
  function faceStep(i, delta, n) { return n > 0 ? ((i + delta) % n + n) % n : 0; }

  // ---------------------------------------------------------------- flag / comment
  var REASONS = [
    { value: 'wrong_name', label: 'The name is wrong' },
    { value: 'not_a_face', label: 'A box is not a face (or a face is missing)' },
    { value: 'duplicate', label: 'This is a duplicate of another photograph' },
    { value: 'other', label: 'Something else (say what in the note)' }
  ];
  var LEGACY_REASONS = { missing_face: 'A face is missing (older flag)', wrong_box: 'A box is in the wrong place (older flag)' };
  function reasonLabel(v) {
    for (var i = 0; i < REASONS.length; i++) if (REASONS[i].value === v) return REASONS[i].label;
    return LEGACY_REASONS[v] || 'Something else';
  }
  function reasonOptions(current) { return LEGACY_REASONS[current] ? REASONS.concat([{ value: current, label: LEGACY_REASONS[current] }]) : REASONS; }
  function flagBody(comment, flag, reason, note) {
    return { comment: String(comment || '').slice(0, 2000), flag: !!flag, flag_note: flag ? String(note || '').slice(0, 1000) : '', flag_extra: flag ? String(reason || 'other').slice(0, 100) : '' };
  }

  // ---------------------------------------------------------------- the graph's plain-language messages
  function truncationText(g) {
    if (!g || !g.truncated) return '';
    var n = g.counts ? g.counts.nodes : 0;
    return 'Showing the ' + n + ' strongest' + (g.omitted_nodes ? ' (' + g.omitted_nodes + ' more were left out)' : '') + '. Raise the minimum similarity, choose one album folder or go one step instead of two to see fewer.';
  }
  function graphSummary(g) {
    if (!g) return '';
    var c = g.counts || { nodes: 0, edges: 0, by_status: {} }, bs = c.by_status || {};
    var what = g.level === 'group' ? 'people and folders' : 'photographs';
    var parts = [c.nodes + ' ' + what, c.edges + ' ' + (c.edges === 1 ? 'line' : 'lines')];
    if (bs.confirmed) parts.push(bs.confirmed + ' confirmed');
    if (bs.rejected) parts.push(bs.rejected + ' marked different');
    return parts.join(', ');
  }
  function emptyGraphText(g) {
    if (g && g.available === false) return 'This package has no “looks like” links yet, so there is nothing to draw. Ask your project lead for a package built with neighbours.';
    return 'No lines at this minimum similarity. Lower it, or show more kinds of line.';
  }

  var exp = { NAME_NOTE: NAME_NOTE, NO_NAME: NO_NAME, SIMILARITY_HELP: SIMILARITY_HELP, GRAPH_LINE: GRAPH_LINE, FOLDER_NOTE: FOLDER_NOTE, CHAIN_MAX: CHAIN_MAX, VIEWS: VIEWS,
              GRAPH_DEFAULTS: GRAPH_DEFAULTS, REASONS: REASONS, scoreText: scoreText, displayName: displayName, titleOf: titleOf, answerText: answerText, statusText: statusText,
              chainPush: chainPush, chainTrim: chainTrim, parseBrowse: parseBrowse, browseQuery: browseQuery, browseHref: browseHref, photoHref: photoHref, safeBack: safeBack,
              graphHref: graphHref, parseGraph: parseGraph, graphQuery: graphQuery, isGroupId: isGroupId, gridMove: gridMove, faceStep: faceStep, reasonLabel: reasonLabel,
              reasonOptions: reasonOptions, flagBody: flagBody, truncationText: truncationText, graphSummary: graphSummary, emptyGraphText: emptyGraphText };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.ExploreLogic = exp;
})(typeof window !== 'undefined' ? window : this);
