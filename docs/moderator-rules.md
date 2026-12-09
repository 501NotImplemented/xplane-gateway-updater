# What Scenery Gateway moderators decline for

Source: moderator comments by Julian Lockwood (the Gateway's main moderator) on the public
airport pages of [gateway.x-plane.com](https://gateway.x-plane.com), collected in December 2026.

Sample: 401 airports (the 500 airports with the most submissions, plus a random set of
airports with 2–10 submissions; collection stopped at 401). 6,005 moderator comments
(2014–2026). After removing boilerplate ("Approved by moderator", "Accepted, not yet
evaluated", "Artist has submitted a newer version", checkout locks, test/WIP uploads),
**2,082 comments name a concrete problem**. One comment can name several problems.

| # | Problem (moderator's wording, paraphrased) | Comments | Local check |
| --: | --- | --: | --- |
| 1 | Forest incursions; forest polygons where there is no forest | 249 | `forest-on-pavement` + manual `forest-only-forest` |
| 2 | Taxiway/runway join issues; taxiways overlapping runways | 181 | `taxiway-runway-overlap` + manual `taxiway-exits` |
| 3 | Ground-truck parking too far from / on the ground-route network, inside façades | 174 | `truck-parking`, `ground-routes-no-parking` |
| 4 | Assets or pavement outside the airport boundary | 160 | `assets-outside-boundary` |
| 5 | Roads built from draped polygons (use road network or `dark_5m.lin`) | 116 | manual `draped-roads` |
| 6 | Ramp starts overlapping, or intruding on objects/façades | 92 | `ramp-overlap`, `ramp-incursion-objects` |
| 7 | Autogen incursions (seen in the simulator) | 89 | manual `autogen-forest-incursion` |
| 8 | ATC network joined to / overlapping ramp starts; micro-management | 87 | `network-through-ramp` + manual |
| 9 | Ramp start not serviced by a nearby taxi route | 79 | `ramp-not-serviced` |
| 10 | Objects, signs or lights on a runway | 78 | `objects-on-runway`, `signs-lights-on-runway` |
| 11 | Road network without road exclusions | 71 | `road-exclusions` |
| 12 | WED validation errors (short route segments, CIFP runways, names) | 71 | `short-taxi-segments`, `hot-zone-missing`; WED itself |
| 13 | Boundary does not trace the airport; multiple boundaries | 63 | `multiple-boundaries` + manual |
| 14 | Taxiway polygons used for non-aircraft areas | 62 | manual `non-movement-pavement` |
| 15 | `lib/g10/terrain10` and other old/deprecated assets | 55 | `terrain10`, library check |
| 16 | Not derived from the recommended submission | 39 | `derive-recommended` |
| 17 | Taxiway texture heading not set | 33 | `texture-heading` |
| 18 | Unnecessary exclusion zones | 31 | `exclusions-unneeded` (each zone vs. the default tile), `exclusions-excess` (count) |
| 19 | 3D assets / layout do not match ESRI imagery | 27 | manual `assets-match-imagery`; `objects-overlap` (aircraft/vehicles clipping each other) |
| 20 | Runway shoulders made from polygons | 26 | `runway-shoulder-polys` |
| 21 | More than 3 airlines per ramp start | 24 | `ramp-airlines` |
| 22 | Taxi-route topology: doubled nodes, crossings, broken network | 16 | `double-nodes`, `crossing-edges` |
| 23 | Large `lib/airport/ground/terrain` polygons | 15 | `large-terrain-polys` |
| 24 | Ramp operation type/airlines on misc, hangar or helipad starts | 10 | `ramp-ops-type` |
| 25 | Red (hot) routes away from the hold-short lines | 10 | `hot-zone-far` |

### Parked aircraft and vehicles: real footprints

A library object is placed by its reference point, which is not its middle: Laminar's static
aircraft are anchored at the nose gear (a DC-10 body reaches 48 m behind it, a fighter 13 m),
trucks near the front axle. Placing that point on the middle of an aircraft on the imagery
shifts the whole model backwards. `gwup overlay` therefore draws every object's real plan view
(yellow outline, from the Laminar .obj mesh; ground shadow planes left out; for paths with
several random variants, such as `fighter_a` = F-15EX or F/A-18E, the union of all of them).
`gwup place --center` takes the middle of the aircraft or vehicle on the sheet and computes the
reference point itself, and the `objects-overlap` rule (check `objects_overlap`) reports pairs of
aircraft, vehicles and ramp equipment whose outlines overlap by 3 m² or more.

### Default-scenery incursions (forests, autogen, roads)

Moderators look at a submission in X-Plane with no add-ons, so what counts is Laminar's
global scenery, not Global Forests, simHeaven or orthophotos. The `default_scenery` check
(rules `default-forest-on-pavement`, `default-forest-inside-boundary`,
`default-autogen-on-pavement`, `default-roads-on-pavement`) reads the default tile(s) straight
from `Global Scenery/X-Plane 12 Global Scenery/Earth nav data`, streamed through DSFTool (nothing
is stored on disk; a few seconds per check), so installed add-ons play no part. It rasterises the
airport at 2 m (boundary; pavement, runways, closed facades, objects), applies the
submission's exclusion zones and reports where default trees, houses or roads would still
appear, with coordinates (`default-autogen-inside-boundary` too).

Laminar cut its tiles along the airport boundaries known when the global scenery was built,
so findings appear where the boundary, pavement or buildings are newer than that cut. The
boundary itself removes nothing at runtime. How zones act:

- 'Objects' / 'Facades' (`_obj`, `_fac`) zones remove a whole autogen (`.ags`/`.agb`) or
  facade polygon when one of its vertices is inside the zone, and nothing otherwise. A zone
  over the middle of a large autogen block does nothing; one reaching a single vertex wipes
  the block, however far it extends. Laminar documents this for X-Plane 12 in the DSF spec
  ("DSF usage in X-Plane": a containment test, and one corner of an AGS removes the entire
  AGS); it was also checked in a vanilla X-Plane 12 at XUK0057 (2026-12-09).
- 'Forests' (`sim/exclude_for`) zones cut tree by tree (DSF spec, since X-Plane 9); 'Roads'
  (`_net`) zones are modelled as cutting by area (not tested in the sim yet).

Slivers within 6 m of the boundary line are ignored.

## How the checks work

`gwup check <ICAO>` runs the automatic rules (one file each in `rules/`, see
[rules/README.md](../rules/README.md) for adding one) together with the general
pre-check; findings carry the rule id, e.g. `[ramp-airlines]`. Rules marked *error* are
reasons moderators decline for and must be fixed; *warning* rules are heuristics to look at.
`gwup rules` lists every rule with the fix moderators ask for. Manual items are written as a
checklist into `REVIEW.md`.

The two WED rules (`short-taxi-segments`, `hot-zone-missing`) reproduce WED 2.7 behaviour:
route length is measured between ends/junctions (chains of curve nodes count as one
segment), and routes within about half the runway width + 30 m of the centreline need
departure and arrival zones for both runway ends.

## Moderator's recurring hints

- Look at the layout in WED with *View > Slippy Map > ESRI Imagery*; place WED in
  *Taxi+Flow* / *ATC+Taxi* mode to see ramp-start outlines and AI routes.
- Taxiway exits: [How to draw taxiway exits](https://forums.x-plane.org/index.php?/forums/topic/131437-how-to-draw-taxiway-exits/) (X-Plane.org forum; the link the
  moderator gives most often).
- Roads: [Road editing for the Scenery Gateway](https://forums.x-plane.org/index.php?/forums/topic/284910-road-editing-for-the-scenery-gateway/): road network with matching road
  exclusions; minor roads inside the boundary as `lib/airport/ground/roads` lines (e.g. `dark_5m.lin`).
- Boundary: [How to draw airport boundaries](https://forums.x-plane.org/index.php?/forums/topic/132025-how-to-draw-airport-boundaries/) and the
  [WED manual, Creating airport boundaries](https://developer.x-plane.com/manuals/wed/#creatingairportboundaries).
- ATC network: [ATC taxi route authoring](https://developer.x-plane.com/?article=atc-taxi-route-authoring) and
  [How to draw ATC taxi and ground vehicle networks](https://forums.x-plane.org/index.php?/forums/topic/134591-howto-draw-atc-taxi-and-ground-vehicle-networks/).
- Laminar's articles [Building better Gateway airports](https://developer.x-plane.com/article/building-better-gateway-airports/) (including "Don't connect ramp
  starts") and [Tips for getting your airport approved on the Gateway](https://developer.x-plane.com/?article=tips-for-getting-your-airport-approved-on-the-gateway).
- Terminals: [Terminal Kit](https://developer.x-plane.com/?article=terminal-kit).
- Drawing quality (snapped nodes, bezier handles): the moderator's
  [video on drawing taxiways and draped polygons](https://www.youtube.com/watch?v=ARCCwARJAuk&list=PLGRsg_6rB1D4vm0UHvHm6J-rvIyUBGN_K&index=20).
