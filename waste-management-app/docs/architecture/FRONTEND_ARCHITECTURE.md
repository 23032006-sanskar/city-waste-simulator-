# Frontend Architecture

## 1. Stack

| Concern | Choice |
| --- | --- |
| Framework | React 18 + TypeScript (strict) |
| Build | Vite 5 |
| Styling | Tailwind CSS 3 with a small design token file |
| Routing | React Router 6 (data router, lazy route modules) |
| Server state | TanStack Query v5 |
| Client state | Zustand (auth session UI state, map layer toggles, offline queue metadata) |
| Forms | react-hook-form + Zod resolvers |
| Maps | Leaflet 1.9 + react-leaflet; OpenStreetMap tiles; polyline and marker clustering |
| HTTP | native `fetch` wrapper (`api/client.ts`) with auth refresh |
| PWA | `vite-plugin-pwa` (Workbox): app shell precache, runtime cache for field GETs, update prompt |
| Charts | Recharts |
| Icons | lucide-react |
| Tests | Vitest + React Testing Library + msw; Playwright for E2E |

No UI kit dependency; Tailwind components keep the bundle small and accessible.

## 2. Folder structure

```
frontend/
├── index.html
├── package.json
├── tsconfig.json
├── vite.config.ts
├── tailwind.config.ts
├── public/
│   ├── icons/ (PWA icons 192, 512, maskable)
│   └── offline.html
└── src/
    ├── main.tsx
    ├── App.tsx
    ├── routes.tsx                 route table with lazy imports and guards
    ├── app/
    │   ├── queryClient.ts
    │   ├── ErrorBoundary.tsx
    │   ├── AuthProvider.tsx       session bootstrap, refresh, role home
    │   └── ToastProvider.tsx
    ├── api/
    │   ├── client.ts              base URL, JSON, auth refresh, error normalization
    │   ├── types.ts               shared API types (generated/checked from OpenAPI)
    │   ├── auth.ts, users.ts, orgs.ts, bins.ts, fleet.ts, collection.ts,
    │   ├── complaints.ts, incidents.ts, notifications.ts, analytics.ts,
    │   ├── reports.ts, audit.ts, optimization.ts, simulator.ts, media.ts
    │   └── realtime.ts            WebSocket client and channel subscriptions
    ├── stores/
    │   ├── authStore.ts           user, permissions, scope; tokens kept out of Zustand
    │   ├── uiStore.ts             theme, sidebar, toasts
    │   └── mapStore.ts            layer visibility, selected entity, map viewport
    ├── lib/
    │   ├── permissions.ts         hasPermission(user, code)
    │   ├── roleHome.ts            role -> landing path
    │   ├── format.ts              dates in municipality timezone, weights, distances
    │   ├── geo.ts                 coordinates, distance formatting
    │   ├── validation.ts          shared Zod schemas
    │   └── offlineQueue.ts        IndexedDB queue for field mutations
    ├── hooks/
    │   ├── usePermission.ts
    │   ├── useChannel.ts          subscribe to realtime channel with cleanup
    │   ├── useGeolocation.ts
    │   ├── useOnlineStatus.ts
    │   └── useDebounce.ts
    ├── components/
    │   ├── ui/                    Button, Input, Select, Modal, Sheet, Drawer,
    │   │                          Table, Card, Badge, Tabs, Skeleton, EmptyState,
    │   │                          ErrorState, ConfirmDialog, Pagination, FileInput
    │   ├── layout/                AppShell (desktop sidebar), TopBar, BottomNav,
    │   │                          FieldShell, RoleGuard, PermissionGuard, NotFound
    │   ├── map/                   MapView, BinMarkers, VehicleMarker, RouteLayer,
    │   │                          IncidentMarkers, LocationPicker, MapFallback
    │   ├── charts/                KpiCard, TrendChart, BarBreakdown, ProgressRing
    │   └── feedback/              OfflineBanner, RealtimeStatus, FormError, PhotoViewer
    ├── features/
    │   ├── auth/                  LoginPage, RegisterPage, ForgotPasswordPage,
    │   │                          ResetPasswordPage, VerifyEmailPage, AcceptInvitePage
    │   ├── dashboard/             PlatformDashboard, MunicipalDashboard
    │   ├── users/                 UsersPage, UserDrawer, CreateUserModal
    │   ├── organizations/         OrganizationsPage, ZonesWardsPage
    │   ├── bins/                  BinsPage, BinDrawer, BinForm, BinObservationsChart
    │   ├── fleet/                 VehiclesPage, VehicleDrawer, TeamsPage, ShiftsPage
    │   ├── scheduling/            PlansPage, PlanDrawer, ShiftsTab
    │   ├── optimization/          OptimizePage, PriorityExplainer, ExcludedBinsPanel
    │   ├── routes/                RouteApprovalPage, RouteMap, StopTable, VersionCompare
    │   ├── operations/            LiveOperationsPage, RouteProgressPanel
    │   ├── collection/            HistoryPage, RecordDrawer, VerifyActions
    │   ├── complaints/            ComplaintsPage, ComplaintDrawer, ComplaintForm,
    │   │                          ComplaintTrackingPage, CitizenComplaintsPage
    │   ├── incidents/             IncidentsPage, IncidentDrawer, IncidentForm
    │   ├── analytics/             AnalyticsPage
    │   ├── reports/               ReportsPage
    │   ├── audit/                 AuditLogsPage
    │   ├── simulator/             SimulatorInstancesPage, ExperimentsPage,
    │   │                          ExperimentForm, ExperimentResult, ExperimentCompare
    │   ├── driver/                DriverHome, AssignedVehicle, DailyRoute, Navigation,
    │   │                          StopDetails, DriverShiftSummary
    │   ├── worker/                WorkerHome, AssignedTasks, TaskVerify, PhotoCapture,
    │   │                          WorkerShiftSummary
    │   ├── citizen/               CitizenHome, NearbyBinsMap, PublicBinDetails,
    │   │                          CleanlinessCard
    │   └── shared/                ProfilePage, NotificationsPage, SettingsPage, HelpPage
    ├── styles/
    │   └── index.css
    └── test/                      setup.ts, msw handlers, render helpers
```

Purpose: feature folders hold screens, queries, mutations, and feature-only components. Shared components stay generic. API functions are grouped by resource, not by screen.

## 3. Route table

All `/app/*` routes require authentication. Each route declares the permission it needs; `PermissionGuard` redirects to `/403` when missing. Data-level scope is enforced by the API; the UI only shows data the API returns.

| Path | Screen | Roles | Permission guard |
| --- | --- | --- | --- |
| `/login` | S-01 | public | — |
| `/register` | S-02 | public | — |
| `/forgot-password` | S-03 | public | — |
| `/reset-password` | S-04 | public | — |
| `/accept-invite` | Set password for invited staff | public (token) | — |
| `/verify-email` | Email verification result | public | — |
| `/app/dashboard` | Platform or Municipal Dashboard (by role) | all staff/citizen redirect | redirect by role |
| `/app/organizations` | S-13 | super_admin | `platform.municipalities.manage` |
| `/app/users` | S-12 | super_admin, municipal_admin, zone_supervisor (read) | `users.read` |
| `/app/zones` | S-14 | municipal_admin, zone_supervisor (read), super_admin (read) | `zones.read` |
| `/app/bins` | S-15 | municipal_admin, zone_supervisor, super_admin (read) | `bins.read` |
| `/app/bins/:binId` | Bin detail drawer route | same | `bins.read` |
| `/app/vehicles` | S-16 | municipal_admin, zone_supervisor (read), super_admin (read) | `vehicles.read` |
| `/app/vehicles/:vehicleId` | Vehicle detail | same | `vehicles.read` |
| `/app/teams` | S-17 | municipal_admin, zone_supervisor (read), super_admin (read) | `teams.read` |
| `/app/shifts` | S-18 | municipal_admin, super_admin (read) | `shifts.read` |
| `/app/plans` | S-18 | municipal_admin, zone_supervisor (read), super_admin (read) | `plans.read` |
| `/app/plans/:planId` | Plan detail + optimization entry | same | `plans.read` |
| `/app/plans/:planId/optimize` | S-19 | municipal_admin, zone_supervisor (read), super_admin (read) | `plans.read` |
| `/app/routes/:routeId` | S-20 | municipal_admin, zone_supervisor (read), super_admin (read) | `routes.read` |
| `/app/operations` | S-21 | municipal_admin, zone_supervisor (read), super_admin (read) | `routes.read` |
| `/app/collection-history` | S-22 | municipal_admin, zone_supervisor, super_admin (read) | `records.read` |
| `/app/complaints` | S-23 | municipal_admin, zone_supervisor, super_admin (read) | `complaints.read` |
| `/app/complaints/:complaintId` | Complaint detail route | same | `complaints.read` |
| `/app/incidents` | S-24 | municipal_admin, zone_supervisor, super_admin (read) | `incidents.read` |
| `/app/incidents/:incidentId` | Incident detail route | same | `incidents.read` |
| `/app/analytics` | S-25 | municipal_admin, zone_supervisor, super_admin | `analytics.read` |
| `/app/reports` | S-26 | municipal_admin, zone_supervisor (read) | `reports.read` |
| `/app/audit-logs` | S-27 | super_admin, municipal_admin | `audit.read` |
| `/app/simulator` | S-28 | super_admin, municipal_admin (read) | `integrations.read` |
| `/app/simulator/experiments` | S-29 | super_admin, municipal_admin | `experiments.read` |
| `/app/simulator/experiments/:experimentId` | Experiment detail | same | `experiments.read` |
| `/app/profile` | S-05 | all authenticated | — |
| `/app/notifications` | S-06 | all authenticated | — |
| `/app/settings` | S-07 | all authenticated | — |
| `/app/help` | S-08 | all authenticated | — |
| `/driver` | S-40 | driver | role `driver` |
| `/driver/vehicle` | S-41 | driver | role `driver` |
| `/driver/route` | S-42 | driver | role `driver` |
| `/driver/route/navigate` | S-43 | driver | role `driver` |
| `/driver/route/stop/:taskId` | S-44 | driver | role `driver` |
| `/driver/incidents/new` | S-45 | driver | role `driver` |
| `/driver/summary` | S-50 | driver | role `driver` |
| `/worker` | S-46 | collection_worker | role `collection_worker` |
| `/worker/tasks` | S-47 | collection_worker | role `collection_worker` |
| `/worker/tasks/:taskId` | S-48 | collection_worker | role `collection_worker` |
| `/worker/incidents/new` | S-45 | collection_worker | role `collection_worker` |
| `/worker/summary` | S-50 | collection_worker | role `collection_worker` |
| `/citizen` | S-60 | citizen | role `citizen` |
| `/citizen/bins` | S-61 | public and citizen | — |
| `/citizen/bins/:binId` | S-62 | public and citizen | — |
| `/citizen/complaints/new` | S-63 | citizen | role `citizen` |
| `/citizen/complaints` | S-64 | citizen | role `citizen` |
| `/citizen/complaints/:complaintId` | S-65 | citizen | role `citizen` |
| `/403` | S-70 | authenticated | — |
| `*` | S-70 | any | — |

Role landing map: `super_admin` → `/app/dashboard`; `municipal_admin` → `/app/dashboard`; `zone_supervisor` → `/app/dashboard`; `driver` → `/driver`; `collection_worker` → `/worker`; `citizen` → `/citizen`.

## 4. API client and query management

- `api/client.ts` adds the `Authorization: Bearer <access>` header, `Accept: application/json`, and `X-Requested-With: sms-web`. It calls `credentials: "include"` only on auth endpoints for the refresh cookie.
- On `401`, one refresh attempt runs; concurrent 401s share a single refresh promise. Refresh failure clears auth state and goes to `/login?next=...`.
- Errors normalize to `ApiError { code, message, details, status, requestId }`.
- Query keys are typed arrays per resource, e.g. `["bins", filters]`, `["routes", routeId]`. Mutations invalidate the affected lists and detail keys.
- Query defaults: `staleTime` 30 s for admin data, 10 s for live screens; `retry` 1 for GET 5xx/network, never for 4xx. Field task queries use `networkMode: "offlineFirst"` with cached data and a stale badge.
- Pagination state lives in URL search params; TanStack Query `placeholderData: keepPreviousData` avoids layout flicker.
- `api/realtime.ts` connects to `/api/v1/ws`, authenticates with the access token in the first message, subscribes to allowed channels, reconnects with exponential backoff (1 s → 30 s), deduplicates events by `event_id`, ignores out-of-order sequences per channel, and triggers targeted query invalidation.

## 5. State management

| State | Where | Why |
| --- | --- | --- |
| Server data | TanStack Query | Caching, refetch, mutations |
| Auth user, permissions, scope | `authStore` + `AuthProvider` | Guards and UI capability checks |
| Access token | Module memory in `api/client.ts` | Not persisted; refresh via HttpOnly cookie |
| UI theme, sidebar | `uiStore` (persisted UI prefs only) | Local display state |
| Map layers, selected entity | `mapStore` | Shared across map components |
| Offline field queue | IndexedDB via `offlineQueue.ts` | Survives reload on flaky networks |

## 6. Permissions in the UI

- `usePermission(code)` drives visibility of buttons and menu items (defense in depth only).
- The API remains the authority. When the API returns 403, the UI shows a permission message and does not retry.
- Feature flags by role: `RoleGuard` redirects users away from other role home areas (`/driver` for driver only).
- Menu items are generated from a static map of route → permission, filtered by the user's permission list.

## 7. Responsive behavior

| Breakpoint | Admin/office screens | Field screens |
| --- | --- | --- |
| ≥ 1280 px (desktop) | Sidebar 256 px, tables with columns, side-by-side map, right drawers | Centered max-width 640 px shell |
| 768–1279 px (tablet) | Collapsed icon sidebar, tables become compact cards on < 1024 px, map above list | Full-width single column, larger controls |
| < 768 px (mobile) | Bottom navigation for top 4 destinations, cards instead of tables, drawers become full-screen sheets, approval and route-edit actions show "use a larger screen" notice | Full-width, 44 px touch targets, bottom action bars, camera-first inputs |

Map rules: Leaflet is lazy-loaded; if tiles fail, a simple SVG schematic map with markers and route lines is shown (`MapFallback`). No screen depends on internet map tiles to function.

## 8. PWA and offline

- `vite-plugin-pwa` precaches the app shell and static assets. Updates show "New version available — Reload".
- Runtime cache (NetworkFirst, 5 s timeout) for field GET endpoints: today's shift, route, tasks, bins on route.
- Offline mutations (start task, complete task with photo, skip task, create incident, location updates) go into an IndexedDB queue with `client_id`, `Idempotency-Key`, URL, method, body, and optional photo blob.
- Queue flushes in order when online. Server idempotency makes replays safe. A visible "N actions pending sync" badge appears in `FieldShell`.
- Unauthenticated drafts are not stored for citizen complaints beyond the form lifetime; image upload happens before submit with retry.
- Offline queue is per user ID and cleared on logout.

## 9. Accessibility and i18n readiness

- All inputs have labels; errors use `aria-describedby`; modals trap focus; color is never the only status sign (status text + icon).
- All labels go through a `t()` helper backed by `src/i18n/en.ts` in Phase 8; v1 ships English only with strings centralized.

## 10. Frontend testing

- Unit: permission helper, formatters, offline queue reducer, realtime dedup logic, Zod schemas.
- Component: critical forms and state views with msw-mocked API.
- E2E: Playwright covering the main workflows listed in [TESTING_STRATEGY.md](TESTING_STRATEGY.md).
