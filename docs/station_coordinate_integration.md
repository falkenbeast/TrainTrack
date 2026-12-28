# TrainTrack — Verified Indian Railway Station Coordinate Integration

## 1. Selected Dataset & Licence

- **Dataset:** DataMeet Indian Railways Stations (`stations.json`)
- **Source URL:** `https://raw.githubusercontent.com/datameet/railways/master/stations.json`
- **Local Copy:** [backend/data/datameet_stations.geojson](../backend/data/datameet_stations.geojson)
- **Licence:** **Creative Commons Attribution 4.0 International (`CC-BY-4.0`)**
- **Format:** GeoJSON `FeatureCollection` (`8,990` features with `Point` `[lon, lat]` and `properties.code`, `name`, `zone`, `state`).

## 2. Import Procedure

Stations are matched strictly by uppercase alphanumeric `station_code` using [station_geolocation_service.py](../backend/app/services/station_geolocation_service.py) and [scripts/import_stations.py](../scripts/import_stations.py), keeping `latitude`, `longitude`, and PostGIS `location` (`Geography(POINT, 4326)`) synchronized:

```powershell
# 1. Dry-run validation
.\backend\venv\Scripts\python.exe .\scripts\import_stations.py --file .\backend\data\datameet_stations.geojson --source "DataMeet Railways (CC-BY-4.0)" --dry-run

# 2. Import verified coordinates for existing TrainTrack stations
.\backend\venv\Scripts\python.exe .\scripts\import_stations.py --file .\backend\data\datameet_stations.geojson --source "DataMeet Railways (CC-BY-4.0)"
```

## 3. Initial Import Statistics & Coverage

- **Existing TrainTrack stations:** `408`
- **Matched & imported coordinates:** `390` (`95.6%` coverage)
- **Unmatched stations (retained as `NULL`):** `18` (primarily minor block huts/halts not present in DataMeet or with null geometry in DataMeet)
- **Dataset rows processed:** `8,990`
- **Additional dataset stations skipped (`create_if_missing=False`):** `8,307`
- **Invalid source entries (null coordinates in DataMeet):** `293` (safely rejected)
- **Conflicting / duplicate entries:** `0`
- **Coordinates outside India bounds (`[6.0..37.6, 68.0..97.5]`):** `0`

## 4. Known Limitations & Future Updates

- `18` existing stations remain without coordinates (`NULL`) until verified coordinates are supplied from another open dataset (e.g., OpenStreetMap `ODbL 1.0`).
- New stations discovered by NTES in the future will start with `NULL` coordinates until the importer is re-run (existing coordinates are preserved unless `--overwrite` is passed).
