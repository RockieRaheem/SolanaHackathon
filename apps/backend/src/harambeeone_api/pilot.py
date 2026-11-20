"""Server-owned restrictions for a deliberately narrow real-data pilot."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status

from harambeeone_api.auth import SchoolContext, require_permission
from harambeeone_api.config import Settings, get_settings

PilotFeature = Literal[
    "ai",
    "bulk_export",
    "external_integration",
    "outbound_message",
    "public_campaign",
    "non_devnet_settlement",
]

BLOCKED_PILOT_FEATURES: frozenset[PilotFeature] = frozenset(
    {
        "ai",
        "bulk_export",
        "external_integration",
        "outbound_message",
        "public_campaign",
        "non_devnet_settlement",
    }
)

router = APIRouter(prefix="/api/v1/pilot", tags=["real-data pilot"])


def is_restricted_pilot_school(
    school_id: uuid.UUID, settings: Settings | None = None
) -> bool:
    configuration = settings or get_settings()
    return (
        configuration.real_data_pilot_mode
        and school_id in configuration.pilot_school_ids
    )


def require_pilot_feature(
    school_id: uuid.UUID,
    feature: PilotFeature,
    settings: Settings | None = None,
) -> None:
    if is_restricted_pilot_school(school_id, settings) and feature in BLOCKED_PILOT_FEATURES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"{feature.replace('_', ' ').title()} is disabled while this school is in "
                "restricted real-data pilot mode"
            ),
            headers={"X-HarambeeOne-Code": "PILOT_FEATURE_DISABLED"},
        )


@router.get("/status")
def pilot_status(
    context: Annotated[SchoolContext, Depends(require_permission("school:read"))],
) -> dict[str, object]:
    restricted = is_restricted_pilot_school(context.school_id)
    return {
        "restricted": restricted,
        "school_id": context.school_id,
        "blocked_features": sorted(BLOCKED_PILOT_FEATURES) if restricted else [],
    }
