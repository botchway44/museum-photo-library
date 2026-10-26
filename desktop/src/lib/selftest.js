'use strict';
/** Self-test mode is available only in unpackaged runs; never in a packaged build. */
function selfTestEnabled({ isPackaged, env }) {
  return !isPackaged && !!env && env.MUSEUM_REVIEW_SELFTEST === '1';
}

/** `--server URL` / `--server=URL` command-line override (unpackaged runs only). */
function serverFromArgv(argv, isPackaged) {
  if (isPackaged) return null;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--server' && argv[i + 1]) return argv[i + 1];
    if (argv[i].startsWith('--server=')) return argv[i].slice('--server='.length);
  }
  return null;
}

module.exports = { selfTestEnabled, serverFromArgv };
