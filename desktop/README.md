# Museum Review desktop shell (Electron)

A locked-down window that loads the **hosted** review web app (`review_server/`). It adds no features of its own in v1. Plan: `docs/archive/WEBAPP_PLAN.md` (phase W4).

## Differences from `docs/archive/DESKTOP_CONTRACT.md`

That older contract described a bundled local Python service on 127.0.0.1 with a per-launch token, a `/v1` API and a Python packaging gate. **None of that applies.** The newer decision (WEBAPP_PLAN.md) is a thin client for the hosted app, so:

- no Python, no local service, no port allocation, no per-launch token, no import jobs or local library, no model files;
- the API is the server's `/api` (WEBAPP_PLAN.md), used by the web page itself, not by the shell;
- the "narrow typed bridge" idea is kept but is tiny (version, server URL get/set, open external link, retry, change server);
- the "orderly shutdown / crash messages" items reduce to an offline/unreachable error page with Retry;
- kept from the contract: context isolation, sandbox, no Node in the renderer, validated IPC, no local paths or stack traces in user-facing errors, signing as a later step.

## Run in development

```
cd desktop
npm ci
npm start -- --server http://127.0.0.1:8000
```

`--server` (and the `MUSEUM_REVIEW_SELFTEST` test mode) work only in unpackaged runs and are not saved. In unpackaged runs `http://localhost` / `127.0.0.1` is accepted; the window title then reads "DEV WARNING - local insecure server". Without it the app uses the address saved in `config.json` in the OS user-data folder, or shows the first-run screen. `--user-data-dir=DIR` gives a throw-away profile.

## Tests

```
npm test            # node --test unit tests: URL validation, origin/navigation/request decisions, config, self-test gating
npm run test:smoke  # launches real Electron (hidden window) against fake local servers
```

The smoke test starts two local HTTP servers. The "main" one is the configured server; its page tries `window.open` (same-origin and cross-origin), `fetch`, `location.href` and a 302 redirect to the second ("other") server, loads an `<img>` and `<iframe>` from it, asks for geolocation, notifications, camera and microphone, tries `require`/`process`, tries to change the server URL through the bridge, and runs an inline script. The test asserts that the other server received **zero** requests, no extra window opened, all permissions were denied, Node is unavailable, the remote page cannot change the server URL, and the fallback CSP blocked the inline script. Self-test mode prints one JSON line and exits; it is compiled out of effect when `app.isPackaged` is true.

## Build

```
npm run icons      # optional: regenerate build/icon.png from build/icon.svg (uses Electron)
npm run pack       # unpacked macOS arm64 app -> dist/mac-arm64/Museum Review.app
npm run dist:mac   # dmg for arm64 and x64 -> dist/
npm run dist:win   # Windows NSIS installer (best built on Windows or CI; not tried here)
```

Builds are **unsigned** (macOS `hardenedRuntime` is on with `build/entitlements.mac.plist`, so it takes effect once an identity is set). On first run macOS blocks them: right-click the app, choose Open, then Open again (or System Settings > Privacy & Security > Open Anyway). Windows SmartScreen shows "More info > Run anyway". The icon is a placeholder generated from `build/icon.svg` (a plain geometric shape, no trademarked art). The appId `org.example.museumreview` is a placeholder too.

### Later task: signing and notarisation (not done)

- macOS: Apple Developer Program account, a "Developer ID Application" certificate in the build machine's keychain, then set `mac.identity`, `mac.hardenedRuntime: true`, add an entitlements plist, and notarise with `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID` (electron-builder `mac.notarize`). Staple the ticket to the dmg.
- Windows: an Authenticode (ideally EV) certificate or a cloud signing service; configure `win.signtoolOptions` / `CSC_LINK` + `CSC_KEY_PASSWORD`.
- Then add auto-update only if the museum wants it (not included; the shell has no updater, so a new build means reinstalling).
- Fuses are already set (see below). With a real identity, drop `electronFuses.resetAdHocDarwinSignature`; electron-builder flips the fuses immediately before signing.

## Security model in plain language

- The window only ever shows the one server you configured. Any link, redirect, script, image, frame or network call to a different address is cancelled before it is sent. Links to other sites are never opened silently (see "External links" below); everything else is dropped. The app never opens a second window.
- The server address must be `https://`. Plain `http://` to `localhost` / `127.0.0.1` is refused in packaged builds unless `"devAllowLocalhost": true` is set by hand in `config.json` (developers only; the flag is ignored unless it is the JSON boolean `true`). When a local http server is in use, the window title is "DEV WARNING - local insecure server - Museum Review" (page titles cannot override it) and About repeats the warning. Unpackaged `npm start` always allows it. Addresses with embedded passwords, odd schemes or spaces are refused.
- The web page runs in Chromium's sandbox with no access to Node, files or your computer. The only bridge is: app version, open an https link in the browser, retry, and (for the app's own local screens only) get/set the server address. Remote pages calling "set server address" are refused.
- Camera, microphone, location, notifications and every other permission are always denied. Developer tools are disabled in packaged builds. Mixed (insecure) content is blocked.
- TLS certificate errors are never bypassed. There is no "continue anyway".
- If the server sends no Content-Security-Policy, the shell adds a strict one (`default-src 'self'`, no inline script). Server-sent policies are left untouched. The local screens carry their own CSP.
- **Login/cookie:** the web app sets its own `HttpOnly; Secure; SameSite=Strict` session cookie. The shell does not read, copy or store the password or token. The cookie lives in Electron's persistent partition `persist:museum-review` (inside the OS user-data folder), so you stay signed in across restarts until the server's 2 h idle / 12 h absolute limit ends the session. The web app's Logout button revokes it on the server and clears it. **File > Sign out and clear data** (app menu on macOS) wipes the whole partition (cookies, local storage, cache, auth cache) on this computer, even if the server is unreachable. Changing to a server with a different origin also wipes it.
- Cached photos may sit in the HTTP cache: the server sends photographs with `Cache-Control: private, max-age=3600` (kept for up to one hour, `REVIEW_MEDIA_MAX_AGE_S` on the server changes that), and the web app's Logout sends `Clear-Site-Data: "cache"`; "Sign out and clear data" removes whatever is there even if the server is unreachable. API responses are `no-store`.
- Only the server URL is saved in `config.json` (mode 0600, atomic write). No secrets.
- About (app menu / Help) shows the version, the server, and "Private museum collection - do not share outside the team."

## External links

`window.open`/`target=_blank` and the bridge's `openExternal` share one policy (`src/lib/external.js`):

- Rejected without any dialog: anything that is not `https:` (including `http:`, `javascript:`, `file:`, `mailto:`, `data:`), URLs with a username/password, whitespace/control characters, and URLs over 2048 characters.
- Opened directly: https URLs whose host name equals the configured server host, or is listed in `externalAllowHosts` in `config.json` (exact host names, lowercase, no wildcards, no ports or paths; default `[]`).
- Every other https URL: a native confirmation dialog shows the **full URL** (and flags `xn--` look-alike hosts). Buttons are "Cancel" (default, also Esc) and "Open in browser". Only one prompt can be open at a time, so a page cannot stack dialogs.
- Self-test mode never shows the dialog and never opens a browser; it records the decision and treats it as Cancel.

`config.json` keys (all optional except the server address, which the app writes): `serverUrl`, `externalAllowHosts`, `devAllowLocalhost`. The app preserves hand-edited keys when it saves the server address.

## Hardening of the build

- **Fuses** (set by electron-builder's `electronFuses`, which uses `@electron/fuses`): `RunAsNode` off, `EnableNodeCliInspectArguments` off, `EnableNodeOptionsEnvironmentVariable` off, `OnlyLoadAppFromAsar` on, `EnableEmbeddedAsarIntegrityValidation` on. `GrantFileProtocolExtraPrivileges` stays on because the setup/error screens are `file:` pages; `EnableCookieEncryption` stays off (one-way switch, not asked for; consider it with signing). `npm run verify:fuses` reads them back from `dist/mac-arm64/Museum Review.app`.
- **Arm64 note:** flipping fuses invalidates the ad-hoc signature and macOS then kills the app (exit 137). `resetAdHocDarwinSignature: true` re-signs ad hoc after flipping; remove it once a real identity signs the app.
- **Entitlements** (`build/entitlements.mac.plist`): only `allow-jit` and `allow-unsigned-executable-memory`, which V8 needs under the hardened runtime.

## Electron version policy

- Pinned to an exact version (no `^`) so a build is reproducible; `package-lock.json` is committed and installs use `npm ci`.
- Bump **monthly** (and immediately for a Chromium/Electron security advisory). Chromium security fixes only reach the app through a new Electron release, and the app shows server content in a Chromium renderer, so a stale pin leaves known renderer bugs unpatched. Electron supports only the three latest major lines.
- Procedure: `npm run check:electron` (prints dist-tags), pick the newest **stable** release, set it in `package.json`, `npm install`, then `npm test`, `npm run test:smoke`, `npm run pack`, `npm run verify:fuses` and launch the packaged app.
- As of 2026-10-26 `npm view electron dist-tags` shows `latest: 45.0.0` (only stable 45.x release; `beta` is 45.0.0-beta.7, `alpha` is 46.0.0-alpha.1), so 45.0.0 is the newest stable and nothing newer could be adopted. Older lines (44.9.3, 43.8.3, 42.11.18) are lower.

## npm audit

`npm audit` and `npm audit --omit=dev` on 2026-10-26 (Electron 45.0.0, electron-builder 26.18.0, @electron/fuses 1.8.0): `found 0 vulnerabilities`. Re-run it at each bump; this is a point-in-time result, not a guarantee.

## What was and was not verified

Verified on this Mac (macOS arm64, Node 20.20.2, npm 10.8.2, Electron 45.0.0, electron-builder 26.18.0): unit tests (including the external-link policy and local-server rules), the smoke test (navigation lock, permission denial, bridge isolation, openExternal decisions, DEV title, setup page, error page), `npm run pack`, `npm run verify:fuses`, `codesign --verify` of the packed app, and launches of the packaged arm64 app: without the dev flag a saved `http://127.0.0.1` server is refused (no request reached the server, setup page shown); with `devAllowLocalhost` it connects and the window title shows the DEV warning; `ELECTRON_RUN_AS_NODE=1` no longer turns the binary into Node. The earlier `npm run dist:mac` result predates the fuse/entitlement changes and was not repeated.

Not verified: the dmg being mounted and installed, the x64 app running (no Intel hardware), Windows build and installer, anything with a real hosted server, TLS/certificate rejection against a bad-cert server, menu actions by hand (About dialog, Change server, Sign out and clear), the confirmation dialog on screen and `openExternal` actually launching a browser (stubbed in self-test; decisions are unit-tested with stubs), asar integrity actually rejecting a tampered `app.asar`, signing/notarisation, Gatekeeper behaviour of the unsigned app.
