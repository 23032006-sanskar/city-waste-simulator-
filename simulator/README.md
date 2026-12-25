# City Waste Simulator

The full project README is at the repository root: [../README.md](../README.md).

It covers the overview, architecture, installation, API contract, scenarios,
city profiles, benchmarking, tests and limitations.

Quick start (from this `simulator/` folder):

```bash
python -m venv .venv314
.venv314/Scripts/python.exe -m pip install -r requirements-py314.txt   # Windows
# python3.14 -m venv .venv314 && .venv314/bin/pip install -r requirements-py314.txt   # Linux/macOS
.venv314/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/dashboard/`.
