# Testing Strategy

## 1. Test levels and tools

| Level | Scope | Tools |
| --- | --- | --- |
| Backend unit | Pure functions: optimizer, priority, prediction, validation, permissions, state transition guards, formatters | pytest, pytest-cov |
| Backend integration | API + real PostgreSQL/PostGIS + Redis; migrations; transactions; auth; file upload with MinIO or fake | pytest, httpx `AsyncClient` (ASGITransport), test database container via Docker Compose or `testcontainers` |
| Simulator contract | Adapter against real locked simulator over HTTP; schema compatibility | pytest marked `simulator`, requires `SIMULATOR_BASE_URL` and a running simulator (`simulator/.venv314/Scripts/python.exe -m uvicorn main:app --port 8000`) |
| Frontend unit/component | Hooks, guards, forms, state views, offline queue, realtime dedup | Vitest, React Testing Library, msw |
| E2E | Full workflows across frontend and backend | Playwright (Chromium; mobile viewport project for field flows) |
| Security | IDOR, auth, uploads, rate limits, WebSocket, SSRF | pytest integration + dedicated suites |
| Optimization | Constraints, edge cases, determinism, property checks | pytest + hypothesis for invariants |
| Migration | Upgrade from empty to head; downgrade/upgrade on a copy | pytest + alembic CLI in CI |

CI gate: backend unit + integration + frontend tests + lint/typecheck + build. Simulator contract tests run in a separate scheduled/manual job (they need the simulator process). E2E runs on preview/staging after build or in CI with Docker Compose. Coverage is reported; no percentage gate in early phases; Phase 4+ requires optimizer module line coverage ≥ 85 % (measured by pytest-cov).

## 2. Test environment

- `backend/tests/conftest.py`: session-scoped PostGIS container (image `postgis/postgis:16-3.4`), runs `alembic upgrade head`, per-test transaction rollback, factories for municipalities, zones, wards, depots, bins, users of each role, vehicles, teams, shifts, plans, routes.
- Redis: test Redis DB (compose service) with flush per test; rate-limit limiter uses an injectable fake clock.
- S3: MinIO container or `moto` mock; image tests use small generated images (Pillow) including malformed files.
- Time: all services take `now` from injectable clock; tests freeze time (freezegun) for shift windows and predictions.
- Frontend: msw handlers generated from sample fixtures kept in `frontend/src/test/fixtures/`; Playwright uses seeded demo data in a test database (script `scripts/seed_test_data.py`).

## 3. Unit tests

### 3.1 Priority scoring
- Each component formula at 0, mid, 1 boundaries (fill 0/50/100; overflow before/after horizon; rate 0/ref; age 0/72h; complaint severities; importance 1–5).
- Confidence fallback: S=1 equals evidence; S=0 equals fallback (0.5A+0.3I+0.2C); mid values.
- Flags: NO_DATA, LOW_CONFIDENCE, STALE, NO_COLLECTION_HISTORY, INACCESSIBLE.
- Weight validation: sums != 1 rejected; negative rejected; custom weights change ranking predictably.
- Determinism and tie-break order.
- Worked example from the optimization doc returns 58.9 (±0.1).

### 3.2 Prediction
- Rate from two clean observations; noisy observations ignored by weighted median; collection drops (y increases) discard interval; interval <10 min ignored.
- Location-type prior when <2 intervals; PRIOR_RATE flag.
- EWMA smoothing with 3+ points; raw level with fewer.
- Time-of-day multiplier clipped [0.5, 2.0]; fewer than 3 samples → 1.0.
- Time-to-overflow: full bin → 0; zero rate → None; normal case formula.
- Staleness: projection capped at 100.
- Backtest script runs on synthetic series and reports MAE below a fixed threshold on the fixture.

### 3.3 Route algorithms
- Dijkstra: shortest path on directed graph; one-way respected; blocked edges skipped; unreachable returns None; tie-break by distance then road_id.
- A*: same result as Dijkstra on random small graphs (hypothesis).
- Insertion: picks minimum delta position; capacity blocks overload; shift end blocks late arrival; incompatible waste skipped; deterministic order on equal scores.
- 2-opt: improves or keeps travel time; never violates time window or one-way; returns same route if no improvement.
- Reoptimization: completed bins untouched; remaining redistributed on breakdown; blocked edge on active path forces new path; no feasible vehicle → excluded list; replacement version number increments.
- Route validation catches: path not starting at current node, one-way violation, blocked edge, capacity overflow, incompatible waste, inaccessible bin, arrival past shift end, duplicate stops.

### 3.4 Capacity and invariants (hypothesis property tests)
- For any generated plan, returned routes never exceed vehicle capacity; every stop appears at most once per route and at most once across all routes of the plan; every route starts and ends at a depot; every leg exists in the graph and respects direction.

### 3.5 Permission and state transitions
- Every role against the permission matrix (table-driven test from a single source constant).
- Scope helpers: municipality admin, zone supervisor, driver, worker, citizen filters.
- Transition tables for route, task, record, shift, complaint, incident, job, experiment: allowed transitions pass, forbidden raise `INVALID_STATE_TRANSITION`.
- Idempotency hash mismatch, missing key, stored replay.
- Prediction/priority settings validation.

## 4. Integration tests

### 4.1 Database and migrations
- Empty database → `alembic upgrade head` succeeds; `downgrade base` then upgrade succeeds.
- Constraint tests: unique bin code per municipality among non-deleted; worker single active team; shift overbooking exclusion; one live route per shift; one live record per task; cross-municipality FK rejection.
- Soft delete behavior.
- Audit log append-only grant test (UPDATE/DELETE denied for app role in local compose).

### 4.2 Authentication
- Register → verify email → login; unverified citizen cannot create complaint.
- Refresh rotation; reuse revokes family; logout revokes.
- Password reset flow; expired token rejected.
- Invite flow sets password once.
- Suspended user login blocked; existing refresh revoked.
- Rate limits return 429 with `Retry-After`.

### 4.3 Collection tasks
- Complete task: task COMPLETED, record PENDING_REVIEW, route stays IN_PROGRESS, events emitted, audit row.
- Complete last task: route COMPLETED, event logged.
- Duplicate completion with same `Idempotency-Key` returns same record; different key returns 409 `TASK_ALREADY_COMPLETED`.
- Photo required setting true blocks completion without photo.
- Skip task with each reason; OTHER requires note.
- Verify record; reject record reopens task and reopens completed route if needed.
- Worker from another team cannot complete (403).

### 4.4 Route publication and reoptimization
- Optimize plan → draft routes OPTIMIZED with tasks; job SUCCEEDED; explanations present.
- Submit approval → approve → publish; driver/worker notifications; tasks PENDING; route visible to assigned driver.
- Publish replacement version: old route SUPERSEDED, old unfinished tasks CANCELLED, new tasks present, completed tasks unchanged on old route, transaction atomic (simulate failure → no partial state).
- Cancel allowed before start; blocked after IN_PROGRESS.
- Manual edit rejected after publish; infeasible manual edit returns 409 with details.
- Feasibility re-check blocks approval when capacity exceeded.

### 4.5 Complaint lifecycle
- Create → history row → notification to zone supervisor.
- Assign → status ASSIGNED; in progress → resolve requires note → resolved → closed; reject with reason; invalid transitions 409; reopen MA only.
- Citizen sees only own complaints; other user's complaint 404.
- Open HIGH complaint raises bin score in optimization (tested with fixture data).

### 4.6 Incident and realtime
- Incident create emits realtime event; WS subscriber in same municipality receives; subscriber in another municipality does not.
- Task completion broadcasts to `route:{id}:progress` and `municipality:{id}:operations`.
- Notification inbox fallback when not connected.

### 4.7 Reports and analytics
- Report job creates READY row with object key; download returns redirect; expired report expired by cleanup.
- Analytics endpoints return numbers matching fixture calculations for period and zone filters.

### 4.8 Simulator adapter (httptest/mock transport and live contract tests)
- Mock transport tests: snapshot → optimizer input mapping; decision construction with exact `based_on_tick`, `based_on_world_version`, unique IDs; command mapping for dispatch/route/move/collect/return; conflict retry (409 stale) refetches snapshot and retries up to 3; command rejection updates bridge model; finish called in finally; metrics extraction from run record; sanitized error messages; timeout and size caps.
- Schema tests: Pydantic models validate the simulator JSON Schema examples; decision responses validate against `simulator/contracts/decision-response.schema.json`.
- Live contract tests (marked `simulator`, opt-in with `SIMULATOR_BASE_URL`): health/meta version check; connection test; list profiles/scenarios; start manual run on `normal_monday.yaml` with small `max_rounds`; full experiment loop collects at least one bin; run finishes; metrics groups present; experiment isolation (no production rows changed). These tests do not modify the simulator repository. The simulator writes its own `benchmark/runs.json` (ignored runtime file); tests use the live simulator on a temporary port if configured or the provided URL.

## 5. End-to-end tests (Playwright)

1. **Admin plan to driver start:** Municipal Admin logs in → creates plan → runs optimization → reviews draft → submits approval → approves → publishes → driver sees route on `/driver`.
2. **Driver and worker collection:** driver starts shift → starts route → worker opens task → uploads photo → completes with weight → supervisor verifies record → route completes when all tasks done.
3. **Supervisor monitoring:** supervisor sees live progress updates on operations map (one WS event assertion), verifies pending record, rejects a bad record and sees task reopen.
4. **Citizen complaint to resolution:** citizen registers, verifies email (test token from mail catcher), submits complaint with photo → supervisor assigns → status to IN_PROGRESS → resolves with note → citizen sees timeline and notification.
5. **Incident and reoptimization:** driver reports road blockage on active route → supervisor acknowledges → requests reoptimize → approves new version → driver sees new route version banner and new stop list.
6. **Cross-municipality guard (E2E smoke):** user of city A opens city B complaint URL → sees "Complaint not found".
7. **Mobile viewport:** worker flow at 375×812: tap targets ≥ 44 px, photo input, task completion, offline banner shown when context goes offline and queue syncs on reload online (Playwright offline mode).
8. **PWA installability check:** manifest and service worker registered; offline shell loads cached home page (assert title).

## 6. Security tests

| Test | Expectation |
| --- | --- |
| Citizen A opens citizen B complaint (list/detail/status attempts) | 404, no data leaked, `ACCESS_DENIED` audit where applicable |
| Municipal Admin A fetches bin/vehicle/route/complaint of B | 404 |
| Zone Supervisor A accesses zone B resource in same municipality | 403 |
| Driver A posts location for vehicle of shift B | 403/409 |
| Worker A completes task on team B route | 403 |
| Expired access token | 401 |
| Revoked/refresh-reused token | 401 and family revoked |
| Role escalation: MA tries `POST /users` with role `municipal_admin`/`super_admin`; ZS tries route approval | 403 |
| Malicious upload: text file renamed .jpg, SVG, 6 MB file, zip bomb, image with script payload | 415/413/422, no object stored |
| EXIF stripping: upload JPEG with GPS EXIF | Response image has no EXIF |
| Rate limit abuse on login, upload, complaint create | 429 with `Retry-After` |
| WebSocket: subscribe to foreign municipality channel, user channel of another user, no auth, expired token | Error / close, no events delivered |
| SSRF: metadata IP, private IP, redirect from external host, http external URL | Rejected by URL policy; no outbound request made |
| Idempotency: publish route twice with same key; complete task twice with different keys | Single effect, correct 409/duplicate response |
| Sort/filter injection: `sort=created_at;DROP TABLE` | 422 |

## 7. Cross-checks in CI

- Every router operation has an auth dependency (static test iterates FastAPI routes, allows only explicit public list).
- Every route listed in [SCREEN_SPECIFICATION.md](SCREEN_SPECIFICATION.md) exists in the frontend route table (a small doc-link test is optional; manual review in Phase 8).
- OpenAPI drift check: generated `openapi.json` equals committed `frontend/src/api/openapi.json`.
- Doc link check: markdown relative links in `docs/architecture/` resolve to existing files.

## 8. Acceptance test mapping

Acceptance criteria are in [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md). Each criterion names the test type that proves it (unit, integration, E2E, security, manual). Phase exit requires its acceptance tests green in CI (E2E can run in the staging job if CI resources are limited).
