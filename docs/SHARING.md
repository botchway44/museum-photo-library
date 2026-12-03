# Sharing: what is safe, what is private

## Safe to share (it is in git)

The code, tests and documents in this repository, the committed album display-name list `review_server/data/album_display_names.json`,
aggregate numbers in `docs/results/`, and the synthetic demo (`scripts/demo_server.py`, no real photo or name in it). Do not paste real
names, file names or photo ids from the museum data into issues, chats with outside services, or pull requests.

## Private (never GitHub, never a public link, never an AI chat or a cloud OCR)

| What | Where it lives | Why |
|---|---|---|
| Museum photographs, the archive zip and its `.sha256` | `Brick Store Museum--Experiential Project Fall _26/`, `*.zip` | The museum's property; not ours to redistribute |
| Manifest, names, decisions, judge output | `data/private/` | Real names and collection paths |
| Models, detections, embeddings, packages, databases | `var/` | Derived from the photos; embeddings are biometric data |
| Secrets | `.env*`, `deploy/.env*`, `deploy/incoming/` | Credentials and uploads |

All of these are git-ignored. Check before every commit: `git status` and `git diff --cached --stat` must show no image, zip, sqlite file, `var/`
or `data/private/`.

## Sending the cleaned-up work to a teammate (the private bundle)

An explicit step, never automatic. The bundle is one zip of text and data files: the name clean-up (judge instructions and outputs, decisions,
applied/review/variants lists, `mapping.json`, structured names), the album people table, and the curators' decision files
(`dup_decisions.csv`, `person_aliases.csv`, frozen pilot and blind lists, caption readings). It has **no photographs**. Every file is listed
with its sha256 in `MANIFEST.json`, labelled "PRIVATE: museum data, share only with the project team over a private channel, never GitHub".

```sh
python scripts/owner/export_private_bundle.py                 # writes var/outputs/private-bundle-<date-time>.zip
shasum -a 256 var/outputs/private-bundle-*.zip          # tell the receiver this value in a separate message
```

Send it over a private channel (an encrypted messenger, a private team drive that only the team can open, or an in-person USB stick). Not
GitHub, not email to a mailing list, not a public link. The receiver:

```sh
python scripts/owner/import_private_bundle.py private-bundle-....zip --verify-only   # hashes must match
python scripts/owner/import_private_bundle.py private-bundle-....zip                 # into data/private/; refuses to overwrite (--force moves old files aside)
python scripts/run_pipeline.py --list                                          # steps with existing outputs are skipped
```

Optional `--with-package` adds the finished review package. That zip is different: it contains small **thumbnails of museum photographs**
(800 px at most). The export warns and asks you to type `yes`. Only send it to people who are already allowed to see the collection, and
tell them to keep it out of cloud folders.

## The starter kit (skip the slow steps)

The default bundle is small and holds only the names and decisions. The **starter kit** is the same bundle plus the derived data of the slow
steps, so a teammate does not have to run detection (10 to 30 minutes), the links, the aliases or the package build. Make it with `just kit`
(or `python scripts/owner/export_private_bundle.py --starter-kit --with-package`; `--yes` skips the question). About 88 MB, 2210 files. It also carries a private picture guide with real screenshots (`data/private/guide/GUIDE.pdf`; the import tells you where it is).

| In the kit | Not in the kit |
|---|---|
| The bundle's name clean-up and decision files | The museum photographs and the museum archive zip (sent separately, unchanged) |
| `manifest.csv` and the other step outputs in `data/private/` (duplicates, aliases, people table, links, face suggestions, groups set) | Face model weights (about 280 MB, downloaded only if detection is re-run) |
| `embeddings.npy` and `embeddings_index.csv` (face numbers) and one face-box file per photo in `var/outputs/detections/` | Any database, reviewers' answers, user accounts, `var/review_data`, `.env` files |
| With `--with-package`: the finished review package (package id `e53d3c35be32`) | |

It holds **derived museum data**: names, collection file names, face boxes, face numbers (biometric) and, with the package, thumbnails and face
crops of museum photographs. It is PRIVATE and the MANIFEST and the export text say so.

Conditions before you hand it over:
- Get the museum's or the instructor's permission first (it holds data derived from the museum's photographs and the people in them).
- Only named teammates, and only on a Northeastern drive or in person. Never GitHub, never a public or "anyone with the link" share, never an AI chat.
- Send the sha256 of the zip in a separate message. The museum originals zip goes separately and is unchanged.

Receiver: `just full path/to/starter-kit-....zip` (or `import_private_bundle.py <kit>` then `run_pipeline.py`). The import has the same safety as
before (hashes, safe paths, no overwrite without `--force`, old files moved aside). The pipeline then skips every step whose output the kit holds.
With a kit that includes the package, no photos and no model are needed for the whole run; without `--with-package`, `pilot_pages` and `package`
still need the museum photos.

## How a teammate gets the photographs

Not from us. They ask the museum or the course project owner for the archive "Brick Store Museum--Experiential Project Fall _26.zip"
(835 MB, sha256 `48400894539088b2dfa55cdb22f697e9f80a1aa189bf73979167354fe9fe5b84`), check the hash, and unpack it into the repository root
(docs/SETUP.md). Without the photos a teammate can still run the demo and read the code and the bundle's text. A starter kit with the package makes the whole pipeline run without photos; otherwise the package cannot be rebuilt.

## Handing the project to someone else

1. Give them the repository link (code and docs only).
2. Send the photo archive request path: who at the museum or the course to ask, and the hash above.
3. Make a bundle (`--with-package` only if they may see the collection) and send it privately with its sha256 in a second message.
4. If the review database holds people's answers, export them from the Admin page (CSV) or with `python -m review_server export` and send that
   the same private way. Answers are not in the bundle.
5. Point them at docs/SETUP.md and docs/HANDOFF.md (dated log of decisions). Remove your own access from shared drives afterwards, and rotate
   `REVIEW_SECRET_KEY` and reviewer passwords on any shared server.

## Rules that never change

Photos stay on the machine (no cloud OCR, no uploads of images). AI labels are proposals, not ground truth. Blind images stay blind. No claim of identity
accuracy is made anywhere in the project.
