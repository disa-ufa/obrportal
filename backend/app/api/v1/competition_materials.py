"""Detached source-only router. Never included in the global API in C3.8C."""
from uuid import UUID
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from app.api.v1.auth import get_current_user
from app.services.competition_material_rules import get_approved_material_policy
from app.services.competition_material_operations import MaterialOperationError, require_policy
from app.schemas.competition_material_api import (
    MaterialUploadRequest, MaterialOperationView, MaterialPreflightView, MaterialView, MaterialVersionView,
)

router = APIRouter(prefix='/competitions/distant-teacher/my-application', tags=['competition-materials'])


def get_material_policy():
    return get_approved_material_policy()  # Always None; no settings/request escape hatch.


def get_material_operations():
    return None  # No repository, scanner or storage is configured for ordinary requests.


async def material_access(user=Depends(get_current_user), policy=Depends(get_material_policy),
                          operations=Depends(get_material_operations)):
    try:
        require_policy(policy)
    except MaterialOperationError as exc:
        raise HTTPException(exc.status, exc.code) from exc
    if operations is None:
        raise HTTPException(503, 'material.runtime_not_configured')
    return user.id, policy, operations


async def execute(awaitable):
    try:
        return await awaitable
    except MaterialOperationError as exc:
        raise HTTPException(exc.status, exc.code) from exc
    except Exception:
        # No filenames, paths, storage details, credentials or exception text leak.
        raise HTTPException(503, 'material.operation_incomplete') from None


class EmptyAction(BaseModel):
    model_config = ConfigDict(extra='forbid')


@router.get('/materials', response_model=list[MaterialView])
async def list_materials(access=Depends(material_access)):
    user, policy, operations = access
    return await execute(operations.list_materials(user, policy))


@router.post('/material-upload-preflight', response_model=MaterialPreflightView)
async def material_preflight(payload: MaterialUploadRequest, access=Depends(material_access)):
    user, policy, operations = access
    return await execute(operations.preflight(user, policy, payload.model_dump()))


@router.post('/materials/uploads', response_model=MaterialOperationView)
async def reserve_material(payload: MaterialUploadRequest, request: Request,
                           idempotency_key: str = Header(alias='Idempotency-Key'),
                           access=Depends(material_access)):
    user, policy, operations = access
    if len(request.headers.getlist('idempotency-key')) != 1:
        raise HTTPException(422, 'material.invalid_idempotency_key')
    return await execute(operations.reserve(user, policy, payload.model_dump(), idempotency_key))


@router.put('/materials/uploads/{operation_id}/content', response_model=MaterialOperationView)
async def receive_material(operation_id: UUID, request: Request,
                           expected: int = Header(alias='Expected-Application-Version', ge=1),
                           access=Depends(material_access)):
    user, policy, operations = access
    return await execute(operations.receive(user, policy, str(operation_id), expected,
                         request.headers.get('content-type', ''), request.stream()))


@router.post('/materials/uploads/{operation_id}/finalize', response_model=MaterialOperationView)
async def finalize_material(operation_id: UUID,
                            payload: EmptyAction | None = Body(default=None),
                            expected: int = Header(alias='Expected-Application-Version', ge=1),
                            access=Depends(material_access)):
    user, policy, operations = access
    return await execute(operations.finalize(user, policy, str(operation_id), expected))


@router.get('/materials/{material_id}', response_model=MaterialView)
async def material_detail(material_id: UUID, access=Depends(material_access)):
    user, policy, operations = access
    return await execute(operations.detail(user, policy, str(material_id)))


@router.get('/materials/{material_id}/versions', response_model=list[MaterialVersionView])
async def material_versions(material_id: UUID, access=Depends(material_access)):
    user, policy, operations = access
    return await execute(operations.detail(user, policy, str(material_id), versions=True))
