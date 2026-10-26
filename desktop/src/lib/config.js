'use strict';
// Config file in the OS user-data directory. Holds only the server URL.
const fs = require('node:fs');
const path = require('node:path');
const { validateServerUrl } = require('./url');

const FILE = 'config.json';

function loadConfig(dir) {
  try {
    const raw = fs.readFileSync(path.join(dir, FILE), 'utf8');
    const data = JSON.parse(raw);
    const v = validateServerUrl(data && data.serverUrl);
    return v.ok ? { serverUrl: v.url } : { serverUrl: null };
  } catch {
    return { serverUrl: null };
  }
}

/** Validates, then writes atomically. Returns the validation result. */
function saveConfig(dir, serverUrl) {
  const v = validateServerUrl(serverUrl);
  if (!v.ok) return v;
  fs.mkdirSync(dir, { recursive: true });
  const target = path.join(dir, FILE);
  const tmp = `${target}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ serverUrl: v.url }, null, 2) + '\n', { mode: 0o600 });
  fs.renameSync(tmp, target);
  return v;
}

module.exports = { loadConfig, saveConfig, FILE };
