# Waste Management App

Decision app project for the City Waste Simulator.

This folder is a separate project. It will hold the new waste-collection decision algorithm. The algorithm reads public data from the simulator, chooses actions, and sends commands back.

## Project rules

- **Simulator is locked.** Do not edit files under `../simulator/`. The simulator is frozen at commit `bd60737`. Treat it as a fixed service.
- **Separate process.** The app runs as its own HTTP service. It talks to the simulator only through the public API contract `1.0`.
- **Public data only.** The app reads the public snapshot. It never gets hidden fill, fill rates, evaluator metrics or seeds.
- **Decisions stay here.** All routing, scheduling and prioritisation choices belong in this folder, not in the simulator.

## How the app will connect

The simulator is started from `../simulator/`:

```bash
.venv314/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The decision app will expose one HTTP endpoint, for example `POST http://127.0.0.1:9200/decide`.

When the simulator calls that URL, it sends the public snapshot:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/benchmark/auto \
  -H "Content-Type: application/json" \
  -d '{"system_name":"Waste Management App","decision_url":"http://127.0.0.1:9200/decide","max_rounds":20}'
```

The app returns a decision response for contract `1.0`:

```json
{
  "contract_version": "1.0",
  "run_id": "RUN-000001",
  "decision_id": "DEC-1",
  "based_on_tick": 4,
  "based_on_world_version": 12,
  "done": false,
  "commands": [
    {
      "command_id": "CMD-1",
      "type": "DISPATCH_TRUCK",
      "run_id": "RUN-000001",
      "decision_id": "DEC-1",
      "truck_id": "T1",
      "target_node_id": "N2",
      "expected_route_version": 0,
      "issued_at_sim_time": "2026-08-17T08:20:00+05:30",
      "idempotency_key": "DEC-1:CMD-1"
    }
  ],
  "telemetry": {}
}
```

Command types: `DISPATCH_TRUCK`, `SET_ROUTE`, `MOVE_ONE_STEP`, `COLLECT_BIN`, `RETURN_TO_DEPOT`, `CANCEL_UNSTARTED_TASK`.

Key simulator endpoints:

- `GET /api/v1/health` and `GET /api/v1/meta`
- `GET /api/v1/world/snapshot`
- `GET /api/v1/world/changes?since_sequence=N`
- `POST /api/v1/commands`
- `POST /api/v1/simulation/tick`
- `POST /api/v1/benchmark/auto`

Full reference: [../simulator/docs/API_CONTRACT.md](../simulator/docs/API_CONTRACT.md) and [../simulator/contracts/README.md](../simulator/contracts/README.md).

## Architecture blueprint

The full architecture and implementation blueprint is in `docs/architecture/`:

- [ARCHITECTURE_OVERVIEW.md](docs/architecture/ARCHITECTURE_OVERVIEW.md) — master index
- [PRODUCT_REQUIREMENTS.md](docs/architecture/PRODUCT_REQUIREMENTS.md)
- [USER_ROLES_AND_PERMISSIONS.md](docs/architecture/USER_ROLES_AND_PERMISSIONS.md)
- [USER_WORKFLOWS.md](docs/architecture/USER_WORKFLOWS.md)
- [SCREEN_SPECIFICATION.md](docs/architecture/SCREEN_SPECIFICATION.md)
- [SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md)
- [BACKEND_ARCHITECTURE.md](docs/architecture/BACKEND_ARCHITECTURE.md)
- [FRONTEND_ARCHITECTURE.md](docs/architecture/FRONTEND_ARCHITECTURE.md)
- [DATABASE_SCHEMA.md](docs/architecture/DATABASE_SCHEMA.md)
- [ER_DIAGRAM.md](docs/architecture/ER_DIAGRAM.md)
- [API_SPECIFICATION.md](docs/architecture/API_SPECIFICATION.md)
- [OPTIMIZATION_ENGINE.md](docs/architecture/OPTIMIZATION_ENGINE.md)
- [SIMULATOR_INTEGRATION.md](docs/architecture/SIMULATOR_INTEGRATION.md)
- [SECURITY_ARCHITECTURE.md](docs/architecture/SECURITY_ARCHITECTURE.md)
- [TESTING_STRATEGY.md](docs/architecture/TESTING_STRATEGY.md)
- [DEPLOYMENT_ARCHITECTURE.md](docs/architecture/DEPLOYMENT_ARCHITECTURE.md)
- [PROJECT_DIRECTORY_STRUCTURE.md](docs/architecture/PROJECT_DIRECTORY_STRUCTURE.md)
- [DEVELOPMENT_ROADMAP.md](docs/architecture/DEVELOPMENT_ROADMAP.md)
- [ACCEPTANCE_CRITERIA.md](docs/architecture/ACCEPTANCE_CRITERIA.md)

## Status

Architecture and documentation are complete. Application code is not built yet. Start with Phase 1 in the roadmap.
