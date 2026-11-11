'use strict';
// Pure helpers: server URL validation. No Electron imports so they are unit-testable.

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1']);
const MAX_LEN = 2048;

/**
 * Validate a user-entered server URL.
 * Rules: https required. http for localhost / 127.0.0.1 is accepted only when
 * `opts.allowLocal` is true (unpackaged dev runs, or the explicit developer flag
 * in config.json); the default is strict.
 * No credentials in the URL; query and fragment are dropped.
 * @returns {{ok:true,url:string,origin:string}|{ok:false,error:string}}
 */
function validateServerUrl(input, opts) {
  const allowLocal = !!(opts && opts.allowLocal);
  if (typeof input !== 'string') return { ok: false, error: 'Enter the server address.' };
  const text = input.trim();
  if (!text) return { ok: false, error: 'Enter the server address.' };
  if (text.length > MAX_LEN) return { ok: false, error: 'That address is too long.' };
  if (/[\s\u0000-\u001f\u007f]/.test(text)) return { ok: false, error: 'The address must not contain spaces.' };
  let u;
  try {
    u = new URL(text);
  } catch {
    return { ok: false, error: 'That is not a valid web address (example: https://review.example.org).' };
  }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') {
    return { ok: false, error: 'Only https:// addresses are allowed.' };
  }
  if (u.username || u.password) return { ok: false, error: 'Do not put a username or password in the address.' };
  if (!u.hostname) return { ok: false, error: 'The address has no host name.' };
  if (u.protocol === 'http:') {
    if (!LOCAL_HOSTS.has(u.hostname)) {
      return { ok: false, error: 'http:// is only allowed for localhost or 127.0.0.1. Use https://.' };
    }
    if (!allowLocal) {
      return { ok: false, error: 'A local http:// server is only allowed in developer mode. Use https://.' };
    }
  }
  u.search = '';
  u.hash = '';
  return { ok: true, url: u.href, origin: u.origin, host: u.hostname, local: LOCAL_HOSTS.has(u.hostname) && u.protocol === 'http:' };
}

/** https URL that may be handed to the default browser. */
function isExternalOpenable(input) {
  if (typeof input !== 'string' || input.length > MAX_LEN) return false;
  let u;
  try { u = new URL(input); } catch { return false; }
  return u.protocol === 'https:' && !u.username && !u.password && !!u.hostname;
}

/** The address of the app itself: the site is one app under /app/ (the old page addresses only redirect there). Any path the person typed is replaced by it. */
function appUrl(serverUrl) {
  const u = new URL(serverUrl);
  u.pathname = '/app/';
  u.search = '';
  u.hash = '';
  return u.href;
}

module.exports = { validateServerUrl, isExternalOpenable, appUrl, LOCAL_HOSTS };
