"""Admin authentication HTTP endpoints (P002, tdrs/T004)."""

from fastapi import APIRouter, Response

from app.actions.deps import (
    ContainerDep,
    CurrentAdminDep,
    CurrentAdminNoRefreshDep,
    clear_auth_cookie,
    set_auth_cookie,
)
from app.schemas.auth_schemas import AdminProfileResponse, LoginRequest

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=AdminProfileResponse)
def login(
    payload: LoginRequest,
    response: Response,
    container: ContainerDep,
) -> AdminProfileResponse:
    result = container.auth.login(email=payload.email, password=payload.password)
    set_auth_cookie(response, result.token)
    return result.admin


@router.get("/me", response_model=AdminProfileResponse)
def me(current: CurrentAdminDep) -> AdminProfileResponse:
    return current.admin


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    current: CurrentAdminNoRefreshDep,
    container: ContainerDep,
) -> Response:
    container.auth.logout(
        admin_id=current.admin.id,
        jti=current.jti,
        auth_time=current.auth_time,
    )
    clear_auth_cookie(response)
    response.status_code = 204
    return response
