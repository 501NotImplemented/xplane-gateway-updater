# Gateway moderator rules

Every file in this folder is one rule that `gwup check` applies to an airport before it is
submitted to the [X-Plane Scenery Gateway](https://gateway.x-plane.com). You do not need to
write code to add or change a rule: a rule is a short text file.

## The simplest rule: a checklist item

Create a file such as `rules/no-fake-towers.md`:

```markdown
# Control tower objects used where no control tower exists

Fix: Place control tower objects only where a tower stands on imagery.
```

That is all. A rule without a `check:` line is a **manual** item: it is printed by
`gwup rules` and added to the review checklist (`REVIEW.md`) that the artist ticks off before
uploading. The file name (without `.md`) is the rule id.

## A rule that is checked automatically

Add a few `key: value` lines under the title. `check:` names one of the ready-made checks
(list them with `gwup rules --checks`); the other lines set that check's settings:

```markdown
# lib/g10/terrain10 assets have been replaced by better options in lib/airport/ground/

severity: error
check: asset_forbidden
assets: lib/g10/terrain10/*
instead: lib/airport/ground/terrain/...
keywords: terrain10 | terrain# assets have been replaced

Fix: Use assets from lib/airport/ground/ (or delete them if the XP12 mesh no longer needs them).
```

| Line | Meaning |
| --- | --- |
| `# ...` (first line) | The rule's title: the moderator's own wording works best. |
| `severity:` | `error` (moderators decline for it), `warning` (look and decide), `manual` (a person checks it), `off` (switched off). |
| `check:` | Which ready-made check to run. Leave it out for a manual rule. |
| settings | Depend on the check, e.g. `max: 3`, `assets: lib/g10/terrain10/*`, `min_m: 20`. Every setting has a default. |
| `keywords:` | Phrases from moderator comments that mean this rule, separated by `|`. Numbers are written as `#`. They are used to measure which comments the rules cover (`gwup rules --mine`). |
| `Fix:` | What the artist should do instead. |
| `More:` | A link to a guide (optional). |
| `id:` | Only if the id should differ from the file name. |

Anything else in the file (examples, explanations) is kept as the rule's description.

### Checks that need no programming knowledge

| Check | What it finds | Settings |
| --- | --- | --- |
| `asset_forbidden` | Library assets that must not be used | `assets` (paths, `*` allowed), `instead` |
| `asset_count_max` | Too many placements of some assets | `assets`, `max` |
| `polygon_area_max` | Polygons larger than allowed | `assets`, `max_ha` |
| `feature_count` | Too few / too many runways, ramp starts, boundaries, windsocks, routes... | `what`, `min`, `max`, `only_if` |

Examples:

```markdown
# Airport has no ramp starts

severity: warning
check: feature_count
what: ramp_starts
min: 1
```

```markdown
# Too many grunge objects

severity: warning
check: asset_count_max
assets: *grunge*
max: 40
```

The other checks (forests on pavement, ramp starts far from taxi routes, short taxi-route
segments, ...) are geometric; `gwup rules --checks` shows their settings.

## JSON instead of text

A `.json` file may hold one rule or a list of rules with the same keys:

```json
{"rules": [
  {"id": "no-ramp-starts", "title": "Airport has no ramp starts", "severity": "warning",
   "check": "feature_count", "what": "ramp_starts", "min": 1,
   "fix": "Add at least one ramp start where aircraft park on imagery."}
]}
```

## Your own rule folder

Rules can also live outside this repository: put the folder(s) in the environment variable
`GWUP_RULES_DIRS` (separated by `;` on Windows, `:` elsewhere). A file there with the same id
as a built-in rule replaces it, so `severity: off` switches a built-in rule off.

## Checking your rules

```
gwup rules --lint      # every file parses, the check exists, settings are known
gwup rules             # all rules with their fix and check
gwup rules --checks    # the ready-made checks and their settings
```

## Finding new rules in moderator comments

```
gwup rules --collect             # read moderator comments from Gateway airport pages (slow, polite)
gwup rules --mine                # which comments each rule covers + frequent phrases no rule covers
gwup rules --mine --since 2025-01-01
```

The "not covered" part of the report lists the moderator's recurring phrases that no rule's
`keywords:` match yet: each is a candidate for a new rule (or a new keyword of an existing one).

## A new kind of automatic check

If none of the ready-made checks fits, a developer adds a function to
`gwup/rules/checks.py` (see the comment at the top of that file); the rule file then names it.
Until then, add the rule as a manual item so it is not forgotten.
