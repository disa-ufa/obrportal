from fastapi import APIRouter

from app.api.v1 import (
    account,
    admin,
    auth,
    competition_entry,
    org,
    public,
    registry_applicability_preview,
    registry_historical_mintrud_api,
    system,
)

api_router = APIRouter()
api_router.include_router(system.router, tags=["system"])
api_router.include_router(auth.router)
api_router.include_router(account.router)
api_router.include_router(competition_entry.router)
api_router.include_router(public.router)
api_router.include_router(admin.router)
api_router.include_router(registry_applicability_preview.router)
api_router.include_router(registry_historical_mintrud_api.router)
api_router.include_router(org.router)

from app.api.v1 import mintrud_local_workflow
api_router.include_router(mintrud_local_workflow.router)
api_router.include_router(mintrud_local_workflow.export_router)

# Explicit local-only workspace; legacy write routers remain unregistered.
from app.core.config import settings as _competition_settings
from app.services.competition_runtime_profile import configured_profile as _competition_configured_profile
if _competition_configured_profile(_competition_settings) is not None:
    from app.api.v1.competition_workspace import router as competition_workspace_router
    api_router.include_router(competition_workspace_router)
