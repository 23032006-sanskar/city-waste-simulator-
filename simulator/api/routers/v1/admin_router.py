"""v1 health, metadata and city-profile administration endpoints."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.schemas.v1_schemas import ALLOWED_COMMAND_TYPES, CONTRACT_VERSION
from benchmark.run_manager import active_run
from city_profiles import profile as city_profiles
from config.settings import settings

router = APIRouter()


class CityProfileImportRequest(BaseModel):
    name: str = Field(max_length=40)
    bundle: dict[str, Any]
    overwrite: bool = False


@router.get("/health")
def v1_health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "City Waste Simulator",
        "contract_version": CONTRACT_VERSION,
        "simulator_version": settings.simulator_version,
        "deployment_mode": settings.deployment_mode,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/meta")
def v1_meta() -> dict[str, Any]:
    return {
        "contract_version": CONTRACT_VERSION,
        "simulator_version": settings.simulator_version,
        "allowed_command_types": list(ALLOWED_COMMAND_TYPES),
        "deployment_mode": settings.deployment_mode,
        "auth_required": bool(settings.api_token),
        "timezone_offset": settings.timezone_offset,
    }


@router.get("/city-profiles")
def list_city_profiles(request: Request) -> dict[str, Any]:
    items = []
    with request.app.state.run_lock:
        for entry in city_profiles.list_profiles(settings.city_profiles_dir):
            name = entry["name"]
            try:
                profile = city_profiles.load_profile_by_name(name, settings.city_profiles_dir)
                items.append({
                    "name": name,
                    "valid": True,
                    "profile_id": profile.profile_id,
                    "version": profile.version,
                    "summary": {
                        "nodes": len(profile.nodes),
                        "roads": len(profile.roads),
                        "bins": len(profile.bins),
                        "trucks": len(profile.trucks),
                        "depots": len(profile.depots) or sum(
                            1 for node in profile.nodes if node.get("location_type") == "DEPOT"
                        ),
                        "ground_truth_source": profile.ground_truth_source,
                    },
                })
            except city_profiles.ProfileError as error:
                items.append({"name": name, "valid": False, "error": str(error)})
    return {"profiles": items, "default": "default"}


@router.post("/city-profiles/validate")
def validate_city_profile(bundle: dict[str, Any]) -> dict[str, Any]:
    try:
        profile = city_profiles.parse_bundle(bundle)
    except city_profiles.ProfileError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return city_profiles.validate_profile(profile)


@router.post("/city-profiles/import")
def import_city_profile(request: Request, body: CityProfileImportRequest):
    if not city_profiles.PROFILE_NAME_RE.match(body.name):
        raise HTTPException(
            status_code=422,
            detail="Profile name must use lowercase letters, digits, '_' or '-' (max 40 characters).",
        )
    try:
        profile = city_profiles.parse_bundle(body.bundle)
    except city_profiles.ProfileError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    profile.profile_id = body.name
    if not profile.name:
        profile.name = body.name
    report = city_profiles.validate_profile(profile)
    if not report["valid"]:
        return JSONResponse(status_code=422, content={"detail": "City profile is invalid.", "report": report})
    target = settings.city_profiles_dir / body.name
    resolved = city_profiles.resolve_profile(profile)
    with request.app.state.run_lock:
        if target.exists() and not body.overwrite:
            raise HTTPException(
                status_code=409,
                detail="City profile already exists. Set overwrite to true to replace it.",
            )
        city_profiles.write_profile_dir(resolved, target)
    return {
        "name": body.name,
        "profile_id": resolved.profile_id,
        "valid": True,
        "saved_to": f"city_profiles/{body.name}",
        "summary": report["summary"],
        "warnings": report["warnings"],
    }


@router.post("/city-profiles/{name}/activate")
def activate_city_profile(request: Request, name: str) -> dict[str, Any]:
    app = request.app
    with app.state.run_lock:
        if active_run(app.state.run_store) is not None:
            raise HTTPException(status_code=409, detail="A run is active. Finish it before activating a profile.")
        if name in {"default", "legacy"}:
            app.state.profile_world = None
            app.state.reset_world()
            return {"activated": "default", "profile": app.state.profile_info}
        try:
            profile = city_profiles.load_profile_by_name(name, settings.city_profiles_dir)
        except city_profiles.ProfileError as error:
            status = 404 if "Unknown city profile" in str(error) else 422
            if error.report:
                return JSONResponse(status_code=status, content={"detail": str(error), "report": error.report})
            raise HTTPException(status_code=status, detail=str(error)) from error
        world = city_profiles.world_data_from_profile(profile)
        app.state.profile_world = world
        try:
            app.state.reset_world()
        except (ValueError, KeyError, TypeError) as error:
            app.state.profile_world = None
            raise HTTPException(status_code=422, detail=f"City profile could not be activated: {error}") from error
        return {"activated": name, "profile": app.state.profile_info}
