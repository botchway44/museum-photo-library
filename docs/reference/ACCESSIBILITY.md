# Accessibility

What this file is: an honest record of what was **checked by script** on the React app, what it found before any change, what was fixed, and what has **not** been verified. It is not a WCAG conformance claim and nobody has tested the site with a screen reader.

## How it is checked (automated)

`tests/web_cdp_a11y.py` drives headless Chrome (Chrome DevTools Protocol, the same driver as the other browser scenarios) against the real review server with a synthetic package (no museum images), signs in as a reviewer and as an administrator, and visits **41 screens and dialogs** at **landscape 1024x768 and portrait 768x1024** (touch emulation on), 82 scans in all:

sign-in, Home, Home "about a task" dialog, Tasks, Tasks "about a task" dialog, menu drawer, notification drawer, Settings, sign-out confirmation, quick tour, keyboard shortcuts, Help, the labelling rules page (`/app/policy`), Change password, not-found, Browse (photographs, names, albums), Browse filter and page-jump dialogs, Photo and its flag dialog, look-alike map and its options, Family (collection, tree, picture tree), choose-a-person and propose-a-relationship dialogs, name check ("Is the name right?") and its More dialog, Same person? and its More dialog, Same photograph?, Same name?, Face labelling first (blind) pass with its More and Skip dialogs, Team, Admin, the Find faces switch confirmation, Find faces.

Run it: `cd webapp && npm ci` (axe-core is a pinned dev dependency), `cd webapp && npm run build`, then `.venv/bin/python -W ignore tests/web_cdp_a11y.py out.json` and `.venv/bin/python tests/a11y_report.py out.json`. The scan is also a unit test (`tests/test_webapp_a11y_e2e.py`) that fails if any scan finds an axe violation, a control under 48 px, a missing name, a dialog that traps or loses focus, or a toast without a live region. Set `A11Y_ONLY="Home,Browse"` to scan only screens whose name contains one of those words.

Checks per screen:

| Check | How |
|---|---|
| axe-core 4.11.1 (pinned, dev dependency only, `npm audit` 0) | rule sets wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa and best-practice; injected through the debugging protocol, so the page's strict CSP is not loosened. "Needs review" results are counted separately and are **not** treated as passes. |
| Accessible name on every control | script: aria-labelledby, aria-label, label, text, alt, title |
| Visible keyboard focus on every control | script: Tab through the page; for each stop compare the control and its surroundings with and without focus (outline, shadow, border, background, underline) |
| 48 px touch targets | script: every button, link, field, checkbox (its label counts), slider (its track counts) |
| Keyboard-only dialogs | script: open with Enter on the opener; focus moves inside; 16 Tabs never leave; Escape closes (a visible tooltip takes the first Escape, by design); focus returns to the opener |
| Live regions | script: every toast, notice, error and status message is inside role status / alert / log or aria-live |
| Information by colour alone | heuristic: a control in a pressed / selected / current state is compared with a sibling; flagged when only colour properties differ |
| Text at 200% | script: the root text size is doubled; reports text clipped in a box that cannot scroll, controls that cannot be reached by scrolling, covered controls, sideways scroll |
| Reduced motion | script: `prefers-reduced-motion: reduce` emulated; counts running animations and animated elements |
| Landscape and portrait | every check above at 1024x768 and 768x1024 |

## Before and after

| | Before (royal-blue theme, before any change) | After |
|---|---|---|
| axe: rule failures (one rule failing on one scan = 1) | 79 | 0 |
| axe: elements affected | 79 | 0 |
| scans with an unnamed control | 0 | 0 |
| scans with a target under 48 px | 4 | 0 |
| scans with a toast / notice lacking a live region | 0 | 0 |
| scans with a control without a visible focus indicator | 8 | 0 |
| scans where Tab never reaches a visible control | 2 | 2 |
| scans with state shown by colour alone (heuristic) | 30 | 0 |
| dialogs failing the keyboard check (of 36) | 4 | 0 |
| scans with clipped / unreachable text at 200% | 15 | 8 |
| scans still animating under reduced motion | 0 | 0 |

Scans: 78 before, 78 after (39 screens and dialogs x 2 orientations); scans that could not be run: 0 before, 0 after.

## Violations found BEFORE any change (royal-blue theme)

axe-core, 78 scans, 79 rule failures on 79 elements:

- `region` (moderate): All page content should be contained by landmarks. 42 elements on 21 screens (Admin, Blind pass (Face labelling, first pass), Browse: albums, Browse: names, Browse: photographs, Change password, Family: collection, Fam). Example: `.kiosk-notice`
- `page-has-heading-one` (moderate): Page should contain a level-one heading. 32 elements on 16 screens (Admin, Blind pass (Face labelling, first pass), Browse: albums, Browse: names, Browse: photographs, Family: collection, Family: picture tree). Example: `html`
- `heading-order` (moderate): Heading levels should only increase by one. 2 elements on 1 screens (Home). Example: `a[data-cta="pair"] > .tile-scrim > .tile-head > h3`
- `landmark-unique` (moderate): Landmarks should have a unique role or role/label/title (i.e. accessible name) combination. 2 elements on 1 screens (Admin). Example: `section`
- `color-contrast` (serious): Elements must meet minimum color contrast ratio thresholds. 1 elements on 1 screens (Browse: page jump dialog). Example: `label[for="goto-num"]`

Found by the scripted checks (not by axe):

- Graph legend and the "How alike at least" slider were under 48 px (a 27 px legend summary, a 20 px slider thumb).
- Native select boxes, checkboxes and the range slider in the Filter, Map options, Flag and Propose-a-relationship dialogs showed no focus indicator when reached with Tab.
- On the Face labelling screen, Escape in the More and Skip dialogs closed the dialog but then dropped focus to the page (the screen's own Escape handler blurred the control the dialog had just returned focus to).
- The first Home, Browse, Family and Admin "tabs" were plain buttons with `aria-pressed` / `aria-selected`: no real tab semantics, no arrow-key movement, and the active one differed from the rest by colour only (30 scans).
- At 200% text size the main area cut content off with no way to scroll (`overflow: hidden`) on Home, Name check, Same person?, Photo, Find faces and the Family collection; tile text strips had a fixed height and clipped; the Admin tables truncated "Reset password" to "Reset p...".
- The "Show known names" caret button on the name check is not in the Tab order (by design: the combobox opens with the arrow keys, as in the ARIA combobox pattern). Listed, not changed.

## What was changed to fix these

- Landmarks and headings: the privacy notice is a labelled `aside`; the top-bar screen name is the page's one `h1` on every screen that does not carry its own (Home, Help, Change password, not found); Home tiles and the Same name? columns use `h2`.
- Real Astryx components instead of raw ones: `Selector` (all 8 raw `<select>`), `CheckboxInput` and `Slider` (the raw checkboxes and range sliders), `FileInput` (package upload and Find faces: the last raw `<input>`), `Table` (the 2 raw `<table>`: Admin and Team tables, the keyboard-shortcuts table), `TabList` / `Tab` (Admin and Team sections, Family views, Browse views: real `tablist`, arrow keys, `aria-selected`, `aria-controls`), `List` / `ListItem` (the Family relationships list). Raw elements in `webapp/src` before: 8 `<select>`, 9 `<input>`, 2 `<table>`, 4 `<button>`; now 0, 0, 0 and 3. The 3 raw buttons that remain are on purpose: the picture tile (a `<button>` with `aria-pressed`), the numbered face boxes laid over a photograph, and the small thumbnails in the Same name? grid.
- State is never colour alone: a chosen option is a solid near-black pill with a tick; the active tab is bold with a thick line; selected face boxes get a tick in their number.
- Focus ring: 3 px blue with a white gap, on every control (Astryx checkboxes and the slider draw their own).
- Escape on Face labelling no longer steals focus back from a dialog that just closed.
- 200% text: stages have minimum sizes in text units and the main area scrolls instead of clipping; tile strips grow instead of clipping; table cells wrap; tab strips wrap onto a second line; the existing reduced-motion rule was widened to pseudo-elements and the loading shimmer (the scan found nothing animating before or after).
- Targets: Legend is a 48 px button; slider tracks are 48 px high.

## After


axe-core, 78 scans: **0 rule failures on 0 elements**.

## What is left, and what is NOT verified

Decided, not defects:

- The "Show known names" caret on the name check is not in the Tab order. The name list opens with the arrow keys, as in the ARIA combobox pattern. (The scan lists it; the test file allows it by name.)
- A tooltip that shows on keyboard focus takes the first Escape and the dialog the second (WCAG 1.4.13 asks for this). Counted as correct if two presses close the dialog.

Known gaps the scan reports at 200% text (eight scans; none is a control that cannot be reached):

- Browse and Family: the title of a picture tile is cut after two lines with an ellipsis. The whole name is on the tile's accessible name and in the popup, but it is not visible on the tile at large text sizes.
- Look-alike map: the name buttons sit on a pan-and-zoom canvas, and at large text some are under the toolbar until the map is moved. Keyboard operation of the map (moving, zooming, reaching every node) was not examined beyond the Tab walk.
- Name check: one face box can sit under the zoom buttons at large text.
- Admin people table: the white card scrolls sideways at large text (intended, so words are never squeezed); the scan reports a scroll box.
- Home: the paged strip scrolls sideways by design; the Astryx progress bar has an inner element wider than the tile. Both are reported by the clipping heuristic and are not content that is lost.

Automated, but only as good as the heuristic: the focus check compares styles with and without focus (it cannot judge whether a ring is large enough to see); the colour-alone check only looks at pressed / selected / current states; the 200% check scales the root text size, which is what iPadOS / Android text-size settings do, but it is not the browser's zoom and says nothing about 400% reflow.

axe-core could not decide these (reported as "needs review", **not counted as passes**): aria-valid-attr-value x12, color-contrast x187, form-field-multiple-labels x8. The colour contrast ones are text on photographs and on Astryx surfaces that axe cannot resolve; the palette itself is checked from the tokens by `webapp/src/theme/palette.test.ts` (7:1 for body text) and the main surfaces are measured live in `tests/web_cdp_webapp.py`.

**Not verified at all, because it was not done:**

- No real tablet. Everything ran in headless desktop Chrome with touch and a tablet-sized window emulated: no iPad / Android browser, no on-screen keyboard, no real fingers, no real pinch.
- No screen reader. VoiceOver (iPadOS, macOS), TalkBack, NVDA, JAWS were not used. The scan proves that names, roles and live regions exist in the page; it does not prove that they are announced well, in a sensible order, or that the wording makes sense when spoken.
- No switch control, voice control or external keyboard on a tablet.
- Drawing, moving and resizing a face box on the Face labelling screen, and panning the map, are pointer actions; whether a keyboard-only or switch user can do the same job was not examined.
- No forced-colours / high-contrast mode, no browser zoom to 400%, no right-to-left text, no non-English text.
- No user testing with museum staff, and no review of reading level or cognitive load beyond the plain-words rule for the wording.
- This is not a WCAG conformance claim at any level.


## Mosaic grid (2026-11-14): Home, Tasks, Browse

Checked by the same scripts (Home, Tasks, Browse photographs / names / albums, both orientations): axe 0 violations, no target under 48 px, nothing clipped, covered or unreachable at 200% text. Decisions: the tile-size switch is a radio group (Tab reaches the chosen size, arrow keys the other: listed in `KNOWN_NOT_IN_TAB_ORDER` in `tests/test_webapp_a11y_e2e.py`); tiles are a list (`ul` / `li`) in column order (down, then across), the same order as Tab; the round arrows have their own gutters and are real buttons (disabled at the ends, hidden by fading); Left / Right arrow keys page the mosaic; at large text the grid keeps a minimum height in text units and the main area scrolls, and a tile whose words do not fit scrolls inside itself instead of cutting them off. NOT verified: a real finger swipe on a tablet (touch is emulated), a screen reader.
