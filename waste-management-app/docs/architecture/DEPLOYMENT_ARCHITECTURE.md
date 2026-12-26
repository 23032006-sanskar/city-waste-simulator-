# Deployment Architecture

## 1. Environments

| Environment | Purpose | Frontend | Backend | Database | Redis | Storage | Simulator |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Local | Development | Vite dev server | Uvicorn reload in container or host | PostGIS container | Redis container | MinIO container | Separately from `../simulator/` (locked) |
| Staging | Demos, integration tests, E2E, simulator benchmarks | Vercel preview / staging site | Container host (staging service) | Managed Postgres + PostGIS (staging) | Managed Redis (staging) | S3-compatible staging bucket | Staging simulator host or VPN-only host, allowlisted |
| Production | Real operations | Vercel production domain | Container host, 2+ replicas | Managed Postgres + PostGIS with PITR | Managed Redis with persistence | S3-compatible bucket, versioned | Disabled by default (`INTEGRATION_SIMULATOR_ENABLED=false`) |

## 2. Local development (Docker Compose)

Services in `waste-management-app/docker-compose.yml`:

| Service | Image | Port | Notes |
| --- | --- | --- | --- |
| `db` | `postgis/postgis:16-3.4` | 5432 (optional host) | `POSTGRES_DB=sms`, user/password from `.env`, healthcheck `pg_isready` |
| `redis` | `redis:7-alpine` | 6379 | `--appendonly no` in dev |
| `minio` | `minio/minio` | 9000 API, 9001 console | Buckets created by `scripts/create_buckets.py` (or MinIO init job) |
| `mailpit` | `axllent/mailpit` | 1025 SMTP, 8025 UI | Catches invite/reset emails in dev |
| `api` | build `backend/Dockerfile` (dev target) | 8000 | `uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`, mounts backend source |
| `worker` | same image, `celery -A app.workers.celery_app worker -Q optimization,simulator,reports,notifications,maintenance -c 2` | — | mounts backend source |
| `beat` | same image, `celery -A app.workers.celery_app beat` | — | maintenance schedules |
| `frontend` | Node 24 image | 5173 | `npm run dev -- --host 0.0.0.0`, `VITE_API_BASE_URL=http://127.0.0.1:8000` |
| `simulator` | not part of Compose | 8000 on its own process? Conflict with API 8000. Use simulator on host port 8010 when running locally: `uvicorn main:app --port 8010` from `../simulator/` | Locked, run separately by developer |

Port rule: SMS API uses 8000 by default; when running the local simulator at the same time, start the simulator on 8010 to avoid conflict. Documented in `.env.example`.

Compose commands (run from `waste-management-app/`):

```bash
cp .env.example .env
docker compose up -d db redis minio mailpit
docker compose run --rm api alembic upgrade head
docker compose up api worker beat frontend
```

Frontend runs on host or container. Seed demo data: `docker compose exec api python -m scripts.seed_demo` loads a demo municipality explicitly flagged `is_demo=true`.

Health checks: API `/api/v1/health` (liveness) and `/api/v1/health/ready` (DB + Redis). Worker health via container healthcheck (`celery inspect ping`).

## 3. Production topology

```mermaid
flowchart LR
    U[Users] -->|HTTPS/WSS| FE["Vercel / CDN (frontend)"]
    U -->|HTTPS/WSS| LB["Container platform ingress / TLS"]
    LB --> API["API container replicas (2+)"]
    API --> PG[("Managed PostgreSQL + PostGIS, backups + PITR")]
    API --> RDS[("Managed Redis")]
    API --> S3[("S3-compatible object storage")]
    API --> Q["Redis queues"]
    Q --> WK["Worker container (queues: optimization, reports, notifications, maintenance)"]
    Q --> WKS["Worker container (queue: simulator, concurrency 1)"]
    WK --> PG
    WKS --> PG
    API --> MAIL["Transactional email provider"]
    WKS -.->|only if enabled, allowlisted| SIMH["Staging simulator host"]
```

- **Frontend:** Vercel or any static host; build output `frontend/dist`; env `VITE_API_BASE_URL=https://api.<domain>` and `VITE_WS_URL=wss://api.<domain>/api/v1/ws`. Rewrites for SPA fallback to `index.html`.
- **Backend:** Docker image from `backend/Dockerfile` (multi-stage, `python:3.12-slim`, non-root user, no dev dependencies, healthcheck). Start command `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2` (replicas scale horizontally). Migrations run as a release step, not in app startup.
- **Worker:** same image, different command; separate worker for `simulator` queue with concurrency 1 to enforce experiment serialization together with the Redis lock.
- **Database:** managed PostgreSQL 16 with PostGIS extension available. Connection pooling via SQLAlchemy `asyncpg` pool (pool_size per replica), plus provider pooler (PgBouncer) for serverless-style workloads if needed.
- **Redis:** managed Redis 7; TLS URL (`rediss://`); separate logical DBs not used in production (single DB, key prefixes).
- **Storage:** S3-compatible (AWS S3, Cloudflare R2, or similar); private buckets; CORS not needed for uploads (backend handles multipart); lifecycle rules expire `sms-reports` objects after 2 days and clean orphan uploads.
- **Simulator:** separate host not managed by SMS production. In production disabled by default. Enabling requires explicit env flag, allowlisted base URL, secure network path (private network/VPN), and admin approval.

## 4. Environment variables

`.env.example` in `waste-management-app/` documents all variables (placeholders only).

| Variable | Required | Example | Notes |
| --- | --- | --- | --- |
| `APP_ENV` | yes | `local` / `staging` / `production` | Controls debug, docs visibility, cookie secure |
| `APP_NAME` | no | `Smart Waste Management System` | |
| `API_BASE_PATH` | no | `/api/v1` | Fixed in v1 |
| `DATABASE_URL` | yes | `postgresql+asyncpg://sms:pass@db:5432/sms` | Async SQLAlchemy URL |
| `ALEMBIC_DATABASE_URL` | yes (migrations) | `postgresql+psycopg://sms:pass@db:5432/sms` | Sync driver for Alembic |
| `REDIS_URL` | yes | `redis://redis:6379/0` | `rediss://` in managed production |
| `JWT_SECRET` | yes | 64-hex random | ≥ 32 bytes; rotate to log out all sessions |
| `ACCESS_TOKEN_MINUTES` | no | `15` | |
| `REFRESH_TOKEN_DAYS` | no | `7` | |
| `COOKIE_SECURE` | no | `true` | `false` only in local http |
| `CORS_ORIGINS` | yes | `http://localhost:5173` | Comma list of allowed origins |
| `FRONTEND_BASE_URL` | yes | `http://localhost:5173` | Used in email links |
| `S3_ENDPOINT_URL` | yes | `http://minio:9000` | Empty for AWS S3 |
| `S3_REGION` | yes | `ap-south-1` | |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | yes | dev placeholders | Secret manager in staging/prod |
| `S3_BUCKET_IMAGES` | no | `sms-images` | |
| `S3_BUCKET_REPORTS` | no | `sms-reports` | |
| `S3_PUBLIC_ENDPOINT_URL` | no | `http://localhost:9000` | Used for presigned URL host in dev |
| `EMAIL_BACKEND` | no | `smtp` / `console` / `api` | Local dev uses `smtp` to Mailpit or `console` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | conditional | `mailpit`, `1025`, ... | |
| `EMAIL_API_KEY` | conditional | — | If `EMAIL_BACKEND=api` |
| `MAX_REQUEST_BYTES` | no | `2097152` | |
| `MAX_IMAGE_BYTES` | no | `5242880` | |
| `IMAGE_MAX_PIXELS` | no | `25000000` | Decompression bomb cap |
| `LOCATION_RETENTION_DAYS` | no | `90` | |
| `RATE_LIMIT_ENABLED` | no | `true` | Tests may disable selectively |
| `TRUSTED_PROXY_HOPS` | no | `1` | Client IP resolution behind proxy |
| `SIMULATOR_ENABLED` | no | `true` (local/staging) | Disables simulator routes and worker task in production if false |
| `SIMULATOR_ALLOWED_HOSTS` | no | `simulator.internal` | Allowlist for non-loopback hosts |
| `SIMULATOR_ALLOW_HTTP` | no | `false` | True only for loopback local mode |
| `SIMULATOR_DEFAULT_TIMEOUT_SECONDS` | no | `15` | |
| `SIM_TOKEN_<NAME>` | conditional | — | Simulator bearer tokens referenced by `credential_ref`; never in DB |
| `DEMO_DATA_ENABLED` | no | `false` | Allows seeding in non-production only |
| `LOG_LEVEL` | no | `INFO` | |
| `SENTRY_DSN` | no | — | Error tracking (optional) |
| `METRICS_ENABLED` | no | `true` | `/metrics` exposure |
| `VITE_API_BASE_URL` | frontend | `http://localhost:8000` | Build-time |
| `VITE_WS_URL` | frontend | `ws://localhost:8000/api/v1/ws` | Build-time |

## 5. CI/CD (GitHub Actions)

Workflows in `waste-management-app/.github/workflows/`:

1. **`backend-ci.yml`** (push/PR touching backend or docs):
   - `ruff check` and `ruff format --check`
   - `mypy app`
   - service containers: `postgis/postgis:16-3.4`, `redis:7`
   - `alembic upgrade head`
   - `pytest` unit + integration (excluding `simulator` marker), coverage report
   - `pip-audit`
   - OpenAPI drift check (generate schema, compare with committed frontend file)
2. **`frontend-ci.yml`**:
   - `npm ci`
   - `tsc --noEmit`
   - `eslint`
   - `npm run test -- --run`
   - `npm run build`
   - `npm audit --omit=dev`
3. **`e2e.yml`** (on PR to main / manual):
   - Docker Compose up, migrate, seed test data, start API + frontend preview
   - Playwright tests (desktop + mobile viewport)
   - Upload traces/screenshots on failure
4. **`deploy.yml`** (on tag or main after CI passes):
   - Build and push backend image with commit SHA tag
   - Run `alembic upgrade head` as a pre-deploy job against staging/production database (manual approval for production)
   - Trigger frontend deploy on Vercel (or upload `dist`)
   - Run smoke tests: `/api/v1/health/ready`, login as test admin on staging
   - Rollback: redeploy previous image tag and (if migration is backward compatible) keep schema; migrations follow expand/contract pattern for zero-downtime changes
5. **`simulator-contract.yml`** (manual / nightly):
   - Start simulator from a checkout of the simulator repo at the pinned commit (job clones the public repo and runs its venv/pytest? Simulator is locked; this workflow only starts its server) or use a configured `SIMULATOR_BASE_URL`
   - Run pytest `-m simulator`

## 6. Migrations and release procedure

1. Backward-compatible migrations first (add nullable column/table), deploy code that uses it, remove old fields in a later release (expand/contract).
2. Release step runs `alembic upgrade head` once (single job) before new API pods roll.
3. No automatic migration on app startup; startup only checks schema revision and reports mismatch in readiness (fail readiness if DB revision is behind code expectation? Decision: log an error and fail ready if migration is pending).
4. Downgrade tested in CI for every migration; production rollback uses previous image when schema remains compatible.

## 7. Monitoring and logging

- Structured JSON logs (stdout) from API and worker: `timestamp`, `level`, `service`, `request_id`, `user_id`, `method`, `path`, `status`, `duration_ms`, `message`; worker logs include `job_id`, `experiment_id`, queue, duration.
- Metrics via Prometheus `/metrics` (internal): HTTP request count/latency per route template, 5xx count, DB pool usage, Redis errors, queue depth, job success/failure counters, WS connections, rate-limit hits, experiment duration.
- Health: `/api/v1/health` liveness, `/api/v1/health/ready` checks DB/Redis/S3 head? readiness checks DB and Redis only (S3 not critical for basic reads; include S3 check with 2 s timeout optional).
- Alerts (staging/production): 5xx rate > 2 % for 5 min; readiness failing; queue backlog > 100 or oldest job > 10 min; experiment failures > 3 in 30 min; DB CPU/storage thresholds; repeated 401/429 spikes.
- Error tracking: Sentry optional (`SENTRY_DSN`); PII scrubbing enabled; request ID included.
- Uptime checks on `/api/v1/health` from external monitor.

## 8. Backup and recovery

- PostgreSQL: provider PITR with 7-day window; daily snapshot retained 30 days; weekly restore test in staging with documented RPO 5 min / RTO 2 h targets.
- S3: versioning on image bucket; report bucket lifecycle expiration; accidental delete recoverable within version retention.
- Redis: not a source of truth; queue loss is recovered by reconciliation task that requeues QUEUED jobs older than 5 minutes; rate-limit windows reset harmlessly.
- Secrets: stored in platform secret manager; rotation procedure documented. `JWT_SECRET` rotation logs out all users.
- Runbook docs to be written in Phase 8 (`docs/operations/RUNBOOK.md`, `BACKUP_RESTORE.md`, `INCIDENT_RESPONSE.md`).

## 9. Scaling notes

- API replicas stateless; WebSocket fan-out via Redis pub/sub works across replicas.
- SQLAlchemy async pool per replica (`pool_size=5`, `max_overflow=10` default; tune with provider limits).
- Celery worker separate containers per queue group; `simulator` queue single worker concurrency 1.
- PostGIS indexes support nearby queries; analytics queries cached in Redis 60 s and backed by composite indexes; heavy report generation is async.
- Image and report traffic served via presigned S3 URLs, not through API.

## 10. Cost and simplicity notes for an individual developer

- Local: Docker Compose only (db, redis, minio, mailpit, api, worker, beat, frontend). No Kubernetes.
- Staging/production: one small container host + managed Postgres + managed Redis + Vercel + object storage tiers with free/low-cost plans where available. Simulator runs locally or on a small separate VM only when experiments run.
- One backend image, one frontend build, one database. No service mesh, no microservices, no extra queues.
