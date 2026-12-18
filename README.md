# XPlaneGatewayUpdater (`gwup`) + Claude skill

Updates an outdated [X-Plane Scenery Gateway](https://gateway.x-plane.com) airport from
satellite imagery, using Laminar Research library assets only, with a mandatory changelog,
mandatory WED validation, a local check of the rules moderators most often enforce,
user review/approval, and an upload done through WED's own uploader.

The repository has two parts:

| Part | Path | What it is |
| --- | --- | --- |
| `gwup` | `gwup/` | Python command-line tool (Python 3.11+, see `requirements.txt`) |
| Claude skill | `skill/xplane-gateway-update/SKILL.md` | The step-by-step workflow Claude follows when it uses `gwup` |

## Setup

```powershell
git clone <this repo> xplane-gateway-updater
cd xplane-gateway-updater
python -m pip install -r requirements.txt
python -m gwup config          # shows what was detected
python -m gwup config --init   # writes gwup.toml (git-ignored) for paths that were not found
```

Paths are resolved in this order: `GWUP_*` environment variables, then `gwup.toml` in the
repository root (or `$GWUP_CONFIG`, or `<user config dir>/gwup/config.toml`), then
auto-detection (X-Plane from the installer's `x-plane_install_12.txt`; WED and DSFTool from
`PATH` or X-Plane's `Utilities` folder). No machine-specific path is stored in the repository.

| Key in `gwup.toml` | Environment variable | Default |
| --- | --- | --- |
| `xplane_root` | `GWUP_XPLANE_ROOT` | auto-detected |
| `wed_exe` | `GWUP_WED_EXE` | `PATH` / `<X-Plane>/Utilities/**/WED.exe` |
| `dsftool_exe` | `GWUP_DSFTOOL_EXE` | `PATH` / `<X-Plane>/Utilities/**/DSFTool.exe` |
| `airports_dir` | `GWUP_AIRPORTS_DIR` | `<repo>/airports` (git-ignored) |
| `cache_dir` | `GWUP_CACHE_DIR` | `<repo>/.cache` (git-ignored) |

### Tested with

The whole pipeline (fetch, checks, WED import and validation, upload) was used with this
toolset in December 2026; UKKE, UKKM and the XUK0003 resubmission were uploaded to the Gateway with it.

| Tool | Version |
| --- | --- |
| X-Plane | 12.4.4-r2 (build 124419, Steam, Windows 64-bit, Vulkan) with its X-Plane 12 Global Scenery |
| WorldEditor (WED) | 2.7.2-r1 (export target "Airport Scenery Gateway") |
| DSFTool | 2.4.0-b1, X-Plane Scenery Tools release 24-5 (`--dsf2text`, also streaming to stdout) |
| Python | 3.14.7, with Pillow 12.1.1 and requests 2.32.5 |
| OS | Windows 11 (build 26300) |

Other versions probably work, but WED's import/validation behaviour and the DSF text
format are the parts most likely to change between releases.

### Installing the skill for Claude Code

Set `GWUP_HOME` to the clone, then link the skill folder into your skills directory, so the
skill and the tool stay in step:

```powershell
[Environment]::SetEnvironmentVariable('GWUP_HOME', (Get-Location).Path, 'User')
New-Item -ItemType Junction -Path "$HOME\.claude\skills\xplane-gateway-update" -Target "$PWD\skill\xplane-gateway-update"
```

(macOS/Linux: `export GWUP_HOME=...` in your shell profile and
`ln -s "$PWD/skill/xplane-gateway-update" ~/.claude/skills/`.)

## Commands

Commands take the airport ID used on the Gateway. Usually it is the ICAO code (`UKLL`), but
many airports have none: then it is the local code (`E46`) or X-Plane's own ID (`XK008Q`,
`AE-0003`), and the ICAO-only checks (e.g. the 1302 `icao_code` warning) are skipped.
An airport that is listed but has no scenery yet ("Awaiting Scenery") is started with `gwup new`.

```powershell
python -m gwup --help
```

| Step | Command |
| --- | --- |
| Download recommended version | `gwup fetch UKLL` |
| Seed a new airport (not on the Gateway yet) | `gwup new CYAC` or `gwup new XXXX --lat 50.41 --lon 30.44 --name "..."` |
| Summary | `gwup info UKLL -v` |
| Satellite sheets + overlay | `gwup imagery UKLL --set apron --zoom 18 --bbox s,w,n,e --overlay original work` (at ≤ 0.8 m/px every object is drawn with its real model outline, yellow) |
| Pixels → coordinates | `gwup px2ll UKLL --set apron --sheet r0c0 --points "x,y x,y" --fmt apt --closed` |
| Place / move DSF objects | `gwup place UKLL --set apron --sheet r0c0 --asset lib/... --points "x,y,hdg" [--center]` (`--center`: the points are the middle of the aircraft/vehicle on the imagery; without it they are the model's reference point, which for static aircraft is the nose gear) |
| Laminar library search | `gwup lib "hangar gabled"` |
| Gateway pre-check (incl. moderator rules) | `gwup check UKLL` |
| Moderator rules list / ready-made checks / lint | `gwup rules`, `gwup rules --checks`, `gwup rules --lint` |
| Collect moderator comments, find uncovered ones | `gwup rules --collect`, `gwup rules --mine` |
| Changelog | `gwup changelog UKLL` |
| Import into WED via local gateway | `gwup wed-import UKLL` |
| Record WED validation | `gwup wed-validate UKLL` |
| Review page | `gwup review UKLL` |
| User approval | `gwup approve UKLL` |
| Prepare WED upload | `gwup upload-prep UKLL` |
| Standalone scenery pack (apt.dat + DSF compiled for its tile) | `gwup export-pack UKLL "<Custom Scenery>/UKLL pack" [--from work\|original\|uploaded\|<sceneryId>] [--force] [--wed]` (files already there are backed up, never deleted) |
| Gateway airports around an area, with boundaries | `gwup boundaries --bbox s,w,n,e [--point lat,lon] [--json out.json]` (recommended versions; for other tools that must keep out of Gateway airports) |

## Design notes

- **Upload** is never done by this tool. Laminar's API page says to upload with WED
  (direct `PUT /apiv1/scenery` use may lead to bans). `upload-prep` only checks the
  gates, copies the artist comments and opens WED.
- **WED import**: WED has no headless mode, but accepts `--gateway_api_url`. `wed-import`
  serves the edited `work/ICAO.dat` + `ICAO.txt` on a local read-only Gateway clone
  (uploads to it are refused) with a fresh synthetic scenery ID, so WED's normal
  *Import from Gateway* puts everything into the airport hierarchy. After saving,
  the airport's `scenery_id` in `earth.wed.xml` is replaced by the real parent ID.
- **Asset whitelist** is built from X-Plane's own `default scenery/*/library.txt`
  (PUBLIC, not PRIVATE/DEPRECATED), cached daily.
- **Moderator rules** are distilled from the reasons Gateway moderators give when they
  decline submissions; `gwup check` runs them locally. Each rule is a short text (or JSON) file
  in [`rules/`](rules/README.md) that anyone can add without code; it names one of the
  ready-made checks in `gwup/rules/checks.py` or, without a check, becomes a manual review item.

- **New airports**: `gwup new` seeds runways from X-Plane CIFP (the data WED validates
  against), name/city/width/surface/frequencies from OurAirports (public domain), Gateway-style
  country/region metadata voted from nearby Gateway airports, and a placeholder boundary that
  `check` rejects until it is traced. It warns when a Gateway airport with another ID lies
  within 3 km (likely a duplicate). The WED import then has no parent (`scenery_id` -1).
- **Approval** is bound to a hash of `work/` and `earth.wed.xml`; any later edit voids it.
- Imagery: ESRI World Imagery tiles (as offered in WED), cached locally, used only as a
  tracing reference and never packaged.
- `airports/` (downloads, imagery, WED projects) is working data and is never committed.

## Where the rules come from

The rules are not invented: they are taken from what Gateway moderators (mostly Julian
Lockwood, the Gateway's main moderator) actually write when they decline or comment on a
submission.

1. **Collect.** Every airport page on [gateway.x-plane.com](https://gateway.x-plane.com)
   publicly shows the moderator's comment for each submission. `gwup rules --collect` reads
   those pages (airports with the most submissions first, one page per second, resumable) and
   keeps only moderator comments, with the airport, submission, date and status.
2. **Clean.** Status boilerplate ("Approved by moderator", "Accepted, not yet evaluated",
   "Artist has submitted a newer version", "Photo on Gateway"...) is stripped; what remains
   names a concrete problem. The moderator uses recurring template sentences ("Road networks
   must have corresponding road exclusions", "One or more ramp starts is not serviced by a
   nearby taxi route"), which makes the problems easy to group.
3. **Turn into rules.** Each recurring problem becomes a file in `rules/`. Its title is the
   moderator's own wording, `Fix:` is what the moderator asks for, and `keywords:` lists the
   phrases he uses for it. Where the problem can be measured in the apt.dat/DSF (e.g. too many
   airlines on a ramp start, forests on pavement, roads without exclusions), the rule names an
   automatic check; problems that need eyes on imagery or the simulator (boundary tracing,
   autogen incursions) stay manual review items. Severity follows the moderator: `error` for
   what he declines for, `warning` for what he approves with a remark.
4. **Measure coverage.** `gwup rules --mine` matches every collected comment against the
   rules' keywords: how many comments each rule covers, and the frequent phrases no rule
   covers yet. Those uncovered phrases are the candidates for the next rules, so the set
   grows as moderators write new kinds of comments.

The current numbers (sample size, comments per problem) are in
[docs/moderator-rules.md](docs/moderator-rules.md). Collected comments stay in the local cache
and are not committed.
