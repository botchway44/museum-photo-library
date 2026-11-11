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
      }).map(function (face, i) { var s = sgOf(rec.faces[i]); if (s) face.sg = s; return face; })
    };
  }
  // face.sg = this reviewer's answer to the 'looks like' suggestions of the face {action, accepted_key, accepted_source, typed_name}; present only
  // when an answer exists (so records without suggestions are byte-identical to before)
  function sgOf(f) { return f.suggest && f.suggest.action ? { action: f.suggest.action, accepted_key: f.suggest.accepted_key || '', accepted_source: f.suggest.accepted_source || '', typed_name: f.suggest.typed_name || '' } : null; }
  // AnnMath image record -> PUT body (mode and base_updated_at are added when the request is sent)
  function imageToBody(img) {
    return {
      image_decision: img.decision || '', skip_reason: img.decision === 'skip' ? (img.skip_reason || '') : '',
      faces: img.faces.map(function (f) {
        var o = { face_id: f.face_id, source: f.source, model_face_id: f.model_face_id || '', status: f.status || 'pending',
          x: f.x, y: f.y, w: f.w, h: f.h, person_name: f.person_name || '', certainty: f.certainty || '', evidence: f.evidence || '' };
        if (f.sg && f.sg.action) o.suggest = { action: f.sg.action, accepted_key: f.sg.accepted_key || '', accepted_source: f.sg.accepted_source || '', typed_name: f.sg.typed_name || '' };
        return o;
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
    if (sv.cls === 'failed') return { cls: 'failed', text: 'Failed - ' + sv.text + ' (press Retry)' };
    return sv;
  }

  // an image with boxes (or any saved work) but no done/skip decision: easy to leave behind, so it is flagged everywhere
  function isStarted(decision, nFaces) { return !decision && nFaces > 0; }
  // failed = SaveQueue status().failed ([{key:'mode|id', message}]) -> what the retry bar shows, '' when nothing failed
  function failureText(failed) {
    if (!failed || !failed.length) return '';
    var n = failed.length;
    return 'NOT SAVED: ' + n + ' image' + (n === 1 ? ' was' : 's were') + ' refused by the server (' + (failed[0].message || 'unknown reason') + '). Press Retry; if it keeps failing, tell the team before closing this page.';
  }
  function progressText(p, set) {
    var t = progressTextBase(p, set);
    return p.started ? t + ' | ' + p.started + ' with boxes not marked done' : t;
  }
  function progressTextBase(p, set) {
    var b = p.blind, a = p.assisted;
    var as = 'Assisted ' + a.done + '/' + a.total + (a.skipped ? ' (skipped ' + a.skipped + ')' : '');
    if (set === 'groups' || !b.total) return (set === 'groups' ? 'Groups set: ' : '') + as;
    return 'Blind ' + b.done + '/' + b.total + (b.skipped ? ' (skipped ' + b.skipped + ')' : '') + ' | ' + as;
  }

  // ---- 'looks like' suggestions (assisted pass only; the server sends them with the model boxes and never in blind mode)
  // entry = {candidates:[{key,name,crop}], filename:{key,name}|null, caption_name:'', caption:{url,link}|null}  (no scores, no control flag: the server keeps those)
  function suggestEntry(sug, face) { return sug && face && face.source === 'model' && sug[face.model_face_id] ? sug[face.model_face_id] : null; }
  function hasSuggestions(entry) { return !!entry && (entry.candidates.length > 0 || !!entry.filename || !!entry.caption_name); }
  // ---- caption on the photograph (task A6). entry.caption = {url, link: linked|group|ambiguous} | null: the crop of the caption block, for
  // handwriting as well as typed captions, so that the reviewer can READ it. entry.caption_name = the machine reading of a TYPED caption
  // (never for handwriting, never for an ambiguous link: the server never sends one).
  function hasCaption(entry) { return !!entry && !!entry.caption && !!entry.caption.url; }
  // the note under the crop; kind: 'ambiguous' | 'typed' | 'read'. No OCR text is ever part of this (the only machine text is caption_name)
  function captionNote(entry) {
    if (!hasCaption(entry)) return { kind: '', text: '' };
    if (entry.caption.link === 'ambiguous') return { kind: 'ambiguous', text: 'This caption may belong to a neighbouring face. Read it and use it only if it fits this face. No name is suggested from it.' };
    if (entry.caption_name) return { kind: 'typed', text: 'Typed caption. The name offered below is a machine reading of it and can be wrong: check it against this picture.' };
    return { kind: 'read', text: 'Read the caption yourself. No machine reading is offered (handwriting and unclear text are not read by the computer).' };
  }
  function nameOfAnswer(entry, sg) {
    if (!sg || !entry) return '';
    if (sg.action === 'typed') return sg.typed_name;
    if (sg.action !== 'accepted') return '';
    if (sg.accepted_source === 'filename') return entry.filename ? entry.filename.name : '';
    if (sg.accepted_source === 'caption') return entry.caption_name;
    var c = entry.candidates.filter(function (x) { return x.key === sg.accepted_key; })[0];
    return c ? c.name : '';
  }
  // act: {type:'candidate', key} | {type:'filename'} | {type:'caption'} | {type:'notthem'} | {type:'typed', name} | {type:'skip'}.
  // Updates face.sg and face.person_name (a name that came from a previous suggestion answer is replaced or cleared; a name the
  // reviewer typed in the name field is never silently dropped by Not them / Skip). Returns true when the face changed.
  function answerSuggestion(face, entry, act) {
    if (!entry) return false;
    var prev = face.sg || null, prevName = nameOfAnswer(entry, prev), setName = function (n) { face.person_name = n; };
    var fromSuggestion = !!prev && prev.action === 'accepted' && face.person_name === prevName;
    var sg = null;
    if (act.type === 'candidate') {
      var c = entry.candidates.filter(function (x) { return x.key === act.key; })[0];
      if (!c) return false;
      sg = { action: 'accepted', accepted_key: c.key, accepted_source: 'looks_like', typed_name: '' }; setName(c.name);
    } else if (act.type === 'filename') {
      if (!entry.filename) return false;
      sg = { action: 'accepted', accepted_key: entry.filename.key, accepted_source: 'filename', typed_name: '' }; setName(entry.filename.name);
    } else if (act.type === 'caption') {
      if (!entry.caption_name) return false;
      sg = { action: 'accepted', accepted_key: '', accepted_source: 'caption', typed_name: '' }; setName(entry.caption_name);
    } else if (act.type === 'typed') {
      var n = String(act.name || '').trim();
      if (n) { sg = { action: 'typed', accepted_key: '', accepted_source: '', typed_name: n }; setName(n); }
      else if (prev && prev.action === 'typed' && face.person_name === prev.typed_name) setName('');
    } else if (act.type === 'notthem' || act.type === 'skip') {
      sg = { action: act.type === 'notthem' ? 'rejected_all' : 'skipped', accepted_key: '', accepted_source: '', typed_name: '' };
      if (fromSuggestion) setName('');
    } else return false;
    if (JSON.stringify(sg) === JSON.stringify(prev)) return false;
    if (sg) face.sg = sg; else delete face.sg;
    return true;
  }
  // the reviewer edited the name field of a face that has suggestions: that is a typed answer ("Someone else")
  function nameFieldEdited(face, entry, value) {
    if (!entry) return false;
    if (!String(value || '').trim()) {  // cleared: a name answer is withdrawn (Not them / Skip answers stay)
      if (face.sg && (face.sg.action === 'accepted' || face.sg.action === 'typed')) { delete face.sg; return true; }
      return false;
    }
    return answerSuggestion(face, entry, { type: 'typed', name: value });
  }
  function describeAnswer(entry, sg) {
    if (!sg) return '';
    if (sg.action === 'accepted') return 'You said: that is ' + nameOfAnswer(entry, sg) + ' (' + (sg.accepted_source === 'looks_like' ? 'looks-like suggestion' : sg.accepted_source === 'filename' ? 'from the file name' : 'from the caption') + ')';
    if (sg.action === 'typed') return 'You typed a different name: ' + sg.typed_name;
    if (sg.action === 'rejected_all') return 'You said: none of these is them';
    return 'You skipped the suggestions for this face';
  }
  // progress recomputed from the local view of the decisions (so the header updates before the server answers)
  function localProgress(entries, stateOf, facesOf) {
    var p = { blind: { total: 0, done: 0, skipped: 0 }, assisted: { total: 0, done: 0, skipped: 0 }, started: 0 };
    entries.forEach(function (e) {
      if (facesOf) { var am = e.blind && !e.unlocked ? 'blind' : 'assisted'; if (isStarted(stateOf(e.id, am), facesOf(e.id, am))) p.started++; }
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

  function matchesFilter(decision, filter, nFaces) {
    if (filter === 'started') return isStarted(decision, nFaces || 0);
    if (filter === 'unannotated') return !decision;
    if (filter === 'done') return decision === 'done';
    if (filter === 'skip') return decision === 'skip';
    return true;
  }

  var exp = { suggestEntry: suggestEntry, hasSuggestions: hasSuggestions, hasCaption: hasCaption, captionNote: captionNote, answerSuggestion: answerSuggestion, nameFieldEdited: nameFieldEdited, nameOfAnswer: nameOfAnswer,
    describeAnswer: describeAnswer, recordToImage: recordToImage, imageToBody: imageToBody, viewMode: viewMode, readOnly: readOnly, metaFor: metaFor, describe: describe,
    describeLocal: describeLocal, isStarted: isStarted, failureText: failureText, saveText: saveText, progressText: progressText, localProgress: localProgress, matchesFilter: matchesFilter };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.AnnotateCore = exp;
})(typeof window !== 'undefined' ? window : this);
