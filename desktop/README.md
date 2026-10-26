# Museum Review desktop shell (Electron)

A locked-down window that loads the **hosted** review web app (`review_server/`). It adds no features of its own in v1. Plan: `docs/WEBAPP_PLAN.md` (phase W4).

## Differences from `docs/DESKTOP_CONTRACT.md`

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

`--server` (and the `MUSEUM_REVIEW_SELFTEST` test mode) work only in unpackaged runs and are not saved. Without it the app uses the address saved in `config.json` in the OS user-data folder, or shows the first-run screen. `--user-data-dir=DIR` gives a throw-away profile.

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

Builds are **unsigned**. On first run macOS blocks them: right-click the app, choose Open, then Open again (or System Settings > Privacy & Security > Open Anyway). Windows SmartScreen shows "More info > Run anyway". The icon is a placeholder generated from `build/icon.svg` (a plain geometric shape, no trademarked art). The appId `org.example.museumreview` is a placeholder too.

### Later task: signing and notarisation (not done)

- macOS: Apple Developer Program account, a "Developer ID Application" certificate in the build machine's keychain, then set `mac.identity`, `mac.hardenedRuntime: true`, add an entitlements plist, and notarise with `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID` (electron-builder `mac.notarize`). Staple the ticket to the dmg.
- Windows: an Authenticode (ideally EV) certificate or a cloud signing service; configure `win.signtoolOptions` / `CSC_LINK` + `CSC_KEY_PASSWORD`.
- Then add auto-update only if the museum wants it (not included; the shell has no updater, so a new build means reinstalling).
- Consider Electron "fuses" (disable `RunAsNode`, `NODE_OPTIONS`, inspect args) with `@electron/fuses` at the same time.

## Security model in plain language

- The window only ever shows the one server you configured. Any link, redirect, script, image, frame or network call to a different address is cancelled before it is sent. Links to other `https://` sites open in your normal browser; everything else is dropped. The app never opens a second window.
- The server address must be `https://`. Plain `http://` is accepted only for `localhost` and `127.0.0.1` (development). Addresses with embedded passwords, odd schemes or spaces are refused.
- The web page runs in Chromium's sandbox with no access to Node, files or your computer. The only bridge is: app version, open an https link in the browser, retry, and (for the app's own local screens only) get/set the server address. Remote pages calling "set server address" are refused.
- Camera, microphone, location, notifications and every other permission are always denied. Developer tools are disabled in packaged builds. Mixed (insecure) content is blocked.
- TLS certificate errors are never bypassed. There is no "continue anyway".
- If the server sends no Content-Security-Policy, the shell adds a strict one (`default-src 'self'`, no inline script). Server-sent policies are left untouched. The local screens carry their own CSP.
- **Login/cookie:** the web app sets its own `HttpOnly; Secure; SameSite=Strict` session cookie. The shell does not read, copy or store the password or token. The cookie lives in Electron's persistent partition `persist:museum-review` (inside the OS user-data folder), so you stay signed in across restarts until the server's 2 h idle / 12 h absolute limit ends the session. The web app's Logout button revokes it on the server and clears it. **File > Sign out and clear data** (app menu on macOS) wipes the whole partition (cookies, local storage, cache, auth cache) on this computer, even if the server is unreachable. Changing to a server with a different origin also wipes it.
- Cached photos may sit in the HTTP cache (the server asks for `private, no-store`-class handling); "Sign out and clear data" removes whatever is there.
- Only the server URL is saved in `config.json` (mode 0600, atomic write). No secrets.
- About (app menu / Help) shows the version, the server, and "Private museum collection - do not share outside the team."

## What was and was not verified

Verified on this Mac (macOS arm64, Node 20.20.2, npm 10.8.2, Electron 45.0.0, electron-builder 26.18.0): see the task report; summary: unit tests, the smoke test (navigation lock, permission denial, bridge isolation, setup page, error page), `npm run pack`, `npm run dist:mac` (two dmgs built), and a launch of the packaged arm64 app against a local server.

Not verified: the dmg being mounted and installed, the x64 app running (no Intel hardware), Windows build and installer, anything with a real hosted server, TLS/certificate rejection against a bad-cert server, menu actions by hand (About dialog, Change server, Sign out and clear), `openExternal` actually launching a browser (stubbed in self-test), signing/notarisation, Gatekeeper behaviour of the unsigned app.
