# Product Requirements — Smart Waste Management System

## 1. Product summary

Smart Waste Management System (SMS) is a web and mobile-responsive operational platform for municipal waste collection. It connects municipal administrators, zone supervisors, drivers, collection workers, and citizens around one workflow: know bin state, plan and approve collection routes, execute the work, verify it, handle complaints and incidents, and measure results.

The system has its own production decision engine. It does not depend on the simulator to plan real collection work.

## 2. Goals

1. Give each municipality a single operational view of zones, wards, bins, vehicles, teams, shifts, routes, and complaints.
2. Turn bin observations and citizen reports into explainable collection priorities.
3. Produce feasible, capacity-checked collection routes from the real road network.
4. Keep route changes under authorized approval and full audit.
5. Give drivers and workers a simple mobile workflow that survives weak networks.
6. Give citizens a clear complaint path with status tracking.
7. Measure operations with factual analytics and reports.
8. Test and benchmark the optimization engine against the locked City Waste Simulator without mixing production and simulation data.

## 3. Users and roles

Six distinct roles: Super Admin, Municipal Admin, Zone Supervisor, Driver, Collection Worker, Citizen. See [USER_ROLES_AND_PERMISSIONS.md](USER_ROLES_AND_PERMISSIONS.md).

## 4. Functional requirements

### 4.1 Identity and access

- FR-1: Users register, log in, refresh sessions, log out, and recover passwords by email.
- FR-2: Accounts are email-verified before they can perform write actions. Citizens can browse nearby bins before verification.
- FR-3: Each role has a fixed permission set. Permissions are checked on the server for every request.
- FR-4: Municipal data is isolated by municipality, and zone data by assigned zone. Identifier tampering must fail with 403 or 404.
- FR-5: Super Admin creates municipalities and Municipal Admin accounts. Municipal Admin creates staff accounts inside the municipality. Citizens self-register.
- FR-6: Account status can be ACTIVE, INVITED, SUSPENDED, or DISABLED. Suspended or disabled users cannot authenticate.

### 4.2 Organization structure

- FR-7: Super Admin manages municipalities (name, code, state, country, timezone, boundary, status).
- FR-8: Municipal Admin manages zones, wards, and depots inside the municipality.
- FR-9: Every bin, vehicle, team, complaint, incident, plan, and route belongs to exactly one municipality. Wards belong to one zone. Bins and vehicles reference a ward, zone, or depot where applicable. Cross-municipality references are rejected.
- FR-9A: Municipal Admin imports and updates the municipality road network (nodes and segments with distance, travel time, one-way flag, and closed flag). The road network is the production source for route planning.

### 4.3 Bins and sensors

- FR-10: Municipal Admin and Zone Supervisor manage bins: code, name, location, ward, address, location type, waste type, capacity in kg, importance level (1–5), access status, and active/inactive state.
- FR-11: Bins without IoT use manual or worker observations.
- FR-12: Sensors register against a bin. Observations store reading percentage, optional kg, source (SENSOR, WORKER, MANUAL), and quality flags.
- FR-13: Bins can be soft-deleted when they have history. Deleted bins leave routes and history intact.
- FR-14: Nearby bin lookup for citizens uses PostGIS distance on active, public bins.

### 4.4 Fleet, teams, and shifts

- FR-15: Municipal Admin manages vehicles: registration number, type (COMPACTOR, MINI_TRUCK, TIPPER), capacity kg, allowed waste types, home depot, and operational status.
- FR-16: Municipal Admin manages teams per zone: a name, optional team leader, and workers. A worker belongs to at most one active team.
- FR-17: Municipal Admin manages shifts: date, start and end time (UTC in storage, municipality timezone in UI), driver, vehicle, team, and depot.
- FR-18: A driver starts and ends a shift in the app. Starting a shift makes the approved route active.
- FR-19: Vehicle location history comes only from the driver app while a shift is active, or from explicit future device integrations. No location is invented.

### 4.5 Collection planning and routes

- FR-20: Municipal Admin creates a collection plan for a municipality or zone for a service date, selects the area and shift time window, and triggers optimization.
- FR-21: The optimizer reads current valid bin estimates, priorities, vehicle and team availability, the road network, and constraints, then produces draft routes.
- FR-22: A draft route carries a stop order, road path, distance, duration, load estimate, and per-task priority explanation. It must respect capacity, shift time window, vehicle waste compatibility, depot start/end, one-way roads, and blocked roads.
- FR-23: Route lifecycle: DRAFT → OPTIMIZED → PENDING_APPROVAL → APPROVED → PUBLISHED → IN_PROGRESS → COMPLETED, with CANCELLED and SUPERSEDED branches.
- FR-24: Only approved and published routes are visible as assignments to drivers and workers.
- FR-25: Reoptimization creates a new route version. It never mutates a published route in place. A new version needs approval before it replaces an active route.
- FR-26: Tasks are marked IN_PROGRESS, COMPLETED, SKIPPED, FAILED, or CANCELLED. Task completion and collection record creation happen in one database transaction.

### 4.6 Collection execution and verification

- FR-27: Driver screen shows today's assigned vehicle, shift, route, ordered stops, and map navigation. Driver actions: start shift, start route, mark arrival at a stop, skip a stop with a reason, report an incident, and end the shift with a summary. The driver does not mark a collection complete; the collection worker does that.
- FR-28: Worker records each collection with bin, timestamp, weight kg (optional if unknown), photo (required by default, configurable per municipality), notes, and bin condition.
- FR-29: A collection record starts as PENDING_REVIEW. A Zone Supervisor or Municipal Admin verifies or rejects it with a note. Rejection reopens the task for correction.
- FR-30: Skipping a task requires a reason code and note. The reason is visible to supervisors.

### 4.7 Complaints and incidents

- FR-31: Citizens submit complaints with category, severity, description, optional photo, and location (GPS or map pin or bin selection).
- FR-32: Complaint lifecycle: SUBMITTED → UNDER_REVIEW → ASSIGNED → IN_PROGRESS → RESOLVED → CLOSED, plus REJECTED. Every status change writes history and a notification.
- FR-33: Staff can link a complaint to a bin, ward, and assigned user. Open complaints on a bin raise its priority score.
- FR-34: Drivers, workers, and supervisors report incidents: road blockage, vehicle breakdown, bin damage, overflow, access blocked, weather, other. Incidents link to a route, vehicle, or bin where relevant.
- FR-35: Open CRITICAL incidents and road blockages on active routes create a reoptimization trigger.

### 4.8 Notifications, analytics, reports

- FR-36: In-app notifications for assignments, route publication, reoptimization approval requests, complaint updates, task verification, and incident escalation. Delivery uses WebSocket when connected and the notification inbox otherwise.
- FR-37: Dashboards: platform health overview, municipal operational overview, zone overview, fleet overview.
- FR-38: Analytics cover collection completion, overdue bins, complaint volume and resolution time, route distance and duration, and vehicle utilization. All values come from stored data and label the period.
- FR-39: Reports are generated asynchronously as CSV or PDF and stored in S3 with an expiry link.
- FR-40: Audit logs record authentication, permission changes, CRUD on core entities, route approval and publication, reoptimization decisions, complaint status changes, and simulator experiment actions. Audit records are append-only.

### 4.9 Optimization engine

- FR-41: Priority scoring is explainable and returns per-bin component values, weights, and final score (0–100).
- FR-42: Fill prediction uses robust historical rate estimation, EWMA level tracking, time-of-day patterns, and time-to-overflow. Confidence is explicit. No ML in the first release.
- FR-43: Baseline optimizer uses shortest paths (Dijkstra) on the public/real road graph, greedy best-insertion assignment with capacity and time-window constraints, intra-route 2-opt improvement, and deterministic tie-breaks.
- FR-44: Unreachable, incompatible, or infeasible bins are reported in the job result, not silently dropped.
- FR-45: Every optimization result stores algorithm version, weight set, input hash, and per-bin explanation for reproducibility.

### 4.10 Simulator integration

- FR-46: Super Admin registers simulator integration instances (base URL, contract version, deployment mode, credential reference).
- FR-47: An authorized user starts a simulation experiment with a plan (scenario names, custom events, seed, max rounds), city profile, and algorithm version.
- FR-48: SMS drives the simulator run from its adapter: start run, loop snapshot → optimize → commands → tick, finish run. It stores experiment metrics from `simulator_facts`, `evaluator_metrics`, and relay errors.
- FR-49: Experiments are labelled simulation-only. They never write to production bins, routes, vehicles, or tasks.
- FR-50: Experiments can be compared using raw factual metrics only. SMS does not present a composite score or ranking.

### 4.11 Real-time

- FR-51: WebSocket channels deliver vehicle location updates, bin observation updates, task and route progress, new incidents, complaint status changes, and notifications.
- FR-52: Channel access is authorized per subscription. Clients are never subscribed to other municipalities' channels.
- FR-53: Clients deduplicate by `event_id` and resync by REST after disconnect.

## 5. Non-functional requirements

| Area | Requirement |
| --- | --- |
| API | All endpoints under `/api/v1`; JSON; ISO-8601 UTC timestamps; UUID primary keys |
| Performance | P95 read endpoints < 300 ms at 100 concurrent users on staging; list endpoints paginated; PostGIS GiST indexes on geometry columns |
| Optimization | Up to 500 bins and 20 vehicles per plan solved in < 60 s background job |
| Availability | Stateless API and worker containers; PostGIS and Redis are managed services in staging/production |
| Mobile | Field screens usable on 360 px width, 44 px minimum touch targets, offline-tolerant task queue |
| Weak network | Field actions retry with idempotency keys; cached read data shown with a stale marker |
| Security | Server-side authorization on every request; Argon2id; encrypted transport; rate limits; audit logs |
| Privacy | Citizens see only their own complaints; production personal data never leaves to simulator |
| Accessibility | WCAG 2.1 AA for color contrast, labels, focus states, keyboard access |
| Localization | English first; all text in a single translation table for future Odia/Hindi |
| Observability | Structured JSON logs with request ID; `/metrics`; health and readiness checks |

## 6. Constraints

- Simulator is locked and not modified.
- No circular imports between modules; optimizer core has no FastAPI, SQLAlchemy, or Redis imports.
- No production credentials or citizen personal data in simulator requests.
- No microservices in the first release.
- No ML claims until a model is trained, validated, versioned, and monitored.

## 7. Out of scope for the first release

- Native Android/iOS apps.
- Live hardware GPS or IoT gateway firmware.
- Payment or billing for citizens.
- ML forecasting and learned routing.
- Multi-language UI.
- Public API for third parties.
- Automatic truck control or dispatch from the simulator.

## 8. Assumptions

- One municipality deployment can serve many municipalities (multi-tenant by `municipality_id`).
- Default municipality timezone comes from the municipality record; storage is always UTC.
- Email delivery uses a configurable SMTP or transactional email provider. Development logs emails to a local inbox service.
- Image files are stored in an S3-compatible bucket. Local development uses MinIO.
- Municipal admins enter real boundaries and road data; the built-in seed data is demo data.
