/* Pure helpers for the 'Find faces from a photo' page (no DOM, no network). Unit-tested in tests/js/photosearchlogic.test.js.
 * Wording rule: a result is a PROPOSAL ("looks closer to"), never "is"; names come from file names and are provisional. The server decides the
 * real type of a file from its bytes: the checks here only save a round trip. */
(function (root) {
  'use strict';
  var NOTICE = 'Photos you upload here are not kept. The picture is looked at in the server’s memory and thrown away as soon as the answer is ready; nothing about it is saved or written to the log. ' +
               'Results are the computer’s proposals (“looks closer to”), not names or identities. Only use photographs the museum allows you to use here.';
  var TYPES = ['image/jpeg', 'image/png', 'image/webp'];
  var EXTS = /\.(jpe?g|png|webp)$/i;
  var DEFAULT_MAX_BYTES = 8 * 1024 * 1024;

  function num(v) { v = Number(v); return isFinite(v) ? v : 0; }
  function mb(bytes) { return (Math.round(num(bytes) / 1048576 * 10) / 10) + ' MB'; }

  // '' when the file looks acceptable, else a sentence for the person
  function fileProblem(file, limits) {
    limits = limits || {};
    if (!file) return 'Choose a photograph first.';
    var max = num(limits.max_bytes) || DEFAULT_MAX_BYTES;
    if (num(file.size) <= 0) return 'That file is empty.';
    if (num(file.size) > max) return 'That photograph is ' + mb(file.size) + '. The limit is ' + mb(max) + '.';
    var typeOk = TYPES.indexOf(String(file.type || '').toLowerCase()) >= 0;
    var extOk = EXTS.test(String(file.name || ''));
    if (!typeOk && !(file.type === '' && extOk)) return 'Use a JPEG, PNG or WebP photograph.';
    return '';
  }

  function waitText(seconds) {
    seconds = Math.max(1, Math.round(num(seconds)));
    if (seconds < 90) return seconds + ' second' + (seconds === 1 ? '' : 's');
    var m = Math.ceil(seconds / 60);
    return m + ' minute' + (m === 1 ? '' : 's');
  }

  // what to say for a failed search (status, code and Retry-After from the ApiError)
  function errorText(e) {
    var s = e && e.status, c = e && e.code;
    if (s === 404) return 'This feature is switched off.';
    if (s === 429) return 'You have searched a lot. Try again in ' + waitText(e.retryAfter || 60) + '.';
    if (s === 503 && c === 'busy') return 'Another search is running. Try again in a few seconds.';
    if (s === 503) return 'The face search is not ready on this server. Ask your project lead.';
    if (s === 413) return 'That photograph is too large.';
    if (s === 415) return 'Use a JPEG, PNG or WebP photograph.';
    if (s === 422 && c === 'too_many_pixels') return 'That picture has too many pixels. Use a smaller version of it.';
    if (s === 422 && c === 'too_small') return 'That picture is too small to contain a usable face.';
    if (s === 422 && c === 'bad_image') return 'That file could not be read as a picture.';
    if (s === 0) return 'Cannot reach the server. Check your connection.';
    return 'The search did not work (' + (e && e.message ? e.message : 'unknown error') + ').';
  }

  function faceLabel(index) { return 'Face ' + index + ' of your photo'; }
  // the sentence on a result row: the collection photograph is the subject, the face of the upload is what it looks closer to
  function closerLine(index, score) { return 'looks closer to ' + faceLabel(index).toLowerCase() + ' (' + num(score).toFixed(2) + ')'; }

  function summary(res) {
    if (!res) return '';
    var found = num(res.n_faces_found), shown = num(res.n_faces_searched);
    if (!found) return 'No face was found in that photograph.';
    var t = found + (found === 1 ? ' face' : ' faces') + ' found';
    if (shown < found) t += ', the clearest ' + shown + ' searched';
    return t + '.';
  }

  // percent box of the upload -> pixel rectangle on a canvas of width w and height h, kept inside the canvas
  function boxRect(box, w, h) {
    if (!box) return null;
    var x = Math.max(0, num(box.x) / 100 * w), y = Math.max(0, num(box.y) / 100 * h);
    var bw = Math.min(w - x, num(box.w) / 100 * w), bh = Math.min(h - y, num(box.h) / 100 * h);
    return bw > 0 && bh > 0 ? { x: x, y: y, w: bw, h: bh } : null;
  }

  // canvas size for a preview: longest side at most max, never enlarged
  function previewSize(w, h, max) {
    w = Math.max(1, num(w)); h = Math.max(1, num(h)); max = Math.max(1, num(max) || 900);
    var s = Math.min(1, max / Math.max(w, h));
    return { w: Math.max(1, Math.round(w * s)), h: Math.max(1, Math.round(h * s)) };
  }

  function rowLabel(m, index) {
    var im = m.image || {};
    return (im.name ? im.name + ' (file name says, provisional)' : 'Photograph with no name in its file name') + ', ' + closerLine(index, m.score) + '.';
  }

  var exp = { NOTICE: NOTICE, TYPES: TYPES, DEFAULT_MAX_BYTES: DEFAULT_MAX_BYTES, fileProblem: fileProblem, waitText: waitText, errorText: errorText, faceLabel: faceLabel,
              closerLine: closerLine, summary: summary, boxRect: boxRect, previewSize: previewSize, rowLabel: rowLabel, mb: mb };
  if (typeof module !== 'undefined' && module.exports) module.exports = exp; else root.PhotoSearchLogic = exp;
})(typeof window !== 'undefined' ? window : this);
