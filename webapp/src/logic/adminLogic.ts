/** Small pure helpers of the Team, Admin and Find faces screens (ports of applogic.ago / webcore.genPassword / progCell and photosearchlogic). */

/** "5 minutes ago" for an ISO time string (UTC, as the server writes them); 'never' when empty. */
export function ago(iso: string | null | undefined, nowMs: number): string {
  if (!iso) return 'never';
  const t = Date.parse(iso);
  if (!isFinite(t)) return 'unknown';
  let s = Math.round((nowMs - t) / 1000);
  if (s < 0) s = 0;
  if (s < 60) return 'just now';
  const m = Math.round(s / 60);
  if (m < 60) return m + (m === 1 ? ' minute ago' : ' minutes ago');
  const h = Math.round(m / 60);
  if (h < 36) return h + (h === 1 ? ' hour ago' : ' hours ago');
  const d = Math.round(h / 24);
  return d + (d === 1 ? ' day ago' : ' days ago');
}

export const ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';
/** Initial password: 20 characters from an unambiguous alphabet; rnd(n) returns n random bytes. Rejection sampling, no modulo bias. */
export function genPassword(rnd: (n: number) => Uint8Array, len = 20): string {
  let out = '';
  const lim = 256 - (256 % ALPHABET.length);
  while (out.length < len) {
    const b = rnd(32);
    for (let i = 0; i < b.length && out.length < len; i++) if (b[i] < lim) out += ALPHABET.charAt(b[i] % ALPHABET.length);
  }
  return out;
}
export const randomBytes = (n: number): Uint8Array => { const a = new Uint8Array(n); window.crypto.getRandomValues(a); return a; };

export const progCell = (p?: {done?: number; total?: number; skipped?: number} | null): string => (!p ? '0/0' : (p.done || 0) + '/' + (p.total || 0) + (p.skipped ? ' (' + p.skipped + ' skipped)' : ''));
export const pctText = (v: number | null | undefined): string => (v === null || v === undefined ? 'n/a' : (Math.round(v * 10) / 10) + '%');

/** The rows of an answer that may be an array or an object holding one (the admin lists). */
export function findRows(d: unknown): Record<string, unknown>[] {
  if (Array.isArray(d)) return d;
  if (d && typeof d === 'object') for (const k of Object.keys(d)) { const v = (d as Record<string, unknown>)[k]; if (Array.isArray(v)) return v; }
  return [];
}
export const pretty = (k: string) => String(k).replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
export const cell = (v: unknown) => (v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v));

export function stamp(d = new Date()): string {
  const p = (n: number) => (n < 10 ? '0' : '') + n;
  return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes());
}
/** Hand a CSV text to the browser as a download (a Blob URL that lives half a second). */
export function download(name: string, text: string) {
  const a = document.createElement('a');
  a.download = name;
  a.href = URL.createObjectURL(new Blob([text], {type: 'text/csv'}));
  document.body.append(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

// ---------------------------------------------------------------- Find faces
export const NOTICE = 'Photos you upload here are not kept. The picture is looked at in the server’s memory and thrown away as soon as the answer is ready; nothing about it is saved or written to the log. ' +
  'Results are the computer’s proposals (“looks closer to”), not names or identities. Only use photographs the museum allows you to use here.';
const TYPES = ['image/jpeg', 'image/png', 'image/webp'];
const EXTS = /\.(jpe?g|png|webp)$/i;
export const DEFAULT_MAX_BYTES = 8 * 1024 * 1024;
const num = (v: unknown) => { const n = Number(v); return isFinite(n) ? n : 0; };
export const mb = (bytes: number) => (Math.round(num(bytes) / 1048576 * 10) / 10) + ' MB';

/** '' when the file looks acceptable, else a sentence for the person. The server decides the real type from the bytes. */
export function fileProblem(file: {size: number; type: string; name: string} | null, limits?: {max_bytes?: number} | null): string {
  if (!file) return 'Choose a photograph first.';
  const max = num(limits?.max_bytes) || DEFAULT_MAX_BYTES;
  if (num(file.size) <= 0) return 'That file is empty.';
  if (num(file.size) > max) return 'That photograph is ' + mb(file.size) + '. The limit is ' + mb(max) + '.';
  const typeOk = TYPES.indexOf(String(file.type || '').toLowerCase()) >= 0, extOk = EXTS.test(String(file.name || ''));
  if (!typeOk && !(file.type === '' && extOk)) return 'Use a JPEG, PNG or WebP photograph.';
  return '';
}
export function waitText(seconds: number): string {
  const s = Math.max(1, Math.round(num(seconds)));
  if (s < 90) return s + ' second' + (s === 1 ? '' : 's');
  const m = Math.ceil(s / 60);
  return m + ' minute' + (m === 1 ? '' : 's');
}
export function searchErrorText(e: {status?: number; code?: string; retryAfter?: number; message?: string} | null): string {
  const s = e?.status, c = e?.code;
  if (s === 404) return 'This feature is switched off.';
  if (s === 429) return 'You have searched a lot. Try again in ' + waitText(e!.retryAfter || 60) + '.';
  if (s === 503 && c === 'busy') return 'Another search is running. Try again in a few seconds.';
  if (s === 503) return 'The face search is not ready on this server. Ask your project lead.';
  if (s === 413) return 'That photograph is too large.';
  if (s === 415) return 'Use a JPEG, PNG or WebP photograph.';
  if (s === 422 && c === 'too_many_pixels') return 'That picture has too many pixels. Use a smaller version of it.';
  if (s === 422 && c === 'too_small') return 'That picture is too small to contain a usable face.';
  if (s === 422 && c === 'bad_image') return 'That file could not be read as a picture.';
  if (s === 0) return 'Cannot reach the server. Check your connection.';
  return 'The search did not work (' + (e?.message ? e.message : 'unknown error') + ').';
}
export const faceLabel = (index: number) => 'Face ' + index + ' of your photo';
export const closerLine = (index: number, score: number) => 'looks closer to ' + faceLabel(index).toLowerCase() + ' (' + num(score).toFixed(2) + ')';
export function searchSummary(res: {n_faces_found?: number; n_faces_searched?: number} | null): string {
  if (!res) return '';
  const found = num(res.n_faces_found), shown = num(res.n_faces_searched);
  if (!found) return 'No face was found in that photograph.';
  return found + (found === 1 ? ' face' : ' faces') + ' found' + (shown < found ? ', the clearest ' + shown + ' searched' : '') + '.';
}
/** Percent box of the upload -> pixel rectangle on a canvas of width w and height h, kept inside the canvas. */
export function boxRect(box: {x: number; y: number; w: number; h: number} | undefined | null, w: number, h: number) {
  if (!box) return null;
  const x = Math.max(0, num(box.x) / 100 * w), y = Math.max(0, num(box.y) / 100 * h);
  const bw = Math.min(w - x, num(box.w) / 100 * w), bh = Math.min(h - y, num(box.h) / 100 * h);
  return bw > 0 && bh > 0 ? {x, y, w: bw, h: bh} : null;
}
/** Canvas size for a preview: longest side at most max, never enlarged. */
export function previewSize(w: number, h: number, max: number) {
  w = Math.max(1, num(w)); h = Math.max(1, num(h)); max = Math.max(1, num(max) || 900);
  const s = Math.min(1, max / Math.max(w, h));
  return {w: Math.max(1, Math.round(w * s)), h: Math.max(1, Math.round(h * s))};
}
export function rowLabel(m: {score: number; image?: {name?: string}}, index: number): string {
  const im = m.image || {};
  return (im.name ? im.name + ' (file name says, provisional)' : 'Photograph with no name in its file name') + ', ' + closerLine(index, m.score) + '.';
}
