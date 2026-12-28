# TrainTrack — Custom Indian Railway GIS Atlas Architecture

## 1. Mapping Engine

TrainTrack uses **MapLibre GL JS (`maplibre-gl`)** for WebGL-accelerated vector rendering, progressive zoom-dependent styling, collision-managed cartographic typography, and GPU-rendered GeoJSON layers. Leaflet and `react-leaflet` were removed so only a single mapping engine is loaded.

## 2. Base Map & Vector Tile Sources

- **Base Vector Tiles:** **OpenFreeMap (`https://tiles.openfreemap.org/planet`)**, zero-API-key OpenStreetMap-derived vector tiles (`ODbL 1.0`).
- **Custom Dark Cartographic Style (`createAtlasStyle`):**
  - Background `#0f111a`, water `#090c14`, muted blue-grey state (`admin_level=4`) and district (`admin_level=5,6`) boundaries, subtle dark road network (`z7+`), and progressive city/town/village/state labels.
- **Self-Hosting Note:** For air-gapped or high-traffic production deployments, `openfreemap` can be swapped to a self-hosted PMTiles / TileServer GL endpoint in [atlasStyle.js](../frontend/src/utils/atlasStyle.js) without changing any UI components.

## 3. Railway Network, Stations & Infrastructure Layers

- **Railway Corridors & Physical Tracks:** Rendered from OpenStreetMap `transportation` (`class = "rail"`), using overview corridors at `z4–z8` and zoom-scaled physical track widths at `z7–z16+`.
- **Railway Yards & Sidings:** Rendered at `z12+` from OSM `service IN ('yard', 'siding', 'spur')`.
- **Railway Stations & Junctions:** Streamed from PostgreSQL via `GET /api/v1/stations/bounds` (`390` of `408` existing stations have DataMeet `CC-BY-4.0` coordinates) into a single MapLibre GeoJSON source with collision-free labels (`z7.5+`) and clickable station popups.
- **Platform Infrastructure:** Marked **Unavailable** in the layer panel until verified platform polygon geometries are imported (no fabricated platforms).
- **Selected Train & Route Overlay:** Isolated in `selected-train-route` GeoJSON source + single `maplibregl.Marker`, cleared immediately on train switch, details close, or browser reload.
