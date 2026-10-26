'use strict';
// Policy for handing links to the default browser. Pure (no Electron imports).
// Only https URLs without credentials are ever considered. A link whose host is the
// configured server host or is on the config allow-list opens directly; every other
// https link needs an explicit confirmation (default button: Cancel).

const MAX_LEN = 2048;
const HOST_RE = /^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$/;

/** Keep only plausible lowercase host names (no scheme, port, path, wildcard). */
function sanitizeAllowHosts(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  for (const h of list.slice(0, 50)) {
    if (typeof h !== 'string') continue;
    const t = h.trim().toLowerCase();
    if (HOST_RE.test(t) && !out.includes(t)) out.push(t);
  }
  return out;
}

/**
 * @returns {{action:'open'|'confirm'|'reject', url?:string, host?:string, reason?:string}}
 */
function decideExternal(input, { serverHost, allowHosts } = {}) {
  if (typeof input !== 'string' || !input || input.length > MAX_LEN) return { action: 'reject', reason: 'invalid' };
  if (/[\s\u0000-\u001f\u007f]/.test(input)) return { action: 'reject', reason: 'whitespace' };
  let u;
  try { u = new URL(input); } catch { return { action: 'reject', reason: 'invalid' }; }
  if (u.protocol !== 'https:') return { action: 'reject', reason: 'scheme' };
  if (u.username || u.password) return { action: 'reject', reason: 'credentials' };
  if (!u.hostname) return { action: 'reject', reason: 'host' };
  const host = u.hostname.toLowerCase();
  const trusted = (serverHost && host === String(serverHost).toLowerCase()) ||
    sanitizeAllowHosts(allowHosts).includes(host);
  return { action: trusted ? 'open' : 'confirm', url: u.href, host };
}

/** Native confirmation dialog options. Cancel is the default and the escape choice. */
function confirmDialogOptions(url) {
  let host = '';
  try { host = new URL(url).hostname; } catch { /* shown below as-is */ }
  const punycode = host.split('.').some((l) => l.startsWith('xn--'));
  return {
    type: 'warning',
    buttons: ['Cancel', 'Open in browser'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
    title: 'Open external link?',
    message: 'This page wants to open a link in your web browser.',
    detail: `${url}\n\nOnly continue if you recognise this address.` +
      (punycode ? '\n\nNote: the host name uses encoded (xn--) characters and may imitate another site.' : ''),
  };
}

/**
 * Full flow with injected side effects, so it can be tested without Electron.
 * @param {{confirm:(opts:object)=>Promise<number>, open:(url:string)=>Promise<void>, busy?:{v:boolean}}} io
 * @returns {Promise<'opened'|'cancelled'|'rejected'|'busy'>}
 */
async function handleExternal(input, policy, io) {
  const d = decideExternal(input, policy);
  if (d.action === 'reject') return 'rejected';
  if (d.action === 'open') { await io.open(d.url); return 'opened'; }
  const busy = io.busy || { v: false };
  if (busy.v) return 'busy';          // one prompt at a time: a page cannot stack dialogs
  busy.v = true;
  let choice;
  try { choice = await io.confirm(confirmDialogOptions(d.url)); } finally { busy.v = false; }
  if (choice !== 1) return 'cancelled';
  await io.open(d.url);
  return 'opened';
}

module.exports = { decideExternal, confirmDialogOptions, handleExternal, sanitizeAllowHosts };
