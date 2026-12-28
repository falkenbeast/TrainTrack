# TrainTrack — Indian Railway Network Coverage Report

**Generated:** 2026-12-23  
**Database:** PostgreSQL 16 + PostGIS 3.4 (`traintrack`, Alembic revision `6b1f30c5b4d3`)

---

## 1. Data Sources & Licensing

| Dataset | Source | License & Attribution | Coverage & Limitations |
| :--- | :--- | :--- | :--- |
| **OpenStreetMap India Extract** (`india-latest.osm.pbf`, updated `2026-12-22`) | Geofabrik (`https://download.geofabrik.de/asia/india-latest.osm.pbf`) | **ODbL 1.0** (`© OpenStreetMap contributors`). Commercial use permitted with attribution and share-alike on derived databases. | Community-mapped physical railway tracks, stations, halts, yards, sidings, spurs, depots, and platforms. Mapping density varies by region; rural sidings, industrial spurs, and platforms are incomplete in some states. |
| **DataMeet Indian Railways Stations** (`datameet_stations.geojson`) | DataMeet (`https://github.com/datameet/railways`) | **CC0 / Public Domain** (with CC-BY-4.0 attribution preserved). Commercial use permitted. | 8,990 station entries; 293 lacked valid numeric coordinates and were safely rejected; 8,307 new stations added; 390 existing verified coordinates preserved without overwrite. |

---

## 2. Verified Infrastructure Summary

> **Integrity Note:** Track lengths below are computed directly from verified PostGIS `LineString` geometries (`ST_Length` / Haversine) of imported OSM `railway=*` ways. They are **not** inferred from approximate station-to-station distances. Double/multiple parallel tracks mapped as separate OSM ways are counted per track-way segment (hence total track-km exceeds Indian Railways' route-km).

### 2.1 Physical Railway Tracks (`railway_tracks`)

- **Total Track Segments:** `107,299`
- **Total Mapped Track Length:** `139,883.62 km`
- **Invalid Geometries Rejected:** `0`
- **Duplicate Feature IDs Skipped:** `0`

| Track Classification (`track_type`) | Segment Count | Total Length (km) | Notes |
| :--- | ---: | ---: | :--- |
| `mainline` (`usage=main`) | 44,930 | 99,271.06 | Primary broad/standard gauge mainlines |
| `rail` (unclassified `railway=rail`) | 6,437 | 5,208.42 | Mapped rail ways without `usage` tag |
| `branch` (`usage=branch`) | 4,785 | 6,557.80 | Secondary/branch lines |
| `siding` (`service=siding`) | 16,239 | 9,704.04 | Station loops and sidings |
| `yard` (`service=yard`) | 18,051 | 6,619.33 | Yard trackage |
| `spur` (`service=spur`) | 7,992 | 7,174.83 | Freight/industrial spurs |
| `crossover` (`service=crossover`) | 5,115 | 530.26 | Track crossovers |
| `subway` | 1,350 | 1,822.36 | Urban metro/underground rail |
| `industrial` | 1,145 | 1,294.34 | Industrial rail connections |
| `narrow_gauge` | 1,034 | 1,573.43 | Heritage/mountain narrow-gauge lines |
| `tram` | 172 | 73.91 | Urban tramways |
| `tourism` | 46 | 50.96 | Tourist/heritage rail |
| `military` | 1 | 2.80 | Military siding |
| `monorail` | 1 | 0.06 | Monorail segment |
| `light_rail` | 1 | 0.02 | Light rail segment |

### 2.2 Infrastructure Features (`railway_infrastructure_features`)

- **Total Features:** `17,475`
- **Linked to Master `stations` by `station_code`:** `8,091`

| Feature Type | Count | Notes |
| :--- | ---: | :--- |
| `station` | 9,445 | OSM `railway=station` nodes/polygons |
| `platform` | 6,744 | OSM `railway=platform` lines/polygons |
| `halt` | 1,244 | OSM `railway=halt` nodes |
| `yard` | 21 | OSM `railway=yard` area polygons (trackage is in `railway_tracks`) |
| `depot` | 19 | OSM `railway=depot` features |
| `junction` | 2 | Explicit OSM `railway=junction` tags |

### 2.3 Master Stations (`stations`) & Route Corridors (`routes`)

- **Total Master Stations:** `8,715`
  - **With Verified Coordinates:** `8,697`
  - **Without Coordinates (`NULL`):** `18` (preserved from NTES where no DataMeet match existed)
  - **Marked `is_junction=True`:** `1` (linked to explicit OSM `railway=junction`)
- **Routes (`routes`):** `3` stored routes, `0` with `route_geometry` (simplified station-to-station corridors are intentionally not fabricated as physical track geometry).

---

## 3. Station Coverage by State (`stations.state`)

States with populated `state` metadata in `stations` (note: ~5,000+ DataMeet entries omit `state` or have an empty string, and OSM ways rarely carry `addr:state` tags):

| State / Territory | Station Count |
| :--- | ---: |
| Uttar Pradesh | 523 |
| Rajasthan | 443 |
| Gujarat | 366 |
| Maharashtra | 346 |
| West Bengal | 332 |
| Madhya Pradesh | 312 |
| Karnataka | 298 |
| Tamil Nadu | 236 |
| Punjab | 211 |
| Andhra Pradesh | 202 |
| Assam | 188 |
| Bihar | 185 |
| Haryana | 124 |
| Kerala | 84 |
| Jharkhand | 64 |
| Orissa / Odisha | 66 |
| Chhattisgarh | 57 |
| Himachal Pradesh | 51 |
| Uttarakhand | 36 |
| Delhi NCT | 28 |
| Goa | 18 |
| Tripura | 16 |
| Jammu and Kashmir | 16 |
| Nagaland | 4 |
| Puducherry | 3 |
| Chandigarh | 2 |
| Mizoram | 1 |
| Bangladesh (border interchange) | 1 |

---

## 4. Infrastructure Distinction & Known Limitations

1. **Verified vs. Incomplete Infrastructure:** Major broad-gauge corridors, metro networks, and large station complexes are well-mapped in OSM, whereas rural halt platforms, small sidings, and depot polygons are sparsely mapped (`19` depots, `21` yard polygons vs. `18,051` yard track ways).
2. **Junction Tagging:** OpenStreetMap in India rarely uses `railway=junction` (`2` features); most railway junctions are tagged `railway=station` with `junction=yes` or `"Jn"` in the name.
3. **Network Topology:** Original OSM way geometries and node sequences are preserved without fabricating synthetic connections. Cross-way graph routing is not inferred from spatial proximity alone.
4. **Corridors vs. Tracks:** `routes.route_geometry` remains `NULL` (`0` routes) to avoid confusing simplified station-to-station chords with physical `railway_tracks` alignments.
