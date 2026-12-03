# Name aliases: same person, different spelling

Filenames spell the same person in different ways: Gracie and Grace Thompson, Lillie and Lillian Moody, "Capt Wm Symonds" and "William Symonds", "Mrs Edward Morton" and "Olive Morton". If we leave them as separate people, the computer treats one person as two strangers, and the "looks like" suggestions and tests get worse. This page explains how the project finds and handles these cases. It uses no AI service and no internet.

## What the detector looks at

`scripts/pipeline/detect_aliases.py` compares every pair of person names that came from filenames. For each pair it collects three kinds of evidence.

1. **Name evidence.** A built-in list of old nicknames and short forms (Gracie/Grace, Will/Willie/William, Nat/Nathaniel, Sue/Susan, Kate/Katherine, Lizzie/Eliza/Elizabeth, Chas/Charles, Wm/William, Geo/George and many more). Titles (Mr, Mrs, Capt, Dr, Aunt, Uncle) are ignored, so is a middle name that is missing or only an initial. Small spelling slips (Gilpatric/Gilpatrick) count as weak evidence.
2. **Surname rule.** The surname has to match. The only exception is the married-woman pattern, where a name itself shows both forms, for example "Olive Lord (Mrs Edward Morton)" and "Olive Morton". A "Mrs" name that carries a man's first name ("Mrs George Little") is a wife, so it is never matched with a man ("George Little").
3. **Face evidence.** The faces from the photographs of the two names are compared, but only between different photographs (copies of the same picture are excluded, otherwise every pair would look identical). We record the highest and average similarity and how many face pairs were compared. A highest similarity of 0.50 or more supports the merge; 0.65 or more is very strong; below 0.25 with at least two face pairs contradicts it.

## The three tiers

| tier | meaning | what happens |
|---|---|---|
| auto | strong name evidence and the faces do not contradict, or very strong faces with a plausible name relation, or the married-woman pattern with supporting faces | merged provisionally, and also asked in the review task "Same name?" |
| review | some name evidence, but the faces are weak, missing or one lone low pair, or the name evidence is weak (spelling slip, Jr vs Sr, one short name fitting two different longer names) | not merged, asked in the review task |
| reject | different surname, a title or sex clash (Mr vs Mrs), or faces clearly different | never merged |

"Auto" means provisional: it is the computer's best guess, nobody has confirmed it. Faces that look similar are part of the reason a pair is merged, so merged people will naturally look alike in the tests; this is not proof that the face matching got better.

## Who has the last word

When the files disagree, the order is, strongest first:

1. `person_aliases_rejected.csv` - pairs a reviewer said are NOT the same person. They are never merged, directly or through a chain, and the detector never proposes them again.
2. `person_aliases_confirmed.csv` - pairs a reviewer confirmed.
3. `person_aliases.csv` - the curator's own list. Only people edit it; no program writes to it.
4. `person_aliases_auto.csv` - the detector's provisional list.

All of these have the columns `alias_key,canonical_key,note`. The auto file has more columns (tier, name relation, face counts and similarities, status "provisional"). The review answers coming out of the "Same name?" task should be copied into the confirmed and rejected files (the two files are plain CSV; later builds read them).

## What changes in the data

- `data/private/people_leads.csv` gets two columns when something was merged: `merged_from` (the original spellings that were folded into the row) and `alias_status` (`auto`, `confirmed` or `manual`). Nothing is lost: the original spellings stay listed.
- `data/private/person_alias_candidates.csv` lists every pair the detector looked at, with its tier and evidence.
- `data/private/person_alias_suggestions.csv` contains all auto and review pairs so each one is asked in the "Same name?" task.

## Switching it off

Provisional merges are on by default. Add `--no-aliases-auto` to `scripts/pipeline/normalize_leads.py` and `scripts/pipeline/build_links.py` to ignore the auto file. The outputs are then identical to the ones produced before this feature existed (the people list, links, suggestions and split files are byte-for-byte the same; checked on the real data). Deleting `person_aliases_auto.csv` has the same effect.

## Order of the commands

```
.venv/bin/python scripts/pipeline/detect_aliases.py
.venv/bin/python scripts/pipeline/normalize_leads.py
.venv/bin/python scripts/pipeline/build_links.py
.venv/bin/python scripts/analysis/render_links.py
```

`detect_aliases.py` reads the raw names (before any merging), so running it again after a merge gives the same answer. It keeps the earlier reviewer-suggested rows in the suggestions file and replaces only its own.

## Limits

- The nickname list is hand-written and covers common English names of the 1800s and 1900s; a nickname that is not in it is only found if the spelling is close.
- A face comparison between a child photo and an adult photo of the same person can be low. One lone low pair does not block a very plain match (title or punctuation only), but it keeps nickname and middle-name matches out of the auto tier.
- Two relatives with the same name (father and son, "Jr") are a real risk. Names with Jr/2nd/Sr differences are never auto.
- Mistaken labels in the filenames can look like contradictions.
