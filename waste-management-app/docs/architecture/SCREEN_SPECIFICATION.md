# Screen Specification

Every screen below maps to at least one endpoint in [API_SPECIFICATION.md](API_SPECIFICATION.md). No screen is specified without backend support.

Common rules for all screens:

- **Loading:** skeleton blocks for layout, never a blank page. Buttons show an inline spinner and disable while a mutation runs.
- **Empty:** short message plus the main next action when the role can create data (for example "No bins yet — Add bin").
- **Error:** inline error card with a retry button for reads; toast plus field errors for mutations. `403` shows a permission message, `404` shows "Not found", network errors show an offline banner.
- **Validation:** forms use `react-hook-form` + Zod with the same limits as the backend. Errors show under the field.
- **Mobile:** tables become stacked cards under 768 px. Primary actions stay in a bottom action bar. Touch targets are at least 44 px.
- **URL state:** filters, page, and sort live in query parameters so views can be shared and restored.

## 1. Shared screens

### S-01 Login
- **Purpose:** Authenticate a user.
- **Roles:** public.
- **Components:** email and password fields, show/hide password, submit button, links to Register and Forgot Password.
- **Data:** none.
- **Actions:** submit credentials; store tokens; redirect by role (`/app/dashboard`, `/driver`, `/worker`, `/citizen`).
- **APIs:** `POST /api/v1/auth/login`.
- **States:** loading on submit; error for `401 INVALID_CREDENTIALS` ("Email or password is wrong"), `423 ACCOUNT_SUSPENDED`; lockout message on `429`.
- **Validation:** valid email; password 8–128 chars.
- **Mobile:** single column, full-width controls.
- **Next:** role home.

### S-02 Register
- **Purpose:** Citizen self-registration.
- **Roles:** public.
- **Components:** full name, email, phone (optional), municipality select (optional), password, confirm password, terms checkbox, verify-email notice.
- **APIs:** `GET /api/v1/municipalities/public` (id and name only), `POST /api/v1/auth/register`.
- **Actions:** create account, then go to verify-email screen or login.
- **States:** `409 EMAIL_TAKEN` inline on email; success card "Check your email".
- **Validation:** name 2–120 chars; password ≥ 8 with a letter and a number; phone optional E.164-like 7–15 digits.
- **Mobile:** same single column.
- **Next:** `/login` or `/citizen`.

### S-03 Forgot Password
- **Purpose:** Request a reset link.
- **Roles:** public.
- **APIs:** `POST /api/v1/auth/forgot-password`.
- **States:** always shows "If the email exists, we sent a link."
- **Validation:** valid email.
- **Next:** `/login`.

### S-04 Reset Password
- **Purpose:** Set a new password from an email token.
- **Roles:** public (token in URL).
- **APIs:** `POST /api/v1/auth/reset-password`.
- **States:** invalid or expired token error with link to request a new one.
- **Validation:** password rules; confirmation matches.
- **Next:** `/login`.

### S-05 Profile
- **Purpose:** View and edit own details and change password.
- **Roles:** all authenticated.
- **Components:** avatar initials, name, email, phone, role badge, municipality/zone, password change form, active session/logout button.
- **APIs:** `GET /api/v1/auth/me`, `PATCH /api/v1/users/me`, `POST /api/v1/users/me/change-password`, `POST /api/v1/auth/logout`.
- **Validation:** same as registration; current password required for change.
- **Mobile:** card layout; bottom save button.
- **Next:** back.

### S-06 Notifications
- **Purpose:** Inbox of alerts and updates.
- **Roles:** all authenticated.
- **Components:** filter tabs All / Unread, list items with type icon, title, body, relative time, mark-read action, "Mark all read".
- **APIs:** `GET /api/v1/notifications`, `POST /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/read-all`.
- **Realtime:** `user:{user_id}:notifications` pushes new items.
- **States:** empty "You have no notifications."
- **Mobile:** full-screen list; tap opens the linked screen.
- **Next:** linked entity screen.

### S-07 Settings
- **Purpose:** Client UI preferences.
- **Roles:** all authenticated.
- **Components:** theme (light/dark/system), map layer defaults, notification sound toggle. Stored in local storage per user; no server API in v1.
- **Mobile:** list with switches.
- **Next:** none.

### S-08 Help and Support
- **Purpose:** Explain roles, contact support, show app version.
- **Roles:** all authenticated and public.
- **Components:** static FAQ, support email from build config, app version, offline status.
- **APIs:** `GET /api/v1/health`.
- **Next:** none.

## 2. Administrative screens

### S-10 Platform Dashboard
- **Purpose:** Platform-wide overview for Super Admin.
- **Roles:** `super_admin`.
- **Components:** KPI cards (municipalities, active admins, active experiments, open critical incidents), municipality list, simulator instance status, recent platform audit entries, links to Organizations, Integrations, Audit Logs.
- **APIs:** `GET /api/v1/analytics/platform-overview`, `GET /api/v1/audit-logs?scope=platform&page_size=10`.
- **States:** empty when no municipalities exist, with "Add municipality" call to action.
- **Mobile:** KPI cards in a 2-column grid; lists stacked.
- **Next:** S-12, S-29, S-31, S-25.

### S-11 Municipal Dashboard
- **Purpose:** Daily operational overview for Municipal Admin and Zone Supervisor.
- **Roles:** `municipal_admin`, `zone_supervisor` (zone scope).
- **Components:** KPI cards (bins tracked, bins high fill, routes active, stops done/total, open complaints, open incidents), today's routes progress list, bins needing attention, recent complaints, quick actions (New plan, Live map).
- **APIs:** `GET /api/v1/analytics/overview`, `GET /api/v1/routes?status=IN_PROGRESS&date=today`, `GET /api/v1/bins?attention=true`, `GET /api/v1/complaints?status=SUBMITTED,UNDER_REVIEW&page_size=5`.
- **Mobile:** cards stack; quick actions in a 2×2 grid.
- **Next:** S-17, S-18, S-20, S-21, S-22.

### S-12 User Management
- **Purpose:** List and manage users in scope.
- **Roles:** `super_admin` (all), `municipal_admin` (own municipality), `zone_supervisor` (read zone staff).
- **Components:** filters (role, status, zone, search), table (name, email, role, zone, status, last login), create user modal (staff roles), user detail drawer (profile, driver/worker details, role edit, suspend/reactivate, resend invite).
- **APIs:** `GET /api/v1/users`, `POST /api/v1/users`, `GET /api/v1/users/{id}`, `PATCH /api/v1/users/{id}`, `POST /api/v1/users/{id}/resend-invite`, `POST /api/v1/users/{id}/suspend`, `POST /api/v1/users/{id}/activate`.
- **Actions:** create staff, edit, assign zone (supervisor), suspend, activate.
- **Validation:** unique email; driver needs license number; zone required for supervisor; role choices limited by caller.
- **States:** empty "No users match these filters."
- **Mobile:** stacked user cards with actions in an overflow menu.
- **Next:** S-15, S-16 (after creating driver/worker).

### S-13 Organization Management
- **Purpose:** Platform municipality registry.
- **Roles:** `super_admin`.
- **Components:** municipality cards/table (name, code, state, zones count, status), create/edit modal (name, code, state, country, timezone, boundary upload GeoJSON polygon optional), create first Municipal Admin inline, suspend toggle.
- **APIs:** `GET /api/v1/municipalities`, `POST /api/v1/municipalities`, `GET /api/v1/municipalities/{id}`, `PATCH /api/v1/municipalities/{id}`.
- **Validation:** code uppercase alphanumeric 2–12; unique code; timezone IANA name; boundary must be valid Polygon/MultiPolygon.
- **States:** empty "No municipalities yet."
- **Mobile:** card list; modal becomes full-screen sheet.
- **Next:** S-14, S-12.

### S-14 Ward and Zone Management
- **Purpose:** Manage zones, wards, depots, and the road network.
- **Roles:** `municipal_admin`; `zone_supervisor` read; super admin read.
- **Components:** four tabs (Zones, Wards, Depots, Road Network), map preview on the right, table with names and counts, add/edit drawer with map geometry or point picker, depot status toggle; Road Network tab has upload JSON bundle (nodes + segments), preview map, segment count summary, and warnings.
- **APIs:** `GET/POST /api/v1/zones`, `GET/PATCH/DELETE /api/v1/zones/{id}`, same for `/api/v1/wards`, `GET/POST/PATCH /api/v1/depots`, `GET /api/v1/municipalities/{id}`, `GET /api/v1/roads`, `POST /api/v1/roads/import`.
- **Validation:** unique code per municipality; ward requires zone; depot point inside municipality boundary warning only; road bundle nodes and segments valid, connected warning when graph has isolated nodes; cannot delete zone with wards (409 `ZONE_HAS_WARDS`), cannot delete ward with active bins (409 `WARD_HAS_BINS`).
- **States:** empty road network shows "Import a road network before running optimization"; import success summary with counts.
- **States:** no zones yet prompt; map fallback to list when tiles fail.
- **Mobile:** tabs and cards; map below list.
- **Next:** S-16, S-18.

### S-15 Bin Management
- **Purpose:** Register and monitor bins.
- **Roles:** `municipal_admin`, `zone_supervisor` (manage in zone); read-only for super admin.
- **Components:** filter bar (zone, ward, status, waste type, fill band, attention, search), table/cards (code, name, ward, fill estimate/last reading, access, status), map view toggle with bin markers, create/edit drawer (fields below), bin detail drawer (recent observations chart, linked complaints, collection history).
- **APIs:** `GET /api/v1/bins`, `POST /api/v1/bins`, `GET /api/v1/bins/{id}`, `PATCH /api/v1/bins/{id}`, `DELETE /api/v1/bins/{id}`, `GET /api/v1/bins/{id}/observations`.
- **Data:** bin fields, last observation time and reading, active complaint count.
- **Validation:** code unique per municipality; ward required; capacity > 0; importance 1–5; lat/lng valid; IoT true requires sensor on create or a pending sensor prompt.
- **States:** empty list; "No observations yet"; chart empty state.
- **Mobile:** cards; map toggle; detail as bottom sheet.
- **Next:** S-29 (priority detail in optimization results), S-20.

### S-16 Vehicle Management
- **Purpose:** Manage fleet.
- **Roles:** `municipal_admin` (manage), `zone_supervisor`/`super_admin` read.
- **Components:** filter (type, status, depot), table (registration, type, capacity, allowed waste, status, assigned driver today), create/edit drawer, vehicle detail with recent location history list and last seen time.
- **APIs:** `GET/POST /api/v1/vehicles`, `GET/PATCH /api/v1/vehicles/{id}`, `GET /api/v1/vehicles/{id}/location-history`.
- **Validation:** registration unique per municipality; capacity > 0; at least one allowed waste type; status changes to MAINTENANCE/OUT_OF_SERVICE require note.
- **States:** empty "No vehicles yet."; no location history "Location is only recorded from the driver app during an active shift."
- **Mobile:** cards.
- **Next:** S-15 teams.

### S-17 Team Management
- **Purpose:** Create teams of workers by zone.
- **Roles:** `municipal_admin` (manage), `zone_supervisor` read.
- **Components:** zone filter, team cards (name, zone, leader, member avatars), team detail with add/remove member search, leader select.
- **APIs:** `GET/POST /api/v1/teams`, `GET/PATCH/DELETE /api/v1/teams/{id}`, `POST /api/v1/teams/{id}/members`, `DELETE /api/v1/teams/{id}/members/{worker_id}`.
- **Validation:** team name unique per zone; worker must belong to a working account in the same municipality; worker cannot be in two active teams (409 `WORKER_IN_OTHER_TEAM`).
- **States:** empty teams prompt; empty member list.
- **Mobile:** cards; member add as bottom sheet.
- **Next:** S-18.

### S-18 Collection Scheduling
- **Purpose:** Create collection plans and shifts.
- **Roles:** `municipal_admin`.
- **Components:** tabs (Plans, Shifts). Plans table: name, date, zone, wards, status, routes count; create plan drawer (name, service date, time window, zone, wards) with bin count preview. Shifts table: date, driver, vehicle, team, window, status; create shift drawer (date, start/end local time, driver, vehicle, team, depot).
- **APIs:** `GET/POST /api/v1/collection-plans`, `GET/PATCH /api/v1/collection-plans/{id}`, `GET/POST /api/v1/shifts`, `GET/PATCH /api/v1/shifts/{id}`, `GET /api/v1/users?role=driver`, `GET /api/v1/vehicles?status=AVAILABLE`, `GET /api/v1/teams`, `GET /api/v1/depots`.
- **Validation:** end > start and ≤ 16 h; driver/vehicle/team free in the time window (409 `SHIFT_CONFLICT`); vehicle status not MAINTENANCE/OUT_OF_SERVICE; plan date not in the past unless municipal admin confirms (allowed with warning); at least one ward.
- **States:** empty plans/shifts; no available drivers message with link to S-12.
- **Mobile:** tabs; forms full screen.
- **Next:** S-19, S-20.

### S-19 Route Optimization
- **Purpose:** Run optimization for a plan or active route and review draft routes.
- **Roles:** `municipal_admin`; `zone_supervisor` read.
- **Components:** plan header, settings panel (weight overrides for the run, max shift duration, service minutes, algorithm version label), Run button, job progress banner, route preview cards, map with draft routes, excluded bins panel with reasons, priority explanation drawer per bin (components, weights, final score, confidence flag), manual edit tools (remove bin, drag stop order) for draft routes, Submit for approval action per route (assign driver, vehicle, team, shift).
- **APIs:** `POST /api/v1/optimization-jobs` with `{kind:"PLAN", plan_id, settings}`, `GET /api/v1/optimization-jobs/{id}`, `GET /api/v1/collection-plans/{id}`, `GET /api/v1/routes?plan_id=`, `PATCH /api/v1/routes/{id}` (manual adjust), `POST /api/v1/routes/{id}/validate` (manual draft), `POST /api/v1/routes/{id}/submit-approval`.
- **Realtime:** `municipality:{id}:operations` events `optimization.updated`.
- **Validation:** route must have full assignment before submit; manual reorder runs server feasibility check and returns warnings or 409 `ROUTE_INFEASIBLE`.
- **States:** no routes yet prompt; job failed shows error code and retry; long run shows progress and keeps the page usable.
- **Mobile:** read review; editing disabled with message "Use a larger screen to edit routes." Approve action is on a desktop-first screen; mobile can view.
- **Next:** S-20, S-21.

### S-20 Route Approval
- **Purpose:** Review and approve, reject, publish, or supersede a route version.
- **Roles:** `municipal_admin` (approve, publish); `zone_supervisor` read.
- **Components:** route header (status chip, version, driver, vehicle, team, shift window), summary cards (stops, distance, duration, load vs capacity, waste compatibility), route map with ordered numbered stops, stop table (order, bin, priority score, window, status), warnings list, excluded bins, explanation panel, approval bar (Approve, Reject with note, Publish, Cancel), version comparison when `parent_route_id` exists (added/removed stops, delta distance/time/load).
- **APIs:** `GET /api/v1/routes/{id}`, `POST /api/v1/routes/{id}/approve`, `POST /api/v1/routes/{id}/reject`, `POST /api/v1/routes/{id}/publish`, `POST /api/v1/routes/{id}/cancel`, `GET /api/v1/routes/{id}/versions`.
- **Validation:** reject/cancel note required (5–500 chars); publish requires linked shift and all tasks PENDING; approve blocked if route infeasible (409 `ROUTE_INFEASIBLE`).
- **States:** not pending approval hides approve actions; publish disabled with reason until shift exists.
- **Mobile:** map and summary read-only; approval actions require screen ≥ 768 px to avoid mistakes.
- **Next:** S-21 on publish.

### S-21 Live Operations Map
- **Purpose:** Monitor active routes, vehicles, tasks, incidents, complaints.
- **Roles:** `municipal_admin`, `zone_supervisor` (zone).
- **Components:** full-height map with layered markers (depots, bins, vehicles, incidents, complaints), layer toggles, left panel (active routes list with progress bar, vehicle last-update time), right detail drawer (route/vehicle/bin details), incident alert banner with "Reoptimize" action, connection status badge (live / reconnecting / offline).
- **APIs:** `GET /api/v1/routes?status=IN_PROGRESS`, `GET /api/v1/incidents?status=OPEN,ACKNOWLEDGED`, `GET /api/v1/vehicles?active=true`, initial snapshot of bins; realtime WS `/api/v1/ws`.
- **Realtime events:** `vehicle.location.updated`, `task.updated`, `route.updated`, `incident.created`, `incident.updated`, `bin.observation.created`, `complaint.updated`.
- **States:** no active routes message; reconnect banner; stale marker rule: vehicle marker turns hollow and shows "Last seen HH:MM" when older than 3 minutes.
- **Validation:** none on view.
- **Mobile:** map full screen, panels as bottom sheets; live updates supported.
- **Next:** S-20, S-22, S-23.

### S-22 Collection History
- **Purpose:** Browse completed/pending collection records and tasks.
- **Roles:** `municipal_admin`, `zone_supervisor`; worker sees own team records.
- **Components:** filters (date range, zone, route, worker, bin search, verification status), table (bin, route, worker, time, weight, photo thumbnail, verification), record detail drawer with photo viewer, map pin, linked task and route, verify/reject actions for verifiers.
- **APIs:** `GET /api/v1/collection-records`, `GET /api/v1/collection-records/{id}`, `POST /api/v1/collection-records/{id}/verify`, `POST /api/v1/collection-records/{id}/reject`.
- **Validation:** reject note required.
- **States:** empty range message; missing photo shows placeholder labelled "No photo".
- **Mobile:** card list; photo full-screen on tap.
- **Next:** S-21.

### S-23 Complaint Management
- **Purpose:** Triage and resolve citizen complaints.
- **Roles:** `municipal_admin`, `zone_supervisor` (zone).
- **Components:** filters (status, severity, category, ward, date, assigned, search), table/cards, complaint detail (description, photo, map pin, linked bin/ward, citizen display name, timeline, comments), action panel (change status, assign user, reject with reason, resolve note, escalate).
- **APIs:** `GET /api/v1/complaints`, `GET /api/v1/complaints/{id}`, `PATCH /api/v1/complaints/{id}`, `POST /api/v1/complaints/{id}/assign`, `POST /api/v1/complaints/{id}/status`, `POST /api/v1/complaints/{id}/escalate`.
- **Validation:** transitions follow section 9.5 of workflows; reason/note required for reject, resolve, reopen.
- **States:** empty queue "No complaints match these filters."
- **Mobile:** cards; detail full screen with actions in bottom bar.
- **Next:** S-15 (bin), S-21.

### S-24 Incident Management
- **Purpose:** Track and resolve operational incidents.
- **Roles:** `municipal_admin`, `zone_supervisor`; driver/worker see own reported incidents.
- **Components:** filters (status, type, severity, route, date), incident list, detail (type, severity, reporter, linked route/vehicle/bin, location, photo, timeline), actions (Acknowledge, Resolve with note, Close, Escalate, Reoptimize route if active route affected).
- **APIs:** `GET /api/v1/incidents`, `GET /api/v1/incidents/{id}`, `POST /api/v1/incidents/{id}/acknowledge`, `POST /api/v1/incidents/{id}/resolve`, `POST /api/v1/incidents/{id}/close`, `POST /api/v1/incidents/{id}/escalate`.
- **States:** empty list; resolved incident has no action except close.
- **Mobile:** cards; detail full screen.
- **Next:** S-19 (reoptimize).

### S-25 Analytics
- **Purpose:** Operational analytics with explicit periods.
- **Roles:** `municipal_admin`, `zone_supervisor` (zone).
- **Components:** period selector, zone filter, tabs Overview / Collection / Complaints / Fleet; KPI cards with previous-period comparison; charts: collections per day, average fill band distribution, complaint volume by category and status, resolution time trend, route distance and duration per day, vehicle utilization; data table export link.
- **APIs:** `GET /api/v1/analytics/overview`, `/analytics/collection`, `/analytics/complaints`, `/analytics/fleet` with `from`, `to`, `zone_id`.
- **States:** charts show "No data for this period"; comparisons hidden when previous period has no data.
- **Mobile:** tabs scroll horizontally; charts stack.
- **Next:** S-26.

### S-26 Reports
- **Purpose:** Generate and download reports.
- **Roles:** `municipal_admin` (generate), `zone_supervisor` (read/download).
- **Components:** report type select (daily operations, collection summary, complaint summary, route performance), date range, format CSV or PDF, generate button, jobs table with status, download button when ready.
- **APIs:** `GET /api/v1/reports`, `POST /api/v1/reports`, `GET /api/v1/reports/{id}`, `GET /api/v1/reports/{id}/download`.
- **States:** QUEUED/RUNNING shows spinner; FAILED shows error and retry; download link expires after 24 h.
- **Mobile:** list and download.
- **Next:** none.

### S-27 Audit Logs
- **Purpose:** Read append-only audit trail.
- **Roles:** `super_admin` (all), `municipal_admin` (own municipality).
- **Components:** filters (date range, action, entity type, actor, municipality for super admin), table (time, actor, role, action, entity, municipality, IP), detail drawer with before/after JSON diff.
- **APIs:** `GET /api/v1/audit-logs`.
- **States:** empty range message; audit logs cannot be edited or deleted.
- **Mobile:** cards; JSON diff collapsible.
- **Next:** none.

### S-28 Simulator Integrations
- **Purpose:** Configure simulator instances and view connection metadata.
- **Roles:** `super_admin` (manage), `municipal_admin` (read own visible instances).
- **Components:** instance list (name, base URL, contract version, deployment mode, status), create/edit form (name, base URL, contract version from simulator `/api/v1/meta`, deployment mode local/shared, credential reference name, timeout), Test connection button showing simulator version and contract version, experiment history link.
- **APIs:** `GET/POST /api/v1/integrations/simulator-instances`, `GET/PATCH/DELETE /api/v1/integrations/simulator-instances/{id}`, `POST /api/v1/integrations/simulator-instances/{id}/test`.
- **Validation:** base URL must be https, or http only for loopback in `local` mode and for allowlisted hosts; contract version must match `1.0`; secret value never shown or stored in this form.
- **States:** no instances "Add a simulator instance"; connection failure shows sanitized message.
- **Mobile:** cards; form full screen.
- **Next:** S-29.

### S-29 Simulator Experiments
- **Purpose:** Run and compare simulator experiments.
- **Roles:** `super_admin`, `municipal_admin`.
- **Components:** experiment list (name, status, algorithm version, created by, duration), create form (instance, name, city profile picker loaded from simulator, scenario multi-select from simulator library, custom events JSON editor with schema check, seed, max rounds, algorithm settings), progress view (status, current round, stop reason, relay errors), result view (simulator facts, evaluator metrics, system reported metrics, timeline download, link to local run bundle), compare picker (two or more experiments → side-by-side factual metric table).
- **APIs:** `GET /api/v1/integrations/simulator-instances/{id}/profiles` (adapter read), `GET .../scenarios`, `GET/POST /api/v1/simulator-experiments`, `GET /api/v1/simulator-experiments/{id}`, `POST /api/v1/simulator-experiments/{id}/cancel`, `GET /api/v1/simulator-experiments/{id}/results`, `POST /api/v1/simulator-experiments/compare`.
- **Realtime:** `user:{user_id}:notifications` and `municipality:{id}:operations` events `experiment.updated`.
- **States:** no experiments yet; queued shows "Waiting for the simulator"; failed shows stop reason and errors; no score or ranking is shown, only raw facts side by side.
- **Validation:** max rounds 1–1000; seed string 1–64 chars; scenario selection or custom events required; custom events validated by the simulator validation endpoint through the adapter before the experiment starts.
- **Mobile:** read-only result view; create form usable on tablet and desktop.
- **Next:** none.

## 3. Field-operation screens

Field screens use large controls, minimal typing, and offline-tolerant mutations. Each mutation uses a client UUID as `Idempotency-Key`.

### S-40 Driver Home
- **Purpose:** Driver's daily starting point.
- **Roles:** `driver`.
- **Components:** shift card (time window, vehicle, team, route version, status), big primary button (Start shift / Start route / Continue route / End shift), today's progress summary, report incident button, notification bell.
- **APIs:** `GET /api/v1/shifts?mine=true&date=today`, `GET /api/v1/routes/{id}`, `POST /api/v1/shifts/{id}/start`, `POST /api/v1/routes/{id}/start`, `POST /api/v1/shifts/{id}/end`.
- **States:** no shift today message; start-shift errors explained in plain words (too early, too late, vehicle not assigned, location off notice).
- **Mobile:** primary target; bottom navigation (Home, Route, Incident, Profile).
- **Next:** S-41, S-42, S-45.

### S-41 Assigned Vehicle
- **Purpose:** Show vehicle details and status for the shift.
- **Roles:** `driver`.
- **Components:** registration, type, capacity, current load (estimated from completed stops' recorded kg), allowed waste types, vehicle status, "Report breakdown" button.
- **APIs:** `GET /api/v1/vehicles/{id}`, `POST /api/v1/incidents` (VEHICLE_BREAKDOWN).
- **States:** no vehicle message.
- **Mobile:** card.
- **Next:** S-45.

### S-42 Daily Route
- **Purpose:** Ordered stop list for the active route.
- **Roles:** `driver`, `collection_worker` (read same route).
- **Components:** route header (version, status), progress bar, stop list (order, bin code, address, priority badge, status), current stop highlight, buttons (Navigate, Arrived, Skip), legend.
- **APIs:** `GET /api/v1/routes/{id}`, `GET /api/v1/tasks?route_id=`, `POST /api/v1/tasks/{id}/start`, `POST /api/v1/tasks/{id}/skip`.
- **Realtime:** `route:{id}:progress` updates stop statuses.
- **States:** route not published/approved message; superseded route shows "Route updated — open the new version" banner.
- **Mobile:** list; current stop pinned at top.
- **Next:** S-43, S-44.

### S-43 Navigation
- **Purpose:** Guide driver to the current stop.
- **Roles:** `driver`.
- **Components:** full-screen map with route polyline and next stop marker, distance and ETA, "Open in Maps" link, "Arrived" button, road blockage shortcut, location-off banner.
- **APIs:** `GET /api/v1/routes/{id}` (road path and geometry from route/task payload), device geolocation, `POST /api/v1/vehicles/{id}/location` while shift active (throttled to one update per 15 s and on significant move).
- **States:** no location permission shows manual navigation mode with map and distances only.
- **Mobile:** primary target; large buttons; wake-lock optional.
- **Next:** S-44.

### S-44 Collection-Point Details
- **Purpose:** Details for one stop before collection.
- **Roles:** `driver`, `collection_worker`.
- **Components:** bin code, name, address, waste type, capacity, last reading band and time, access status, open complaint count, map snippet, buttons (Arrived / Skip / Verify collection for worker).
- **APIs:** `GET /api/v1/tasks/{id}`, `GET /api/v1/bins/{id}`.
- **States:** bin inaccessible message with Skip shortcut.
- **Mobile:** card; bottom action bar.
- **Next:** S-46, S-45.

### S-45 Incident Reporting
- **Purpose:** Report road blockage, breakdown, or bin issue.
- **Roles:** `driver`, `collection_worker`, `zone_supervisor`, `municipal_admin`.
- **Components:** type select, severity, description, photo capture (optional), location auto-fill with map correction, linked route/vehicle/bin auto-filled, submit button.
- **APIs:** `POST /api/v1/uploads/images`, `POST /api/v1/incidents`.
- **Validation:** type and severity required; description 5–500 chars; location required for ROAD_BLOCKAGE and BIN_DAMAGE.
- **States:** offline queues the report locally and shows "Will send when online".
- **Mobile:** bottom-sheet form; large inputs.
- **Next:** back.

### S-46 Worker Home
- **Purpose:** Worker's daily starting point.
- **Roles:** `collection_worker`.
- **Components:** today's shift card (team, vehicle, route version), progress ring (done/total), next task card with "Open task", report incident button.
- **APIs:** `GET /api/v1/shifts?mine=true&date=today`, `GET /api/v1/tasks?mine=true&status=PENDING,IN_PROGRESS&page_size=1`.
- **States:** no shift message.
- **Mobile:** bottom navigation (Home, Tasks, Incident, Profile).
- **Next:** S-47.

### S-47 Assigned Tasks
- **Purpose:** List tasks assigned to the worker's team.
- **Roles:** `collection_worker`.
- **Components:** filter chips (Pending, In progress, Completed, Skipped), task cards (bin code, address, status, priority badge), pull-to-refresh indicator.
- **APIs:** `GET /api/v1/tasks?mine=true`.
- **States:** empty "No tasks assigned for this shift."
- **Mobile:** card list; cached for offline view.
- **Next:** S-48.

### S-48 Collection Verification
- **Purpose:** Record collection details for a task.
- **Roles:** `collection_worker`.
- **Components:** bin summary, photo section (S-49), weight kg input (optional), bin condition select (OK, OVERFLOW, DAMAGED, BLOCKED), note, Submit button.
- **APIs:** `POST /api/v1/uploads/images`, `POST /api/v1/tasks/{id}/complete`.
- **Validation:** photo required when municipality setting `require_collection_photo` is true; weight 0–2000 kg; if condition DAMAGED or BLOCKED a note is required; server rejects duplicate completion with 409 and returns the existing record.
- **States:** offline stores the submission in the queue and shows a "Pending sync" badge.
- **Mobile:** primary target; camera capture button large.
- **Next:** S-42 on success.

### S-49 Photograph Capture
- **Purpose:** Capture or choose one image.
- **Roles:** `collection_worker`, `driver`, `citizen`.
- **Components:** camera input, file picker, preview, retake, remove, upload progress.
- **APIs:** `POST /api/v1/uploads/images`.
- **Validation:** JPEG/PNG/WebP only; max 5 MB; image re-encoded on server (EXIF stripped); one image per complaint or record.
- **States:** upload error with retry; offline keep local blob and upload later.
- **Mobile:** uses native camera.
- **Next:** returns to calling screen with `object_key`.

### S-50 Shift Summary
- **Purpose:** End-of-shift summary for worker and driver.
- **Roles:** `collection_worker`, `driver`.
- **Components:** stops completed/skipped/cancelled, total weight recorded, pending reviews, duration, share? no export; end shift button for driver.
- **APIs:** `GET /api/v1/shifts/{id}` (includes summary counters), `POST /api/v1/shifts/{id}/end`.
- **States:** pending reviews listed with count.
- **Mobile:** card + list.
- **Next:** S-40/S-46.

## 4. Citizen screens

### S-60 Citizen Dashboard
- **Purpose:** Home for citizens.
- **Roles:** `citizen`.
- **Components:** greeting, nearest bin card, Submit complaint button, active complaints summary (counts), public cleanliness summary card, recent notifications.
- **APIs:** `GET /api/v1/complaints?mine=true&page_size=3`, `GET /api/v1/public/cleanliness-summary?municipality_id=`, `GET /api/v1/notifications?page_size=3`.
- **States:** no complaints yet prompt.
- **Mobile:** cards; bottom navigation (Home, Bins, Complaints, Profile).
- **Next:** S-61, S-63, S-64.

### S-61 Nearby Bins Map
- **Purpose:** Find public bins near the citizen.
- **Roles:** `citizen` and public (unauthenticated view allowed for map and bin details only).
- **Components:** map with bin markers colored by fill band, search/use-my-location button, radius selector (500 m / 1 km / 2 km), list of bins sorted by distance.
- **APIs:** `GET /api/v1/bins/nearby?lat=&lng=&radius_m=`.
- **States:** location denied shows manual map center; no bins message "No public bins in this area."
- **Mobile:** map with bottom sheet list.
- **Next:** S-62.

### S-62 Bin Details
- **Purpose:** Show one public bin.
- **Roles:** citizen and public.
- **Components:** code, name, waste type, address, capacity, fill band with last update time, map snippet, "Report an issue" button.
- **APIs:** `GET /api/v1/bins/{id}` (public field set).
- **States:** unknown fill shows "No recent data".
- **Mobile:** card.
- **Next:** S-63 with bin pre-selected.

### S-63 Complaint Submission
- **Purpose:** Submit a new complaint.
- **Roles:** `citizen`.
- **Components:** category select, severity select, description, location picker (auto GPS / map pin / choose nearby bin), photo upload (S-49), submit.
- **APIs:** `POST /api/v1/uploads/images`, `POST /api/v1/complaints`.
- **Validation:** category and severity required; description 10–1000 chars; location required; photo optional; email must be verified; one submission per click with stable `Idempotency-Key`.
- **States:** success screen with complaint reference and link to tracking; error preserved inputs.
- **Mobile:** single-column; large bottom submit button.
- **Next:** S-65.

### S-64 Complaint History
- **Purpose:** List own complaints.
- **Roles:** `citizen`.
- **Components:** status filter chips, complaint cards (category, severity, reference, status chip, created date), pagination.
- **APIs:** `GET /api/v1/complaints?mine=true`.
- **States:** empty "You have not submitted any complaints yet" with Submit button.
- **Mobile:** cards.
- **Next:** S-65.

### S-65 Complaint Tracking
- **Purpose:** Track one complaint.
- **Roles:** `citizen` (own), staff (same data plus internal tools on S-23).
- **Components:** header (reference, category, severity, status chip), description, photo, map pin, status timeline with public notes, notification toggle (in-app only in v1).
- **APIs:** `GET /api/v1/complaints/{id}`.
- **Realtime:** `user:{id}:notifications` triggers refetch.
- **States:** not found/other user's complaint shows generic "Complaint not found".
- **Mobile:** cards; timeline vertical.
- **Next:** S-64.

### S-70 Access Denied and Not Found
- **Purpose:** Generic fallback screens.
- **Roles:** all.
- **Components:** short message, link to role home.
- **APIs:** none.
- **Next:** role home.
