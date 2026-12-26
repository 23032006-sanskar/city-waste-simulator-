# User Roles and Permissions

## 1. Roles

Roles are fixed rows in `roles`. All six are distinct roles.

| Code | Name | Scope | Primary duties |
| --- | --- | --- | --- |
| `super_admin` | Super Admin | Platform (all municipalities) | Manage municipalities and municipal admins, roles and permissions, system configuration, integration instances, audit logs, platform monitoring |
| `municipal_admin` | Municipal Admin | One municipality | Manage wards/zones, bins, vehicles, users, teams, shifts, plans, routes, approvals, complaints, incidents, analytics, reports |
| `zone_supervisor` | Zone Supervisor | Assigned zone(s) | Monitor bins, teams, collection progress, exceptions; verify records; handle complaints and incidents in the zone; escalate |
| `driver` | Driver | Own shift, own vehicle, own route | View daily route, navigate stops, update task progress, report road blockages and breakdowns, end shift |
| `collection_worker` | Collection Worker | Own team shifts and assigned tasks | View assigned tasks, verify collection with photo and weight, report bin condition and incidents, view shift summary |
| `citizen` | Citizen | Own complaints and public info | Register, find nearby public bins, submit complaints with photo, track complaints, receive notifications |

## 2. Role assignment and scope

`user_roles` links a user to a role with optional scope:

| Role | `municipality_id` | `zone_id` | Rule |
| --- | --- | --- | --- |
| `super_admin` | NULL | NULL | Global |
| `municipal_admin` | required | NULL | Scoped to that municipality |
| `zone_supervisor` | required | required | Scoped to that zone; a user may have several supervisor rows for several zones |
| `driver` | required | NULL | Scoped through `drivers` profile and shifts |
| `collection_worker` | required | NULL | Scoped through `workers` profile, team membership, and tasks |
| `citizen` | NULL or set | NULL | Preferences only; access is limited to own resources |

Rules:

- A user has exactly one primary role in the first release. The schema supports several rows, but the API assigns one role.
- Changing a role is a Super Admin or Municipal Admin action (Municipal Admin cannot create or modify Super Admin or Municipal Admin accounts).
- A Municipal Admin cannot suspend or edit a Super Admin.
- Deleting a role assignment revokes access on the next request because permissions are checked from the database or a short-lived cache (≤ 60 s) keyed by `user_id` and invalidated on change.

## 3. Permission codes

Permissions use `resource.action` names. They are seeded in `permissions` and mapped to roles in `role_permissions`.

### Platform

| Code | Meaning |
| --- | --- |
| `platform.municipalities.manage` | Create, update, suspend municipalities |
| `platform.roles.manage` | Manage role-permission mappings and admin accounts |
| `platform.audit.read_all` | Read audit logs across all municipalities |
| `platform.integrations.manage` | Create and configure integration instances |
| `platform.monitoring.read` | Platform monitoring and system status |

### Municipal operations

| Code | Meaning |
| --- | --- |
| `municipality.read` | Read municipality profile and summary |
| `municipality.update` | Update own municipality profile |
| `zones.read`, `zones.manage` | Read / create-update-delete zones |
| `wards.read`, `wards.manage` | Read / manage wards |
| `depots.read`, `depots.manage` | Read / manage depots |
| `roads.read`, `roads.manage` | Read road network / import and update road nodes and segments |
| `bins.read`, `bins.manage` | Read / create-update-delete bins |
| `sensors.read`, `sensors.manage` | Read / register-update sensors |
| `vehicles.read`, `vehicles.manage` | Read / manage vehicles |
| `vehicles.location.update` | Send location for an assigned vehicle during an active shift |
| `users.read`, `users.manage` | Read / create-update-suspend users in scope |
| `teams.read`, `teams.manage` | Read / manage teams and members |
| `shifts.read`, `shifts.manage`, `shifts.execute` | Read / plan shifts / start and end own shift |
| `plans.read`, `plans.manage` | Read / manage collection plans |
| `routes.read`, `routes.manage` | Read / create-cancel draft routes |
| `routes.approve` | Approve or reject routes pending approval |
| `routes.publish` | Publish approved routes to drivers and workers |
| `routes.execute` | Start, progress, and end own assigned route |
| `tasks.read` | Read collection tasks in scope |
| `tasks.complete` | Mark own assigned task complete with collection record |
| `tasks.skip` | Skip own assigned task with a reason |
| `records.read`, `records.verify` | Read / verify or reject collection records |
| `complaints.create` | Submit a complaint |
| `complaints.read` | Read complaints in scope (citizen: own only) |
| `complaints.manage` | Assign, comment, change status |
| `complaints.resolve` | Resolve, reject, or close complaints |
| `incidents.report` | Report an incident |
| `incidents.read`, `incidents.manage`, `incidents.resolve` | Read / acknowledge-update / resolve incidents |
| `analytics.read` | View analytics |
| `cleanliness.read_public` | View public cleanliness summary |
| `reports.read`, `reports.generate` | List and download / create reports |
| `audit.read` | Read audit logs in own municipality |
| `optimization.read`, `optimization.run` | Read / run optimization jobs |
| `integrations.read` | Read integration instances |
| `experiments.read`, `experiments.run` | Read / run simulator experiments |
| `notifications.read_own` | Read and update own notifications (implicit for every authenticated user) |

## 4. Permission matrix

Legend: Y = allowed, — = denied. Scope limits apply to every Y.

| Permission | Super Admin | Municipal Admin | Zone Supervisor | Driver | Worker | Citizen |
| --- | --- | --- | --- | --- | --- | --- |
| `platform.municipalities.manage` | Y | — | — | — | — | — |
| `platform.roles.manage` | Y | — | — | — | — | — |
| `platform.audit.read_all` | Y | — | — | — | — | — |
| `platform.integrations.manage` | Y | — | — | — | — | — |
| `platform.monitoring.read` | Y | — | — | — | — | — |
| `municipality.read` | Y | Y | Y | — | — | — |
| `municipality.update` | — | Y | — | — | — | — |
| `zones.read` | Y | Y | Y | — | — | — |
| `zones.manage` | — | Y | — | — | — | — |
| `wards.read` | Y | Y | Y | Y | Y | Y |
| `wards.manage` | — | Y | — | — | — | — |
| `depots.read` | Y | Y | Y | Y | Y | — |
| `depots.manage` | — | Y | — | — | — | — |
| `roads.read` | Y | Y | Y | Y | — | — |
| `roads.manage` | — | Y | — | — | — | — |
| `bins.read` | Y | Y | Y | Y | Y | Y |
| `bins.manage` | — | Y | Y | — | — | — |
| `sensors.read` | Y | Y | Y | — | — | — |
| `sensors.manage` | — | Y | — | — | — | — |
| `vehicles.read` | Y | Y | Y | Y | — | — |
| `vehicles.manage` | — | Y | — | — | — | — |
| `vehicles.location.update` | — | — | — | Y | — | — |
| `users.read` | Y | Y | Y | — | — | — |
| `users.manage` | — | Y | — | — | — | — |
| `teams.read` | Y | Y | Y | Y | Y | — |
| `teams.manage` | — | Y | — | — | — | — |
| `shifts.read` | Y | Y | Y | Y | Y | — |
| `shifts.manage` | — | Y | — | — | — | — |
| `shifts.execute` | — | — | — | Y | — | — |
| `plans.read` | Y | Y | Y | — | — | — |
| `plans.manage` | — | Y | — | — | — | — |
| `routes.read` | Y | Y | Y | Y | Y | — |
| `routes.manage` | — | Y | — | — | — | — |
| `routes.approve` | — | Y | — | — | — | — |
| `routes.publish` | — | Y | — | — | — | — |
| `routes.execute` | — | — | — | Y | — | — |
| `tasks.read` | Y | Y | Y | Y | Y | — |
| `tasks.complete` | — | — | — | — | Y | — |
| `tasks.skip` | — | — | — | Y | Y | — |
| `records.read` | Y | Y | Y | — | Y | — |
| `records.verify` | — | Y | Y | — | — | — |
| `complaints.create` | — | Y | Y | Y | Y | Y |
| `complaints.read` | Y | Y | Y | — | — | Y |
| `complaints.manage` | — | Y | Y | — | — | — |
| `complaints.resolve` | — | Y | Y | — | — | — |
| `incidents.report` | — | Y | Y | Y | Y | — |
| `incidents.read` | Y | Y | Y | Y | Y | — |
| `incidents.manage` | — | Y | Y | — | — | — |
| `incidents.resolve` | — | Y | Y | — | — | — |
| `analytics.read` | Y | Y | Y | — | — | — |
| `cleanliness.read_public` | Y | Y | Y | Y | Y | Y |
| `reports.read` | Y | Y | Y | — | — | — |
| `reports.generate` | — | Y | — | — | — | — |
| `audit.read` | Y (all) | Y | — | — | — | — |
| `optimization.read` | Y | Y | Y | — | — | — |
| `optimization.run` | — | Y | — | — | — | — |
| `integrations.read` | Y | Y | — | — | — | — |
| `experiments.read` | Y | Y | — | — | — | — |
| `experiments.run` | Y | Y | — | — | — | — |
| `notifications.read_own` | Y | Y | Y | Y | Y | Y |

Notes:

- Super Admin has read access for monitoring, not routine operational write access. Operational writes belong to Municipal Admin or the assigned field role.
- Zone Supervisor's `bins.manage`, `records.verify`, `complaints.*`, `incidents.*`, `analytics.read`, `reports.read`, and `tasks.read` apply only to the supervisor's zones.
- Driver's `vehicles.read`, `routes.read`, `tasks.read`, `shifts.read`, and `vehicles.location.update` apply only to their own active shift assignment.
- Worker's `tasks.read`, `tasks.complete`, `tasks.skip`, `records.read`, and `routes.read` apply only to tasks in their team's active or recent shifts.
- Citizen's `bins.read` returns only active public bin data (no sensor internals, no other municipalities' non-public details), and `complaints.read` returns only complaints created by the user.

## 5. Resource-level authorization model

Every request passes four checks in order:

1. **Authentication:** valid access token, user ACTIVE, token not revoked.
2. **Permission:** the required permission code is granted to the user's role.
3. **Scope resolution:** compute the caller's scope:
   - `super_admin`: all municipalities, read-only on operational resources.
   - `municipal_admin`: `municipality_id = user.municipality_id`.
   - `zone_supervisor`: `municipality_id` + `zone_id IN assigned_zones`.
   - `driver`: `driver_id = user's driver profile`, route/shift assignment must reference that driver.
   - `collection_worker`: tasks where `route.team_id` contains the worker's active team membership and route is IN_PROGRESS or recent COMPLETED (within 7 days).
   - `citizen`: `complaints.reporter_user_id = user.id`; bin read is restricted to public fields.
4. **Object check:** fetch the object with its `municipality_id`, `zone_id`, or owner, then compare with the caller's scope. Failure returns `403` when the object is in the caller's municipality but outside the zone or assignment, and `404` when the object belongs to another municipality or does not exist. This avoids leaking existence of other municipalities' records.

Implementation rules:

- Scope checks live in service/repository functions, never only in routers or UI.
- A shared helper `scope_filter(user, model)` adds SQL WHERE conditions for list queries.
- A shared helper `assert_can_access(user, resource)` performs object checks.
- Child resources are loaded through their parent to get the scope (for example a task through its route's municipality and zone).
- Request bodies never carry `municipality_id` for non-platform roles. The server sets it from the caller. Platform roles must provide it.
- Every cross-municipality attempt is logged in `audit_logs` with action `ACCESS_DENIED` when a valid user tries to access an object outside scope.

## 6. Role management UI rules

- Super Admin sees **Organizations** and can create municipality + first Municipal Admin in one form.
- Super Admin sees **Users** grouped by municipality and can promote or demote Municipal Admins.
- Municipal Admin creates Zone Supervisor, Driver, and Worker accounts inside the own municipality only. Citizen accounts are self-registered and visible read-only for contact and complaint handling.
- Role permission edits are limited to Super Admin. The UI shows the effective permission list per role and warns that permission changes need a new access token? No — permissions are checked server-side per request, so the change takes effect within 60 seconds; the UI refetches permissions after a role update.
