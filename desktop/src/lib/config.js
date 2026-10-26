'use strict';
// Config file in the OS user-data directory. No secrets. Keys:
//   serverUrl            validated server address (written by the app)
//   externalAllowHosts   host names whose https links open without a prompt (hand-edited, default [])
//   devAllowLocalhost    true lets a packaged build use http://localhost (hand-edited, developers only)
const fs = require('node:fs');
const path = require('node:path');
const { validateServerUrl } = require('./url');
const { sanitizeAllowHosts } = require('./external');

const FILE = 'config.json';

function readRaw(dir) {
  try {
    const data = JSON.parse(fs.readFileSync(path.join(dir, FILE), 'utf8'));
    return data && typeof data === 'object' && !Array.isArray(data) ? data : {};
  } catch {
    return {};
  }
}

/** Local http servers are allowed in unpackaged runs, or when the developer flag is set. */
const localAllowed = (raw, packaged) => !packaged || raw.devAllowLocalhost === true;

function loadConfig(dir, { packaged = true } = {}) {
  const raw = readRaw(dir);
  const allowLocal = localAllowed(raw, packaged);
  const v = validateServerUrl(raw.serverUrl, { allowLocal });
  return {
    serverUrl: v.ok ? v.url : null,
    externalAllowHosts: sanitizeAllowHosts(raw.externalAllowHosts),
    devAllowLocalhost: raw.devAllowLocalhost === true,
  };
}

/** Validates, then writes atomically, keeping the other keys. Returns the validation result. */
function saveConfig(dir, serverUrl, { packaged = true } = {}) {
  const raw = readRaw(dir);
  const v = validateServerUrl(serverUrl, { allowLocal: localAllowed(raw, packaged) });
  if (!v.ok) return v;
  fs.mkdirSync(dir, { recursive: true });
  const target = path.join(dir, FILE);
  const tmp = `${target}.${process.pid}.tmp`;
  const out = { ...raw, serverUrl: v.url };
  fs.writeFileSync(tmp, JSON.stringify(out, null, 2) + '\n', { mode: 0o600 });
  fs.renameSync(tmp, target);
  return v;
}

module.exports = { loadConfig, saveConfig, FILE };
