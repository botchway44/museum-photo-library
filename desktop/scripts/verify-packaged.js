'use strict';
// Reads the fuse state of a packaged app and fails if it is not the expected hardened set.
// Usage: node scripts/verify-packaged.js [path/to/Museum Review.app]
const path = require('node:path');
const { getCurrentFuseWire, FuseV1Options } = require('@electron/fuses');

const ENABLE = 49; // FuseState.ENABLE ('1'); the enum is not exported by @electron/fuses 1.8
const EXPECT = {
  [FuseV1Options.RunAsNode]: false,
  [FuseV1Options.EnableNodeCliInspectArguments]: false,
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
  [FuseV1Options.OnlyLoadAppFromAsar]: true,
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
};

(async () => {
  const app = path.resolve(process.argv[2] || 'dist/mac-arm64/Museum Review.app');
  const bin = path.join(app, 'Contents/MacOS/Museum Review');
  const wire = await getCurrentFuseWire(bin);
  let bad = 0;
  for (const [id, want] of Object.entries(EXPECT)) {
    const got = wire[id] === ENABLE;
    const name = FuseV1Options[id];
    console.log(`${got === want ? 'ok  ' : 'FAIL'} ${name} = ${got} (expected ${want})`);
    if (got !== want) bad++;
  }
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e.message); process.exit(2); });
