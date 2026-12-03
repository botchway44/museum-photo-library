# Name alias detection (task A8)

Aggregate numbers only; the pair-level data is in data/private/ (person_alias_candidates.csv, person_aliases_auto.csv, person_alias_suggestions.csv). No LLM, no network. See docs/reference/ALIASES.md.

## Inputs

- 205 person keys of kind "single" in people_leads (from filenames), 197 of them have at least one gallery face (252 gallery faces; faces on single-face photographs only).
- Face evidence uses var/outputs/embeddings.npy, excluding pairs in the same image, the same same-photograph group, near-duplicate or source group.
- Thresholds: support >= 0.50, very strong >= 0.65, contradict < 0.25 with >= 2 face pairs; a single face pair below 0.25 is "weak_low" and keeps nickname/middle-name matches out of the auto tier.

## Pairs per tier (53 evaluated pairs)

| tier | pairs | note |
|---|---|---|
| auto | 22 | 21 person keys merged (one person has three spellings) |
| review | 13 | |
| reject | 18 | 13 are a wife-form vs a man (Mrs + husband's name vs the husband), 4 are faces clearly differing, 1 is a different surname |

Pairs without any name relation are not listed (205 keys give about 21,000 pairs). Different-surname pairs are listed only if the first names match and the faces are similar.

Face state of the 22 auto pairs: support 7, very strong 5, weak (max 0.25-0.50) 3, one lone low pair 1, no face data 6. Ten of the auto pairs therefore rest on names with weak or no face evidence; they are exactly the ones the team should confirm first.

## Earlier reviewer-suggested pairs (16 rows in person_alias_suggestions.csv before this task)

| earlier source | rows | auto | review | reject |
|---|---|---|---|---|
| independent L1 review | 13 | 13 | 0 | 0 |
| embedding + shared name token | 3 | 2 | 0 | 1 |
| total | 16 | 15 | 0 | 1 |

The one reject is two women with the same first name and different surnames whose faces are similar (cosine 0.67); there is no married-name pattern in the names, so the rule rejects it. Its row stays in the suggestions file, so the reviewers will still be asked.

## Examples of contradictions (anonymised)

- Nickname pair, 2 gallery faces on each side, highest cross-photograph cosine 0.24 (mean 0.22): rejected.
- Same name plus "Jr", 2 faces each side, highest cosine 0.04: rejected.
- Same name except a middle name, 2 faces each side, highest cosine 0.12: rejected.
- Nickname plus omitted middle name, 2 faces each side, highest cosine 0.18: rejected.

## Hand check (I looked at the face crops myself)

Auto: there are only 22 auto pairs, so I checked all 22 instead of 30 random ones.
- 15 clearly the same face in both photographs.
- 4 plausible (same person at different ages or lighting, nothing contradicts).
- 3 I cannot judge (a boy versus an adult, or very different photographs); weak or no face evidence.
- 0 clearly wrong.

Reject: 18 pairs exist; I checked all 18 (15 were requested).
- 15 clearly right (a woman versus a man, or clearly different faces).
- 3 I cannot judge: one pair of women with the same first name and different surnames whose faces look alike (possibly wrongly rejected, see above), one nickname pair where faces differ by 0.24 (different ages or different people), one older man versus a boy/young man.
- 0 clearly wrong.

This is a visual check by one person on small crops, not ground truth.

## Doubtful auto pairs

- Three pairs with "weak" faces (0.36-0.48) and only a name variant: middle name omitted, an initial and a short form.
- One Jr/2nd pair whose only face pair has cosine 0.12 (young man versus older man).
- A wife-form ("Mrs <husband>") matched with a woman of the same surname on supporting faces only (cosine 0.63, two pairs).
- The nickname pair with child photographs (support 0.58 over three pairs): children's faces change quickly.

## Effect on the linking evaluation (from docs/results/poc_linking_report.md)

| | before (no auto aliases) | after (auto aliases) |
|---|---|---|
| gallery | 252 faces / 197 people | 252 faces / 176 people |
| independent people with queries | 27 | 38 |
| queries | 72 | 99 |
| top-1 | 57/72 = 0.792 | 89/99 = 0.899 |
| top-5 | 68/72 = 0.944 | 94/99 = 0.949 |
| validation / test people | 15 / 12 | 20 / 18 |
| same-photograph pairs / groups | 259 / 158 | 259 / 158 |

The gain is not an accuracy improvement: the detector uses face similarity as evidence, so the merged people already look alike. The "before" column here shares the current suggestions file, so its split differs slightly from the original report (original split: 32/39 validation and 25/33 test queries); the run with --no-aliases-auto on the original files reproduces the old report exactly (checked by file comparison).

## Not verified / limits

- No reviewer has confirmed any auto pair. All are provisional.
- build_links was not covered by a unit test on synthetic data (it needs detections and landmark files); it was verified by byte comparison of the outputs on the real data. detect_aliases, normalize_leads, resolve_aliases and the detector are unit tested.
- A "Same name?" answer is not yet written back into person_aliases_confirmed.csv / person_aliases_rejected.csv by any script; the files are read when present.
