# Architecture Overview — Smart Waste Management System

This is the master index for the architecture and technical specification of the Smart Waste Management System (SMS). The system lives in `waste-management-app/`. It is a separate system from the City Waste Simulator in `../simulator/`.

Status: architecture only. No application code exists yet. See [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) for the build order.

## 1. What this system is

SMS is an operational municipal waste-management platform. It handles real users, real bins, real vehicles, real collection work, citizen complaints, and production route planning.

The simulator is a test harness. It simulates a city and evaluates decision algorithms. SMS contains its own optimization engine and uses the simulator only to test and benchmark that engine.

| Concern | Smart Waste Management System | City Waste Simulator (locked) |
| --- | --- | --- |
| Purpose | Real operations and production decisions | Controlled simulation and evaluation |
| Users | Citizens, staff, drivers, workers, admins | Developers and testers |
| Data | Production municipal data in PostgreSQL | In-memory simulated world in the simulator process |
| Routing | Own optimization engine | None; checks commands mechanically |
| Persistence | PostgreSQL + PostGIS, Redis, S3 | Local JSON run file |
| Boundary | Never imports simulator code into production paths | Never gets SMS private data or credentials |

## 2. Locked simulator facts used by this design

Inspected at simulator commit `bd60737`:

- Contract version `1.0`, base path `/api/v1`.
- Public snapshot fields: `contract_version`, `run_id`, `scenario_id`, `tick`, `sim_time`, `world_version`, `simulator_version`, `city` (nodes, roads, weather), `bins`, `trucks`, `depots`, `observations`, `events`, `constraints`.
- Commands: `DISPATCH_TRUCK`, `SET_ROUTE`, `MOVE_ONE_STEP`, `COLLECT_BIN`, `RETURN_TO_DEPOT`, `CANCEL_UNSTARTED_TASK`.
- Manual run loop: `POST /api/v1/runs`, `POST /api/v1/commands`, `POST /api/v1/simulation/tick`, `POST /api/v1/runs/{run_id}/finish`.
- Auto relay: `POST /api/v1/benchmark/auto` POSTs the public snapshot as JSON to a decision URL, expects a contract `1.0` decision response. It sends no auth headers and does not retry.
- Optional simulator bearer token `SIM_API_TOKEN` protects non-GET requests.
- Simulator has one active world and one active run. It is a single-user local service.
- Run records keep `simulator_facts`, `system_reported`, and `evaluator_metrics` as raw facts. There is no score or ranking.

The simulator is frozen. SMS does not request new simulator endpoints and does not change its contracts.

## 3. Core architecture decisions

| Decision | Choice | Reason |
| --- | --- | --- |
| Backend shape | Modular monolith in Python/FastAPI | One deployable, clear module boundaries, easy for one developer |
| Database | PostgreSQL 16 + PostGIS 3.4, SQLAlchemy 2.0, Alembic | Relational integrity, spatial queries, typed migrations |
| Async work | Celery + Redis, only for optimization jobs, simulator experiments, reports, notifications, cleanup | Keeps HTTP requests fast; no unnecessary queues |
| Cache and realtime | Redis 7 for rate limits, locks, pub/sub, WebSocket fan-out | Single shared bus, short-lived state only |
| Auth | Email + password, Argon2id, short JWT access token, rotating refresh token | Standard, testable, revocable |
| Authorization | Permission codes + resource scoping + explicit scope checks in services | Role checks alone are not enough |
| Frontend | React 18, TypeScript, Vite, Tailwind, React Router, TanStack Query, Zustand, Leaflet, PWA | One responsive codebase for desktop and mobile |
| Optimization engine | Pure Python package `app/optimizer/` with no database imports | Testable, deterministic, reusable for production and simulation |
| Simulator adapter | HTTP client using contract `1.0` only | No code coupling, no shared database |
| Production vs simulation | Separate schemas, tables, services, and processes | No production data in simulation |
| GPS source | Driver mobile app during active shifts | No claim of tracking without a real source |

## 4. Document map

| Document | What it covers |
| --- | --- |
| [PRODUCT_REQUIREMENTS.md](PRODUCT_REQUIREMENTS.md) | Scope, actors, functional and non-functional requirements, out of scope |
| [USER_ROLES_AND_PERMISSIONS.md](USER_ROLES_AND_PERMISSIONS.md) | Six roles, permission codes, matrix, scope rules |
| [USER_WORKFLOWS.md](USER_WORKFLOWS.md) | End-to-end workflows and state machines |
| [SCREEN_SPECIFICATION.md](SCREEN_SPECIFICATION.md) | Every screen: roles, data, actions, states, mobile rules |
| [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) | System context, containers, data flow, boundaries |
| [BACKEND_ARCHITECTURE.md](BACKEND_ARCHITECTURE.md) | 21 modules, services, events, jobs, router map |
| [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md) | Frontend structure, routes, guards, state, maps, PWA |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | Full table definitions, indexes, constraints, relationships |
| [ER_DIAGRAM.md](ER_DIAGRAM.md) | Mermaid ER diagram |
| [API_SPECIFICATION.md](API_SPECIFICATION.md) | `/api/v1` endpoints, payloads, errors, pagination, idempotency |
| [OPTIMIZATION_ENGINE.md](OPTIMIZATION_ENGINE.md) | Ingestion, validation, priority scoring, prediction, routing, reoptimization |
| [SIMULATOR_INTEGRATION.md](SIMULATOR_INTEGRATION.md) | Simulator adapter, mapping, experiment flow, error handling |
| [SECURITY_ARCHITECTURE.md](SECURITY_ARCHITECTURE.md) | Auth, isolation, uploads, SSRF, rate limits, audit, threats |
| [TESTING_STRATEGY.md](TESTING_STRATEGY.md) | Unit, integration, E2E, security, optimization tests |
| [DEPLOYMENT_ARCHITECTURE.md](DEPLOYMENT_ARCHITECTURE.md) | Local Docker Compose, staging, production, CI/CD, env vars |
| [PROJECT_DIRECTORY_STRUCTURE.md](PROJECT_DIRECTORY_STRUCTURE.md) | Full folder tree and directory purposes |
| [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) | Phases 1–8 with tasks, tests, acceptance, dependencies |
| [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md) | Testable acceptance criteria for every major workflow |

## 5. Repository inspection summary

Inspected on 2026-12-26. No existing files were changed during inspection.

| Item | Finding |
| --- | --- |
| Repository | `smart-waste-system`, branch `master`, HEAD `bd60737`, public on GitHub |
| Root files | `README.md`, `LICENSE` (Apache-2.0), `.gitignore` |
| Existing simulator | `simulator/` — FastAPI app, fully tested (230 tests at last run), locked |
| Simulator reference docs | `simulator/docs/API_CONTRACT.md`, `ARCHITECTURE.md`, `BENCHMARK_METHODOLOGY.md`, `CITY_IMPORT.md`, `SCENARIO_AUTHORING.md` |
| Simulator schemas | `simulator/contracts/*.schema.json`, `openapi-integration.yaml` |
| SMS folder | `waste-management-app/` with one `README.md` and no code |
| Local runtime | Python 3.14.7, Node 24.19.0, npm 11.17.0 |
| Not installed locally | PostgreSQL/psql, Docker, Redis |
| Reusable from simulator | Contract `1.0` shapes, public snapshot schema, decision/command schemas, command and reason codes, simulator city demo profile as test data, run/benchmark endpoint behavior |
| Must be built separately | All SMS backend, frontend, database, optimizer, simulator HTTP adapter, tests, deployment |
| Must never be coupled | PostgreSQL ↔ simulator JSON file; SMS imports from `simulator/`; production entities in simulation payloads |

Gaps and assumptions:

- No production municipal data set exists. Real wards and boundaries must be loaded by a municipal admin after deploy. Development uses seeded demo data labelled as demo.
- No SMS backend/frontend skeleton exists yet.
- The simulator contract has no auth forwarding in its auto relay, so SMS starts experiments by driving manual simulator runs through its adapter. The simulator then never calls into SMS production endpoints.
- ML prediction is deferred. The first release uses statistical forecasting only.
- GPS comes from the driver PWA while a shift is active. There is no hardware GPS integration yet.
