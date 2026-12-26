# Backend Architecture

## 1. Shape

One FastAPI application (`backend/app/`) with a shared kernel (`app/core/`), vertical feature modules (`app/modules/`), a pure optimization package (`app/optimizer/`), a simulator HTTP adapter (`app/integrations/simulator/`), a realtime package (`app/realtime/`), and Celery workers (`app/workers/`).

Dependency rules:

- `app/core/` imports only from `app/core/` and third-party libraries.
- `app/optimizer/` imports only the Python standard library. No FastAPI, SQLAlchemy, Redis, or settings.
- `app/integrations/simulator/` imports `httpx`, `pydantic`, and stdlib only. No SQLAlchemy models, no FastAPI.
- Modules import `app/core/` and `app/optimizer/` and may call another module's `service.py` public functions. Modules never import another module's `router.py` or `models.py`.
- Cross-module side effects use domain events in `app/core/events.py` or explicit service calls. No circular imports.
- Routers depend on services. Services depend on repositories and other services. Repositories hold SQLAlchemy queries only.
- Every table has exactly one owning module. Other modules read through the owner's service.

Standard module layout:

```
app/modules/<module>/
├── __init__.py
├── router.py        HTTP routes (thin: auth deps, schema validation, call service)
├── schemas.py       Pydantic request/response models
├── models.py        SQLAlchemy ORM models owned by this module
├── service.py       Business rules and transactions
├── repository.py    Query helpers (only when queries are complex)
├── events.py        Domain event names and payload builders (optional)
└── tasks.py         Celery tasks owned by this module (optional)
```

Shared kernel (`app/core/`):

| File | Job |
| --- | --- |
| `config.py` | Pydantic Settings from env; no secrets logged |
| `db.py` | Async engine, session factory, `get_db` dependency |
| `redis.py` | Redis client and lock helpers |
| `security.py` | Argon2id hashing, JWT encode/decode, random tokens, hashing refresh tokens |
| `deps.py` | `get_current_user`, `require_permission`, `get_scope` |
| `permissions.py` | Permission code constants and role defaults |
| `scope.py` | `scope_filter(user, model)`, `assert_can_access(user, obj)` |
| `errors.py` | `AppError` hierarchy and exception handlers, error response envelope |
| `pagination.py` | Page params, `Page[T]` envelope, sorting whitelist |
| `events.py` | In-process event bus + post-commit hooks + Redis publisher |
| `storage.py` | S3 client, presign, image validation and re-encode |
| `rate_limit.py` | Redis fixed-window limiter dependency |
| `logging.py` | JSON structured logging, request ID middleware |
| `clock.py` | `utcnow()` wrapper for testability |

## 2. Modules

Each module lists: responsibility, models, services, routers, events, integrations.

### 2.1 Authentication (`app/modules/auth/` — router and service only)
- **Responsibility:** login, refresh, logout, registration, email verification, password reset, invite acceptance, current user endpoint.
- **Models:** uses identity models (`users`, `refresh_tokens`, `email_tokens`? Email tokens stored in Redis with TTL, no table).
- **Services:** `AuthService.login`, `refresh`, `logout`, `register_citizen`, `request_password_reset`, `reset_password`, `verify_email`, `accept_invite`.
- **Routers:** `/api/v1/auth/*`.
- **Events:** `user.registered`, `user.logged_in`, `user.password_reset`.
- **Integrations:** email sender interface `EmailSender` (SMTP or provider API; console backend in dev).

### 2.2 Authorization (`app/core/permissions.py`, `scope.py`)
- **Responsibility:** permission constants, role defaults, per-request permission check, scope filters, object access assertion.
- **Not a module:** logic lives in `app/core/`; role/permission management endpoints live in identity module.
- **Events:** `role.permissions_updated` invalidates permission cache.

### 2.3 Identity and users (`app/modules/identity/`)
- **Responsibility:** users, roles, permissions, role-permission mapping, user lifecycle, profiles, notification preferences (client-side in v1).
- **Models:** `users`, `roles`, `permissions`, `user_roles`, `role_permissions`, `refresh_tokens`.
- **Services:** `UserService` (create staff, list scoped, update, suspend, activate, resend invite), `RoleService` (list, update permissions for super admin), `ProfileService`.
- **Routers:** `/api/v1/users/*`, `/api/v1/roles/*`, `/api/v1/auth/me` delegated to auth router.
- **Events:** `user.invited`, `user.suspended`, `role.changed`.
- **Integrations:** email sender.

### 2.4 Organizations (`app/modules/organizations/`)
- **Responsibility:** municipalities, zones, wards, depots; boundary validation; public municipality list.
- **Models:** `municipalities`, `zones`, `wards`, `depots`.
- **Services:** `MunicipalityService`, `ZoneService`, `WardService`, `DepotService`, `BoundaryValidator` (Shapely, optional PostGIS check).
- **Routers:** `/api/v1/municipalities/*`, `/api/v1/zones/*`, `/api/v1/wards/*`, `/api/v1/depots/*`, `/api/v1/municipalities/public`.
- **Events:** `municipality.created`, `zone.created`, `ward.created`.
- **Integrations:** audit module.
- **Validation:** point-in-boundary helper used by bins, complaints, incidents.

### 2.5 Bins and roads (`app/modules/infrastructure/`)
- **Responsibility:** bin registry, public nearby lookup, fill bands for public view, last observation summary, bin attention flags; municipality road network nodes and segments, road import validation.
- **Models:** `bins`, `road_nodes`, `road_segments`.
- **Services:** `BinService` (CRUD, nearby, soft delete, summary), `BinFillBand` mapping, `RoadNetworkService` (list, replace import in one transaction, validation), `RoadGraphLoader` (DB rows to optimizer graph inputs).
- **Routers:** `/api/v1/bins/*`, `/api/v1/roads/*`.
- **Events:** `bin.created`, `bin.updated`, `bin.deleted`, `roads.updated`.
- **Integrations:** organizations (ward/municipality checks), observations, complaints (count), optimization input builder.

### 2.6 Sensors and observations (`app/modules/infrastructure/` or subpackage `observations/`)
Decision: keep sensors and observations in `app/modules/observations/` to keep `infrastructure` small.
- **Responsibility:** sensor registry, observation ingestion, validation, quality flags, aggregation of hourly fill rates for prediction, staleness detection.
- **Models:** `sensors`, `bin_observations`.
- **Services:** `SensorService`, `ObservationService.ingest` (single and batch), `ObservationQueryService.latest_by_bin`, `FillSeriesService.hourly_series`.
- **Routers:** `/api/v1/sensors/*`, `/api/v1/bins/{bin_id}/observations`, `/api/v1/observations` (ingest endpoint for device/gateway with service token? Out of scope for v1 hardware; observations are inserted by worker app/manual entry and by future gateway). **v1 ingestion paths:** staff manual observation endpoint `POST /api/v1/bins/{bin_id}/observations` (`bins.manage`), and simulator experiment mapping (in memory only, not stored as production observations). State this clearly.
- **Events:** `bin.observation.created` (published realtime if recent and valid).
- **Validation:** reading 0–100; monotonic timestamp not in far future (> 5 min); duplicate sensor reading within same minute is flagged `DUPLICATE`; stale if older than municipality setting `stale_observation_minutes` (default 360).

### 2.7 Fleet vehicles (`app/modules/fleet/` — vehicles, drivers, workers, teams, shifts)
- **Responsibility:** vehicle registry, driver and worker profiles, teams and memberships, shifts, location ingestion.
- **Models:** `vehicles`, `vehicle_location_history`, `drivers`, `workers`, `teams`, `team_members`, `shifts`.
- **Services:** `VehicleService`, `LocationService.record` (driver only, active shift, assigned vehicle), `DriverService`, `WorkerService`, `TeamService`, `ShiftService.start/end/summary`.
- **Routers:** `/api/v1/vehicles/*`, `/api/v1/teams/*`, `/api/v1/shifts/*`. Drivers and workers are created through `/api/v1/users` with a profile body, listed through `/api/v1/users?role=driver|collection_worker`.
- **Events:** `shift.started`, `shift.ended`, `vehicle.location.updated`, `vehicle.status_changed`.
- **Integrations:** collection (routes for shift), realtime.

### 2.8 Collection plans (`app/modules/collection/plans/`)
- **Responsibility:** plan lifecycle, ward/bin scope, validation for scheduling.
- **Models:** `collection_plans`.
- **Services:** `PlanService`.
- **Routers:** `/api/v1/collection-plans/*`.
- **Events:** `plan.created`, `plan.updated`.

### 2.9 Collection tasks and records (`app/modules/collection/tasks/`)
- **Responsibility:** task lifecycle, start/skip/complete, transactional completion with collection record, record verification and rejection, route completion check, weight totals.
- **Models:** `collection_tasks`, `collection_records`.
- **Services:** `TaskService`, `CollectionRecordService`, `CompletionService.complete_task` (single transaction, row lock on task, idempotency check).
- **Routers:** `/api/v1/tasks/*`, `/api/v1/collection-records/*`.
- **Events:** `task.started`, `task.completed`, `task.skipped`, `task.failed`, `record.verified`, `record.rejected`.
- **Integrations:** notifications, realtime, optimization trigger on high-priority skip? Skips do not auto-reoptimize; supervisor sees them.

### 2.10 Routes (`app/modules/collection/routes/`)
- **Responsibility:** route records and versions, stop ordering, feasibility re-validation for manual edits, status transitions, approval, publication, cancellation, supersession, route comparison.
- **Models:** `routes`, `route_events`.
- **Services:** `RouteService`, `RouteLifecycleService.approve/reject/publish/cancel/supersede`, `RouteValidationService` (calls `app/optimizer/validation.py`).
- **Routers:** `/api/v1/routes/*`.
- **Events:** `route.submitted`, `route.approved`, `route.published`, `route.superseded`, `route.cancelled`, `route.started`, `route.completed`.
- **Integrations:** fleet shifts, tasks, optimizations, notifications.

### 2.11 Optimization (`app/modules/optimization/` + `app/optimizer/`)
- **Responsibility:** persistent jobs, input collection, calling the pure optimizer, applying draft results, exposing explanations, cancel.
- **Models:** `optimization_jobs`.
- **Services:** `OptimizationService.create_job`, `JobRunner.run_plan_job`, `JobRunner.run_reoptimization_job`, `ExplanationService`.
- **Routers:** `/api/v1/optimization-jobs/*`.
- **Tasks:** `run_optimization_job` on queue `optimization`.
- **Events:** `optimization.queued`, `optimization.completed`, `optimization.failed`.
- **Pure core:** see [OPTIMIZATION_ENGINE.md](OPTIMIZATION_ENGINE.md).

### 2.12 Incidents (`app/modules/incidents/`)
- **Responsibility:** incident reports and lifecycle, escalation, linking to route/vehicle/bin, trigger for reoptimization suggestion.
- **Models:** `incidents`.
- **Services:** `IncidentService`.
- **Routers:** `/api/v1/incidents/*`.
- **Events:** `incident.created`, `incident.updated`, `incident.resolved`.

### 2.13 Complaints (`app/modules/complaints/`)
- **Responsibility:** citizen complaints, status machine, assignment, history, escalation, priority signal for open high-severity complaints.
- **Models:** `complaints`, `complaint_status_history`.
- **Services:** `ComplaintService`, `ComplaintWorkflow` (transition table).
- **Routers:** `/api/v1/complaints/*`.
- **Events:** `complaint.created`, `complaint.status_changed`, `complaint.escalated`.
- **Integrations:** bins, organizations, notifications, audit.

### 2.14 Notifications (`app/modules/notifications/`)
- **Responsibility:** create in-app notifications, fan-out via WebSocket, mark read, email digests for critical events (optional, limited).
- **Models:** `notifications`.
- **Services:** `NotificationService.create`, `create_many`, `list`, `mark_read`.
- **Routers:** `/api/v1/notifications/*`.
- **Events:** consumes domain events from other modules via handlers registered at startup.
- **Tasks:** `send_email_notification` on queue `notifications` (only for account emails in v1: invite, reset, complaint updates if user enabled email? Email notifications for complaint status to verified email is acceptable; keep in-app primary).

### 2.15 Analytics (`app/modules/analytics/`)
- **Responsibility:** read-only aggregated queries with period and scope filters; fills, collections, complaints, fleet utilization, platform overview, public cleanliness summary.
- **Models:** none (reads other modules' tables via SQL).
- **Services:** `AnalyticsService` methods per endpoint.
- **Routers:** `/api/v1/analytics/*`, `/api/v1/public/cleanliness-summary`.
- **Integrations:** none; Redis caches aggregate results for 60 s keyed by filters and scope.

### 2.16 Reports (`app/modules/reports/`)
- **Responsibility:** request, generate, store, and expire CSV/PDF reports.
- **Models:** `reports` — add table `reports` (id, municipality_id, requested_by, type, format, params jsonb, status, object_key, error_message, expires_at, created_at, completed_at). This table is required for S-26 and not in the original list; include it in schema as a platform service table.
- **Services:** `ReportService`, `ReportBuilder` (CSV via `csv`, PDF via `reportlab`? Keep dependency light: PDF via `weasyprint` is heavy; choose `fpdf2` or HTML-to-PDF? Decision: CSV first; PDF generated from HTML with `weasyprint` optional. To avoid heavy native deps, use `fpdf2` (pure Python) for simple tables. State dependency fpdf2.)
- **Routers:** `/api/v1/reports/*`.
- **Tasks:** `generate_report` on queue `reports`.

### 2.17 Audit logs (`app/modules/audit/`)
- **Responsibility:** append-only audit writer and reader; access-denied logging; before/after snapshots with secret fields removed.
- **Models:** `audit_logs`.
- **Services:** `AuditService.log`, `AuditService.query`.
- **Routers:** `/api/v1/audit-logs`.
- **Rules:** no update or delete paths; repository exposes only `add` and query methods.

### 2.18 Simulator integration (`app/modules/integration/` + `app/integrations/simulator/`)
- **Responsibility:** integration instances, connection test, profile and scenario listing through adapter, experiments, results, comparison, experiment cancel, external event inbox (reserved for future relay mode), resource map table maintained per experiment only if stored? Mapping is transient per run; `integration_resource_maps` table is NOT needed in v1 because experiment mapping is in memory. Remove that table from schema to avoid speculative abstraction. Keep integration instances + experiments + inbox? `external_event_inbox` is only useful if the simulator pushes events to SMS. In v1 SMS pulls snapshots, so inbox is not used. The user explicitly listed `external_event_inbox` as required table. Include it with a clear purpose: deduplicate inbound simulator events for a future optional callback mode; v1 writes nothing to it except if callback mode is enabled. Hmm "Do not create redundant tables or speculative abstractions." But user explicitly requested it in table list. Include it and document it as the dedup store for any inbound simulator callbacks (and entity-mapping snapshots if needed); v1 creates the table but callback ingestion is disabled. I'll state that.
- **Models:** `integration_instances`, `simulation_experiments`, `external_event_inbox`.
- **Services:** `IntegrationInstanceService`, `ExperimentService`, `ExperimentRunner`, `ExperimentComparisonService`.
- **Routers:** `/api/v1/integrations/simulator-instances/*`, `/api/v1/simulator-experiments/*`.
- **Tasks:** `run_simulation_experiment` on queue `simulator`.
- **Adapter:** `SimulatorClient` (httpx, timeout, retries for safe GET only, no redirects, token header), `ExperimentOptimizerBridge` (maps snapshot to optimizer inputs and optimizer output to contract commands).
- **Events:** `experiment.created`, `experiment.completed`, `experiment.failed`.

### 2.19 Media and uploads (`app/modules/media/` or core/storage + router in `app/modules/media/`)
Decision: small module `app/modules/media/` for upload endpoint and authorized download redirect.
- **Models:** none (object keys live on owning rows).
- **Routers:** `/api/v1/uploads/images`, `/api/v1/media/{object_key:path}`.

### 2.20 Realtime (`app/realtime/`)
- **Responsibility:** WebSocket auth, subscription authorization, channel naming, Redis pub/sub bridge, sequence numbers, heartbeat, event shape.
- **Files:** `router.py`, `auth.py`, `channels.py`, `broker.py`.
- **Endpoint:** `/api/v1/ws`.

### 2.21 Health and platform monitoring (`app/modules/health/` or core router)
- **Responsibility:** `/api/v1/health` (liveness, version), `/api/v1/health/ready` (DB + Redis check), Prometheus `/metrics` (outside `/api/v1`), request logging, error tracking hooks.

## 3. Domain events and side effects

Domain events are plain dataclasses published in-process after the DB transaction commits. Handlers create notifications, publish realtime messages, and write audit rows when not already written by the service.

Event catalog (major):

| Event | Producer | Consumers |
| --- | --- | --- |
| `user.registered`, `user.invited` | auth / identity | notifications (email) |
| `shift.started`, `shift.ended` | fleet | realtime, audit |
| `vehicle.location.updated` | fleet | realtime (throttled) |
| `bin.observation.created` | observations | realtime |
| `plan.created` | collection plans | audit |
| `optimization.completed`, `.failed` | optimization | notifications, realtime |
| `route.submitted`, `.approved`, `.rejected`, `.published`, `.superseded`, `.started`, `.completed`, `.cancelled` | collection routes | notifications, realtime, audit |
| `task.started`, `.completed`, `.skipped`, `.failed` | collection tasks | realtime, audit |
| `record.verified`, `.rejected` | collection records | notifications, realtime |
| `incident.created`, `.updated`, `.resolved` | incidents | notifications, realtime, audit |
| `complaint.created`, `.status_changed`, `.escalated` | complaints | notifications, realtime, audit |
| `experiment.created`, `.completed`, `.failed` | integration | notifications, realtime, audit |

## 4. Transaction and consistency rules

- One request = one DB transaction in the service layer (`async with db.begin()`).
- Task completion locks the task row (`SELECT ... FOR UPDATE`), checks status and existing active record, inserts record, updates task, checks if all route tasks are terminal, updates route to COMPLETED, and emits events for after-commit dispatch.
- Route publishing locks the route and shift rows, validates status and assignment, sets statuses, and in supersession locks old route, marks it SUPERSEDED, cancels old unfinished tasks with reason `ROUTE_SUPERSEDED`, and copies remaining stops to the new route. This happens in one transaction.
- Idempotency: `idempotency_keys` stores `(user_id, scope, key)` with a SHA-256 of the request body and the stored response. First request processes; repeats with same hash return the stored response; repeats with a different hash return `409 IDEMPOTENCY_KEY_REUSED`. Rows expire after 24 h.
- Optimistic concurrency: mutable rows have `updated_at`; PATCH requests may send `If-Unmodified-Since`? Simpler: route mutations check status inside a lock. No ETag support in v1.

## 5. Error model

```json
{
  "error": {
    "code": "ROUTE_INFEASIBLE",
    "message": "Route cannot be approved because the shift window is too short.",
    "details": [
      {"field": "shift_id", "issue": "REMAINING_WINDOW_TOO_SHORT", "message": "Needs 95 min, window has 60 min."}
    ],
    "request_id": "req_01J9..."
  }
}
```

Standard codes: `VALIDATION_ERROR` (422), `UNAUTHENTICATED` (401), `FORBIDDEN` (403), `NOT_FOUND` (404), `CONFLICT` (409), `IDEMPOTENCY_KEY_REUSED` (409), `RATE_LIMITED` (429), `PAYLOAD_TOO_LARGE` (413), `UNSUPPORTED_MEDIA_TYPE` (415), `INTERNAL_ERROR` (500), `SERVICE_UNAVAILABLE` (503). Domain-specific conflict codes are listed per endpoint in [API_SPECIFICATION.md](API_SPECIFICATION.md).

## 6. Pydantic and ORM conventions

- Pydantic v2 models: `XxxCreate`, `XxxUpdate` (all fields optional, at least one required), `XxxRead`. Read models use `ConfigDict(from_attributes=True)`.
- UUIDs v4 generated by the database (`gen_random_uuid()`) or app; API responses return strings.
- All timestamps stored `TIMESTAMPTZ` UTC; API returns `ISO-8601` with `Z`.
- Enums stored as Postgres native enums only for truly stable enums; otherwise `VARCHAR` with a `CHECK` constraint for easier migration. Decision: use native Postgres enums for the stable enums (status values in schema doc) with Alembic `postgresql.ENUM(..., create_type=False)` handling; migration adds values via `ALTER TYPE ... ADD VALUE`.
- Money not used.
- All list endpoints use `Page[T]`.

## 7. Background jobs

| Task | Queue | Trigger | Idempotent by |
| --- | --- | --- | --- |
| `run_optimization_job` | optimization | API creates job | `job_id` status check |
| `run_simulation_experiment` | simulator | API creates experiment | `experiment_id` + status |
| `generate_report` | reports | API creates report | `report_id` |
| `send_email_notification` | notifications | domain event | `notification_id` |
| `cleanup_expired` | maintenance (beat, hourly) | schedule | time window |
| `expire_stale_shifts` | maintenance (beat, every 15 min) | schedule | shift status |

Celery beat schedule lives in `app/workers/celery_app.py`.

## 8. Module dependency graph

```mermaid
flowchart TD
    CORE[core]
    ID[identity/auth]
    ORG[organizations]
    BIN[bins]
    OBS[observations]
    FLEET[fleet]
    COL[collection: plans, routes, tasks]
    OPTM[optimization module]
    OPTC["optimizer (pure)"]
    INC[incidents]
    COMP[complaints]
    NOTIF[notifications]
    AN[analytics]
    REP[reports]
    AUD[audit]
    INT[integration]
    SIM["integrations/simulator (pure HTTP)"]
    RT[realtime]
    MED[media]

    ID --> CORE
    ORG --> CORE
    BIN --> ORG
    OBS --> BIN
    FLEET --> ORG
    COL --> BIN & FLEET & ORG
    OPTM --> COL & OPTC
    INC --> COL & FLEET & BIN
    COMP --> BIN & ORG
    NOTIF --> CORE
    AN --> COL & COMP & FLEET & ORG
    REP --> AN
    INT --> OPTM & SIM & CORE
    AUD --> CORE
    RT --> CORE
    MED --> CORE
```

Arrows mean "calls public service of". Notifications subscribes to events from all modules without importing them (handlers register on event names). Audit is called through a core-provided interface to avoid module cycles.
