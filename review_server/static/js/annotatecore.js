/* Pure helpers of the web face-labelling page (no DOM): mapping between the server's per-image records and the AnnMath state,
 * which pass an image is shown in, conflict summaries, status texts. Unit-tested in tests/js/web_annotate.test.js. */
(function (root) {
  'use strict';
  var STATUSES = ['pending', 'accepted', 'rejected', 'unassessable'];

  // server record {image_decision, skip_reason, updated_at, faces:[{face_id, source, model_face_id, status, x,y,w,h, person_name, certainty, evidence, edited}]}
  // -> AnnMath image record {decision, skip_reason, updated_at, faces}
  function recordToImage(rec) {
    return {
      decision: rec.image_decision || '', skip_reason: rec.skip_reason || '', updated_at: rec.updated_at || '',
      faces: (rec.faces || []).map(function (f) {
        return { face_id: f.face_id, source: f.source, model_face_id: f.model_face_id || '', status: STATUSES.indexOf(f.status) >= 0 ? f.status : 'pending',
          x: f.x, y: f.y, w: f.w, h: f.h, person_name: f.person_name || '', certainty: f.certainty || '', evidence: f.evidence || '', reviewer: '' };
      })
    };
  }
  // AnnMath image record -> PUT body (mode and base_updated_at are added when the request is sent)
  function imageToBody(img) {
    return {
      image_decision: img.decision || '', skip_reason: img.decision === 'skip' ? (img.skip_reason || '') : '',
      faces: img.faces.map(function (f) {
        return { face_id: f.face_id, source: f.source, model_face_id: f.model_face_id || '', status: f.status || 'pending',
          x: f.x, y: f.y, w: f.w, h: f.h, person_name: f.person_name || '', certainty: f.certainty || '', evidence: f.evidence || '' };
      })
    };
  }

  // which pass is shown: 'blind' until the model boxes are unlocked, then 'assisted' (or the frozen blind pass on request)
  function viewMode(entry, showBlindPass) {
    if (!entry.blind) return 'assisted';
    if (!entry.unlocked) return 'blind';
    return showBlindPass ? 'blind' : 'assisted';
  }
  function readOnly(entry, mode) { return !!entry.blind && !!entry.unlocked && mode === 'blind'; }

  // image metadata object AnnMath works with: model faces only in the assisted pass
  function metaFor(entry, detail, mode) {
    var im = detail && detail.image ? detail.image : entry;
    return { id: entry.id, category: im.category || '', album: im.album || '', w: im.w, h: im.h, dw: im.dw || im.w, dh: im.dh || im.h,
      scale: im.scale || 1, faces: mode === 'assisted' ? (im.faces || []).map(function (f) { return { id: f.id, box: f.box.slice(), score: f.score }; }) : [] };
  }

  function describe(rec) {
    if (!rec) return { decision: 'none', faces: 0, names: [], text: 'no saved version' };
    var names = (rec.faces || []).filter(function (f) { return f.person_name; }).map(function (f) { return f.person_name; });
    var acc = (rec.faces || []).filter(function (f) { return f.status === 'accepted'; }).length;
    var dec = rec.image_decision || 'not finished';
    return { decision: dec, faces: (rec.faces || []).length, accepted: acc, names: names,
      text: dec + (rec.image_decision === 'skip' && rec.skip_reason ? ' (' + rec.skip_reason + ')' : '') + ', ' + (rec.faces || []).length + ' box(es), ' + acc + ' accepted' +
        (names.length ? ', names: ' + names.join('; ') : '') };
  }
  function describeLocal(img) {
    return describe({ image_decision: img.decision, skip_reason: img.skip_reason, faces: img.faces });
  }

  // text of the header indicator; conflicts = number of images waiting for a decision
  function saveText(sv, conflicts, dirty) {
    if (conflicts) return { cls: 'failed', text: conflicts + ' image' + (conflicts === 1 ? '' : 's') + ' saved elsewhere: choose a version' };
    if (sv.cls === 'saved' && dirty) return { cls: 'saving', text: 'Saving...' };
    return sv;
  }

  function progressText(p, pendingPerMode) {
    var b = p.blind, a = p.assisted;
    var t = 'Blind ' + b.done + '/' + b.total + (b.skipped ? ' (skipped ' + b.skipped + ')' : '') + ' | Assisted ' + a.done + '/' + a.total + (a.skipped ? ' (skipped ' + a.skipped + ')' : '');
    return t;
  }
  // progress recomputed from the local view of the decisions (so the header updates before the server answers)
  function localProgress(entries, stateOf) {
    var p = { blind: { total: 0, done: 0, skipped: 0 }, assisted: { total: 0, done: 0, skipped: 0 } };
    entries.forEach(function (e) {
      var b = stateOf(e.id, 'blind'), a = stateOf(e.id, 'assisted');
      if (e.blind) {
        p.blind.total++;
        if (b === 'done') p.blind.done++; else if (b === 'skip') p.blind.skipped++;
      }
      if (!e.blind || e.unlocked) {
        p.assisted.total++;
        if (a === 'done') p.assisted.done++; else if (a === 'skip') p.assisted.skipped++;
      }
    });
    return p;
  }

  function matchesFilter(decision, filter) {
    if (filter === 'unannotated') return !decision;
    if (filter === 'done') return decision === 'done';
    if (filter === 'skip') return decision === 'skip';
    return true;
  }

  var exp = { recordToImage: recordToImage, imageToBody: imageToBody, viewMode: viewMode, readOnly: readOnly, metaFor: metaFor, describe: describe,
    describeLocal: describeLocal, saveText: saveText, progressText: progressText, localProgress: localProgress, matchesFilter: matchesFilter };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.AnnotateCore = exp;
})(typeof window !== 'undefined' ? window : this);
