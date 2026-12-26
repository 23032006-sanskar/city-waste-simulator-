# Development Roadmap

Eight phases. Each phase ends with working, tested software. Dependencies are noted per phase; a phase starts only when its dependencies are done. The simulator is never modified in any phase.

Phase summary:

| Phase | Theme | Depends on |
| --- | --- | --- |
| 1 | Foundation: auth, RBAC, organizations, audit, base shells | — |
| 2 | Bins, sensors/observations, vehicles, teams, shifts, roads, maps | 1 |
| 3 | Collection plans, manual routes, day-of-operation tasks, records | 2 |
| 4 | Priority, prediction, route optimization, approval workflow | 3 |
| 5 | Realtime, incidents, complaints, notifications | 2, 3 |
| 6 | Analytics, reports, notification polish | 3, 5 |
| 7 | Simulator adapter, experiments, benchmarking | 4 |
| 8 | Security hardening, deployment, docs, operational runbooks | 1–7 |

Phases 5 and 4 touch different modules; after Phase 3 they may be built in either order. Phase 6 needs Phase 5 complaint data. Phase 7 needs the optimizer from Phase 4.

---

## Phase 1 — Foundation, authentication, RBAC, organization structure

**Features**
- Project skeletons (backend FastAPI app, frontend Vite React TS PWA shell, Docker Compose with db/redis/minio/mailpit).
- Alembic initial migration: identity, organizations, audit tables, road tables not yet? Road tables in Phase 2. Seed roles and permissions.
- Auth: register (citizen), invite acceptance (staff), login, refresh rotation with reuse detection, logout, forgot/reset password, email verify, `/auth/me`.
- Permission dependency, scope helpers, permission cache, audit service, error envelope, pagination helper, rate limiter.
- Organizations: municipalities (public list, create/update), zones, wards, depots with boundary support.
- Users and roles: create/list/update/suspend/activate/resend invite; Super Admin role permission editing.
- Frontend: design tokens, UI primitives, AppShell, bottom nav, auth pages, permission/role guards, AuthProvider with silent refresh, profile/settings/help/notifications (empty inbox), Profile, Organizations (S-13), Users (S-12), Zones & Wards incl. Road Network tab shell (S-14), platform and municipal dashboards with placeholder-free minimal stats available from Phase 1 data.

**Modules/files**
- `backend/app/core/*`, `modules/auth`, `modules/identity`, `modules/organizations`, `modules/audit`, `modules/health`, `app/workers/celery_app.py` (queue setup), `app/realtime` skeleton (auth only), `alembic/versions/0001_*`.
- `frontend/src/app`, `api/client.ts`, `api/auth.ts`, `api/users.ts`, `api/orgs.ts`, `stores/authStore.ts`, `components/ui`, `components/layout`, `features/auth`, `features/users`, `features/organizations`, `features/dashboard` (basic), `features/shared`.
- CI workflows `backend-ci.yml`, `frontend-ci.yml` minimal.

**Implementation tasks**
1. Create repo folders, `pyproject.toml`, Vite app, Tailwind, PWA plugin, ESLint/ruff/mypy config.
2. Compose file and `.env.example`; MinIO bucket script; Mailpit.
3. Core: config, db, redis, errors, logging, security, deps, permissions constants, scope helpers, audit.
4. Migration 0001 + seed roles/permissions data migration.
5. Auth service and router; identity service/router; organizations service/router.
6. Frontend client with refresh, AuthProvider, guards, route table, shells, auth screens, users, organizations, zones/wards/depots.
7. Tests: unit permissions/roles, integration auth/org/users/audit, security IDOR basic, frontend component tests for login/guards.
8. CI: lint, typecheck, migrations on PostGIS, pytest, build.

**Tests**
- Unit: role permission matrix matches doc; scope resolution.
- Integration: register/verify/login/refresh/reuse/logout/reset/invite; CRUD organizations with isolation; user creation rules; audit rows; soft-delete users.
- Security: cross-municipality org access returns 404; MA cannot create super admin; rate limits on login.
- Frontend: login redirect by role; guard redirects; form validation.

**Acceptance criteria**
- Super Admin creates a municipality and its first Municipal Admin; MA logs in and creates zone, ward, depot, supervisor, driver, worker accounts.
- Citizen registers, verifies email, logs in, lands on `/citizen` (placeholder dashboard with real profile data).
- All Phase 1 integration and security tests pass; migrations upgrade/downgrade clean.

**Definition of done**
- CI green; docs updated; demo seed script works; no secret in repo; API OpenAPI committed and frontend types generated.

---

## Phase 2 — Bins, sensors, vehicles, teams, shifts, roads, maps

**Features**
- Road network tables (`road_nodes`, `road_segments`) and import endpoint.
- Bins CRUD with map picker, soft delete, nearby public lookup, bin detail with observations.
- Sensors registration, manual observation entry, fill bands, staleness flags.
- Vehicles CRUD, allowed waste types, location history (no location ingestion yet except endpoint guarded by active shift), Teams and membership, Shifts scheduling with conflict constraints.
- Frontend: S-15 Bins, S-16 Vehicles, S-17 Teams, S-18 Shifts tab (plans tab in Phase 3), map components with fallback, Road Network tab (S-14 complete), public Nearby Bins map and Bin details (S-61/S-62) usable by citizens.
- Realtime package foundation and driver location endpoint (stored; realtime broadcast in Phase 5).

**Modules/files**
- `modules/infrastructure` (bins, roads), `modules/observations`, `modules/fleet`, `modules/media` (if not in Phase 1), migrations `0002_*`.
- Frontend `components/map`, `features/bins`, `features/fleet`, `features/citizen` (bins map/details), `api/bins.ts`, `api/fleet.ts`, `api/orgs.ts` (roads).

**Dependencies:** Phase 1.

**Implementation tasks**
1. Migration for bins, sensors, bin_observations, vehicles, vehicle_location_history, drivers, workers, teams, team_members, shifts, road_nodes, road_segments with indexes and exclusion constraints.
2. Bins service/router incl. fill band, attention flag, nearby; observations ingest/query.
3. Roads import/validation (JSON bundle → upsert nodes/segments; compute travel time from distance at 25 km/h default when omitted).
4. Fleet services/routers; shift conflict handling; driver/worker profile creation integrated with users module.
5. Frontend screens; map fallback; public citizen bin pages.
6. Tests: integration CRUD/constraints/shift overlap/soft delete; unit fill band/staleness; component tests for forms and map fallback.

**Tests**
- Integration: unique bin code among non-deleted; cross-municipality ward rejected; shift double-booking rejected for driver and vehicle; worker single team constraint; soft delete bin keeps observations; nearby radius and public field filtering.
- Security: ZS out-of-zone bin edit 403; driver location for unassigned vehicle rejected; citizen public bin payload has no sensor internals.
- Frontend: bin create/edit validation; shift conflict error shown.

**Acceptance criteria**
- MA can build zones/wards/depots/roads/bins/vehicles/teams, schedule shifts, register sensors and add a manual observation, and see the bin fill band in list and map.
- Citizen can open nearby bins map without login and see public bin details.
- All tests pass; migrations clean.

**Definition of done**
- CI green; sample road import file and demo seed data work; mobile layout checked at 375 px for bins and field-relevant lists.

---

## Phase 3 — Collection scheduling, assignments, manual collection workflows

**Features**
- Collection plans (create/update/archive) and plan ward selection.
- Manual draft route creation and editing (no optimizer yet): assign shift/vehicle/team, ordered stops manually, feasibility validation using `app/optimizer/validation.py` basic route validator? Validation logic is part of optimizer package Phase 4; Phase 3 starts `graph.py` and `validation.py` minimal (graph + path + capacity checks) to validate manual routes. Define Phase 3 delivers `optimizer/contracts.py`, `graph.py`, `validation.py` core; Phase 4 adds prediction, priority, routing.
- Route lifecycle: DRAFT → OPTIMIZED (for manual routes, submit directly as PENDING_APPROVAL? Define manual routes go DRAFT → OPTIMIZED after validation → submit → approve → publish). Approve/publish/reject/cancel.
- Task flows: start, complete with record + photo upload, skip; transactional completion; record verify/reject; route auto-complete.
- Frontend: S-18 Plans, S-19 simplified plan/route edit (without optimization run), S-20 Route Approval, S-22 Collection History, driver S-40–S-44/S-50, worker S-46–S-50, photo capture S-49, S-45 incident reporting form (incident backend in Phase 5; in Phase 3 the form is hidden until Phase 5? **No unsupported screens:** the incident button appears only after Phase 5). Offline queue for field mutations.
- Shift start/end by driver; route start.

**Modules/files**
- `modules/collection/plans`, `collection/routes`, `collection/tasks`; `app/optimizer/{contracts,graph,validation,version}.py`; migrations `0003_*`.
- Frontend: `features/scheduling`, `features/routes`, `features/collection`, `features/driver`, `features/worker`, `lib/offlineQueue.ts`, `api/collection.ts`, `api/media.ts`.

**Dependencies:** Phase 2.

**Implementation tasks**
1. Migration: collection_plans, collection_plan_wards, routes, collection_tasks, collection_records, route_events.
2. Plans service/router; manual route service/router; lifecycle transitions; validation with Dijkstra path checks and capacity/time checks.
3. Task service: start/skip/complete transaction, record verify/reject, photo requirement setting, idempotency keys.
4. Uploads/media endpoints with image validation/re-encode and authorized download.
5. Frontend: plans screen, route editor, approval screen, driver and worker PWA screens, offline queue, realtime placeholder (polling) — realtime sockets arrive in Phase 5.
6. Tests: integration lifecycle, transactional completion, idempotency, upload validation; E2E flows 1 and 2 (without optimizer: manual route); unit state transitions and validation.

**Tests**
- Integration: route publish immutability; cancel before/after start; duplicate completion; record reject reopens task; photo required; shift start window; offline replay idempotency handled by same key.
- Security: worker other team 403; driver other route 403; upload attacks rejected; media access by unrelated user denied.
- E2E: admin creates manual plan/route, approves/publishes; driver starts shift and route; worker completes; supervisor verifies; route completes.

**Acceptance criteria**
- A complete collection day works end to end with manually built routes: plan → route → approval → publish → driver → worker → verification → history.
- Field screens work at 375 px with offline queue replay.
- All tests pass.

**Definition of done**
- CI and E2E green; PWA offline shell verified; migration upgrade/downgrade tested.

---

## Phase 4 — Priority calculation, prediction, route optimization

**Features**
- `app/optimizer/` complete: prediction, priority, greedy insertion + 2-opt routing, reoptimization, explanation, deterministic input hash.
- Optimization jobs (PLAN and REOPTIMIZE) with Celery worker queue `optimization`, job status, cancel, result summary, excluded bins.
- Draft route application from jobs; feasibility validation on manual edits; submit/approve/publish flow with version chains and supersession (supersession transactional logic built here; trigger from reoptimization).
- Reoptimization requests from active route (API-level in Phase 4; incident auto-trigger hooks become active in Phase 5).
- Frontend S-19 Route Optimization complete (run job, progress, explanation drawer, excluded bins, manual adjust, submit), S-20 version comparison, S-21 "Reoptimize" action hook ready.
- Unit and property tests for priority, prediction, routing, validation, reoptimization.

**Modules/files**
- `app/optimizer/{prediction,priority,routing,reoptimize}.py`, `modules/optimization` (models, service, input builder, job runner, router), `app/workers/tasks.py` (run_optimization_job), migration `0004_*` (optimization_jobs, routes.path_legs).
- Frontend: `features/optimization`, updates to `features/routes`.

**Dependencies:** Phase 3.

**Implementation tasks**
1. Optimizer core with typed contracts and pure functions; `ALGORITHM_VERSION = sms-opt-1.0.0`.
2. Input builder from DB (bins, observations, complaints optional, roads, vehicles, shifts, depot); complaint signal uses open complaints (Phase 5 table exists from migration 0003? complaints table planned Phase 5; input builder handles empty complaint data until Phase 5 and Phase 5 wires it. State dependency: complaint severity input activates in Phase 5.)
3. Job table, Celery task, transaction to write draft routes/tasks; explanations; excluded bins.
4. Reoptimization jobs and route version supersession on publish.
5. Frontend optimize page, job polling/refresh, explanation drawer, comparison.
6. Tests: optimizer unit + hypothesis invariants; integration job lifecycle; supersession atomicity; capacity/time window; blocked road path; determinism (same input hash same output).

**Tests**
- Unit: all sections of testing strategy 3.1–3.4 green; worked example score.
- Integration: plan → job → draft routes; infeasible manual edit 409; approve/publish; replacement publish supersedes old and cancels unfinished tasks; reoptimize after edge block redistributes stops.
- E2E: optimizer flow from plan to published optimized route.

**Acceptance criteria**
- For a seeded plan with 50+ bins and 2–3 vehicles, optimization finishes under 60 s, respects capacity, compatibility, shift window, one-way and blocked roads, and shows explanations and excluded bins.
- Same inputs produce byte-identical route results (same input hash and output JSON).
- New route versions need approval and never mutate published routes.

**Definition of done**
- Optimizer coverage ≥ 85 % lines; CI + E2E green; algorithm version recorded in jobs and routes.

---

## Phase 5 — Real-time monitoring, incidents, complaints

**Features**
- WebSocket endpoint with auth, channel authorization, Redis pub/sub broker, sequence numbers, heartbeat; frontend realtime client with reconnect/dedup.
- Vehicle location ingestion live from driver PWA, throttled; live markers with stale rule.
- Incidents: report (driver, worker, supervisor, admin), acknowledge/resolve/close/escalate; realtime alerts; auto reoptimization recommendation for active route road blockage/breakdown.
- Complaints: citizen create/track/history, staff management, status machine, history, escalation, notifications, photo upload.
- Notifications: inbox, read/read-all, event handlers for all modules, realtime delivery.
- Live Operations Map (S-21), Incident Management (S-24), Complaint Management (S-23), citizen screens S-60, S-63, S-64, S-65, incident reporting S-45 complete.
- Complaint severity input wired into optimizer input builder.

**Modules/files**
- `app/realtime/*`, `modules/incidents`, `modules/complaints`, `modules/notifications`, location broadcast in `modules/fleet`, event handlers in `workers/tasks.py` (notification dispatch), migrations `0005_*` (complaints, complaint_status_history, incidents, notifications, reports? reports in Phase 6).
- Frontend: `api/realtime.ts`, `hooks/useChannel.ts`, `features/operations`, `features/incidents`, `features/complaints`, `features/citizen` (complaints), `features/shared` notifications.

**Dependencies:** Phase 2 (location, bins), Phase 3 (routes/tasks, records), Phase 4 for reoptimization trigger (the hook can call existing reoptimize job API).

**Implementation tasks**
1. Realtime backend and frontend client with tests (multi-client isolation).
2. Location endpoint finalized (active shift, throttle) and broadcast; map marker staleness UI.
3. Incidents module/service/router/lifecycle and reoptimization suggestion hook.
4. Complaints module/service/router/lifecycle/history/escalation; public cleanliness endpoint stub? Cleanliness summary in Phase 6 analytics.
5. Notifications module with event handlers; inbox UI; unread count badge.
6. Optimizer input builder complaint join activated.
7. Frontend screens and mobile citizen flows.
8. Tests: integration lifecycles, realtime isolation, security IDOR complaints; E2E flows 3, 4, 5, 6.

**Tests**
- Integration: WS subscribe authorization (same municipality receives; other municipality denied); incident triggers reoptimization recommendation; complaint transitions and notifications; citizen own-only access.
- E2E: citizen complaint → staff resolution → citizen sees timeline; driver incident → supervisor reoptimize approval → driver sees new version banner.
- Security: WS foreign channel, complaint IDOR, escalated access denial audit.

**Acceptance criteria**
- Live map updates route progress, task status, incidents, complaint markers within 2 s on local network; vehicle marker becomes stale after 3 minutes without updates.
- Complaint lifecycle and incident lifecycle work end to end for all roles per matrix.
- Reoptimization never auto-applies without approval.

**Definition of done**
- CI + E2E green; no broadcasts beyond authorized channels (tests prove negative cases).

---

## Phase 6 — Analytics, reports, notifications polish

**Features**
- Analytics endpoints (overview, collection, complaints, fleet, platform-overview, public cleanliness summary) with day/date range and zone filters computed in municipality timezone; Redis 60 s cache.
- Reports: request, async CSV/PDF generation, S3 storage, status, 24 h expiry, download redirect.
- Frontend Analytics (S-25) and Reports (S-26) screens; charts with period labels and empty states; public cleanliness card on citizen home (S-60 complete).
- Notification cleanup and retention maintenance tasks; Celery beat schedules.

**Modules/files**
- `modules/analytics`, `modules/reports`, `workers/tasks.py` (generate_report, cleanup_expired), migration `0006_*` (reports, plus any analytics indexes), frontend `features/analytics`, `features/reports`, `components/charts`.

**Dependencies:** Phase 3 (collection data), Phase 5 (complaints/incidents/notifications). Phase 4 not required.

**Implementation tasks**
1. Aggregate SQL queries with parameterized filters and timezone grouping; caching.
2. Report builders CSV (collection summary, complaint summary, route performance, daily operations) and PDF (fpdf2 tables); S3 upload; expiry.
3. Frontend screens; download handling; polling report status.
4. Maintenance tasks: expire reports, delete old notifications/locations/idempotency keys, orphan uploads cleanup, stale shift handling (warn only? stale active shifts: end with system note after 24 h? Rule: shift left ACTIVE > 24 h is marked COMPLETED with audit `SHIFT_AUTO_CLOSED`, vehicle released; task states unchanged).
5. Tests: analytics numbers match fixtures; report job lifecycle; cleanup tasks; E2E analytics/report smoke.

**Tests**
- Integration: analytics totals per fixtures; zone scope filtering; timezone boundary (record at 23:50 local counted on correct local date).
- Integration: report CSV content columns/headers; PDF generated and downloadable; expired report returns 410/409 `REPORT_EXPIRED`? Define `409 REPORT_EXPIRED`.
- Frontend: chart empty states and period toggle.

**Acceptance criteria**
- Dashboards show accurate numbers derived from stored data for the selected period and scope.
- CSV and PDF reports generate asynchronously and download securely; links expire.
- Cleanup tasks run on schedule and are idempotent.

**Definition of done**
- CI green; analytics endpoints have integration fixtures with exact expected values; docs updated with report definitions.

---

## Phase 7 — Simulator integration and algorithm benchmarking

**Features**
- Integration instances management (Super Admin) and test connection (health/meta check), profile/scenario pickers through adapter.
- Simulator client, URL policy, contract schemas; experiment runner (pull-driven manual run loop) on Celery queue `simulator` with Redis lock.
- Optimizer bridge: snapshot → optimizer input; optimizer → contract commands; conflict/rejection handling; metrics extraction; experiment storage incl. sanitized run bundle and `external_event_inbox` dedup test usage.
- Experiments API: create, list, get, cancel, results, compare. Frontend S-28 Simulator Integrations, S-29 Simulator Experiments (create, progress, result, compare).
- Contract tests against the locked simulator with real HTTP.
- Documentation: benchmark guide with locked simulator usage and pinned commit reference.

**Modules/files**
- `app/integrations/simulator/*`, `modules/integration` (instances, experiments, runner, comparison, router), migration `0007_*` (integration_instances, simulation_experiments, external_event_inbox, result_bundle), `app/workers/tasks.py` (run_simulation_experiment), frontend `features/simulator`, `api/simulator.ts`, CI `simulator-contract.yml`.

**Dependencies:** Phase 4 (optimizer). Phase 1 (auth/permissions), Phase 6 not required.

**Implementation tasks**
1. Migration and models; integration instance CRUD + URL validation + SSRF policy.
2. `SimulatorClient` + schemas validated against simulator contract files; error mapping.
3. Bridge mapping and deterministic decision IDs; experiment runner with lock, cancel flag, conflict retries, finish in finally, metrics extraction.
4. Comparison endpoint and UI (raw metrics only).
5. Contract tests (mock + live), plus docs.
6. Frontend pages.

**Tests**
- Mock transport unit tests for adapter and runner (every error path in the integration doc table).
- Schema validation against `simulator/contracts/*.schema.json` (read at test time from `../simulator/contracts/`; tests skip with clear message if simulator checkout absent).
- Live contract test: full experiment on built-in Bhubaneswar world / `normal_monday.yaml` finishes and stores metrics; no production rows modified (assert DB counts unchanged except experiments/inbox).
- Security: unsafe URLs rejected; token never exposed by API or logs (test log capture).

**Acceptance criteria**
- A Super Admin registers a local simulator instance at `http://127.0.0.1:8000`, test connection reports simulator version and contract `1.0`.
- MA or SA runs an experiment with `normal_monday.yaml` and max rounds 20–100; experiment completes, results show simulator facts and evaluator metrics; comparison of two experiments shows raw rows side by side without ranking.
- Unsafe URLs, contract mismatches, simulator down, and conflicts are handled per the error table and shown in UI.

**Definition of done**
- Contract tests green against the locked simulator commit; CI workflow for contract tests exists; no changes to simulator repo; production data isolation test green.

---

## Phase 8 — Security hardening, deployment, documentation

**Features**
- Full security test suite green; dependency scanning in CI; optional Postgres RLS as defense in depth (behind feature flag after session variable wrapper).
- Production Docker images, deploy workflow with migration step, staging and production environments.
- Monitoring: metrics, alerts, Sentry integration optional; logging redaction audit.
- Operational docs: runbook, backup/restore drill, incident response, on-call checklist.
- Documentation polish: README with setup, architecture links, demo instructions, screenshots of real screens, API docs published, ADRs for key decisions.
- Performance pass: index review with query plans, load test of main read endpoints and WS fan-out, optimizer limit check (500 bins, 20 vehicles).

**Modules/files**
- CI deploy workflows, Dockerfiles final, `docs/operations/*`, README updates, tests/security expansions.

**Dependencies:** Phases 1–7.

**Implementation tasks**
1. Complete security checklist review with tests for every threat scenario T1–T20.
2. Deploy staging end to end: migrate, smoke tests, restore drill.
3. Add monitoring dashboards and alert thresholds.
4. Write operations docs and incident runbooks; secret rotation procedure.
5. Load test key endpoints and WS; tune indexes/pools.
6. Final documentation review and link check; screenshot capture with real data only.

**Tests**
- Full security suite; `pip-audit`, `npm audit` clean for high/critical; E2E full set on staging; smoke tests after deploy.

**Acceptance criteria**
- Staging deploy pipeline runs with zero manual steps except production approval.
- Backup restore drill done and recorded.
- All threat scenarios mitigated and tested; no high/critical dependency findings.
- README lets a new developer start the app locally in under 15 minutes following steps.

**Definition of done**
- Production environment ready; all phase acceptance criteria verified; architecture docs match implementation (review pass).

---

## Cross-phase rules

- Every phase updates OpenAPI, frontend generated types, migrations, tests, and docs in the same PR/commit series.
- Every phase must keep the simulator repository untouched (`git -C ../.. status` check in CI is not required, but no scripts write there).
- Demo data stays flagged; no phase loads demo data into production automatically.
- Any change to priority, prediction, or routing formulas bumps `ALGORITHM_VERSION` and adds or updates tests and docs.
