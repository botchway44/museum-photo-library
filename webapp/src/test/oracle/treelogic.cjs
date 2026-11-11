/* Pure helpers for the three tree pages: the collection hierarchy, the 'looks closer to' picture tree and the family tree (no DOM, no network).
 * Unit-tested in tests/js/treelogic.test.js. Wording rules: a 'looks closer to' branch is the computer's proposal; a family line is something
 * reviewers entered (confirmed only when at least two agree) and is never worked out from faces; names from file names are provisional. */
(function (root) {
  'use strict';
  var NAME_NOTE = 'file name says (provisional)';
  var NO_NAME = '(no name in the file name)';
  var CLOSER_NOTE = 'Branches are the computer’s proposals: faces that look closer to the one above. A number is a similarity score, not a probability, and it does not say that anyone is the same person or related.';
  var FAMILY_NOTE = 'Only relationships that reviewers entered are drawn here. They are never worked out from how faces look, from an album folder or from a shared name.';
  var HIER_NOTE = 'Names come from file names and are provisional. Folders and names are context only: they do not say who is in a photograph or who is related.';
  var CONFIRM_MIN = 2;
  var KINDS = [
    { value: 'parent', label: 'is a parent of' },
    { value: 'child', label: 'is a child of' },
    { value: 'spouse', label: 'is the spouse of' },
    { value: 'sibling', label: 'is a sibling of' }
  ];

  function num(v) { v = Number(v); return isFinite(v) ? v : 0; }
  function plural(n, one, many) { n = num(n); return n + ' ' + (n === 1 ? one : (many || one + 's')); }

  // ---------------------------------------------------------------- hierarchy: counts and keyboard
  function countsText(node) {
    if (!node) return '';
    var p = [];
    if (node.kind === 'root') { p.push(plural(node.count_folders, 'album folder')); p.push(plural(node.count_people, 'person', 'people')); p.push(plural(node.count_photos, 'photograph')); p.push(plural(node.count_faces, 'face')); }
    else if (node.kind === 'folder' || node.kind === 'nofolder') { p.push(plural(node.count_people, 'person', 'people')); p.push(plural(node.count_photos, 'photograph')); p.push(plural(node.count_faces, 'face')); }
    else if (node.kind === 'person' || node.kind === 'unnamed') { p.push(plural(node.count_photos, 'photograph')); p.push(plural(node.count_faces, 'face')); }
    else if (node.kind === 'photo') p.push(plural(node.count_faces, 'face'));
    return p.join(', ');
  }
  function kindWord(node) {
    return ({ root: 'Collection', folder: 'Album folder', nofolder: 'No album folder', person: 'Person', unnamed: 'No name', photo: 'Photograph', face: 'Face' })[node && node.kind] || '';
  }
  // can the row be opened? Loaded nodes say so with their children; a photograph that has not been loaded yet is openable when it has faces
  function expandable(node) {
    if (!node || node.leaf || node.kind === 'face' || node.kind === 'more') return false;
    if (node.children) return node.children.length > 0;
    if (node.kind === 'photo') return num(node.count_faces) > 0;
    return true;
  }
  function labelOf(node) {
    if (!node) return '';
    return node.kind === 'face' ? node.label : (node.label || node.name || node.file || NO_NAME);
  }
  function rowLabel(node) {
    var c = countsText(node);
    return kindWord(node) + ' ' + labelOf(node) + (node.name_note && node.kind !== 'photo' ? ' (' + NAME_NOTE + ')' : '') + (c ? ', ' + c : '');
  }

  // visible rows of a tree: nodes = [{key, children: [..] | null, ...}], isOpen(node) -> bool
  function flatten(nodes, isOpen, level, parent, out) {
    out = out || []; level = level || 1;
    (nodes || []).forEach(function (n, i, arr) {
      out.push({ node: n, level: level, parent: parent || null, pos: i + 1, size: arr.length });
      if (n.children && isOpen(n)) flatten(n.children, isOpen, level + 1, n, out);
    });
    return out;
  }
  // the WAI-ARIA tree keys. rows = flatten(...); i = focused row; returns {type: 'focus'|'expand'|'collapse'|'activate', index?} or null
  function keyNav(rows, i, key, isOpen) {
    if (!rows.length) return null;
    i = Math.max(0, Math.min(rows.length - 1, i));
    var r = rows[i], n = r.node;
    if (key === 'ArrowDown') return i + 1 < rows.length ? { type: 'focus', index: i + 1 } : null;
    if (key === 'ArrowUp') return i > 0 ? { type: 'focus', index: i - 1 } : null;
    if (key === 'Home') return { type: 'focus', index: 0 };
    if (key === 'End') return { type: 'focus', index: rows.length - 1 };
    if (key === 'ArrowRight') {
      if (!expandable(n)) return null;
      if (!isOpen(n)) return { type: 'expand' };
      return n.children && n.children.length && i + 1 < rows.length && rows[i + 1].parent === n ? { type: 'focus', index: i + 1 } : null;
    }
    if (key === 'ArrowLeft') {
      if (expandable(n) && isOpen(n)) return { type: 'collapse' };
      if (r.parent) { for (var j = i - 1; j >= 0; j--) if (rows[j].node === r.parent) return { type: 'focus', index: j }; }
      return null;
    }
    if (key === 'Enter' || key === ' ') return { type: 'activate' };
    return null;
  }
  // type a letter: the next visible row (after the focused one, wrapping) whose label starts with the typed text
  function typeahead(rows, from, text) {
    var t = String(text || '').toLowerCase();
    if (!t || !rows.length) return -1;
    for (var k = 1; k <= rows.length; k++) {
      var j = (from + (t.length === 1 ? k : k - 1) + rows.length) % rows.length;
      if (labelOf(rows[j].node).toLowerCase().indexOf(t) === 0) return j;
    }
    return -1;
  }

  // ---------------------------------------------------------------- picture tree
  function closerText(score) { return 'looks closer to (' + num(score).toFixed(2) + ')'; }
  function closerLine(parentLabel, score) { return 'looks closer to ' + (parentLabel || NO_NAME) + ' (' + num(score).toFixed(2) + ')'; }
  function closerStatus(status) {
    if (status === 'confirmed') return 'Reviewers agree they are the same person';
    if (status === 'rejected') return 'Reviewers say they are different people';
    return 'Proposed by the computer, not checked by reviewers';
  }
  function parsePicture(search) {
    var p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
    var b = Number(p.get('branches')), d = Number(p.get('depth'));
    return { root: (p.get('root') || '').slice(0, 220), branches: b >= 1 && b <= 8 ? Math.floor(b) : 5, depth: d === 1 ? 1 : 2, rejected: p.get('rejected') === '1' };
  }
  function pictureHref(rootId, o) {
    o = o || {};
    var p = new URLSearchParams();
    if (rootId) p.set('root', rootId);
    if (o.branches && Number(o.branches) !== 5) p.set('branches', String(o.branches));
    if (o.depth && Number(o.depth) === 1) p.set('depth', '1');
    if (o.rejected) p.set('rejected', '1');
    var t = p.toString();
    return 'picturetree.html' + (t ? '?' + t : '');
  }
  function pictureQuery(s) {
    var o = { root: s.root, branches: s.branches, depth: s.depth };
    if (s.rejected) o.rejected = 1;
    return o;
  }
  function hierarchyHref() { return 'hierarchy.html'; }
  function familyHref(person) { return 'family.html' + (person ? '?root=' + encodeURIComponent(person) : ''); }
  function parseFamily(search) {
    var p = new URLSearchParams(String(search || '').replace(/^\?/, ''));
    var show = (p.get('show') || '').split(',').filter(function (x) { return x === 'proposed' || x === 'confirmed' || x === 'rejected'; });
    var d = Number(p.get('depth'));
    return { root: (p.get('root') || '').slice(0, 220), depth: d >= 1 && d <= 4 ? Math.floor(d) : 3, show: show.length ? show : ['proposed', 'confirmed'] };
  }
  function familyQuery(s) { return { root: s.root, depth: s.depth, show: s.show.join(',') }; }
  // the name part of a graph id ('p:ada lovelace') or a name typed as it is
  function personFromId(id) { return String(id || '').replace(/^p:/i, ''); }

  // ---------------------------------------------------------------- family tree: wording
  function kindLabel(kind) { for (var i = 0; i < KINDS.length; i++) if (KINDS[i].value === kind) return KINDS[i].label; return kind; }
  function relSentence(link) { return (link.a_label || link.a) + ' ' + kindLabel(link.kind) + ' ' + (link.b_label || link.b); }
  function relStatusText(link) {
    var a = num(link.n_agree), d = num(link.n_disagree), need = num(link.need) || CONFIRM_MIN;
    if (link.status === 'confirmed') return 'Confirmed: ' + plural(a, 'reviewer') + ' agree' + (a === 1 ? 's' : '') + ' and nobody disagrees';
    if (link.status === 'rejected') return 'Marked wrong by ' + plural(d, 'reviewer') + ' (nobody says it is right)';
    if (d) return 'Proposed and disputed: ' + a + ' agree, ' + d + ' disagree. It needs ' + need + ' agreeing reviewers and nobody disagreeing to be confirmed.';
    return 'Proposed: ' + plural(a, 'reviewer') + ' so far. It needs ' + need + ' agreeing reviewers to be confirmed.';
  }
  function relChip(status) { return status === 'confirmed' ? 'Confirmed' : status === 'rejected' ? 'Marked wrong' : 'Proposed'; }
  function mineText(link) {
    if (link.mine === 'agree') return 'You entered this.';
    if (link.mine === 'disagree') return 'You said this is wrong.';
    return 'You have not answered this.';
  }
  function familySummary(f) {
    if (!f) return '';
    var c = f.counts || { people: 0, links: 0, by_status: {} }, b = c.by_status || {};
    var parts = [plural(c.people, 'person', 'people'), plural(c.links, 'relationship')];
    if (b.confirmed) parts.push(b.confirmed + ' confirmed');
    if (b.proposed) parts.push(b.proposed + ' proposed');
    if (b.rejected) parts.push(b.rejected + ' marked wrong');
    return parts.join(', ');
  }

  // ---------------------------------------------------------------- family tree: layout (rows by generation, in logical units)
  var SLOT = 132, ROW = 150, R = 30, MARGIN = 54;
  function familyLayout(people, links) {
    people = people || []; links = links || [];
    var rows = {}, gens = [];
    people.forEach(function (p) {
      var g = num(p.generation);
      if (!rows[g]) { rows[g] = []; gens.push(g); }
      rows[g].push(p.key);
    });
    gens.sort(function (a, b) { return a - b; });
    // order inside a generation: brothers and sisters stand together (siblings are linked through each other), and a person with a spouse in the
    // same generation stands at the end of that group with the spouse right next to them
    var sib = {}, spouse = {};
    links.forEach(function (l) {
      if (l.kind === 'sibling') { (sib[l.a] = sib[l.a] || []).push(l.b); (sib[l.b] = sib[l.b] || []).push(l.a); }
      if (l.kind === 'spouse') { (spouse[l.a] = spouse[l.a] || []).push(l.b); (spouse[l.b] = spouse[l.b] || []).push(l.a); }
    });
    gens.forEach(function (g) {
      var r = rows[g], inRow = {}, placed = {}, out = [];
      r.forEach(function (k) { inRow[k] = true; });
      function partners(k) { return (spouse[k] || []).filter(function (x) { return inRow[x]; }); }
      r.forEach(function (k) {
        if (placed[k]) return;
        var comp = [k], seen = {}, i = 0;
        seen[k] = true;
        while (i < comp.length) { (sib[comp[i]] || []).forEach(function (x) { if (inRow[x] && !seen[x] && !placed[x]) { seen[x] = true; comp.push(x); } }); i++; }
        var plain = comp.filter(function (x) { return !partners(x).length; }), coupled = comp.filter(function (x) { return partners(x).length; });
        plain.concat(coupled).forEach(function (x) {
          if (placed[x]) return;
          placed[x] = true; out.push(x);
          partners(x).forEach(function (y) { if (!placed[y]) { placed[y] = true; out.push(y); } });
        });
      });
      rows[g] = out;
    });
    var widest = 1;
    gens.forEach(function (g) { widest = Math.max(widest, rows[g].length); });
    var width = widest * SLOT + 2 * MARGIN, height = gens.length * ROW + 2 * MARGIN - (ROW - 2 * R - 40);
    var pos = {};
    gens.forEach(function (g, ri) {
      var r = rows[g], x0 = (width - r.length * SLOT) / 2 + SLOT / 2;
      r.forEach(function (k, i) { pos[k] = { x: x0 + i * SLOT, y: MARGIN + R + ri * ROW }; });
    });
    return { pos: pos, width: width, height: Math.max(height, 2 * MARGIN + 2 * R), r: R, gens: gens, rows: rows };
  }
  // path of one relationship line between two laid-out people; returns {d, mx, my}
  function edgePath(kind, pa, pb, r) {
    r = r || R;
    var dx = pb.x - pa.x, dy = pb.y - pa.y, adjacent = Math.abs(dy) < 1 && Math.abs(dx) <= SLOT * 1.01;
    if (kind === 'parent') {
      if (Math.abs(dy) < 1) { var mid = Math.min(pa.y, pb.y) - r - 34; return { d: 'M' + pa.x + ',' + (pa.y - r) + ' C' + pa.x + ',' + mid + ' ' + pb.x + ',' + mid + ' ' + pb.x + ',' + (pb.y - r), mx: (pa.x + pb.x) / 2, my: mid + 6 }; }
      var down = dy > 0, y1 = pa.y + (down ? r : -r), y2 = pb.y + (down ? -r : r), my = (y1 + y2) / 2;
      return { d: 'M' + pa.x + ',' + y1 + ' C' + pa.x + ',' + my + ' ' + pb.x + ',' + my + ' ' + pb.x + ',' + y2, mx: (pa.x + pb.x) / 2, my: my };
    }
    if (kind === 'spouse' && adjacent) {
      var s = dx > 0 ? 1 : -1;
      return { d: 'M' + (pa.x + s * r) + ',' + pa.y + ' L' + (pb.x - s * r) + ',' + pb.y, mx: (pa.x + pb.x) / 2, my: pa.y - 8 };
    }
    var y = Math.min(pa.y, pb.y) - r - (kind === 'spouse' ? 22 : 36);
    return { d: 'M' + pa.x + ',' + (pa.y - r) + ' C' + pa.x + ',' + y + ' ' + pb.x + ',' + y + ' ' + pb.x + ',' + (pb.y - r), mx: (pa.x + pb.x) / 2, my: y + 8 };
  }
  function lineLook(status) {
    if (status === 'confirmed') return { cls: 'fedge confirmed', width: 4, dash: '' };
    if (status === 'rejected') return { cls: 'fedge rejected', width: 3, dash: '2 7' };
    return { cls: 'fedge proposed', width: 3, dash: '9 6' };
  }
  function shortLabel(s, n) { s = String(s || ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; }

  var exp = { NAME_NOTE: NAME_NOTE, NO_NAME: NO_NAME, CLOSER_NOTE: CLOSER_NOTE, FAMILY_NOTE: FAMILY_NOTE, HIER_NOTE: HIER_NOTE, CONFIRM_MIN: CONFIRM_MIN, KINDS: KINDS,
              SLOT: SLOT, ROW: ROW, R: R, plural: plural, countsText: countsText, kindWord: kindWord, expandable: expandable, labelOf: labelOf, rowLabel: rowLabel,
              flatten: flatten, keyNav: keyNav, typeahead: typeahead, closerText: closerText, closerLine: closerLine, closerStatus: closerStatus,
              parsePicture: parsePicture, pictureHref: pictureHref, pictureQuery: pictureQuery, hierarchyHref: hierarchyHref, familyHref: familyHref,
              parseFamily: parseFamily, familyQuery: familyQuery, personFromId: personFromId, kindLabel: kindLabel, relSentence: relSentence,
              relStatusText: relStatusText, relChip: relChip, mineText: mineText, familySummary: familySummary, familyLayout: familyLayout, edgePath: edgePath,
              lineLook: lineLook, shortLabel: shortLabel };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.TreeLogic = exp;
})(typeof window !== 'undefined' ? window : this);
