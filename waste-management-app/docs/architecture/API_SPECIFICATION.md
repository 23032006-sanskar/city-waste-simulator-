# API Specification

Base path: `/api/v1`. JSON request and response bodies. All timestamps are ISO-8601 UTC with `Z` (for example `2026-12-26T09:30:00Z`). IDs are UUID strings.

## 1. Global conventions

### 1.1 Authentication

- Access token: JWT (HS256, secret from `JWT_SECRET`), lifetime 15 minutes. Claims: `sub` (user ID), `role`, `municipality_id`, `zone_ids`, `jti`, `iat`, `exp`, `type: "access"`.
- Refresh token: opaque 256-bit random token, lifetime 7 days, rotated on every refresh, stored hashed in `refresh_tokens`. Sent in cookie `sms_refresh` (`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`). In local development without HTTPS, `Secure` is off via env `COOKIE_SECURE=false`.
- Header: `Authorization: Bearer <access_token>`.
- Refresh endpoint reads the cookie; browser must send `credentials: "include"` and header `X-Requested-With: sms-web`.
- Permissions are checked server-side. Access token does not carry the full permission list; the API loads permissions for the user and caches them for 60 s in Redis.
- WebSocket: connect to `/api/v1/ws`, then send `{"type":"auth","token":"<access_token>"}` as the first message within 5 s.

### 1.2 Response envelope

Single resource:

```json
{
  "data": { "id": "6f1c...", "code": "BIN-001" }
}
```

List:

```json
{
  "data": [ { "id": "..." } ],
  "meta": { "page": 1, "page_size": 20, "total": 42, "total_pages": 3 }
}
```

Error:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed.",
    "details": [
      { "field": "capacity_kg", "issue": "GREATER_THAN", "message": "Must be greater than 0." }
    ],
    "request_id": "req_01J9Z3K2"
  }
}
```

Status codes: 200 OK, 201 Created (new resources), 204 No Content (DELETE), 400 Bad Request (malformed query), 401 UNAUTHENTICATED, 403 FORBIDDEN, 404 NOT_FOUND, 409 conflict (domain code in `error.code`), 413 PAYLOAD_TOO_LARGE, 415 UNSUPPORTED_MEDIA_TYPE, 422 VALIDATION_ERROR, 429 RATE_LIMITED (with `Retry-After`), 500 INTERNAL_ERROR, 503 SERVICE_UNAVAILABLE.

Common conflict codes: `EMAIL_TAKEN`, `IDEMPOTENCY_KEY_REUSED`, `CROSS_MUNICIPALITY_REFERENCE`, `INVALID_STATE_TRANSITION`, `ZONE_HAS_WARDS`, `WARD_HAS_BINS`, `SHIFT_CONFLICT`, `DRIVER_IN_USE`, `VEHICLE_IN_USE`, `TEAM_IN_USE`, `WORKER_IN_OTHER_TEAM`, `ROUTE_INFEASIBLE`, `ROUTE_NOT_EDITABLE`, `ROUTE_NOT_PENDING`, `SHIFT_NOT_FOUND`, `SHIFT_NOT_ACTIVE`, `TASK_ALREADY_COMPLETED`, `PHOTO_REQUIRED`, `EMAIL_NOT_VERIFIED`, `ACCOUNT_SUSPENDED`, `REFRESH_TOKEN_REUSED`, `EXPERIMENT_ALREADY_RUNNING`, `SIMULATOR_CONFLICT`, `SIMULATOR_UNREACHABLE`.

### 1.3 Pagination, filtering, sorting

- Pagination query: `page` (≥ 1, default 1), `page_size` (1–100, default 20). Out-of-range is 422.
- Sorting query: `sort` comma-separated whitelisted fields, prefix `-` for descending. Default noted per resource. Invalid sort field → 422 `INVALID_SORT_FIELD`.
- Filters are documented per resource. Date filters use `from_date` / `to_date` inclusive in the caller's municipality timezone.
- List responses include `meta`.

### 1.4 Idempotency

Header `Idempotency-Key: <8–100 chars>` is required for:

- `POST /complaints`
- `POST /tasks/{id}/complete`
- `POST /tasks/{id}/skip`
- `POST /routes/{id}/approve`, `/publish`, `/cancel`, `/start`
- `POST /optimization-jobs`
- `POST /simulator-experiments`
- `POST /incidents`
- `POST /uploads/images`

Rules: same user + scope + key + same request hash returns the stored response with header `Idempotent-Replay: true`; same key with different body returns `409 IDEMPOTENCY_KEY_REUSED`. Missing key on required endpoints returns `400 IDEMPOTENCY_KEY_REQUIRED`. Stored for 24 h.

### 1.5 Versioning rules

- All breaking changes go to `/api/v2`; additive fields in responses are backward compatible.
- Clients must ignore unknown response fields.
- Deprecated endpoints are marked in OpenAPI with `deprecated: true` and kept for at least 90 days after replacement.
- The simulator contract version `1.0` is tracked separately (`integration_instances.contract_version`).

### 1.6 Role shorthand

Used in role columns: SA = `super_admin`, MA = `municipal_admin`, ZS = `zone_supervisor`, DR = `driver`, CW = `collection_worker`, CI = `citizen`, AUTH = any authenticated user, PUB = public.

## 2. Authentication

| Method | URL | Roles | Purpose / request | Response | Errors |
| --- | --- | --- | --- | --- | --- |
| POST | `/auth/register` | PUB | Citizen registration: `full_name`, `email`, `password`, `phone?`, `municipality_id?`. Sends verification email. | 201 `{data:{user}}` | 409 `EMAIL_TAKEN`, 422, 429 |
| POST | `/auth/login` | PUB | `{email, password}` | 200 `{data:{access_token, token_type:"bearer", expires_in:900, user}}` + Set-Cookie refresh | 401 `INVALID_CREDENTIALS`, 403 `EMAIL_NOT_VERIFIED` (only for write actions), 423 `ACCOUNT_SUSPENDED`, 429 |
| POST | `/auth/refresh` | cookie | No body. Rotates refresh token. | 200 `{data:{access_token, expires_in}}` + new cookie | 401 `REFRESH_TOKEN_INVALID`, `REFRESH_TOKEN_REUSED` (revokes family) |
| POST | `/auth/logout` | AUTH/cookie | Revokes refresh token family and clears cookie. | 204 | — |
| POST | `/auth/forgot-password` | PUB | `{email}`. Always returns 200. | 200 `{data:{message}}` | 429 |
| POST | `/auth/reset-password` | PUB | `{token, new_password}` | 200 `{data:{message}}` | 400 `TOKEN_INVALID_OR_EXPIRED`, 422 |
| POST | `/auth/verify-email` | PUB | `{token}` | 200 `{data:{verified:true}}` | 400 `TOKEN_INVALID_OR_EXPIRED` |
| POST | `/auth/accept-invite` | PUB | `{token, password}` for invited staff | 200 `{data:{user}}` | 400 `TOKEN_INVALID_OR_EXPIRED` |
| GET | `/auth/me` | AUTH | Current user | 200 `{data:{...user, permissions:[...], scope:{municipality_id, zone_ids}, driver_id?, worker_id?}}` | 401 |

Login example response:

```json
{
  "data": {
    "access_token": "eyJhbGciOiJIUzI1NiIs...",
    "token_type": "bearer",
    "expires_in": 900,
    "user": {
      "id": "0b5f6a4e-3e55-4c8e-9a3e-5b8a2c1d7e10",
      "full_name": "Asha Patra",
      "email": "asha@example.org",
      "role": "driver",
      "municipality_id": "a3d0e3f2-1111-4d6a-8f5f-0f3a1c9a2b10",
      "zone_ids": [],
      "permissions": ["bins.read", "routes.read", "routes.execute", "tasks.read", "tasks.skip", "shifts.read", "shifts.execute", "vehicles.read", "vehicles.location.update", "incidents.report", "incidents.read", "complaints.create", "notifications.read_own", "wards.read", "depots.read", "cleanliness.read_public"],
      "email_verified_at": "2026-12-01T08:00:00Z",
      "status": "ACTIVE"
    }
  }
}
```

Rate limits: login 10 per 5 min per IP+email; register 5 per hour per IP; forgot-password 3 per 15 min per email.

## 3. Users and roles

### 3.1 User endpoints

| Method | URL | Roles (permission) | Purpose / request | Query / validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/users` | SA, MA, ZS (`users.read`) | List users in scope. | Filters: `role`, `status`, `zone_id`, `search`, `page`, `page_size`, `sort` (`full_name`, `-created_at`, `-last_login_at`). | List of user summaries | 403 |
| POST | `/users` | MA (`users.manage`); SA for `municipal_admin` | Create staff: `full_name`, `email`, `phone?`, `role` (`zone_supervisor`,`driver`,`collection_worker`,`municipal_admin` for SA), `zone_ids?` (required for supervisor), `driver?{license_no, license_expiry?}`, `worker?{employee_code}`. Sends invite. | Validate role allowed for caller; municipality from caller (or required `municipality_id` for SA). | 201 user | 409 `EMAIL_TAKEN`, 403, 422 |
| GET | `/users/{id}` | SA, MA, ZS own zone (`users.read`) | User detail with profile and role scope. | | user detail | 404, 403 |
| PATCH | `/users/{id}` | MA (`users.manage`) | Update `full_name`, `phone`, `zone_ids` (supervisor), `license_no`, `employee_code`. Status changes use the dedicated activate/suspend endpoints. | Cannot edit SA or other MA. | 200 user | 403, 404, 422 |
| POST | `/users/{id}/suspend` | MA | Suspend a user in own municipality (not SA/MA). Revokes refresh tokens. | — | 200 user | 409 `INVALID_STATE_TRANSITION` |
| POST | `/users/{id}/activate` | MA | Reactivate suspended/disabled user. | — | 200 user | — |
| POST | `/users/{id}/resend-invite` | MA | Resend invite for INVITED user. | Rate limited 1/min. | 202 `{data:{sent:true}}` | 409 `USER_NOT_INVITED` |
| PATCH | `/users/me` | AUTH | Update own `full_name`, `phone`. | | 200 user | 422 |
| POST | `/users/me/change-password` | AUTH | `{current_password, new_password}`. Revokes other refresh tokens. | | 200 `{data:{changed:true}}` | 400 `INVALID_PASSWORD`, 422 |
| GET | `/roles` | SA, MA (read) | List roles with permissions. | | List of roles | — |
| PUT | `/roles/{role_code}/permissions` | SA (`platform.roles.manage`) | Body `{permissions:[codes]}`. Replaces role permissions except protected platform permissions for non-SA roles? Validation: permission codes must exist; `super_admin` cannot lose `platform.*` required codes. | | 200 role | 422, 404 |

Create user request example:

```json
{
  "full_name": "Ravi Das",
  "email": "ravi.das@example.org",
  "phone": "+919876543210",
  "role": "collection_worker",
  "worker": { "employee_code": "W-0042" }
}
```

## 4. Organizations

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/municipalities/public` | PUB | Minimal list `{id, name, state}` for registration/select. | — | List | — |
| GET | `/municipalities` | SA (`platform.municipalities.manage`), MA (`municipality.read` own) | List municipalities. MA sees own only. | Filters `status`, `search`; sort `name`, `-created_at`. | List | — |
| POST | `/municipalities` | SA | `{name, code, state, country?, timezone, boundary? (GeoJSON Polygon/MultiPolygon), settings?, admin?{full_name,email}}`. Creates municipality and optional first MA. | code `^[A-Z0-9]{2,12}$`; boundary SRID 4326; valid polygon. | 201 municipality | 409 `CODE_TAKEN` (map to `CONFLICT`), 422 |
| GET | `/municipalities/{id}` | SA, MA own | Detail with counts (zones, wards, bins, vehicles). | | municipality | 403, 404 |
| PATCH | `/municipalities/{id}` | SA, MA (`municipality.update`) | Update name, state, timezone, boundary, settings, status (SA only for status). | Same validation; code immutable. | 200 municipality | 403, 422 |
| GET | `/zones` | SA, MA, ZS (`zones.read`) | List zones in scope. | Filters `municipality_id` (SA), `is_active`, `search`; sort `name`. | List | — |
| POST | `/zones` | MA (`zones.manage`) | `{name, code, boundary?}`. | Unique code per municipality; boundary polygon. | 201 zone | 409 `CODE_TAKEN`→`CONFLICT`, 422 |
| GET/PATCH | `/zones/{id}` | MA, ZS read / MA write | Read / update name, boundary, is_active. | Deactivation is allowed; new plans cannot use an inactive zone. | 200 zone | 404, 403 |
| DELETE | `/zones/{id}` | MA (`zones.manage`) | Delete empty zone. | 409 `ZONE_HAS_WARDS` | 204 | 409 |
| GET | `/wards` | AUTH (`wards.read`) | List wards in scope. DR/CW see wards of own municipality (read-only lookup). | Filters `zone_id`, `search`; sort `name`. | List | — |
| POST | `/wards` | MA (`wards.manage`) | `{zone_id, name, code, boundary?, centroid?, population?}` | Zone in same municipality. | 201 ward | 409 `CONFLICT`, 422 |
| GET/PATCH/DELETE | `/wards/{id}` | MA; ZS/SA read | Update/delete ward. Delete blocked by bins. | 409 `WARD_HAS_BINS` | 200 / 204 | 409 |
| GET | `/depots` | SA, MA, ZS, DR, CW (`depots.read`) | List depots in scope. | Filter `zone_id`. | List | — |
| POST | `/depots` | MA (`depots.manage`) | `{name, zone_id?, address?, location:{lat,lng}, status?}` | Point inside municipality boundary (warning returned in `meta.warnings` if outside). | 201 depot | 422 |
| GET/PATCH/DELETE | `/depots/{id}` | MA write; SA/ZS/DR/CW read | Update/delete. Delete blocked if vehicles/shifts/routes reference it. | 409 `DEPOT_IN_USE` | 200 / 204 | 409 |

### 4.1 Road network

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/roads` | SA, MA, ZS, DR (`roads.read`) | List road nodes and segments for own municipality (driver read for map display). | Optional `include_closed=true`. | `{data:{nodes:[{id, node_code, name, location}], segments:[{id, road_code, road_name, start_node_code, end_node_code, distance_km, normal_travel_time_min, one_way, is_closed}]}}` | 403 |
| POST | `/roads/import` | MA (`roads.manage`) | Import a road bundle `{nodes:[{node_code, name?, lat, lng}], roads:[{road_code, road_name?, start_node_code, end_node_code, distance_km?, normal_travel_time_min?, one_way?}]}`. Replaces existing nodes and segments for the municipality in one transaction. When distance is omitted it is computed from node coordinates (haversine × 1.25 road factor); when travel time is omitted it is `distance_km / 25 kmph × 60`. | Unique node and road codes; both endpoint nodes exist; lat/lng valid; distance and time > 0 when given; max 2000 nodes and 10000 segments; bundle validated before delete/insert. | 200 `{data:{nodes_imported, segments_imported, warnings:[...]}}` | 409 `PLAN_HAS_ACTIVE_ROUTES` (import blocked while a route is PUBLISHED/IN_PROGRESS), 422, 413 |

Road import replaces the whole municipality network in one transaction. Existing routes keep their stored `path_legs`; reoptimization uses the new network.

## 5. Bins, sensors, and observations

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/bins` | SA, MA, ZS, DR, CW (`bins.read`); CI public field set | List bins. Staff get all fields + `latest_observation` `{reading_pct, observed_at, quality_flag, is_stale}`; citizen gets public fields only. | Filters: `zone_id`, `ward_id`, `status`, `waste_type`, `access_status`, `attention` (`true` = high fill band, stale/no data, or open HIGH/CRITICAL complaint), `search`, `bbox` optional, `page`, `page_size`, `sort` (`code`, `name`, `-created_at`). | List of bins | 403 |
| POST | `/bins` | MA, ZS (`bins.manage`) | Create bin. Body fields: `code`, `name`, `ward_id`, `address?`, `location:{lat,lng}`, `location_type`, `waste_type`, `capacity_kg`, `importance`, `iot_available`, `access_status?`, `status?`. | Unique code per municipality (non-deleted); ward in scope; lat/lng valid; capacity > 0; importance 1–5. | 201 bin | 409 `CONFLICT`, 422 |
| GET | `/bins/{id}` | staff (`bins.read`); CI/PUB public field set | Bin detail + last 20 observations (staff) or fill band only (public). | | bin detail | 404 |
| PATCH | `/bins/{id}` | MA, ZS own zone (`bins.manage`) | Update any create field except municipality. Changing ward logs old/new ward. | Same validation. | 200 bin | 403, 409, 422 |
| DELETE | `/bins/{id}` | MA (`bins.manage`) | Soft delete. | Blocked if bin is in a PENDING/IN_PROGRESS task on a PUBLISHED/IN_PROGRESS route (`409 BIN_IN_ACTIVE_ROUTE`). | 204 | 409 |
| GET | `/bins/nearby` | CI, PUB | `lat`, `lng`, `radius_m` (100–5000, default 1500), `limit` (1–50, default 20). Public active bins only, sorted by distance. | Valid coords; radius bounds. | List `{id, code, name, waste_type, address, location, distance_m, fill_band, last_updated_at}` | 422 |
| GET | `/bins/{id}/observations` | SA, MA, ZS (`bins.read`) | Observation history. | Query `from`, `to`, `source`, `quality_flag`, `page`, `page_size` (max 500), sort `-observed_at`. | List of observations | 403 |
| POST | `/bins/{id}/observations` | MA, ZS (`bins.manage`) | Manual observation: `{reading_pct, reading_kg?, observed_at?, note?}`. Source set to `MANUAL`. | reading 0–100; observed_at not > 5 min future. Updates `sensors.last_seen_at` only for SENSOR source (not here). | 201 observation | 422 |
| GET | `/sensors` | MA, ZS, SA (`sensors.read`) | List sensors. Filters `bin_id`, `status`. | | List | — |
| POST | `/sensors` | MA (`sensors.manage`) | `{bin_id, sensor_code, installed_at?}`. Fails if bin already has a sensor (`409 SENSOR_ALREADY_REGISTERED`). Also sets `bin.iot_available = true`. | Unique sensor_code per municipality. | 201 sensor | 409, 422 |
| PATCH | `/sensors/{id}` | MA (`sensors.manage`) | Update `sensor_code`, `status`. | | 200 sensor | — |

`fill_band` mapping (public output, not hidden ground truth): computed from the latest **valid** observation: `LOW` < 40 %, `MEDIUM` 40–69.99 %, `HIGH` ≥ 70 %, `UNKNOWN` when no observation within `stale_observation_minutes` (default 360). Staff see raw latest reading and staleness flag.

Nearby example response:

```json
{
  "data": [
    {
      "id": "8b0f2c3a-5a2c-4f7e-9c3d-1f2e3a4b5c6d",
      "code": "BIN-014",
      "name": "Market Gate Bin",
      "waste_type": "MIXED",
      "address": "Market Gate, Ward 4",
      "location": { "lat": 20.2961, "lng": 85.8245 },
      "distance_m": 182.4,
      "fill_band": "HIGH",
      "last_updated_at": "2026-12-26T08:40:00Z"
    }
  ],
  "meta": { "page": 1, "page_size": 20, "total": 1, "total_pages": 1 }
}
```

## 6. Fleet, teams, and shifts

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/vehicles` | SA, MA, ZS (`vehicles.read`); DR own vehicle | List vehicles. | Filters `status`, `vehicle_type`, `depot_id`, `active` (`true` = vehicle on an ACTIVE shift), `search`; sort `registration_no`, `-created_at`. | List | — |
| POST | `/vehicles` | MA (`vehicles.manage`) | `{registration_no, vehicle_type, capacity_kg, allowed_waste_types, depot_id, status?}` | Unique reg per municipality (non-deleted); depot in municipality; allowed list valid and non-empty. | 201 vehicle | 409, 422 |
| GET | `/vehicles/{id}` | SA, MA, ZS, DR own | Detail: vehicle, current shift summary, last known location `{lat,lng,recorded_at,source}` or null. | | vehicle detail | 403, 404 |
| PATCH | `/vehicles/{id}` | MA | Update fields incl. status. MAINTENANCE/OUT_OF_SERVICE require `status_note`. | Status ASSIGNED set only by system. | 200 vehicle | 409 `VEHICLE_IN_USE`, 422 |
| DELETE | `/vehicles/{id}` | MA (`vehicles.manage`) | Soft delete. Blocked when active shift or non-terminal route references it. | 409 `VEHICLE_IN_USE` | 204 | 409 |
| POST | `/vehicles/{id}/location` | DR (`vehicles.location.update`) | `{lat, lng, accuracy_m?, recorded_at?}` from driver app. | Caller must be the driver of an ACTIVE shift assigned to this vehicle; recorded_at within ±2 min of server time and not older than 60 s on arrival? Accept up to 2 min delayed; throttle: ignore duplicate within 5 s. | 202 `{data:{accepted:true, recorded_at}}` | 403, 409 `SHIFT_NOT_ACTIVE`, 422 |
| GET | `/vehicles/{id}/location-history` | SA, MA, ZS, DR own | Last route points. | `shift_id?`, `from`, `to`, `page_size` ≤ 1000, sort `-recorded_at`. | List of points | 403 |
| GET | `/teams` | SA, MA, ZS, DR, CW (`teams.read`) | List teams in scope. | Filters `zone_id`, `is_active`, `search`; include `members` count. | List | — |
| POST | `/teams` | MA (`teams.manage`) | `{zone_id, name, leader_worker_id?}` | Name unique per zone among active teams; leader in same municipality. | 201 team | 409, 422 |
| GET | `/teams/{id}` | SA, MA, ZS, DR own, CW own | Team detail with active members. | | team detail | 404 |
| PATCH | `/teams/{id}` | MA | Update `name`, `leader_worker_id`, `is_active`. | Leader must be active member. | 200 team | 409, 422 |
| POST | `/teams/{id}/members` | MA | `{worker_id}`. | Worker in same municipality; no other active team (`409 WORKER_IN_OTHER_TEAM`). | 201 team member | 409 |
| DELETE | `/teams/{id}/members/{worker_id}` | MA | Set `left_at = now()`. Cannot remove leader while active (`409 TEAM_LEADER_CANNOT_LEAVE`). | | 204 | 409 |
| GET | `/shifts` | SA, MA, ZS (`shifts.read`); DR/CW `mine=true` | List shifts. | Filters `date`, `from_date`, `to_date`, `driver_id`, `vehicle_id`, `team_id`, `status`, `mine` (`true` for driver/worker: own driver shifts or own team's shifts), `zone_id`; sort `starts_at`. | List of shift summaries | — |
| POST | `/shifts` | MA (`shifts.manage`) | `{zone_id, depot_id, driver_id, vehicle_id, team_id, starts_at, ends_at, notes?}` | Same municipality; driver/vehicle/team free (DB exclusion constraint, map violation to `409 SHIFT_CONFLICT`); vehicle status AVAILABLE; team in zone; depot in municipality; length ≤ 16 h; starts_at in future (allow 5 min tolerance). | 201 shift | 409 `SHIFT_CONFLICT`, 422 |
| GET | `/shifts/{id}` | SA, MA, ZS, DR/CW own | Shift detail + linked route summary + progress counters. | | shift detail | 403, 404 |
| PATCH | `/shifts/{id}` | MA | Update time, driver, vehicle, team, notes while SCHEDULED. | Same validations. | 200 shift | 409, 422 |
| POST | `/shifts/{id}/start` | DR (`shifts.execute`) | Start own shift. No body. | Caller is shift driver; status SCHEDULED; now within [starts_at − 30 min, starts_at + 4 h]; vehicle still AVAILABLE. In one transaction: shift ACTIVE, `started_at`, vehicle ASSIGNED. | 200 shift | 403, 409 `SHIFT_NOT_ACTIVE`, `INVALID_STATE_TRANSITION` |
| POST | `/shifts/{id}/end` | DR (`shifts.execute`); MA override | End own shift. `{override_reason?}`. | Route linked to shift must be COMPLETED or CANCELLED; otherwise MA with `shifts.manage` may override with reason (audit `SHIFT_ENDED_WITH_OVERRIDE`). Sets shift COMPLETED, `ended_at`, vehicle AVAILABLE if no other active shift. | 200 shift summary | 409 `ROUTE_NOT_COMPLETED` |

## 7. Collection plans, optimization, routes, tasks

### 7.1 Plans and optimization

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/collection-plans` | SA, MA, ZS (`plans.read`) | List plans. | Filters `service_date`, `from_date`, `to_date`, `zone_id`, `status`, `search`; sort `-service_date`, `name`. | List | — |
| POST | `/collection-plans` | MA (`plans.manage`) | `{name, service_date, window_start, window_end, zone_id?, ward_ids[], notes?}` | At least one ward; wards in municipality and in zone if zone set; window_end > window_start; ≤ 16 h. | 201 plan | 422 |
| GET | `/collection-plans/{id}` | SA, MA, ZS | Plan detail with wards, routes summary, latest jobs. | | plan detail | 404 |
| PATCH | `/collection-plans/{id}` | MA | Update plan fields or `status: ARCHIVED`; changing wards/window allowed only if no active routes (`409 PLAN_HAS_ACTIVE_ROUTES`). | | 200 plan | 409, 422 |
| GET | `/optimization-jobs` | SA, MA, ZS (`optimization.read`) | List jobs. | Filters `plan_id`, `route_id`, `kind`, `status`; sort `-created_at`. | List | — |
| POST | `/optimization-jobs` | MA (`optimization.run`) | Body `{kind:"PLAN", plan_id, settings?{priority_weights?, service_minutes?, max_shift_hours?, horizon_minutes?}}` or `{kind:"REOPTIMIZE", route_id, reason, settings?}`. | Plan exists and not ARCHIVED; route PUBLISHED/IN_PROGRESS for REOPTIMIZE; no RUNNING/QUEUED job for same plan/route (`409 JOB_ALREADY_ACTIVE`); weights validate sum 1.0 ±0.001 with non-negative values; weight keys match formula. Plan has at least one candidate vehicle/team shift. | 202 `{data:{id, status:"QUEUED"}}` | 409, 422, 429 (20/hour) |
| GET | `/optimization-jobs/{id}` | SA, MA, ZS | Job status and result summary. | | job detail | 404 |
| POST | `/optimization-jobs/{id}/cancel` | MA (`optimization.run`) | Cancel QUEUED or RUNNING job. | | 200 job | 409 `INVALID_STATE_TRANSITION` |

Optimization job example response (finished PLAN job):

```json
{
  "data": {
    "id": "c1d2e3f4-0001-4a5b-8c9d-0a1b2c3d4e5f",
    "kind": "PLAN",
    "plan_id": "7a6b5c4d-1111-4e2f-9a3b-4c5d6e7f8a9b",
    "status": "SUCCEEDED",
    "algorithm_version": "sms-opt-1.0.0",
    "settings": {
      "priority_weights": {"fill": 0.25, "overflow_urgency": 0.20, "fill_rate": 0.10, "age": 0.15, "complaint": 0.15, "importance": 0.15},
      "service_minutes": 5,
      "max_shift_hours": 8
    },
    "input_hash": "9f2c...",
    "result_summary": {
      "route_ids": ["e1f2a3b4-2222-4c5d-9e6f-7a8b9c0d1e2f"],
      "routes_created": 1,
      "bins_considered": 42,
      "bins_excluded": [
        {"bin_id": "aaaa...", "code": "BIN-009", "reason": "UNREACHABLE", "detail": "No permitted road path from depot."}
      ],
      "total_distance_km": 14.8,
      "total_duration_min": 96.0,
      "total_load_kg": 320.5
    },
    "started_at": "2026-12-26T05:00:01Z",
    "finished_at": "2026-12-26T05:00:03Z",
    "created_at": "2026-12-26T05:00:00Z"
  }
}
```

### 7.2 Routes

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/routes` | SA, MA, ZS (`routes.read`); DR/CW own | List routes. | Filters `plan_id`, `status`, `shift_id`, `date`, `mine` (driver/worker), `zone_id`; sort `-created_at`, `version_no`. | List of route summaries | — |
| GET | `/routes/{id}` | SA, MA, ZS, DR/CW own | Route detail: assignment, metrics, ordered stops with tasks and priority explanation, route geometry (`path_legs`), versions chain. | | route detail | 403, 404 |
| PATCH | `/routes/{id}` | MA (`routes.manage`) | Manual edit while DRAFT/OPTIMIZED: `{assignment?:{shift_id}, stops?:[{task_id, sequence_order}]}`. No add/remove bins in v1 manual edit? Support remove: `removed_task_ids[]`; reorder `stops[]`. | Route status DRAFT/OPTIMIZED only (`409 ROUTE_NOT_EDITABLE`); assignment must match municipality; server re-runs feasibility (capacity, compatibility, time window, connectivity) and returns `409 ROUTE_INFEASIBLE` with details if invalid; sets `is_manually_adjusted=true`. | 200 route | 409 `ROUTE_NOT_EDITABLE`, `ROUTE_INFEASIBLE` |
| POST | `/routes/{id}/validate` | MA (`routes.manage`) | Validate a manual DRAFT route and move DRAFT → OPTIMIZED. No body. | Route has at least one stop, shift/vehicle/team/driver assigned; runs `validate_route` (paths, one-way, closed roads, capacity, compatibility, accessibility, time window). | 200 route | 409 `ROUTE_INFEASIBLE`, `INVALID_STATE_TRANSITION`, `ASSIGNMENT_REQUIRED` |
| POST | `/routes/{id}/submit-approval` | MA | Move OPTIMIZED → PENDING_APPROVAL. Requires shift/vehicle/team/driver assigned and shift in future. | Re-validate feasibility. | 200 route | 409 `ROUTE_INFEASIBLE`, `ASSIGNMENT_REQUIRED` |
| POST | `/routes/{id}/approve` | MA (`routes.approve`) | PENDING_APPROVAL → APPROVED. Optional `{note?}`. | Status check; feasibility re-check under lock. | 200 route | 409 `INVALID_STATE_TRANSITION`, `ROUTE_INFEASIBLE` |
| POST | `/routes/{id}/reject` | MA (`routes.approve`) | PENDING_APPROVAL → OPTIMIZED. Body `{note}` (5–500 chars). | | 200 route | 409, 422 |
| POST | `/routes/{id}/publish` | MA (`routes.publish`) | APPROVED → PUBLISHED. Body `{note?}`. If `parent_route_id`: supersede previous route in same transaction (old → SUPERSEDED, unfinished old tasks → CANCELLED with `failure_reason = ROUTE_SUPERSEDED`, copy unfinished stops into new route if not already present). Notify driver/workers. | Status check; shift exists and not started/completed; no other live route on shift. | 200 route | 409 `INVALID_STATE_TRANSITION`, `SHIFT_NOT_FOUND` |
| POST | `/routes/{id}/cancel` | MA | DRAFT..PUBLISHED → CANCELLED. Body `{reason}` (5–500 chars). | Not allowed IN_PROGRESS (`409 INVALID_STATE_TRANSITION`). Publishes realtime event. | 200 route | 409 |
| POST | `/routes/{id}/start` | DR (`routes.execute`) | PUBLISHED → IN_PROGRESS. No body. | Caller is assigned driver; shift ACTIVE; route not superseded. | 200 route | 403, 409 |
| GET | `/routes/{id}/versions` | SA, MA, ZS, DR/CW own | All versions in the chain (by `root_route_id`) with status, metrics, created_at, parent. | | List | 404 |

Route geometry: `routes.path_legs` stores the optimizer legs as `[{from_node, to_node, node_path[], distance_km, duration_min}]` and is the source for map lines and driver navigation. It is written once when the route is created or from optimizer output and is immutable after publish.

Publish request/response example:

```json
POST /api/v1/routes/e1f2a3b4-2222-4c5d-9e6f-7a8b9c0d1e2f/publish
Idempotency-Key: publish-route-e1f2a3b4-v2
{ "note": "Approved for morning shift." }
```

```json
{
  "data": {
    "id": "e1f2a3b4-2222-4c5d-9e6f-7a8b9c0d1e2f",
    "status": "PUBLISHED",
    "version_no": 2,
    "parent_route_id": "11112222-3333-4444-5555-666677778888",
    "superseded_route_id": "11112222-3333-4444-5555-666677778888",
    "published_at": "2026-12-26T05:20:00Z",
    "stop_count": 18
  }
}
```

### 7.3 Tasks and collection records

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/tasks` | SA, MA, ZS, DR, CW (`tasks.read`) | List tasks in scope. | Filters `route_id`, `status`, `mine` (driver: own route; worker: own team), `date`; sort `route_id`, `sequence_order`. | List with bin summary | — |
| GET | `/tasks/{id}` | SA, MA, ZS, DR/CW own | Task detail with bin, route summary, records history. | | task detail | 403, 404 |
| POST | `/tasks/{id}/start` | DR (`routes.execute`), CW (`tasks.complete`) | Mark PENDING → IN_PROGRESS. No body. | Route must be IN_PROGRESS; caller assigned; PENDING only. | 200 task | 409 `INVALID_STATE_TRANSITION` |
| POST | `/tasks/{id}/complete` | CW (`tasks.complete`) | Complete task with record. Body `{client_id (uuid), collected_at?, weight_kg?, bin_condition, photo_object_key?, note?}`. `Idempotency-Key` required. | Task PENDING/IN_PROGRESS; route IN_PROGRESS; worker's team assigned to route; photo required per municipality setting (`409 PHOTO_REQUIRED`); note required for DAMAGED/BLOCKED; weight 0–2000. Transaction: lock task, create record PENDING_REVIEW, task COMPLETED, if all tasks terminal set route COMPLETED, insert `route_events`, emit events. | 200 `{data:{task, record}}` | 409 `TASK_ALREADY_COMPLETED` (returns existing completion info in details), `PHOTO_REQUIRED`, 422 |
| POST | `/tasks/{id}/skip` | DR, CW (`tasks.skip`) | Skip task. Body `{reason, note?}`. | Reason enum; note required when OTHER; task PENDING/IN_PROGRESS; route IN_PROGRESS. | 200 task | 409, 422 |
| GET | `/collection-records` | SA, MA, ZS (`records.read`); CW own team | List records. | Filters `from_date`, `to_date`, `zone_id`, `route_id`, `worker_id`, `verification_status`, `search` (bin code), `page`, `page_size`, sort `-collected_at`. | List | — |
| GET | `/collection-records/{id}` | SA, MA, ZS, CW own | Detail with photo URL (short-lived), task, route, bin. | | record detail | 403, 404 |
| POST | `/collection-records/{id}/verify` | MA, ZS (`records.verify`) | PENDING_REVIEW → VERIFIED. Optional `{note?}`. | Scope check; status check. Notifies worker. | 200 record | 409 |
| POST | `/collection-records/{id}/reject` | MA, ZS (`records.verify`) | PENDING_REVIEW → REJECTED. Body `{reason}` (5–500 chars). In one transaction reject record and set linked task back to IN_PROGRESS (route must still be IN_PROGRESS; if route completed, reopen route to IN_PROGRESS and audit `ROUTE_REOPENED`). | Reason required. Notifies worker. | 200 record | 409, 422 |

Task completion request example:

```json
{
  "client_id": "5e0b8f3a-7c1d-4b2e-9f6a-1d2c3b4a5e6f",
  "collected_at": "2026-12-26T06:12:00Z",
  "weight_kg": 18.5,
  "bin_condition": "OVERFLOW",
  "photo_object_key": "a3d0.../records/2026/12/9b2c3d4e5f.webp",
  "note": "Bin was overflowing near the south gate."
}
```

```json
{
  "data": {
    "task": { "id": "d4c3...", "status": "COMPLETED", "completed_at": "2026-12-26T06:12:04Z" },
    "record": {
      "id": "f0e1...", "verification_status": "PENDING_REVIEW",
      "bin_condition": "OVERFLOW", "weight_kg": 18.5,
      "photo_object_key": "a3d0.../records/2026/12/9b2c3d4e5f.webp"
    }
  }
}
```

## 8. Complaints and incidents

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/complaints` | MA, ZS (`complaints.read`), CI own (`mine=true`), SA read | List complaints in scope. | Filters `status`, `severity`, `category`, `ward_id`, `bin_id`, `assigned_to_user_id`, `mine`, `from_date`, `to_date`, `search`, sort `-created_at`, `-severity`. Citizen callers forced to own rows. | List | — |
| POST | `/complaints` | CI, MA, ZS, DR, CW (`complaints.create`) | Body `{category, severity, title, description, location:{lat,lng}, address?, bin_id?, photo_object_key?}`. `Idempotency-Key` required. The caller is stored as `reporter_user_id`. Municipality and ward are derived from the bin or by point-in-boundary lookup; if no municipality is found, an optional `municipality_id` is accepted and validated. Staff-created complaints belong to the caller too, never to another citizen. Citizens must have a verified email. Rate: 10 per hour per user. | Bin in same municipality; description 10–1000 chars; photo key uploaded by caller and not already attached; location valid. | 201 complaint with reference | 403 `EMAIL_NOT_VERIFIED`, 422, 429 |
| GET | `/complaints/{id}` | staff scoped; CI own | Detail with status history (public notes only for citizen) and photo URL. | | complaint detail | 403, 404 |
| PATCH | `/complaints/{id}` | MA, ZS (`complaints.manage`) | Update `title`, `bin_id`, `ward_id`, `category`, `severity` while not terminal. | | 200 complaint | 409, 422 |
| POST | `/complaints/{id}/assign` | MA, ZS (`complaints.manage`) | `{assigned_to_user_id, note?}`. Allowed in SUBMITTED/UNDER_REVIEW/ASSIGNED/IN_PROGRESS. Sets ASSIGNED (from SUBMITTED/UNDER_REVIEW) or stays, writes history, notifies assignee. | Assignee is active staff in same municipality and in scope. | 200 complaint | 409, 422 |
| POST | `/complaints/{id}/status` | MA, ZS (`complaints.manage`/`resolve`) | `{to_status, note?, resolution_note?, rejection_reason?}`. Enforces transition table (see workflows 9.5). `UNDER_REVIEW→RESOLVED` blocked; resolve requires `resolution_note`; reject requires `rejection_reason`; reopen (`RESOLVED/CLOSED→UNDER_REVIEW`) MA only with note. | Transition table; role rules; required notes. | 200 complaint + appended history | 409 `INVALID_STATE_TRANSITION`, 403, 422 |
| POST | `/complaints/{id}/escalate` | ZS (`complaints.manage`) | `{note}`. Sets escalation fields and notifies municipal admins. | 5–500 chars. | 200 complaint | 422 |
| GET | `/incidents` | MA, ZS (`incidents.read`); DR/CW own reported; SA read | List incidents in scope. | Filters `status`, `incident_type`, `severity`, `route_id`, `vehicle_id`, `bin_id`, `reported_by_me`, `from_date`, `to_date`, sort `-created_at`. | List | — |
| POST | `/incidents` | MA, ZS, DR, CW (`incidents.report`) | Body `{incident_type, severity, description, location?, address?, road_name?, bin_id?, route_id?, vehicle_id?, photo_object_key?}`. `Idempotency-Key` required. | Scope; ROAD_BLOCKAGE requires location; VEHICLE_BREAKDOWN/route link must match caller's active route if DR/CW; description 5–500. Emits realtime and notifies zone/municipal staff for HIGH/CRITICAL. | 201 incident | 422 |
| GET | `/incidents/{id}` | staff scoped; reporter own | Detail with linked entities and timeline (audit trail subset). | | incident detail | 403, 404 |
| PATCH | `/incidents/{id}` | MA, ZS (`incidents.manage`) | Update description/severity/location link while OPEN/ACKNOWLEDGED. | | 200 incident | 409 |
| POST | `/incidents/{id}/acknowledge` | MA, ZS (`incidents.manage`) | OPEN → ACKNOWLEDGED. | | 200 incident | 409 |
| POST | `/incidents/{id}/resolve` | MA, ZS (`incidents.resolve`) | ACKNOWLEDGED/OPEN → RESOLVED. Body `{resolution_note}`. Notifies reporter. | 5–1000 chars. | 200 incident | 409, 422 |
| POST | `/incidents/{id}/close` | MA, ZS (`incidents.resolve`) | OPEN/ACKNOWLEDGED/RESOLVED → CLOSED. Optional `{note?}`. | | 200 incident | 409 |
| POST | `/incidents/{id}/escalate` | DR, CW, ZS | `{note}`. Escalation flag. | 5–500 chars. | 200 incident | 422 |

Complaint creation example:

```json
POST /api/v1/complaints
Idempotency-Key: complaint-5e0b8f3a-7c1d-4b2e-9f6a-1d2c3b4a5e6f
{
  "category": "OVERFLOW",
  "severity": "HIGH",
  "title": "Bin overflowing at Market Gate",
  "description": "The bin near the market gate has been full since yesterday evening and waste is on the road.",
  "location": { "lat": 20.2961, "lng": 85.8245 },
  "address": "Market Gate, Ward 4",
  "bin_id": "8b0f2c3a-5a2c-4f7e-9c3d-1f2e3a4b5c6d",
  "photo_object_key": "a3d0.../complaints/2026/12/7c6d5e4f.webp"
}
```

```json
{
  "data": {
    "id": "bb11cc22-dd33-ee44-ff55-660011223344",
    "reference": "CMP-2026-000123",
    "status": "SUBMITTED",
    "severity": "HIGH",
    "category": "OVERFLOW",
    "municipality_id": "a3d0e3f2-1111-4d6a-8f5f-0f3a1c9a2b10",
    "ward_id": "33334444-5555-6666-7777-888899990000",
    "bin_id": "8b0f2c3a-5a2c-4f7e-9c3d-1f2e3a4b5c6d",
    "created_at": "2026-12-26T07:10:00Z"
  }
}
```

## 9. Notifications, analytics, reports, audit

| Method | URL | Roles (permission) | Purpose | Query / body | Response |
| --- | --- | --- | --- | --- | --- |
| GET | `/notifications` | AUTH (`notifications.read_own`) | Own inbox. | `unread_only`, `page`, `page_size`, sort `-created_at`. | List |
| POST | `/notifications/{id}/read` | AUTH owner | Mark one read. | — | 200 notification |
| POST | `/notifications/read-all` | AUTH | Mark all read. | — | 200 `{data:{updated:n}}` |
| GET | `/analytics/platform-overview` | SA | Platform KPIs. | — | `{municipalities, active_admins, active_experiments, open_critical_incidents, simulator_instances:[{name,status,last_check_status}]}` |
| GET | `/analytics/overview` | SA, MA, ZS (`analytics.read`) | KPI cards. | `zone_id?`, `date?` (default today local). | `{bins_tracked, bins_high_fill, bins_unknown, routes_active, stops_done, stops_total, open_complaints, open_incidents, pending_reviews}` |
| GET | `/analytics/collection` | SA, MA, ZS | Collection trend and fill distribution. | `from_date`, `to_date`, `zone_id?`. | `{period, collections_per_day:[...], weight_per_day:[...], completion_rate, fill_band_distribution}` |
| GET | `/analytics/complaints` | SA, MA, ZS | Complaint stats. | `from_date`, `to_date`, `zone_id?`. | `{volume_by_category, volume_by_status, resolution_avg_hours, resolved_count, reopened_count}` |
| GET | `/analytics/fleet` | SA, MA, ZS | Route and vehicle usage. | `from_date`, `to_date`, `zone_id?`. | `{routes:[{route_id, distance_km, duration_min, stops, load_kg}], vehicle_utilization:[{vehicle_id, active_hours, distance_km}]}` |
| GET | `/public/cleanliness-summary` | PUB/CI | Public info. | `municipality_id` required. | `{municipality_id, bins_tracked, bins_collected_period, collections_last_30_days, complaints_resolved_30_days, avg_resolution_hours, period}` |
| GET | `/reports` | SA, MA, ZS (`reports.read`) | List reports in scope. | Filters `report_type`, `status`; sort `-created_at`. | List |
| POST | `/reports` | MA (`reports.generate`) | `{report_type, format:"CSV"|"PDF", params:{from_date, to_date, zone_id?}}`. Enqueues job. | | 202 report QUEUED |
| GET | `/reports/{id}` | SA, MA, ZS | Report status. | — | report |
| GET | `/reports/{id}/download` | SA, MA, ZS | Redirect 302 to presigned URL when READY. | — | 302 or 409 `REPORT_NOT_READY` |
| GET | `/audit-logs` | SA (`platform.audit.read_all` / `audit.read`), MA (`audit.read` own municipality) | Query audit trail. MA is always filtered to own municipality. | Filters `action`, `entity_type`, `entity_id`, `actor_user_id`, `municipality_id` (SA), `from`, `to`, `page`, `page_size`, sort `-created_at`. | List of audit entries with before/after |

## 10. Media

| Method | URL | Roles | Purpose | Request | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| POST | `/uploads/images` | AUTH (staff and verified citizens) | Validate and store one image. `Idempotency-Key` required. | `multipart/form-data` field `file`. Max 5 MB. JPEG, PNG, WebP. | 201 `{data:{object_key, content_type:"image/webp", width, height}}` | 413, 415, 422 `IMAGE_DECODE_FAILED`, 429 (60/hour) |
| GET | `/media/{object_key:path}` | AUTH scoped; public for complaint? no | Authorized download. Checks the caller can read the complaint, incident, or record that references the key. | — | 302 to 5-minute presigned URL; 404 if key unreferenced or unauthorized | 403, 404 |

## 11. Simulator integration

| Method | URL | Roles (permission) | Purpose / request | Validation | Response | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| GET | `/integrations/simulator-instances` | SA, MA (`integrations.read`) | List instances (never returns token values). | — | List | — |
| POST | `/integrations/simulator-instances` | SA (`platform.integrations.manage`) | `{name, base_url, contract_version:"1.0", deployment_mode, credential_ref?, timeout_seconds?}` | URL rules (https; http only loopback in local mode); contract version must be `1.0`. | 201 instance | 422 `UNSAFE_URL`, 409 `CONFLICT` |
| GET | `/integrations/simulator-instances/{id}` | SA, MA | Detail + last check status. | | instance | 404 |
| PATCH | `/integrations/simulator-instances/{id}` | SA | Update URL, credential_ref, timeout, status. | Same URL rules. | 200 instance | 422 |
| DELETE | `/integrations/simulator-instances/{id}` | SA | Disable/delete if no experiments reference it (`409 INSTANCE_IN_USE`). | | 204 | 409 |
| POST | `/integrations/simulator-instances/{id}/test` | SA, MA | Adapter calls simulator `GET /api/v1/health` and `/api/v1/meta`. Updates `last_checked_at`, `last_check_status`, `simulator_version`. | Never echoes the token or internal URLs. | 200 `{data:{ok, simulator_version, contract_version, deployment_mode}}` | 502 `SIMULATOR_UNREACHABLE`, 409 `CONTRACT_MISMATCH` |
| GET | `/integrations/simulator-instances/{id}/profiles` | SA, MA | Proxy simulator `GET /api/v1/city-profiles` for picker. | | List of `{name, ...}` as returned by simulator (sanitized fields) | 502 |
| GET | `/integrations/simulator-instances/{id}/scenarios` | SA, MA | Proxy simulator `GET /api/v1/scenarios/library` for picker. | | List as returned | 502 |
| GET | `/simulator-experiments` | SA, MA (`experiments.read`) | List experiments in municipality scope. | Filters `status`, `integration_instance_id`, `algorithm_version`; sort `-created_at`. | List | — |
| POST | `/simulator-experiments` | SA, MA (`experiments.run`) | Create experiment: `{integration_instance_id, name, city_profile_id?, scenario_names?, events?, random_seed?, max_rounds?, algorithm_version, settings?}`. `Idempotency-Key` required. | Instance active; profile/scenarios/events validated through adapter before enqueue (`422 SIMULATOR_VALIDATION_ERROR`); scenario selection or events may be empty for a normal world; max rounds 1–1000; one running experiment per instance (`409 EXPERIMENT_ALREADY_RUNNING`). | 202 experiment PENDING | 409, 422, 502 |
| GET | `/simulator-experiments/{id}` | SA, MA | Status, rounds, stop reason. | — | experiment | 404 |
| POST | `/simulator-experiments/{id}/cancel` | SA, MA (`experiments.run`) | Request cancel (worker stops before next round, calls simulator finish). | PENDING/RUNNING only. | 200 experiment | 409 |
| GET | `/simulator-experiments/{id}/results` | SA, MA | Raw results grouped as `simulator_facts`, `evaluator_metrics`, `system_reported`, `relay_errors`, `stop_reason`, plus the sanitized simulator run bundle (`result_bundle`) for display and download. | Completed or failed experiment. | Result object | 409 `EXPERIMENT_NOT_FINISHED`, 404 |
| POST | `/simulator-experiments/compare` | SA, MA | `{experiment_ids:[...]}` (2–5). Returns raw metric rows side by side. No score, no ranking, no winner. | Same municipality; all COMPLETED. | `[ {experiment_id, name, algorithm_version, metrics:{...}} ]` | 422, 409 |

Experiment creation example:

```json
POST /api/v1/simulator-experiments
Idempotency-Key: exp-bhubaneswar-morning-v1
{
  "integration_instance_id": "7e6d5c4b-3333-4222-9111-0000aaaabbbb",
  "name": "Bhubaneswar morning baseline v1",
  "city_profile_id": "default",
  "scenario_names": ["normal_monday.yaml"],
  "events": [],
  "random_seed": "deterministic-sha256",
  "max_rounds": 80,
  "algorithm_version": "sms-opt-1.0.0",
  "settings": {
    "priority_weights": {"fill": 0.25, "overflow_urgency": 0.20, "fill_rate": 0.10, "age": 0.15, "complaint": 0.15, "importance": 0.15}
  }
}
```

Experiment results example:

```json
{
  "data": {
    "id": "99998888-7777-6666-5555-444433332222",
    "status": "COMPLETED",
    "stop_reason": "all_bins_collected",
    "rounds_completed": 34,
    "simulator_run_id": "RUN-000004",
    "simulator_version": "1.0.0",
    "contract_version": "1.0",
    "metrics": {
      "simulator_facts": {
        "ticks": 34, "collections": 98, "kg_collected": 1240.5,
        "moves_executed": 210, "travel_distance_km": 41.2,
        "travel_time_min": 410.0, "estimated_fuel_litres": 11.4,
        "estimated_fuel_cost_inr": 1140.0, "unserved_bin_ids": [],
        "stop_reason": "all_bins_collected"
      },
      "evaluator_metrics": {
        "bins_at_capacity": 0, "overflow_incidents": 2,
        "unserved_bins_average_waiting_time_min": 0,
        "sensor_fault_bins_total": 8, "sensor_fault_bins_collected": 8
      },
      "system_reported": { "optimization_calls": 34 },
      "relay_errors": []
    }
  }
}
```

## 12. Health, metrics, and WebSocket

| Method | URL | Roles | Purpose | Response |
| --- | --- | --- | --- | --- |
| GET | `/health` | PUB | Liveness and version. | `{data:{status:"ok", version:"0.1.0", time}}` |
| GET | `/health/ready` | PUB | Readiness: DB and Redis ping. | 200 `{data:{status:"ready", database:"ok", redis:"ok"}}` or 503 |
| GET | `/metrics` (not under `/api/v1`) | internal (network restricted) | Prometheus metrics. | Text exposition |

WebSocket `/api/v1/ws`:

- Auth message (within 5 s): `{"type":"auth","token":"<access_token>"}` → server replies `{"type":"auth.ok","user_id":"...","permissions":[...]}`.
- Subscribe: `{"type":"subscribe","channels":["municipality:{uuid}:operations","user:{uuid}:notifications"]}` → `{"type":"subscribe.ok","channels":[...]}`. Denied channels return `{"type":"error","code":"FORBIDDEN_CHANNEL","channel":"..."}`.
- Server event: `{"type":"event","channel":"route:{uuid}:progress","event_id":"evt_...","sequence":42,"occurred_at":"2026-12-26T06:12:04Z","event":"task.completed","data":{...}}`.
- Ping/pong: client sends `{"type":"ping"}` every 25 s; server replies `{"type":"pong"}`. Missing pings for 60 s closes the socket.
- Allowed channels: `municipality:{id}:operations` (MA, SA, ZS in municipality), `zone:{id}:operations` (MA, ZS assigned, SA), `route:{id}:progress` (MA, ZS zone, assigned DR, team CW, SA), `user:{id}:notifications` (only the same user). Unsubscribe: `{"type":"unsubscribe","channels":[...]}`. Max 20 channels per connection.

## 13. OpenAPI

FastAPI generates OpenAPI 3.1 at `/docs` and `/openapi.json`. A CI check compares generated schema to `frontend/src/api/openapi.json` and fails on drift. Frontend types are generated with `openapi-typescript` from that file (`npm run gen:api`).
