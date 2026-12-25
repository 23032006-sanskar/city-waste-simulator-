# City Import

A city profile is a folder or bundle that replaces the built-in Bhubaneswar
demo world. Imported cities use the same simulator engines, commands, faults
and API.

## Bundle shape

A JSON bundle (or folder with `profile.yaml` + data files):

```json
{
  "profile": {
    "id": "my_city",
    "name": "My City",
    "version": "1.0.0",
    "crs": "EPSG:4326",
    "snap_threshold_km": 0.25,
    "tick_length_minutes": 5
  },
  "nodes": [
    {"node_id": "H1", "name": "Hospital", "location_type": "HOSPITAL", "lat": 20.30, "lng": 85.82}
  ],
  "roads": [
    {"road_id": "R1", "start_node": "H1", "end_node": "D1", "distance_km": 1.2,
     "road_type": "ARTERIAL", "lane_count": 2, "speed_limit_kmph": 30,
     "normal_travel_time_min": 4.0}
  ],
  "bins": [
    {"bin_id": "B1", "node_id": "H1", "capacity_kg": 100, "location_type": "HOSPITAL",
     "iot_available": true, "waste_type": "MIXED", "access_status": "ACCESSIBLE"}
  ],
  "trucks": [
    {"truck_id": "T1", "capacity_kg": 500, "vehicle_type": "COMPACTOR",
     "start_node": "D1", "speed_kmph": 25, "allowed_waste_types": ["MIXED", "ORGANIC"]}
  ],
  "depots": [
    {"node_id": "D1", "name": "Depot", "lat": 20.29, "lng": 85.80}
  ],
  "ground_truth": {
    "bins": [
      {"bin_id": "B1", "actual_fill_pct": 35.0, "actual_fill_kg": 35.0,
       "actual_sensor_condition": "NORMAL"}
    ]
  },
  "scenarios": []
}
```

Coordinates are WGS84 latitude/longitude (`EPSG:4326`). Other CRS values are
rejected with the error `UNSUPPORTED_CRS`; coordinates are not projected.

## Accepted formats

- **JSON** directly, or via `POST /api/v1/city-profiles/validate` and
  `/import` with `{"name": "...", "bundle": {...}}`.
- **YAML** (`profile.yaml` / `bundle.yaml`) with the same keys.
- **GeoJSON** layers: `nodes.geojson` (Points) and `roads.geojson`
  (`LineString` or `MultiLineString`). Put `node_id`, `name`, `location_type`
  in point properties and `road_id`, `start_node`, `end_node` plus road
  properties in line properties. Coordinates are GeoJSON order `[lng, lat]`.
  Optional `bins.geojson` (Points with `bin_id` and `node_id` or coordinates).
  Unsupported road geometry types (for example `Polygon` or `Point`) are
  rejected with a clear 422 validation error instead of being silently dropped.
- **CSV** files: `nodes.csv`, `roads.csv`, `bins.csv`, `trucks.csv`,
  `depots.csv`. An empty optional field is allowed.

The generated examples are in `city_profiles/bhubaneswar_demo/` and
`city_profiles/_template/`. Regenerate them with:

```bash
.venv314/Scripts/python.exe scripts/build_city_profiles.py
```

## Validation report

`POST /api/v1/city-profiles/validate` and `/import` return:

```json
{
  "valid": true,
  "errors": [],
  "warnings": [{"code": "GROUND_TRUTH_SYNTHETIC", "message": "..."}],
  "summary": {"nodes": 5, "roads": 6, "bins": 5, "trucks": 1, "depots": 1},
  "profile_id": "my_city"
}
```

Validation error codes include: `INVALID_PROFILE_ID`, `UNSUPPORTED_CRS`,
`MISSING_NODES`, `MISSING_NODE_ID`, `DUPLICATE_NODE_ID`, `INVALID_COORDINATES`,
`INVALID_LOCATION_TYPE`, `MISSING_ROAD_ID`, `DUPLICATE_ROAD_ID`,
`UNKNOWN_ROAD_NODE`, `INVALID_ROAD_VALUES`, `INVALID_ROAD_TYPE`,
`GEOMETRY_TOPOLOGY_MISMATCH`, `MISSING_DEPOT`, `UNKNOWN_DEPOT`,
`DEPOT_NOT_DEPOT_NODE`, `MISSING_BIN_ID`, `DUPLICATE_BIN_ID`,
`INVALID_CAPACITY`, `BIN_SNAP_OUT_OF_RANGE`, `UNKNOWN_BIN_NODE`,
`INVALID_WASTE_TYPE`, `INVALID_ACCESS_STATUS`, `INVALID_IOT_FLAG`,
`MISSING_TRUCK_ID`, `DUPLICATE_TRUCK_ID`, `INVALID_LOAD`,
`INVALID_TRUCK_VALUES`, `INVALID_VEHICLE_TYPE`, `INVALID_TRUCK_STATUS`,
`INVALID_ALLOWED_WASTE_TYPE`, `UNKNOWN_TRUCK_NODE`, `TRUCK_SNAP_OUT_OF_RANGE`,
`GROUND_TRUTH_MISSING_BIN`, `UNKNOWN_GROUND_TRUTH_BIN`,
`INVALID_GEOMETRY`, `INVALID_GROUND_TRUTH_VALUE`, `INVALID_SCENARIO`. A bundle
with errors is not saved (HTTP 422 with the report). Malformed types (for
example non-finite numbers, non-list scenarios, wrong geometry types) return a
422 parse error rather than a 500.

Warnings:

| Code | Meaning |
| --- | --- |
| `GROUND_TRUTH_SYNTHETIC` | No ground truth supplied. Deterministic synthetic hidden fill and sensor condition are generated from the profile ID. |
| `DISTANCE_FROM_GEOMETRY` | A road has no `distance_km`; it will be derived from its LineString/MultiLineString geometry length. |
| `DISTANCE_DERIVED` | A road has no `distance_km` or usable geometry; it will be derived from straight-line node coordinates. |
| `DISCONNECTED_ROAD_NETWORK` | Nodes or roads form more than one connected component. The profile is still valid, but routes cannot cross components. |
| `BIN_SNAPPED` | A bin without `node_id` will be attached to the nearest node within `snap_threshold_km`. |
| `NO_ROADS` | The profile has no roads. |
| `MISSING_SENSOR_ID` | A bin has `iot_available: true` but no `sensor_id`. |

## Bin snapping

A bin with `node_id` must name an existing node. A bin with `lat`/`lng` but
no node is snapped to the nearest node if it is within `snap_threshold_km`.
If no node is close enough, validation fails.

## Hidden ground truth

`ground_truth.bins[]` holds `actual_fill_pct`, `actual_fill_kg` and
`actual_sensor_condition`. It is used only inside the simulator. It never
appears in public routes, the v1 snapshot, the relay payload or dashboard
data. A profile imported without ground truth gets synthetic hidden values and
keeps `ground_truth_source: "synthetic_seed"` across reloads.

## Activation

- `GET /api/v1/city-profiles` lists `default`, `bhubaneswar-demo` and imported
  profiles.
- `POST /api/v1/city-profiles/{name}/activate` resets the world and switches to
  the profile world. `default` (or `legacy`) returns to the built-in world.
- Activation is refused with 409 while a run is active.
- An imported profile folder that fails validation is reported as invalid and
  cannot be activated (422 or 404 depending on the failure).
- The legacy faulty sensor IDs `B7` and `B14` apply only to the built-in
  world. Imported profiles use their own sensor conditions.

## Example (curl, Git Bash)

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/city-profiles/validate \
  -H "Content-Type: application/json" \
  --data @my_bundle.json

curl -s -X POST http://127.0.0.1:8000/api/v1/city-profiles/import \
  -H "Content-Type: application/json" \
  -d '{"name":"my_city","bundle":'"$(cat my_bundle.json)"'}'

curl -s -X POST http://127.0.0.1:8000/api/v1/city-profiles/my_city/activate
```

Imported profile folders are runtime data. Exclude them from a source ZIP
unless you want to share them.

## Limitations

- The dashboard has no upload form for city profiles; use the API.
- One depot is used by the command engine for return-to-depot checks.
- The profile UI map uses the active world coordinates but keeps the built-in
  scenario library.

## Road geometry, directions and lengths

- A road may include a GeoJSON-style geometry object: `{"type": "LineString", "coordinates": [[lng, lat], ...]}` or `{"type": "MultiLineString", "coordinates": [[[lng, lat], ...], ...]}`. Plain bundle lists also accept a coordinate list or geometry object.
- Every line needs at least two valid finite `[lng, lat]` points inside WGS84 bounds. The first point of the first line must match `start_node` (within `snap_threshold_km`); the last point of the last line must match `end_node`.
- MultiLineString components are preserved in order and all components contribute to the geometry length. Components are not silently truncated.
- If `distance_km` is supplied, it is kept. Imported profiles label it `distance_source: "explicit"`. The built-in demo profile labels its curated config distances `configured`. If distance is absent, geometry length is used first (`geometry_estimate`); without geometry, straight-line node distance is the documented fallback (`straight_line_estimate`, warning `DISTANCE_DERIVED`).
- `one_way: true` permits travel only from `start_node` to `end_node`. Commands that use the reverse direction return `WRONG_WAY`.
- `distance_source` and `geometry` are exposed on v1 snapshot roads. The built-in Bhubaneswar world uses curated approximate road distances, labelled `configured`; it does not claim surveyed road lengths.
- Duplicate node IDs, duplicate road IDs, unknown road/depot/bin/truck references and out-of-range values are validation errors.
