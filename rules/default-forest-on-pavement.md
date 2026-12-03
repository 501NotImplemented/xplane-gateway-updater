# Tree incursions: default forest on pavement, runway, buildings or objects

severity: error
check: default_scenery
what: forest_on_built
min_m2: 50
exclusion: Forests
keywords: tree incursion | trees are appearing on | trees appearing on | forest incursion

Fix: Add an exclusion zone for 'Forests' over the spot. The check reads X-Plane's own global scenery tile (not Global Forests, simHeaven or other add-ons), which is what the moderator sees.

The default tiles were cut along the airport boundaries known when Laminar built the global scenery. Where pavement, buildings or the boundary are newer, default trees grow on them unless excluded.
