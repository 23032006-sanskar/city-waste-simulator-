# Project Directory Structure

Everything for the main application lives in `waste-management-app/`. The simulator stays outside at `../simulator/` and is never copied or imported.

```
waste-management-app/
├── README.md                          project overview and quick start
├── docker-compose.yml                 local dev: db, redis, minio, mailpit, api, worker, beat, frontend
├── .env.example                       all environment variables with safe local defaults
├── .gitignore                         env, caches, node_modules, dist, build output
├── docs/
│   ├── architecture/                  this blueprint (19 documents)
│   ├── operations/                    Phase 8: runbook, backup/restore, incident response
│   └── adr/                           short architecture decision records (optional, Phase 8)
├── .github/
│   └── workflows/
│       ├── backend-ci.yml
│       ├── frontend-ci.yml
│       ├── e2e.yml
│       ├── simulator-contract.yml
│       └── deploy.yml
├── scripts/
│   ├── seed_demo.py                   explicit demo data seed (municipality flagged is_demo)
│   ├── seed_test_data.py              deterministic data for E2E tests
│   ├── backtest_prediction.py         offline predictor backtest report
│   ├── create_buckets.py              create local MinIO buckets
│   └── check_docs_links.py            markdown relative link check
├── backend/
│   ├── pyproject.toml                 dependencies, ruff/mypy/pytest config
│   ├── Dockerfile                     multi-stage build, non-root runtime
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/                  one migration per change, linear history
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                    FastAPI app factory, middleware, routers, startup checks
│   │   ├── core/
│   │   │   ├── config.py              settings from env
│   │   │   ├── clock.py               injectable UTC now
│   │   │   ├── db.py                  async engine/session, get_db
│   │   │   ├── redis.py               client, locks, cache helpers
│   │   │   ├── security.py            Argon2id, JWT, token hashing
│   │   │   ├── permissions.py         permission constants, role defaults
│   │   │   ├── deps.py                current user, require_permission, scope
│   │   │   ├── scope.py               scope_filter, assert_can_access
│   │   │   ├── errors.py              AppError, handlers, error envelope
│   │   │   ├── pagination.py          Page params/responses, sort whitelist
│   │   │   ├── events.py              domain events, post-commit dispatch
│   │   │   ├── storage.py             S3 client, presign, image validation
│   │   │   ├── rate_limit.py          Redis limiter dependency
│   │   │   ├── logging.py             JSON logs, request ID, redaction
│   │   │   └── email.py               EmailSender interface + SMTP/API/console backends
│   │   ├── modules/
│   │   │   ├── auth/                  login, refresh, register, reset, verify, invite
│   │   │   ├── identity/              users, roles, permissions, refresh_tokens
│   │   │   ├── organizations/         municipalities, zones, wards, depots, boundaries
│   │   │   ├── infrastructure/        bins, road_nodes, road_segments
│   │   │   ├── observations/          sensors, bin_observations, fill series
│   │   │   ├── fleet/                 vehicles, location history, drivers, workers, teams, shifts
│   │   │   ├── collection/
│   │   │   │   ├── plans/             collection plans + wards
│   │   │   │   ├── routes/            routes, route_events, lifecycle, validation
│   │   │   │   └── tasks/             tasks, records, completion, verification
│   │   │   ├── optimization/          optimization_jobs, input builder, job runner, explanations
│   │   │   ├── incidents/             incidents
│   │   │   ├── complaints/            complaints + status history
│   │   │   ├── notifications/         notifications, event handlers
│   │   │   ├── analytics/             aggregate queries, public cleanliness summary
│   │   │   ├── reports/               report jobs, CSV/PDF builders
│   │   │   ├── audit/                 append-only audit writer/reader
│   │   │   ├── media/                 image upload, authorized download
│   │   │   ├── integration/           integration_instances, simulation_experiments,
│   │   │   │                          external_event_inbox, experiment runner, comparison
│   │   │   └── health/                liveness, readiness, metrics
│   │   ├── optimizer/                 pure algorithm package (no DB/HTTP imports)
│   │   │   ├── contracts.py
│   │   │   ├── validation.py
│   │   │   ├── graph.py
│   │   │   ├── prediction.py
│   │   │   ├── priority.py
│   │   │   ├── routing.py
│   │   │   ├── reoptimize.py
│   │   │   └── version.py
│   │   ├── integrations/
│   │   │   └── simulator/             pure HTTP adapter for contract 1.0
│   │   │       ├── client.py
│   │   │       ├── schemas.py
│   │   │       ├── errors.py
│   │   │       ├── mapping.py
│   │   │       ├── runner.py
│   │   │       └── url_policy.py
│   │   ├── realtime/                  WebSocket endpoint, channel auth, Redis broker
│   │   │   ├── router.py
│   │   │   ├── auth.py
│   │   │   ├── channels.py
│   │   │   └── broker.py
│   │   ├── workers/                   Celery app, queues, beat schedule, wrappers
│   │   │   ├── celery_app.py
│   │   │   └── tasks.py
│   │   └── models_registry.py         imports all ORM models for Alembic metadata
│   └── tests/
│       ├── conftest.py
│       ├── factories.py
│       ├── fixtures/                  contract schema copies? referenced by path; sample payloads
│       ├── unit/                      optimizer, priority, prediction, permissions, transitions
│       ├── integration/               API + DB + Redis tests per module
│       ├── security/                  IDOR, auth, upload, rate limit, WS, SSRF tests
│       ├── simulator/                 adapter mock tests + live contract tests (marker simulator)
│       └── contract/                  OpenAPI/schema drift tests
└── frontend/
    ├── package.json
    ├── package-lock.json
    ├── tsconfig.json
    ├── vite.config.ts                 Vite + PWA plugin
    ├── tailwind.config.ts
    ├── postcss.config.js
    ├── eslint.config.js
    ├── index.html
    ├── .env.example                   VITE_API_BASE_URL, VITE_WS_URL
    ├── public/
    │   └── icons/                     PWA icons (192, 512, maskable)
    ├── e2e/                           Playwright specs + config
    │   ├── playwright.config.ts
    │   └── specs/
    └── src/
        ├── main.tsx
        ├── App.tsx
        ├── routes.tsx
        ├── app/                       providers, query client, error boundary, auth bootstrap
        ├── api/                       fetch client, per-resource API modules, realtime client, types
        ├── stores/                    auth, ui, map Zustand stores
        ├── lib/                       permissions, formatting, geo, validation, offline queue
        ├── hooks/                     usePermission, useChannel, useGeolocation, useOnlineStatus
        ├── components/
        │   ├── ui/                    generic accessible primitives
        │   ├── layout/                shells, guards, navigation
        │   ├── map/                   Leaflet map components + fallback
        │   ├── charts/                KPI and chart wrappers
        │   └── feedback/              banners, status, error states
        ├── features/                  one folder per feature (screens, queries, mutations)
        ├── styles/
        └── test/                      Vitest setup, msw handlers, fixtures
```

## Directory purposes

| Path | Purpose | Not for |
| --- | --- | --- |
| `backend/app/core/` | Shared kernel: config, security, DB, permissions, errors, events, storage, limits | Feature business logic |
| `backend/app/modules/` | Vertical feature modules; each owns its tables, service, schemas, router | Cross-module SQL (call the owner service) |
| `backend/app/optimizer/` | Pure algorithms and contracts used by production jobs and simulator bridge | DB queries, HTTP calls, FastAPI dependencies |
| `backend/app/integrations/simulator/` | Only place that talks to the simulator HTTP API | Reading simulator files, imports from simulator, storing production data |
| `backend/app/realtime/` | WebSocket auth and channel fan-out | Business rules |
| `backend/app/workers/` | Celery app and task entry points that call module services | Duplicate business logic |
| `backend/alembic/versions/` | Ordered schema migrations | Seed data (use scripts) |
| `backend/tests/` | Automated tests per level | Production code |
| `frontend/src/features/` | Screens and feature logic per role/module | Generic UI primitives |
| `frontend/src/components/` | Reusable presentational components | Data fetching |
| `frontend/src/api/` | Typed API calls, auth refresh, error normalization, WebSocket client | Component state |
| `frontend/e2e/` | Playwright workflows | Unit tests |
| `docs/architecture/` | This blueprint | Runtime config |
| `scripts/` | One-off and maintenance scripts invoked explicitly | App startup side effects |
| `.github/workflows/` | CI/CD pipelines | Secrets in plain text |

## Rules for keeping the tree clean

- One table = one owning module. New table goes in the module that owns its lifecycle.
- No `utils.py` dumping ground; helpers belong to the module or `core/`.
- No empty folders created before needed; structure is the target layout, created phase by phase.
- Frontend feature folder may export only its route components and hooks used by other features.
- Generated files (`openapi.json`, frontend API types) are committed and checked in CI.
- Simulator source is never vendored into this tree.

## Phase mapping (what gets created when)

| Phase | Directories created |
| --- | --- |
| 1 | `backend` skeleton (core, auth, identity, organizations, audit, health), `alembic`, compose base, frontend skeleton (auth, shells, guards), CI base |
| 2 | `bins`, `observations`, `fleet`, `media`, `realtime` base, admin screens |
| 3 | `collection/plans`, `collection/routes`, `collection/tasks`, driver/worker screens |
| 4 | `app/optimizer/`, `modules/optimization`, optimize and approval screens |
| 5 | `incidents`, `complaints`, live operations map, notifications |
| 6 | `analytics`, `reports`, notification polish |
| 7 | `integrations/simulator`, `modules/integration`, simulator screens, contract tests |
| 8 | deployment workflows, `docs/operations`, RLS optional, hardening |
