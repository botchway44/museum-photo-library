# Administrator guide (for the museum team)

This guide is for the person who manages who can use the photo review website. You do not need technical skills. You only need a web browser, the website address, and your administrator account. Button names below are the ones on the screen.

The site is private. Please keep the banner at the top of every page in mind: "Private museum collection - do not share outside the team."

## Where things are (one app, 2026-11-10)

The site is one app with a bottom bar (Back, Home, notifications, Help, Settings, Sign out) and a menu (the three-line button) with four sections: Review, Explore, Family and, for administrators, Admin. The old pages are gone; their addresses redirect to the new screens. Administrators have **Team** (counts, coverage, who has done what, agreement, control items, downloads) and **Admin** (People, Add a person, Face labelling progress and downloads, Agreement, Export, Find faces switch, Photo package) in the Admin section, and tiles for them on Home. Each of these screens shows one section at a time (buttons across the top), so nothing needs scrolling. Passwords you create or reset are shown once in a window and are never kept on the screen afterwards. Everything below still describes the same features; wherever it says "page", read "screen".

## Signing in

1. Open the website address you were given (it starts with `https://`).
2. Type your username and password. The first time, the site asks you to choose a new password (the page "Change password").
3. When you are finished, choose **Sign out** (bottom bar, right), especially on a shared computer.

### Password rules

The site checks every new password, for reviewers and administrators alike. A password is refused, with a message that says why, when it

- has fewer than 12 characters (at most 256 are allowed),
- is on the built-in list of very common passwords, even with digits or symbols added at the end or simple letter swaps such as `@` for `a`,
- contains the person's username or their display name,
- is a repeated pattern, a keyboard row or a sequence (`aaaaaaaaaaaa`, `qwertyuiop12`, `123456789012`),
- is built on an easily guessed word (`museum`, `review`, `password`, `welcome`, ...) with only a few characters around it,
- is a single word followed by a year (`Sunshine2026`),
- (when changing) is the same as the old password.

The easiest password that passes is a phrase of four or five unrelated words, for example `violet tractor lantern pebble`. Do not reuse a password from anywhere else. The passwords the site generates for new accounts always pass these rules.

If someone types the password wrong several times, the site makes them wait (30 seconds at first, doubling up to 15 minutes). That is normal protection and it also applies to the correct password during the wait. Wait and try again, or ask the person who runs the server. A stranger guessing at a name does not lock out the real person when they sign in from their usual computer.

## What people see after signing in: the Home page

Everyone lands on **Home** (the same page after a password change). It is a mosaic of picture tiles in two rows that slide sideways (round arrows, swipe, or the arrow keys; the two small squares at the top right make the tiles larger or smaller, remembered per person on that device). The big tile is **Tasks**, followed by Browse, the Look-alike map, Family, Find faces (only while it is switched on), Team and Admin (administrators only) and Help. Tasks opens the **Tasks page** (`/app/tasks`), which has one picture tile per task (Same person?, Name read from the photo (only when the package has names the computer read off captions; the tile is hidden when there are none), Same photograph?, Same name? (the spelling check) and Face labelling when the package has it), each with the person's OWN progress bar and counts; the first task that still has questions is the big tile. The time guesses (in each tile's About popup) are our assumptions (about 10 to 25 seconds an item, 2 to 3 minutes a photograph in face labelling), not measurements. The big button at the top (**Up next** / **Continue where you left off**) opens the task the person worked on last, on the first item they have not answered yet. The bottom bar (Back, Home, the bell, Help, Settings, Sign out) and the menu (four sections: Review has the one entry Tasks, then Explore, Family, and for administrators Admin) are on every page and highlight where you are; the menu also with Change password, the quick tour and Sign out) is on every page and highlights where you are. The first visit shows a four-step tour; it can be reopened from the **Help** page or the name menu. The Help page is plain-language text for reviewers; to show a contact line on it, set the environment variable `REVIEW_HELP_CONTACT` (for example a name and email address) and restart the server. Reviewers can zoom photographs (+ / - buttons, double-click, Ctrl or Cmd + scroll, pinch), press `?` for the shortcut list, undo the last answer (Z or the Undo button on the "Saved" message) and see a "you have finished" page at the end of a task.

## Adding a reviewer

1. Sign in and open the **Admin** page (the "Admin" link at the top of the review pages).
2. In the section **Create a user** enter a username (3 to 32 characters: letters, digits, dot, dash, underscore; no spaces, for example `jsmith`), the person's **Display name** and the **Role** (Reviewer or Admin), then choose **Create user**.
3. The page shows a random starting password once, in a box. Choose **Copy**, send it to the person by a different route from the website address (for example the address by email and the password by phone or message; never both in one message), then choose **I have saved it, hide**. It cannot be shown again; if it is lost, use Reset password.
4. The person signs in and is asked to choose their own password straight away.

Choose the role Admin only for people who should manage accounts and see everyone's progress and exports. Reviewers cannot see the Admin page or other people's answers.

## Resetting a password

If someone forgot their password: on the Admin page, in the table **Users and progress**, find the person and choose **Reset password**. Confirm the question. Send them the new starting password the same careful way. The reset signs them out everywhere and makes them choose a new password at their next sign-in. Their earlier answers are kept.

## Removing someone's access

Choose **Disable** next to their name. They are signed out immediately and cannot sign in again. Choose **Enable** to give access back. Their answers stay in the data so the results remain complete. You cannot disable your own account or the last administrator. Do this when someone leaves the project. If a person asks to be erased from the records, the person who runs the server can anonymise the account (their answers stay, the name does not); see `docs/reference/SERVER_OPERATIONS.md`.

## Seeing progress

### Review tasks: "Users and progress"

For each user the table shows four columns, one per review task (Same person?, Name read from the photo, Same photograph?, Same name?). A cell reads `done/total` and, when there are some, `(n skipped)`. For example `37/100 (4 skipped)` means the person has answered 37 of the 100 items in that task, 4 of them with "skip". Items they have not touched are the rest (here 59). Also shown: role, status (active or disabled, and "must change password" until the person has chosen their own), and the last sign-in.

The section **Reviewer agreement** shows, for each pair of reviewers and task, how many items both answered and how often they gave the same answer (and a kappa value once there are at least 10 shared items). Agreement is not a score for any one person; some photographs are simply hard. "Not enough overlapping answers yet" just means no two people have answered the same items so far.

### The Team page (administrators)

Open **Team** in the top bar. It shows counts and usernames only: no photographs, notes, comments or typed names.

- **Overview**: active accounts, how many people have answered anything, answers per task.
- **Progress by reviewer**: answers given out of the items in each task (with the share marked not sure or skipped) and finished images in face labelling, plus **Last active** (the time of the person's latest answer, "never" if none).
- **Do reviewers agree?**: for pairs of reviewers, how many items both answered with a real answer, how often they gave the same answer, and kappa once at least 10 items are shared. Skips and answers where Details were opened are left out. Rows with fewer than 10 shared items are shown in colour: read them as a hint only. It is not a score for any person.
- **Control items in face labelling**: for each reviewer, how many control faces (the first "looks like" name was deliberately a weak match) they answered, how many of those they accepted, and the same for ordinary faces. A high rate on control faces suggests accepting the first suggestion without looking; compare with the ordinary-face rate and treat small counts as a hint. This is the same measure `scripts/analysis/score_suggestions.py` reports (admins only; reviewers are never shown which faces are controls).
- **Download**: the same Excel-safe answers file, raw file, suggestion log and combined face-labelling file as on the Admin page.

### Face labelling: "Face labelling progress"

For each user: **Blind images done** (for example `1/3`: finished 1 of the 3 blind-subset photographs), **Assisted images done** (finished images out of all the images the person may see boxes on, with skips in brackets), **Unlocked blind images** (blind-subset photographs for which the person has already looked at the computer's boxes) and **Last change**. A blind photograph only counts towards "Assisted" after it has been unlocked. When the package has the **groups set**, a column **Groups set images done** shows progress on that second list (it has no blind pass).

## Getting the results out

### Review decisions

In the section **Export** there are two buttons:

- **Download for Excel (safe)**, the one to use. It is the normal CSV file with one change: its first line is `# excel_safe=1` and any cell that starts with `=`, `+`, `-` or `@` (or a tab or line break) gets a single quote in front. Reason: a reviewer's note such as `=HYPERLINK(...)` would otherwise be run as a formula when someone opens the file in Excel or Google Sheets. The quote is only there for the spreadsheet; the project's scripts remove it again (they do so only for files that have the `# excel_safe=1` line).
- **Download raw CSV (for scripts)**. The unmodified file the scripts were written for. Do not open it in a spreadsheet. If you only keep one file, keep the safe one: both are read by `merge_reviews.py` and give identical results.

Send the file to the project team lead, who combines it with the other project data. The file contains people's usernames and any corrections or notes they typed, so keep it in a private folder and do not email it to wide lists. Each export is recorded in the site's activity log (including which variant).

### Face labelling

In **Face labelling progress**, each user row has four download buttons: `blind (Excel safe)`, `blind raw`, `assisted (Excel safe)`, `assisted raw` (and, when the package has a groups set, `groups (Excel safe)` and `groups raw`: the same file format for the groups images only, marked `# set=groups`), and below the table **Download combined for Excel (safe)** and **Download combined, raw** (all users and both passes in one file, for looking at; the scoring script uses the per-user files). The files carry the extra header lines the scoring script checks (mode, reviewer, policy hash, detections fingerprint). The scoring script needs the blind file and the assisted file of the same person. The safe/raw difference is the same as above.

## Importing a review package

Section **Import review package**: choose the zip made by `build_review_package.py`, then **Import package**. The page uploads it directly (about 100 MB takes well under a minute on a normal connection) and then says "Imported package <id>." or "Import failed: ..." with the reason.

- A package that is not a review package, contains unsafe file names, expands to far more than its size (a "zip bomb"), exceeds the size limit (default 600 MB zipped, 900 MB unpacked) or whose face-labelling section does not check out, is refused as a whole; nothing is changed.
- Only the photographs that the package's item list refers to are kept; other files in the zip are ignored.
- If the current package already has answers, the import is refused. The tick box "Replace the current package even though it already has decisions" replaces it anyway; the old answers stay on the server as history but are no longer shown, and exports then cover the new package (the person who runs the server can still export the old one). Do not do this while people are reviewing.
- A package that contains the face-labelling section must not be given to people who review offline from the zip: the zip contains the computer's boxes for the blind photographs. Offline reviewers get a package built without that section.

## The face-labelling task and the blind rule

Reviewers (and administrators, if they label themselves) find it under the link **Face labelling** (page "Face labelling - Museum photo review"). Each image shows a mode line: "Blind: no model boxes" or "Assisted: model boxes shown".

- **Blind subset.** A fixed set of photographs (3 in the pilot, shown first) is labelled first WITHOUT the computer's boxes: the person draws a box around every face they can see, optionally adds name, certainty and evidence, and chooses **Image done (d)** (or **Skip image (k)** with a reason). Only after Image done does the button **Show model boxes (assisted pass)** appear. It asks "After this, your blind annotation of this image is frozen and cannot be changed. Continue?"; **Yes, unlock** shows the model's boxes for that photograph for that person only. The blind drawing can no longer be changed; later changes go into the assisted pass, which is stored separately. The point is to measure how many faces people find without being influenced by the computer, so a blind photograph that was skipped does not unlock.
- **All other photographs** are assisted from the start: accept, reject or mark unassessable every model box, move or resize boxes that are slightly off, add boxes the model missed, add names; finish with Image done. A box that is still "pending" blocks Image done.
- The page links the full policy (**Full policy**, opens a new tab); everyone labels by the same written rules and the policy's SHA-256 is recorded in every export.
- Work is saved to the server as people go (the indicator at the top says "All answers saved"). If the same photograph was saved from another tab or computer, the page asks which version to keep; nothing is overwritten silently.

What you, as administrator, should know about the blind rule:

- The server enforces it per person: nobody (administrators included) receives the model's boxes for a blind photograph before finishing it blind themselves. The Browse tab hides the box count of locked blind photographs too.
- Admin exports contain only what each person saved. There is no way to look at other people's blind drawings from a reviewer account. Be aware that the administrator's export of another person's ASSISTED annotations (and the combined file) contains the computer's boxes for every image in that person's assisted pass, including blind-subset images that YOU, the administrator, have not unlocked yourself: the server does not filter exports. If you also label blind images yourself, finish them (or at least do the blind pass) before opening those exports. The Admin page says so next to the export buttons.
- One person's finished blind work never unlocks anything for someone else.
- The rule cannot stop a person from choosing "Image done" without drawing anything in order to peek. That would show in the data as blind photographs "done" with no faces; check the blind column of the progress table and the exports for it.
- If the policy text is edited after people started, a new package must be built and imported (new package id) instead of editing the old one; the old annotations stay with the old package.

## "Looks like" suggestions, controls and the groups set

**What reviewers see.** In the assisted pass (never in the blind pass, and for a blind-subset photograph only after the person has finished and unlocked it), selecting a face shows up to three suggested names, each as one button ("Yes, <name>") next to a small picture of the matching reference face, plus "From filename: <name>" when the photograph has one clean file-name lead and one face, and "From caption: <name>" for a TYPED caption on the photograph (see "Captions on the photographs" below). Below them: **Not them**, **Someone else** (type a name; the box suggests names from the file-name leads) and **Skip**. A suggestion is a lead, not a fact; no score is shown. Clicking a name fills the face's name field; the answer is saved with the image like any other change and can be undone.

**Controls (rubber-stamp check).** For about 15% of the faces (chosen by a fixed seed, so a rebuild picks the same faces) the first suggestion is replaced by a deliberately unlikely person (similarity below that face's 20th percentile, and not the person the file name names). Reviewers are not told which faces these are, the page looks the same, and the server never sends the flag. If many controls are accepted, people are accepting the first suggestion without looking.

**Suggestion log and evaluation.** On the Admin page, under the face labelling downloads: **Download suggestion log** (Excel-safe or raw; admins only: it contains the hidden control flag and score bands). Columns: `suggested_keys` (what was offered, in order), `accepted_key`, `action` (`accepted`, `rejected_all`, `typed`, `skipped`), `control` (1 = a control face), `score_band` (computed on the server from the stored scores) and more. To evaluate, from the project root:

```
.venv/bin/python scripts/analysis/score_suggestions.py suggestion_answers.csv --out docs/results/suggestion_acceptance.md
```

It prints the suggestion acceptance rate, the acceptance on controls (rubber-stamp rate), the rate by score band and by source (aggregate numbers only; the report has no names). Compare the rubber-stamp rate with the rate on ordinary faces before trusting accepted names; a face the reviewer left unanswered has no row.

**Groups set.** A second list of photographs (photographs with two or more detected faces that either have a file-name lead (identified or album photographs) or have a caption on them; 66 in the current package, 7 of them only because of a caption) with its own progress, chosen by rule and not at random. The page shows a set switch ("Pilot set" / "Groups set") when the package has both. Because these photographs are not a random sample, `scripts/analysis/score_annotations.py` reports them in a separate section and keeps them out of the detection baseline; give it the groups file (`face_annotations_<user>_groups.csv`) in addition to the pilot files. The frozen pilot is unchanged.

**Captions on the photographs.** When a scan has text on it (a typed slip, handwriting on a mount, a label), the face under it shows a panel **Caption on the photo** with a picture of the caption, so the reviewer can read it themselves. Typed captions that the computer read reliably also give a button "From caption: <name>" with the label "Machine reading of the typed caption: it can be wrong"; one click confirms it like any other suggestion (Not them, Someone else and Skip work the same). Handwriting is never read by the computer: the reviewer only gets the picture and types what they read in the name field. If the link between caption and face is unsure, the picture comes with the note "This caption may belong to a neighbouring face" and no name. For a blind-subset photograph the caption picture, name and link appear only after the same person has finished and unlocked the photograph, like the boxes. In the current package 15 faces in 11 photographs have a caption picture (3 with a typed name; none is in the blind subset). Caption names are leads: they are not added to the people list or the gallery, and reach the verified labels only when a reviewer accepted them. In the suggestion log, `caption_name` is the offered typed name (empty for handwriting), `caption_crop` is 1 when a caption picture was shown, `caption_link` is linked/group/ambiguous and `caption_class` the kind of text (typed_label, light_region, unlabelled); `accepted_source=caption` marks an accepted typed name. The combined export has `caption_name` and `caption_crop` as its last two columns.

**Policy v2 and rebuilds.** The annotation policy was revised (v2, 2026-10-26): faces on mounted prints, cabinet cards and photographs placed on an album page are normal faces to box and name; only faces that are depicted objects inside the scene (framed picture on a wall, painting, statue, newspaper halftone, poster) are unassessable. Nobody had initialled the first version and no annotations existed, so nothing was redone. Everything that embeds the policy hash (the local annotation pages, the review package, a server import) must be rebuilt after any edit to `docs/results/annotation_policy.md`: `scripts/pipeline/build_annotation_page.py`, `scripts/pipeline/build_groups_set.py`, `scripts/pipeline/build_review_package.py --annotate`, then import the new package (a new package id).

## What each reviewer task means

Reviewers see tabs. They are told to work through the tasks in this order and may stop at any time; their answers are saved as they go.

- Same person? Two face crops from different photographs. The reviewer says Same, Different, or Can't tell. The aim is to find out how often the computer's suggestions are right. Reviewers should judge from the faces and context, not guess from names. A few pairs are deliberate tests (obviously different people) to check the process; they look like any other pair.
- Name read from the photo ("Is the name on the photo read right?"). Only for a name the computer read off a typed caption printed on the photograph. The reviewer sees the picture of the caption and the reading, labelled "Machine reading, may be wrong", and says right, wrong (and types the right name) or not sure; the face the caption sits under is pre-selected. A name from a file name is NEVER asked here: the museum wrote it on purpose, so it is an accepted label with the source "filename, by the museum" (it is not checked by us and is not reviewer-verified). The task has very few items, sometimes none (an old package's file-name items stay stored and exportable but are not shown, and `/app/review/label` simply says there is nothing to check). Items are made from the package's face-labelling section when it is imported and when the server starts; blind-subset images never get one. On a photograph with several faces, Face labelling offers the file-name name on every face and the reviewer taps the face it belongs to (that tap picks the face; it is not an identity check).
- Same photograph? Two photographs. The reviewer says whether they are the same exposure (a duplicate or copy), a different exposure from the same sitting, or a different photograph, or unsure.
- Same name? Different spellings of what may be one person's name, with example photographs. The reviewer says Same, Different, or Unsure.
- Browse and Graph. Optional (their own pages, not tabs). The reviewer looks through photographs by name or album folder, sees which ones the computer finds similar, and can flag a photograph (name wrong, not a face, duplicate, other) or comment on it. Reviewers are asked to do this last, because it shows the computer's suggestions and other reviewers' agreed answers. See "Browse, the photo page and the graph" below.

There is also a Details button on some tasks that shows the computer's score. Reviewers are asked not to open it, because it can bias their answer; when it is opened the answer is set aside from the main results.

"Skip" and "Can't tell" and "Unsure" are always acceptable answers. We would rather have an honest "unsure" than a guess.

Reviewers who save very fast (more than 240 answers in a minute, or more than 4000 in an hour; far above normal use) see "You are saving too fast" and the page retries by itself after a moment. Nothing is lost.

## Good practice

- Give each person their own account; never share one.
- Remind reviewers not to take screenshots or copies of photographs and not to share the address or their password. The browser may reuse a photograph it has shown for one hour without asking the server (private to that person's browser). After that hour the copy is only stale, not deleted: it stays on that computer's disk until the browser removes it or the person signs out (**Log out** clears the site's cached photographs). So on a shared computer always choose **Log out**. Another account on the same browser has to ask the server again, and the server refuses it unless it is signed in and enabled.
- Review the user list now and then and disable anyone who no longer needs access.
- If you think a password or account was misused, reset or disable it right away and tell the person who runs the server.

## Who to contact

For anything about the server itself (outages, backups, certificate errors, you are locked out as administrator) contact the person who runs it: <name, email, phone>.


## Small first ask, reviewer shares and the one-screen task pages (2026-10-28)

- Build a short first package with `scripts/pipeline/build_review_package.py --small-first-ask` (about 47 minutes in all at 25 s per item; the shared core is about 13 minutes). Details and the selection rule: docs/reference/REVIEW_WORKFLOW.md section 0. It writes new file names and never overwrites a package.
- The Team page now has a "Coverage" table: for each task how many items nobody, one person, or two or more people have answered. Reviewers are sent first to the shared core and then to items nobody has answered, so aim for few items with no answer and enough with two or more.
- Time estimates on Home come from each person's own answer times (median gap between answers, gaps over 3 minutes are breaks, at least 4 timed gaps); until then 25 seconds per item is shown and labelled as a typical pace.
- Every task page fits one screen with one control bar (answers, Back/Next/Undo, progress, note, shortcuts); notes and comments open as a popup. Each task has a one-line "why" banner the person can close; the choice is stored on the server per person (preference `why_hidden`, `GET/PUT /api/me/prefs`).

## Browse, the photo page and the graph (2026-10-28)

New pages, in the top navigation next to Tasks: **Browse** (`browse.html`), a photograph's own page (`photo.html?id=...`) and **Graph** (`graph.html`). The old "Browse and comment" tab is gone; its address (`review.html?task=browse`) redirects to Browse. Comments and flags use the same API and the same data as before (the flag reasons are now: name is wrong, a box is not a face, duplicate, other; flags made with the old reasons still show and are exported unchanged).

- **What a reviewer can do.** Browse: search a name, file name or album folder; switch between Photographs, Names (an A to Z list of the file-name names with how many photographs carry each) and Album folders (a "family folder" view that lists the names filed in one folder; it is labelled as context only and says nothing about relationships). A click previews a photograph in a popup (Open full page / See more like this). The photo page shows the picture with its face boxes and, for the selected face, the photographs it looks similar to, each with a small picture, the name from that photograph's file name (always labelled "file name says (provisional)") and "looks similar (0.24)". More like this follows the nearest faces from photograph to photograph with a trail back. The Graph draws the same suggestions as a map: dashed grey = the computer's suggestion, solid green = confirmed by reviewers, red dotted = reviewers say different people; thicker = more similar.
- **Everything is a proposal.** A line says "these two faces look similar to the computer", never "same person". The similarity number is the pretrained model's cosine similarity, not a probability. A true family tree is not possible from faces and is not offered; the album folder is the only family context and is labelled as such.
- **When a line is "confirmed" or "rejected".** Only when at least two different reviewers answered the matching "Same person?" pair the same way and nobody answered the other way (`CONFIRM_MIN = 2` in `review_server/routes_explore.py`). One reviewer's answer, or a disagreement, leaves the line a proposal. Each reviewer also sees their own answer in the popups. Because Browse shows other people's agreed answers, reviewers are asked to do it after their tasks (the Help page says so); this is the same caution as before for the computer's suggestions.
- **The blind subset never appears** in Browse, the photo page, More like this or the Graph: not listed, counted, named, linked or mentioned, for any user, even one who has unlocked it in Face labelling. Asking for one answers "not available", exactly like an unknown id. The importer refuses a package whose neighbours file mentions a blind photograph.
- **The data comes from the package.** Build it with `scripts/pipeline/build_review_package.py --small-first-ask --neighbors` (or any build plus `--neighbors`): that adds `neighbors.json` (each face's 8 most similar faces in other photographs: ids, cosine and nothing else; same-photograph copies and the blind subset excluded; faces under 40 px wide are left out like in the pair tasks) and writes to new names (`museum-review-small-nb-<date>.zip`, `review_package_small_nb_<date>/`). A package without it still imports and works: Browse, the photo page and the album view work, and More like this / the Graph say there are no "looks like" links. Re-importing a package asks the same questions as before (an existing package with answers needs `?force=1`).
- **Limits.** The graph shows at most 150 photographs (or people and folders) and 1500 lines and says so ("Showing the 150 strongest ..."); reviewers' answers are drawn first and always survive the cap on lines. "Minimum similarity" (default 0.30) only hides weak proposals on the screen; it is not the 0.277 decision cutoff and not a rule about who is who. Browse lists photographs by file-name names, which are provisional.

## Name fields: choose from the list or type (2026-10-28)

Wherever a reviewer enters a person's name (the corrected name in "Name read from the photo", the name box in Face labelling), the box offers the names that already appear in the file names. Typing narrows the list (capitals, accents and punctuation do not matter; names that start with the letters come first, then names with a word that starts with them, then the most photographed); the arrow keys and Enter, or a click or tap, choose one; Esc closes the list. A name that is not in the list can always be typed and is kept exactly as typed (only extra spaces are tidied); it is marked "New name: this spelling is not in the list yet", which is information, not an error. When a typed name is close to a listed one (a nickname, a small spelling slip, a missing title) the box says "Did you mean ...?" with a button; nothing is ever changed without that click. The list never includes a name that appears only on the hidden blind photographs, and it never shows the computer's suggestions, except in the second (assisted) pass of Face labelling, where the computer's "looks like" names sit in their own labelled group above the list. The list is the file-name spellings as they are: variants such as "Gracie" and "Grace" are separate entries until reviewers decide they are the same (task "Same name?"). The answer does not record whether a name was picked or typed.

## Downloading the family relationships (2026-11-01)

Team page > Download > **Download family relationships for Excel (safe)** (admins only; the same file is `GET /api/admin/relationships.csv`). One row for every entry a reviewer made on the Family tree: `person_a, person_b, kind, status, agree, disagree, stance, entered_by, created_at, note`. `kind` is parent, spouse or sibling (a "child" entry is shown as the parent link the other way round, so `person_a` is always the parent). `status` is confirmed (at least two reviewers agree, nobody disagrees), proposed or rejected (at least two disagree, nobody agrees); `agree` and `disagree` count the reviewers for that relationship (the same on every row of it); `stance` is what this row's reviewer said; `entered_by` is their username. The file always starts with `# excel_safe=1`, and any cell that begins with = + - @ is quoted so a spreadsheet cannot run it. It contains usernames and what people typed: keep it private. A name that exists only on the held-back photographs for the first pass without suggestions is never exported, and a note that mentions one is replaced. Each download adds one line to the audit log (the number of rows only).

## Find faces from a photo: OFF until the museum approves it (2026-11-01)

**Museum approval is required before you switch this on.** It lets a reviewer upload one photograph from their own computer and see which faces of the collection look closest to the faces in it. The museum should agree in writing that staff may upload photographs to this site for this purpose, and that the people in those photographs are not harmed by it; do not turn it on to "try it" with real family photographs.

How it is protected: it is off in two places and a request is "not found" until both are on. (1) The server setting `REVIEW_PHOTO_SEARCH=1` (set by whoever runs the server, then restart). (2) The switch on the Admin page, section **Find faces from a photo**, which asks you to confirm and records who switched it and when in the audit log. While off, the page, its address and the top-bar entry do not exist for reviewers. What happens to an upload: it is read into the server's memory, checked (JPEG, PNG or WebP decided from the file's own bytes, at most 8 MB, at most 36 megapixels), searched and thrown away; it is never written to disk or to the database and the log only gets a count ("faces 2, matches 16"). Results are labelled as the computer's proposals ("looks closer to"), never as names, and the 20 photographs held back for the blind pass are never searched or shown. Limits: 3 searches a minute and 12 an hour per person, and one search at a time on the whole server.

What you need besides the switches (the Admin page shows what is missing): the face model software and files on the server (the default Docker image does NOT include them: insightface, onnxruntime and the buffalo_l files, see docs/reference/PHOTO_SEARCH.md) and a **gallery** of the faces of the active package, built once per package with `python -m review_server import-gallery --embeddings <embeddings.npy> --index <embeddings_index.csv>`. The gallery is face embeddings (numbers, no pictures); it is private, kept in the data folder, and must be rebuilt after a new package is imported.
