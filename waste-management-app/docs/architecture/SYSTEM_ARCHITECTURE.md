# System Architecture

## 1. Context

Smart Waste Management System (SMS) is one production system with three deployable parts: a stateless API, a worker for background jobs, and a static frontend. It uses PostgreSQL + PostGIS, Redis, and S3-compatible storage as managed backing services. The City Waste Simulator is a separate system used only for algorithm experiments.

```mermaid
flowchart LR
    subgraph Users
        C[ Citizen PWA ]
        F[ Field PWA: Driver, Worker ]
        A[ Admin and Supervisor Web/PWA ]
        S[ Super Admin ]
    end

    subgraph SMS["Smart Waste Management System"]
        FE["Frontend (React PWA/Vercel)"]
        API["FastAPI API /api/v1 + WebSocket"]
        W["Celery Worker"]
        RS["Redis: cache, rate limits, pub/sub, locks, queue"]
        DB[("PostgreSQL 16 + PostGIS")]
        OBJ[("S3-compatible storage: images, reports")]
        OPT["Optimization engine package app/optimizer"]
    end

    subgraph External
        EMAIL[Email provider]
        SIM["City Waste Simulator (locked, separate)"]
    end

    C & F & A & S --> FE --> API
    API --> DB
    API --> RS
    API --> OBJ
    API --> OPT
    API --> EMAIL
    W --> DB
    W --> RS
    W --> OBJ
    W --> OPT
    W -->|"HTTP contract 1.0 via simulator adapter"| SIM
    API -->|"HTTP contract 1.0: connection test, profiles, scenarios"| SIM
```

## 2. Separation boundary with the simulator

| Boundary rule | Enforcement |
| --- | --- |
| No simulator Python imports | SMS `pyproject.toml` has no dependency on simulator code; lint rule blocks imports from `simulator`; CI grep check |
| No shared database | Simulator has no database; SMS never reads `simulator/benchmark/runs.json` |
| HTTP only, contract `1.0` | Single adapter module `app/integrations/simulator/client.py` using `httpx` |
| Public data only to simulator | Experiment requests contain only plan data and city profiles; no users, citizens, complaints, or credentials |
| No simulator writes to production | Adapter experiments write only `simulation_experiments`, `external_event_inbox`, and audit logs |
| No production credentials in simulator | Simulator token lives only in SMS environment secrets and is sent only to simulator endpoints |
| Production optimizer independent | `app/optimizer/` imports only `dataclasses`, `datetime`, `math`, `heapq`, `collections`, `uuid`, `json` |

## 3. Container responsibilities

### 3.1 Frontend (static PWA)
- React SPA served by Vercel or any static host/CDN.
- Calls the API at `VITE_API_BASE_URL` over HTTPS.
- Uses a WebSocket at `wss://.../api/v1/ws`.
- Stores access token in memory and refresh token in an `HttpOnly`, `Secure`, `SameSite=Strict` cookie? Decision: refresh token is returned in JSON and kept in memory plus persisted in `localStorage`? Security trade-off. **Choice:** access token held in memory and refreshed via `POST /api/v1/auth/refresh` using a refresh token stored in an `HttpOnly; Secure; SameSite=Strict` cookie scoped to `/api/v1/auth`. This reduces XSS token theft. CSRF risk for refresh is limited because the endpoint rotates the token and requires same-site cookie; also send a custom header `X-Requested-With: sms-web`. CORS allowlist restricts origins.
- Service worker caches app shell and static assets; caches GET responses for field screens with a clear "offline copy" marker.

### 3.2 API (FastAPI)
- Stateless. Any number of replicas behind a load balancer.
- Handles auth, authorization, CRUD, optimistic checks, file upload validation, WebSocket endpoint, and enqueues background jobs.
- Publishes domain events to Redis pub/sub after transaction commit.
- Never runs long optimization or simulator calls inside a request. Optimizer runs in the Celery worker.

### 3.3 Worker (Celery)
- Queues: `optimization`, `simulator`, `reports`, `notifications`, `maintenance`.
- Default concurrency 2; `simulator` queue concurrency 1 per simulator instance enforced with Redis lock.
- Tasks are idempotent by job ID and use database row locking (`SELECT ... FOR UPDATE SKIP LOCKED`) to claim jobs.

### 3.4 PostgreSQL + PostGIS
- Source of truth for all production data.
- Geometry stored in `geography(Point, 4326)` for bins, complaints, incidents, vehicles locations, and `geography(Polygon, 4326)` for municipality and zone boundaries. Wards store boundary geometry and an optional centroid point; depots store a point.
- Trigram indexes (`pg_trgm`) for name and code search on bins, complaints, and users.

### 3.5 Redis
- Rate limits (`ratelimit:*`), Celery broker and result backend, pub/sub for WebSocket fan-out, job locks (`lock:experiment:{instance_id}`), short-lived permission cache, email-verification throttle.
- Never the only store of business data. Losing Redis loses only caches, locks, and queued job delivery; jobs remain in DB tables and a reconciliation task requeues QUEUED jobs older than 5 minutes.

### 3.6 S3-compatible storage
- Buckets: `sms-images` (complaint, record, incident photos), `sms-reports` (generated reports).
- Images are validated and re-encoded by the API before upload. Keys are random UUID paths: `{municipality_id}/{kind}/{yyyy}/{mm}/{uuid}.webp`.
- Access uses short-lived presigned GET URLs (5 minutes) generated by the API after authorization. Buckets are private.

## 4. Key data flows

### 4.1 Real-time update
1. Service commits a DB change (for example task completed).
2. Outbox-like helper writes to `audit_logs` and calls `realtime.publish(channel, event)` after commit.
3. Redis pub/sub message reaches API replicas holding WebSocket connections.
4. API filters subscribers by authorized channel and sends JSON event with monotonically increasing `sequence` from Redis `INCR channel:{name}:seq`.
5. Clients deduplicate on `event_id`; on reconnect they refetch REST data and reset their sequence.

### 4.2 Optimization job
1. API validates request and creates `optimization_jobs` row QUEUED with `input_hash`.
2. Celery task loads data into pure dataclasses, runs `app/optimizer/` pipeline, validates results, and in one transaction writes route/task rows (for plan jobs) or a result payload (for simulation jobs).
3. Job row updated SUCCEEDED/FAILED with `result_summary` or `error_code` + `error_message`.
4. API returns job on GET; frontend polls or receives realtime `optimization.updated`.

### 4.3 Simulator experiment
1. API creates `simulation_experiments` PENDING; worker acquires Redis lock `lock:experiment:{instance_id}`.
2. Adapter starts a simulator run, loops snapshot → optimize → commands → tick, finishes the run, fetches the run record, stores raw metric groups.
3. Any relay/contract error stops the experiment, stores `relay_errors`, sets status FAILED or COMPLETED with the simulator stop reason, and releases the lock.
4. Production tables are never written during this flow.

### 4.4 Image upload
1. Client calls `POST /api/v1/uploads/images` with multipart file and `Idempotency-Key`.
2. API checks auth, size (≤ 5 MB), magic bytes, decodes with Pillow, rejects decompression bombs, re-encodes to WebP/JPEG without EXIF, stores in S3, records an `audit_logs` entry? Upload itself is not audited; attachment to complaint or record is audited.
3. Returns `{object_key, content_type, width, height}`. The key is attached later to a complaint, incident, or collection record.
4. Download uses `GET /api/v1/media/{object_key}` which checks permission and scope for the linked entity, then returns a 302 redirect to a presigned URL valid for 5 minutes.

## 5. Environments

| Environment | Purpose | Data | Simulator |
| --- | --- | --- | --- |
| Local | Development | Seeded demo data, labelled demo | Run locally from `../simulator/` |
| Staging | Tests, demo, simulator benchmarks | Non-production test data | Local network or staging simulator host, allowlisted |
| Production | Real operations | Real municipal data | Disabled by default; `INTEGRATION_SIMULATOR_ENABLED=false` |

## 6. Deployment topology

```mermaid
flowchart TB
    U[Browser / PWA] --> CDN["Vercel / CDN (frontend)"]
    U -->|HTTPS + WSS| PROXY["Reverse proxy / platform TLS"]
    PROXY --> API1["API replica 1"]
    PROXY --> API2["API replica 2"]
    API1 & API2 --> PG[("Managed PostgreSQL + PostGIS")]
    API1 & API2 --> RD[("Managed Redis")]
    API1 & API2 --> S3[("S3-compatible bucket")]
    API1 & API2 --> Q["Celery queue in Redis"]
    Q --> WK["Celery worker"]
    WK --> PG
    WK --> RD
    WK --> S3
    WK -.->|experiments only| SIM["Simulator host"]
```

## 7. Architecture constraints and trade-offs

- **Modular monolith, not microservices:** one database transaction can cover task completion, route version replacement, and records; simpler local development; modules split along clear service boundaries so a future split is possible.
- **Celery only where justified:** optimization and experiments are slow; reports are slow; notifications can be in-process but fan-out and email need retries; cleanup is periodic. Simple CRUD stays in the request path.
- **No production data in simulator:** mapping is done in memory per experiment; only run IDs and metrics are stored.
- **GPS honesty:** vehicle markers show "last seen" time and go stale after 3 minutes. No marker is shown without a recorded location from an identified source.
- **Single-writer rule for routes:** published routes are immutable; new versions are new rows. Approval gates every replacement.
- **Seed demo data:** clearly marked `is_demo=true` on seeded municipality and shown with a "Demo data" banner in UI.
