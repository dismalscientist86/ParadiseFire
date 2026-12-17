# ParadiseFire
 Repository for the research project studying the economic impacts of the fire in Paradise, California

## MIGRATE migration data (`Analysis/python/10_migrate_analysis.py`)

MIGRATE v1.0 (IPUMS NHGIS) gives estimated annual flows between 2010 census block groups.
File year *t* covers moves from *t-1* to *t*, so `migrate_2019.zip` spans the November 2018 fire.
Put each `migrate_YYYY.zip` from <https://www.nhgis.org/migrate> in `Analysis/data/migration/`; every year
present is processed. The zips are gitignored because **the terms of use do not allow redistribution**.

**How to read the estimates**

- *Destination shares* are the most usable output. The ranking of out-of-county destinations agrees closely with IRS
  county flows (Spearman 0.93), and 55% of Paradise movers stay in Butte County, versus 54% reported
  in the MIGRATE paper for the fire perimeter.
- *Levels understate displacement.* MIGRATE leaves 46% of Paradise residents in the same block group and shows
  about 4,400 arrivals. State estimates reported in 2019 put the town's population loss above 80%, and employed
  residents of these tracts in LODES RAC fell 53% from 2018 to 2019 and 76% by 2020.
- *Chico's gain is missed.* MIGRATE shows a small net outflow from Chico; state estimates show a gain of about 19,000.
  The likely reasons are that it is built from address histories, which lag actual moves, and that block-group
  populations are scaled to pooled 5-year ACS data. Both explanations are inferences, not documented by the authors.
- *Comparison year:* use 2017 (10% of Paradise residents left their block group, versus 54% in 2019). The 2018 file
  (14%) looks partly affected by the fire: Paradise-to-Chico moves rise from about 180 to 650, consistent with
  November-December 2018 moves being counted there.

Please cite both: Agostini, Young, Fitzpatrick, Garg & Pierson (2026), *Nature Communications* 17, 1265,
[doi:10.1038/s41467-025-68019-2](https://doi.org/10.1038/s41467-025-68019-2); and the same authors, *MIGRATE: Version 1.0*
[dataset], IPUMS NHGIS, [doi:10.18128/D052.V1](https://doi.org/10.18128/D052.V1).
