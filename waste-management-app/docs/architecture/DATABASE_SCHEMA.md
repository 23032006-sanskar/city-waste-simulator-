# Database Schema

Database: PostgreSQL 16 with PostGIS 3.4.

## 1. Conventions

- Primary keys are `uuid` with `DEFAULT gen_random_uuid()` unless noted (append-only log tables use `bigserial`).
- Timestamps are `timestamptz`, stored in UTC, default `now()`.
- `created_at` and `updated_at` are NOT NULL on mutable tables; `updated_at` is set by SQLAlchemy `onupdate`.
- All enums are stored as `varchar` with named `CHECK` constraints (`CHECK (status IN (...))`). Reason: Alembic migrations and value additions stay simple with zero downtime.
- Every production row carries `municipality_id` where listed. The server sets it from the caller's scope.
- Money is not stored.
- Geometry uses `geography` (SRID 4326) so distance queries are in metres.
- `geoalchemy2` manages geometry columns in SQLAlchemy.
- Soft delete (`deleted_at`) is used only on `users`, `municipalities`, `bins`, and `vehicles`. Deletion of other rows is restricted by foreign keys or cascades where noted.
- `ON DELETE RESTRICT` is the default FK behavior unless stated.
- Partial unique indexes and exclusion constraints are used where noted.

Required extensions (created by first migration):

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS btree_gist;
```

## 2. Tables — identity

### 2.1 `users`

| Column | Type | Null | Default | Constraints / notes |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | yes | — | FK `municipalities(id)`; NULL for super admin and citizens without a home municipality |
| `email` | citext | no | — | UNIQUE; 3–254 chars |
| `password_hash` | text | yes | — | Argon2id; NULL for INVITED staff until invite accepted |
| `full_name` | varchar(120) | no | — | 2–120 chars |
| `phone` | varchar(20) | yes | — | 7–15 digits, optional `+` |
| `status` | varchar(20) | no | `'ACTIVE'` | CHECK IN (`INVITED`,`ACTIVE`,`SUSPENDED`,`DISABLED`) |
| `email_verified_at` | timestamptz | yes | — | |
| `last_login_at` | timestamptz | yes | — | |
| `created_at` | timestamptz | no | `now()` | |
| `updated_at` | timestamptz | no | `now()` | |
| `deleted_at` | timestamptz | yes | — | Soft delete; login blocked when set |

Indexes: unique `email`; `(municipality_id)`; `(status)`; GIN `pg_trgm` on `full_name` and `email`.

### 2.2 `roles`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `code` | varchar(30) | no | — | PK (`super_admin`, `municipal_admin`, `zone_supervisor`, `driver`, `collection_worker`, `citizen`) |
| `name` | varchar(60) | no | — | UNIQUE |
| `description` | text | no | `''` | |
| `is_system` | boolean | no | `true` | System roles cannot be deleted |

Seeded with six rows.

### 2.3 `permissions`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `code` | varchar(80) | no | — | PK, e.g. `routes.approve` |
| `module` | varchar(40) | no | — | Group for UI, e.g. `routes` |
| `description` | text | no | `''` | |

Seeded from [USER_ROLES_AND_PERMISSIONS.md](USER_ROLES_AND_PERMISSIONS.md).

### 2.4 `role_permissions`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `role_code` | varchar(30) | no | — | FK `roles(code)` ON DELETE CASCADE |
| `permission_code` | varchar(80) | no | — | FK `permissions(code)` ON DELETE CASCADE |

PK `(role_code, permission_code)`. Seeded from the permission matrix.

### 2.5 `user_roles`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `user_id` | uuid | no | — | FK `users(id)` ON DELETE CASCADE |
| `role_code` | varchar(30) | no | — | FK `roles(code)` |
| `municipality_id` | uuid | yes | — | FK `municipalities(id)`; required for operational roles |
| `zone_id` | uuid | yes | — | FK `zones(id)`; required for `zone_supervisor` |
| `created_by` | uuid | yes | — | FK `users(id)` |
| `created_at` | timestamptz | no | `now()` | |

Constraints: `UNIQUE NULLS NOT DISTINCT (user_id, role_code, municipality_id, zone_id)`. Indexes: `(municipality_id, role_code)`, `(zone_id)`. Service enforces the scope rules in the permissions doc.

### 2.6 `refresh_tokens`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `user_id` | uuid | no | — | FK `users(id)` ON DELETE CASCADE |
| `family_id` | uuid | no | — | Same value for a login session chain |
| `token_hash` | char(64) | no | — | SHA-256 of raw token, UNIQUE |
| `expires_at` | timestamptz | no | — | now + 7 days |
| `revoked_at` | timestamptz | yes | — | Set on rotation or logout |
| `replaced_by_id` | uuid | yes | — | FK `refresh_tokens(id)` |
| `ip_address` | inet | yes | — | |
| `user_agent` | varchar(300) | yes | — | |
| `created_at` | timestamptz | no | `now()` | |

Indexes: `(user_id)`, `(family_id)`, `(expires_at)`. Reuse of a revoked token revokes the whole family.

## 3. Tables — organization

### 3.1 `municipalities`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `name` | varchar(120) | no | — | |
| `code` | varchar(12) | no | — | UNIQUE, uppercase alphanumeric |
| `state` | varchar(80) | no | — | |
| `country` | varchar(80) | no | `'India'` | |
| `timezone` | varchar(64) | no | `'Asia/Kolkata'` | IANA timezone name |
| `boundary` | geography(MultiPolygon,4326) | yes | — | Municipality outline |
| `status` | varchar(20) | no | `'ACTIVE'` | CHECK IN (`ACTIVE`,`SUSPENDED`) |
| `settings` | jsonb | no | `'{}'` | Validated: `priority_weights`, `require_collection_photo`, `stale_observation_minutes`, `service_minutes`, `shift_max_hours`, `reoptimize_policy` (`ALWAYS_APPROVAL` default) |
| `is_demo` | boolean | no | `false` | Seed/demo flag shown as a banner |
| `created_at` | timestamptz | no | `now()` | |
| `updated_at` | timestamptz | no | `now()` | |
| `deleted_at` | timestamptz | yes | — | Soft delete only when no active data |

Indexes: unique `code`; GIST `boundary`; `(status)`.

### 3.2 `zones`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `name` | varchar(120) | no | — | |
| `code` | varchar(20) | no | — | |
| `boundary` | geography(MultiPolygon,4326) | yes | — | |
| `is_active` | boolean | no | `true` | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Constraints: UNIQUE `(municipality_id, code)`. Indexes: `(municipality_id)`, GIST `boundary`.

### 3.3 `wards`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | no | — | FK `zones(id)` ON DELETE RESTRICT |
| `name` | varchar(120) | no | — | |
| `code` | varchar(20) | no | — | |
| `boundary` | geography(MultiPolygon,4326) | yes | — | |
| `centroid` | geography(Point,4326) | yes | — | Derived from boundary or entered |
| `population` | integer | yes | — | CHECK ≥ 0 |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Constraints: UNIQUE `(municipality_id, code)`. Indexes: `(zone_id)`, `(municipality_id)`, GIST `boundary`.

### 3.4 `depots`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | yes | — | FK `zones(id)` |
| `name` | varchar(120) | no | — | |
| `address` | varchar(255) | yes | — | |
| `location` | geography(Point,4326) | no | — | |
| `status` | varchar(20) | no | `'OPEN'` | CHECK IN (`OPEN`,`CLOSED`) |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Constraints: UNIQUE `(municipality_id, name)`. Indexes: `(municipality_id)`, GIST `location`.

## 4. Tables — infrastructure

### 4.1 `bins`

| Column | Type | Null | Default | Constraints / notes |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `ward_id` | uuid | no | — | FK `wards(id)` ON DELETE RESTRICT; ward must be in same municipality (service + composite FK) |
| `code` | varchar(40) | no | — | Unique per municipality among non-deleted bins |
| `name` | varchar(120) | no | — | |
| `address` | varchar(255) | yes | — | |
| `location` | geography(Point,4326) | no | — | lat −90..90, lng −180..180 |
| `location_type` | varchar(40) | no | `'RESIDENTIAL'` | CHECK IN (`RESIDENTIAL`,`MARKET`,`HOSPITAL`,`BUS_STAND`,`RAILWAY`,`EDUCATIONAL`,`INDUSTRIAL`,`PARK`,`OTHER`) |
| `waste_type` | varchar(20) | no | `'MIXED'` | CHECK IN (`MIXED`,`ORGANIC`,`RECYCLABLE`,`PLASTIC`,`E_WASTE`,`CONSTRUCTION`,`HAZARDOUS`) |
| `capacity_kg` | numeric(10,2) | no | — | CHECK > 0 |
| `importance` | smallint | no | `3` | CHECK 1–5; 5 = critical (e.g. hospital) |
| `iot_available` | boolean | no | `false` | |
| `access_status` | varchar(20) | no | `'ACCESSIBLE'` | CHECK IN (`ACCESSIBLE`,`BLOCKED`,`TEMPORARILY_BLOCKED`) |
| `status` | varchar(20) | no | `'ACTIVE'` | CHECK IN (`ACTIVE`,`INACTIVE`,`MAINTENANCE`) |
| `created_by` | uuid | yes | — | FK `users(id)` |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |
| `deleted_at` | timestamptz | yes | — | Soft delete |

Indexes: partial UNIQUE `(municipality_id, code) WHERE deleted_at IS NULL`; `(ward_id)`; `(municipality_id, status)`; `(municipality_id, waste_type)`; GIST `location`; GIN trigram on `name`, `code`, `address`.
Same-municipality note: services validate `ward.municipality_id = bin.municipality_id`; schema also uses composite foreign keys where practical (see section 13).

### 4.2 `sensors`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `bin_id` | uuid | no | — | FK `bins(id)` ON DELETE RESTRICT, UNIQUE (one sensor per bin in v1) |
| `sensor_code` | varchar(64) | no | — | UNIQUE `(municipality_id, sensor_code)` |
| `status` | varchar(20) | no | `'ACTIVE'` | CHECK IN (`ACTIVE`,`FAULTY`,`OFFLINE`) |
| `installed_at` | timestamptz | yes | — | |
| `last_seen_at` | timestamptz | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(bin_id)` unique; `(municipality_id, status)`.

### 4.3 `road_nodes`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `node_code` | varchar(40) | no | — | Unique per municipality; used by routes and optimizer |
| `name` | varchar(120) | yes | — | |
| `location` | geography(Point,4326) | no | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Constraint: UNIQUE `(municipality_id, node_code)`. Index: `(municipality_id)`, GIST `location`.

### 4.4 `road_segments`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `road_code` | varchar(40) | no | — | Unique per municipality |
| `road_name` | varchar(120) | yes | — | |
| `start_node_id` | uuid | no | — | FK `road_nodes(id)` |
| `end_node_id` | uuid | no | — | FK `road_nodes(id)` |
| `distance_km` | numeric(10,2) | no | — | CHECK > 0 |
| `normal_travel_time_min` | numeric(10,2) | no | — | CHECK > 0 |
| `one_way` | boolean | no | `false` | |
| `is_closed` | boolean | no | `false` | Closed roads are removed from planning; incidents do not change this flag |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Constraints: UNIQUE `(municipality_id, road_code)`; `CHECK (start_node_id <> end_node_id)`. Indexes: `(municipality_id)`, `(start_node_id)`, `(end_node_id)`.
Service validates that both nodes belong to the same municipality as the segment. The road import endpoint replaces segments for a municipality in one transaction (nodes and segments from a JSON bundle) and is the production source for routing.

### 4.5 `bin_observations`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | bigserial | no | — | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `bin_id` | uuid | no | — | FK `bins(id)` ON DELETE RESTRICT |
| `sensor_id` | uuid | yes | — | FK `sensors(id)`; required when source = SENSOR |
| `source` | varchar(10) | no | — | CHECK IN (`SENSOR`,`WORKER`,`MANUAL`) |
| `reading_pct` | numeric(5,2) | no | — | CHECK 0–100 |
| `reading_kg` | numeric(10,2) | yes | — | CHECK ≥ 0 |
| `observed_at` | timestamptz | no | — | Not more than 5 min in the future |
| `received_at` | timestamptz | no | `now()` | |
| `recorded_by` | uuid | yes | — | FK `users(id)`; set for MANUAL/WORKER |
| `quality_flag` | varchar(12) | no | `'OK'` | CHECK IN (`OK`,`STALE`,`OUTLIER`,`SUSPECT`,`DUPLICATE`) |
| `note` | varchar(500) | yes | — | |

Indexes: UNIQUE `(bin_id, source, observed_at)`; `(bin_id, observed_at DESC)`; `(municipality_id, observed_at DESC)`; partial `(bin_id, observed_at DESC) WHERE quality_flag = 'OK'`.
Retention: observations are kept indefinitely (history needed for prediction); an index keeps latest reads fast.

## 5. Tables — fleet

### 5.1 `vehicles`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `depot_id` | uuid | no | — | FK `depots(id)` |
| `registration_no` | varchar(20) | no | — | Unique per municipality among non-deleted |
| `vehicle_type` | varchar(20) | no | — | CHECK IN (`COMPACTOR`,`MINI_TRUCK`,`TIPPER`) |
| `capacity_kg` | numeric(10,2) | no | — | CHECK > 0 |
| `allowed_waste_types` | text[] | no | `'{MIXED}'` | CHECK `array_length >= 1` and every element is a valid waste type |
| `status` | varchar(20) | no | `'AVAILABLE'` | CHECK IN (`AVAILABLE`,`ASSIGNED`,`MAINTENANCE`,`OUT_OF_SERVICE`) |
| `status_note` | varchar(255) | yes | — | Required for MAINTENANCE/OUT_OF_SERVICE changes |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |
| `deleted_at` | timestamptz | yes | — | Soft delete when no active shift |

Indexes: partial UNIQUE `(municipality_id, registration_no) WHERE deleted_at IS NULL`; `(municipality_id, status)`; `(depot_id)`.

### 5.2 `vehicle_location_history`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | bigserial | no | — | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `vehicle_id` | uuid | no | — | FK `vehicles(id)` ON DELETE CASCADE |
| `shift_id` | uuid | no | — | FK `shifts(id)` ON DELETE CASCADE |
| `driver_id` | uuid | yes | — | FK `drivers(id)` |
| `location` | geography(Point,4326) | no | — | |
| `accuracy_m` | numeric(6,2) | yes | — | CHECK ≥ 0 |
| `source` | varchar(20) | no | `'DRIVER_APP'` | CHECK IN (`DRIVER_APP`) |
| `recorded_at` | timestamptz | no | — | Device time; server rejects > 2 min in future |
| `created_at` | timestamptz | no | `now()` | |

Indexes: `(vehicle_id, recorded_at DESC)`; `(shift_id)`; GIST `location`.
Rules: inserted only by the assigned driver while the shift is ACTIVE. Maintenance task deletes rows older than `LOCATION_RETENTION_DAYS` (default 90).

### 5.3 `drivers`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `user_id` | uuid | no | — | FK `users(id)` ON DELETE CASCADE, UNIQUE |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `license_no` | varchar(40) | no | — | UNIQUE `(municipality_id, license_no)` |
| `license_expiry` | date | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

### 5.4 `workers`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `user_id` | uuid | no | — | FK `users(id)` ON DELETE CASCADE, UNIQUE |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `employee_code` | varchar(30) | no | — | UNIQUE `(municipality_id, employee_code)` |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

### 5.5 `teams`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | no | — | FK `zones(id)` |
| `name` | varchar(80) | no | — | UNIQUE `(zone_id, name) WHERE is_active` |
| `leader_worker_id` | uuid | yes | — | FK `workers(id)`; must be an active member of the team (service rule) |
| `is_active` | boolean | no | `true` | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, zone_id)`.

### 5.6 `team_members`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `team_id` | uuid | no | — | FK `teams(id)` ON DELETE CASCADE |
| `worker_id` | uuid | no | — | FK `workers(id)` ON DELETE RESTRICT |
| `joined_at` | timestamptz | no | `now()` | |
| `left_at` | timestamptz | yes | — | NULL = active member |

Indexes: partial UNIQUE `(worker_id) WHERE left_at IS NULL` (one active team per worker); `(team_id) WHERE left_at IS NULL`.

### 5.7 `shifts`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | no | — | FK `zones(id)` |
| `depot_id` | uuid | no | — | FK `depots(id)` |
| `driver_id` | uuid | no | — | FK `drivers(id)` |
| `vehicle_id` | uuid | no | — | FK `vehicles(id)` |
| `team_id` | uuid | no | — | FK `teams(id)` |
| `starts_at` / `ends_at` | timestamptz | no | — | CHECK `ends_at > starts_at`; service limit ≤ 16 h |
| `status` | varchar(20) | no | `'SCHEDULED'` | CHECK IN (`SCHEDULED`,`ACTIVE`,`COMPLETED`,`CANCELLED`) |
| `started_at` / `ended_at` | timestamptz | yes | — | Set on start/end |
| `notes` | varchar(500) | yes | — | |
| `created_by` | uuid | yes | — | FK `users(id)` |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, starts_at)`; `(driver_id, status)`; `(vehicle_id, status)`; `(team_id, status)`.
Overlap protection (requires `btree_gist`):

```sql
ALTER TABLE shifts ADD CONSTRAINT shifts_driver_no_overlap
  EXCLUDE USING gist (driver_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
  WHERE (status IN ('SCHEDULED','ACTIVE'));
ALTER TABLE shifts ADD CONSTRAINT shifts_vehicle_no_overlap
  EXCLUDE USING gist (vehicle_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
  WHERE (status IN ('SCHEDULED','ACTIVE'));
```

Team overlap is checked in the service (a team may have several workers, but only one vehicle-shift assignment at a time; service rule rejects overlapping shifts for the same team).

## 6. Tables — collection

### 6.1 `collection_plans`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | yes | — | FK `zones(id)`; NULL = multi-zone plan |
| `name` | varchar(120) | no | — | |
| `service_date` | date | no | — | In municipality timezone |
| `window_start` / `window_end` | timestamptz | no | — | CHECK `window_end > window_start` |
| `status` | varchar(20) | no | `'DRAFT'` | CHECK IN (`DRAFT`,`ARCHIVED`) |
| `notes` | varchar(500) | yes | — | |
| `created_by` | uuid | yes | — | FK `users(id)` |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, service_date)`; `(status)`.

### 6.2 `collection_plan_wards`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `plan_id` | uuid | no | — | FK `collection_plans(id)` ON DELETE CASCADE |
| `ward_id` | uuid | no | — | FK `wards(id)` |

PK `(plan_id, ward_id)`.

### 6.3 `routes`

| Column | Type | Null | Default | Constraints / notes |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | no | — | FK `zones(id)` |
| `plan_id` | uuid | yes | — | FK `collection_plans(id)` |
| `depot_id` | uuid | no | — | FK `depots(id)` |
| `shift_id` | uuid | yes | — | FK `shifts(id)`; required before submit-approval |
| `vehicle_id` | uuid | yes | — | FK `vehicles(id)`; required before submit-approval |
| `team_id` | uuid | yes | — | FK `teams(id)`; required before submit-approval |
| `driver_id` | uuid | yes | — | FK `drivers(id)`; derived from shift |
| `parent_route_id` | uuid | yes | — | FK `routes(id)`; set for reoptimization versions |
| `root_route_id` | uuid | yes | — | FK `routes(id)`; first version of a chain |
| `version_no` | integer | no | `1` | CHECK ≥ 1; UNIQUE `(root_route_id, version_no)` where `root_route_id` is set |
| `status` | varchar(20) | no | `'DRAFT'` | CHECK IN (`DRAFT`,`OPTIMIZED`,`PENDING_APPROVAL`,`APPROVED`,`PUBLISHED`,`IN_PROGRESS`,`COMPLETED`,`CANCELLED`,`SUPERSEDED`) |
| `origin` | varchar(20) | no | `'MANUAL'` | CHECK IN (`MANUAL`,`OPTIMIZATION`,`REOPTIMIZATION`) |
| `optimization_job_id` | uuid | yes | — | FK `optimization_jobs(id)` |
| `is_manually_adjusted` | boolean | no | `false` | |
| `stop_count` | integer | no | `0` | CHECK ≥ 0 |
| `total_distance_km` | numeric(10,2) | yes | — | CHECK ≥ 0 |
| `total_duration_min` | numeric(10,2) | yes | — | CHECK ≥ 0 |
| `total_load_kg` | numeric(10,2) | yes | — | CHECK ≥ 0 |
| `algorithm_version` | varchar(40) | yes | — | |
| `route_notes` | varchar(500) | yes | — | |
| `path_legs` | jsonb | yes | — | Ordered legs `[{from_node, to_node, node_path[], distance_km, duration_min}]` built from optimizer output; source for map and navigation |
| `created_by` / `approved_by` | uuid | yes | — | FK `users(id)` |
| `approved_at` / `published_at` / `started_at` / `completed_at` / `cancelled_at` | timestamptz | yes | — | |
| `cancel_reason` | varchar(500) | yes | — | Required when CANCELLED |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes / constraints:
- `(municipality_id, status)`; `(plan_id)`; `(shift_id)`; `(parent_route_id)`.
- Partial UNIQUE `(shift_id) WHERE status IN ('PUBLISHED','IN_PROGRESS')` — one live route per shift.
- Partial UNIQUE `(root_route_id, version_no) WHERE root_route_id IS NOT NULL`.
- Published routes are immutable: enforced in service; no UPDATE except lifecycle fields (`status`, timestamps, cancel reason) and no task edits.

### 6.4 `collection_tasks`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `route_id` | uuid | no | — | FK `routes(id)` ON DELETE CASCADE |
| `bin_id` | uuid | no | — | FK `bins(id)` |
| `sequence_order` | integer | no | — | CHECK ≥ 1; UNIQUE `(route_id, sequence_order)` DEFERRABLE INITIALLY DEFERRED |
| `status` | varchar(20) | no | `'PENDING'` | CHECK IN (`PENDING`,`IN_PROGRESS`,`COMPLETED`,`SKIPPED`,`FAILED`,`CANCELLED`) |
| `priority_score` | numeric(5,2) | yes | — | CHECK 0–100 |
| `priority_explanation` | jsonb | yes | — | Components, normalized values, weights, confidence flag |
| `estimated_fill_pct` | numeric(5,2) | yes | — | CHECK 0–100 |
| `estimated_arrival_at` | timestamptz | yes | — | |
| `service_minutes` | integer | no | `5` | CHECK 0–60 |
| `started_at` / `completed_at` | timestamptz | yes | — | |
| `skip_reason` | varchar(30) | yes | — | CHECK IN (`BIN_BLOCKED`,`BIN_NOT_FOUND`,`BIN_DAMAGED`,`VEHICLE_FULL`,`ROAD_BLOCKED`,`ACCESS_DENIED`,`OTHER`) |
| `skip_note` | varchar(500) | yes | — | Required for OTHER |
| `failure_reason` | varchar(255) | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(route_id, status)`; `(route_id, sequence_order)` unique; `(bin_id)`; `(municipality_id, status)`.

### 6.5 `collection_records`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `task_id` | uuid | no | — | FK `collection_tasks(id)` |
| `bin_id` | uuid | no | — | FK `bins(id)` |
| `route_id` | uuid | no | — | FK `routes(id)` |
| `worker_id` | uuid | no | — | FK `workers(id)` |
| `recorded_by_user_id` | uuid | no | — | FK `users(id)` |
| `collected_at` | timestamptz | no | — | Server time when client time is missing; client time within ±10 min accepted |
| `weight_kg` | numeric(10,2) | yes | — | CHECK 0–2000 |
| `bin_condition` | varchar(20) | no | `'OK'` | CHECK IN (`OK`,`OVERFLOW`,`DAMAGED`,`BLOCKED`) |
| `photo_object_key` | text | yes | — | Required when municipality setting `require_collection_photo` is true (service rule) |
| `note` | varchar(500) | yes | — | Required if condition is DAMAGED or BLOCKED |
| `verification_status` | varchar(20) | no | `'PENDING_REVIEW'` | CHECK IN (`PENDING_REVIEW`,`VERIFIED`,`REJECTED`) |
| `verified_by` | uuid | yes | — | FK `users(id)` |
| `verified_at` | timestamptz | yes | — | |
| `rejection_reason` | varchar(500) | yes | — | Required when REJECTED |
| `client_id` | uuid | no | — | Client-generated UUID for idempotency |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes / constraints:
- UNIQUE `(task_id, client_id)`.
- Partial UNIQUE `(task_id) WHERE verification_status IN ('PENDING_REVIEW','VERIFIED')` — one live record per task.
- `(municipality_id, collected_at DESC)`; `(worker_id)`; `(verification_status)`.

### 6.6 `route_events`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | bigserial | no | — | PK |
| `route_id` | uuid | no | — | FK `routes(id)` ON DELETE CASCADE |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `event_type` | varchar(30) | no | — | CHECK IN (`CREATED`,`OPTIMIZED`,`SUBMITTED`,`APPROVED`,`REJECTED`,`PUBLISHED`,`STARTED`,`TASK_STARTED`,`TASK_COMPLETED`,`TASK_SKIPPED`,`REOPTIMIZATION_REQUESTED`,`REOPTIMIZATION_PUBLISHED`,`SUPERSEDED`,`COMPLETED`,`CANCELLED`) |
| `actor_user_id` | uuid | yes | — | FK `users(id)` |
| `location` | geography(Point,4326) | yes | — | |
| `payload` | jsonb | no | `'{}'` | Redirect/extension-safe |
| `recorded_at` | timestamptz | no | `now()` | |

Index: `(route_id, recorded_at)`.

## 7. Tables — complaints and incidents

### 7.1 `complaints`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `reference` | varchar(20) | no | — | UNIQUE, e.g. `CMP-2026-000123`; generated from a Postgres sequence per year |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `ward_id` | uuid | yes | — | FK `wards(id)`; derived by point-in-boundary or bin |
| `bin_id` | uuid | yes | — | FK `bins(id)` |
| `reporter_user_id` | uuid | no | — | FK `users(id)` |
| `category` | varchar(25) | no | — | CHECK IN (`OVERFLOW`,`DAMAGED_BIN`,`MISSED_COLLECTION`,`ILLEGAL_DUMPING`,`ODOR`,`OTHER`) |
| `severity` | varchar(10) | no | — | CHECK IN (`LOW`,`MEDIUM`,`HIGH`,`CRITICAL`) |
| `status` | varchar(20) | no | `'SUBMITTED'` | CHECK IN (`SUBMITTED`,`UNDER_REVIEW`,`ASSIGNED`,`IN_PROGRESS`,`RESOLVED`,`REJECTED`,`CLOSED`) |
| `title` | varchar(120) | no | — | |
| `description` | varchar(1000) | no | — | 10–1000 chars |
| `location` | geography(Point,4326) | no | — | |
| `address` | varchar(255) | yes | — | |
| `photo_object_key` | text | yes | — | One image |
| `assigned_to_user_id` | uuid | yes | — | FK `users(id)` |
| `resolution_note` | varchar(1000) | yes | — | Required for RESOLVED |
| `rejection_reason` | varchar(500) | yes | — | Required for REJECTED |
| `escalated_at` / `escalated_by` / `escalation_note` | timestamptz / uuid / varchar(500) | yes | — | Escalation flag |
| `resolved_at` / `closed_at` | timestamptz | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, status)`; `(ward_id, status)`; `(bin_id)`; `(reporter_user_id, created_at DESC)`; `(assigned_to_user_id)`; GIST `location`; GIN trigram on `title`, `reference`.

### 7.2 `complaint_status_history`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | bigserial | no | — | PK |
| `complaint_id` | uuid | no | — | FK `complaints(id)` ON DELETE CASCADE |
| `from_status` | varchar(20) | yes | — | NULL for creation |
| `to_status` | varchar(20) | no | — | CHECK same set as complaint status |
| `changed_by_user_id` | uuid | yes | — | FK `users(id)`; NULL for system |
| `note` | varchar(1000) | yes | — | |
| `is_public` | boolean | no | `true` | Citizen-visible note flag |
| `created_at` | timestamptz | no | `now()` | |

Index: `(complaint_id, created_at)`.

### 7.3 `incidents`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `reference` | varchar(20) | no | — | UNIQUE, e.g. `INC-2026-000045` |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `zone_id` | uuid | yes | — | FK `zones(id)` |
| `ward_id` | uuid | yes | — | FK `wards(id)` |
| `bin_id` | uuid | yes | — | FK `bins(id)` |
| `route_id` | uuid | yes | — | FK `routes(id)` |
| `vehicle_id` | uuid | yes | — | FK `vehicles(id)` |
| `reported_by_user_id` | uuid | no | — | FK `users(id)` |
| `incident_type` | varchar(25) | no | — | CHECK IN (`ROAD_BLOCKAGE`,`VEHICLE_BREAKDOWN`,`BIN_DAMAGE`,`OVERFLOW`,`ACCESS_BLOCKED`,`WEATHER`,`OTHER`) |
| `severity` | varchar(10) | no | — | CHECK IN (`LOW`,`MEDIUM`,`HIGH`,`CRITICAL`) |
| `status` | varchar(20) | no | `'OPEN'` | CHECK IN (`OPEN`,`ACKNOWLEDGED`,`RESOLVED`,`CLOSED`) |
| `description` | varchar(500) | no | — | 5–500 chars |
| `location` | geography(Point,4326) | yes | — | Required for ROAD_BLOCKAGE (service rule) |
| `address` | varchar(255) | yes | — | |
| `road_name` | varchar(120) | yes | — | Free text, no SMS road table in v1 |
| `photo_object_key` | text | yes | — | |
| `escalated_at` / `escalated_by` / `escalation_note` | timestamptz / uuid / varchar(500) | yes | — | |
| `acknowledged_at` / `acknowledged_by` | timestamptz / uuid | yes | — | FK `users(id)` for actor |
| `resolved_at` / `resolved_by` | timestamptz / uuid | yes | — | |
| `resolution_note` | varchar(1000) | yes | — | Required for RESOLVED |
| `closed_at` | timestamptz | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, status, severity)`; `(route_id, status)`; `(vehicle_id)`; `(bin_id)`; `(reported_by_user_id, created_at DESC)`; GIST `location`.

## 8. Tables — platform services

### 8.1 `notifications`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `user_id` | uuid | no | — | FK `users(id)` ON DELETE CASCADE |
| `municipality_id` | uuid | yes | — | No FK (kept if municipality removed) |
| `type` | varchar(40) | no | — | e.g. `ROUTE_PUBLISHED`, `COMPLAINT_UPDATED`, `TASK_VERIFIED` |
| `title` | varchar(120) | no | — | |
| `body` | varchar(500) | no | — | |
| `link_path` | varchar(255) | yes | — | Frontend route |
| `data` | jsonb | no | `'{}'` | IDs only, no secrets |
| `read_at` | timestamptz | yes | — | |
| `created_at` | timestamptz | no | `now()` | |

Index: `(user_id, read_at, created_at DESC)`; `(created_at)` for retention (delete read notifications older than 180 days).

### 8.2 `audit_logs`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | bigserial | no | — | PK |
| `municipality_id` | uuid | yes | — | No FK; preserved forever |
| `actor_user_id` | uuid | yes | — | No FK; preserved forever |
| `actor_email` | varchar(254) | yes | — | Snapshot at action time |
| `actor_role` | varchar(30) | yes | — | |
| `action` | varchar(60) | no | — | e.g. `ROUTE_APPROVED`, `LOGIN_FAILED`, `ACCESS_DENIED` |
| `entity_type` | varchar(40) | yes | — | e.g. `route`, `complaint` |
| `entity_id` | uuid | yes | — | |
| `before_state` | jsonb | yes | — | Redacted snapshot |
| `after_state` | jsonb | yes | — | Redacted snapshot |
| `ip_address` | inet | yes | — | |
| `user_agent` | varchar(300) | yes | — | |
| `request_id` | varchar(40) | yes | — | |
| `created_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, created_at DESC)`; `(actor_user_id, created_at DESC)`; `(entity_type, entity_id)`; `(action, created_at DESC)`.
Append-only: the app DB role gets `INSERT` and `SELECT` only on this table (no `UPDATE`, no `DELETE`). Partitioning by month is optional in Phase 8.

### 8.3 `reports`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `requested_by` | uuid | no | — | FK `users(id)` |
| `report_type` | varchar(30) | no | — | CHECK IN (`DAILY_OPERATIONS`,`COLLECTION_SUMMARY`,`COMPLAINT_SUMMARY`,`ROUTE_PERFORMANCE`) |
| `format` | varchar(5) | no | — | CHECK IN (`CSV`,`PDF`) |
| `params` | jsonb | no | `'{}'` | Date range, zone, filters |
| `status` | varchar(15) | no | `'QUEUED'` | CHECK IN (`QUEUED`,`RUNNING`,`READY`,`FAILED`,`EXPIRED`) |
| `object_key` | text | yes | — | |
| `error_message` | varchar(500) | yes | — | |
| `expires_at` | timestamptz | yes | — | now + 24 h when ready |
| `created_at` | timestamptz | no | `now()` | |
| `completed_at` | timestamptz | yes | — | |

Index: `(municipality_id, created_at DESC)`; `(status)`.

### 8.4 `idempotency_keys`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `user_id` | uuid | no | — | FK `users(id)` ON DELETE CASCADE |
| `scope` | varchar(80) | no | — | Route name, e.g. `POST /api/v1/tasks/{id}/complete` |
| `key` | varchar(100) | no | — | Value of `Idempotency-Key` |
| `request_hash` | char(64) | no | — | SHA-256 of normalized body |
| `status_code` | smallint | no | — | Stored response status |
| `response_body` | jsonb | yes | — | Stored response |
| `created_at` | timestamptz | no | `now()` | |
| `expires_at` | timestamptz | no | — | now + 24 h |

PK `(user_id, scope, key)`. Index `(expires_at)` for cleanup.

## 9. Tables — optimization and simulator

### 9.1 `optimization_jobs`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)` |
| `kind` | varchar(15) | no | — | CHECK IN (`PLAN`,`REOPTIMIZE`) |
| `plan_id` | uuid | yes | — | FK `collection_plans(id)` |
| `route_id` | uuid | yes | — | FK `routes(id)`; source route for REOPTIMIZE |
| `requested_by` | uuid | no | — | FK `users(id)` |
| `trigger` | varchar(20) | no | `'MANUAL'` | CHECK IN (`MANUAL`,`REOPTIMIZE_REQUEST`) |
| `status` | varchar(12) | no | `'QUEUED'` | CHECK IN (`QUEUED`,`RUNNING`,`SUCCEEDED`,`FAILED`,`CANCELLED`) |
| `algorithm_version` | varchar(40) | no | — | Stored from code constant at creation |
| `settings` | jsonb | no | `'{}'` | Resolved weights, `service_minutes`, `max_shift_hours`, `horizon_minutes` snapshot |
| `input_hash` | char(64) | no | — | SHA-256 of canonical inputs for reproducibility |
| `result_summary` | jsonb | yes | — | Route IDs, excluded bins with reasons, job stats |
| `error_code` | varchar(40) | yes | — | e.g. `NO_CANDIDATE_BINS`, `NO_AVAILABLE_VEHICLES` |
| `error_message` | varchar(500) | yes | — | |
| `started_at` / `finished_at` | timestamptz | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Constraint: `CHECK ((kind = 'PLAN' AND plan_id IS NOT NULL AND route_id IS NULL) OR (kind = 'REOPTIMIZE' AND route_id IS NOT NULL))`.
Indexes: `(municipality_id, created_at DESC)`; `(status, created_at)`.

### 9.2 `integration_instances`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `name` | varchar(80) | no | — | UNIQUE |
| `base_url` | varchar(255) | no | — | http(s) URL; loopback http only in local mode |
| `contract_version` | varchar(20) | no | `'1.0'` | Must match simulator `/api/v1/meta` |
| `deployment_mode` | varchar(10) | no | `'local'` | CHECK IN (`local`,`shared`) |
| `credential_ref` | varchar(120) | yes | — | Name of env var holding `SIM_API_TOKEN`; never the token |
| `timeout_seconds` | numeric(5,2) | no | `15` | CHECK 1–120 |
| `status` | varchar(10) | no | `'ACTIVE'` | CHECK IN (`ACTIVE`,`DISABLED`) |
| `last_checked_at` | timestamptz | yes | — | |
| `last_check_status` | varchar(20) | yes | — | e.g. `OK`, `UNREACHABLE`, `CONTRACT_MISMATCH` |
| `simulator_version` | varchar(40) | yes | — | From last check |
| `created_by` | uuid | no | — | FK `users(id)` |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Platform-level resource (not owned by a municipality). Municipal admins can read `ACTIVE` instances and run experiments.

### 9.3 `simulation_experiments`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | uuid | no | `gen_random_uuid()` | PK |
| `municipality_id` | uuid | no | — | FK `municipalities(id)`; owner of the experiment record |
| `integration_instance_id` | uuid | no | — | FK `integration_instances(id)` |
| `name` | varchar(120) | no | — | |
| `created_by` | uuid | no | — | FK `users(id)` |
| `status` | varchar(12) | no | `'PENDING'` | CHECK IN (`PENDING`,`RUNNING`,`COMPLETED`,`FAILED`,`CANCELLED`) |
| `algorithm_version` | varchar(40) | no | — | |
| `settings` | jsonb | no | `'{}'` | Weights and optimizer settings for the run |
| `city_profile_id` | varchar(80) | yes | — | Simulator city profile name to activate before the run; NULL = current world |
| `scenario_names` | text[] | yes | — | Simulator library scenario files |
| `events` | jsonb | no | `'[]'` | Custom simulator events (`tick`, `action`, `params`) |
| `random_seed` | varchar(64) | no | `'deterministic-sha256'` | |
| `max_rounds` | integer | no | `50` | CHECK 1–1000 |
| `simulator_run_id` | varchar(80) | yes | — | Run ID returned by simulator |
| `simulator_version` | varchar(40) | yes | — | |
| `contract_version` | varchar(20) | no | `'1.0'` | |
| `stop_reason` | varchar(40) | yes | — | `all_bins_collected`, `decision_app_done`, `max_rounds`, `manual_stop`, `relay_error`, etc. |
| `rounds_completed` | integer | yes | — | |
| `metrics_simulator_facts` | jsonb | yes | — | Raw simulator facts |
| `metrics_evaluator` | jsonb | yes | — | Hidden-truth evaluator metrics (simulation only) |
| `system_reported` | jsonb | yes | — | Untrusted telemetry from our decision logic |
| `result_bundle` | jsonb | yes | — | Sanitized simulator run bundle (facts, timeline, metrics) for display and download |
| `relay_errors` | jsonb | no | `'[]'` | |
| `error_code` / `error_message` | varchar(40) / varchar(500) | yes | — | |
| `started_at` / `finished_at` | timestamptz | yes | — | |
| `created_at` / `updated_at` | timestamptz | no | `now()` | |

Indexes: `(municipality_id, created_at DESC)`; `(status)`; `(integration_instance_id)`.
No production entity IDs (bins, vehicles, routes, users) are stored in experiment plan fields.

### 9.4 `external_event_inbox`

| Column | Type | Null | Default | Constraints |
| --- | --- | --- | --- | --- |
| `id` | bigserial | no | — | PK |
| `integration_instance_id` | uuid | no | — | FK `integration_instances(id)` |
| `external_event_id` | varchar(120) | no | — | Event ID from the simulator (`event_id` or `observation_id`) |
| `event_type` | varchar(60) | no | — | |
| `sequence` | bigint | yes | — | Simulator sequence when available |
| `payload` | jsonb | no | — | Public simulator payload only |
| `status` | varchar(12) | no | `'RECEIVED'` | CHECK IN (`RECEIVED`,`PROCESSED`,`IGNORED`,`FAILED`) |
| `error_message` | varchar(500) | yes | — | |
| `received_at` | timestamptz | no | `now()` | |
| `processed_at` | timestamptz | yes | — | |

UNIQUE `(integration_instance_id, external_event_id)`. Index `(status, received_at)`.
Purpose: deduplicate inbound simulator events. v1 experiment mode is pull-based (SMS calls the simulator), so this table stays empty in normal v1 runs. It is used by contract tests and by the optional future inbound relay mode without schema changes.

## 10. Relationship summary

| Parent | Child | Cardinality | On delete |
| --- | --- | --- | --- |
| `municipalities` | `zones`, `wards`, `depots`, `bins`, `sensors`, `road_nodes`, `road_segments`, `vehicles`, `teams`, `shifts`, `collection_plans`, `routes`, `complaints`, `incidents`, `optimization_jobs`, `reports` | 1–N | RESTRICT |
| `road_nodes` | `road_segments` (start and end) | 1–N | RESTRICT |
| `zones` | `wards`, `teams`, `shifts`, `routes` | 1–N | RESTRICT |
| `wards` | `bins`, `complaints`, `incidents`, `collection_plan_wards` | 1–N | RESTRICT |
| `depots` | `vehicles`, `shifts`, `routes` | 1–N | RESTRICT |
| `bins` | `sensors` (1–1), `bin_observations`, `collection_tasks`, `collection_records`, `complaints`, `incidents` | 1–N | RESTRICT |
| `users` | `user_roles`, `refresh_tokens`, `notifications`, `complaints` (reporter), `audit_logs` (no FK) | 1–N | CASCADE for tokens/roles/notifications |
| `users` | `drivers` / `workers` (1–1 profile) | 1–0..1 | CASCADE |
| `teams` | `team_members` | 1–N | CASCADE |
| `drivers` | `shifts` | 1–N | RESTRICT |
| `vehicles` | `shifts`, `vehicle_location_history` | 1–N | CASCADE history |
| `shifts` | `routes` | 1–0..1 live | RESTRICT |
| `collection_plans` | `collection_plan_wards`, `routes`, `optimization_jobs` | 1–N | RESTRICT / CASCADE for plan_wards |
| `routes` | `collection_tasks` (1–N), `route_events` (1–N), `routes` (self: parent/root) | 1–N | CASCADE tasks/events |
| `collection_tasks` | `collection_records` | 1–N attempts | RESTRICT |
| `complaints` | `complaint_status_history` | 1–N | CASCADE |
| `integration_instances` | `simulation_experiments`, `external_event_inbox` | 1–N | RESTRICT |
| `optimization_jobs` | `routes` (draft result linkage) | 1–N | SET NULL / RESTRICT (route keeps ID string if job removed — use RESTRICT) |

## 11. Cross-cutting rules

- **Municipality consistency:** every child insert validates the parent belongs to the same municipality. Services check this and return `409 CROSS_MUNICIPALITY_REFERENCE` before insert. Composite FKs are added where simple: `bins(municipality_id, ward_id)` references `wards(municipality_id, id)` with a unique index on `wards(municipality_id, id)`; same pattern for `routes`, `collection_tasks`, `incidents`.
- **Soft deletion:** `users`, `municipalities`, `bins`, `vehicles` use `deleted_at`. Deleted rows are excluded by default repository queries. FK references from history keep working.
- **Route immutability:** after `PUBLISHED`, no service updates route assignment, stop list, or geometry. Lifecycle status fields are the only mutable columns.
- **Idempotency:** all critical creates accept `Idempotency-Key`; the table stores the response. Task completion also uses `collection_records.client_id`.
- **Audit:** services call `AuditService.log` in the same transaction as the change (audit insert never fails the business transaction silently; a failed audit rollback is acceptable and tested).
- **Time:** database stores UTC; `AT TIME ZONE` conversion never happens in storage, only in analytics grouping by municipality local date.
- **Retention:** `vehicle_location_history` 90 days (configurable), read `notifications` 180 days, `idempotency_keys` and expired `refresh_tokens` 24 h/7 days, `reports` files 24 h (rows kept 30 days). `audit_logs`, `bin_observations`, `collection_records`, `routes`, `route_events` are kept.

## 12. Migration rules

- Alembic revisions are linear, one head, autogenerate reviewed by hand.
- Every migration has a working `downgrade()` where safe; data-loss downgrades documented and tested on a copy.
- Seed data (roles, permissions, demo municipality labelled `is_demo=true`, demo zones/wards/depots/bins/vehicles/teams) is a separate `alembic` data migration or `scripts/seed_demo.py` invoked explicitly. Production migrations never load demo data.
- Enums stored as varchar + check: changes are constraint drop/add in a transaction.
- Required indexes and exclusion constraints are created in the same migration as the table.
- CI runs `alembic upgrade head` against an empty PostGIS database and then the integration test suite.

## 13. Row-level security

Application-level scoping is the primary control. In Phase 8, optional Postgres RLS policies on municipality-owned tables use session variables set per request:

```sql
SET LOCAL app.user_id = '...';
SET LOCAL app.role = 'municipal_admin';
SET LOCAL app.municipality_id = '...';
SET LOCAL app.zone_ids = '...';
```

RLS is defense in depth and requires all connections to set these variables; it is not enabled in Phase 1 to avoid breaking background workers before the session wrapper exists.
