# Security Architecture

## 1. Principles

- Deny by default: every endpoint requires authentication and a permission unless explicitly public (login, register, password reset, public bins, public cleanliness summary, health).
- The server is the only authority. The UI hides actions but never decides access.
- Data isolation by municipality, zone, and ownership is enforced in services and repositories.
- Secrets stay in environment variables or a secret manager. No secret in the repository, database, logs, or API responses.
- Every important operational decision is auditable.

## 2. Authentication

| Control | Implementation |
| --- | --- |
| Password hashing | Argon2id via `argon2-cffi`, parameters: time_cost=3, memory_cost=64 MiB, parallelism=4, hash_len=32, salt_len=16; rehash on login when params change |
| Password policy | 8–128 chars, at least one letter and one digit; check against a small common-password blocklist (top 10k); no forced periodic rotation |
| Access token | JWT HS256, 15 min, claims `sub`, `role`, `municipality_id`, `zone_ids`, `type=access`, `jti`, `iat`, `exp`; secret ≥ 32 bytes from `JWT_SECRET` |
| Refresh token | 256-bit random, stored SHA-256 hashed; cookie `sms_refresh` (`HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/v1/auth`); 7 days; rotated on every use |
| Refresh reuse detection | Reusing a revoked/replaced token revokes the whole `family_id` and audits `REFRESH_TOKEN_REUSED` |
| Logout | Revokes refresh family and clears cookie |
| Email verification | 32-byte token in Redis, 24 h TTL, single use; required for citizen write actions (complaints, uploads for complaints) |
| Invite flow | Staff accounts start INVITED with no password hash; one-time set-password token 24 h; single use |
| Password reset | Token in Redis, 30 min TTL, single use; revokes all refresh tokens; always generic response to prevent enumeration |
| Login throttling | 10 attempts per 5 min per IP+email; 30 per 15 min per IP; 429 with `Retry-After`; failed attempts audited |
| Token storage in browser | Access token in memory only; refresh token in HttpOnly cookie; no tokens in `localStorage` |
| Suspension | `status` SUSPENDED/DISABLED blocks login and refresh; refresh family revoked immediately; access tokens expire within 15 min (permission cache invalidated on change) |

## 3. Authorization and isolation

- Permission check dependency on every route (`require_permission("bins.manage")`).
- Scope resolution from the database (`user_roles`, `drivers`, `workers`, team membership, shift assignment).
- Service-level object checks (`assert_can_access`) before any read or write.
- List endpoints always apply `scope_filter` in SQL.
- Cross-municipality access returns `404`; same-municipality out-of-zone access returns `403`.
- Request bodies cannot set `municipality_id` for non-platform roles; the server sets it.
- Foreign references validated for same municipality (`CROSS_MUNICIPALITY_REFERENCE`).
- Field workers can only mutate their own assigned route/shift/task state; driver location accepted only for assigned vehicle during ACTIVE shift; task completion only for the route team while route is IN_PROGRESS.
- Citizen access to complaints is restricted to own rows in every query and detail call.
- Permission cache in Redis (60 s) keyed by `user_id`; invalidated by `role.changed` and user suspend/role change events.
- Phase 8 optional Postgres RLS as defense in depth (see database doc section 13).

## 4. Input validation and injection

- Pydantic v2 schemas for every request body and query parameter; strict types, length limits, enum checks, coordinate bounds.
- SQLAlchemy 2.0 parameterized queries only; no string-built SQL; raw SQL in analytics uses bound parameters and whitelisted sort columns.
- Sort field whitelist per endpoint; invalid sort → 422.
- Response serialization from Pydantic models only; no ORM object returned directly.
- JSON body size cap at reverse proxy and app (`MAX_REQUEST_BYTES`, default 2 MB; uploads separate 5 MB).
- File uploads handled in their own endpoint with strict validation.
- HTML output escaped by React; no `dangerouslySetInnerHTML` on user content; user text never interpreted as Markdown.
- URL fields validated with the outbound URL policy.
- Email/phone normalized and validated; case-insensitive email uniqueness (`citext`).

## 5. Rate limiting

Redis fixed-window limiter keyed by user ID when authenticated, else IP. Response 429 with `Retry-After` and JSON error envelope. Trusted proxy hop count from env `TRUSTED_PROXY_HOPS` for real client IP.

| Scope | Limit |
| --- | --- |
| Global per user | 300 requests/min (API), 600/min for GET |
| Global per IP (unauthenticated) | 60 requests/min |
| Login | 10 per 5 min per IP+email; 30 per 15 min per IP |
| Register | 5 per hour per IP |
| Forgot password | 3 per 15 min per email; 10 per hour per IP |
| Upload image | 60 per hour per user |
| Complaint create | 10 per hour per citizen |
| Optimization run | 20 per hour per municipality |
| Simulator experiment create | 10 per hour per user; plus one running per instance |
| Report create | 20 per hour per municipality |

Simulator instance side rate limits (429) are respected by the adapter (wait once per `Retry-After`, max 60 s).

## 6. CORS and browser security headers

- `CORS_ORIGINS` explicit allowlist (frontend origin only); `allow_credentials=true` only for that origin; methods GET, POST, PATCH, PUT, DELETE; headers `Authorization`, `Content-Type`, `Idempotency-Key`, `X-Requested-With`.
- Never `*` with credentials.
- Security headers on API and static host: `Strict-Transport-Security` (max-age 31536000; includeSubDomains), `Content-Security-Policy` (frontend: `default-src 'self'`, `connect-src 'self' <API origin>`, `img-src 'self' data: blob: https://*.tile.openstreetmap.org https://unpkg.com`, `script-src 'self'`, `style-src 'self' 'unsafe-inline'` for Leaflet CSS? Prefer self-hosted Leaflet CSS; allow unpkg only if needed), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`, `Permissions-Policy: geolocation=(self), camera=(self), microphone=()`.
- Leaflet assets: self-host in the frontend build or allow `unpkg.com` in CSP; decision for implementation: self-host Leaflet CSS/JS to keep CSP strict; OpenStreetMap tiles allowed in `img-src`.
- CSRF: access token in `Authorization` header is not sent cross-site automatically; refresh endpoint requires `X-Requested-With: sms-web`, same-site cookie, and CORS allowlist. SameSite=Strict cookie.

## 7. Image upload security

1. Auth + rate limit + size cap (5 MB) checked before reading fully.
2. Read up to cap + 1 byte; reject if over.
3. Verify magic bytes with Pillow (`Image.open(...).verify()`), allowing JPEG, PNG, WebP only. Reject SVG, GIF, PDF disguised as image.
4. Set `Image.MAX_IMAGE_PIXELS` to a sane limit (25 MP) to block decompression bombs.
5. Re-encode to WebP (quality 82, max dimension 2048 px, EXIF orientation applied, then all metadata stripped). Re-encoding removes payloads and EXIF GPS from citizens.
6. Store with random key under municipality prefix; content type set from our encoder, not the client.
7. Never serve uploads directly from the S3 bucket; download only via `GET /api/v1/media/{key}` after authorization, returning a 5-minute presigned URL. Response includes `Content-Disposition: inline` and `X-Content-Type-Options: nosniff`.
8. Object key ownership: a key can be attached only by the uploader (recorded in a short-lived Redis entry `upload:{key}` → user_id, 24 h) to prevent attaching another user's uploads.
9. Orphan uploads not attached within 24 h are deleted by maintenance task.

## 8. Outbound requests and SSRF

- Simulator base URL validated by `url_policy.py`: https only (http only loopback in local mode or allowlisted host), no credentials in URL, DNS resolution re-checked per request, blocked metadata/link-local/multicast/private IP ranges unless allowlisted.
- Redirects disabled. Proxy environment ignored (`trust_env=False`).
- Response size cap 10 MB, JSON depth cap 12, timeouts enforced.
- Error messages returned to users are sanitized; raw network errors are logged server-side with request ID.
- Simulator token is sent only to the configured base URL; it is never forwarded to the decision app or anywhere else.

## 9. Secrets management

| Secret | Env var | Storage |
| --- | --- | --- |
| JWT signing key | `JWT_SECRET` | Secret manager / CI secret |
| Database URL | `DATABASE_URL` | Secret manager |
| Redis URL | `REDIS_URL` | Secret manager |
| S3 credentials | `S3_ACCESS_KEY`, `S3_SECRET_KEY` | Secret manager |
| Email provider key | `EMAIL_API_KEY` / SMTP password | Secret manager |
| Simulator tokens | referenced by `credential_ref` name (e.g. `SIM_TOKEN_BHUBANESWAR`) | Env/secret manager |
| Presign key | part of S3 config | Secret manager |

Rules: `.env` is gitignored; `.env.example` has placeholders only; CI uses repository secrets; secrets never logged (logger redaction filter for keys matching token, password, secret, authorization); tokens never returned in API responses; `integration_instances.credential_ref` holds only the variable name.

## 10. Audit logging

Logged actions include: login success/failure, logout, password reset, invite sent/accepted, role/permission changes, user suspend/activate, municipality create/update, CRUD on bins/vehicles/teams/shifts/plans, optimization job create/cancel, route submit/approve/reject/publish/cancel/start/supersede, manual route edits, task start/complete/skip, record verify/reject, complaint creation/status/assign/escalate, incident create/status/resolve, experiment create/cancel/completion, integration instance changes, access denied, override actions.

Each entry: municipality, actor user ID + email snapshot + role, action, entity type + ID, before/after redacted JSON (no password hashes, tokens, secrets, full PII beyond changed fields), IP, user agent, request ID, time. Table is append-only at the DB grant level. Audit writes run in the same transaction as the change (except `LOGIN_FAILED`, `ACCESS_DENIED` which are standalone).

## 11. Data protection and backups

- Transport: HTTPS/TLS everywhere in staging and production; HSTS.
- At rest: managed database and object storage encryption (provider default).
- Backups: daily full base backup + continuous WAL archiving (managed Postgres PITR) with 7-day PITR window and 30-day daily retention; S3 versioning + lifecycle. Restore drill documented and run monthly in staging (see deployment doc).
- Data minimization: citizens' phone optional; no ID documents; photos are only operational evidence. Location history for vehicles only (not citizens). Complaint location is the reported issue location.
- Retention: vehicle location 90 days; read notifications 180 days; reports files 24 h; expired tokens/keys cleaned hourly.
- Access to production DB limited to platform admins via secret manager and break-glass procedure. No direct DB access from developer laptops to production.

## 12. WebSocket authorization

- First message must authenticate with a valid access token within 5 s; otherwise close code 4401.
- Every subscribe message checks channel permissions against the user's role, municipality, zones, assignment, and ownership (see API doc section 12).
- Channel lists are capped (20 per connection); event payloads contain only fields the channel audience may see (for example, citizen channels are never subscribed to operations channels).
- Server does not trust client-provided channel strings; it parses and validates UUIDs and checks access.
- Token expiry closes sockets at expiry (timer per connection) with code 4401; clients reconnect with a fresh token.
- No private data broadcast to `municipality:*` outside that municipality; `zone:*` checks zone scope; `route:*` checks assignment/team/zone; `user:*` checks `user_id == caller`.

## 13. Idempotency and critical operation safety

- Idempotency keys as specified in the API doc (24 h retention, request hash binding).
- Task completion, route publishing/supersession, shift start/end, record verify/reject use row locks and status guards inside one transaction.
- A rejected or repeated request never produces a duplicate record, route version, or notification.
- Optimizer jobs and experiments run at most once per job ID (status claim with `FOR UPDATE`).

## 14. Threat scenarios and mitigations

| # | Threat | Mitigation |
| --- | --- | --- |
| T1 | Citizen changes complaint ID in URL to read another citizen's complaint | Ownership check in service; other user's complaint returns 404; test in security suite |
| T2 | Municipal Admin of city A guesses a bin/route/vehicle ID from city B | Municipality scope in every query; 404 for other municipality; audit `ACCESS_DENIED` |
| T3 | Zone Supervisor edits a bin in another zone of the same city | Zone scope check returns 403; covered by tests |
| T4 | Driver reads another driver's route or posts location for another vehicle | Assignment check: caller driver must own the shift/vehicle; 403 |
| T5 | Worker completes a task for a route not assigned to their team | Team membership + active route check; 403/409 |
| T6 | Stolen refresh token reused after rotation | Rotation + reuse detection revokes family; audit log |
| T7 | Brute force login or password reset abuse | Rate limits, generic responses, lockout delay, audit failed attempts |
| T8 | XSS via complaint description or bin name | React escaping, no raw HTML rendering, CSP, input length limits; output encoded |
| T9 | Malicious image (polyglot, SVG script, decompression bomb, EXIF GPS leak) | Magic byte + Pillow verify, re-encode to WebP stripping metadata, pixel cap, size cap, isolated media route |
| T10 | SSRF through simulator base URL (e.g. cloud metadata) | URL policy blocks private/link-local/metadata, DNS re-check, redirects off, allowlist for exceptions |
| T11 | SQL injection through filters or sort | Parameterized queries, whitelisted sort columns, Pydantic validation |
| T12 | IDOR on media keys (guessing object keys) | Random UUID keys, authorization on referencing entity, presigned short-lived URLs, uploader ownership |
| T13 | WebSocket subscription to another municipality's channel | Per-subscribe authorization, UUID validation, user/zone/municipality checks, tests |
| T14 | Replay of route publish or task completion requests | Idempotency keys + DB state guards + row locks; duplicate request returns stored result |
| T15 | Cross-site request forgery on refresh/logout | SameSite=Strict cookie, custom header requirement, strict CORS allowlist, Path-scoped cookie |
| T16 | Unapproved route change via manual edit after publish | Published routes immutable in service; PATCH allowed only DRAFT/OPTIMIZED; approval required for new version |
| T17 | Token or secret leakage in logs or errors | Redaction filter, generic error bodies, `request_id` correlation, no tokens in URL logs |
| T18 | Malicious custom simulator scenario events | Validated by simulator `/api/v1/scenarios/validate` and SMS schema before enqueue; size caps |
| T19 | Denial of service via expensive optimization or experiments | Rate limits, job size limits (≤1000 bins), single experiment per instance, queue isolation, timeouts |
| T20 | Dependency vulnerability | Pinned dependencies, Dependabot, `pip-audit` and `npm audit` in CI |

## 15. Security testing and operations

- Automated security tests in CI (see [TESTING_STRATEGY.md](TESTING_STRATEGY.md)): cross-municipality IDOR, role escalation, expired/reused tokens, upload attacks, rate limits, WebSocket authorization, SSRF URL cases.
- Dependency scanning: `pip-audit` (backend), `npm audit --omit=dev` (frontend), Dependabot alerts; CI fails on new high/critical findings.
- Static checks: `ruff` with security rules (`S` bandit rules optional), `mypy` strict on backend, `tsc --noEmit` on frontend.
- Logging: structured JSON logs with request ID, user ID (no PII beyond ID), route, status, duration; no passwords/tokens/bodies of auth endpoints.
- Monitoring: error rate, 5xx, auth failures spike, rate-limit hits, queue depth, experiment failures; alerts on thresholds (documented in deployment doc).
- Incident response: revoke keys, rotate `JWT_SECRET` (logs out everyone), disable compromised accounts, restore from PITR if data integrity affected, review audit logs. Runbook in `docs/operations/INCIDENT_RESPONSE.md` (Phase 8).
