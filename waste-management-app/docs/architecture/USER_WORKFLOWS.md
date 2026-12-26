# User Workflows and State Transitions

This document defines the end-to-end flows and the allowed state changes. State changes happen only through the listed services, never by direct update. Each state change writes an audit log and, where listed, a notification or real-time event.

## 1. Shared account workflows

### 1.1 Registration and verification

1. Staff accounts: Municipal Admin creates the user with role and municipality (`users.manage`). The user receives an invite email with a one-time set-password token (expires in 24 h). Status: INVITED → ACTIVE after password set.
2. Citizen accounts: user registers at `/register` with name, email, phone (optional), password, municipality (optional). Status: ACTIVE immediately, `email_verified_at` empty. Unverified citizens can log in, browse public bins, and read public cleanliness info. They must verify email before submitting complaints.
3. Email verification link expires in 24 h and can be re-sent with rate limits.

### 1.2 Login, refresh, logout

1. `POST /auth/login` with email and password. On success return access token (15 min) and refresh token (7 days, rotated on each use, stored hashed).
2. Refresh token reuse (a rotated token used again) revokes the whole token family and forces login.
3. Logout revokes the refresh token family.
4. Password reset request always returns 200 to avoid email enumeration. Reset token expires in 30 min and is single-use.

### 1.3 Password recovery

`/forgot-password` → email token → `/reset-password` → old refresh tokens revoked → login with new password.

## 2. Municipal Admin workflows

### 2.1 Set up municipality structure

1. Open **Zones & Wards** → create zone → draw or upload zone boundary (GeoJSON polygon) or enter coordinates.
2. Create wards inside the zone. Wards inherit municipality.
3. Create depots with location on map.
4. Create teams per zone and add workers.

Acceptance: every active ward belongs to an active zone. Bins and vehicles reference an existing ward or depot.

### 2.2 Manage bins

1. **Bins list**: filter by zone, ward, status, fill flag, waste type, search code/name.
2. **Create bin**: map pin (click or drag), code (unique per municipality), name, ward, address, location type, waste type, capacity kg, importance 1–5, IoT available, access status. Server validates coordinates (lat −90..90, lng −180..180) and that the point is inside the municipality boundary when a boundary exists. A bin outside its ward boundary triggers a warning, not a block (GIS data is often approximate).
3. **Edit bin**: all fields except municipality. Changing ward moves the bin and logs old/new ward.
4. **Deactivate / delete**: soft delete sets `deleted_at`. Deleted bins do not appear in planning, public maps, or lists unless filtered. History stays readable.

### 2.3 Manage vehicles, drivers, workers, teams

1. Create vehicle with registration number (unique per municipality), type, capacity kg, allowed waste types, home depot, status.
2. Create driver or worker account. Driver profile stores license number and expiry. Worker profile stores employee code.
3. Create team in a zone, choose team leader (a worker or supervisor), add workers. A worker in another active team cannot be added until removed from that team.
4. Vehicle status changes: AVAILABLE ↔ ASSIGNED (set by shift scheduling/start), AVAILABLE → MAINTENANCE → AVAILABLE, any → OUT_OF_SERVICE.

### 2.4 Plan a shift and route

1. Create **Collection Plan** for a date and zone: name, service date, time window (start/end in municipality local time, stored UTC), selected wards, status DRAFT.
2. Open plan → **Generate routes**. Choose algorithm settings (weights are municipality defaults), click **Run optimization**. Job is queued; progress shows QUEUED/RUNNING. Result: draft route previews, excluded bins with reasons, and per-bin priority explanation.
3. Review drafts on the plan page and map. Adjust optional manual settings (remove a bin, reorder stops) only while route is DRAFT/OPTIMIZED. Manual edits mark route `is_manually_adjusted = true` and re-run feasibility validation.
4. **Submit for approval**: route status OPTIMIZED → PENDING_APPROVAL. Requires a driver, vehicle, team, and shift.

### 2.5 Approve and publish route

1. Approver opens **Route Approval** (route detail). Screen shows summary, map, ordered stops, capacity usage, time estimate, excluded bins, priority explanations, and warnings (e.g. near capacity, tight window).
2. Approve → status PENDING_APPROVAL → APPROVED. Or Reject with required note → back to OPTIMIZED.
3. Publish → status APPROVED → PUBLISHED. Requires shift scheduled with driver, vehicle, and team. Driver and workers get notifications. Route becomes read-only. Tasks remain PENDING until driver starts route.
4. Cancel PUBLISHED route before start → CANCELLED with required reason; notifications sent.

### 2.6 Complaint handling

1. Complaint arrives as SUBMITTED → notify zone supervisor (or municipal admin if ward not mapped to zone).
2. Municipal Admin or Zone Supervisor: UNDER_REVIEW → ASSIGNED (assign a user in scope) → IN_PROGRESS (with optional note/linked bin) → RESOLVED (resolution note required) → CLOSED.
3. Reject from SUBMITTED/UNDER_REVIEW/ASSIGNED with mandatory reason → REJECTED.
4. Citizen can reopen RESOLVED complaint within 7 days? Keep simple: no citizen reopen in v1. Add **Reopen** only by Municipal Admin: CLOSED/RESOLVED → UNDER_REVIEW with note. (Marker: v1 supports staff reopen, not citizen reopen.)

### 2.7 Monitor operations

1. **Live Operations Map** opens WebSocket channels for the municipality. Shows active routes, truck location markers (only where location received), task progress counters, active incidents, and open high-severity complaints.
2. Select a route to see stop list and progress. Select a vehicle to see last location time (never show stale marker as live).
3. If an active route has a blocking incident, the screen offers **Reoptimize from here** (creates a new route version pending approval).

### 2.8 Reoptimization approval

1. Trigger: driver incident (road blockage or breakdown), supervisor exception, or municipal admin request.
2. Job creates new route candidate with `parent_route_id`, `version_no + 1`, status PENDING_APPROVAL. Old route stays active and unchanged.
3. Approver sees side-by-side comparison (remaining stops, added/removed stops, distance/time/load delta).
4. Approve + publish new version → old route status SUPERSEDED (if not started, also CANCELLED? Rule: old route becomes SUPERSEDED; uncompleted tasks on old route become CANCELLED with reason `ROUTE_SUPERSEDED`; completed tasks and records keep the old route reference). New route carries remaining unfinished tasks plus any changes. Driver and worker get notifications and see the new version.
5. Reject → old route continues; note stored.

## 3. Zone Supervisor workflows

1. **Zone dashboard:** bins with high/unknown fill, active routes and progress, open complaints, open incidents, records pending verification.
2. **Monitor collection progress:** live map scoped to zone; task list with status per route.
3. **Verify collection records:** open pending record, view photo, weight, time, bin, worker. Verify → task stays COMPLETED, record VERIFIED. Reject with reason → record REJECTED, task reopens to IN_PROGRESS, worker notified.
4. **Handle complaints in zone:** same state machine as section 2.6, zone scope only.
5. **Incidents:** acknowledge, update, resolve with note.
6. **Escalation:** escalate a complaint or incident to Municipal Admin with a note. Adds `escalated_at` on complaint/incident and notifies municipal admins. Escalation does not change status.

## 4. Driver workflows

### 4.1 Start day

1. Open **Driver Home** (mobile first). Shows today's shift, assigned vehicle, team, route version and status.
2. **Start shift** (`POST /shifts/{id}/start`): allowed from 30 min before scheduled start until 4 h after scheduled start. Shift SCHEDULED → ACTIVE; vehicle ASSIGNED. Location permission is requested here. If denied, navigation still works; location-based progress and supervisor live view show "location off" and are not faked.
3. **Start route** (`POST /routes/{id}/start`): allowed when shift ACTIVE and route PUBLISHED assigned to the driver. Route PUBLISHED → IN_PROGRESS; tasks stay PENDING until worker completes each stop? Define: task becomes IN_PROGRESS when driver taps **Arrived at stop** (`POST /tasks/{task_id}/start` allowed for driver or worker with `routes.execute`/task permission? Give worker `tasks.complete` and allow driver `routes.execute`; task start permission part of `routes.execute` for driver and `tasks.complete` for worker. Simpler API: `POST /tasks/{id}/start` with permission `tasks.update_status`? Let's grant driver `tasks.read` + `tasks.skip` + `routes.execute`, worker `tasks.complete` + `tasks.skip`. Task start is part of "arrive" action: `POST /tasks/{id}/start` requires `routes.execute` (driver) or `tasks.complete` (worker).

### 4.2 Navigate and complete stops

1. **Turn-by-turn navigation:** app opens the next stop on the map with the route polyline from the road node path/geometry, shows distance and estimated travel time. Navigation link opens the device's default map app with coordinates. There is no voice navigation in v1.
2. **Arrived:** `POST /tasks/{id}/start` → task IN_PROGRESS. If the worker is completing the collection, the worker opens the task and records collection.
3. **Collection record (worker):** take photo (camera input, or photo library), enter weight kg if known, select bin condition (OK, OVERFLOW, DAMAGED, BLOCKED), add note. Submit `POST /tasks/{id}/complete` with `Idempotency-Key`. Server validates bin, task state, requires photo if municipality setting `require_collection_photo` is true (default true), creates collection record PENDING_REVIEW and sets task COMPLETED in one transaction.
4. **Skip stop:** `POST /tasks/{id}/skip` with reason (BIN_BLOCKED, BIN_NOT_FOUND, BIN_DAMAGED, VEHICLE_FULL, ROAD_BLOCKED, ACCESS_DENIED, OTHER) and note. Task PENDING/IN_PROGRESS → SKIPPED.
5. **Report road blockage or breakdown:** from any screen, **Report incident** → type, severity, description, optional photo, auto location. For ROAD_BLOCKAGE the driver selects a road or points on map; for VEHICLE_BREAKDOWN the vehicle is filled from the active shift.
6. **Offline behavior:** field actions are queued in IndexedDB with client-generated UUID and `Idempotency-Key`. On reconnect, queue replays in order. Conflicting or already-completed actions resolve from the idempotent server result. Photo upload retries separately.

### 4.3 End shift

1. **End route** when all tasks are COMPLETED/SKIPPED/CANCELLED: route IN_PROGRESS → COMPLETED.
2. **End shift** (`POST /shifts/{id}/end`): allowed when route is COMPLETED or CANCELLED, or with supervisor override permission. Shift ACTIVE → COMPLETED; vehicle back to AVAILABLE.
3. **Shift summary:** stops completed, skipped, weight recorded, distance, duration, pending reviews.

## 5. Collection Worker workflows

1. **Worker Home:** today's shift, team, vehicle, route, progress ring (done / total), list of assigned tasks in stop order.
2. **Assigned tasks list:** filter PENDING, IN_PROGRESS, COMPLETED, SKIPPED. Shows bin code, address, priority badge, status.
3. **Task detail:** bin info, photo from current report, map link, last collection time, worker notes.
4. **Verify collection:** photo capture (required), weight, bin condition, note → `POST /tasks/{id}/complete`. Success screen shows "Sent for review".
5. **Shift summary:** completed count, weight, skipped list, pending review count.

## 6. Citizen workflows

1. **Register / log in.** Choose municipality on first use or auto-detect from nearby bin.
2. **Nearby bins map:** browser geolocation or manual location. `GET /api/v1/bins/nearby?lat=&lng=&radius_m=1500`. Returns active public bins with waste type, capacity, fill band (derived band only: LOW / MEDIUM / HIGH / UNKNOWN, or last reported band from configured policy; never raw hidden sensor state). Bin details: code, waste type, address, last update time, fill band.
3. **Submit complaint:** choose category, severity (LOW/MEDIUM/HIGH/CRITICAL; UI defaults to MEDIUM and warns for CRITICAL), description (10–1000 chars), location (auto GPS or map pin or selected bin), photo (optional, one image, ≤ 5 MB, jpg/png/webp). Submit creates complaint SUBMITTED with citizen owner and municipality derived from selected bin → ward → municipality, or from point-in-boundary lookup; if no municipality found, require selecting one.
4. **Track complaint:** timeline shows status history, status notes, and assigned zone (no internal staff personal data except assigned department name? Show status and public note only). Citizen gets notification on each public status change.
5. **History:** list own complaints with status filter and pagination.
6. **Public cleanliness info:** cleanliness summary for the municipality (complaints resolved in last 30 days, bins tracked, collection completion rate for last published period). No personal data.

## 7. Optimization workflow (system)

1. Trigger: Municipal Admin runs optimization for a plan, or creates a reoptimization job for an active route, or starts a simulator experiment.
2. Server validates plan, vehicles, teams, shifts, and bins, computes `input_hash`, saves `optimization_jobs` with status QUEUED, dispatches Celery task.
3. Worker loads data, runs validation, priority scoring, prediction, routing, and feasibility checks. Stores result JSON (draft route payload, excluded bins, explanations) and sets SUCCEEDED or FAILED with a machine-readable error.
4. For production plan jobs, the worker applies the result as draft routes in one transaction. Draft routes are not visible to drivers. Failure leaves the plan unchanged.
5. Notify requester when the job ends. Real-time event `optimization.completed` to the municipality operations channel.

## 8. Simulator experiment workflow (system)

1. Super Admin or Municipal Admin selects an integration instance, experiment name, city profile (from simulator list), plan (scenario names, custom events, seed, max rounds), and algorithm version/settings.
2. Server creates `simulation_experiments` PENDING and queues Celery task. A Redis lock ensures one experiment per simulator instance at a time.
3. Worker starts a simulator run (`POST /api/v1/runs` with `system_name`, plan, `algorithm_version`, `random_seed`), then loops until stop condition:
   - `GET /api/v1/world/snapshot`
   - map snapshot bins/trucks to optimizer entities (fresh mapping each run; simulation IDs never stored as production rows)
   - run optimizer for remaining simulation horizon
   - submit commands (`POST /api/v1/commands`) with `based_on_tick`, `based_on_world_version`, unique `decision_id`, per-command `command_id`/`idempotency_key`
   - call `POST /api/v1/simulation/tick`
   - stop on all bins collected / done / max rounds / conflict or relay error / cancel request
4. Worker finishes run (`POST /api/v1/runs/{run_id}/finish`), fetches run record, stores `simulator_facts`, `evaluator_metrics`, `system_reported`, relay errors, and stop reason in the experiment.
5. User views experiment results and compares raw metrics. No production rows are changed.

## 9. State machines

### 9.1 Route

| From | Event | To | Actor / service |
| --- | --- | --- | --- |
| — | create draft | DRAFT | `routes.manage` |
| DRAFT | optimizer applies result | OPTIMIZED | optimization job |
| DRAFT | validate manual route | OPTIMIZED | `routes.manage` (`POST /routes/{id}/validate`) |
| DRAFT / OPTIMIZED | manual edit | same | `routes.manage` (validated) |
| OPTIMIZED | submit for approval / reoptimization result | PENDING_APPROVAL | `routes.manage` / job |
| PENDING_APPROVAL | approve | APPROVED | `routes.approve` |
| PENDING_APPROVAL | reject | OPTIMIZED | `routes.approve` |
| APPROVED | publish | PUBLISHED | `routes.publish` |
| PUBLISHED | driver starts | IN_PROGRESS | driver `routes.execute` |
| IN_PROGRESS | all tasks terminal | COMPLETED | system/driver |
| DRAFT, OPTIMIZED, PENDING_APPROVAL, APPROVED, PUBLISHED | cancel | CANCELLED | `routes.manage` / `routes.publish` |
| APPROVED, PUBLISHED, IN_PROGRESS | replacement version published | SUPERSEDED | system on new version publish |

Rules: a route cannot return from CANCELLED, COMPLETED, or SUPERSEDED. Published routes are immutable except through replacement versions.

### 9.2 Collection task

| From | Event | To | Notes |
| --- | --- | --- | --- |
| — | route published | PENDING | |
| PENDING | arrive | IN_PROGRESS | driver or worker |
| IN_PROGRESS | complete with record | COMPLETED | one transaction |
| PENDING, IN_PROGRESS | skip | SKIPPED | reason required |
| PENDING, IN_PROGRESS | incident blocks task | FAILED | reason required |
| COMPLETED | record rejected | IN_PROGRESS | supervisor reject |
| PENDING, IN_PROGRESS | route superseded / cancelled | CANCELLED | system |
| SKIPPED, FAILED, COMPLETED | recreate as new version | — | new task row in new route version |

Rule: `collection_records` exists only for COMPLETED attempts; a rejected record remains stored and a new record is created on the next completion (one active record per task attempt, history preserved).

### 9.3 Collection record

PENDING_REVIEW → VERIFIED or REJECTED. VERIFIED and REJECTED are terminal. On REJECTED the linked task returns to IN_PROGRESS (unless the task was cancelled).

### 9.4 Shift

SCHEDULED → ACTIVE → COMPLETED. SCHEDULED or ACTIVE → CANCELLED by `shifts.manage`. Ending a shift requires route COMPLETED/CANCELLED or an explicit override that is audit-logged.

### 9.5 Complaint

| From | To | Allowed role | Required input |
| --- | --- | --- | --- |
| — | SUBMITTED | citizen (`complaints.create`) | category, severity, description, location |
| SUBMITTED | UNDER_REVIEW | `complaints.manage` | — |
| SUBMITTED, UNDER_REVIEW | REJECTED | `complaints.resolve` | reason |
| UNDER_REVIEW | ASSIGNED | `complaints.manage` | assignee in scope |
| ASSIGNED | IN_PROGRESS | `complaints.manage` | — |
| IN_PROGRESS | RESOLVED | `complaints.resolve` | resolution note |
| RESOLVED | CLOSED | `complaints.resolve` | — |
| RESOLVED, CLOSED | UNDER_REVIEW | `complaints.resolve` (municipal admin only) | reopen note |
| ASSIGNED, IN_PROGRESS | UNDER_REVIEW | `complaints.manage` | reassignment |

Every transition inserts `complaint_status_history` and sends a notification to citizen (for public statuses) and assignee.

### 9.6 Incident

OPEN → ACKNOWLEDGED → RESOLVED → CLOSED. OPEN/ACKNOWLEDGED → CLOSED with reason by `incidents.resolve`. Any transition is logged in audit and emits `incident.updated`.

### 9.7 Optimization job and simulation experiment

QUEUED → RUNNING → SUCCEEDED | FAILED | CANCELLED (cancel only from QUEUED/RUNNING). Experiment uses PENDING → RUNNING → COMPLETED | FAILED | CANCELLED.

### 9.8 Vehicle status

AVAILABLE ↔ ASSIGNED (by shift lifecycle), AVAILABLE → MAINTENANCE → AVAILABLE, any → OUT_OF_SERVICE (requires `vehicles.manage`). A vehicle in MAINTENANCE or OUT_OF_SERVICE cannot be assigned to a shift.

### 9.9 User and complaint/incident escalation

Escalation is a flag with timestamp, not a state change: `escalated_at`, `escalated_by`, `escalation_note`.
