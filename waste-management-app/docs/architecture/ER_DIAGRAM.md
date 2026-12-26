# ER Diagram

Mermaid entity relationship diagram of the core schema. Column lists show primary keys, foreign keys, and key business fields only. Full column definitions are in [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md).

```mermaid
erDiagram
    municipalities ||--o{ zones : has
    municipalities ||--o{ wards : has
    municipalities ||--o{ depots : has
    municipalities ||--o{ bins : has
    municipalities ||--o{ vehicles : has
    municipalities ||--o{ teams : has
    municipalities ||--o{ shifts : has
    municipalities ||--o{ collection_plans : has
    municipalities ||--o{ routes : has
    municipalities ||--o{ complaints : has
    municipalities ||--o{ incidents : has
    municipalities ||--o{ optimization_jobs : has
    municipalities ||--o{ reports : has
    municipalities ||--o{ simulation_experiments : owns
    municipalities ||--o{ users : includes

    zones ||--o{ wards : contains
    zones ||--o{ teams : contains
    zones ||--o{ routes : covers
    zones ||--o{ shifts : covers

    wards ||--o{ bins : contains
    wards ||--o{ complaints : locates
    wards ||--o{ incidents : locates

    depots ||--o{ vehicles : parks
    depots ||--o{ shifts : starts
    depots ||--o{ routes : starts

    municipalities ||--o{ road_nodes : maps
    municipalities ||--o{ road_segments : maps
    road_nodes ||--o{ road_segments : endpoints

    users ||--o{ user_roles : has
    roles ||--o{ user_roles : assigned
    roles ||--o{ role_permissions : grants
    permissions ||--o{ role_permissions : granted
    users ||--o{ refresh_tokens : owns
    users ||--o| drivers : "profile"
    users ||--o| workers : "profile"
    users ||--o{ notifications : receives
    users ||--o{ complaints : submits
    users ||--o{ incidents : reports
    users ||--o{ collection_records : records

    bins ||--o| sensors : monitors
    bins ||--o{ bin_observations : observed
    sensors ||--o{ bin_observations : produces
    bins ||--o{ collection_tasks : visited
    bins ||--o{ collection_records : recorded
    bins ||--o{ complaints : about
    bins ||--o{ incidents : about

    drivers ||--o{ shifts : drives
    vehicles ||--o{ shifts : used
    vehicles ||--o{ vehicle_location_history : located
    vehicles ||--o{ incidents : involved
    teams ||--o{ team_members : has
    workers ||--o{ team_members : joins
    workers ||--o{ collection_records : verifies
    teams ||--o{ shifts : staffs
    teams ||--o{ routes : assigned

    collection_plans ||--o{ collection_plan_wards : selects
    wards ||--o{ collection_plan_wards : selected
    collection_plans ||--o{ routes : plans
    collection_plans ||--o{ optimization_jobs : triggers
    shifts ||--o{ routes : runs
    routes ||--o{ routes : "parent version"
    routes ||--o{ collection_tasks : includes
    routes ||--o{ route_events : logs
    routes ||--o{ collection_records : yields
    routes ||--o{ incidents : affects
    routes ||--o{ optimization_jobs : reoptimizes
    collection_tasks ||--o{ collection_records : attempts

    complaints ||--o{ complaint_status_history : history
    integration_instances ||--o{ simulation_experiments : runs
    integration_instances ||--o{ external_event_inbox : receives
    optimization_jobs ||--o{ routes : "produces draft"

    users {
        uuid id PK
        uuid municipality_id FK
        citext email UK
        text password_hash
        varchar status
        timestamptz deleted_at
    }
    roles {
        varchar code PK
        varchar name UK
    }
    permissions {
        varchar code PK
        varchar module
    }
    user_roles {
        uuid id PK
        uuid user_id FK
        varchar role_code FK
        uuid municipality_id FK
        uuid zone_id FK
    }
    municipalities {
        uuid id PK
        varchar code UK
        varchar timezone
        geography boundary
        jsonb settings
        boolean is_demo
    }
    zones {
        uuid id PK
        uuid municipality_id FK
        varchar code
        geography boundary
    }
    wards {
        uuid id PK
        uuid municipality_id FK
        uuid zone_id FK
        varchar code
        geography boundary
    }
    depots {
        uuid id PK
        uuid municipality_id FK
        geography location
        varchar status
    }
    road_nodes {
        uuid id PK
        uuid municipality_id FK
        varchar node_code UK
        geography location
    }
    road_segments {
        uuid id PK
        uuid municipality_id FK
        varchar road_code UK
        uuid start_node_id FK
        uuid end_node_id FK
        numeric distance_km
        boolean one_way
        boolean is_closed
    }
    bins {
        uuid id PK
        uuid municipality_id FK
        uuid ward_id FK
        varchar code
        geography location
        varchar waste_type
        numeric capacity_kg
        smallint importance
        varchar access_status
        varchar status
        timestamptz deleted_at
    }
    sensors {
        uuid id PK
        uuid bin_id FK
        varchar sensor_code UK
        varchar status
    }
    bin_observations {
        bigserial id PK
        uuid bin_id FK
        uuid sensor_id FK
        varchar source
        numeric reading_pct
        timestamptz observed_at
        varchar quality_flag
    }
    vehicles {
        uuid id PK
        uuid municipality_id FK
        uuid depot_id FK
        varchar registration_no
        varchar vehicle_type
        numeric capacity_kg
        text_array allowed_waste_types
        varchar status
    }
    vehicle_location_history {
        bigserial id PK
        uuid vehicle_id FK
        uuid shift_id FK
        geography location
        timestamptz recorded_at
    }
    drivers {
        uuid id PK
        uuid user_id FK
        uuid municipality_id FK
        varchar license_no
    }
    workers {
        uuid id PK
        uuid user_id FK
        uuid municipality_id FK
        varchar employee_code
    }
    teams {
        uuid id PK
        uuid municipality_id FK
        uuid zone_id FK
        uuid leader_worker_id FK
        varchar name
    }
    team_members {
        uuid id PK
        uuid team_id FK
        uuid worker_id FK
        timestamptz left_at
    }
    shifts {
        uuid id PK
        uuid municipality_id FK
        uuid driver_id FK
        uuid vehicle_id FK
        uuid team_id FK
        uuid depot_id FK
        timestamptz starts_at
        timestamptz ends_at
        varchar status
    }
    collection_plans {
        uuid id PK
        uuid municipality_id FK
        uuid zone_id FK
        date service_date
        timestamptz window_start
        timestamptz window_end
        varchar status
    }
    routes {
        uuid id PK
        uuid municipality_id FK
        uuid plan_id FK
        uuid shift_id FK
        uuid vehicle_id FK
        uuid team_id FK
        uuid driver_id FK
        uuid parent_route_id FK
        int version_no
        varchar status
        varchar route_notes
        jsonb path_legs
    }
    collection_tasks {
        uuid id PK
        uuid route_id FK
        uuid bin_id FK
        int sequence_order
        varchar status
        numeric priority_score
        jsonb priority_explanation
    }
    collection_records {
        uuid id PK
        uuid task_id FK
        uuid worker_id FK
        timestamptz collected_at
        numeric weight_kg
        text photo_object_key
        varchar verification_status
        uuid client_id
    }
    route_events {
        bigserial id PK
        uuid route_id FK
        varchar event_type
        jsonb payload
        timestamptz recorded_at
    }
    complaints {
        uuid id PK
        uuid municipality_id FK
        uuid bin_id FK
        uuid reporter_user_id FK
        uuid assigned_to_user_id FK
        varchar status
        varchar severity
        varchar category
        geography location
    }
    complaint_status_history {
        bigserial id PK
        uuid complaint_id FK
        varchar from_status
        varchar to_status
        timestamptz created_at
    }
    incidents {
        uuid id PK
        uuid municipality_id FK
        uuid route_id FK
        uuid vehicle_id FK
        uuid bin_id FK
        varchar incident_type
        varchar severity
        varchar status
    }
    notifications {
        uuid id PK
        uuid user_id FK
        varchar type
        timestamptz read_at
    }
    audit_logs {
        bigserial id PK
        uuid municipality_id
        uuid actor_user_id
        varchar action
        varchar entity_type
        uuid entity_id
        timestamptz created_at
    }
    reports {
        uuid id PK
        uuid municipality_id FK
        uuid requested_by FK
        varchar report_type
        varchar format
        varchar status
        text object_key
    }
    optimization_jobs {
        uuid id PK
        uuid municipality_id FK
        uuid plan_id FK
        uuid route_id FK
        varchar kind
        varchar status
        jsonb settings
        char input_hash
    }
    integration_instances {
        uuid id PK
        varchar name UK
        varchar base_url
        varchar contract_version
        varchar deployment_mode
        varchar credential_ref
        varchar status
    }
    simulation_experiments {
        uuid id PK
        uuid municipality_id FK
        uuid integration_instance_id FK
        uuid created_by FK
        varchar status
        varchar simulator_run_id
        jsonb metrics_simulator_facts
        jsonb metrics_evaluator
    }
    external_event_inbox {
        bigserial id PK
        uuid integration_instance_id FK
        varchar external_event_id
        varchar event_type
        jsonb payload
        varchar status
    }
```

Note on the diagram: `simulation_experiments` has no relationship to production `routes`, `bins`, `vehicles`, or `users` other than the creator and owning municipality. Those rows store simulation IDs and metrics as plain JSON and text; there is no foreign key between production operational tables and simulation experiments.
