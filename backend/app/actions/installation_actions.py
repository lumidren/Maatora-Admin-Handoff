"""Layer-2 HTTP routes for device installations and company device history (P007)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.actions.auth_actions import require_admin
from app.actions.deps import get_services
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import MAX_BIGINT, PaginatedResponse
from app.schemas.installation_schemas import (
    DeviceInstallRequest,
    DeviceRemoveRequest,
    InstallationResponse,
)
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1", tags=["installations"])


@router.get(
    "/companies/{company_id}/devices",
    response_model=PaginatedResponse[InstallationResponse],
)
def list_company_devices(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[InstallationResponse]:
    """List one company's active installed devices and full installation history."""
    return services.installations.list_company_devices(
        company_id=company_id,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/devices/{device_id}/install",
    response_model=InstallationResponse,
    status_code=status.HTTP_201_CREATED,
)
def install_device(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: DeviceInstallRequest,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> InstallationResponse:
    """Install an ``in_stock`` device into an active truck."""
    return services.installations.install_device(
        device_id=device_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )


@router.post(
    "/devices/{device_id}/remove",
    response_model=InstallationResponse,
)
def remove_device(
    device_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    payload: DeviceRemoveRequest,
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> InstallationResponse:
    """Remove an installed device from its truck and return it to ``in_stock``."""
    return services.installations.remove_device(
        device_id=device_id,
        payload=payload,
        admin_id=session_info.admin.id,
    )
