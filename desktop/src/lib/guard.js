'use strict';
// Pure navigation / request / permission decisions.
const path = require('node:path');
const { fileURLToPath } = require('node:url');
const { isExternalOpenable } = require('./url');

function originOf(url) {
  try {
    const u = new URL(url);
    return u.origin === 'null' ? null : u.origin;
  } catch {
    return null;
  }
}

function isSameOrigin(url, allowedOrigin) {
  const o = originOf(url);
  return !!o && !!allowedOrigin && o === allowedOrigin;
}

/** True when url is a file: URL inside the app's own renderer directory. */
function isLocalPage(url, localRoot) {
  if (!localRoot) return false;
  try {
    const u = new URL(url);
    if (u.protocol !== 'file:') return false;
    const p = path.resolve(fileURLToPath(u));
    const root = path.resolve(localRoot);
    return p === root || p.startsWith(root + path.sep);
  } catch {
    return false;
  }
}

/** Top-level or frame navigation. file: pages only reachable from local pages. */
function decideNavigation(targetUrl, { allowedOrigin, localRoot, currentUrl }) {
  if (isSameOrigin(targetUrl, allowedOrigin)) return 'allow';
  if (isLocalPage(targetUrl, localRoot) && isLocalPage(currentUrl || '', localRoot)) return 'allow';
  return 'deny';
}

/** window.open / target=_blank. We never create extra windows. */
function decideWindowOpen(url, { allowedOrigin }) {
  if (isSameOrigin(url, allowedOrigin)) return { action: 'deny', external: false };
  return { action: 'deny', external: isExternalOpenable(url) };
}

/** Every network request from the session: only the configured origin, local files, data:/blob:. */
function decideRequest(url, { allowedOrigin, localRoot }) {
  let u;
  try { u = new URL(url); } catch { return 'deny'; }
  if (u.protocol === 'data:' || u.protocol === 'blob:') return 'allow';
  if (u.protocol === 'file:') return isLocalPage(url, localRoot) ? 'allow' : 'deny';
  if (isSameOrigin(url, allowedOrigin)) return 'allow';
  return 'deny';
}

/** Permission requests are always refused (camera, mic, geolocation, notifications, ...). */
function decidePermission() {
  return false;
}

module.exports = { originOf, isSameOrigin, isLocalPage, decideNavigation, decideWindowOpen, decideRequest, decidePermission };
