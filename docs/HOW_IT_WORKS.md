# How this project works (plain English)

Written for the project owner. No jargon without an explanation. Where a fact comes from a file, the file is named so you can check it.

To run it yourself: docs/SETUP.md (a demo with made-up data, or the whole pipeline with `scripts/run_pipeline.py`). What may be shared with whom: docs/SHARING.md.

## 1. The goal in one paragraph

The Brick Store Museum has about 2,140 scanned old photographs (portraits, albums, group pictures). The project asks: **can a computer help the museum work out who is in them?** A computer program makes guesses. People at the museum check the guesses. Only what people confirm counts as true. The computer's guesses are never treated as facts.

Two halves:

| Half | What it is | Where |
|---|---|---|
| **The model** (the computer's guesses) | Python programs that find faces and compare them | `cv_experiments/`, `scripts/` |
| **The review app** (the people checking) | A website the museum team uses on a tablet | `review_server/` (back end), `webapp/` (what you see) |

## 2. The model: how guesses are made

1. **Find faces.** A pretrained program (InsightFace `buffalo_l`) looks at every photograph and draws a box around each face it finds.
2. **Turn each face into numbers.** Each face becomes a list of 512 numbers (an "embedding"). Faces that look alike get similar numbers.
3. **Compare.** For every face we find the faces in *other* photographs with the closest numbers. The closeness score is called *cosine similarity*: 1.0 would be identical, near 0 means unrelated. These are the "looks alike" suggestions.
4. **Names.** Many photographs have a name in the file name (for example `004 Joseph Titcomb.jpg`). The museum typed those on purpose, so we accept them as right. A few photographs have a name *printed* on the picture; a text-reading step finds those, and those are the ones people still verify.

Important limits:
- A score such as 0.30 is **not** a percentage chance. It is only a ranking: higher means "looks more alike to the computer".
- The program was trained on modern photographs. Old studio portraits and daguerreotypes are harder, so scores are less reliable.
- That is why every line on the map is labelled a suggestion.

## 3. The package: how the guesses reach the app

The model's output is bundled into one **package** (a zip file, for example `museum-review-small-nb-20261115.zip`). It holds:
- the list of photographs, faces and their boxes,
- the look-alike neighbours,
- the review tasks (pairs to check, names to check),
- small thumbnails.

The package is built by `scripts/pipeline/build_review_package.py`. Each build gets a new ID (a fingerprint of its contents).
**The original museum photographs never leave your machine and are never edited.**

## 4. The server: the middle layer

`review_server/` is a small web server (Python, FastAPI) with a database file (SQLite). It does five jobs:
1. **Imports** a package into the database.
2. **Logs people in** (accounts, passwords, sessions) and controls who can see what (reviewer or admin).
3. **Hands out tasks** and **saves answers** (every answer is stored with who gave it and when).
4. **Decides what counts as confirmed.** A look-alike pair is confirmed only when at least two different reviewers agree and nobody disagrees.
5. **Protects the blind set** (see section 6).

You run it through Docker (a box that holds the server). Locally it is at http://localhost:18080.

## 5. The app: what the reviewers see

`webapp/` is the website itself (React + TypeScript, built with Astryx design components). It is designed for a tablet, in both landscape and portrait. Its pages:

| Page | What it is for |
|---|---|
| **Home** | A grid of the main features. |
| **Tasks** | The list of review tasks. |
| **Same person?** | Two faces side by side; the reviewer answers Same person / Different people / Not sure / Skip. |
| **Same photograph?, Same name?** | Similar checks for duplicate photographs and spelling variants of a name. |
| **Name read from the photo** | Checks a name the text-reader found printed on a picture. |
| **Face labelling** | The reviewer draws a box round every face they can see. This builds the answer key. |
| **Browse** | Look through photographs, names and albums. |
| **Photograph** | One photograph with its faces and the closest look-alikes. |
| **Look-alike map** | All suggestions drawn as a network of round pictures and lines. |
| **Family** | Albums, "looks closer to", and a family tree (only relationships people entered). |
| **Help, Policy** | Plain-language help and the rules reviewers follow. |
| **Team, Admin** | Admins only: accounts, progress, settings. |

## 6. The rules that keep the results honest

- **Blind images.** A set of photographs is kept "blind": the model's guesses and names are never shown for them. Reviewers label them from scratch. Later we compare the reviewers' labels with the model's. If the model had been shown them, the test would be meaningless. Scripts check for leaks.
- **Computer guesses are never ground truth.** Only human-confirmed answers count.
- **Two reviewers must agree** before a look-alike or relationship is confirmed.
- **Names from file names are accepted** (the museum wrote them) and never asked again, except 13 ambiguous names. Names read off the picture are verified.
- **No claims about accuracy** are made until real reviewer data exists.
- **Privacy.** Photographs stay on your machine or the museum's own server. No cloud text-reading, no uploads.

## 7. Where the data lives

| Thing | Where |
|---|---|
| Original museum photographs | Your folder. Never edited. Never committed to git. |
| The package zip | `var/outputs/` (not in git). |
| Reviewer answers | The SQLite database inside the running server's data folder (in Docker: `/data/review.sqlite3`). |
| The code | This git repository. Only commits up to `481d49e` are on GitHub right now. |

## 8. The albums, in this package

There are 7 album folders; 1,617 of the 2,140 photographs are in none. An album is context only: being filed together says nothing about who is in a photograph. The folder name is used as an ID and shown as a cleaned display name (`review_server/album_names.py`, `docs/reference/ALBUM_NAMES.md`).

## 9. How it all fits together

```
museum photographs (your machine, untouched)
        |  find faces, make numbers, compare   (cv_experiments/, scripts/)
        v
   review package (zip) -- import --> server + database (review_server/)
                                           |  tasks, answers, confirm rules
                                           v
                                    review app on a tablet (webapp/)
                                           |  reviewers answer
                                           v
                              confirmed answers = the trustworthy ground truth
                                           |  compare with the model's guesses
                                           v
                                   how well does the model do? (later)
```

## 10. Where each decision is written down

- `docs/REPORT.md` – the project report (methods, data, results so far).
- `docs/HANDOFF.md` – a dated log of what was built and why.
- `docs/ADMIN_GUIDE.md` – running the server, accounts, packages.
- `docs/reference/SERVER_API_NOTES.md` – every server address and what it returns.
- `docs/reference/ACCESSIBILITY.md` – what was done for accessibility and what is not yet tested.
- `docs/reference/ALBUM_NAMES.md` – the album-name proposals waiting for confirmation.
- `docs/reference/VERIFIED_LABELS.md` – how human labels become the answer key.

## 11. Not done or not known yet

- Nobody has used it on a real tablet with real reviewers.
- No screen reader test, and some pages are clipped at 200% zoom.
- There is no accuracy result for the model on this collection, because no human labels exist yet.
- The deployment for the museum team has not been done (`docs/DEPLOY.md`).
