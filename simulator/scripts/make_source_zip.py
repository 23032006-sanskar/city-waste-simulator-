"""Build a clean source ZIP of the simulator (no venvs, caches, secrets or run data)."""

from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "dist" / "city-waste-simulator-source.zip"

EXCLUDED_DIR_NAMES = {
    ".git", ".freebuff", ".cloud-attachments", ".pytest_cache", ".vscode", "dist",
    "__pycache__", ".venv", ".venv314", "venv", "htmlcov", ".mypy_cache", ".ruff_cache",
    ".tox", ".idea",
}
EXCLUDED_FILE_NAMES = {".env", "runs.json", "runs.json.tmp", ".coverage"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".zip", ".tmp", ".log", ".bak", ".corrupt"}
TRACKED_PROFILE_DIRS = {"bhubaneswar_demo", "_template"}


def _skip(relative: Path) -> bool:
    parts = relative.parts
    excluded_prefixes = (".venv", ".pytest", ".cloud-attachments", ".freebuff", ".mypy", ".ruff")
    if any(
        part in EXCLUDED_DIR_NAMES
        or part.startswith(excluded_prefixes)
        or " - Copy" in part
        for part in parts[:-1]
    ):
        return True
    name = relative.name
    if " - Copy" in name or " (copy)" in name.lower():
        return True
    if name in EXCLUDED_FILE_NAMES or relative.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    if name.startswith(".env.") and name != ".env.example":
        return True
    if name == ".env.example":
        return False
    if len(parts) >= 3 and parts[0] == "city_profiles" and parts[1] not in TRACKED_PROFILE_DIRS:
        return True
    return False


def build(output: Path = DEFAULT_OUTPUT) -> tuple[Path, int]:
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(ROOT)
            if _skip(relative):
                continue
            archive.write(path, relative.as_posix())
            count += 1
    return output, count


if __name__ == "__main__":
    target, files = build()
    print(f"Wrote {target} ({files} files)")
