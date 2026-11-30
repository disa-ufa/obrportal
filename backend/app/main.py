from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings

app = FastAPI(
    title="ObrPortal API",
    version=settings.app_version,
    description="Backend каркас единой образовательной платформы: health, readiness, auth/RBAC skeleton.",
)

from app.services.registry_session_coordination import RegistryCatalogLockTimeout


async def _registry_catalog_lock_timeout_handler(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "code": "registry.catalog_lock_timeout",
                "message": "Operation temporarily unavailable. Check its current state before retrying.",
            }
        },
        headers={
            "Retry-After": "5",
            "Cache-Control": "no-store",
        },
    )


app.add_exception_handler(
    RegistryCatalogLockTimeout,
    _registry_catalog_lock_timeout_handler,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health", tags=["system"])
async def health() -> dict:
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
        "version": settings.app_version,
    }

from app.db.mintrud_reader import dispose_reader_engine
app.add_event_handler("shutdown", dispose_reader_engine)
