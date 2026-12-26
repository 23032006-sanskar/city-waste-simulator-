# Acceptance Criteria

Each criterion is testable. The "Proof" column names the test type from [TESTING_STRATEGY.md](TESTING_STRATEGY.md): U = unit, I = integration, E = end-to-end, S = security, Sim = simulator contract, M = manual review.

## 1. Foundation and access control

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-1.1 | A citizen can register, receive a verification email, verify, log in, and is redirected to `/citizen`. | I, E |
| AC-1.2 | Unverified citizen cannot create complaints or upload images and gets `403 EMAIL_NOT_VERIFIED`. | I, S |
| AC-1.3 | Municipal Admin creates a staff account; invite email leads to password set; account status becomes ACTIVE; first login works. | I, E |
| AC-1.4 | Refresh token rotates on each refresh; reusing an old token fails and revokes the session family. | I, S |
| AC-1.5 | Logout revokes refresh tokens; suspended user cannot log in or refresh. | I, S |
| AC-1.6 | Permission matrix implemented exactly as documented for all six roles (table-driven test). | U, I |
| AC-1.7 | Every API route except the explicit public list requires authentication and a permission (route audit test). | S |
| AC-1.8 | Super Admin creates a municipality and its first Municipal Admin in one flow. | I, E |
| AC-1.9 | Municipal Admin cannot create or modify Super Admin or Municipal Admin accounts (`403`). | S |
| AC-1.10 | Super Admin edits role permissions; change takes effect within 60 s and is audited. | I |
| AC-1.11 | Password reset link works once and expires; old sessions are revoked after reset. | I |
| AC-1.12 | Login, register, and forgot-password endpoints enforce documented rate limits with `429` and `Retry-After`. | I, S |

## 2. Organization and data isolation

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-2.1 | MA creates zone, ward, depot, and road network; all belong to own municipality only. | I, E |
| AC-2.2 | Creating a bin/vehicle/team with a foreign municipality parent is rejected with `409 CROSS_MUNICIPALITY_REFERENCE`. | I, S |
| AC-2.3 | Any user of municipality A requesting an object ID of municipality B receives `404` and no data. | S |
| AC-2.4 | Zone Supervisor requesting a same-municipality object outside assigned zones receives `403` for writes and does not see it in lists. | I, S |
| AC-2.5 | Deleting a zone with wards fails (`409 ZONE_HAS_WARDS`); deleting a ward with bins fails (`409 WARD_HAS_BINS`). | I |
| AC-2.6 | Soft-deleted bins disappear from lists, planning, and public map, while history remains readable. | I |

## 3. Bins, sensors, fleet, shifts

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-3.1 | Bin code is unique per municipality among non-deleted bins; duplicate returns `409`. | I |
| AC-3.2 | Public nearby bins returns only active public fields, sorted by distance, filtered by radius; no sensor internals. | I, S |
| AC-3.3 | Fill band mapping follows thresholds and shows `UNKNOWN` when the latest valid observation is older than the stale setting. | U, I |
| AC-3.4 | Manual observation with reading outside 0–100 or future timestamp beyond 5 min is rejected. | I, U |
| AC-3.5 | Registering a second sensor on one bin fails `409 SENSOR_ALREADY_REGISTERED`. | I |
| AC-3.6 | Shift overlapping same driver or same vehicle is rejected with `409 SHIFT_CONFLICT` (including concurrent requests). | I |
| AC-3.7 | Worker cannot belong to two active teams (`409 WORKER_IN_OTHER_TEAM`). | I |
| AC-3.8 | Driver can start own shift only within the allowed window; vehicle becomes ASSIGNED; other driver gets `403`. | I, S |
| AC-3.9 | Vehicle location is accepted only from the assigned driver during ACTIVE shift; location history lists recorded points with source and time. | I, S |
| AC-3.10 | UI shows last-seen time for vehicles and never displays a marker as live when older than 3 minutes. | E, M |

## 4. Plans, routes, tasks, records

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-4.1 | Plan requires at least one ward in the municipality/zone and a valid time window. | I |
| AC-4.2 | Manual or optimized route cannot be submitted without shift, vehicle, team, driver. | I |
| AC-4.3 | Approve and publish require permissions `routes.approve` and `routes.publish`; other roles get `403`. | S |
| AC-4.4 | Published route stop list and assignment cannot be modified through PATCH (`409 ROUTE_NOT_EDITABLE`). | I, S |
| AC-4.5 | Route cannot be cancelled after start (`IN_PROGRESS`); cancel before start sets CANCELLED and notifies driver/workers. | I |
| AC-4.6 | Starting route requires ACTIVE shift and assigned driver; route status becomes IN_PROGRESS. | I, S |
| AC-4.7 | Task completion creates one PENDING_REVIEW record and sets task COMPLETED in one transaction; failure in either step rolls back both. | I |
| AC-4.8 | Completing the last task sets the route COMPLETED and logs a route event. | I |
| AC-4.9 | Duplicate completion with the same idempotency key returns the stored response; a second attempt with a new key gets `409 TASK_ALREADY_COMPLETED` and no second record. | I |
| AC-4.10 | Completion without photo fails `409 PHOTO_REQUIRED` when the municipality requires photos. | I |
| AC-4.11 | Skip requires valid reason; OTHER requires a note. | I, U |
| AC-4.12 | Rejecting a record sets it REJECTED and reopens the task; completed route reopens if needed; worker notified. | I |
| AC-4.13 | Worker of another team cannot start or complete a task (`403`/`409`). | S |
| AC-4.14 | Offline completion in the field queue replays on reconnect without duplicate records. | E, I |

## 5. Optimization engine

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-5.1 | Priority score matches documented formula and worked example (58.9 ±0.1). | U |
| AC-5.2 | Weights that are negative or do not sum to 1.0 are rejected (API `422`, optimizer `ValidationIssue`). | U, I |
| AC-5.3 | Confidence fallback equals `0.5*A + 0.3*I + 0.2*C` when confidence is 0 and equals evidence when confidence is 1. | U |
| AC-5.4 | Prediction handles collection drops, duplicate/noisy readings, missing data, prior rates, and clips at 100 %. | U |
| AC-5.5 | Time-to-overflow is 0 for full bins, `None` for zero rate, and `(100 - level) / rate` otherwise. | U |
| AC-5.6 | Router never exceeds vehicle capacity; never visits a bin with incompatible waste; never uses blocked or one-way-wrong edges; respects shift end including return to depot. | U, hypothesis |
| AC-5.7 | Every stop appears at most once across all routes of a plan; completed stops are never redistributed in reoptimization. | U, hypothesis |
| AC-5.8 | Same inputs, settings, and algorithm version produce identical output and identical `input_hash`; different input produces different hash. | U, I |
| AC-5.9 | Unreachable or infeasible bins are returned in `excluded_bins` with a documented reason code, not dropped silently. | U, I |
| AC-5.10 | Optimizing 500 bins with 20 vehicles finishes in under 60 s in the worker on staging hardware. | I (perf) |
| AC-5.11 | Every task stores an explanation with components, weights, confidence, flags, fill estimate, and overflow time. | I, U |
| AC-5.12 | Manual edit that breaks capacity, compatibility, accessibility, or time window returns `409 ROUTE_INFEASIBLE` with issues. | I |
| AC-5.13 | No optimizer module imports FastAPI, SQLAlchemy, or Redis (import guard test). | U |
| AC-5.14 | Reoptimization creates a new route version PENDING_APPROVAL; old route remains unchanged until approval and publish. | I, E |
| AC-5.15 | Publishing the replacement version runs in one transaction: old route SUPERSEDED, old unfinished tasks CANCELLED, new tasks present, completed tasks unchanged. Simulated failure leaves all state unchanged. | I |

## 6. Complaints, incidents, notifications

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-6.1 | Citizen submits complaint with photo; complaint gets reference, municipality, ward derived from bin/point, status SUBMITTED; zone supervisor notified. | I, E |
| AC-6.2 | Complaint state machine allows only documented transitions; invalid ones return `409 INVALID_STATE_TRANSITION`. | I, U |
| AC-6.3 | Resolve requires a note; reject requires a reason; reopen is Municipal Admin only. | I, S |
| AC-6.4 | Citizen sees only own complaints; other user's complaint ID returns `404`. | S |
| AC-6.5 | Every complaint status change adds a `complaint_status_history` row and notifies the citizen for public statuses. | I |
| AC-6.6 | Driver/worker reports road blockage or breakdown; incident arrives on live operations map and notifications for HIGH/CRITICAL. | I, E |
| AC-6.7 | Incident affects active route: system creates reoptimization recommendation only after explicit user action or trigger hook; never auto-applies in v1. | I |
| AC-6.8 | Open HIGH complaint raises the linked bin's priority score compared with the same bin without complaint. | U, I |
| AC-6.9 | Notifications can be marked read and mark-all-read; unread count updates in UI. | I, E |

## 7. Real-time

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-7.1 | WebSocket requires auth message within 5 s; missing/invalid token closes socket. | I, S |
| AC-7.2 | Subscribe to another municipality/zone/unassigned route/other user channel is denied and delivers no events. | S, I |
| AC-7.3 | Event payload includes `channel`, `event_id`, `sequence`, `occurred_at`, `event`, `data`; sequence increases per channel. | I |
| AC-7.4 | Client reconnects with backoff after disconnect, deduplicates repeated `event_id`, ignores older sequences, and refetches state from REST. | U, E |
| AC-7.5 | Token expiry closes the socket; expired access token cannot keep subscriptions alive. | I, S |

## 8. Analytics, reports, audit

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-8.1 | Analytics totals match fixture data exactly for period and zone filters, using municipality timezone date boundaries. | I |
| AC-8.2 | Zone Supervisor analytics returns zone data only; Municipal Admin returns municipality; Super Admin platform overview has no operational write actions. | I, S |
| AC-8.3 | Report request returns QUEUED; worker creates READY report with object key; download returns a short-lived redirect; expired report returns `409 REPORT_EXPIRED`. | I |
| AC-8.4 | Audit logs record all listed actions with actor, municipality, entity, before/after redaction, IP, request ID; app role cannot UPDATE or DELETE audit rows. | I, S |
| AC-8.5 | MA audit query is forced to own municipality even when another `municipality_id` is passed (ignored or 403; define: ignored and filtered). | S, I |

## 9. Simulator integration

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-9.1 | Test connection calls simulator health/meta and reports simulator version and contract `1.0`; mismatch or unreachable returns clear error without leaking token. | I, Sim |
| AC-9.2 | Unsafe base URLs (metadata IP, private IP without allowlist, external http, credentials in URL, redirecting host) are rejected by URL policy with no outbound request. | U, S |
| AC-9.3 | Experiment creates simulator run via `POST /api/v1/runs`, loops snapshot → decision → tick, and finishes via `POST /api/v1/runs/{id}/finish`. | I (mock), Sim (live) |
| AC-9.4 | Decision responses validate against simulator `decision-response.schema.json`; commands obey limits and include required fields. | Sim, U |
| AC-9.5 | HTTP 409 stale errors are handled by refetching snapshot and retrying, max 3 per round; persistent conflict fails experiment with `SIMULATOR_CONFLICT`. | U |
| AC-9.6 | Simulator down, 401, 422, and command rejections are stored and shown in UI per error table; finish is attempted in all cases. | U, I |
| AC-9.7 | Experiment stores raw `simulator_facts`, `evaluator_metrics`, `system_reported`, `relay_errors`, `stop_reason`, and sanitized bundle; no score or ranking is computed or displayed. | I, Sim |
| AC-9.8 | Compare returns raw metrics side by side for 2–5 completed experiments of the same municipality. | I |
| AC-9.9 | Running an experiment changes no production rows except experiment row/audit/notifications; verified by DB snapshot comparison. | I, Sim |
| AC-9.10 | No file or process under `simulator/` is modified by any SMS test, script, or app code. | M, CI grep |
| AC-9.11 | Two experiments on the same instance cannot run at the same time (second stays PENDING or gets `409 EXPERIMENT_ALREADY_RUNNING` per API rule: create returns 409 if one is RUNNING). | I |

## 10. Security

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-10.1 | All T1–T20 threat scenarios in the security doc have at least one passing test (where automatable). | S |
| AC-10.2 | Passwords stored as Argon2id hashes; no plaintext or reversible password storage anywhere; logs contain no passwords/tokens. | I, M |
| AC-10.3 | Uploaded images are validated, re-encoded, EXIF-stripped; invalid or oversized files rejected; unreferenced uploads expire. | I, S |
| AC-10.4 | CORS rejects origins outside allowlist; security headers present on frontend and API responses. | S, M |
| AC-10.5 | Rate limits active on documented scopes; 429 includes `Retry-After`. | I, S |
| AC-10.6 | Idempotent critical endpoints store and replay responses; conflicting reuse returns `409 IDEMPOTENCY_KEY_REUSED`. | I |
| AC-10.7 | `pip-audit` and `npm audit --omit=dev` report no high or critical vulnerabilities in CI. | CI |
| AC-10.8 | Secrets absent from repository history and API responses; `.env.example` has placeholders only. | M, S |

## 11. Frontend and PWA

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-11.1 | Every screen in S-01..S-70 exists at the documented route and checks its permission guard. | E, M |
| AC-11.2 | Every list screen has loading skeleton, empty state, and error state with retry. | M, E |
| AC-11.3 | Field screens work at 375 px width with touch targets ≥ 44 px; camera input opens on mobile for photo capture. | E, M |
| AC-11.4 | PWA manifest and service worker registered; app shell loads when offline; offline action banner appears and queued actions sync. | E |
| AC-11.5 | Map falls back to schematic view when tiles fail to load. | E, U |
| AC-11.6 | Route guards redirect each role to its correct home; unauthorized route shows `/403`. | E, U |
| AC-11.7 | Accessibility: forms have labels, focus states visible, modals trap focus, status not conveyed by color alone. | M, U |

## 12. Deployment and operations

| ID | Criterion | Proof |
| --- | --- | --- |
| AC-12.1 | `docker compose up` with documented steps starts db, redis, minio, mailpit, api, worker, beat, frontend; `/api/v1/health/ready` returns ready. | M, CI |
| AC-12.2 | Migrations run from empty PostGIS database and downgrade/upgrade cleanly in CI. | CI |
| AC-12.3 | CI runs backend lint/typecheck/tests, frontend lint/typecheck/tests/build, and E2E workflow. | CI |
| AC-12.4 | Staging deploy workflow runs migrations before app rollout and smoke-tests health and login. | CI, M |
| AC-12.5 | Production simulator integration disabled by default; enabling requires explicit env flag and allowlist. | I, M |
| AC-12.6 | Backup restore drill completed and documented in staging. | M |
| AC-12.7 | Structured logs include request ID and exclude secrets; monitoring alerts defined and tested in staging. | M, I |
| AC-12.8 | README setup steps let a new developer run the app and tests locally. | M |

## 13. Phase exit rules

A phase is complete only when:

1. All acceptance criteria for that phase pass in CI or are documented manually verified.
2. Migrations upgrade from previous phase and downgrade cleanly.
3. OpenAPI and frontend types are in sync.
4. No new high/critical security findings.
5. Documentation reflects the implemented behavior; no screen exists without a working backend endpoint.
6. Simulator repository is unchanged.
